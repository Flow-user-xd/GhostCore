"""
GhostCore CDP supervisor.

Keeps one DevTools connection open for the lifetime of a browser profile and applies *native*
browser overrides to every tab, cross-process iframe and worker BEFORE its first script runs:

    user agent + Client Hints, platform, languages / Accept-Language, locale, time zone,
    hardware concurrency, (optionally) screen size and a small worker shim.

Why a persistent session: DevTools overrides disappear the moment the session closes, and
workers (dedicated / shared / service) can only be reached through DevTools - a page extension
cannot touch them. Applying the values natively also keeps Date/Intl/CSS consistent in a way
JavaScript patches cannot.

Safety / stealth rules this module follows:
  * It never calls Runtime.enable or Debugger.enable (those are what sites use to spot DevTools).
  * New targets are paused (waitForDebuggerOnStart) until the overrides are in place.  That goes for the first window too: the browser is started without one, and the
    supervisor opens it when it is ready for it (`open_window`), empty, and gives it its address once it has its overrides.  So no page is ever there before them.
  * It talks over the browser's private line (cdp_pipe), or, when the profile's automation port is switched on, over the DevTools websocket.  That is
    opened without an Origin header, so Chromium's restricted --remote-allow-origins list still accepts it while web pages remain locked out.
  * If it cannot connect it simply logs and gives up; the extension layer stays active.  `state` / `reason` say so, and the dashboard shows it.
  * It only ever talks to the browser it was started for.  The browser's random id is remembered from the first connection: when another
    browser answers on the same port later (close one profile, open the next), the supervisor ends instead of giving that browser
    the time zone, location and user agent of the profile that was closed.
"""
import asyncio
import itertools
import json
import os
import socket
import threading
import time
from urllib.parse import urlsplit

import cdp_client
from cdp_pipe import PipeLine

try:
    import websockets
except ImportError:          # pragma: no cover
    websockets = None


AUTO_ATTACH = {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}      # tell us about every new tab, frame and worker, and hold it until we say go

# The browser lists the voices of an extension once its service worker listens for texts to read, and a page asks for the list only once.  At a new start that is a race
# between the two, which the first page wins on a slow PC: it then had this PC's voices alone for as long as it was open.  So it waits until the worker says that the browser
# has them (background.js), usually less than a tenth of a second, and no longer than this (the bridge waits as long for the extension's login).
VOICES_SECONDS = 10.0

# How long no page of its website has been open before a service worker is let go (see _let_workers_sleep), and how often that is looked at.
ALONE_SECONDS, LOOK_SECONDS = 20.0, 5.0


def _site(url):
    """The website of an address, roughly: the last two parts of the name.  (Frames of another part of the same website are not reported as targets of their own.)"""
    try:
        host = (urlsplit(url or "").hostname or "").rstrip(".")
    except ValueError:
        return ""
    return host if ":" in host or host.replace(".", "").isdigit() else ".".join(host.split(".")[-2:])


class WrongBrowser(Exception):
    """Another browser answers on our port."""


class _Websocket:
    """What a session needs, over a DevTools port: number(), send(message), and the messages one by one."""

    def __init__(self, ws):
        self._ws, self.number = ws, itertools.count(1).__next__

    async def send(self, message):
        await self._ws.send(json.dumps(message))

    async def __aiter__(self):
        async for raw in self._ws:
            try:
                yield json.loads(raw)
            except ValueError:
                continue


class _Line:
    """The same over the private line.  Its messages arrive in a thread of its own and are handed over to our event loop, in their order."""

    def __init__(self, line):
        self._line, self.number, self._heard = line, line.number, asyncio.Queue()
        loop = asyncio.get_running_loop()
        self._put = lambda message: loop.call_soon_threadsafe(self._heard.put_nowait, message)
        line.listen(self._put)

    async def send(self, message):
        self._line.post(message, self._put)

    async def __aiter__(self):
        while True:
            message = await self._heard.get()
            if message is None:
                return
            yield message

    def end(self):
        """From any thread: stop listening."""
        self._line.listen(None)
        try:
            self._put(None)
        except RuntimeError:                                 # the event loop has ended by itself
            pass


class CdpSupervisor:
    def __init__(self, where, settings, log=print):
        """`where`: the browser's private line, or its DevTools port.
        settings keys (all optional):
            ua_override      dict for Emulation.setUserAgentOverride (userAgent, acceptLanguage, platform, userAgentMetadata)
            timezone         IANA id
            locale           e.g. "en-IN"
            cores            int
            screen           {"width":..,"height":..,"dpr":..}  -> screen emulation (see _page_calls)
            geolocation      {"latitude":..,"longitude":..,"accuracy":..}; {} = position unavailable; missing / None = left alone
            worker_shim      JS source evaluated in every worker before it starts
            open_window      True: the browser was started without a window, open one
            start_url        what the first tab opens, once its overrides are applied
            extension_worker file name of the extension's service worker: the first tab waits a moment for the voices it offers
            bridge_auth      {"host","port","username","password"}: the local proxy bridge's login.  When given, every tab answers
                             the bridge's 407 itself over DevTools (Fetch.authRequired).  This is the second way to log in,
                             next to the extension: it also covers requests the extension API is not allowed to see.
            on_auth_ready    callable, called once the first tab can answer the bridge's login
            expected_pid     process id of the browser that was started, and
            user_data_dir    its profile folder: a browser that is neither is left alone (only a question with a port: a line leads to one browser)
        """
        self.line = where if isinstance(where, PipeLine) else None
        self.port = None if self.line is not None else int(where)
        self.s = settings or {}
        self.log = log
        self._thread = None
        self._stop = threading.Event()
        self.ready = threading.Event()      # set once the first target has been configured
        self.stats = {"pages": 0, "workers": 0, "iframes": 0, "errors": 0, "error_log": [], "auth_sessions": 0, "auth_answered": 0,
                      "auth_given_up": 0}
        self._auth_tries = {}            # requestId -> how often we already answered this request's login challenge
        self._types = {}
        self._origins = {}               # targetId -> {timeOrigin of each worker instance already configured}
        self._config_done = {}           # targetId -> Event set once its overrides are applied
        self._on_its_way = {}            # targetId of a held service worker -> Event set once its settings and its go-ahead are written (not answered)
        self._live = {}                  # targetId -> sessionId of the session that configured it (only while alive)
        self._sessions = {}              # sessionId -> (targetId, type) for every attached session
        self._parents = {}               # sessionId -> the session it was attached from (None: the browser itself)
        self._urls = {}                  # targetId -> its address now
        self.trace = [] if os.environ.get("GHOSTCORE_CDP_TRACE") else None
        self.state, self.reason = "connecting", ""          # connecting -> active -> ended; or failed (with a reason for the person)
        self._ws_path = None                                 # the browser's own id, known after the first connection
        self._tasks = set()                                  # running event handlers (the event loop itself only keeps weak references)
        self._ws = None
        self._voices = None                                  # Event: the browser has the extension's voices
        self._started = False                                # the first tab has been looked after (only ever once, also when the connection was lost in between)

    # ---------------------------------------------------------------- public
    def start(self):
        if websockets is None and self.line is None:
            self.log("[CDP Supervisor] 'websockets' is not installed - native worker/timezone overrides disabled (pip install websockets).")
            self.state, self.reason = "failed", "the 'websockets' Python package is not installed (pip install -r requirements.txt)"
            return self
        self._thread = threading.Thread(target=self._thread_main, name=f"cdp-supervisor-{self.port or 'line'}", daemon=True)
        self._thread.start()
        return self

    def wait_until_ready(self, seconds):
        """True when the first page has its settings.  False when that failed or took longer."""
        deadline = time.time() + seconds
        while time.time() < deadline and self.state not in ("failed", "ended"):
            if self.ready.wait(0.1):
                return True
        return self.ready.is_set()

    def stop(self):
        self._stop.set()
        if isinstance(self._ws, _Line):
            self._ws.end()

    # ---------------------------------------------------------------- loop
    def _thread_main(self):
        try:
            asyncio.run(self._main())
        except Exception as e:                                   # pragma: no cover
            self.log(f"[CDP Supervisor] stopped: {e}")

    def _browser_ws_url(self):
        return cdp_client.browser_ws_url(self.port, timeout=2)

    def _browser_lives(self):
        """Is the browser still there: its process, or (the browser may have started itself again under another number) anything that takes connections on its port?"""
        pid = self.s.get("expected_pid")
        if isinstance(pid, int) and cdp_client.pid_alive(pid):
            return True
        try:
            socket.create_connection(("127.0.0.1", self.port), timeout=5).close()      # (Windows needs two seconds to say no)
            return True
        except ConnectionRefusedError:
            return False
        except OSError:
            return True                                             # no answer at all: busy, not gone

    def _spawn(self, coro):
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def probe(self):
        """Debug aid: what each live worker session currently reports (used by the audit with GHOSTCORE_CDP_TRACE)."""
        loop = getattr(self, "_loop", None)
        if loop is None:
            return []
        async def _p():
            out = []
            for sid, (tid, ty) in list(self._sessions.items()):
                if ty in ("worker", "shared_worker", "service_worker"):
                    r = await self._try(sid, "Runtime.evaluate", {"expression": "JSON.stringify([performance.timeOrigin, navigator.platform, navigator.hardwareConcurrency])", "returnByValue": True, "silent": True})
                    out.append((ty, (tid or "")[:8], sid[:8], (r or {}).get("result", {}).get("value")))
            return out
        return asyncio.run_coroutine_threadsafe(_p(), loop).result(15)

    async def _on_line(self):
        """A private line leads to exactly one browser and lasts as long as it does: nothing to look for, nothing to come back to."""
        end = self._ws = _Line(self.line)
        try:
            if not self._stop.is_set():
                await self._session(end)
        except Exception as e:
            if not self._stop.is_set() and not self.line.closed.is_set():
                self.state, self.reason = "failed", f"the browser did not take its settings ({e})"
                self.log(f"[CDP Supervisor] {self.reason}")
        finally:
            end.end()
            if self.state != "failed":
                self.state = "ended"

    async def _main(self):
        self._loop = asyncio.get_running_loop()
        if self.line is not None:
            await self._on_line()
            return
        give_up = time.time() + 30                                # the browser gets this long to come up
        told, backoff, silent_since = False, 0.5, None
        while not self._stop.is_set():
            url = await asyncio.to_thread(self._browser_ws_url)
            path = cdp_client.ws_path_of(url)
            if self._ws_path and url:
                silent_since = None
                if path != self._ws_path:                             # the port has a new owner
                    self.state = "ended"
                    return
            elif self._ws_path:
                # No answer: our browser was closed, or the PC is so busy that it takes its time.  Its overrides are gone while nobody is connected, so a
                # browser that still lives is not given up on.
                silent_since = silent_since or time.time()
                alive = await asyncio.to_thread(self._browser_lives)
                if not alive or time.time() - silent_since > 120:
                    self.state = "ended"
                    return
                await asyncio.sleep(0.25)
                continue
            elif not url:
                if time.time() > give_up:
                    self.state, self.reason = "failed", f"the browser did not answer on DevTools port {self.port}"
                    self.log(f"[CDP Supervisor] browser on port {self.port} not reachable; extension-only protection is active.")
                    return
                await asyncio.sleep(0.25)
                continue
            try:
                async with websockets.connect(url, max_size=None, ping_interval=None, open_timeout=5, **cdp_client.ws_no_proxy(websockets.connect)) as ws:
                    await self._session(_Websocket(ws), path)
                backoff = 0.5
            except WrongBrowser:
                if not told:
                    told = True
                    self.log(f"[CDP Supervisor] port {self.port} belongs to another browser; it is left alone.")
                if time.time() > give_up:
                    self.state, self.reason = "failed", f"DevTools port {self.port} is used by another browser"
                    return
                await asyncio.sleep(0.5)
            except Exception as e:
                if self._stop.is_set():
                    return
                if await asyncio.to_thread(self._browser_ws_url) is not None:
                    self.log(f"[CDP Supervisor] connection lost ({e}); retrying")
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, 5)

    async def _is_my_browser(self):
        """Does the browser we are connected to belong to our profile?  Checked before a single setting is sent."""
        if self.line is not None:
            await self._send(None, "Browser.getVersion", {}, timeout=60)      # (a line leads to one browser only; but it may still be starting)
            return True
        pid, folder = self.s.get("expected_pid"), self.s.get("user_data_dir")
        if not pid and not folder:
            return True
        try:
            info = await self._send(None, "SystemInfo.getProcessInfo", {}, timeout=5)
            actual = next((p.get("id") for p in (info or {}).get("processInfo", []) if p.get("type") == "browser"), None)
        except Exception:
            return True                                             # it does not say: the reserved port is then the only proof there is
        if actual is None or actual == pid:
            return True
        try:
            command = (await self._send(None, "SystemInfo.getInfo", {}, timeout=15) or {}).get("commandLine") or ""
        except Exception:
            command = ""
        return cdp_client.belongs_to_profile(actual, command, pid, folder) is not False

    # ---------------------------------------------------------------- session
    async def _session(self, ws, path=None):
        self._ws = ws
        self._pending = {}
        self._handled = set()
        for known in (self._live, self._sessions, self._config_done, self._on_its_way, self._origins, self._parents, self._urls):
            known.clear()
        self._voices = asyncio.Event()
        reader, sleep = asyncio.ensure_future(self._reader(ws)), self._spawn(self._let_workers_sleep())
        try:
            if not await self._is_my_browser():
                raise WrongBrowser()
            self._ws_path = path or self._ws_path
            await self._send(None, "Target.setAutoAttach", AUTO_ATTACH)
            await self._send(None, "Target.setDiscoverTargets", {"discover": True})
            res = await self._send(None, "Target.getTargets", {})
            for t in (res or {}).get("targetInfos", []):
                if t.get("type") in ("page", "tab"):
                    self._spawn(self._attach(t["targetId"]))
            if self.s.get("open_window") and not self._started:
                self._started = True
                self._spawn(self._open_window())
            await reader
        finally:
            reader.cancel()
            sleep.cancel()
            for fut in self._pending.values():
                if not fut.done():
                    fut.cancel()

    async def _open(self, window):
        """A new window (or tab), empty and with all its settings; returns its session.  It gets its address after that (_go): the browser does not hold a window that is opened
        WITH an address, so its first page could be quicker than its time zone, and its first request too early to log in to the bridge."""
        tid, end = (await self._send(None, "Target.createTarget", {"url": "about:blank", "newWindow": window}, timeout=20))["targetId"], time.time() + 20
        while tid not in self._config_done:
            if time.time() > end:
                raise RuntimeError("it does not answer")
            await asyncio.sleep(0.01)
        await asyncio.wait_for(self._config_done[tid].wait(), max(0.1, end - time.time()))
        if tid not in self._live:
            raise RuntimeError("it was closed at once")
        return self._live[tid]

    async def _go(self, sid, url):
        if url and url != "about:blank":
            try:
                await self._send(sid, "Page.navigate", {"url": url}, timeout=120)          # (answered once the website has, which nobody waits for)
            except Exception:
                pass

    async def _open_window(self):
        """The browser's first window."""
        try:
            sid = await self._open(True)
        except Exception as e:
            self.state, self.reason = "failed", f"the browser did not open its window ({e or 'no answer'})"
            self.log(f"[CDP Supervisor] {self.reason}")
            return
        await self._begin(sid)

    async def _begin(self, sid):
        """The first tab has its settings: the browser is ready, and the tab may open its address."""
        self.state, self.reason = "active", ""
        self.ready.set()
        url = self.s.get("start_url")
        if url and url != "about:blank" and self.s.get("extension_worker"):
            try:
                await asyncio.wait_for(self._voices.wait(), VOICES_SECONDS)
            except asyncio.TimeoutError:
                self.stats["voices_late"] = True
        await self._go(sid, url)

    async def _wait_for_voices(self, sid):
        """(Only a variable is read here.  A function the browser has for extensions, called from outside before the worker's own script has run, hangs the worker: the extension
        then has no voices and cannot log in to the proxy.)"""
        end = time.time() + VOICES_SECONDS + 2
        while time.time() < end and sid in self._sessions:
            r = await self._try(sid, "Runtime.evaluate", {"expression": "self.voicesAreThere === true", "returnByValue": True, "silent": True})
            if ((r or {}).get("result") or {}).get("value") is True:
                self._voices.set()
                return
            await asyncio.sleep(0.02 if r else 0.2)

    def open_tab(self, url, timeout=45):
        """One more tab with this address, for a program that uses GhostCore's own code (test_fingerprint.py).  Comes back when the tab is there, not when the page is."""
        async def job():
            self._spawn(self._go(await self._open(False), url))
        asyncio.run_coroutine_threadsafe(job(), self._loop).result(timeout)

    async def _attach(self, target_id):
        try:
            await self._send(None, "Target.attachToTarget", {"targetId": target_id, "flatten": True})
        except Exception:
            pass

    async def _reader(self, ws):
        async for msg in ws:
            if "id" in msg:
                fut = self._pending.pop(msg["id"], None)
                if fut and not fut.done():
                    if "error" in msg:
                        fut.set_exception(RuntimeError(msg["error"].get("message", "cdp error")))
                    else:
                        fut.set_result(msg.get("result"))
            elif msg.get("method") == "Fetch.authRequired":
                self._spawn(self._on_auth_required(msg.get("sessionId"), msg.get("params") or {}))
            elif msg.get("method") == "Fetch.requestPaused":
                self._spawn(self._on_request_paused(msg.get("sessionId"), msg.get("params") or {}))
            elif msg.get("method") == "Target.attachedToTarget":
                self._parents[msg["params"]["sessionId"]] = msg.get("sessionId")
                self._spawn(self._on_attached(msg["params"]))
            elif msg.get("method") == "Target.targetInfoChanged":
                info = msg["params"]["targetInfo"]
                self._urls[info["targetId"]] = info.get("url")
            elif msg.get("method") == "Target.targetDestroyed":
                self._urls.pop(msg["params"].get("targetId"), None)
            elif msg.get("method") == "Target.detachedFromTarget":
                self._spawn(self._on_detached(msg["params"]))
            elif msg.get("method") == "Inspector.targetReloadedAfterCrash":
                self._spawn(self._on_started_again(msg.get("sessionId")))
            elif msg.get("method") == "Target.targetCreated":
                info = msg["params"].get("targetInfo", {})
                if info.get("type") == "page" and not info.get("attached"):
                    self._spawn(self._attach(info["targetId"]))

    async def _send(self, session_id, method, params=None, timeout=10, written=None):
        """Ask the browser something and wait for its answer.  `written`: an Event that says when the question itself is out."""
        mid = self._ws.number()
        fut = asyncio.get_running_loop().create_future()
        self._pending[mid] = fut
        payload = {"id": mid, "method": method, "params": params or {}}
        if session_id:
            payload["sessionId"] = session_id
        await self._ws.send(payload)
        if written is not None:
            written.set()
        return await asyncio.wait_for(fut, timeout)

    async def _try(self, sid, method, params=None, written=None):
        try:
            return await self._send(sid, method, params, written=written)
        except Exception as e:
            self.stats["errors"] += 1
            if self.trace is not None:
                self.trace.append(("ERR", self._types.get(sid, "?"), method, str(e)[:80]))
            if "already in effect" not in str(e) and len(self.stats["error_log"]) < 40:
                self.stats["error_log"].append(f"{self._types.get(sid, '?')}:{method}: {e}")
            return None

    # ---------------------------------------------------------------- per target
    async def _on_attached(self, p):
        sid = p["sessionId"]
        info = p.get("targetInfo", {})
        ttype = info.get("type", "")
        self._types[sid] = ttype
        waiting = p.get("waitingForDebugger", False)
        tid = info.get("targetId")
        is_worker = ttype in ("worker", "shared_worker", "service_worker")
        if self.trace is not None:
            self.trace.append((ttype, (info.get("url") or "")[-30:], bool(waiting), tid in self._live, (tid or "")[:8], sid[:8]))
        self._sessions[sid] = (tid, ttype)
        self._urls.setdefault(tid, info.get("url"))
        # A held service worker carries out what it is sent, in that order, but its answers only come once it runs.  Waiting for an answer before the go-ahead made it start 8 s
        # late (fix 19: a page that asks a service worker something, as CreepJS does, saw a Chrome whose service worker does not answer).  Letting it go first made the script of an
        # installed one, which comes from the disk, quicker than its settings: its first lines read this PC's own values (round 6).  So: settings, go-ahead, and only then the answers.
        held_service_worker = bool(waiting) and ttype == "service_worker"
        if tid and tid in self._live:
            # A second session on a target we already configure: wait until that is finished, then just let it run
            # (resuming earlier would start the page / worker before the overrides are in place).
            # A new service worker starts when EVERY session has said go, and only then answers the first one.  Waiting for that answer here cost it 2 seconds at each first start (found 29 Dec
            # 2026 in the report of a real PC; an ordinary browser needs 20 ms).  What counts is that the settings are on their way before this go-ahead: the browser keeps the order.
            done = self._on_its_way.get(tid) if held_service_worker else self._config_done.get(tid)
            if done is not None:
                try:
                    # (a page that waits for every session's go-ahead may not have answered the first one yet, see _configure_page: do not make it wait for that)
                    await asyncio.wait_for(done.wait(), 2 if held_service_worker else 8 if is_worker else 1)
                except Exception:
                    pass
            if waiting:
                await self._try(sid, "Runtime.runIfWaitingForDebugger")
            if is_worker:
                await self._check_extra_instance(sid, tid)
            return
        if tid:
            self._live[tid] = sid
            self._config_done[tid] = asyncio.Event()
            if held_service_worker:
                self._on_its_way[tid] = asyncio.Event()
        try:
            if ttype == "service_worker" and self.s.get("extension_worker") and (info.get("url") or "").startswith("chrome-extension://") and info["url"].endswith("/" + self.s["extension_worker"]):
                self._spawn(self._wait_for_voices(sid))
            if ttype in ("page", "iframe"):
                resume, waiting = waiting, False
                await self._configure_page(sid, resume)
                self.stats["pages" if ttype == "page" else "iframes"] += 1
            elif ttype != "service_worker":
                # Any target may spawn children (tab -> page -> iframe/worker -> nested worker). Service workers cannot have any,
                # so they skip this round trip and get configured immediately.
                await self._try(sid, "Target.setAutoAttach", AUTO_ATTACH)
            if is_worker:
                waiting = waiting and not held_service_worker
                await self._worker_overrides(sid, held_service_worker, self._on_its_way.get(tid))
                self.stats["workers"] += 1
        finally:
            if waiting:
                await self._try(sid, "Runtime.runIfWaitingForDebugger")
            if (waiting or held_service_worker) and is_worker and self.s.get("worker_shim"):
                for _ in range(6):
                    await asyncio.sleep(0.05)
                    if await self._shim_applied(sid):
                        break
                    await self._run_shim(sid)
                    self.stats["shim_retries"] = self.stats.get("shim_retries", 0) + 1
            if is_worker and tid:
                self._origins[tid] = await self._worker_origin(sid)
            ev = self._config_done.get(tid)
            if ev is not None:
                ev.set()
        if ttype == "page" and not self._started:
            self._started = True
            await self._begin(sid)

    # ---------------------------------------------------------------- proxy-bridge login over DevTools
    async def _enable_bridge_login(self, sid):
        """Let this tab answer the local bridge's 407 itself (Fetch.authRequired).  Chromium only hands over login challenges
        for requests that match a pattern, and refuses an empty pattern list, so page loads (documents: the top-level page
        and iframes, a handful per page) are matched and passed straight on (_on_request_paused); images, scripts, XHR and
        everything else are not touched.  Once one document has logged in, Chromium remembers the login for the rest."""
        if not self.s.get("bridge_auth"):
            return
        if await self._try(sid, "Fetch.enable", {"handleAuthRequests": True, "patterns": [{"urlPattern": "*", "resourceType": "Document", "requestStage": "Request"}]}) is None:
            return
        self.stats["auth_sessions"] += 1
        cb = self.s.get("on_auth_ready")
        if cb:
            try:
                cb()
            except Exception:
                pass

    async def _on_auth_required(self, sid, p):
        rid = p.get("requestId")
        if not sid or not rid:
            return
        ba = self.s.get("bridge_auth") or {}
        ch = p.get("authChallenge") or {}
        resp = {"response": "Default"}                      # anything that is not our bridge: leave it to the browser
        if ba and ch.get("source") == "Proxy" and self._is_bridge_origin(ch.get("origin"), ba):
            tries = self._auth_tries.get(rid, 0) + 1
            if len(self._auth_tries) > 4000:
                self._auth_tries.clear()
            self._auth_tries[rid] = tries
            if tries <= 2:
                resp = {"response": "ProvideCredentials", "username": ba["username"], "password": ba["password"]}
                self.stats["auth_answered"] += 1
            else:
                resp = {"response": "CancelAuth"}           # the bridge refused our login twice: fail the request, do not loop or show a box
                self.stats["auth_given_up"] += 1
        await self._try(sid, "Fetch.continueWithAuth", {"requestId": rid, "authChallengeResponse": resp})

    @staticmethod
    def _is_bridge_origin(origin, ba):
        if not origin:
            return True
        try:
            from urllib.parse import urlsplit
            u = urlsplit(str(origin) if "://" in str(origin) else "http://" + str(origin))
            return u.port == int(ba["port"]) and (u.hostname or "") in ("127.0.0.1", "localhost", str(ba.get("host", "")))
        except Exception:
            return False

    async def _on_request_paused(self, sid, p):
        """Documents are paused so that their login challenge reaches us: let each one go at once, never leave one hanging."""
        rid = p.get("requestId")
        if not sid or not rid:
            return
        if p.get("responseStatusCode") is not None or p.get("responseErrorReason"):
            await self._try(sid, "Fetch.continueResponse", {"requestId": rid})
        else:
            await self._try(sid, "Fetch.continueRequest", {"requestId": rid})

    async def _check_extra_instance(self, sid, tid):
        """Chromium can start a second instance of a worker (service workers do) under the same target id.
        If this session talks to a different instance than the one we configured, configure it as well."""
        await asyncio.sleep(0.1)
        mine = await self._worker_origin(sid)
        primary = self._origins.get(tid)
        if mine is not None and primary is not None and mine != primary:
            self.stats["extra_instances"] = self.stats.get("extra_instances", 0) + 1
            await self._worker_overrides(sid)

    async def _worker_origin(self, sid):
        """Start time of the worker's JavaScript environment: tells two instances of the same target apart."""
        r = await self._try(sid, "Runtime.evaluate", {"expression": "performance.timeOrigin", "returnByValue": True, "silent": True})
        try:
            return r["result"]["value"]
        except Exception:
            return None

    async def _on_detached(self, p):
        sid = p.get("sessionId")
        self._parents.pop(sid, None)
        tid, ttype = self._sessions.pop(sid, (p.get("targetId"), None))
        if self.trace is not None:
            self.trace.append(("DETACH", ttype, (tid or "")[:8], sid[:8] if sid else None))
        if tid and self._live.get(tid) == sid:
            del self._live[tid]
            self._config_done.pop(tid, None)
            self._on_its_way.pop(tid, None)
            self._origins.pop(tid, None)
        self._types.pop(sid, None)
        # Chromium keeps timezone / locale overrides per renderer process and drops them when the session that
        # owns them goes away (for example when the first tab is closed). Re-assert them on every live page, and in the workers that outlive a page:
        # at once, and again when it is quiet (the first time may have come before the browser dropped them).
        self._reapply_due = time.time() + 0.3
        if not getattr(self, "_reapplying", False):
            self._reapplying = True
            try:
                await self._reassert_all()
                while time.time() < self._reapply_due:
                    await asyncio.sleep(0.1)
                await self._reassert_all()
            finally:
                self._reapplying = False

    async def _reassert_all(self):
        jobs = []
        for sid, (tid, ttype) in list(self._sessions.items()):
            if ttype in ("page", "iframe"):
                jobs.append(self._reassert(sid))
            elif ttype in ("service_worker", "shared_worker"):
                if self._live.setdefault(tid, sid) != sid:
                    continue
                if tid in self._config_done:
                    jobs.append(self._reassert(sid))
                else:                                    # the session that looked after it is gone (its page was closed): this one takes over
                    self._config_done[tid] = asyncio.Event()
                    self._config_done[tid].set()
                    jobs.append(self._worker_overrides(sid))
        await asyncio.gather(*jobs)

    async def _let_workers_sleep(self):
        """The browser stops a service worker half a minute after its last job, but never one a debugger is attached to.  So the service worker of every website that was ever visited
        stayed in memory, with a process of its own, until the profile was closed.  The ones whose website is closed are let go: the browser then stops them as in any Chrome, and holds
        and reports them when it starts them again.  (Extensions keep theirs: the proxy's login and the voices come from one.)"""
        alone = {}                                       # targetId -> since when
        while True:
            await asyncio.sleep(LOOK_SECONDS)
            now, sites = time.time(), {_site(self._urls.get(tid)) for tid, ttype in self._sessions.values() if ttype in ("page", "iframe")}
            idle = {tid for tid, ttype in self._sessions.values() if ttype == "service_worker" and (self._urls.get(tid) or "").startswith("http") and _site(self._urls[tid]) not in sites}
            alone = {tid: alone.get(tid, now) for tid in idle}
            for tid in [tid for tid, since in alone.items() if now - since >= ALONE_SECONDS]:
                del alone[tid]
                self.stats["let_go"] = self.stats.get("let_go", 0) + 1
                for sid in [s for s, (t, _) in self._sessions.items() if t == tid]:
                    await self._try(self._parents.get(sid), "Target.detachFromTarget", {"sessionId": sid})

    async def _reassert(self, sid):
        s = self.s
        if s.get("timezone"):
            await self._try(sid, "Emulation.setTimezoneOverride", {"timezoneId": s["timezone"]})
        if s.get("locale"):
            await self._try(sid, "Emulation.setLocaleOverride", {"locale": s["locale"]})

    async def _configure_page(self, sid, resume):
        """Every setting of a page or frame AND its go-ahead, sent back to back without waiting for an answer in between.

        Chromium 158 opens the page behind an ordinary link with target="_blank" (no opener) without a renderer: until it is resumed nothing there can
        answer.  The settings used to be sent one by one, each waiting for its answer, and the go-ahead came last: such a tab stayed empty for 10 s per
        setting, 50 s in all (found 27 Dec 2026).  The browser keeps the order, so the page still has all settings before its first script runs, and a tab that
        another program opens with an address in it now has them too (it does not wait for us, so every millisecond counts)."""
        jobs = [self._try(sid, method, params) for method, params in [("Target.setAutoAttach", AUTO_ATTACH)] + self._page_calls(sid)]
        jobs.append(self._enable_bridge_login(sid))
        if resume:
            jobs.append(self._try(sid, "Runtime.runIfWaitingForDebugger"))
        await asyncio.gather(*jobs)                      # tasks start in this order, and each writes its command before it waits for anything

    def _page_calls(self, sid):
        """The settings of a page or frame as (method, parameters)."""
        s, calls = self.s, []
        if s.get("ua_override"):
            calls.append(("Emulation.setUserAgentOverride", s["ua_override"]))
        if s.get("timezone"):
            calls.append(("Emulation.setTimezoneOverride", {"timezoneId": s["timezone"]}))
        if s.get("locale"):
            calls.append(("Emulation.setLocaleOverride", {"locale": s["locale"]}))
        if s.get("cores"):
            calls.append(("Emulation.setHardwareConcurrencyOverride", {"hardwareConcurrency": int(s["cores"])}))
        geo = s.get("geolocation")
        if geo is not None and self._types.get(sid) == "page":
            # Location of the whole tab, frames of other sites included (measured on Chrome 158).  The browser still asks the person for
            # permission as always; {} means "position unavailable", so a proxied profile can never hand out this PC's real position.
            calls.append(("Emulation.setGeolocationOverride", geo))
        scr = s.get("screen")
        if scr and self._types.get(sid) == "page":
            # width/height = 0 keeps the real viewport (the window stays freely resizable);
            # only the *screen* the page sees (screen.*, device-width media queries) changes.
            calls.append(("Emulation.setDeviceMetricsOverride", {
                "width": 0, "height": 0, "deviceScaleFactor": float(scr.get("dpr", 0) or 0), "mobile": False,
                "screenWidth": int(scr["width"]), "screenHeight": int(scr["height"]),
            }))
        return calls

    async def _worker_overrides(self, sid, go_on=False, written=None):
        """Apply everything to a worker in ONE burst (commands are queued back to back, not awaited one by one), the shim first.
        `go_on`: a held service worker, whose go-ahead belongs into the burst (see _on_attached).  Dedicated and shared workers answer while they are held and get theirs afterwards.
        `written`: set as soon as all of it is sent; the answers of a held one can take longer."""
        s = self.s
        jobs = []
        if s.get("worker_shim"):
            jobs.append(self._run_shim(sid))
        if s.get("ua_override"):
            jobs.append(self._try(sid, "Emulation.setUserAgentOverride", s["ua_override"]))
            jobs.append(self._try(sid, "Network.setUserAgentOverride", s["ua_override"]))
        if s.get("cores"):
            jobs.append(self._try(sid, "Emulation.setHardwareConcurrencyOverride", {"hardwareConcurrency": int(s["cores"])}))
        if s.get("timezone"):
            jobs.append(self._try(sid, "Emulation.setTimezoneOverride", {"timezoneId": s["timezone"]}))
        if s.get("locale"):
            jobs.append(self._try(sid, "Emulation.setLocaleOverride", {"locale": s["locale"]}))
        if go_on:
            jobs.append(self._try(sid, "Runtime.runIfWaitingForDebugger", written=written))          # (the last one: each writes its command before it waits, in this order)
        if jobs:
            await asyncio.gather(*jobs)
        if s.get("worker_shim"):
            await self._verify_shim(sid)

    async def _on_started_again(self, sid):
        """A service worker that was stopped, or whose process is gone, keeps its session.  At its next start it is held like a new one, but not reported as one: without a go-ahead it,
        and every page whose requests go through it, would wait for ever."""
        tid, ttype = self._sessions.get(sid, (None, None))
        if ttype == "service_worker" and self._live.get(tid) == sid:
            self.stats["started_again"] = self.stats.get("started_again", 0) + 1
            await self._worker_overrides(sid, True)
            self._origins[tid] = await self._worker_origin(sid)

    async def _run_shim(self, sid):
        """Evaluate the worker shim (no Runtime.enable: that is the call sites use to spot DevTools)."""
        r = await self._try(sid, "Runtime.evaluate", {"expression": self.s["worker_shim"], "includeCommandLineAPI": False, "silent": True})
        if self.trace is not None:
            det = (r or {}).get("exceptionDetails")
            self.trace.append(("SHIM", self._types.get(sid, "?"), sid[:8], "EXC " + json.dumps(det)[:300] if det else "ok", json.dumps((r or {}).get("result"))[:120]))

    async def _shim_applied(self, sid):
        want = (self.s.get("ua_override") or {}).get("platform")
        if not want:
            return True
        r = await self._try(sid, "Runtime.evaluate", {"expression": "self.navigator && self.navigator.platform", "returnByValue": True, "silent": True})
        try:
            return r["result"].get("value") == want
        except Exception:
            return True       # cannot tell: do not loop

    async def _verify_shim(self, sid):
        """A worker that is still paused may hand the first evaluation a throw-away context; re-apply once if the value did not stick."""
        if await self._shim_applied(sid):
            return
        self.stats["shim_retries"] = self.stats.get("shim_retries", 0) + 1
        await self._run_shim(sid)

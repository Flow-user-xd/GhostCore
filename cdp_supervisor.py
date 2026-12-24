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
  * New targets are paused (waitForDebuggerOnStart) until the overrides are in place.
  * The DevTools websocket is opened without an Origin header, so Chromium's restricted
    --remote-allow-origins list still accepts it while web pages remain locked out.
  * If it cannot connect it simply logs and gives up; the extension layer stays active.
"""
import asyncio
import json
import os
import threading
import time
import urllib.request

try:
    import websockets
except ImportError:          # pragma: no cover
    websockets = None


class CdpSupervisor:
    def __init__(self, port, settings, log=print):
        """settings keys (all optional):
            ua_override      dict for Emulation.setUserAgentOverride (userAgent, acceptLanguage, platform, userAgentMetadata)
            timezone         IANA id
            locale           e.g. "en-IN"
            cores            int
            screen           {"width":..,"height":..,"dpr":..}  -> screen emulation (see _page_overrides)
            geolocation      {"latitude":..,"longitude":..,"accuracy":..}; {} = position unavailable; missing / None = left alone
            worker_shim      JS source evaluated in every worker before it starts
            start_url        navigate the first tab here once overrides are applied
            bridge_auth      {"host","port","username","password"}: the local proxy bridge's login.  When given, every tab answers
                             the bridge's 407 itself over DevTools (Fetch.authRequired).  This is the second way to log in,
                             next to the extension: it also covers requests the extension API is not allowed to see.
            on_auth_ready    callable, called once the first tab can answer the bridge's login
        """
        self.port = int(port)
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
        self._live = {}                  # targetId -> sessionId of the session that configured it (only while alive)
        self._sessions = {}              # sessionId -> (targetId, type) for every attached session
        self.trace = [] if os.environ.get("GHOSTCORE_CDP_TRACE") else None

    # ---------------------------------------------------------------- public
    def start(self):
        if websockets is None:
            self.log("[CDP Supervisor] 'websockets' is not installed - native worker/timezone overrides disabled (pip install websockets).")
            return self
        self._thread = threading.Thread(target=self._thread_main, name=f"cdp-supervisor-{self.port}", daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()

    # ---------------------------------------------------------------- loop
    def _thread_main(self):
        try:
            asyncio.run(self._main())
        except Exception as e:                                   # pragma: no cover
            self.log(f"[CDP Supervisor] stopped: {e}")

    def _browser_ws_url(self):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/version", timeout=2) as r:
                return json.loads(r.read().decode()).get("webSocketDebuggerUrl")
        except Exception:
            return None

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

    async def _main(self):
        self._loop = asyncio.get_running_loop()
        url = None
        for _ in range(120):                                      # up to ~30 s for the browser to come up
            if self._stop.is_set():
                return
            url = self._browser_ws_url()
            if url:
                break
            await asyncio.sleep(0.25)
        if not url:
            self.log(f"[CDP Supervisor] browser on port {self.port} not reachable; extension-only protection is active.")
            return
        backoff = 0.5
        while not self._stop.is_set():
            try:
                async with websockets.connect(url, max_size=None, ping_interval=None, open_timeout=5) as ws:
                    backoff = 0.5
                    await self._session(ws)
            except Exception as e:
                if self._stop.is_set():
                    return
                # browser gone -> end quietly; otherwise retry
                if self._browser_ws_url() is None:
                    return
                self.log(f"[CDP Supervisor] connection lost ({e}); retrying")
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 5)
                url = self._browser_ws_url() or url

    # ---------------------------------------------------------------- session
    async def _session(self, ws):
        self._ws = ws
        self._next_id = 0
        self._pending = {}
        self._handled = set()
        self._live.clear()
        self._sessions.clear()
        self._config_done.clear()
        self._origins.clear()
        self._first_page_done = False
        reader = asyncio.ensure_future(self._reader(ws))
        try:
            await self._send(None, "Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True})
            await self._send(None, "Target.setDiscoverTargets", {"discover": True})
            res = await self._send(None, "Target.getTargets", {})
            for t in (res or {}).get("targetInfos", []):
                if t.get("type") in ("page", "tab") and not t.get("attached"):
                    asyncio.ensure_future(self._attach(t["targetId"]))
                elif t.get("type") in ("page", "tab"):
                    asyncio.ensure_future(self._attach(t["targetId"]))
            await reader
        finally:
            reader.cancel()
            for fut in self._pending.values():
                if not fut.done():
                    fut.cancel()

    async def _attach(self, target_id):
        try:
            await self._send(None, "Target.attachToTarget", {"targetId": target_id, "flatten": True})
        except Exception:
            pass

    async def _reader(self, ws):
        async for raw in ws:
            try:
                msg = json.loads(raw)
            except Exception:
                continue
            if "id" in msg:
                fut = self._pending.pop(msg["id"], None)
                if fut and not fut.done():
                    if "error" in msg:
                        fut.set_exception(RuntimeError(msg["error"].get("message", "cdp error")))
                    else:
                        fut.set_result(msg.get("result"))
            elif msg.get("method") == "Fetch.authRequired":
                asyncio.ensure_future(self._on_auth_required(msg.get("sessionId"), msg.get("params") or {}))
            elif msg.get("method") == "Fetch.requestPaused":
                asyncio.ensure_future(self._on_request_paused(msg.get("sessionId"), msg.get("params") or {}))
            elif msg.get("method") == "Target.attachedToTarget":
                asyncio.ensure_future(self._on_attached(msg["params"]))
            elif msg.get("method") == "Target.detachedFromTarget":
                asyncio.ensure_future(self._on_detached(msg["params"]))
            elif msg.get("method") == "Target.targetCreated":
                info = msg["params"].get("targetInfo", {})
                if info.get("type") == "page" and not info.get("attached"):
                    asyncio.ensure_future(self._attach(info["targetId"]))

    async def _send(self, session_id, method, params=None, timeout=10):
        self._next_id += 1
        mid = self._next_id
        fut = asyncio.get_event_loop().create_future()
        self._pending[mid] = fut
        payload = {"id": mid, "method": method, "params": params or {}}
        if session_id:
            payload["sessionId"] = session_id
        await self._ws.send(json.dumps(payload))
        return await asyncio.wait_for(fut, timeout)

    async def _try(self, sid, method, params=None):
        try:
            return await self._send(sid, method, params)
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
        # Fix 19: Chromium 158 HOLDS a service worker at start (waitingForDebugger is true) and, unlike a dedicated or shared worker, a held
        # service worker answers no command at all until it is resumed: it has no JavaScript context yet.  Configuring first and resuming
        # afterwards therefore stalled for the full wait below (about 8 s: the second session's timeout) and the worker started 8 s late;
        # a page that asks a service worker something (the official CreepJS gives up after 4 s) saw a Chrome whose service worker does not answer.
        # So a held service worker is resumed at once and configured right after (the same burst as before, shim first).
        held_service_worker = bool(waiting) and ttype == "service_worker"
        if tid and tid in self._live:
            # A second session on a target we already configure: wait until that is finished, then just let it run
            # (resuming earlier would start the page / worker before the overrides are in place).
            if held_service_worker:
                await self._try(sid, "Runtime.runIfWaitingForDebugger")      # (a held service worker cannot be configured before it runs, see above)
                waiting = False
            done = self._config_done.get(tid)
            if done is not None:
                try:
                    await asyncio.wait_for(done.wait(), 8)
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
        try:
            if held_service_worker:
                await self._try(sid, "Runtime.runIfWaitingForDebugger")
                waiting = False
            # Any target may spawn children (tab -> page -> iframe/worker -> nested worker). Service workers cannot have any,
            # so they skip this round trip and get configured immediately.
            if ttype != "service_worker":
                await self._try(sid, "Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True})
            if ttype == "page":
                await self._page_overrides(sid)
                await self._enable_bridge_login(sid)
                self.stats["pages"] += 1
            elif ttype == "iframe":
                await self._page_overrides(sid)
                await self._enable_bridge_login(sid)
                self.stats["iframes"] += 1
            elif is_worker:
                await self._worker_overrides(sid)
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
        if ttype == "page" and not self._first_page_done:
            self._first_page_done = True
            url = self.s.get("start_url")
            if url and url != "about:blank":
                await self._try(sid, "Page.navigate", {"url": url})
            self.ready.set()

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
        tid, ttype = self._sessions.pop(sid, (p.get("targetId"), None))
        if self.trace is not None:
            self.trace.append(("DETACH", ttype, (tid or "")[:8], sid[:8] if sid else None))
        if tid and self._live.get(tid) == sid:
            del self._live[tid]
            self._config_done.pop(tid, None)
            self._origins.pop(tid, None)
        self._types.pop(sid, None)
        # Chromium keeps timezone / locale overrides per renderer process and drops them when the session that
        # owns them goes away (for example when the first tab is closed). Re-assert them on every live page.
        self._reapply_due = time.time() + 0.3
        if not getattr(self, "_reapplying", False):
            self._reapplying = True
            try:
                while time.time() < self._reapply_due:
                    await asyncio.sleep(0.1)
                for live_sid, (_t, ty) in list(self._sessions.items()):
                    if ty in ("page", "iframe"):
                        await self._reassert(live_sid)
            finally:
                self._reapplying = False

    async def _reassert(self, sid):
        s = self.s
        if s.get("timezone"):
            await self._try(sid, "Emulation.setTimezoneOverride", {"timezoneId": s["timezone"]})
        if s.get("locale"):
            await self._try(sid, "Emulation.setLocaleOverride", {"locale": s["locale"]})

    async def _page_overrides(self, sid):
        s = self.s
        if s.get("ua_override"):
            await self._try(sid, "Emulation.setUserAgentOverride", s["ua_override"])
        if s.get("timezone"):
            await self._try(sid, "Emulation.setTimezoneOverride", {"timezoneId": s["timezone"]})
        if s.get("locale"):
            await self._try(sid, "Emulation.setLocaleOverride", {"locale": s["locale"]})
        if s.get("cores"):
            await self._try(sid, "Emulation.setHardwareConcurrencyOverride", {"hardwareConcurrency": int(s["cores"])})
        geo = s.get("geolocation")
        if geo is not None and self._types.get(sid) == "page":
            # Location of the whole tab, frames of other sites included (measured on Chrome 158).  The browser still asks the person for
            # permission as always; {} means "position unavailable", so a proxied profile can never hand out this PC's real position.
            await self._try(sid, "Emulation.setGeolocationOverride", geo)
        scr = s.get("screen")
        if scr and self._types.get(sid) == "page":
            # width/height = 0 keeps the real viewport (the window stays freely resizable);
            # only the *screen* the page sees (screen.*, device-width media queries) changes.
            await self._try(sid, "Emulation.setDeviceMetricsOverride", {
                "width": 0, "height": 0, "deviceScaleFactor": float(scr.get("dpr", 0) or 0), "mobile": False,
                "screenWidth": int(scr["width"]), "screenHeight": int(scr["height"]),
            })

    async def _worker_overrides(self, sid):
        """Apply everything to a worker in ONE burst (commands are queued back to back, not awaited one by one).

        Dedicated and shared workers are held until we resume them, so their first line already sees the overrides.
        A service worker cannot be configured while it is held (it answers nothing before it runs; see _on_attached, fix 19), so it is
        resumed first and its script starts running while we configure it: the configuration has to land as fast as possible -
        hence the burst, with the shim (the part scripts notice most) first."""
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
        if jobs:
            await asyncio.gather(*jobs)
        if s.get("worker_shim"):
            await self._verify_shim(sid)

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

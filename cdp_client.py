"""Small synchronous DevTools (CDP) helpers used by the server: find a running profile's browser, ask it to
close politely, and talk to it for cookie work.

Nothing here enables Runtime or touches page content. Only browser-level methods are used
(Browser.close, Storage.*, SystemInfo.getProcessInfo, Target.getTargets).

`where` is how a browser is reached: its private line (cdp_pipe.PipeLine, the rule), or the number of its DevTools port (a profile whose "automation port" is switched on).
"""
import inspect
import itertools
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import urllib.request

import cdp_pipe
from cdp_pipe import CdpError, PipeLine

try:
    from websockets.sync.client import connect as _ws_connect
except Exception:                                                     # websockets missing or too old
    _ws_connect = None


# ---------------------------------------------------------------------------------------------- talking to this PC only
# Python sends http://127.0.0.1 through the system proxy as well (Windows Settings > Proxy, a VPN client, http_proxy): the "<local>"
# exemption of Windows does not cover an address with dots.  Everything here is a connection inside this PC, so no proxy, ever.
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def open_local(url, timeout=2.0):
    """urlopen for an address on this PC, never through a proxy."""
    return _DIRECT.open(url, timeout=timeout)


def ws_no_proxy(connect):
    """{'proxy': None} when this version of websockets would use the system proxy by itself (15 and newer), else {}."""
    for target in (connect, getattr(connect, '__init__', None)):
        try:
            if 'proxy' in inspect.signature(target).parameters:
                return {'proxy': None}
        except (TypeError, ValueError):
            continue
    return {}


# ---------------------------------------------------------------------------------------------- DevTools ports
# 9222 first, because Puppeteer and Playwright scripts expect it.  A port is RESERVED from the moment it is chosen until its browser has opened
# it: two profiles started together used to get the same one, and the second then drove the first one's browser.
PORT_RANGE = range(9222, 9500)
_port_lock = threading.Lock()
_reserved_ports = set()


def port_is_free(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(('127.0.0.1', int(port)))
        return True
    except (OSError, ValueError, OverflowError):
        return False
    finally:
        s.close()


def reserve_port(preferred=None, in_use=()):
    """A free port nobody else in this process has been promised.  Give it back with release_port()."""
    with _port_lock:
        for port in ([int(preferred)] if preferred else []) + list(PORT_RANGE):
            if port in _reserved_ports or port in in_use or not port_is_free(port):
                continue
            _reserved_ports.add(port)
            return port
    raise CdpError(f'No free port between {PORT_RANGE[0]} and {PORT_RANGE[-1]} for the browser (too many profiles are open).')


def release_port(port):
    with _port_lock:
        _reserved_ports.discard(port)


# ---------------------------------------------------------------------------------------------- discovery
def read_devtools_active_port(user_data_dir):
    """(port, browser_ws_path) from <user-data-dir>/DevToolsActivePort, or (None, None).
    Chromium writes this file at start-up and removes it on a clean exit."""
    path = os.path.join(user_data_dir, 'DevToolsActivePort')
    try:
        with open(path, 'r', encoding='utf-8') as f:
            lines = [ln.strip() for ln in f.read().splitlines() if ln.strip()]
        port = int(lines[0])
        ws_path = lines[1] if len(lines) > 1 else None
        if 0 < port < 65536:
            return port, ws_path
    except (OSError, ValueError, IndexError):
        pass
    return None, None


RUNTIME_MARKER = 'ghostcore_run.json'


def write_runtime_marker(user_data_dir, where, pid, ws_path=None, extra=None):
    """What a restarted GhostCore needs to find this browser again: its private line (cdp_pipe: the numbers under which the browser holds our two ends), or its port (Chromium
    writes DevToolsActivePort only when the port is 0).
    `ws_path`: for a port, the browser's own random id, which tells it from any other browser that uses the port later.  A line goes by the process and its start time.
    `extra`: what else it takes to look after the window again (stealth_engine.reattach_profile); never a password."""
    record = dict(extra or {}, pid=pid if isinstance(pid, int) else None, browser=ws_path, started_at=time.time())
    try:
        if isinstance(where, PipeLine):
            record.update(port=None, line=where.record, started=process_started(pid), owner={'pid': os.getpid(), 'started': process_started(os.getpid())})
        else:
            record.update(port=int(where))
        with open(os.path.join(user_data_dir, RUNTIME_MARKER), 'w', encoding='utf-8') as f:
            json.dump(record, f)
    except (OSError, TypeError, ValueError):
        pass


def read_runtime_marker(user_data_dir):
    try:
        with open(os.path.join(user_data_dir, RUNTIME_MARKER), 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def remove_runtime_marker(user_data_dir):
    try:
        os.remove(os.path.join(user_data_dir, RUNTIME_MARKER))
    except OSError:
        pass


def _found(where, pid, lost=''):
    return {'where': where, 'port': where if isinstance(where, int) else None, 'pid': pid, 'lost': lost}


def _find_on_line(marker):
    pid, owner = marker.get('pid'), marker.get('owner') if isinstance(marker.get('owner'), dict) else {}
    if not same_process(pid, marker.get('started')):
        return None                                   # closed; the number may belong to another program by now
    if owner.get('pid') != os.getpid() and same_process(owner.get('pid'), owner.get('started')):
        return _found(None, pid, 'another GhostCore that is still running looks after this window')
    try:
        line = cdp_pipe.take_back(pid, marker['line'])
        with CdpConnection(line, timeout=10) as c:
            c.call('Browser.getVersion')
        return _found(line, pid)
    except CdpError as e:
        return _found(None, pid, str(e))


def find_running_browser(user_data_dir):
    """The live browser that owns this profile folder: {'where', 'port' (None on a private line), 'pid', 'lost'}, or None.  `lost`: it is open, but cannot be talked to
    ('where' is None then), and why.
    Never trusts a file on its own: the port must answer, and the process behind it must be the one on record
    (DevToolsActivePort: same websocket id; marker: same process id), so stale files and reused ports are ignored."""
    port, ws_path = read_devtools_active_port(user_data_dir)
    if port and same_browser_instance(port, ws_path):
        return _found(port, browser_pid(port))
    marker = read_runtime_marker(user_data_dir)
    if isinstance(marker.get('line'), dict):
        return _find_on_line(marker)
    try:
        port, pid = int(marker['port']), marker.get('pid')
    except (ValueError, KeyError, TypeError):
        return None
    if marker.get('browser'):
        return _found(port, browser_pid(port)) if same_browser_instance(port, marker['browser']) else None
    if browser_version_info(port, 1.0) is None:
        return None
    serving = browser_pid(port)
    if isinstance(pid, int):
        if serving is not None and serving != pid:
            return None                              # the port now belongs to a different browser
        if serving is None and not pid_alive(pid):
            return None
    return _found(port, serving if serving is not None else pid)


def remove_devtools_active_port(user_data_dir):
    try:
        os.remove(os.path.join(user_data_dir, 'DevToolsActivePort'))
    except OSError:
        pass


def browser_version_info(port, timeout=1.5):
    """GET /json/version, or None when nothing answers on that port."""
    try:
        with open_local(f'http://127.0.0.1:{int(port)}/json/version', timeout) as r:
            data = json.loads(r.read().decode('utf-8'))
            return data if isinstance(data, dict) else None
    except Exception:
        return None


def browser_ws_url(port, timeout=1.5):
    info = browser_version_info(port, timeout)
    return (info or {}).get('webSocketDebuggerUrl')


def ws_path_of(url):
    """'/devtools/browser/<random id>' of a DevTools address: the browser's identity for as long as it runs."""
    return '/' + url.split('://', 1)[1].split('/', 1)[1] if isinstance(url, str) and '://' in url and '/' in url.split('://', 1)[1] else None


def same_browser_instance(port, ws_path):
    """True when the browser answering on `port` is the one that wrote the DevToolsActivePort file.
    The websocket path contains a random id that changes on every start, so this tells a live profile
    from a stale file whose port has since been taken by something else."""
    url = browser_ws_url(port)
    return bool(url and ws_path and url.endswith(ws_path))


def is_there(where, ws_path=None):
    """Can the browser be talked to?  `ws_path`: for a port, the id of the browser that is meant (the port may have a new owner by now)."""
    if isinstance(where, PipeLine):
        return not where.closed.is_set()
    if not where:
        return False
    return same_browser_instance(where, ws_path) if ws_path else browser_version_info(where, 1.0) is not None


# ---------------------------------------------------------------------------------------------- processes
def pid_alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    if sys.platform == 'win32':
        import ctypes
        SYNCHRONIZE, QUERY_LIMITED = 0x00100000, 0x1000
        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(SYNCHRONIZE | QUERY_LIMITED, False, pid)
        if not handle:
            return False
        try:
            return k32.WaitForSingleObject(handle, 0) == 0x102     # WAIT_TIMEOUT: still running
        finally:
            k32.CloseHandle(handle)
    try:
        done, _ = os.waitpid(pid, os.WNOHANG)                       # reap our own finished child
        if done == pid:
            return False
    except ChildProcessError:
        pass
    except OSError:
        pass
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def process_started(pid):
    """When this process began, as a number that only means something compared with itself; None when it is not there.  Windows hands out process numbers again quickly:
    the number together with this tells a process from a later one."""
    if not isinstance(pid, int) or pid <= 0:
        return None
    if sys.platform == 'win32':
        import ctypes
        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(0x1000, False, pid)               # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        try:
            times = (ctypes.c_ulonglong * 4)()                     # created, ended, in the kernel, in the program
            at = [ctypes.byref(times, 8 * i) for i in range(4)]
            return int(times[0]) if k32.GetProcessTimes(handle, *at) else None
        finally:
            k32.CloseHandle(handle)
    try:
        with open(f'/proc/{pid}/stat', 'rb') as f:
            return int(f.read().rsplit(b')', 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def same_process(pid, started):
    return started is not None and pid_alive(pid) and process_started(pid) == started


def close_politely(pid):
    """Ask a program to close, the way a click on its X does (for a browser that cannot be reached over DevTools any more)."""
    if not isinstance(pid, int) or pid <= 0:
        return
    try:
        if sys.platform == 'win32':
            subprocess.run(['taskkill', '/PID', str(pid)], capture_output=True, timeout=10)
        else:
            import signal
            os.kill(pid, signal.SIGTERM)
    except Exception:
        pass


def kill_process_tree(pid):
    """Last resort. Force-ends the process and its children."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        if sys.platform == 'win32':
            subprocess.run(['taskkill', '/F', '/PID', str(pid), '/T'], capture_output=True, timeout=10)
        else:
            import signal
            os.kill(pid, signal.SIGKILL)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------------------------- connection
class _Socket:
    """A DevTools port, over its websocket."""

    def __init__(self, port):
        if _ws_connect is None:
            raise CdpError("The 'websockets' package (version 12 or newer) is required: pip install -r requirements.txt")
        url = browser_ws_url(port, timeout=3)
        if not url:
            raise CdpError(f"No browser is answering on DevTools port {port}.")
        self.number = itertools.count(1).__next__
        try:
            # entered like a "with" block by hand, because newer versions of websockets only hand out the connection that way
            self._opened = _ws_connect(url, max_size=None, open_timeout=5, ping_interval=None, **ws_no_proxy(_ws_connect))
            self._ws = self._opened.__enter__()
        except Exception as exc:
            raise CdpError(f"Could not open the DevTools connection: {exc}") from exc

    def post(self, message):
        try:
            self._ws.send(json.dumps(message))
        except Exception as exc:
            raise CdpError(f'DevTools connection closed: {exc}') from exc

    def next(self, wait):
        try:
            return json.loads(self._ws.recv(timeout=wait))
        except TimeoutError:
            raise
        except Exception as exc:
            raise CdpError(f'DevTools connection closed: {exc}') from exc

    def close(self):
        try:
            self._opened.__exit__(None, None, None)
        except Exception:
            pass


class _OnLine:
    """The same over a private line, which it shares with the other parts of GhostCore: only the answers to our own commands come here."""

    def __init__(self, line):
        if line.closed.is_set():
            raise CdpError('The browser is closed.')
        self._line, self._inbox, self.number = line, queue.SimpleQueue(), line.number

    def post(self, message):
        self._line.post(message, self._inbox.put)

    def next(self, wait):
        try:
            message = self._inbox.get(timeout=wait)
        except queue.Empty as exc:
            raise TimeoutError from exc
        if message is None:
            raise CdpError('DevTools connection closed: the browser has ended.')
        return message

    def close(self):
        pass


class CdpConnection:
    """Browser-level DevTools commands, one after the other. Use as a context manager."""

    def __init__(self, where, timeout=10):
        self.timeout = timeout
        self._talk = _OnLine(where) if isinstance(where, PipeLine) else _Socket(where)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self._talk.close()

    def send_many(self, calls, timeout=None, session=None):
        """Pipeline several (method, params) calls and return a list of ('ok', result) or ('err', message).  `session`: of a page or worker, not of the browser itself."""
        deadline = time.time() + (timeout or self.timeout)
        ids = []
        for method, params in calls:
            ids.append(self._talk.number())
            self._talk.post({'id': ids[-1], 'method': method, 'params': params or {}, **({'sessionId': session} if session else {})})
        results = {}
        while len(results) < len(ids):
            remaining = deadline - time.time()
            if remaining <= 0:
                raise CdpError('Timed out waiting for the browser.')
            try:
                msg = self._talk.next(remaining)
            except TimeoutError as exc:
                raise CdpError('Timed out waiting for the browser.') from exc
            if msg.get('id') in ids:
                if 'error' in msg:
                    results[msg['id']] = ('err', msg['error'].get('message', 'error'))
                else:
                    results[msg['id']] = ('ok', msg.get('result', {}))
        return [results[i] for i in ids]

    def call(self, method, params=None, timeout=None, session=None):
        kind, value = self.send_many([(method, params)], timeout, session)[0]
        if kind == 'err':
            raise CdpError(f'{method}: {value}')
        return value


# ---------------------------------------------------------------------------------------------- high level
def browser_pid(where):
    """PID of the browser process, via SystemInfo.getProcessInfo. None if unavailable."""
    try:
        with CdpConnection(where, timeout=4) as c:
            info = c.call('SystemInfo.getProcessInfo').get('processInfo', [])
        for p in info:
            if p.get('type') == 'browser' and isinstance(p.get('id'), int):
                return p['id']
    except Exception:
        pass
    return None


def belongs_to_profile(pid, command_line, expected_pid, user_data_dir):
    """Is the browser with this pid / command line the one that was started for `user_data_dir`?  True / False, None when it cannot be told.
    The pid alone is not enough to say no: started from an administrator window, Chromium starts itself again with normal rights."""
    if isinstance(pid, int) and isinstance(expected_pid, int) and pid == expected_pid:
        return True
    if command_line and user_data_dir:
        norm = lambda v: str(v).replace('"', '').replace('/', '\\').rstrip('\\').lower()
        return norm(user_data_dir) in norm(command_line)
    if isinstance(pid, int) and isinstance(expected_pid, int):
        return False
    return None


def browser_command_line(where):
    """The switches the browser was started with ('' when it does not say)."""
    try:
        with CdpConnection(where, timeout=15) as c:
            return str(c.call('SystemInfo.getInfo').get('commandLine') or '')
    except Exception:
        return ''


def _closed_at_once(code):
    return CdpError('The browser closed right after it was started'
                    + (f' (code {code})' if code else ': this profile is probably open already in a window that GhostCore did not start; close that window first') + '.')


def wait_for_browser(where, proc, user_data_dir, timeout=30.0):
    """Wait until the browser that was just started answers; returns {'pid', 'ws_path'}.
    Raises CdpError with a sentence for the person when it never does, or when the port belongs to another browser."""
    if isinstance(where, PipeLine):
        try:
            with CdpConnection(where, timeout=timeout) as c:
                c.call('Browser.getVersion')
            return {'pid': proc.pid, 'ws_path': None}
        except CdpError:
            if not where.closed.wait(0.2):
                raise CdpError(f'The browser did not answer within {timeout:.0f} seconds.') from None
        try:
            raise _closed_at_once(proc.wait(timeout=3))
        except subprocess.TimeoutExpired:
            raise CdpError('The browser cut its line to GhostCore right after it was started.') from None
    port = where
    deadline = time.time() + timeout
    while time.time() < deadline:
        url = browser_ws_url(port, 1.0)
        if url:
            pid = browser_pid(port)
            mine = belongs_to_profile(pid, '', proc.pid, None)
            if mine is not True and pid is not None:
                mine = belongs_to_profile(pid, browser_command_line(port), proc.pid, user_data_dir)
            if mine is False:
                raise CdpError(f'Port {port} is used by another browser. Close it, then start the profile again.')
            return {'pid': pid if isinstance(pid, int) else proc.pid, 'ws_path': ws_path_of(url)}
        code = proc.poll()
        if code is not None:
            time.sleep(1.0)                       # it may have started itself again (see belongs_to_profile): look once more
            if browser_ws_url(port, 1.0):
                continue
            raise _closed_at_once(code)
        time.sleep(0.15)
    raise CdpError(f'The browser did not answer within {timeout:.0f} seconds.')


def open_window(where, url, timeout=40.0):
    """The first window of a browser that was started without one."""
    with CdpConnection(where, timeout=timeout) as c:
        c.call('Target.createTarget', {'url': url, 'newWindow': True})


def close_browser(where, pid=None, timeout=10.0, log=None):
    """Ask the browser to shut itself down (Browser.close) so cookies, local storage and the session are flushed.
    Waits up to `timeout` seconds. Returns True when the browser is gone, False when it is still running."""
    say = log or (lambda m: None)
    try:
        with CdpConnection(where, timeout=4) as c:
            try:
                c.call('Browser.close', timeout=3)
            except CdpError:
                pass                                                  # (it may be gone before it has answered)
    except CdpError as exc:
        say(f'Browser.close not delivered: {exc}')
    return wait_until_gone(where, pid, timeout)


def wait_until_gone(where, pid, timeout):
    deadline = time.time() + timeout
    while time.time() < deadline:
        gone = (not pid_alive(pid)) if isinstance(pid, int) and pid > 0 else not is_there(where)
        if gone:
            return True
        time.sleep(0.15)
    return False

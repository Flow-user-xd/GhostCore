"""Small synchronous DevTools (CDP) helpers used by the server: find a running profile's browser, ask it to
close politely, and talk to it for cookie work.

Nothing here enables Runtime or touches page content. Only browser-level methods are used
(Browser.close, Storage.*, SystemInfo.getProcessInfo, Target.getTargets).
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

try:
    from websockets.sync.client import connect as _ws_connect
except Exception:                                                     # websockets missing or too old
    _ws_connect = None


class CdpError(Exception):
    pass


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


def write_runtime_marker(user_data_dir, port, pid):
    """GhostCore starts browsers on a fixed, well-known debugging port (so Puppeteer or Playwright can attach), and
    Chromium only writes DevToolsActivePort when the port is 0. This marker lets a restarted GhostCore find them again."""
    try:
        with open(os.path.join(user_data_dir, RUNTIME_MARKER), 'w', encoding='utf-8') as f:
            json.dump({'port': int(port), 'pid': pid if isinstance(pid, int) else None, 'started_at': time.time()}, f)
    except OSError:
        pass


def remove_runtime_marker(user_data_dir):
    try:
        os.remove(os.path.join(user_data_dir, RUNTIME_MARKER))
    except OSError:
        pass


def find_running_browser(user_data_dir):
    """The live browser that owns this profile folder, as {'port', 'pid'}, or None.
    Never trusts a file on its own: the port must answer, and the process behind it must be the one on record
    (DevToolsActivePort: same websocket id; marker: same process id), so stale files and reused ports are ignored."""
    port, ws_path = read_devtools_active_port(user_data_dir)
    if port and same_browser_instance(port, ws_path):
        return {'port': port, 'pid': browser_pid(port)}
    try:
        with open(os.path.join(user_data_dir, RUNTIME_MARKER), 'r', encoding='utf-8') as f:
            marker = json.load(f)
        port, pid = int(marker['port']), marker.get('pid')
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if browser_version_info(port, 1.0) is None:
        return None
    serving = browser_pid(port)
    if isinstance(pid, int):
        if serving is not None and serving != pid:
            return None                              # the port now belongs to a different browser
        if serving is None and not pid_alive(pid):
            return None
    return {'port': port, 'pid': serving if serving is not None else pid}


def remove_devtools_active_port(user_data_dir):
    try:
        os.remove(os.path.join(user_data_dir, 'DevToolsActivePort'))
    except OSError:
        pass


def browser_version_info(port, timeout=1.5):
    """GET /json/version, or None when nothing answers on that port."""
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{int(port)}/json/version', timeout=timeout) as r:
            data = json.loads(r.read().decode('utf-8'))
            return data if isinstance(data, dict) else None
    except Exception:
        return None


def browser_ws_url(port, timeout=1.5):
    info = browser_version_info(port, timeout)
    return (info or {}).get('webSocketDebuggerUrl')


def same_browser_instance(port, ws_path):
    """True when the browser answering on `port` is the one that wrote the DevToolsActivePort file.
    The websocket path contains a random id that changes on every start, so this tells a live profile
    from a stale file whose port has since been taken by something else."""
    url = browser_ws_url(port)
    return bool(url and ws_path and url.endswith(ws_path))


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
class CdpConnection:
    """One browser-level DevTools websocket. Use as a context manager."""

    def __init__(self, port, timeout=10):
        if _ws_connect is None:
            raise CdpError("The 'websockets' package (version 12 or newer) is required: pip install -r requirements.txt")
        url = browser_ws_url(port, timeout=3)
        if not url:
            raise CdpError(f"No browser is answering on DevTools port {port}.")
        self.port = int(port)
        self.timeout = timeout
        self._id = 0
        try:
            self.ws = _ws_connect(url, max_size=None, open_timeout=5, ping_interval=None)
        except Exception as exc:
            raise CdpError(f"Could not open the DevTools connection: {exc}") from exc

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass

    def send_many(self, calls, timeout=None):
        """Pipeline several (method, params) calls and return a list of ('ok', result) or ('err', message)."""
        deadline = time.time() + (timeout or self.timeout)
        ids = []
        for method, params in calls:
            self._id += 1
            ids.append(self._id)
            self.ws.send(json.dumps({'id': self._id, 'method': method, 'params': params or {}}))
        results = {}
        while len(results) < len(ids):
            remaining = deadline - time.time()
            if remaining <= 0:
                raise CdpError('Timed out waiting for the browser.')
            try:
                raw = self.ws.recv(timeout=remaining)
            except TimeoutError as exc:
                raise CdpError('Timed out waiting for the browser.') from exc
            except Exception as exc:
                raise CdpError(f'DevTools connection closed: {exc}') from exc
            msg = json.loads(raw)
            if msg.get('id') in ids:
                if 'error' in msg:
                    results[msg['id']] = ('err', msg['error'].get('message', 'error'))
                else:
                    results[msg['id']] = ('ok', msg.get('result', {}))
        return [results[i] for i in ids]

    def call(self, method, params=None, timeout=None):
        kind, value = self.send_many([(method, params)], timeout)[0]
        if kind == 'err':
            raise CdpError(f'{method}: {value}')
        return value


# ---------------------------------------------------------------------------------------------- high level
def browser_pid(port):
    """PID of the browser process, via SystemInfo.getProcessInfo. None if unavailable."""
    try:
        with CdpConnection(port, timeout=4) as c:
            info = c.call('SystemInfo.getProcessInfo').get('processInfo', [])
        for p in info:
            if p.get('type') == 'browser' and isinstance(p.get('id'), int):
                return p['id']
    except Exception:
        pass
    return None


def close_browser(port, pid=None, timeout=10.0, log=None):
    """Ask the browser to shut itself down (Browser.close) so cookies, local storage and the session are flushed.
    Waits up to `timeout` seconds. Returns True when the browser is gone, False when it is still running."""
    say = log or (lambda m: None)
    try:
        with CdpConnection(port, timeout=4) as c:
            c.ws.send(json.dumps({'id': 1, 'method': 'Browser.close'}))
            try:
                c.ws.recv(timeout=3)
            except Exception:
                pass
    except CdpError as exc:
        say(f'Browser.close not delivered: {exc}')
    deadline = time.time() + timeout
    while time.time() < deadline:
        gone = (not pid_alive(pid)) if isinstance(pid, int) and pid > 0 else (browser_version_info(port, 0.5) is None)
        if gone:
            return True
        time.sleep(0.15)
    return False

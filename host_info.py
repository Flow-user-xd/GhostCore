"""What this PC really is, as the real browser sees it.

profile_rules needs a few facts about the machine GhostCore runs on, because a profile may never claim more than that machine is:
threads (navigator.hardwareConcurrency), memory (navigator.deviceMemory), the screen and its Windows scale, the Windows version
and its Client-Hints platform version (19.0.0 on Windows 11 24H2, 10.0.0 on Windows 10 ...).

The browser is the only reliable source for those (it applies Chrome's own rounding), so GhostCore opens the bundled Chromium once,
untouched, for about three seconds, reads them, and stores them in host_snapshot.json next to the program.  The snapshot is taken
again when the Chromium version, the Windows build or the main screen (size, Windows scale) changes, and on request (POST /api/host/refresh,
or delete the file).
If the browser cannot be started, the values come from the operating system instead (threads, memory, Windows build) and the
fields only the browser knows (screen, scale, platformVersion) stay empty, so the rules that need them are skipped.

GHOSTCORE_HOST_SNAPSHOT=0 turns the browser run off (system values only).
GHOSTCORE_HOST_LIMITS=0 stops profiles from being limited to this PC (not recommended).
"""
import json
import locale
import logging
import os
import platform
import shutil
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import profile_rules

logger = logging.getLogger('ghostcore.host')

HERE = os.path.dirname(os.path.abspath(__file__))
SNAPSHOT_FILE = os.environ.get('GHOSTCORE_HOST_SNAPSHOT_FILE') or os.path.join(HERE, 'host_snapshot.json')
SNAPSHOT_VERSION = 1

_PAGE = b'''<!doctype html><meta charset=utf-8><title>GhostCore host check</title><body>GhostCore is reading this PC's real values (a few seconds)...<script>
(async () => {
  const o = {};
  try {
    const n = navigator;
    o.threads = n.hardwareConcurrency; o.deviceMemory = n.deviceMemory;
    o.screen = [screen.width, screen.height]; o.avail = [screen.availWidth, screen.availHeight]; o.dpr = window.devicePixelRatio;
    o.ua = n.userAgent; o.platform = n.platform;
    try { o.uad = await n.userAgentData.getHighEntropyValues(['platformVersion', 'architecture', 'bitness', 'wow64', 'uaFullVersion']); o.uadPlatform = n.userAgentData.platform; } catch (e) { o.uadError = String(e); }
    try { const c = document.createElement('canvas'); const gl = c.getContext('webgl'); const x = gl.getExtension('WEBGL_debug_renderer_info');
          o.gl = { vendor: gl.getParameter(x.UNMASKED_VENDOR_WEBGL), renderer: gl.getParameter(x.UNMASKED_RENDERER_WEBGL) }; } catch (e) { o.glError = String(e); }
    try { const a = await n.gpu.requestAdapter(); const i = a.info || (a.requestAdapterInfo && await a.requestAdapterInfo()); o.webgpu = { vendor: i.vendor, architecture: i.architecture }; } catch (e) { o.webgpuError = String(e); }
  } catch (e) { o.error = String(e); }
  await fetch('/result', { method: 'POST', body: JSON.stringify(o) });
})();
</script>'''

_lock = threading.RLock()
_cache = None
_inflight = None


# ---------------------------------------------------------------------------------------------------------------------
# system values (no browser)
# ---------------------------------------------------------------------------------------------------------------------
def _physical_memory_gb():
    try:
        if os.name == 'nt':
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong), ('ullTotalPhys', ctypes.c_ulonglong),
                            ('ullAvailPhys', ctypes.c_ulonglong), ('ullTotalPageFile', ctypes.c_ulonglong),
                            ('ullAvailPageFile', ctypes.c_ulonglong), ('ullTotalVirtual', ctypes.c_ulonglong),
                            ('ullAvailVirtual', ctypes.c_ulonglong), ('sullAvailExtendedVirtual', ctypes.c_ulonglong)]
            st = MEMORYSTATUSEX()
            st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
            return st.ullTotalPhys / float(1 << 30)
        return os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / float(1 << 30)
    except Exception:
        return None


def _windows_name():
    """'Windows 11' / 'Windows 10' from the build number, None when this is not Windows."""
    if os.name != 'nt':
        return None
    try:
        return 'Windows 11' if sys.getwindowsversion().build >= 22000 else 'Windows 10'
    except Exception:
        return None


def desktop_key():
    """The main screen as Windows sees it right now, as a short text that changes with its size or the Windows scale ('' when unknown).
    Costs nothing, so it can be asked at every start of a profile."""
    if os.name != 'nt':
        return ''
    try:
        import ctypes
        user32 = ctypes.windll.user32
        return '%dx%d at %d' % (user32.GetSystemMetrics(0), user32.GetSystemMetrics(1), user32.GetDpiForSystem())
    except Exception:
        return ''


def installed_voices():
    """This PC's voices for reading aloud as its browser lists them: [(name, 'de-DE')], the default one first.  They stand in the registry; the browser prefers the newer of two
    places.  None when nobody can say (not Windows, or the registry looks different)."""
    try:
        import winreg
    except ImportError:
        return None

    def value(key, name):
        try:
            return str(winreg.QueryValueEx(key, name)[0])
        except OSError:
            return ''

    def tag(number):                       # '409' is en-US
        try:
            return locale.windows_locale.get(int(number.split(';')[0], 16), '').replace('_', '-')
        except ValueError:
            return ''

    reading = winreg.KEY_READ | winreg.KEY_WOW64_64KEY                # (the browser's own view, also from a 32-bit Python)
    for place in (r'SOFTWARE\Microsoft\Speech_OneCore\Voices', r'SOFTWARE\Microsoft\Speech\Voices'):
        found, default = [], ''
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, place + r'\Tokens', 0, reading) as tokens:
                for n in range(winreg.QueryInfoKey(tokens)[0]):
                    token = winreg.EnumKey(tokens, n)
                    with winreg.OpenKey(tokens, token) as voice, winreg.OpenKey(voice, 'Attributes') as about:
                        if value(voice, ''):
                            found.append((token.lower(), value(voice, ''), tag(value(about, 'Language'))))
            for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    with winreg.OpenKey(root, place, 0, reading) as key:
                        default = default or value(key, 'DefaultTokenId').rsplit('\\', 1)[-1].lower()
                except OSError:
                    continue
        except OSError:
            continue
        return [(name, language) for _token, name, language in sorted(found, key=lambda f: f[0] != default)]
    return None


def system_values():
    mem = _physical_memory_gb()
    return {
        'source': 'system',
        'threads': os.cpu_count() or None,
        'deviceMemory': profile_rules.device_memory(mem) if mem else None,
        'screen': None, 'avail': None, 'dpr': None,
        'os': _windows_name(),
        'platformVersion': None,
        'gpu': None,
        'windowsBuild': platform.version(),
        'capturedAt': None,
    }


# ---------------------------------------------------------------------------------------------------------------------
# the browser run
# ---------------------------------------------------------------------------------------------------------------------
class _Handler(BaseHTTPRequestHandler):
    result = None

    def log_message(self, *a):
        pass

    def do_GET(self):
        body = _PAGE if self.path.split('?')[0] in ('/', '/index.html') else b''
        self.send_response(200 if body else 404)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        try:
            n = min(int(self.headers.get('Content-Length', 0) or 0), 65536)
            self.server.result = json.loads(self.rfile.read(n) or b'{}')
        except Exception:
            self.server.result = {'error': 'unreadable result'}
        self.send_response(200)
        self.send_header('Content-Length', '2')
        self.end_headers()
        self.wfile.write(b'ok')


def _kill_tree(proc):
    try:
        if os.name == 'nt':
            subprocess.run(['taskkill', '/F', '/T', '/PID', str(proc.pid)], capture_output=True, timeout=15)
        else:
            proc.kill()
    except Exception:
        pass


def _chrome_key(chrome_path):
    try:
        import stealth_engine
        return str(stealth_engine.get_installed_chromium_version()[1] or '')
    except Exception:
        try:
            return str(int(os.path.getmtime(chrome_path)))
        except Exception:
            return ''


class PageServer(ThreadingHTTPServer):
    """Shows a page of ours to a browser on this PC, on a port of its own.  On Windows Python's usual setting would let any other program share that port."""
    daemon_threads = True
    allow_reuse_address = not hasattr(socket, 'SO_EXCLUSIVEADDRUSE')

    def server_bind(self):
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        socketserver.TCPServer.server_bind(self)                              # (HTTPServer's own version also asks DNS for this PC's name, which can take seconds)
        self.server_name, self.server_port = self.server_address[:2]


def _run_browser(chrome_path, timeout=30):
    """Open the untouched browser on a local page, return the dict the page posted (or None)."""
    srv = PageServer(('127.0.0.1', 0), _Handler)
    srv.result = None
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    tmp = tempfile.mkdtemp(prefix='gc_host_')
    args = [chrome_path, '--user-data-dir=' + os.path.join(tmp, 'ud'), '--no-first-run', '--no-default-browser-check',
            '--disable-extensions', '--disable-sync', '--disable-background-networking', '--window-size=640,420',
            '--window-position=0,0']
    if os.name == 'nt':
        args.append('--start-minimized')
    args.append('http://127.0.0.1:%d/' % srv.server_address[1])
    proc = None
    try:
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith('GHOSTCORE_')}       # (the access token can be in there)
        proc = subprocess.Popen(args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        t0 = time.time()
        while time.time() - t0 < timeout and srv.result is None:
            if proc.poll() is not None and srv.result is None:
                time.sleep(0.5)          # the launcher process may exit while the browser keeps running
                if srv.result is None and proc.returncode not in (0, None):
                    break
            time.sleep(0.2)
        return srv.result
    finally:
        if proc is not None:
            _kill_tree(proc)
        srv.shutdown()
        if os.name != 'nt':
            subprocess.run(['pkill', '-f', tmp], check=False)
        time.sleep(0.5)
        shutil.rmtree(tmp, ignore_errors=True)


def _from_browser(raw, chrome_key):
    """The host dict from what the page posted; None when the page did not see enough to trust."""
    if not isinstance(raw, dict) or not raw.get('threads') or not raw.get('screen'):
        return None
    uad = raw.get('uad') or {}
    pv = uad.get('platformVersion') if raw.get('uadPlatform') == 'Windows' else None
    win = None
    if pv:
        try:
            win = 'Windows 11' if int(str(pv).split('.')[0]) >= 13 else 'Windows 10'
        except ValueError:
            win = None
    if win is None:
        win = _windows_name()
    dpr = round(float(raw.get('dpr') or 1.0), 2)
    out = system_values()
    out.update({
        'source': 'browser',
        'threads': int(raw['threads']),
        'deviceMemory': raw.get('deviceMemory') if isinstance(raw.get('deviceMemory'), (int, float)) else out['deviceMemory'],
        'screen': [int(raw['screen'][0]), int(raw['screen'][1])],
        'avail': [int(x) for x in raw['avail']] if raw.get('avail') else None,
        'dpr': dpr,
        'os': win,
        'platformVersion': pv,
        'gpu': {'webgl': raw.get('gl'), 'webgpu': raw.get('webgpu')},
        'chrome': chrome_key,
        'desktop': desktop_key(),
        'capturedAt': time.strftime('%Y-%m-%d %H:%M:%S'),
    })
    if isinstance(out['deviceMemory'], float) and out['deviceMemory'].is_integer():
        out['deviceMemory'] = int(out['deviceMemory'])
    return out


# ---------------------------------------------------------------------------------------------------------------------
# cache
# ---------------------------------------------------------------------------------------------------------------------
def _same_desktop(stored):
    now = desktop_key()
    return not now or stored == now


def _read_file(chrome_key):
    try:
        with open(SNAPSHOT_FILE, 'r', encoding='utf-8') as f:
            doc = json.load(f)
        if doc.get('version') != SNAPSHOT_VERSION:
            return None
        if doc.get('chrome') != chrome_key or doc.get('windowsBuild') != platform.version() or not _same_desktop(doc.get('desktop')):
            return None
        h = doc.get('host')
        return h if isinstance(h, dict) and h.get('threads') else None
    except Exception:
        return None


def _write_file(host, chrome_key):
    try:
        tmp = SNAPSHOT_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'version': SNAPSHOT_VERSION, 'chrome': chrome_key, 'windowsBuild': platform.version(), 'desktop': desktop_key(), 'host': host}, f, indent=1)
        os.replace(tmp, SNAPSHOT_FILE)
    except Exception as e:
        logger.warning('[Host] could not store %s: %s', SNAPSHOT_FILE, e)


def capture(chrome_path):
    """Run the browser and store the result; returns the host dict (source 'browser') or None."""
    if os.environ.get('GHOSTCORE_HOST_SNAPSHOT', '1') == '0' or not chrome_path or not os.path.exists(chrome_path):
        return None
    key = _chrome_key(chrome_path)
    try:
        raw = _run_browser(chrome_path)
    except Exception as e:
        logger.warning('[Host] could not run the browser to read this PC: %s', e)
        return None
    host = _from_browser(raw, key)
    if host is None:
        logger.warning('[Host] the browser did not report this PC (%s); using the system values', (raw or {}).get('error', 'no answer'))
        return None
    _write_file(host, key)
    logger.info('[Host] this PC: %d threads, %s GB memory, screen %dx%d at %s%%, %s%s', host['threads'], host['deviceMemory'],
                host['screen'][0], host['screen'][1], int(round(host['dpr'] * 100)), host['os'],
                (' (platformVersion %s)' % host['platformVersion']) if host['platformVersion'] else '')
    return host


def current(chrome_path=None, wait=0.0):
    """The host dict: the stored snapshot, else (while a background capture is running, waiting up to `wait` seconds for it) the
    system values.  Never raises."""
    global _cache
    with _lock:
        if _cache is not None and _cache.get('source') == 'browser' and _same_desktop(_cache.get('desktop')):
            return dict(_cache)
    key = _chrome_key(chrome_path) if chrome_path else ''
    h = _read_file(key) if chrome_path else None
    if h is None and chrome_path is None:
        try:
            with open(SNAPSHOT_FILE, 'r', encoding='utf-8') as f:
                h = (json.load(f) or {}).get('host')
        except Exception:
            h = None
    if h:
        with _lock:
            _cache = dict(h, desktop=desktop_key())
        return dict(h)
    t = _inflight
    if t is not None and wait > 0:
        t.join(wait)
        with _lock:
            if _cache is not None and _cache.get('source') == 'browser':
                return dict(_cache)
    return system_values()


def refresh(chrome_path):
    """Take the snapshot again now (blocking)."""
    global _cache
    h = capture(chrome_path)
    with _lock:
        _cache = h
    return dict(h) if h else system_values()


def start_background(chrome_path):
    """At server start and before a profile starts: when there is no valid snapshot (or the main screen is another one now), take one in the background."""
    global _inflight, _cache
    if os.environ.get('GHOSTCORE_HOST_SNAPSHOT', '1') == '0' or not chrome_path or not os.path.exists(chrome_path):
        return None
    key = _chrome_key(chrome_path)
    h = _read_file(key)
    if h:
        with _lock:
            _cache = dict(h, desktop=desktop_key())
        return None

    def work():
        global _cache
        got = capture(chrome_path)
        with _lock:
            if got:
                _cache = got

    with _lock:
        if _inflight is not None and _inflight.is_alive():
            return _inflight
        _inflight = threading.Thread(target=work, name='ghostcore-host-snapshot', daemon=True)
        _inflight.start()
        return _inflight


def pending():
    """True while the first browser read of this PC is still running."""
    t = _inflight
    return bool(t is not None and t.is_alive())


def invalidate():
    """Forget the stored snapshot (the browser was replaced); the next start_background() / refresh() takes a new one."""
    global _cache
    with _lock:
        _cache = None
    try:
        os.remove(SNAPSHOT_FILE)
    except OSError:
        pass


def limits(chrome_path=None, wait=0.0):
    """The host values profile_rules applies as limits, or None when GHOSTCORE_HOST_LIMITS=0 (profiles may then claim hardware this
    PC does not have; a website can notice that with a thread-count measurement)."""
    if os.environ.get('GHOSTCORE_HOST_LIMITS', '1') == '0':
        return None
    return current(chrome_path, wait=wait)


def platform_version_for(os_claim, host=None):
    """Client-Hints platformVersion for a Windows claim.  When the claim is this PC's own system the real value is used; a Windows
    10 claim is always 10.0.0; a Windows 11 claim on some other host (only in test setups) gets 15.0.0."""
    host = host or {}
    if host.get('platformVersion') and host.get('os') == os_claim:
        return str(host['platformVersion'])
    return '10.0.0' if os_claim == 'Windows 10' else '15.0.0'


def avail_inset(os_claim, host=None):
    """(left/right, top/bottom) in CSS pixels that the taskbar takes from the screen the profile reports (screen.width - screen.availWidth,
    screen.height - screen.availHeight).  When the claim is this PC's own system and the real browser reported a plausible bottom taskbar the
    real value is used (Windows 11 here: 48); otherwise the usual taskbar of the claimed system (Windows 10: 40, Windows 11: 48)."""
    host = host or {}
    default = (0, 40) if os_claim == 'Windows 10' else (0, 48)
    screen, avail = host.get('screen'), host.get('avail')
    if host.get('os') == os_claim and screen and avail and len(screen) == 2 and len(avail) == 2:
        dw, dh = int(screen[0]) - int(avail[0]), int(screen[1]) - int(avail[1])
        if dw == 0 and 0 <= dh <= 120:          # a taskbar at the bottom (or hidden); one at a side has no known side here
            return (0, dh)
    return default


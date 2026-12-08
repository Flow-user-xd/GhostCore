#!/usr/bin/env python3
"""
GhostCore leak audit.

Starts a real Chromium through the real launch path (stealth_engine.launch_stealth_profile -> local bridge -> a fake
upstream proxy) and checks, from the proxy's side, what actually left the browser:

  * every host name reaches the proxy as a NAME (so DNS is done by the proxy, never on this computer),
  * IPv6 literals and WebSocket tunnels go through the proxy as well,
  * a plain navigation to a non-loopback address on this machine goes through the proxy, not directly,
  * WebRTC (with a STUN server configured) exposes no local or public IP address,
  * (Linux) the browser process tree opens no direct, non-loopback TCP/UDP connection at all,
  * the bridge's own login never reaches the upstream proxy.

It runs the whole scenario twice: once with an HTTP upstream proxy and once with a SOCKS5 upstream proxy.
No real proxy and no network are needed: names under ".test" cannot resolve locally, so a page that loads proves
the proxy did the resolving.

Usage:  python tests/leak_audit/run.py --chromium /path/to/chrome   (or set GHOSTCORE_CHROMIUM_PATH)
Needs:  pip install websockets   (already in requirements.txt)
Exit code 0 = no leak found, 1 = at least one check failed, 2 = could not run.
"""
import argparse
import base64
import json
import os
import re
import shutil
import socket
import struct
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))

UP_USER, UP_PASS = 'upstream-user', 'upstream-pass-do-not-print'

PAGE = r'''<!doctype html><meta charset="utf-8"><title>leak</title>
<link rel="dns-prefetch" href="//prefetch.leak.test"><link rel="preconnect" href="http://preconnect.leak.test">
<script>
window.__results = {}; window.__done = false;
const R = window.__results;
function ok(p) { return p.then(() => 'ok', e => 'err:' + String(e).slice(0, 60)); }
(async () => {
  R.fetch = await ok(fetch('http://img.leak.test/a.png', { mode: 'no-cors' }));
  R.pixel = await new Promise(r => { const i = new Image(); i.onload = () => r('ok'); i.onerror = () => r('err'); i.src = 'http://pixel.leak.test/p.gif'; setTimeout(() => r('timeout'), 4000); });
  R.ipv6 = await ok(fetch('http://[2001:db8::1]:8081/v6', { mode: 'no-cors' }));
  R.worker = await new Promise(r => {
    try {
      const w = new Worker(URL.createObjectURL(new Blob(["fetch('http://worker.leak.test/w',{mode:'no-cors'}).then(()=>postMessage('ok'),e=>postMessage('err'))"])));
      w.onmessage = e => r(e.data); w.onerror = () => r('err'); setTimeout(() => r('timeout'), 5000);
    } catch (e) { r('err:' + e); }
  });
  R.websocket = await new Promise(r => { try { const s = new WebSocket('ws://ws.leak.test:8082/'); s.onopen = () => r('open'); s.onerror = () => r('error'); s.onclose = () => r('closed'); setTimeout(() => r('timeout'), 5000); } catch (e) { r('err:' + e); } });
  const cands = [];
  try {
    const pc = new RTCPeerConnection({ iceServers: [{ urls: 'stun:stun.l.google.com:19302' }] });
    pc.createDataChannel('x');
    pc.onicecandidate = e => { if (e.candidate) cands.push(e.candidate.candidate); };
    await pc.setLocalDescription(await pc.createOffer());
    await new Promise(r => setTimeout(r, 4000));
    R.sdp = (pc.localDescription.sdp.match(/^c=.*$/mg) || []);
    pc.close();
  } catch (e) { R.rtcError = String(e); }
  R.candidates = cands;
  window.__done = true;
})();
</script>'''


def html_response(body_text, ctype='text/html'):
    body = body_text.encode()
    return (b'HTTP/1.1 200 OK\r\nContent-Type: ' + ctype.encode() + b'\r\nContent-Length: ' + str(len(body)).encode() +
            b'\r\nConnection: close\r\n\r\n' + body)


def read_head(conn):
    data = b''
    conn.settimeout(5)
    while b'\r\n\r\n' not in data:
        chunk = conn.recv(4096)
        if not chunk:
            break
        data += chunk
    return data


class Upstream:
    """A fake upstream proxy.  `events` is a list of dicts: {kind: 'connect'|'http'|'socks', host, port, ...}."""

    def __init__(self, kind):
        self.kind, self.events, self.auth_headers = kind, [], []
        self.srv = socket.socket()
        self.srv.bind(('127.0.0.1', 0))
        self.srv.listen(64)
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._safe, args=(c,), daemon=True).start()

    def _safe(self, c):
        try:
            (self._serve_http if self.kind == 'http' else self._serve_socks)(c)
        except (OSError, ValueError, IndexError):
            pass
        finally:
            try:
                c.close()
            except OSError:
                pass

    def _answer(self, head):
        path = head.split(b' ')[1].decode('latin1') if head.count(b' ') >= 1 else '/'
        if path.endswith('/page') or path == '/page':
            return html_response(PAGE)
        return html_response('ok', 'text/plain')

    # ---- HTTP upstream
    def _serve_http(self, c):
        c.settimeout(5)
        first = c.recv(4096)
        if not first.startswith((b'CONNECT', b'GET', b'POST', b'HEAD')):
            c.sendall(b'HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n')        # answers the bridge's protocol probe
            return
        head = first
        while b'\r\n\r\n' not in head:
            more = c.recv(4096)
            if not more:
                break
            head += more
        for line in head.split(b'\r\n'):
            if line.lower().startswith(b'proxy-authorization:'):
                self.auth_headers.append(line.split(b':', 1)[1].strip().decode('latin1'))
        line1 = head.split(b'\r\n')[0].decode('latin1')
        method, target = line1.split(' ')[0], line1.split(' ')[1]
        if method == 'CONNECT':
            host, _, port = target.rpartition(':')
            self.events.append({'kind': 'connect', 'host': host.strip('[]'), 'port': int(port)})
            c.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
            time.sleep(0.2)
            return
        m = re.match(r'^[a-z]+://(\[[^\]]+\]|[^/:]+)(?::(\d+))?(/.*)?$', target, re.I)
        host = m.group(1).strip('[]') if m else ''
        self.events.append({'kind': 'http', 'host': host, 'port': int(m.group(2) or 80) if m else 80, 'path': (m.group(3) if m else '/') or '/'})
        c.sendall(self._answer(head.replace(target.encode(), (m.group(3) or '/').encode() if m else b'/', 1)))

    # ---- SOCKS5 upstream
    @staticmethod
    def _exact(c, n):
        buf = b''
        while len(buf) < n:
            chunk = c.recv(n - len(buf))
            if not chunk:
                raise OSError('closed')
            buf += chunk
        return buf

    def _serve_socks(self, c):
        c.settimeout(5)
        ver, n = self._exact(c, 2)
        methods = self._exact(c, n)
        if ver != 5:
            return
        if 2 in methods:
            c.sendall(b'\x05\x02')
            self._exact(c, 1)
            self._exact(c, self._exact(c, 1)[0])
            self._exact(c, self._exact(c, 1)[0])
            c.sendall(b'\x01\x00')
        else:
            c.sendall(b'\x05\x00')
        _, _cmd, _, atyp = self._exact(c, 4)
        if atyp == 3:
            host = self._exact(c, self._exact(c, 1)[0]).decode('latin1')
        elif atyp == 1:
            host = socket.inet_ntoa(self._exact(c, 4))
        else:
            host = socket.inet_ntop(socket.AF_INET6, self._exact(c, 16))
        port = struct.unpack('!H', self._exact(c, 2))[0]
        self.events.append({'kind': 'socks', 'host': host, 'port': port, 'atyp': atyp})
        c.sendall(b'\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00')
        try:
            head = read_head(c)
        except OSError:
            return
        if head.startswith((b'GET', b'POST', b'HEAD')):
            c.sendall(self._answer(head))

    def hosts(self):
        return [e['host'] for e in self.events]

    def close(self):
        try:
            self.srv.close()
        except OSError:
            pass


class Canary:
    """Listens on this machine's non-loopback address; any connection to it from the browser is a direct connection."""

    def __init__(self):
        self.ip, self.port, self.hits, self.srv = None, 0, 0, None
        try:
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            probe.connect(('10.255.255.255', 1))
            ip = probe.getsockname()[0]
            probe.close()
            if ip.startswith('127.'):
                return
            self.srv = socket.socket()
            self.srv.bind((ip, 0))
            self.srv.listen(8)
            self.ip, self.port = ip, self.srv.getsockname()[1]
            threading.Thread(target=self._loop, daemon=True).start()
        except OSError:
            self.ip = None

    def _loop(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            self.hits += 1
            t = threading.Timer(2.5, c.close)          # keep it open a moment so the socket check can see it
            t.daemon = True
            t.start()

    def close(self):
        if self.srv:
            self.srv.close()


# --------------------------------------------------------------------------- Linux: sockets owned by the browser tree
def _children_map():
    kids = {}
    for name in os.listdir('/proc'):
        if name.isdigit():
            try:
                with open(f'/proc/{name}/stat') as f:
                    stat = f.read()
                ppid = int(stat.rsplit(')', 1)[1].split()[1])
                kids.setdefault(ppid, []).append(int(name))
            except (OSError, ValueError, IndexError):
                pass
    return kids


def tree_pids(root):
    kids, out, todo = _children_map(), set(), [root]
    while todo:
        p = todo.pop()
        if p not in out:
            out.add(p)
            todo.extend(kids.get(p, []))
    return out


def socket_inodes(pids):
    inodes = set()
    for pid in pids:
        try:
            for fd in os.listdir(f'/proc/{pid}/fd'):
                try:
                    link = os.readlink(f'/proc/{pid}/fd/{fd}')
                except OSError:
                    continue
                m = re.match(r'socket:\[(\d+)\]', link)
                if m:
                    inodes.add(m.group(1))
        except OSError:
            pass
    return inodes


def _is_loopback_hex(addr_hex):
    if len(addr_hex) == 8:
        return addr_hex.endswith('7F') or addr_hex == '00000000'
    return addr_hex in ('00000000000000000000000001000000', '00000000000000000000000000000000') or \
        (addr_hex.startswith('0000000000000000FFFF0000') and addr_hex.endswith('7F'))


def direct_sockets(inodes):
    """Connected (non-listening) sockets of these inodes whose remote end is not loopback: [(proto, remote, state)]."""
    found = []
    for proto in ('tcp', 'tcp6', 'udp', 'udp6'):
        try:
            with open(f'/proc/net/{proto}') as f:
                rows = f.read().splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            cols = row.split()
            if len(cols) < 10 or cols[9] not in inodes:
                continue
            rem_addr, rem_port = cols[2].split(':')
            state = cols[3]
            if proto.startswith('tcp') and state == '0A':          # LISTEN
                continue
            if int(rem_port, 16) == 0 and set(rem_addr) <= {'0'}:   # unconnected
                continue
            if _is_loopback_hex(rem_addr):
                continue
            found.append((proto, f'{rem_addr}:{int(rem_port, 16)}', state))
    return found


class SocketWatch:
    """Samples the browser process tree for direct (non-loopback) sockets while it runs.  Linux only."""

    def __init__(self, root_pid):
        self.root_pid, self.seen, self._stop = root_pid, [], threading.Event()
        self.available = sys.platform.startswith('linux') and os.path.isdir('/proc')

    def start(self):
        if self.available:
            threading.Thread(target=self._run, daemon=True).start()
        return self

    def _run(self):
        while not self._stop.is_set():
            try:
                for rec in direct_sockets(socket_inodes(tree_pids(self.root_pid))):
                    if rec not in self.seen:
                        self.seen.append(rec)
            except OSError:
                pass
            time.sleep(0.2)

    def stop(self):
        self._stop.set()


# --------------------------------------------------------------------------- DevTools helpers
class Page:
    def __init__(self, conn, url):
        self.conn = conn
        self.tid = conn.call('Target.createTarget', {'url': url})['targetId']
        self.sid = conn.call('Target.attachToTarget', {'targetId': self.tid, 'flatten': True})['sessionId']

    def eval(self, expr, timeout=20):
        c = self.conn
        c._id += 1
        mid = c._id
        c.ws.send(json.dumps({'id': mid, 'sessionId': self.sid, 'method': 'Runtime.evaluate',
                              'params': {'expression': expr, 'returnByValue': True, 'awaitPromise': True}}))
        end = time.time() + timeout
        while time.time() < end:
            try:
                msg = json.loads(c.ws.recv(timeout=max(0.1, end - time.time())))
            except TimeoutError:
                break
            if msg.get('id') == mid:
                return (msg.get('result') or {}).get('result', {}).get('value')
        return None


# --------------------------------------------------------------------------- the audit
class Report:
    def __init__(self):
        self.rows = []

    def check(self, mode, name, ok, detail=''):
        self.rows.append((mode, name, bool(ok), detail))
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f'  - {detail}' if detail and not ok else ''), flush=True)

    @property
    def failures(self):
        return [r for r in self.rows if not r[2]]


def run_mode(mode, report, canary, wait_s):
    import cdp_client
    import stealth_engine
    print(f'\n=== upstream: {mode.upper()} ===', flush=True)
    up = Upstream(mode)
    pid_tag = f'leak_{mode}'
    ua = f'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{stealth_engine.get_installed_chromium_version()[0]}.0.0.0 Safari/537.36'
    proxy_str = f"{'socks5' if mode == 'socks5' else 'http'}://127.0.0.1:{up.port}"
    real_pid, port, bridge = stealth_engine.launch_stealth_profile(
        pid_tag, pid_tag, 1280, 800, ua, proxy_str, 9222, 'about:blank',
        'Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)', 8, 16,
        UP_USER, UP_PASS, 'Europe/Berlin', fingerprint_seed=pid_tag, locale='de-DE', accept_language='de-DE,de;q=0.9')
    watch = SocketWatch(real_pid).start()
    have_proc, sampled = watch.available, watch.seen
    try:
        for _ in range(60):
            if cdp_client.browser_version_info(port, 1.0):
                break
            time.sleep(0.5)
        with cdp_client.CdpConnection(port, timeout=30) as conn:
            page = Page(conn, 'http://leak.test/page')
            res, deadline = None, time.time() + wait_s
            while time.time() < deadline:
                if page.eval('window.__done === true', 5):
                    res = page.eval('JSON.stringify(window.__results)', 10)
                    break
                time.sleep(1)
            results = json.loads(res) if res else {}
            if canary.ip:
                Page(conn, f'http://{canary.ip}:{canary.port}/nav')
                time.sleep(3)
        time.sleep(1.5)

        hosts = up.hosts()
        report.check(mode, 'the very first page after launch loaded through the proxy (no sign-in box)', 'leak.test' in hosts,
                     f'proxy saw {sorted(set(hosts))[:8]}')
        report.check(mode, 'the test page ran to the end', bool(results), 'no result came back from the page')
        report.check(mode, 'the extension reported in to the bridge', bridge.diagnostics()['extensionReady'], str(bridge.diagnostics()))
        report.check(mode, 'the browser could log in to the bridge (a login handler was ready)', bridge.diagnostics()['loginHandlerReady'], str(bridge.diagnostics()))
        for name in ('img.leak.test', 'pixel.leak.test', 'worker.leak.test'):
            report.check(mode, f'{name} reached the proxy as a name (no local DNS)', name in hosts)
        report.check(mode, 'WebSocket tunnel reached the proxy by name', 'ws.leak.test' in hosts)
        report.check(mode, 'IPv6 literal reached the proxy', '2001:db8::1' in hosts, f'results: {results.get("ipv6")}')
        if canary.ip:
            report.check(mode, 'a navigation to this machine\'s own LAN address went through the proxy', canary.ip in hosts)
            report.check(mode, 'nothing connected directly to the LAN-address canary', canary.hits == 0, f'{canary.hits} direct hit(s)')
        else:
            print('  [SKIP] LAN-address canary: this computer has no non-loopback IPv4 address', flush=True)
        cands = results.get('candidates', [])
        ip_in_cand = [c for c in cands if re.search(r'\b(?:\d{1,3}\.){3}\d{1,3}\b', c) or re.search(r'\b[0-9a-f]{1,4}(:[0-9a-f]{0,4}){3,7}\b', c, re.I)]
        report.check(mode, 'WebRTC exposed no IP address (candidates)', bool(results) and not ip_in_cand, f'{len(ip_in_cand)} candidate(s) with an address')
        sdp = [l for l in results.get('sdp', []) if not l.startswith('c=IN IP4 0.0.0.0') and not l.startswith('c=IN IP6 ::')]
        report.check(mode, 'WebRTC offer carries no address (c= lines)', bool(results) and not sdp, f'{sdp[:2]}')
        report.check(mode, 'WebRTC itself worked (so the test was meaningful)', bool(results) and 'rtcError' not in results, results.get('rtcError', ''))
        extra = sorted({h for h in hosts if not h.endswith('.test') and h != '2001:db8::1' and h != canary.ip})
        if extra:
            print(f'  [INFO] the browser itself contacted (through the proxy, not directly): {extra}', flush=True)
        if have_proc:
            report.check(mode, 'browser process tree opened no direct non-loopback sockets', not sampled, f'{sampled[:4]}')
        else:
            print('  [SKIP] socket check: needs Linux /proc', flush=True)
        bad = []
        for h in up.auth_headers:
            try:
                user = base64.b64decode(h.split(' ', 1)[1]).decode().split(':', 1)[0]
            except Exception:
                user = '?'
            if user != UP_USER:
                bad.append(user)
        report.check(mode, "the bridge's own login never reached the upstream proxy", not bad, f'unexpected user(s): {bad}')
        report.check(mode, 'the bridge logged in to the upstream proxy with the configured account',
                     (mode == 'socks5') or bool(up.auth_headers))
    finally:
        watch.stop()
        try:
            cdp_client.close_browser(port, real_pid, timeout=10)
        except Exception:
            pass
        try:
            if bridge:
                bridge.stop()
        except Exception:
            pass
        up.close()


def run_blind(mode, report, wait_s):
    """The extension is made unable to answer the bridge's login (it gets no login and cannot check in).  The browser must still
    reach the very first page through the proxy: the DevTools connection answers the login instead.  This is the case behind
    'the proxy requires a username and password' on a first launch."""
    import cdp_client
    import stealth_engine
    label = f'{mode}-blind'
    print(f'\n=== upstream: {mode.upper()}, extension unable to log in ===', flush=True)
    up = Upstream(mode)
    ua = f'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{stealth_engine.get_installed_chromium_version()[0]}.0.0.0 Safari/537.36'
    proxy_str = f"{'socks5' if mode == 'socks5' else 'http'}://127.0.0.1:{up.port}"
    real_write = stealth_engine._write_proxy_auth_file
    stealth_engine._write_proxy_auth_file = lambda ext_dir, port, secret: real_write(ext_dir, 0, '')
    try:
        real_pid, port, bridge = stealth_engine.launch_stealth_profile(
            f'leak_{label}', f'leak_{label}', 1280, 800, ua, proxy_str, 9222, 'http://leak.test/page',
            'Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)', 8, 16,
            UP_USER, UP_PASS, 'Europe/Berlin', fingerprint_seed=f'leak_{label}', locale='de-DE', accept_language='de-DE,de;q=0.9')
    finally:
        stealth_engine._write_proxy_auth_file = real_write
    try:
        for _ in range(60):
            if cdp_client.browser_version_info(port, 1.0):
                break
            time.sleep(0.5)
        results = None
        with cdp_client.CdpConnection(port, timeout=30) as conn:
            deadline = time.time() + wait_s
            page = None
            while time.time() < deadline and page is None:
                hit = [t for t in conn.call('Target.getTargets', {})['targetInfos'] if t['type'] == 'page' and 'leak.test' in t.get('url', '')]
                if hit:
                    page = Page.__new__(Page)
                    page.conn, page.tid = conn, hit[0]['targetId']
                    page.sid = conn.call('Target.attachToTarget', {'targetId': page.tid, 'flatten': True})['sessionId']
                else:
                    time.sleep(0.5)
            while page is not None and time.time() < deadline:
                if page.eval('window.__done === true', 5):
                    results = page.eval('JSON.stringify(window.__results)', 10)
                    break
                time.sleep(1)
        diag = bridge.diagnostics()
        report.check(label, 'the start page loaded through the proxy although the extension could not log in', 'leak.test' in up.hosts(),
                     f'proxy saw {sorted(set(up.hosts()))[:8]}')
        report.check(label, 'the test page ran to the end', bool(results), 'no result came back from the page')
        report.check(label, 'the DevTools login handler answered the bridge', diag['readyVia'] == 'devtools' and diag['authenticated'] > 0, str(diag))
        report.check(label, 'this test really ran without the extension (it never checked in)', not diag['extensionReady'], str(diag))
    finally:
        try:
            cdp_client.close_browser(port, real_pid, timeout=10)
        except Exception:
            pass
        try:
            bridge.stop()
        except Exception:
            pass
        up.close()


def run_control(report, canary):
    """Negative control: with NO proxy, a direct connection happens - the checks above must be able to see it.
    Without this, a broken probe would make the whole audit pass for the wrong reason."""
    import cdp_client
    import stealth_engine
    if not canary.ip:
        print('\n[SKIP] negative control: no non-loopback address on this computer', flush=True)
        return
    print('\n=== negative control: no proxy, the audit must notice the direct connection ===', flush=True)
    canary.hits = 0
    ua = f'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{stealth_engine.get_installed_chromium_version()[0]}.0.0.0 Safari/537.36'
    pid, port, bridge = stealth_engine.launch_stealth_profile(
        'leak_control', 'leak_control', 1280, 800, ua, '', 9222, 'about:blank', 'Google Inc. (NVIDIA)',
        'ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)', 8, 16, '', '', 'UTC',
        fingerprint_seed='leak_control')
    watch = SocketWatch(pid).start()
    try:
        for _ in range(60):
            if cdp_client.browser_version_info(port, 1.0):
                break
            time.sleep(0.5)
        with cdp_client.CdpConnection(port, timeout=30) as conn:
            Page(conn, f'http://{canary.ip}:{canary.port}/direct')
            time.sleep(3)
        report.check('control', 'the LAN-address canary notices a direct connection', canary.hits >= 1, 'no hit: the canary check cannot be trusted')
        if watch.available:
            report.check('control', 'the socket check notices a direct connection', bool(watch.seen), 'no socket seen: the socket check cannot be trusted')
    finally:
        watch.stop()
        try:
            cdp_client.close_browser(port, pid, timeout=10)
        except Exception:
            pass


def run_version_sync(report):
    """A profile saved with an old Chrome version in its user agent must be launched with the INSTALLED browser's version
    (UA string, client-hint brands and full version all agree) - a mismatch with the real engine is a classic tell."""
    import cdp_client
    import stealth_engine
    print('\n=== version sync: profile says Chrome/130, installed browser decides ===', flush=True)
    major, full = stealth_engine.get_installed_chromium_version()
    import http.server
    hs = http.server.ThreadingHTTPServer(('127.0.0.1', 0), type('H', (http.server.BaseHTTPRequestHandler,), {
        'do_GET': lambda self: (self.send_response(200), self.send_header('Content-Type', 'text/html'), self.send_header('Content-Length', '2'),
                                self.end_headers(), self.wfile.write(b'ok')),
        'log_message': lambda *a: None}))
    threading.Thread(target=hs.serve_forever, daemon=True).start()          # 127.0.0.1 is a secure context: userAgentData exists there
    old_ua = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36'
    pid, port, bridge = stealth_engine.launch_stealth_profile(
        'ver_sync', 'ver_sync', 1280, 800, old_ua, '', 9222, 'about:blank', 'Google Inc. (NVIDIA)',
        'ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)', 8, 16, '', '', 'UTC',
        fingerprint_seed='ver_sync')
    try:
        for _ in range(60):
            if cdp_client.browser_version_info(port, 1.0):
                break
            time.sleep(0.5)
        with cdp_client.CdpConnection(port, timeout=30) as conn:
            page = Page(conn, f'http://127.0.0.1:{hs.server_address[1]}/')
            time.sleep(2.5)
            out = page.eval("""(async () => { const h = navigator.userAgentData ? await navigator.userAgentData.getHighEntropyValues(['uaFullVersion','fullVersionList']) : {};
                return JSON.stringify({ua: navigator.userAgent, brands: (navigator.userAgentData||{}).brands || [], full: h.uaFullVersion || '', list: h.fullVersionList || []}); })()""", 15)
        data = json.loads(out) if out else {}
        report.check('version', f'user agent says Chrome/{major}.0.0.0, not the saved Chrome/130', f'Chrome/{major}.0.0.0' in data.get('ua', '') and 'Chrome/130' not in data.get('ua', ''), data.get('ua', ''))
        brands = [b.get('version') for b in data.get('brands', []) if b.get('brand') in ('Chromium', 'Google Chrome')]
        report.check('version', 'client-hint brands carry the installed major version', bool(brands) and all(str(v) == str(major) for v in brands), str(data.get('brands')))
        report.check('version', 'client-hint full version belongs to the installed major', str(data.get('full', '')).split('.')[0] == str(major), str(data.get('full')))
    finally:
        hs.shutdown()
        hs.server_close()
        try:
            cdp_client.close_browser(port, pid, timeout=10)
        except Exception:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium', default=os.environ.get('GHOSTCORE_CHROMIUM_PATH', ''))
    ap.add_argument('--json', default='')
    ap.add_argument('--wait', type=int, default=45, help='seconds to wait for the test page to finish')
    ap.add_argument('--modes', default='http,socks5')
    args = ap.parse_args()
    if not args.chromium or not os.path.exists(args.chromium):
        print('Give --chromium PATH (or set GHOSTCORE_CHROMIUM_PATH).', file=sys.stderr)
        return 2
    home = tempfile.mkdtemp(prefix='gc_leak_')
    os.environ.update(HOME=home, USERPROFILE=home, GHOSTCORE_CHROMIUM_PATH=os.path.abspath(args.chromium),
                      GHOSTCORE_GEO_LOOKUP='0', PYTHONIOENCODING='utf-8')
    sys.path.insert(0, ROOT)
    report, canary = Report(), Canary()
    try:
        modes = [m.strip() for m in args.modes.split(',') if m.strip()]
        for mode in modes:
            run_mode(mode, report, canary, args.wait)
        for mode in modes:
            run_blind(mode, report, args.wait)
        run_control(report, canary)
        run_version_sync(report)
    except Exception as exc:                                              # could not run at all
        print(f'\nThe audit could not run: {exc}', file=sys.stderr)
        return 2
    finally:
        canary.close()
        shutil.rmtree(home, ignore_errors=True)
    total, bad = len(report.rows), report.failures
    print(f'\n{total - len(bad)}/{total} checks passed' + ('' if not bad else f', {len(bad)} FAILED'))
    if args.json:
        with open(args.json, 'w', encoding='utf-8') as f:
            json.dump([{'mode': m, 'check': n, 'ok': ok, 'detail': d} for m, n, ok, d in report.rows], f, indent=2)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())

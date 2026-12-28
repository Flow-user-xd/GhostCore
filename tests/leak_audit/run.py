#!/usr/bin/env python3
"""
GhostCore leak audit.

Starts a real Chromium through the real launch path (stealth_engine.launch_stealth_profile -> local bridge -> a fake
upstream proxy) and checks, from the proxy's side, what actually left the browser:

  * every host name reaches the proxy as a NAME (so DNS is done by the proxy, never on this computer),
  * IPv6 literals and WebSocket tunnels go through the proxy as well,
  * a plain navigation to a non-loopback address on this machine goes through the proxy, not directly,
  * WebRTC (with a STUN server configured) exposes no local or public IP address,
  * the browser and everything it starts has no connection to anywhere but this computer (the system's own list: TCP and UDP on Linux, TCP on Windows),
  * the bridge's own login never reaches the upstream proxy,
  * the browser asks this computer for the address of no name at all (read from the browser's own network log), not even for
    the call server a web page names (WebRTC), which the proxy gets instead,
  * a website gets no contact with a program on this computer or with a private network.

It runs the whole scenario twice: once with an HTTP upstream proxy and once with a SOCKS5 upstream proxy, and then looks at
browsers that do have the leaks, to be sure that the checks would notice.
No real proxy and no network are needed: names under ".test" cannot resolve locally, so a page that loads proves
the proxy did the resolving.

Usage:  python tests/leak_audit/run.py --chromium /path/to/chrome   (or set GHOSTCORE_CHROMIUM_PATH)
Exit code 0 = no leak found, 1 = at least one check failed, 2 = could not run.
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, ROOT)
from check_proxy import PASSWORD, USER, Connections, Ear, StandIn, has_address, names_looked_up  # noqa: E402  (the rest of GhostCore only once the home folder is set, see main)


# --------------------------------------------------------------------------- DevTools helpers
class Page:
    def __init__(self, conn, url):
        self.conn = conn
        self.tid = conn.call('Target.createTarget', {'url': url})['targetId']
        self.sid = conn.call('Target.attachToTarget', {'targetId': self.tid, 'flatten': True})['sessionId']

    @classmethod
    def first(cls, conn, url, timeout=20):
        """The tab the browser was started with, once it shows `url`; None when it never does."""
        end = time.time() + timeout
        while time.time() < end:
            for t in conn.call('Target.getTargets', {})['targetInfos']:
                if t['type'] == 'page' and t.get('url', '').startswith(url):
                    page = cls.__new__(cls)
                    page.conn, page.tid = conn, t['targetId']
                    page.sid = conn.call('Target.attachToTarget', {'targetId': page.tid, 'flatten': True})['sessionId']
                    return page
            time.sleep(0.3)
        return None

    def eval(self, expr, timeout=20):
        import cdp_client
        try:
            answer = self.conn.call('Runtime.evaluate', {'expression': expr, 'returnByValue': True, 'awaitPromise': True}, timeout, session=self.sid)
        except cdp_client.CdpError:
            return None
        return answer.get('result', {}).get('value')

    def results(self, wait_s):
        """What the test page found out; {} when it did not get to its end."""
        deadline = time.time() + wait_s
        while time.time() < deadline:
            if self.eval('window.__done === true', 5):
                return json.loads(self.eval('JSON.stringify(window.__results)', 10) or '{}')
            time.sleep(0.5)
        return {}


PRIVATE = '192.168.77.7'                    # an address of a private network; nobody has to be there
NVIDIA = ('Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)')


class Browser:
    """A profile, started the way GhostCore starts it, that also writes the browser's own network log.  `without`: launch switches to leave out (for the controls)."""

    def __init__(self, tag, proxy='', url='about:blank', ua='', tz='UTC', without=(), **more):
        import cdp_pipe
        import stealth_engine
        self.log, details, real = os.path.join(os.environ['HOME'], tag + '.netlog'), {}, cdp_pipe.start
        ua = ua or f'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{stealth_engine.get_installed_chromium_version()[0]}.0.0.0 Safari/537.36'
        cdp_pipe.start = lambda args, *a, **k: real([x for x in args if not x.startswith(tuple(without))] + ['--log-net-log=' + self.log], *a, **k)
        try:
            self.pid, port, self.bridge = stealth_engine.launch_stealth_profile(
                tag, tag, 1280, 800, ua, proxy, None, url, *NVIDIA, 8, 16, USER if proxy else '', PASSWORD if proxy else '', tz,
                fingerprint_seed=tag, details=details, **more)
        finally:
            cdp_pipe.start = real
        self.where = details['where']
        if port is not None:
            self.close()
            raise RuntimeError('GhostCore could not use its private line. Start this in an ordinary window, not "as administrator".')

    def connect(self):
        import cdp_client
        return cdp_client.CdpConnection(self.where, timeout=30)

    def close(self):
        import cdp_client
        try:
            cdp_client.close_browser(self.where, self.pid, timeout=10)
        except Exception:
            pass
        if self.bridge:
            self.bridge.stop()

# --------------------------------------------------------------------------- the audit
class Report:
    def __init__(self):
        self.rows = []

    def check(self, mode, name, ok, detail=''):
        self.rows.append((mode, name, bool(ok), detail))
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f'  - {detail}' if detail and not ok else ''), flush=True)

    def finish(self, path=''):
        """Say how it went, write the list to `path`, and give the exit code."""
        total, bad = len(self.rows), sum(not ok for _m, _n, ok, _d in self.rows)
        print(f'\n{total - bad}/{total} checks passed' + (f', {bad} FAILED' if bad else ''))
        if path:
            with open(path, 'w', encoding='utf-8') as f:
                json.dump([{'mode': m, 'check': n, 'ok': ok, 'detail': d} for m, n, ok, d in self.rows], f, indent=2)
        return 1 if bad else 0


def run_mode(mode, report, canary, own, wait_s, quick=False):
    print(f'\n=== upstream: {mode.upper()} ===', flush=True)
    up, own.hits = StandIn(mode, own.port), 0
    b = Browser(f'leak_{mode}', up.address, 'http://leak.test/page', tz='Europe/Berlin', locale='de-DE', accept_language='de-DE,de;q=0.9')
    watch = Connections(b.pid).start()
    refused, allowed = '', []
    try:
        with b.connect() as conn:
            first = Page.first(conn, 'http://leak.test/')
            results = first.results(wait_s) if first else {}
            # The proxy of this test runs on this computer, so a page must not get to a private address through it ...
            page, end = Page(conn, f'http://{PRIVATE}/'), time.time() + 10
            while time.time() < end and 'GhostCore' not in refused:
                time.sleep(0.5)
                refused = page.eval('document.body.innerText') or ''
            allowed.append(PRIVATE in up.hosts())
            # ... unless the person allowed it in the profile
            b.bridge.refuse_local = False
            Page(conn, f'http://{PRIVATE}/')
            if canary.ip:
                Page(conn, f'http://{canary.ip}:{canary.port}/nav')
            time.sleep(3)
            allowed.append(PRIVATE in up.hosts())
        diag = b.bridge.diagnostics()
        b.close()
        hosts, names = up.hosts(), names_looked_up(b.log)
        report.check(mode, 'the very first page after launch loaded through the proxy (no sign-in box)', 'leak.test' in hosts,
                     f'proxy saw {sorted(set(hosts))[:8]}')
        report.check(mode, 'the test page ran to the end', bool(results), 'no result came back from the page')
        report.check(mode, 'the extension reported in to the bridge', diag['extensionReady'], str(diag))
        report.check(mode, 'the browser could log in to the bridge (a login handler was ready)', diag['loginHandlerReady'], str(diag))
        for name in ('img.leak.test', 'pixel.leak.test', 'worker.leak.test'):
            report.check(mode, f'{name} reached the proxy as a name (no local DNS)', name in hosts)
        report.check(mode, 'WebSocket tunnel reached the proxy by name', 'ws.leak.test' in hosts)
        report.check(mode, 'IPv6 literal reached the proxy', '2001:db8::1' in hosts, f'results: {results.get("ipv6")}')
        report.check(mode, 'the call server a page names (WebRTC, TURN) reached the proxy by name', 'turn.leak.test' in hosts)
        report.check(mode, 'this computer was not asked for the address of any name', not names, f'asked for {names}')
        report.check(mode, 'the website got no contact with a program on this computer', bool(results) and own.hits == 0, f'{own.hits} contact(s)')
        report.check(mode, 'a private address is refused, because this proxy runs on this computer, and the person is told', allowed[:1] == [False] and 'GhostCore did not open' in refused,
                     f'proxy saw it: {allowed[:1]}, the page says {refused[:80]!r}')
        report.check(mode, 'where the person allows it, a private address goes through the proxy', allowed[1:] == [True])
        if canary.ip:
            report.check(mode, 'a navigation to this machine\'s own LAN address went through the proxy', canary.ip in hosts)
            report.check(mode, 'nothing connected directly to the LAN-address canary', canary.hits == 0, f'{canary.hits} direct hit(s)')
        else:
            print('  [SKIP] LAN-address canary: ' + ('not in the short form' if quick else 'this computer has no non-loopback IPv4 address'), flush=True)
        cands = results.get('candidates', [])
        ip_in_cand = [c for c in cands if has_address(c)]
        report.check(mode, 'WebRTC exposed no IP address (candidates)', bool(results) and not ip_in_cand, f'{len(ip_in_cand)} candidate(s) with an address')
        sdp = [l for l in results.get('sdp', []) if not l.startswith('c=IN IP4 0.0.0.0') and not l.startswith('c=IN IP6 ::')]
        report.check(mode, 'WebRTC offer carries no address (c= lines)', bool(results) and not sdp, f'{sdp[:2]}')
        report.check(mode, 'WebRTC itself worked (so the test was meaningful)', bool(results) and 'rtcError' not in results, results.get('rtcError', ''))
        extra = sorted({h for h in hosts if not h.endswith('.test') and h not in ('2001:db8::1', PRIVATE, canary.ip)})
        if extra:
            print(f'  [INFO] the browser itself contacted (through the proxy, not directly): {extra}', flush=True)
        if watch.works:
            report.check(mode, 'browser process tree opened no direct non-loopback sockets', not watch.seen, f'{watch.seen[:4]}')
        else:
            print('  [SKIP] socket check: this system does not show which connections the browser has', flush=True)
        bad = up.strange_logins()
        report.check(mode, "the bridge's own login never reached the upstream proxy", not bad, f'unexpected user(s): {bad}')
        report.check(mode, 'the bridge logged in to the upstream proxy with the configured account',
                     (mode == 'socks5') or bool(up.auth_headers))
    finally:
        watch.stop()
        b.close()
        up.close()


def run_blind(mode, report, wait_s):
    """The extension is made unable to answer the bridge's login (it gets no login and cannot check in).  The browser must still
    reach the very first page through the proxy: the DevTools connection answers the login instead.  This is the case behind
    'the proxy requires a username and password' on a first launch."""
    import stealth_engine
    label = f'{mode}-blind'
    print(f'\n=== upstream: {mode.upper()}, extension unable to log in ===', flush=True)
    up = StandIn(mode)
    real_write = stealth_engine._write_proxy_auth_file
    stealth_engine._write_proxy_auth_file = lambda ext_dir, port, secret: real_write(ext_dir, 0, '')
    try:
        b = Browser(f'leak_{label}', up.address, 'http://leak.test/page', tz='Europe/Berlin', locale='de-DE', accept_language='de-DE,de;q=0.9')
    finally:
        stealth_engine._write_proxy_auth_file = real_write
    try:
        with b.connect() as conn:
            page = Page.first(conn, 'http://leak.test/', wait_s)
            results = page.results(wait_s) if page else {}
        diag = b.bridge.diagnostics()
        report.check(label, 'the start page loaded through the proxy although the extension could not log in', 'leak.test' in up.hosts(),
                     f'proxy saw {sorted(set(up.hosts()))[:8]}')
        report.check(label, 'the test page ran to the end', bool(results), 'no result came back from the page')
        report.check(label, 'the DevTools login handler answered the bridge', diag['readyVia'] == 'devtools' and diag['authenticated'] > 0, str(diag))
        report.check(label, 'this test really ran without the extension (it never checked in)', not diag['extensionReady'], str(diag))
    finally:
        b.close()
        up.close()


def run_control(report, canary):
    """Negative control: with NO proxy, a direct connection happens - the checks above must be able to see it.
    Without this, a broken probe would make the whole audit pass for the wrong reason."""
    if not canary.ip:
        print('\n[SKIP] negative control: no non-loopback address on this computer', flush=True)
        return
    print('\n=== negative control: no proxy, the audit must notice the direct connection ===', flush=True)
    canary.hits = 0
    b = Browser('leak_control')
    watch = Connections(b.pid).start()
    try:
        with b.connect() as conn:
            Page(conn, f'http://{canary.ip}:{canary.port}/direct')
            time.sleep(3)
        report.check('control', 'the LAN-address canary notices a direct connection', canary.hits >= 1, 'no hit: the canary check cannot be trusted')
        if watch.works:
            report.check('control', 'the socket check notices a direct connection', bool(watch.seen), 'no socket seen: the socket check cannot be trusted')
    finally:
        watch.stop()
        b.close()


def run_control_without_switches(report, own, wait_s):
    """The second control: a browser behind the same bridge, but without the two switches of stealth_engine.bridge_switches that this is about (GhostCore up to 27 Dec 2026)."""
    print('\n=== negative control: without GhostCore\'s switches, the audit must notice the lookup and the contact ===', flush=True)
    up, own.hits = StandIn('http', own.port), 0
    b = Browser('leak_bare', up.address, 'http://leak.test/page', without=('--host-resolver-rules=', '--ip-address-space-overrides='))
    try:
        with b.connect() as conn:
            page = Page.first(conn, 'http://leak.test/')
            ran = bool(page and page.results(wait_s))
        b.close()
        names = names_looked_up(b.log)
        report.check('control', 'the test page ran to the end', ran)
        report.check('control', 'the network log shows a name this computer was asked for', 'turn.leak.test' in names, f'{names}: the check of the lookups cannot be trusted')
        report.check('control', 'a program on this computer notices a website', own.hits >= 1, 'no contact: the check of the local program cannot be trusted')
    finally:
        b.close()
        up.close()


def run_version_sync(report):
    """A profile saved with an old Chrome version in its user agent must be launched with the INSTALLED browser's version
    (UA string, client-hint brands and full version all agree) - a mismatch with the real engine is a classic tell."""
    import stealth_engine
    print('\n=== version sync: profile says Chrome/130, installed browser decides ===', flush=True)
    major, full = stealth_engine.get_installed_chromium_version()
    import http.server
    hs = http.server.ThreadingHTTPServer(('127.0.0.1', 0), type('H', (http.server.BaseHTTPRequestHandler,), {
        'do_GET': lambda self: (self.send_response(200), self.send_header('Content-Type', 'text/html'), self.send_header('Content-Length', '2'),
                                self.end_headers(), self.wfile.write(b'ok')),
        'log_message': lambda *a: None}))
    threading.Thread(target=hs.serve_forever, daemon=True).start()          # 127.0.0.1 is a secure context: userAgentData exists there
    b = Browser('ver_sync', ua='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36')
    try:
        with b.connect() as conn:
            page = Page(conn, f'http://127.0.0.1:{hs.server_address[1]}/')
            time.sleep(2.5)
            out = page.eval("""(async () => { const h = navigator.userAgentData ? await navigator.userAgentData.getHighEntropyValues(['uaFullVersion','fullVersionList']) : {};
                return JSON.stringify({ua: navigator.userAgent, brands: (navigator.userAgentData||{}).brands || [], full: h.uaFullVersion || '', list: h.fullVersionList || []}); })()""", 15)
        data = json.loads(out) if out else {}
        report.check('version', f'user agent says Chrome/{major}.0.0.0, not the saved Chrome/130', f'Chrome/{major}.0.0.0' in data.get('ua', '') and 'Chrome/130' not in data.get('ua', ''), data.get('ua', ''))
        brands = [x.get('version') for x in data.get('brands', []) if x.get('brand') in ('Chromium', 'Google Chrome')]
        report.check('version', 'client-hint brands carry the installed major version', bool(brands) and all(str(v) == str(major) for v in brands), str(data.get('brands')))
        report.check('version', 'client-hint full version belongs to the installed major', str(data.get('full', '')).split('.')[0] == str(major), str(data.get('full')))
    finally:
        hs.shutdown()
        hs.server_close()
        b.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium', default=os.environ.get('GHOSTCORE_CHROMIUM_PATH', ''))
    ap.add_argument('--json', default='')
    ap.add_argument('--wait', type=int, default=45, help='seconds to wait for the test page to finish')
    ap.add_argument('--modes', default='http,socks5')
    ap.add_argument('--quick', action='store_true', help='one browser with an HTTP proxy only, and nothing that makes the firewall of Windows ask a question (about 20 seconds)')
    args = ap.parse_args()
    if not args.chromium or not os.path.exists(args.chromium):
        print('Give --chromium PATH (or set GHOSTCORE_CHROMIUM_PATH).', file=sys.stderr)
        return 2
    home = tempfile.mkdtemp(prefix='gc_leak_')
    os.environ.update(HOME=home, USERPROFILE=home, GHOSTCORE_CHROMIUM_PATH=os.path.abspath(args.chromium),
                      GHOSTCORE_GEO_LOOKUP='0', PYTHONIOENCODING='utf-8')
    report, canary, own = Report(), Ear(used=not args.quick), Ear(own=True)
    try:
        modes = ['http'] if args.quick else [m.strip() for m in args.modes.split(',') if m.strip()]
        for mode in modes:
            run_mode(mode, report, canary, own, args.wait, args.quick)
        if args.quick:
            return report.finish(args.json)
        for mode in modes:
            run_blind(mode, report, args.wait)
        run_control(report, canary)
        run_control_without_switches(report, own, args.wait)
        run_version_sync(report)
    except Exception as exc:                                              # could not run at all
        print(f'\nThe audit could not run: {exc}', file=sys.stderr)
        return 2
    finally:
        canary.close()
        own.close()
        shutil.rmtree(home, ignore_errors=True)
    return report.finish(args.json)


if __name__ == '__main__':
    sys.exit(main())

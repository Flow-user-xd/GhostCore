#!/usr/bin/env python3
"""Which WebRTC launch policy does this browser engine honour?  (added with fix 14, 2026-12-07)

    python tests\\mismatch_probe\\webrtc_flags.py                       (Windows: uses browser_core\\chrome.exe, five short windows)
    python tests/mismatch_probe/webrtc_flags.py --chromium /path/to/chrome --no-stun

The portable engine gathers no WebRTC candidates on the PCs tested, while an ordinary Chrome does: ungoogled-chromium's documented default is
"WebRTC IP handling policy: Disable Non-Proxied UDP".  GhostCore's profile mode "Public IP only" asks the engine for
`--webrtc-ip-handling-policy=default_public_interface_only`.  Whether this build follows that switch cannot be told from the outside, so this script starts the
UNTOUCHED engine several times (no GhostCore, no extension): as it comes, once for each policy value of that switch, with the older switch
`--force-webrtc-ip-handling-policy` that GhostCore used before fix 14 (Chrome 158 ignores it), and with the stored preference
`webrtc.ip_handling_policy` - and reports what a web page would see.

  * The page builds one RTCPeerConnection without a STUN server (host candidates only) and one with Google's public STUN server
    (stun.l.google.com:19302), exactly as any WebRTC test page does.  That second step sends one small UDP request to Google from this PC;
    --no-stun skips it.
  * No address is printed or sent anywhere: the page only classifies each candidate (mDNS name, private IPv4, public IPv4, IPv6) and counts them.
Fix 16: the kind of the HOST candidate is the point.  An ordinary Chrome shows an mDNS name (xxxx.local) there; this engine is built without mDNS, so with the policy
"default" the page gets this PC's raw LAN address (measured on Windows, and --enable-features=WebRtcHideLocalIpsWithMdns did not change it).  The profile mode
"Public IP only" asks for default_public_interface_only: public address through STUN, no local address.
Exit code 0 always: this is a measurement, not a test.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))

POLICIES = ('default', 'default_public_and_private_interfaces', 'default_public_interface_only', 'disable_non_proxied_udp')
BASE, DEFAULT, OLD_DEFAULT, PREF_DEFAULT = ('engine as it comes', '--webrtc-ip-handling-policy=default', '--force-webrtc-ip-handling-policy=default (old switch)',
                                            'stored preference webrtc.ip_handling_policy=default')
# fix 16: an ordinary Chrome shows an mDNS name ("xxxx.local") in place of this PC's LAN address; the Windows engine is built without mDNS (enable_mdns=false) and
# showed the raw address, whatever --enable-features said (fix 15 measured it).  GhostCore's mode "Public IP only" therefore asks for the policy below.
DEFAULT_SWITCH = '--webrtc-ip-handling-policy=default'
PUBLIC_ONLY = '--webrtc-ip-handling-policy=default_public_interface_only'
# (name, switches, preference written into the fresh profile or None)
VARIANTS = ([(BASE, [], None)] + [('--webrtc-ip-handling-policy=' + p, ['--webrtc-ip-handling-policy=' + p], None) for p in POLICIES] +
            [(OLD_DEFAULT, ['--force-webrtc-ip-handling-policy=default'], None),
             ('--force-webrtc-ip-handling-policy=disable_non_proxied_udp (old switch)', ['--force-webrtc-ip-handling-policy=disable_non_proxied_udp'], None),
             (PREF_DEFAULT, [], 'default')])

PAGE = r"""<!doctype html><meta charset=utf-8><title>webrtc</title><body><script>
(async () => {
  const kind = (c) => {                       // classify, never keep the address
    const p = c.split(' '), a = p[4] || '', t = (/ typ (\w+)/.exec(c) || [])[1] || '?';
    let k;
    if (/\.local$/.test(a)) k = 'mdns';
    else if (/^(10\.|192\.168\.|169\.254\.|172\.(1[6-9]|2\d|3[01])\.)/.test(a)) k = 'ipv4-private';
    else if (/^\d+\.\d+\.\d+\.\d+$/.test(a)) k = 'ipv4-public';
    else if (/^fe80:/i.test(a)) k = 'ipv6-linklocal';
    else if (a.indexOf(':') >= 0) k = 'ipv6';
    else k = 'other';
    return t + '/' + k;
  };
  const gather = async (servers) => {
    const r = { servers: servers.length };
    try {
      const pc = new RTCPeerConnection({ iceServers: servers });
      const kinds = {}; let n = 0;
      pc.onicecandidate = (e) => { if (e.candidate) { n++; const k = kind(e.candidate.candidate); kinds[k] = (kinds[k] || 0) + 1; } };
      pc.createDataChannel('x'); await pc.setLocalDescription(await pc.createOffer());
      await new Promise((res) => setTimeout(res, 3000));
      r.candidates = n; r.kinds = kinds; r.state = pc.iceGatheringState; pc.close();
    } catch (e) { r.error = String(e).slice(0, 100); }
    return r;
  };
  const out = { type: typeof RTCPeerConnection, plain: await gather([]) };
  if (location.search.indexOf('stun=1') >= 0) out.stun = await gather([{ urls: 'stun:stun.l.google.com:19302' }]);
  await fetch('/report', { method: 'POST', body: JSON.stringify(out) });
})();
</script></body>"""

RESULT = {}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.split('?')[0] in ('/', '/index.html'):
            return self._send(200, PAGE.encode('utf-8'), 'text/html')
        self._send(404, b'', 'text/plain')

    def do_POST(self):
        n = int(self.headers.get('Content-Length', 0))
        RESULT['data'] = json.loads(self.rfile.read(n))
        self._send(200, b'ok', 'text/plain')


def kill_tree(pid):
    try:
        if os.name == 'nt':
            subprocess.run(['taskkill', '/F', '/T', '/PID', str(pid)], capture_output=True)
        else:
            os.kill(pid, 9)
    except Exception:
        pass


def run_variant(chromium, flags, extra, stun, wait, pref=None):
    """Start the untouched browser with `flags` (and `pref` as the stored WebRTC preference), return the page's report (or None)."""
    RESULT.clear()
    srv = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = 'http://127.0.0.1:%d/%s' % (srv.server_address[1], '?stun=1' if stun else '')
    tmp = tempfile.mkdtemp(prefix='gc_rtcflags_')
    proc = None
    try:
        if pref:
            os.makedirs(os.path.join(tmp, 'ud', 'Default'))
            with open(os.path.join(tmp, 'ud', 'Default', 'Preferences'), 'w', encoding='utf-8') as f:
                json.dump({'webrtc': {'ip_handling_policy': pref}}, f)
        args = [chromium, '--user-data-dir=' + os.path.join(tmp, 'ud'), '--no-first-run', '--no-default-browser-check', '--window-size=900,700'] + list(extra) + list(flags) + [url]
        proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        t0 = time.time()
        while time.time() - t0 < wait and 'data' not in RESULT:
            time.sleep(0.4)
        return RESULT.get('data')
    finally:
        if proc is not None:
            kill_tree(proc.pid)
        srv.shutdown()
        time.sleep(1)
        shutil.rmtree(tmp, ignore_errors=True)


def describe(step):
    """One step of a report ('plain' / 'stun') as '2 [host/mdns:1, srflx/ipv4-public:1]'."""
    if not isinstance(step, dict):
        return 'not run'
    if step.get('error'):
        return 'error: %s' % step['error']
    kinds = step.get('kinds') or {}
    return '%s [%s]' % (step.get('candidates', '?'), ', '.join('%s:%d' % (k, v) for k, v in sorted(kinds.items())) or '-')


def _n(step):
    return step.get('candidates') if isinstance(step, dict) and isinstance(step.get('candidates'), int) else None


def _kinds(report, step='plain'):
    """{kind: count} over one step ('plain' = no STUN server, 'stun') of a report."""
    st = (report or {}).get(step)
    return dict(st.get('kinds') or {}) if isinstance(st, dict) else {}


def _local(kinds):
    """('mdns' | 'raw' | 'none') for the host candidates in a {kind: count} map."""
    host = [k for k, v in kinds.items() if k.startswith('host/') and v]
    if not host:
        return 'none'
    return 'mdns' if all(k == 'host/mdns' for k in host) else 'raw'


def local_lines(reports, stun):
    """What the runs say about this PC's LAN address and about the profile mode "Public IP only" (fix 16).  Pure function (unit tested)."""
    dflt, pub = reports.get(DEFAULT), reports.get(PUBLIC_ONLY)
    out = []
    if dflt:
        d = _local(_kinds(dflt)) if _kinds(dflt) else _local(_kinds(dflt, 'stun'))
        if d == 'raw':
            out.append('With --webrtc-ip-handling-policy=default a page sees a raw local address in the host candidate (an ordinary Chrome shows an mDNS name instead; this engine is built '
                       'without mDNS, so no launch switch brings the name back).')
        elif d == 'mdns':
            out.append('With --webrtc-ip-handling-policy=default the host candidate holds an mDNS name, as in an ordinary Chrome.')
    if pub:
        p_plain, p_stun = _kinds(pub), _kinds(pub, 'stun')
        if 'raw' in (_local(p_plain), _local(p_stun)):
            out.append('Even with default_public_interface_only a local address is shown: the profile mode "Public IP only" does not hide it on this engine. Please send this output.')
        elif stun and any(k.startswith('srflx/') for k in p_stun):
            out.append('With --webrtc-ip-handling-policy=default_public_interface_only a page gets the public address through STUN and no local address: the profile mode "Public IP only" '
                       'works on this engine and keeps this PC\'s LAN address private.')
        elif stun and isinstance(pub.get('stun'), dict):
            out.append('With default_public_interface_only no local address is shown, but the STUN server gave no public address (UDP to the Internet blocked here? a firewall rule for chrome.exe?).')
        elif pub.get('plain') is not None:
            out.append('With default_public_interface_only no local address is shown (run without --no-stun to see the public address too).')
    return out


def verdict(reports, stun):
    """Plain-English reading of {variant name: report}.  Pure function (unit tested)."""
    base, dflt = reports.get(BASE) or {}, reports.get(DEFAULT) or {}
    if not dflt or not base:
        return ['One of the two main runs produced no report: nothing to conclude. Run it again with --wait 60.']
    if base.get('type') != 'function':
        return ['This browser has no RTCPeerConnection at all.']
    out = []
    b_plain, d_plain = _n(base.get('plain')), _n(dflt.get('plain'))
    b_stun, d_stun = _n(base.get('stun')), _n(dflt.get('stun'))
    d_srflx = any(k.startswith('srflx/') for k in ((dflt.get('stun') or {}).get('kinds') or {}))
    if b_plain == 0 and (b_stun in (0, None)):
        out.append('As it comes, this engine gathers no candidates%s: its own default blocks WebRTC (ungoogled-chromium: "Disable Non-Proxied UDP").' % (' (not even with a STUN server)' if b_stun == 0 else ''))
    elif b_plain:
        out.append('As it comes, this engine already gathers candidates (%s without a STUN server): the profile modes "Engine default" and "Public IP only" will not differ much.' % b_plain)
    if d_plain:
        if stun and d_srflx:
            out.append('With --webrtc-ip-handling-policy=default it gathers host and public-address candidates (what the host one shows is explained below).')
        elif stun and d_stun is not None:
            out.append('With --webrtc-ip-handling-policy=default it gathers host candidates but the STUN server gave no public address (UDP to the Internet blocked here? a firewall rule for chrome.exe?). Web calls may still fail.')
        else:
            out.append('With --webrtc-ip-handling-policy=default it gathers host candidates (run without --no-stun to see the public address too).')
    elif b_plain == 0:
        pref = _n((reports.get(PREF_DEFAULT) or {}).get('plain'))
        out.append('--webrtc-ip-handling-policy=default changes nothing: this engine does not follow that switch, or something else blocks WebRTC (a firewall rule for chrome.exe, a policy file).%s Please send this output.'
                   % (' The stored preference does work (%s candidates): GhostCore can write it into the profile instead.' % pref if pref else ''))
    old = reports.get(OLD_DEFAULT)
    if old and b_plain is not None and _n(old.get('plain')) is not None:
        if _n(old.get('plain')) == b_plain:
            out.append('The older switch --force-webrtc-ip-handling-policy changes nothing on this engine (GhostCore used it before fix 14; it now uses --webrtc-ip-handling-policy).')
        else:
            out.append('The older switch --force-webrtc-ip-handling-policy is honoured by this engine as well.')
    out.extend(local_lines(reports, stun))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium', default=os.environ.get('GHOSTCORE_CHROMIUM_PATH', ''))
    ap.add_argument('--no-stun', action='store_true', help='do not contact Google\'s STUN server (host candidates only)')
    ap.add_argument('--wait', type=int, default=40, help='seconds to wait for each page')
    ap.add_argument('--arg', action='append', default=[], help='an extra browser flag for every run (e.g. --arg=--headless=new on a server); can be repeated')
    ap.add_argument('--json', default='', help='write the raw reports to this file')
    args = ap.parse_args()
    chromium = args.chromium
    if not chromium:
        sys.path.insert(0, ROOT)
        import stealth_engine
        chromium = stealth_engine.PORTABLE_CHROMIUM if os.path.exists(stealth_engine.PORTABLE_CHROMIUM) else ''
    if not chromium or not os.path.exists(chromium):
        sys.exit('No browser found: run setup_portable_chromium.py, or pass --chromium PATH')
    stun = not args.no_stun
    print('Browser:', chromium)
    print('No address is shown, only the kind of each candidate.%s' % (' The second column asks stun.l.google.com once (like any WebRTC test page); --no-stun skips it.' if stun else ' No STUN server is contacted.'))
    print()
    reports = {}
    width = max(len(v[0]) for v in VARIANTS)
    for name, flags, pref in VARIANTS:
        rep = run_variant(chromium, flags, args.arg, stun, args.wait, pref)
        reports[name] = rep
        if rep is None:
            print('  %-*s NO REPORT' % (width, name))
            continue
        line = '  %-*s no STUN server: %s' % (width, name, describe(rep.get('plain')))
        if stun:
            line += '   |   with STUN: %s' % describe(rep.get('stun'))
        print(line)
    print()
    for line in verdict(reports, stun):
        print(' ', line)
    if args.json:
        with open(args.json, 'w', encoding='utf-8') as f:
            json.dump(reports, f, indent=1)
        print('  raw reports:', args.json)


if __name__ == '__main__':
    main()

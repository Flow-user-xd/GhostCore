#!/usr/bin/env python3
"""GhostCore mismatch probe: does a profile contradict itself, or the real machine's browser, anywhere a website can look?

    python tests\\mismatch_probe\\run_probe.py                      (Windows: uses browser_core\\chrome.exe, two windows open for ~15 s each)
    python tests/mismatch_probe/run_probe.py --chromium /path/to/chrome --json report.json

What it does
  1. Loads probe.js (served from a local web server, like any website) in an untouched browser   -> native.json
  2. Loads the same page in a GhostCore profile started the normal way (stealth_engine.launch_stealth_profile)  -> ghost.json
     The profile is Europe/Berlin, de-DE, an NVIDIA RTX 4070 claim; it uses a throw-away home folder, so your profiles are untouched.
  3. check.py judges the two reports (identity in every context, headers vs JavaScript, canvas / audio / WebGL consistency,
     things that must stay real).  Exit code 0 = every check passed.
On a PC with a real GPU this is the run that says whether the claimed GPU, WebGPU strings, fonts and scrollbars hold up on that machine.
"""
import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import check  # noqa: E402

ACCEPT_CH = 'Sec-CH-UA-Full-Version-List, Sec-CH-UA-Platform-Version, Sec-CH-UA-Arch, Sec-CH-UA-Bitness, Sec-CH-UA-Model, Sec-CH-UA-WoW64, Sec-CH-UA-Full-Version, Sec-CH-Device-Memory'
PROFILE = dict(tz='Europe/Berlin', locale='de-DE', accept='de-DE,de;q=0.9', cores=8, memory=16, width=1920, height=1080,
               vendor='Google Inc. (NVIDIA)', webrtc='Engine',
               renderer='ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)')
BEYOND = dict(cores=24, memory=32)       # --beyond: the profile has the switch "allow claims this PC cannot really have" and claims a big laptop
RESULT = {}
STUN = {'on': False}      # --stun: the page also asks Google's public STUN server once (WebRTC mode "Chrome" / public IP only)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype, extra=None):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        p = self.path.split('?')[0]
        if p in ('/', '/probe.html'):
            return self._send(200, b'<!doctype html><meta charset=utf-8><title>probe</title><body><script src="/probe.js"></script></body>', 'text/html', {'Accept-CH': ACCEPT_CH})
        if p in ('/probe.js', '/sw.js'):
            extra = {'Service-Worker-Allowed': '/'} if p == '/sw.js' else None
            with open(os.path.join(HERE, p[1:]), 'rb') as f:
                return self._send(200, f.read(), 'text/javascript', extra)
        if p == '/echo':
            return self._send(200, json.dumps({k.lower(): v for k, v in self.headers.items()}).encode(), 'application/json', {'Accept-CH': ACCEPT_CH})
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


def run_one(mode, chromium, out_path, wait):
    RESULT.clear()
    srv = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = 'http://127.0.0.1:%d/%s' % (srv.server_address[1], '?stun=1' if STUN['on'] else '')
    tmp = tempfile.mkdtemp(prefix='gc_probe_%s_' % mode)
    env = dict(os.environ, HOME=tmp, USERPROFILE=tmp, GHOSTCORE_GEO_LOOKUP='0')
    if chromium:
        env['GHOSTCORE_CHROMIUM_PATH'] = chromium
    procs, pids = [], []
    try:
        if mode == 'native':
            procs.append(subprocess.Popen([chromium, '--user-data-dir=' + os.path.join(tmp, 'ud'), '--no-first-run', '--no-default-browser-check',
                                           '--window-size=%d,%d' % (PROFILE['width'], PROFILE['height']), url], env=env,
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        else:
            code = r'''
import sys; sys.path.insert(0, %(root)r)
import stealth_engine as se
major = se.get_installed_chromium_version()[0]
ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/%%s.0.0.0 Safari/537.36" %% major
pid, port, bridge = se.launch_stealth_profile("probe1", "probe1", %(width)d, %(height)d, ua, "", 9222, %(url)r, %(vendor)r, %(renderer)r, %(cores)d, %(memory)d,
                                              "", "", %(tz)r, fingerprint_seed="probe1", locale=%(locale)r, accept_language=%(accept)r, webrtc=%(webrtc)r, beyond_pc=%(beyond)r)
print("PID", pid, flush=True)
import time; time.sleep(100000)
''' % dict(root=ROOT, url=url, **dict(PROFILE, beyond=bool(PROFILE.get('beyond'))))
            log = open(os.path.join(tmp, 'launch.log'), 'wb')
            child = subprocess.Popen([sys.executable, '-c', code], env=env, stdout=log, stderr=subprocess.STDOUT, cwd=ROOT)
            procs.append(child)
            t0 = time.time()
            while time.time() - t0 < 30 and not pids:
                time.sleep(0.5)
                for line in open(os.path.join(tmp, 'launch.log'), 'rb').read().decode('utf8', 'replace').splitlines():
                    if line.startswith('PID '):
                        pids.append(int(line.split()[1]))
        t0 = time.time()
        while time.time() - t0 < wait and 'data' not in RESULT:
            time.sleep(0.5)
        ok = 'data' in RESULT
        with open(out_path, 'w', encoding='utf-8') as f:
            json.dump(RESULT.get('data', {}), f, indent=1)
        print('  %-6s %s (%.1f s)' % (mode, 'report received' if ok else 'NO REPORT', time.time() - t0))
        return RESULT.get('data') if ok else None
    finally:
        for pid in pids + [p.pid for p in procs]:
            kill_tree(pid)
        srv.shutdown()
        if os.name != 'nt':
            subprocess.run(['pkill', '-f', tmp], check=False)
        time.sleep(1)
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium', default=os.environ.get('GHOSTCORE_CHROMIUM_PATH', ''))
    ap.add_argument('--json', default='', help='write the full report (native, ghost, results) to this file')
    ap.add_argument('--wait', type=int, default=75, help='seconds to wait for the page to finish')
    ap.add_argument('--webrtc', choices=('Engine', 'Chrome', 'Disabled'), default='Engine',
                    help='WebRTC mode of the profile (default Engine = the engine as it comes; Chrome = behave like an ordinary Chrome; Disabled)')
    ap.add_argument('--stun', action='store_true', help='also ask Google\'s public STUN server once (needed to see the public address in WebRTC mode Chrome)')
    ap.add_argument('--beyond', action='store_true', help='run the profile with the switch "allow claims this PC cannot really have" (24 threads, 32 GB) and report what a website could catch')
    args = ap.parse_args()
    if args.beyond:
        PROFILE.update(BEYOND, beyond=True)
    PROFILE['webrtc'] = args.webrtc
    STUN['on'] = bool(args.stun)
    import stealth_engine
    chromium = args.chromium or (stealth_engine.PORTABLE_CHROMIUM if os.path.exists(stealth_engine.PORTABLE_CHROMIUM) else '')
    if not chromium or not os.path.exists(chromium):
        sys.exit('No browser found: run setup_portable_chromium.py, or pass --chromium PATH')
    major, _full = stealth_engine.get_installed_chromium_version()
    print('Browser:', chromium, '(Chromium %s)' % major)
    out_dir = tempfile.mkdtemp(prefix='gc_probe_out_')
    native = run_one('native', chromium, os.path.join(out_dir, 'native.json'), args.wait)
    # GhostCore reads this PC through the real browser once (host_info) and limits every profile to it; do that now so the profile run
    # below uses exactly what a normal start would use, and so the reading itself is checked against the untouched browser.
    import host_info
    import profile_rules
    host = host_info.refresh(chromium)
    print('  host   %s: %s threads, %s GB, screen %s at %s, %s, platformVersion %s' % (host.get('source'), host.get('threads'), host.get('deviceMemory'),
          host.get('screen'), host.get('dpr'), host.get('os'), host.get('platformVersion')))
    ghost = run_one('ghost', chromium, os.path.join(out_dir, 'ghost.json'), args.wait)
    if not native or not ghost:
        sys.exit('The probe page did not finish in one of the browsers; nothing to judge.')
    import gpu_strings
    wv, wa = gpu_strings.webgpu_adapter(PROFILE['renderer'])
    # The profile claims 8 threads / 16 GB; it may not claim more threads than this PC has, and it reports this PC's own deviceMemory
    # (the Sec-CH-Device-Memory header comes from the real RAM).
    nm = native.get('main') or {}
    beyond = bool(PROFILE.get('beyond'))
    exp = dict(chrome_major=major, webrtc=PROFILE['webrtc'], tz=PROFILE['tz'], langs=['de-DE', 'de'], beyond=beyond,
               cores=PROFILE['cores'] if beyond else min(PROFILE['cores'], nm.get('cores') or PROFILE['cores']),
               mem=PROFILE['memory'] if beyond else (nm.get('mem') if nm.get('mem') is not None else PROFILE['memory']),
               vendor=PROFILE['vendor'], renderer=PROFILE['renderer'], webgpu_vendor=wv, webgpu_arch=wa, host=host,
               css_screen=profile_rules.css_screen({'resolution': {'width': PROFILE['width'], 'height': PROFILE['height']}}, host))
    results = check.evaluate(native, ghost, exp)
    print()
    for status, name, detail in results:
        print('  [%s] %s%s' % (status, name, ('  -> ' + detail) if detail else ''))
    passed, failed = check.summarize(results)
    print('\n%d passed, %d failed' % (passed, failed))
    if args.json:
        with open(args.json, 'w', encoding='utf-8') as f:
            json.dump({'native': native, 'ghost': ghost, 'expected': exp, 'results': results, 'host': host}, f, indent=1, default=str)
        print('full report:', args.json)
    shutil.rmtree(out_dir, ignore_errors=True)
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()

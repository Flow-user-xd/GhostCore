#!/usr/bin/env python3
"""GhostCore mismatch probe: does a profile contradict itself, or the real machine's browser, anywhere a website can look?

    python tests\\mismatch_probe\\run_probe.py                      (Windows: uses browser_core\\chrome.exe; five windows, one after the other, about a minute and a half)
    python tests/mismatch_probe/run_probe.py --chromium /path/to/chrome --json report.json

What it does
  1. Loads the test page (check_page/probe.js, served from a local web server, like any website) in an untouched browser   -> native
  2. Loads the same page in a GhostCore profile started the normal way (stealth_engine.launch_stealth_profile)  -> ghost
     The profile is Europe/Berlin, de-DE, an NVIDIA RTX 4070 claim; it lives in a temporary folder, so your profiles are untouched.
  3. Starts a second throw-away profile twice, with a small proxy that runs inside the probe: the second start must be as good as the first.
  4. Starts a third one behind a fake proxy (tests/leak_audit): what reaches the proxy, and does anything get around it or touch this PC?
  5. check_rules.py judges the reports (identity in every context, headers vs JavaScript, canvas / audio / WebGL consistency,
     things that must stay real).  Exit code 0 = every check passed.
Steps 1, 2 and 5 are the program's own code (profile_check.py): the button "Check this profile" in the dashboard does the same with a profile of yours.
On a PC with a real GPU this is the run that says whether the claimed GPU, WebGPU strings, fonts and scrollbars hold up on that machine.
"""
import argparse
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
sys.path.insert(0, ROOT)

PROFILE = dict(profile_id='probe1', name='probe1', width=1920, height=1080, useragent='', proxy_str='', cpu_cores=8, memory_gb=16, fingerprint_seed='probe1', webrtc='Engine', beyond_pc=False,
               webgl_vendor='Google Inc. (NVIDIA)', webgl_renderer='ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)')
PLACE = dict(timezone_id='Europe/Berlin', locale='de-DE', accept_language='de-DE,de;q=0.9', geolocation={'lat': 52.520008, 'lng': 13.404954, 'source': 'manual'})
BEYOND = dict(cpu_cores=24, memory_gb=32, beyond_pc=True)       # --beyond: the profile has the switch "allow claims this PC cannot really have" and claims a big laptop


@contextlib.contextmanager
def quietly(what):
    """The launch code talks to the console: what it said is shown only when something went wrong."""
    said, t0 = io.StringIO(), time.time()
    try:
        with contextlib.redirect_stdout(said):
            yield
    except Exception as e:
        print('  %-6s NO REPORT: %s\n%s' % (what, e, said.getvalue()[-1500:]))
    else:
        print('  %-6s report received (%.1f s)' % (what, time.time() - t0))


def run_starts(chromium):
    """Start one profile with a proxy twice: [{'start', 'page', 'tab', 'extension'}], each the seconds it took, None when it never happened."""
    import cdp_client
    import check_proxy
    import stealth_engine
    folder, proxy, out = tempfile.mkdtemp(prefix='gc_check_'), check_proxy.StandIn('http'), []

    def asked_for(name, seconds):
        end = time.time() + seconds
        while time.time() < end:
            at = next((e['at'] for e in proxy.events if e.get('path') == '/' + name), None)
            if at is not None:
                return at
            time.sleep(0.05)
        return None
    try:
        for n in ('1', '2'):
            t0, details = time.time(), {}
            pid, _port, bridge = stealth_engine.launch_stealth_profile(**dict(PROFILE, profile_id='probe2', name='probe2', proxy_str=proxy.address), **PLACE, url='http://probe.test/first' + n,
                                                                       wait=True, details=details, engine=chromium, profiles_dir=folder, keep_open=False)
            try:
                started, t0 = round(time.time() - t0, 2), time.time()
                page, t1 = asked_for('first' + n, 15), time.time()
                with cdp_client.CdpConnection(details['where'], timeout=10) as c:
                    c.call('Target.createTarget', {'url': 'http://probe.test/tab' + n})
                tab = asked_for('tab' + n, 12)
                out.append({'start': started, 'page': page and round(page - t0, 2), 'tab': tab and round(tab - t1, 2), 'extension': bridge.diagnostics()['extensionCheckedInAfterSeconds']})
            finally:
                stealth_engine.stop_supervisor(details['where'])
                if not cdp_client.close_browser(details['where'], pid, timeout=10):
                    cdp_client.kill_process_tree(pid)
                bridge.stop()
            time.sleep(1)
    finally:
        proxy.close()
        shutil.rmtree(folder, ignore_errors=True)
    return out


def run_leaks(chromium):
    """The short form of the leak audit: [{'check', 'ok', 'detail'}].  A program of its own, as it wants a home folder of its own."""
    out = tempfile.mkdtemp(prefix='gc_check_')
    try:
        report = os.path.join(out, 'leaks.json')
        said = subprocess.run([sys.executable, os.path.join(ROOT, 'tests', 'leak_audit', 'run.py'), '--quick', '--chromium', chromium, '--json', report], cwd=ROOT,
                              env=dict(os.environ, PYTHONIOENCODING='utf-8'), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180).stdout.decode('utf8', 'replace')
        if not os.path.exists(report):
            print(said[-1500:])
            raise RuntimeError('the audit wrote no report')
        with open(report, encoding='utf-8') as f:
            return [dict(one, check='leaks: ' + one['check']) for one in json.load(f)]
    finally:
        shutil.rmtree(out, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium', default=os.environ.get('GHOSTCORE_CHROMIUM_PATH', ''))
    ap.add_argument('--json', default='', help='write the full report (native, ghost, results) to this file')
    ap.add_argument('--wait', type=int, default=0, help='seconds to wait for the page to finish')
    ap.add_argument('--webrtc', choices=('Engine', 'Chrome', 'Disabled'), default='Engine',
                    help='WebRTC mode of the profile (default Engine = the engine as it comes; Chrome = behave like an ordinary Chrome; Disabled)')
    ap.add_argument('--stun', action='store_true', help='also ask Google\'s public STUN server once (needed to see the public address in WebRTC mode Chrome)')
    ap.add_argument('--beyond', action='store_true', help='run the profile with the switch "allow claims this PC cannot really have" (24 threads, 32 GB) and report what a website could catch')
    ap.add_argument('--no-noise', action='store_true', help="run the profile with this PC's own canvas and sound, without noise")
    args = ap.parse_args()
    if args.chromium:                                 # (before GhostCore's code is loaded: it looks for the browser once, and its version goes into the expected values)
        os.environ['GHOSTCORE_CHROMIUM_PATH'] = os.path.abspath(args.chromium)
    os.environ['GHOSTCORE_GEO_LOOKUP'] = '0'
    import check_rules
    import host_info
    import profile_check
    import stealth_engine
    chromium = args.chromium or (stealth_engine.PORTABLE_CHROMIUM if os.path.exists(stealth_engine.PORTABLE_CHROMIUM) else '')
    if not chromium or not os.path.exists(chromium):
        sys.exit('No browser found: run setup_portable_chromium.py, or pass --chromium PATH')
    chromium = os.path.abspath(chromium)
    if args.wait:
        profile_check.PAGE_SECONDS = args.wait
    arguments, asked = dict(PROFILE, webrtc=args.webrtc, noise=not args.no_noise, **(BEYOND if args.beyond else {})), {'stun': 1} if args.stun else {}
    print('Browser:', chromium, '(Chromium %s)' % stealth_engine.get_installed_chromium_version()[0])
    native = ghost = None
    with quietly('native'):
        native = profile_check.open_untouched(chromium, **asked)
    # GhostCore reads this PC through the real browser once (host_info) and limits every profile to it; do that now so the profile run
    # below uses exactly what a normal start would use, and so the reading itself is checked against the untouched browser.
    host = host_info.refresh(chromium)
    print('  host   %s: %s threads, %s GB, screen %s at %s, %s, platformVersion %s' % (host.get('source'), host.get('threads'), host.get('deviceMemory'),
          host.get('screen'), host.get('dpr'), host.get('os'), host.get('platformVersion')))
    with quietly('ghost'):
        ghost = profile_check.open_profile(arguments, PLACE, chromium, **asked)
    if not native or not ghost:
        sys.exit('The probe page did not finish in one of the browsers; nothing to judge.')
    ghost.update(starts=[], leaks=[])
    with quietly('starts'):
        ghost['starts'] = run_starts(chromium)
    with quietly('leaks'):
        ghost['leaks'] = run_leaks(chromium)
    exp = profile_check.expected(arguments, PLACE, host, native)
    results = check_rules.evaluate(native, ghost, exp)
    print()
    for status, name, detail in results:
        print('  [%s] %s%s' % (status, name, ('  -> ' + detail) if detail else ''))
    passed, failed = check_rules.summarize(results)
    print('\n%d passed, %d failed' % (passed, failed))
    if args.json:
        with open(args.json, 'w', encoding='utf-8') as f:
            json.dump({'native': native, 'ghost': ghost, 'expected': exp, 'results': results, 'host': host}, f, indent=1, default=str)
        print('full report:', args.json)
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()

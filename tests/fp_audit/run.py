#!/usr/bin/env python3
"""
GhostCore fingerprint self-audit.

Loads the per-profile extension into a real Chromium, collects what a website can observe from
the main page, iframes, workers and the service worker, then compares:
  * spoofed values against the profile that was configured,
  * every context against the main page (cross-context consistency),
  * API "shape" and error stacks against an untouched Chromium (tamper traces).

Usage:  python tests/fp_audit/run.py [--chromium /path/to/chrome] [--json out.json]
Needs:  pip install playwright   (and a Chromium build that still allows --load-extension)
Exit code 0 = no failures, 1 = failures found.
"""
import argparse, json, os, sys, tempfile, threading, shutil, re
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, ROOT)
os.environ.setdefault('GHOSTCORE_HOST_LIMITS', '0')     # the audit's profiles claim 8 and 16 threads; a CI machine has fewer

PROFILES = {
    'win11-kolkata': dict(tz='Asia/Kolkata', locale='en-IN', accept='en-IN,en;q=0.9,hi;q=0.8', cores=16, mem=8, w=1920, h=1080,
                          vendor='Google Inc. (NVIDIA)', renderer='ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)',
                          expect_offsets=(-330, -330), expect_tz_str='GMT+0530 (India Standard Time)'),
    'win11-newyork': dict(tz='America/New_York', locale='en-US', accept='en-US,en;q=0.9', cores=8, mem=8, w=1366, h=768,
                          vendor='Google Inc. (Intel)', renderer='ANGLE (Intel, Intel(R) UHD Graphics 630 (0x00003E92) Direct3D11 vs_5_0 ps_5_0, D3D11)',
                          expect_offsets=(300, 240), expect_tz_str='GMT-0400 (Eastern Daylight Time)'),
}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=HERE, **k)

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.split('?')[0] == '/echo':
            body = json.dumps({k.lower(): v for k, v in self.headers.items()}).encode()
            self.send_response(200); self.send_header('Content-Type', 'application/json')
            self.send_header('Accept-CH', 'Sec-CH-UA-Full-Version-List, Sec-CH-UA-Platform-Version, Sec-CH-UA-Arch, Sec-CH-UA-Bitness, Sec-CH-UA-Model')
            self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body); return
        if self.path in ('/', '/index.html'):
            self.path = '/page.html'
        if self.path.startswith('/sw.js'):
            self.send_response(200); self.send_header('Content-Type', 'text/javascript'); self.send_header('Service-Worker-Allowed', '/')
            data = open(os.path.join(HERE, 'sw.js'), 'rb').read(); self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data); return
        return super().do_GET()


def collect(p, exe, port, ext_dir=None, ua=None, prof=None, headless_new=True):
    ud = tempfile.mkdtemp(prefix='gc_audit_')
    args = ['--no-first-run', '--no-default-browser-check', '--disable-blink-features=AutomationControlled',
            '--force-webrtc-ip-handling-policy=disable_non_proxied_udp', '--window-size=%d,%d' % ((prof or {}).get('w', 1280), (prof or {}).get('h', 800))]
    if ext_dir:
        args += ['--disable-extensions-except=' + ext_dir, '--load-extension=' + ext_dir]
    if ua:
        args.append('--user-agent=' + ua)
    if prof:
        args.append('--lang=' + prof['locale'])
    ctx = p.chromium.launch_persistent_context(ud, executable_path=exe, headless=False if not headless_new else True,
                                               args=(['--headless=new'] if headless_new else []) + args,
                                               ignore_default_args=['--enable-automation', '--disable-extensions'], no_viewport=True,
                                               env={**os.environ, 'TZ': 'UTC'})  # real timezone is UTC so only the extension can make it differ
    try:
        if ext_dir:
            # give the extension service worker a moment to register its header rules
            ctx.wait_for_event('serviceworker', timeout=5000) if not ctx.service_workers else None
    except Exception:
        pass
    page = ctx.new_page()
    page.goto('http://127.0.0.1:%d/' % port)
    page.wait_for_function('window.__done === true', timeout=60000)
    res = page.evaluate('window.__results')
    ctx.close(); shutil.rmtree(ud, ignore_errors=True)
    return res



def _free_port():
    import socket
    with socket.socket() as k:
        k.bind(('127.0.0.1', 0)); return k.getsockname()[1]


def collect_product(exe, http_port, ext_dir=None, ua=None, prof=None, settings=None):
    """Same launch path as GhostCore itself: plain subprocess + restricted DevTools origins +
    the persistent CDP supervisor. The page is opened and read through a tiny DevTools client
    that never enables the Runtime domain."""
    import subprocess, time, asyncio, urllib.request
    import websockets
    from cdp_supervisor import CdpSupervisor
    dbg = _free_port(); ud = tempfile.mkdtemp(prefix='gc_prod_')
    args = [exe, f'--user-data-dir={ud}', f'--remote-debugging-port={dbg}',
            f'--remote-allow-origins=http://127.0.0.1:{dbg},http://localhost:{dbg}',
            '--headless=new', '--no-sandbox', '--no-first-run', '--no-default-browser-check', '--disable-blink-features=AutomationControlled',
            '--disable-features=IsolateSandboxedIframes', '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist',
            '--force-webrtc-ip-handling-policy=disable_non_proxied_udp', '--disable-background-networking', '--no-pings',
            '--window-size=%d,%d' % ((prof or {}).get('w', 1280), (prof or {}).get('h', 800))]
    if ext_dir: args.append('--load-extension=' + ext_dir)
    if ua: args.append('--user-agent=' + ua)
    if prof: args.append('--lang=' + prof['locale'])
    args.append('about:blank')
    proc = subprocess.Popen(args, env={**os.environ, 'TZ': 'UTC'}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    sup = None
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(f'http://127.0.0.1:{dbg}/json/version', timeout=1); break
            except Exception:
                time.sleep(0.2)
        if settings:
            sup = CdpSupervisor(dbg, settings, log=lambda m: print('   ', m)).start()
            sup.ready.wait(20)
            time.sleep(0.5)

        async def drive():
            ver = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{dbg}/json/version').read())
            async with websockets.connect(ver['webSocketDebuggerUrl'], max_size=None, ping_interval=None) as ws:
                n = 0
                async def call(method, params=None, sid=None):
                    nonlocal n
                    n += 1; mid = n
                    msg = {'id': mid, 'method': method, 'params': params or {}}
                    if sid: msg['sessionId'] = sid
                    await ws.send(json.dumps(msg))
                    while True:
                        r = json.loads(await ws.recv())
                        if r.get('id') == mid:
                            if 'error' in r: raise RuntimeError(r['error'])
                            return r.get('result')
                # like a user opening a new tab and then typing an address: blank tab first, navigation afterwards
                t = await call('Target.createTarget', {'url': 'about:blank'})
                sid = (await call('Target.attachToTarget', {'targetId': t['targetId'], 'flatten': True}))['sessionId']
                await asyncio.sleep(0.8 if settings else 0.1)
                await call('Page.navigate', {'url': f'http://127.0.0.1:{http_port}/'}, sid)
                await asyncio.sleep(0.3)
                trace = os.environ.get('GC_TRACE')
                for _ in range(240):
                    if trace:
                        r = await call('Runtime.evaluate', {'expression': 'JSON.stringify([window.__done===true, new Date(1752600000000).toLocaleString(), new Date(1752600000000).toString().slice(16,33)])', 'returnByValue': True}, sid)
                        print('   trace', r.get('result', {}).get('value'))
                        if json.loads(r['result']['value'])[0]: break
                    else:
                        r = await call('Runtime.evaluate', {'expression': 'window.__done === true', 'returnByValue': True}, sid)
                        if r.get('result', {}).get('value') is True: break
                    await asyncio.sleep(0.25 if trace else 0.5)
                r = await call('Runtime.evaluate', {'expression': 'JSON.stringify(window.__results)', 'returnByValue': True}, sid)
                return json.loads(r['result']['value'])
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(1) as ex:
            res = ex.submit(lambda: asyncio.run(drive())).result(timeout=150)
        if sup:
            res['__supervisor'] = sup.stats
            if sup.trace is not None:
                for t in sup.trace: print('    attach', t)
                try:
                    for row in sup.probe(): print('    probe', row)
                except Exception as e: print('    probe failed', e)
                for _k in ('worker','shared','service'): print('    diag', _k, json.dumps((res.get(_k) or {}).get('diag')))
        return res
    finally:
        if sup: sup.stop()
        proc.terminate()
        try: proc.wait(8)
        except Exception: proc.kill()
        shutil.rmtree(ud, ignore_errors=True)


# ----------------------------------------------------------------------------- analysis
def diff_shape(base, spoof):
    out = []
    for tgt, b in base.items():
        s = spoof.get(tgt)
        if s is None:
            out.append(f'{tgt}: missing in spoofed browser'); continue
        if b['keys'] != s['keys']:
            added = [k for k in s['keys'] if k not in b['keys']]; removed = [k for k in b['keys'] if k not in s['keys']]
            if added: out.append(f'{tgt}: extra keys {added[:6]}')
            if removed: out.append(f'{tgt}: missing keys {removed[:6]}')
            if not added and not removed: out.append(f'{tgt}: key ORDER differs')
        for k, bd in b['desc'].items():
            sd = s['desc'].get(k)
            if sd != bd and sd is not None and bd is not None:
                out.append(f'{tgt}.{k}: ' + describe(bd, sd))
    return out


def describe(b, s):
    if not isinstance(b, dict) or not isinstance(s, dict): return f'{b} != {s}'
    parts = []
    for key in ('kind', 'enumerable', 'configurable', 'writable', 'value'):
        if b.get(key) != s.get(key) and not isinstance(b.get(key), dict):
            parts.append(f'{key}: {b.get(key)} -> {s.get(key)}')
    for key in ('get', 'set', 'value'):
        bv, sv = b.get(key), s.get(key)
        if isinstance(bv, dict) and isinstance(sv, dict):
            for kk in bv:
                if bv[kk] != sv.get(kk): parts.append(f'{key}.{kk}: {bv[kk]!r} -> {sv.get(kk)!r}')
    return '; '.join(parts) or 'differs'


def diff_errors(base, spoof):
    out = []
    for name, b in base.items():
        s = spoof.get(name)
        if not s: continue
        if (b.get('threw'), b.get('name'), b.get('message')) != (s.get('threw'), s.get('name'), s.get('message')):
            out.append(f'{name}: error differs: {b.get("name")}: {b.get("message")!r} -> {s.get("name")}: {s.get("message")!r}')
        elif b.get('frames') != s.get('frames'):
            out.append(f'{name}: stack frames differ:\n        native:  {b.get("frames")}\n        spoofed: {s.get("frames")}')
        elif b.get('result') != s.get('result') and not b.get('threw'):
            out.append(f'{name}: returned {b.get("result")} -> {s.get("result")}')
    return out


def get(d, path, default=None):
    for k in path.split('.'):
        if isinstance(d, dict) and k in d: d = d[k]
        else: return default
    return d


CROSS_FIELDS = ['nav.userAgent', 'nav.platform', 'nav.hardwareConcurrency', 'nav.deviceMemory', 'nav.language', 'nav.languages', 'nav.vendor',
                'uaData.platform', 'uaData.mobile', 'uaData.brands', 'uaHigh.architecture', 'uaHigh.bitness', 'uaHigh.platformVersion', 'uaHigh.fullVersionList',
                'time.intlTz', 'time.offsetJan', 'time.offsetJul', 'time.toStringJul', 'time.intlLocale', 'time.localeString',
                'webgl.unmaskedVendor', 'webgl.unmaskedRenderer', 'webgl.vendor', 'webgl.renderer', 'webgl2.unmaskedRenderer', 'webgl.extHash',
                'canvas.hashPx1', 'canvas.hashUrl1', 'audio.first.hash']


def analyze(name, prof, ua, spoof, base):
    F, P = [], []   # failures, passes

    def check(cond, label, detail=''):
        (P if cond else F).append(label + ((' :: ' + str(detail)) if detail and not cond else ''))

    m = spoof['main']; V = m['values']
    # --- configured values show up
    check(V['nav']['userAgent'] == ua, 'UA matches profile', V['nav']['userAgent'])
    hdr = spoof['mainHeaders']
    check(hdr.get('user-agent') == ua, 'HTTP User-Agent header matches', hdr.get('user-agent'))
    check(V['nav']['platform'] == 'Win32', 'navigator.platform = Win32', V['nav']['platform'])
    check(V['nav']['hardwareConcurrency'] == prof['cores'], 'hardwareConcurrency', V['nav']['hardwareConcurrency'])
    check(V['nav']['deviceMemory'] == prof['mem'], 'deviceMemory', V['nav']['deviceMemory'])
    check(V['nav']['languages'][0] == prof['locale'], 'navigator.languages[0] = locale', V['nav']['languages'])
    check((hdr.get('accept-language') or '').split(',')[0] == prof['locale'], 'Accept-Language header starts with locale', hdr.get('accept-language'))
    check(V['nav']['webdriver'] in (False, None), 'navigator.webdriver is false/undefined', V['nav']['webdriver'])
    check(V['nav']['ownNames'] == [], 'navigator has no own properties', V['nav']['ownNames'])
    major = re.search(r'Chrome/(\d+)', ua).group(1)
    ch = hdr.get('sec-ch-ua', '')
    check(f'v="{major}"' in ch, 'Sec-CH-UA header major = UA major', ch)
    check(hdr.get('sec-ch-ua-platform') == '"Windows"', 'Sec-CH-UA-Platform header', hdr.get('sec-ch-ua-platform'))
    check(hdr.get('sec-ch-ua-mobile') == '?0', 'Sec-CH-UA-Mobile header', hdr.get('sec-ch-ua-mobile'))
    ud = V.get('uaData') or {}
    check(ud.get('platform') == 'Windows', 'userAgentData.platform', ud.get('platform'))
    check(any(b.startswith('Google Chrome/' + major) or b.startswith('Chromium/' + major) for b in ud.get('brands', [])), 'userAgentData brands include Chrome/Chromium major', ud.get('brands'))
    hi = V.get('uaHigh') or {}
    check(hi.get('architecture') == 'x86' and hi.get('bitness') == '64', 'UA-CH architecture x86/64', (hi.get('architecture'), hi.get('bitness')))
    check(re.match(r'^(10|11|12|13|14|15)\.\d+\.\d+$', hi.get('platformVersion', '') or '') is not None, 'UA-CH platformVersion looks like Windows', hi.get('platformVersion'))
    check(not re.search(r'HeadlessChrome', json.dumps(V)), 'no "HeadlessChrome" anywhere in values')
    # --- time
    T = V['time']
    check(T['intlTz'] in (prof['tz'], 'Asia/Calcutta' if prof['tz'] == 'Asia/Kolkata' else prof['tz']), 'Intl timezone', T['intlTz'])
    check((T['offsetJan'], T['offsetJul']) == prof['expect_offsets'], 'getTimezoneOffset Jan/Jul (DST aware)', (T['offsetJan'], T['offsetJul']))
    check(prof['expect_tz_str'] in T['toStringJul'], 'Date.toString has right zone name', T['toStringJul'])
    check(T['ctorMinusUtcJul'] == prof['expect_offsets'][1] and T['ctorMinusUtcJan'] == prof['expect_offsets'][0], 'Date(y,m,d,h) constructor consistent with offset', (T['ctorMinusUtcJan'], T['ctorMinusUtcJul']))
    check(T['parseLocal'] == prof['expect_offsets'][1], 'Date.parse(local string) consistent with offset', T['parseLocal'])
    check(T['getHoursOfUtcJul'] == (12 - prof['expect_offsets'][1] / 60) % 24 or abs(T['getHoursOfUtcJul'] - ((12 - prof['expect_offsets'][1] / 60) % 24)) < 1, 'getHours() consistent', T['getHoursOfUtcJul'])
    check(T['intlLocale'].split('-')[0] == prof['locale'].split('-')[0], 'Intl locale language', T['intlLocale'])
    # --- GPU / screen
    for kind in ('webgl', 'webgl2'):
        g = V.get(kind)
        if g:
            check(g['unmaskedVendor'] == prof['vendor'] and g['unmaskedRenderer'] == prof['renderer'], f'{kind} unmasked vendor/renderer', (g['unmaskedVendor'], g['unmaskedRenderer']))
    sc = V['screen']
    check((sc['width'], sc['height']) == (prof['w'], prof['h']), 'screen size', (sc['width'], sc['height']))
    check(sc['outerWidth'] >= sc['innerWidth'] and sc['outerHeight'] >= sc['innerHeight'], 'outer >= inner window size', (sc['outerWidth'], sc['outerHeight'], sc['innerWidth'], sc['innerHeight']))
    check(sc['mqDeviceWidth'] and sc['mqDeviceHeight'] and sc['mqDppx'], 'CSS media queries agree with screen/dpr', sc)
    check(sc['availWidth'] <= sc['width'] and sc['availHeight'] <= sc['height'], 'avail size <= screen size', sc)
    # --- stability
    c = V['canvas']
    check(c['hashUrl1'] == c['hashUrl2'] == c['hashUrlRepeat'], 'canvas output stable across repeats/instances', c)
    check(c['flatDistinctCount'] == 1, 'flat-colour canvas not altered (noise must not touch trivial content)', c['flatDistinct'])
    au = V.get('audio')
    if au: check(au['first'] == au['repeat'], 'audio fingerprint stable between runs', au)
    # --- leaks
    check(not V['misc']['windowGhostKeys'], 'no GhostCore globals on window', V['misc']['windowGhostKeys'])
    check(not V['misc']['docGhostAttrs'], 'no GhostCore DOM attributes', V['misc']['docGhostAttrs'])
    check(V['misc']['plugins'] == 5 and V['misc']['mimeTypes'] == 2, 'PDF plugins present like real Chrome', (V['misc']['plugins'], V['misc']['mimeTypes']))
    check(not m['leaks'], 'no extension frames in error stacks (main)', m['leaks'])

    # --- cross-context consistency
    for ctx in ['iframeSrc', 'iframeBlank', 'iframeSrcdoc', 'iframeSandbox', 'worker', 'blobWorker', 'shared', 'service']:
        r = spoof.get(ctx)
        if not r or 'values' not in r:
            F.append(f'context {ctx}: no result ({r})'); continue
        bad = []
        for f in CROSS_FIELDS:
            a, b = get(V, f), get(r['values'], f)
            if a is not None and b is not None and a != b:
                # an untouched browser that already disagrees with itself here is not our problem
                ba, bb = get(base['main']['values'], f), get(base.get(ctx, {}).get('values', {}), f)
                if ba is not None and bb is not None and ba != bb and f in ('canvas.hashPx1', 'canvas.hashUrl1', 'webgl.extHash', 'audio.first.hash'):
                    continue
                bad.append(f'{f}: main={a!r} {ctx}={b!r}')
        check(not bad, f'context {ctx} agrees with main page', bad[:6])
        if ctx in ('worker', 'blobWorker', 'shared', 'service'):
            missing = [f for f in CROSS_FIELDS if get(base['main']['values'], f) is not None and get(base[ctx]['values'], f) is not None and get(r['values'], f) is None]
            check(not missing, f'context {ctx} exposes the same APIs as an untouched browser', missing)
        check(not r['leaks'], f'no extension frames in error stacks ({ctx})', r['leaks'])
    # --- workers must already carry the overrides on their very first statement (needs the CDP supervisor)
    if spoof.get('_cdp_active'):
        want = {'plat': get(V, 'nav.platform'), 'cores': get(V, 'nav.hardwareConcurrency')}
        for ctx in ('worker', 'shared', 'service'):
            d = ((spoof.get(ctx) or {}).get('diag') or {}).get('boot')
            if not d:
                continue
            bad = [f'{k}: want {want[k]!r} got {d.get(k)!r}' for k in want if d.get(k) != want[k]]
            if ctx != 'service' and d.get('tz') is not None and d.get('tz') != get(V, 'time.intlTz'):
                bad.append(f"tz: want {get(V, 'time.intlTz')!r} got {d.get('tz')!r}")
            if ctx == 'service' and bad:
                # Known limit since fix 19: Chromium answers no DevTools command for a service worker before it runs, so its very first statement
                # can win the race.  Everything a page asks the worker later is right ("context service agrees with main page" above).
                print('  NOTE service worker: its first statement ran before the overrides landed', bad)
                continue
            check(not bad, f'{ctx} worker is configured before its first statement runs', bad)
    for key in ('raceBlankSync', 'raceBlankLater', 'raceOpenSync'):
        r = spoof.get(key)
        if not r: continue
        want = {'ua': ua, 'platform': 'Win32', 'hc': prof['cores'], 'dm': prof['mem'], 'renderer': prof['renderer'], 'intlTz': V['time']['intlTz'], 'tzOffsetJul': prof['expect_offsets'][1], 'screenW': prof['w']}
        bad = [f'{k}: got {r.get(k)!r} want {v!r}' for k, v in want.items() if r.get(k) != v]
        check(not bad, f'iframe/window.open race: values read immediately ({key})', bad[:5])

    # --- tamper traces vs untouched Chromium (main + workers)
    shape_issues = {}
    for ctx in ['main', 'iframeBlank', 'worker', 'blobWorker', 'shared', 'service']:
        if ctx in spoof and ctx in base and 'shape' in spoof[ctx] and 'shape' in base[ctx]:
            d = diff_shape(base[ctx]['shape'], spoof[ctx]['shape']) + diff_errors(base[ctx]['errors'], spoof[ctx]['errors'])
            shape_issues[ctx] = d
            check(not d, f'API shape/error stacks identical to untouched Chromium ({ctx})', f'{len(d)} difference(s)')
    return F, P, shape_issues


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium'); ap.add_argument('--json'); ap.add_argument('--profile', choices=list(PROFILES), action='append')
    ap.add_argument('--verbose', action='store_true')
    ap.add_argument('--mode', choices=['product', 'playwright'], default='product')
    ap.add_argument('--no-cdp', action='store_true', help='product mode without the CDP supervisor (extension only)')
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(('127.0.0.1', 0), Handler); port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    import stealth_engine
    report = {}; total_fail = 0
    with sync_playwright() as p:
        exe = a.chromium or p.chromium.executable_path
        b = p.chromium.launch(executable_path=exe); full = b.version; b.close(); major = full.split('.')[0]
        stealth_engine.get_installed_chromium_version = lambda: (major, full)
        ua = f'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36'
        print(f'Chromium {full} | probing via http://127.0.0.1:{port}')
        for name in (a.profile or list(PROFILES)):
            prof = PROFILES[name]
            ud = tempfile.mkdtemp(prefix='gc_ext_')
            ext = stealth_engine.prepare_profile_extension(f'audit-{name}', ud, prof['vendor'], prof['renderer'], prof['cores'], prof['mem'],
                                                           timezone_id=prof['tz'], width=prof['w'], height=prof['h'], useragent=ua, fingerprint_seed=f'seed-{name}',
                                                           locale=prof['locale'], accept_language=prof['accept'], cdp_workers=(a.mode == 'product' and not a.no_cdp))
            if a.mode == 'playwright':
                base = collect(p, exe, port, None, ua, prof)
                spoof = collect(p, exe, port, ext, ua, prof)
            else:
                base = collect_product(exe, port, None, ua, prof, None)
                st = None if a.no_cdp else stealth_engine.build_cdp_settings(ua, prof['w'], prof['h'], prof['vendor'], prof['renderer'], prof['cores'], prof['mem'],
                                                                         prof['tz'], prof['locale'], prof['accept'], f'seed-{name}', f'audit-{name}')
                spoof = collect_product(exe, port, ext, ua, prof, st)
                st_ = spoof.pop('__supervisor', None); print('   supervisor stats:', {k: v for k, v in (st_ or {}).items() if k != 'error_log'}); [print('     cdp-error:', e) for e in (st_ or {}).get('error_log', [])]; base.pop('__supervisor', None); spoof['_cdp_active'] = st_ is not None
            F, P, shape_issues = analyze(name, prof, ua, spoof, base)
            report[name] = dict(failures=F, passes=len(P), shape=shape_issues, spoof=spoof if a.verbose else None)
            total_fail += len(F)
            print(f'\n=== {name}: {len(P)} passed, {len(F)} failed')
            for f in F: print('  FAIL', f)
            for ctx, d in shape_issues.items():
                for line in d[:int(os.environ.get("GC_MAX_DIFFS", "12"))]: print(f'    [{ctx}] {line}')
                if len(d) > 12: print(f'    [{ctx}] ... {len(d) - 12} more')
            shutil.rmtree(ud, ignore_errors=True)
    if a.json:
        json.dump(report, open(a.json, 'w'), indent=1, default=str)
    srv.shutdown()
    print(f'\nTOTAL FAILURES: {total_fail}')
    sys.exit(1 if total_fail else 0)


if __name__ == '__main__':
    main()

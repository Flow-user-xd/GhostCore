"""Real-browser check of the dashboard's profile editor (needs Playwright + a Chromium; not part of the unit-test run).

Starts the real server from a throw-away copy with a fake snapshot of "this PC", opens the dashboard, and drives the editor the way
a person would: every graphics card, every machine preset, the Randomize button, quick random, bulk generation, editing a broken
profile, clone.  After every step the controls must describe one believable machine that this PC can claim, and what is stored by the
server must too.

    python tests/profile_editor_check.py [--chromium /path/to/chrome] [--host this-pc|qhd-125|win10-small]
Exit code 0 = everything held.
"""
import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
import host_info  # noqa: E402
import profile_rules as pr  # noqa: E402

TOKEN = 'unit-test-token-0123456789abcdef0123456789'


def card(maker, name, number, architecture):
    return {'gl': {'vendor': f'Google Inc. ({maker})', 'renderer': f'ANGLE ({maker}, {name} (0x{number:08X}) Direct3D11 vs_5_0 ps_5_0, D3D11)'}, 'webgpu': {'vendor': maker.lower(), 'architecture': architecture}}


HOSTS = {
    'this-pc': {'threads': 12, 'deviceMemory': 16, 'screen': [1920, 1080], 'avail': [1920, 1032], 'dpr': 1, 'uad': {'platformVersion': '19.0.0'}, 'uadPlatform': 'Windows',
                **card('AMD', 'AMD Radeon(TM) Graphics', 0x1681, 'rdna-2')},
    'qhd-125': {'threads': 20, 'deviceMemory': 32, 'screen': [2048, 1152], 'avail': [2048, 1104], 'dpr': 1.25, 'uad': {'platformVersion': '15.0.0'}, 'uadPlatform': 'Windows',
                **card('NVIDIA', 'NVIDIA GeForce RTX 4070', 0x2786, 'lovelace')},
    'win10-small': {'threads': 8, 'deviceMemory': 8, 'screen': [1366, 768], 'avail': [1366, 728], 'dpr': 1, 'uad': {'platformVersion': '10.0.0'}, 'uadPlatform': 'Windows',
                    **card('Intel', 'Intel(R) UHD Graphics 620', 0x5917, 'gen-9')},
}
COPY = sorted(n for n in os.listdir(ROOT) if n.endswith('.py')) + ['index.html', 'index.css', 'app.js', 'boot.js', 'matrix_bg.js', 'rabbit.js', 'favicon.ico']

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print('  FAIL', msg)
    return cond


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def start_server(tmp, host_raw):
    app = os.path.join(tmp, 'app')
    os.makedirs(app)
    for name in COPY:
        if os.path.exists(os.path.join(ROOT, name)):
            shutil.copy(os.path.join(ROOT, name), app)
    for folder in ('assets', 'src', 'ghostcore_extension'):
        shutil.copytree(os.path.join(ROOT, folder), os.path.join(app, folder))
    with open(os.path.join(app, 'profiles.json'), 'w') as f:
        json.dump([], f)
    snap = os.path.join(tmp, 'host_snapshot.json')
    import stealth_engine
    key = str(stealth_engine.get_installed_chromium_version()[1] or '')
    old = host_info.SNAPSHOT_FILE
    host_info.SNAPSHOT_FILE = snap
    host_info._write_file(host_info._from_browser(host_raw, key), key)
    host_info.SNAPSHOT_FILE = old
    port = free_port()
    env = dict(os.environ, HOME=tmp, USERPROFILE=tmp, GHOSTCORE_PORT=str(port), GHOSTCORE_GEO_LOOKUP='0', GHOSTCORE_ENGINE_CHECK='0', GHOSTCORE_API_TOKEN=TOKEN,
               GHOSTCORE_HOST_SNAPSHOT_FILE=snap, GHOSTCORE_HOST_SNAPSHOT='0', PYTHONIOENCODING='utf-8')
    proc = subprocess.Popen([sys.executable, 'server.py', '--no-browser'], cwd=app, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            socket.create_connection(('127.0.0.1', port), timeout=0.3).close()
            return proc, port
        except OSError:
            time.sleep(0.1)
    raise RuntimeError('server did not start')


def api(port, method, path, body=None):
    req = urllib.request.Request(f'http://127.0.0.1:{port}{path}', method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={'X-GhostCore-Token': TOKEN, 'Content-Type': 'application/json'})
    return json.loads(urllib.request.urlopen(req, timeout=20).read())


def stored_profiles(port):
    d = api(port, 'GET', '/api/profiles')
    return d['profiles'] if isinstance(d, dict) else d


# what the open editor currently says, plus the verdict of the shared rules on it
READ_EDITOR = """() => {
  const R = window.GCRules, host = window.GC_HOST;
  const hw = (() => { const v = id => (document.getElementById(id) || {}).value;
    const g = R.gpuByKey(v('modal-gpu')); const wh = (v('modal-res-preset') || '').split('x').map(Number);
    return { os: v('modal-os'), resolution: { width: wh[0], height: wh[1], dpr: 1 }, useragent: v('modal-ua'),
      hardware: { cpuCores: parseInt(v('modal-cpu'), 10), memoryGb: parseInt(v('modal-ram'), 10), webGlVendor: v('modal-webgl-vendor'), webGlRenderer: v('modal-webgl-renderer'), ...((document.getElementById('modal-beyond') || {}).checked ? { beyondPc: true } : {}) }, gpuKey: v('modal-gpu') }; })();
  const opts = id => Array.from(document.getElementById(id).options).map(o => ({ value: o.value, disabled: o.disabled, text: o.textContent }));
  return { hw, issues: R.issues(hw, host), kin: ((document.querySelector('#modal-coherence [data-kin]') || {}).dataset || {}).kin || '', coherence: (document.getElementById('modal-coherence') || {}).innerText || '',
           cpu: opts('modal-cpu'), ram: opts('modal-ram'), res: opts('modal-res-preset'), os: opts('modal-os'), ua: hw.useragent,
           beyondNow: (document.getElementById('modal-beyond-now') || {}).innerText || '', beyondOn: !!(document.getElementById('modal-beyond') || {}).checked };
}"""


RARE = {'soft:threads-rare', 'soft:ram-rare'}          # selectable on purpose, with a warning
BEYOND = {'soft:beyond-threads', 'soft:beyond-memory', 'soft:beyond-screen'}      # only with the "beyond this PC" switch


def verify_editor(page, label, real_host, major, unusual_pairing_ok=False, beyond=False):
    """The open editor must describe one machine the rules accept.  `beyond`: the "allow choices this PC cannot really have" box is
    ticked, so the option lists come from the PC without its limits and the only extra findings allowed are the ones that say what
    a website could catch.  unusual_pairing_ok: the card belongs to an existing profile and this PC cannot pair it with its usual
    hardware; then the only requirement is that nothing exceeds this PC and the coherence line warns instead of ticking."""
    host = pr.limits_off(real_host) if beyond else real_host
    st = page.evaluate(READ_EDITOR)
    hw = st['hw']
    check(st['beyondOn'] == beyond, f'{label}: the "beyond this PC" box is {st["beyondOn"]}, expected {beyond}')
    g = next((x for x in pr.GPUS if x.key == hw['gpuKey']), None)
    claimable = g is not None and pr.allowed_threads(g, host) and pr.allowed_ram(g, host) and pr.allowed_panels(g, host)
    codes = [i[0] for i in st['issues']]
    soft_ok = RARE | (BEYOND if beyond else set())
    if claimable or not unusual_pairing_ok:
        check(set(codes) <= soft_ok, f'{label}: rules say {st["issues"]}')
        shown = [c for c in codes if c not in BEYOND]
        check(st['coherence'].startswith('⚠' if shown else '✓'), f'{label}: coherence line is "{st["coherence"][:80]}" for {codes}')
        check(st['kin'] == pr.kinship(g, real_host), f'{label}: says "{st["kin"]}" about the relation to the real card, the rules say "{pr.kinship(g, real_host)}"')
    else:
        check(not [i for i in st['issues'] if not i[0].startswith('soft:')], f'{label}: hard issues {st["issues"]}')
        check(st['coherence'].startswith('⚠'), f'{label}: coherence line should warn: "{st["coherence"][:80]}"')
    if st['hw']['hardware'].get('beyondPc'):
        diffs = pr.host_differences(st['hw'], real_host)
        check(sorted(c for c in codes if c in BEYOND) == sorted('soft:beyond-' + c for c, _t in diffs), f'{label}: beyond findings {codes} != {diffs}')
        check(('could catch' in st['beyondNow']) == bool(diffs), f'{label}: the box says "{st["beyondNow"][:60]}" for {diffs}')
    if check(g is not None, f'{label}: unknown gpu {hw["gpuKey"]}'):
        check(hw['hardware']['webGlVendor'] == g.vendor and hw['hardware']['webGlRenderer'] == g.renderer, f'{label}: vendor/renderer not derived from the card')
        if claimable:
            check(hw['hardware']['cpuCores'] in g.threads and hw['hardware']['memoryGb'] in g.ram, f'{label}: threads/RAM not of the card class')
            allowed_t = {str(t) for t in pr.allowed_threads(g, host)}
            check({o['value'] for o in st['cpu']} == allowed_t, f'{label}: thread options {[o["value"] for o in st["cpu"]]} != {sorted(allowed_t)}')
            allowed_r = {str(r) for r in pr.allowed_ram(g, host)}
            check({o['value'] for o in st['ram']} == allowed_r, f'{label}: RAM options differ')
            allowed_p = {f'{p["w"]}x{p["h"]}' for p in pr.allowed_panels(g, host)}
            check({o['value'] for o in st['res']} == allowed_p, f'{label}: screen options differ')
        else:
            # a card this PC cannot pair with its usual hardware: each list keeps what the card allows and falls back to this PC's own
            # value only when nothing is left
            want_t = [str(x) for x in (pr.allowed_threads(g, host) or [host['threads']])]
            want_r = [str(x) for x in (pr.allowed_ram(g, host) or [host['deviceMemory']])]
            check([o['value'] for o in st['cpu']] == want_t, f'{label}: thread options {[o["value"] for o in st["cpu"]]} != {want_t}')
            check([o['value'] for o in st['ram']] == want_r, f'{label}: RAM options {[o["value"] for o in st["ram"]]} != {want_r}')
            check(int(hw['hardware']['cpuCores']) <= host['threads'], f'{label}: claims {hw["hardware"]["cpuCores"]} threads on a {host["threads"]}-thread PC')
            check(pr.device_memory(hw['hardware']['memoryGb']) == host['deviceMemory'], f'{label}: RAM {hw["hardware"]["memoryGb"]} GB does not show as this PC\'s {host["deviceMemory"]} GB bucket')
    check(f'Chrome/{major}.0.0.0' in st['ua'], f'{label}: UA {st["ua"]}')
    if real_host.get('os'):
        check(hw['os'] == real_host['os'], f'{label}: system {hw["os"]} is not this PC\'s {real_host["os"]}')
        check(all(o['disabled'] for o in st['os'] if o['value'] != real_host['os']), f'{label}: the other Windows is selectable')
    return st


def run(args):
    from playwright.sync_api import sync_playwright
    tmp = tempfile.mkdtemp(prefix='gc_editor_')
    proc, port = start_server(tmp, HOSTS[args.host])
    base = f'http://127.0.0.1:{port}'
    errors = []
    try:
        host = api(port, 'GET', '/api/host')['host']
        major = str(json.loads(urllib.request.urlopen(urllib.request.Request(base + '/api/version', headers={'X-GhostCore-Token': TOKEN})).read())['major'])
        print(f'host: {host["threads"]} threads, {host["deviceMemory"]} GB, screen {host["screen"]} at {host["dpr"]}, {host["os"]}')
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=args.chromium, headless=True, args=['--no-sandbox'])
            page = browser.new_page(viewport={'width': 1500, 'height': 1000})
            # The editor shows one step at a time (tabs); this check drives every field of the dialog, so show all steps together.
            # The tabs themselves are covered by tests/dashboard_buttons_check.py.
            page.add_init_script("document.addEventListener('DOMContentLoaded', () => { const s = document.createElement('style'); s.textContent = 'html .gc-step[hidden] { display: flex !important; }'; document.head.appendChild(s); });")
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.on('dialog', lambda d: d.accept())
            page.goto(f'{base}/?gc_token={TOKEN}', wait_until='networkidle')
            page.wait_for_function('window.GC_HOST && window.GCRules')
            check(page.evaluate('window.GC_HOST.threads') == host['threads'], 'dashboard did not receive the host')

            # --- 1. new profile: every graphics card the page offers
            page.click('#btn-create-modal')
            page.wait_for_selector('#modal-gpu')
            st = verify_editor(page, 'new profile (default)', host, major)
            related, ring = pr.related_presets(host)
            check(st['hw']['gpuKey'] in {p.gpu for p in related}, f'a new profile starts with {st["hw"]["gpuKey"]}, which is not one of the related cards')
            groups = page.evaluate("() => Array.from(document.querySelectorAll('#modal-gpu optgroup')).map(g => [g.label, Array.from(g.children).map(o => o.value)])")
            check(groups[0] == [f"Related to this PC's card: {pr.family_name(pr.host_family(host))}", [g.key for g in pr.GPUS if pr.kinship(g, host) == 'same']], f'the first group of cards is {groups[0]}')
            check(sorted(k for _l, keys in groups for k in keys) == sorted(g.key for g in pr.GPUS), 'the list of cards does not hold every card once')
            print(f'  {len(related)} machines for random profiles (ring "{ring}")')
            gpu_opts = page.evaluate("() => Array.from(document.getElementById('modal-gpu').options).map(o => ({v: o.value, d: o.disabled, t: o.textContent}))")
            usable = [o['v'] for o in gpu_opts if not o['d']]
            blocked = [o for o in gpu_opts if o['d']]
            for g in pr.GPUS:
                should = (pr.allowed_threads(g, host) and pr.allowed_ram(g, host) and pr.allowed_panels(g, host) and pr.gpu_windows_ok(g, host))
                check((g.key in usable) == bool(should), f'gpu {g.key}: offered={g.key in usable} but rules say {bool(should)}')
            check(all(' — ' in o['t'] for o in blocked), 'a greyed-out card does not say why')
            print(f'  {len(usable)} cards usable, {len(blocked)} greyed out with a reason')
            for key in usable:
                page.select_option('#modal-gpu', key)
                verify_editor(page, f'card {key}', host, major)
                # change every other control to each of its allowed values: still one machine
                for sel in ('#modal-cpu', '#modal-ram', '#modal-res-preset'):
                    for o in page.evaluate(f"() => Array.from(document.querySelector('{sel}').options).map(o => o.value)"):
                        page.select_option(sel, o)
                        verify_editor(page, f'card {key} {sel}={o}', host, major)

            # --- 2. every machine preset
            preset_opts = page.evaluate("() => Array.from(document.getElementById('modal-device-preset').options).filter(o => o.value !== 'custom').map(o => ({v: o.value, d: o.disabled, t: o.textContent}))")
            ok = 0
            for o in preset_opts:
                pre = pr.PRESET_BY_ID[o['v']]
                fits = not pr.preset_fit_problems(pre, host)
                check(o['d'] == (not fits), f'preset {o["v"]}: disabled={o["d"]} but fits={fits}')
                if o['d']:
                    check('not possible on this PC' in o['t'], f'preset {o["v"]} greyed out without a reason')
                    continue
                page.select_option('#modal-device-preset', o['v'])
                st = verify_editor(page, f'preset {o["v"]}', host, major)
                g = pr.GPU_BY_KEY[pre.gpu]
                check(st['hw']['gpuKey'] == pre.gpu and st['hw']['hardware']['cpuCores'] == pre.threads, f'preset {o["v"]}: did not apply its machine')
                ok += 1
            print(f'  {ok} presets applied, {len(preset_opts) - ok} greyed out')

            # --- 3. Randomize x150
            for i in range(150):
                page.click('#btn-modal-randomize-footer')
                verify_editor(page, f'randomize #{i}', host, major)
            page.fill('#modal-name', 'Editor check A')
            page.click('#save-modal-btn')
            page.wait_for_timeout(600)

            # --- 4. quick random x25 and bulk x30 (stored by the server)
            for _ in range(25):
                page.click('#btn-quick-random-profile')
                page.wait_for_timeout(120)
            page.click('#btn-bulk-create-modal')
            page.wait_for_selector('#bulk-count')
            cats = page.evaluate("() => Array.from(document.getElementById('bulk-category').options).map(o => [o.value, o.disabled, Number((/(\\d+)\\)$/.exec(o.textContent) || [])[1])])")
            check(cats[0][0] == 'all' and {c for c, _d, _n in cats[1:]} == set(pr.CATEGORIES), f'bulk categories {cats}')
            check([n for _c, _d, n in cats] == [len(related)] + [sum(p.category == c for p in related) for c, _d, _n in cats[1:]] and all(d == (not n) for _c, d, n in cats), f'numbers of machines {cats}')
            page.fill('#bulk-count', '30')
            page.select_option('#bulk-category', 'all')
            page.click('#btn-submit-bulk-create')
            page.wait_for_timeout(2000)
            profs = stored_profiles(port)
            check(len(profs) >= 55, f'expected >= 55 stored profiles, got {len(profs)}')
            for p in profs:
                check(set(i[0] for i in pr.issues(p, host)) <= RARE, f'stored {p["name"]}: {pr.issues(p, host)}')
                check(p['useragent'].count(f'Chrome/{major}.0.0.0') == 1, f'stored {p["name"]}: UA {p["useragent"]}')
            wanted = {'same': {'same'}, 'maker': {'same', 'maker'}, '': {'same', 'maker', 'other', ''}}[ring]
            kin = [pr.kinship(pr.gpu_spec(p['hardware']['webGlVendor'], p['hardware']['webGlRenderer']), host) for p in profs]
            check(set(kin) <= wanted, f'random profiles are {set(kin)}, wanted {wanted}')
            print(f'  {len(profs)} stored profiles, all believable on this PC, related to its card: {", ".join(sorted(set(kin)))}')
            page.click('[data-nav=settings]')
            page.wait_for_selector('#set-strictGpu:not([disabled])')
            check(page.is_checked('#set-strictGpu') and pr.family_name(pr.host_family(host)) in page.inner_text('#gc-family'), 'the Settings page shows the switch and the family')
            page.click('#set-strictGpu')
            page.wait_for_timeout(300)
            page.click('[data-nav=profiles]')
            before = {p['id'] for p in stored_profiles(port)}
            page.click('#btn-bulk-create-modal')
            check(f'({len(pr.fitting_presets(host))}' in page.inner_text('#bulk-category option') or str(len(pr.fitting_presets(host))) in page.inner_text('#bulk-category'), 'switched off: the numbers are those of all machines')
            page.fill('#bulk-count', '40')
            page.click('#btn-submit-bulk-create')
            page.wait_for_timeout(2000)
            kin = [pr.kinship(pr.gpu_spec(p['hardware']['webGlVendor'], p['hardware']['webGlRenderer']), host) for p in stored_profiles(port) if p['id'] not in before]
            check(len(kin) == 40 and 'other' in kin, f'switched off: {len(kin)} new profiles, {set(kin)}')
            api(port, 'POST', '/api/settings', {'strictGpu': True})

            # --- 5. open a broken profile (written behind the dashboard's back) and save it
            broken = {'id': 'broken-1', 'name': 'Broken import', 'os': 'macOS', 'browser': 'Chrome 100', 'tags': ['x'],
                      'useragent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/100.0.0.0',
                      'resolution': {'width': 1280, 'height': 720, 'dpr': 2},
                      'hardware': {'cpuCores': 64, 'memoryGb': 3, 'webGlVendor': 'Google Inc. (AMD)', 'webGlRenderer': 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4090 (0x00002684) Direct3D11 vs_5_0 ps_5_0, D3D11)'},
                      'proxy': {'enabled': False}}
            api(port, 'POST', '/api/profiles/save', {'profiles': stored_profiles(port) + [broken]})
            page.reload(wait_until='networkidle')
            page.wait_for_function('window.GC_HOST && window.GCRules')
            row = page.locator('tr', has_text='Broken import')
            row.locator('.btn-edit-prof').first.click()
            page.wait_for_selector('#modal-gpu')
            verify_editor(page, 'broken profile opened', host, major, unusual_pairing_ok=True)
            page.click('#save-modal-btn')
            page.wait_for_timeout(600)
            fixed = next(p for p in stored_profiles(port) if p['id'] == 'broken-1')
            check(pr.hard_issues(fixed, host) == [], f'broken profile after save: {pr.hard_issues(fixed, host)}')   # an unusual pairing the PC forces is a warning, not an error

            # --- 6. clone
            page.reload(wait_until='networkidle')
            page.wait_for_function('window.GC_HOST && window.GCRules')
            page.locator('tr', has_text='Editor check A').locator('.btn-edit-prof').first.click()
            page.wait_for_selector('#modal-gpu')
            page.click('#clone-modal-btn')
            page.wait_for_timeout(600)
            copy = next(p for p in stored_profiles(port) if '(Copy' in p['name'])
            check(set(i[0] for i in pr.issues(copy, host)) <= RARE, f'clone: {pr.issues(copy, host)}')

            # --- 7. the "allow choices this PC cannot really have" switch
            page.reload(wait_until='networkidle')
            page.wait_for_function('window.GC_HOST && window.GCRules')
            page.click('#btn-create-modal')
            page.wait_for_selector('#modal-gpu')
            check(not page.evaluate("() => document.getElementById('modal-beyond').checked"), 'the switch is off by default')
            check(page.evaluate("""() => { const b = document.getElementById('modal-beyond');
                return ['modal-device-preset', 'modal-gpu', 'modal-cpu', 'modal-ram', 'modal-res-preset'].every(id => b.compareDocumentPosition(document.getElementById(id)) & Node.DOCUMENT_POSITION_FOLLOWING); }"""),
                  'the switch is not above the preset and the hardware lists')
            off_cards = {o['v'] for o in page.evaluate("() => Array.from(document.getElementById('modal-gpu').options).map(o => ({v: o.value, d: o.disabled}))") if not o['d']}
            page.check('#modal-beyond')
            eff = pr.limits_off(host)
            gpu_opts = page.evaluate("() => Array.from(document.getElementById('modal-gpu').options).map(o => ({v: o.value, d: o.disabled, t: o.textContent}))")
            usable = [o['v'] for o in gpu_opts if not o['d']]
            for g in pr.GPUS:
                should = bool(pr.allowed_threads(g, eff) and pr.allowed_ram(g, eff) and pr.allowed_panels(g, eff) and pr.gpu_windows_ok(g, host))
                check((g.key in usable) == should, f'beyond: gpu {g.key}: offered={g.key in usable} but rules say {should}')
            check(off_cards <= set(usable), 'switching on removed a card')
            print(f'  switch on: {len(usable)} cards usable (off: {len(off_cards)})')
            verify_editor(page, 'beyond: after ticking', host, major, beyond=True)
            for key in usable:
                page.select_option('#modal-gpu', key)
                verify_editor(page, f'beyond: card {key}', host, major, beyond=True)
                for sel in ('#modal-cpu', '#modal-ram', '#modal-res-preset'):
                    for o in page.evaluate(f"() => Array.from(document.querySelector('{sel}').options).map(o => o.value)"):
                        page.select_option(sel, o)
                        verify_editor(page, f'beyond: card {key} {sel}={o}', host, major, beyond=True)
            preset_opts = page.evaluate("() => Array.from(document.getElementById('modal-device-preset').options).filter(o => o.value !== 'custom').map(o => ({v: o.value, d: o.disabled, t: o.textContent}))")
            applied = 0
            for o in preset_opts:
                pre = pr.PRESET_BY_ID[o['v']]
                fits = not pr.preset_fit_problems(pre, eff)
                check(o['d'] == (not fits), f'beyond: preset {o["v"]}: disabled={o["d"]} but fits={fits}')
                if o['d']:
                    continue
                page.select_option('#modal-device-preset', o['v'])
                st = verify_editor(page, f'beyond: preset {o["v"]}', host, major, beyond=True)
                check(st['hw']['gpuKey'] == pre.gpu and st['hw']['hardware']['cpuCores'] == pre.threads, f'beyond: preset {o["v"]} did not apply its machine')
                applied += 1
            print(f'  switch on: {applied} of {len(preset_opts)} presets selectable')
            for i in range(60):
                page.click('#btn-modal-randomize-footer')
                verify_editor(page, f'beyond: randomize #{i}', host, major, beyond=True)
            # a machine well above this PC: stored with the flag, and what a site could catch is listed
            big = next(g for g in pr.GPUS if g.key == 'rtx4090l') if any(g.key == 'rtx4090l' for g in pr.GPUS) else pr.GPUS[0]
            if big.key in usable:
                page.select_option('#modal-gpu', big.key)
                page.select_option('#modal-cpu', str(max(big.threads)))
                st = verify_editor(page, 'beyond: big laptop card', host, major, beyond=True)
                if max(big.threads) > host['threads']:
                    check('threads' in st['beyondNow'] or 'could catch' in st['beyondNow'], 'beyond: the box does not list the threads')
            page.fill('#modal-name', 'Beyond check')
            page.click('#save-modal-btn')
            page.wait_for_timeout(600)
            saved = next(p for p in stored_profiles(port) if p['name'] == 'Beyond check')
            check(saved['hardware'].get('beyondPc') is True, f'the flag was not stored: {saved["hardware"]}')
            check(not pr.hard_issues(saved, host), f'stored beyond profile: {pr.hard_issues(saved, host)}')
            check(pr.reported_threads(saved, host) == saved['hardware']['cpuCores'], 'stored beyond profile: reported threads are capped')
            # reopening shows the box ticked with the values kept; unticking snaps back to what this PC can claim
            page.reload(wait_until='networkidle')
            page.wait_for_function('window.GC_HOST && window.GCRules')
            page.locator('tr', has_text='Beyond check').locator('.btn-edit-prof').first.click()
            page.wait_for_selector('#modal-gpu')
            st = verify_editor(page, 'beyond: reopened', host, major, beyond=True)
            check(st['hw']['hardware']['cpuCores'] == saved['hardware']['cpuCores'], 'reopening changed the claimed threads')
            page.uncheck('#modal-beyond')
            st = verify_editor(page, 'beyond: unticked', host, major, unusual_pairing_ok=True)
            check(st['hw']['hardware']['cpuCores'] <= host['threads'], 'unticking left more threads than this PC has')
            page.click('#save-modal-btn')
            page.wait_for_timeout(600)
            back = next(p for p in stored_profiles(port) if p['name'] == 'Beyond check')
            check(not back['hardware'].get('beyondPc'), 'the flag was still stored after unticking')
            check(not pr.hard_issues(back, host), f'after unticking: {pr.hard_issues(back, host)}')

            # --- 8. canvas and sound without noise: stored, shown, kept by a preset, by a clone and by a new fingerprint
            def open_editor(name):
                page.reload(wait_until='networkidle')
                page.wait_for_function('window.GC_HOST && window.GCRules')
                page.locator('tr', has_text=name).locator('.btn-edit-prof').first.click()
                page.wait_for_selector('#modal-gpu')
                page.click('.gc-step-tab[data-step=hardware]')
            open_editor('Beyond check')
            says = lambda: page.locator('#modal-canvas-says').text_content()
            check(page.input_value('#modal-canvas') == 'Noise' and says() == "this profile's own", f'a profile starts with its own noise: {says()}')
            page.select_option('#modal-canvas', 'Real')
            check('without noise' in says(), f'the summary does not follow the choice: {says()}')
            page.select_option('#modal-gpu', page.input_value('#modal-gpu'))
            page.click('#save-modal-btn')
            page.wait_for_timeout(600)
            kept = lambda name: next(p for p in stored_profiles(port) if p['name'] == name)['hardware'].get('canvasNoise')
            check(kept('Beyond check') == 'Real', f'"without noise" was not stored: {kept("Beyond check")}')
            open_editor('Beyond check')
            check(page.input_value('#modal-canvas') == 'Real' and 'without noise' in says(), 'the editor forgot the choice')
            page.click('#clone-modal-btn')
            page.wait_for_timeout(600)
            check(kept('Beyond check (Copy)') == 'Real', 'a clone lost the choice')
            page.reload(wait_until='networkidle')
            page.wait_for_function('window.GC_HOST && window.GCRules')
            page.locator('tr', has_text='Beyond check (Copy)').locator('.profile-checkbox').check()
            page.locator('button', has_text='New fingerprint').first.click()
            page.click('#gc-ask-ok')
            page.wait_for_timeout(800)
            check(kept('Beyond check (Copy)') == 'Real', 'a new fingerprint lost the choice')
            browser.close()
        check(not errors, f'page errors: {errors[:3]}')
    finally:
        proc.terminate()
        try:
            proc.wait(5)
        except Exception:
            proc.kill()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium', default=os.environ.get('GHOSTCORE_TEST_CHROMIUM', '/opt/pw-browsers/chromium-1243/chrome-linux64/chrome'))
    ap.add_argument('--host', default='this-pc', choices=sorted(HOSTS))
    args = ap.parse_args()
    run(args)
    print('\nRESULT:', 'ALL CHECKS HELD' if not failures else f'{len(failures)} FAILED')
    sys.exit(1 if failures else 0)

"""Real-browser check of the "Chromium Browser Core Setup" pop-up (needs Playwright + a Chromium; not part of the unit-test run).

Starts the real server from a throw-away copy, opens the dashboard and walks through every option of the pop-up with the download
endpoints replaced by stand-ins (nothing is downloaded): the installed-engine row, the three latest releases, "Show all versions for a
series", "Enter a specific version string", the Install / Keep / Cancel / X buttons, the progress bar, the finished and the failed state.

    python tests/chromium_modal_check.py [--chromium /path/to/chrome]
Exit code 0 = everything held.
"""
import sys, os, json, tempfile, argparse
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests')); os.chdir(ROOT)
import profile_editor_check as pec  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--chromium', default=os.environ.get('GHOSTCORE_TEST_CHROMIUM', '/opt/pw-browsers/chromium-1243/chrome-linux64/chrome'))
CHROMIUM = ap.parse_args().chromium

LATEST = [{'label': 'Chromium 158.0.8127.88 (158.0.8127.88-1.1)', 'version': '158.0.8127.88-1.1'},
          {'label': 'Chromium 157.0.8103.78 (157.0.8103.78-1.1)', 'version': '157.0.8103.78-1.1'},
          {'label': 'Chromium 156.0.8078.79 (156.0.8078.79-1.1)', 'version': '156.0.8078.79-1.1'}]
SERIES_150 = [{'label': 'Chromium 150.0.7871.128', 'version': '150.0.7871.128-1.1'}, {'label': 'Chromium 150.0.7871.100', 'version': '150.0.7871.100-1.1'}]

problems = []


def check(cond, msg):
    if not cond:
        problems.append(msg)
        print('  FAIL', msg)
    return cond


def scenario(pw, base, installed, name):
    """One full walk.  installed=True: an engine is already on the PC (the case of the screenshot); False: first install."""
    print('scenario:', name)
    br = pw.chromium.launch(executable_path=CHROMIUM, headless=True, args=['--no-sandbox'])
    page = br.new_page(viewport={'width': 1400, 'height': 1000})
    page.on('pageerror', lambda e: problems.append(f'[{name}] PAGE ERROR: ' + str(e)))
    seen = {'install': [], 'versions': [], 'status': 0}
    status_script = {'steps': []}
    install_reply = {'status': 200, 'json': {'success': True}}
    path = r'C:\GhostCore\browser_core\chrome.exe'

    def versions_route(route):
        url = route.request.url
        seen['versions'].append(url.split('/api/system/')[1])
        if 'series=' in url:
            vs = SERIES_150 if 'series=150' in url else []
        elif 'query=' in url:
            vs = SERIES_150[:1] if 'query=150.0.7871' in url else []
        else:
            vs = LATEST
        route.fulfill(json={'versions': vs, 'availableSeries': ['158', '157', '150'], 'chromeAvailable': installed,
                            'chromePath': path if installed else None, 'installState': {'status': 'idle', 'percent': 0},
                            'previousEngine': installed, 'listFrom': 'github'})

    def rollback_route(route):
        seen['rollback'] = seen.get('rollback', 0) + 1
        route.fulfill(json={'success': True, 'version': '157.0.8103.78'})

    def install_route(route):
        seen['install'].append(json.loads(route.request.post_data or '{}'))
        route.fulfill(status=install_reply['status'], json=install_reply['json'])

    def status_route(route):
        seen['status'] += 1
        steps = status_script['steps']
        st = steps.pop(0) if len(steps) > 1 else (steps[0] if steps else {'status': 'idle', 'percent': 0})
        route.fulfill(json={'chromeAvailable': True, 'chromePath': path, 'installState': st})

    def profiles_route(route):
        if route.request.method == 'GET' and route.request.url.split('?')[0].endswith('/api/profiles'):
            resp = route.fetch(); data = resp.json(); data['chromeAvailable'] = installed; data['chromePath'] = path if installed else ''
            route.fulfill(response=resp, json=data)
        else:
            route.continue_()

    page.route('**/api/system/chromium-versions*', versions_route)
    page.route('**/api/system/install-chromium', install_route)
    page.route('**/api/system/chromium-status', status_route)
    page.route('**/api/system/engine-rollback', rollback_route)
    page.route('**/api/profiles', profiles_route)
    page.goto(f'{base}/?gc_token={pec.TOKEN}', wait_until='networkidle')
    page.wait_for_function('window.GC_HOST && window.GCRules')

    def btn():
        return page.evaluate("""() => { const b = document.getElementById('btn-start-chromium-install');
            return b ? { text: b.innerText.trim(), disabled: b.disabled } : null; }""")

    def modal_open():
        return page.locator('#cancel-chromium-modal-btn').count() > 0

    def open_modal():
        page.click('#btn-install-chromium-sidebar')
        page.wait_for_selector('#cancel-chromium-modal-btn')
        page.wait_for_selector('text=Chromium 158.0.8127.88')

    def radios():
        return page.evaluate("""() => Array.from(document.querySelectorAll('input[name="cr-version-choice"]')).map(r => ({ v: r.value, on: r.checked, off: r.disabled }))""")

    def label_text():
        return page.inner_text('#cancel-chromium-modal-btn >> xpath=ancestor::div[contains(@class,"glass-panel")]')

    # ---- the plain view ------------------------------------------------------------------------------------------------------
    open_modal()
    txt = label_text()
    check('Chromium Browser Core Setup' in txt, f'[{name}] title missing')
    check('Select one of the latest 3 portable Chromium releases to install:' in txt, f'[{name}] heading missing')
    for v in ('158.0.8127.88', '157.0.8103.78', '156.0.8078.79'):
        check(v in txt, f'[{name}] {v} not listed')
    check(txt.count('LATEST') == 1, f'[{name}] LATEST badge should be on exactly one release')
    check('Show all versions for a series' in txt and 'Enter a specific version string' in txt, f'[{name}] advanced options missing')
    check(('Current Installed Engine' in txt) == installed, f'[{name}] installed-engine row should show only when an engine exists')
    if installed:
        check(path in txt, f'[{name}] installed path not shown')
    rs = radios()
    if installed:
        check(not any(r['on'] for r in rs), f'[{name}] nothing may be pre-selected when an engine is installed: {rs}')
        b = btn()
        check(b and b['disabled'] and 'Select a Version First' in b['text'], f'[{name}] Install must say what is missing, got {b}')
        page.click('#btn-start-chromium-install', force=True)       # a disabled button must not do anything
        page.wait_for_timeout(200)
        check(not seen['install'], f'[{name}] disabled Install button sent a request')
    else:
        check([r['v'] for r in rs if r['on']] == ['158.0.8127.88-1.1'], f'[{name}] newest release should be pre-selected: {rs}')
        b = btn()
        check(b and not b['disabled'] and 'Install Selected Version' in b['text'], f'[{name}] Install should be ready, got {b}')

    # ---- Keep the installed engine -------------------------------------------------------------------------------------------
    if installed:
        page.click('input[value="installed"]')
        b = btn()
        check(b and not b['disabled'] and 'Keep Installed Version' in b['text'], f'[{name}] Keep button wrong: {b}')
        page.click('#btn-start-chromium-install'); page.wait_for_timeout(200)
        check(not modal_open(), f'[{name}] Keep did not close the pop-up')
        check(not seen['install'], f'[{name}] Keep must not install anything')

    # ---- Cancel and X --------------------------------------------------------------------------------------------------------
    open_modal() if not modal_open() else None
    page.click('#cancel-chromium-modal-btn'); page.wait_for_timeout(150)
    check(not modal_open(), f'[{name}] Cancel did not close')
    open_modal()
    page.click('#close-chromium-modal'); page.wait_for_timeout(150)
    check(not modal_open(), f'[{name}] X did not close')

    # ---- series --------------------------------------------------------------------------------------------------------------
    open_modal()
    page.click('input[value="series-trigger"]')
    check(page.is_visible('#series-select'), f'[{name}] series picker did not appear')
    check(not page.is_visible('#specific-version-input'), f'[{name}] specific input should stay hidden')
    b = btn()
    check(b and b['disabled'] and 'Select a Version First' in b['text'], f'[{name}] after choosing "series" Install should wait: {b}')
    page.select_option('#series-select', '150')
    page.click('#btn-fetch-series'); page.wait_for_selector('text=Chromium 150.0.7871.128')
    txt = label_text()
    check('Select a fetched Chromium release to install:' in txt, f'[{name}] fetched heading missing')
    check('LATEST' not in txt, f'[{name}] LATEST badge must not show on a series list')
    check('158.0.8127.88' not in txt, f'[{name}] old list still showing after the series fetch')
    check(any('series=150' in u for u in seen['versions']), f'[{name}] series request not sent: {seen["versions"]}')
    b = btn()
    check(b and b['disabled'] and 'Select a Version First' in b['text'], f'[{name}] after the fetch Install should wait for a pick: {b}')
    page.click('input[value="150.0.7871.100-1.1"]')
    b = btn()
    check(b and not b['disabled'] and 'Install Selected Version' in b['text'], f'[{name}] picking a fetched release should enable Install: {b}')
    page.click('#close-chromium-modal'); page.wait_for_timeout(100)

    # ---- a series with nothing in it -----------------------------------------------------------------------------------------
    open_modal()
    page.click('input[value="series-trigger"]'); page.select_option('#series-select', '157')
    page.click('#btn-fetch-series'); page.wait_for_selector('text=No versions found')
    check('158.0.8127.88' not in label_text(), f'[{name}] an empty search must not show the old releases')
    b = btn()
    check(b and b['disabled'], f'[{name}] Install must stay disabled when nothing was found: {b}')
    page.click('#close-chromium-modal'); page.wait_for_timeout(100)

    # ---- specific version ----------------------------------------------------------------------------------------------------
    open_modal()
    page.click('input[value="specific-trigger"]')
    check(page.is_visible('#specific-version-input'), f'[{name}] version box did not appear')
    page.fill('#specific-version-input', '150.0.7871.128')
    page.click('#btn-fetch-specific'); page.wait_for_selector('text=Chromium 150.0.7871.128')
    check(any('query=150.0.7871.128' in u for u in seen['versions']), f'[{name}] query request not sent: {seen["versions"]}')
    check(page.input_value('#specific-version-input') == '150.0.7871.128', f'[{name}] typed version lost after the fetch')
    page.click('#close-chromium-modal'); page.wait_for_timeout(100)

    # ---- install a chosen release: progress, finished -------------------------------------------------------------------------
    seen['install'].clear()
    status_script['steps'] = [{'status': 'downloading', 'percent': 40, 'mb_done': 60, 'mb_total': 150},
                              {'status': 'extracting', 'percent': 90, 'mb_done': 150, 'mb_total': 150},
                              {'status': 'ready', 'percent': 100}]
    open_modal()
    page.click('input[value="157.0.8103.78-1.1"]')
    page.click('#btn-start-chromium-install')
    page.wait_for_selector('text=Downloading Chromium Portable')
    check(seen['install'] == [{'version': '157.0.8103.78-1.1'}], f'[{name}] install request wrong: {seen["install"]}')
    check(page.is_visible('text=60 MB / 150 MB') and page.is_visible('text=40%'), f'[{name}] progress numbers not shown')
    check(page.locator('#close-chromium-modal').count() == 0, f'[{name}] X should be hidden while installing')
    check(page.is_disabled('#cancel-chromium-modal-btn'), f'[{name}] Cancel should be disabled while installing')
    check(all(r['off'] for r in radios()), f'[{name}] choices should be locked while installing')
    b = btn()
    check(b and b['disabled'] and 'Installing' in b['text'], f'[{name}] Install button while installing: {b}')
    page.wait_for_selector('text=Portable Chromium installed and ready')
    check(page.locator('#btn-start-chromium-install').count() == 0, f'[{name}] Install button should go once finished')
    check('Close' in page.inner_text('#cancel-chromium-modal-btn'), f'[{name}] finished pop-up should offer Close')
    page.wait_for_selector('#cancel-chromium-modal-btn', state='detached', timeout=6000)      # closes itself after ~2.5 s

    # ---- an install that fails -----------------------------------------------------------------------------------------------
    seen['install'].clear()
    status_script['steps'] = [{'status': 'error', 'error': 'download blocked', 'percent': 0}]
    open_modal()
    page.click('input[value="156.0.8078.79-1.1"]')
    page.click('#btn-start-chromium-install')
    page.wait_for_selector('text=Installation failed: download blocked')
    check(page.locator('#close-chromium-modal').count() == 1, f'[{name}] X must come back after a failure')
    check(not page.is_disabled('#cancel-chromium-modal-btn'), f'[{name}] Cancel must work again after a failure')
    page.click('#cancel-chromium-modal-btn'); page.wait_for_timeout(150)
    check(not modal_open(), f'[{name}] could not close after a failure')

    # ---- the server refuses to start one (a profile is open), and going back to the engine before ------------------------------
    install_reply.update(status=409, json={'success': False, 'error': 'Close every running profile first.'})
    open_modal()
    page.click('input[value="156.0.8078.79-1.1"]')
    page.click('#btn-start-chromium-install')
    page.wait_for_selector('text=Installation failed: Close every running profile first.')
    check((page.locator('#btn-engine-rollback').count() == 1) == installed, f'[{name}] "Go back" should be offered exactly when an earlier engine is there')
    if installed:
        page.click('#btn-engine-rollback'); page.wait_for_selector('.gc-toast:has-text("157.0.8103.78")')
        check(seen.get('rollback') == 1, f'[{name}] the rollback request was not sent once')
    page.click('#close-chromium-modal')

    # ---- GitHub cannot be reached: the built-in list says so and claims no "latest" -------------------------------------------
    page.unroute('**/api/system/chromium-versions*')
    page.route('**/api/system/chromium-versions*', lambda r: r.fulfill(json={'versions': LATEST, 'availableSeries': [], 'chromeAvailable': installed, 'chromePath': path, 'listFrom': 'built-in'}))
    open_modal()
    txt = label_text()
    check('GitHub could not be reached' in txt and 'LATEST' not in txt, f'[{name}] the built-in list is not labelled as such')
    page.click('#close-chromium-modal')
    page.unroute('**/api/system/chromium-versions*')
    page.route('**/api/system/chromium-versions*', lambda r: r.fulfill(status=500, json={'error': 'no connection'}))
    page.click('#btn-install-chromium-sidebar'); page.wait_for_selector('text=could not be loaded: no connection')
    br.close()


tmp = tempfile.mkdtemp(prefix='gc_crm_')
proc, port = pec.start_server(tmp, pec.HOSTS['this-pc'])
base = f'http://127.0.0.1:{port}'
try:
    with sync_playwright() as pw:
        scenario(pw, base, installed=True, name='engine installed')
        scenario(pw, base, installed=False, name='first install')
finally:
    proc.terminate()
print('problems:', len(problems))
for p in problems:
    print(' -', p)
sys.exit(1 if problems else 0)

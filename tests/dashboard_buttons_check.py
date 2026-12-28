"""Real-browser check that the dashboard's row buttons keep working in any order (needs Playwright + a Chromium; not part of the unit-test run).

Regression for: "I clicked one button, came back, and the other buttons did not react".  Cause: the CLI popup used a variable that was
never defined, so drawing it threw, its state flag stayed set, and every later redraw threw as well (the page looked frozen until a reload).

Starts the real server from a throw-away copy, opens the dashboard and, for every button of a profile row (Launch, Edit and, from the
row's "more actions" menu, Cookies and CLI), clicks it, closes what it opened in every way the page offers, and then clicks every button
again.  After each step no button may be covered by anything else, the click must have an effect, and the page must not have thrown.

It also checks the rest of the new shell: the menus (open, close on Escape / outside click, items work), the selection bar, the four
step tabs of the Edit dialog (one step visible, typed values survive switching, Save works), the Proxies page (paste hints, add,
export / clean up menus) and that the branding (logo, GhostCore wordmark, Anti-Detect Studio, matrix dots, rabbit) is on the page.

    python tests/dashboard_buttons_check.py [--chromium /path/to/chrome]
Exit code 0 = everything held.
"""
import sys, os, json, tempfile, itertools, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests')); os.chdir(ROOT)
import profile_editor_check as pec
from playwright.sync_api import sync_playwright

import argparse
ap = argparse.ArgumentParser()
ap.add_argument('--chromium', default=os.environ.get('GHOSTCORE_TEST_CHROMIUM', '/opt/pw-browsers/chromium-1243/chrome-linux64/chrome'))
CHROMIUM = ap.parse_args().chromium
tmp = tempfile.mkdtemp(prefix='gc_btn_')
proc, port = pec.start_server(tmp, pec.HOSTS['this-pc'])
base = f'http://127.0.0.1:{port}'
problems, log = [], []
launches = []
try:
    with sync_playwright() as pw:
        br = pw.chromium.launch(executable_path=CHROMIUM, headless=True, args=['--no-sandbox'])
        page = br.new_page(viewport={'width': 1500, 'height': 1000})
        page.on('pageerror', lambda e: problems.append('PAGE ERROR: ' + str(e)))
        not_found = []
        page.on('response', lambda r: not_found.append(r.url.split('?')[0].replace(base, '')) if r.status == 404 else None)
        page.on('console', lambda m: log.append(m.text) if m.type == 'error' and '404' not in m.text else None)
        page.on('dialog', lambda d: (problems.append('a browser message window came up: ' + d.message[:80]), d.accept()))
        page.route('**/api/system/chromium-versions', lambda r: r.fulfill(json={'versions': [], 'chromeAvailable': True, 'chromePath': 'x', 'availableSeries': []}))
        def launch_stub(route):
            launches.append(route.request.post_data); route.fulfill(json={'success': True, 'pid': 4242})
        page.route('**/api/profiles/launch', launch_stub)
        def profiles_route(route):
            if route.request.method == 'GET' and route.request.url.split('?')[0].endswith('/api/profiles'):
                resp = route.fetch(); data = resp.json(); data['chromeAvailable'] = True
                route.fulfill(response=resp, json=data)
            else:
                route.continue_()
        page.route('**/api/profiles', profiles_route)
        page.goto(f'{base}/?gc_token={pec.TOKEN}', wait_until='networkidle')
        page.wait_for_function('window.GC_HOST && window.GCRules')
        for n in ('Row one', 'Row two'):
            page.click('#btn-create-modal'); page.wait_for_selector('#modal-name')
            page.fill('#modal-name', n); page.click('#save-modal-btn'); page.wait_for_timeout(500)
        print('profiles:', len(pec.stored_profiles(port)))

        def covered():
            return page.evaluate("""() => Array.from(document.querySelectorAll('.btn-launch-prof,.btn-stop-prof,.btn-row-menu,.btn-edit-prof,#btn-create-modal,#btn-bulk-create-modal,#btn-more-menu')).map(b => { const r=b.getBoundingClientRect(); const e=document.elementFromPoint(r.x+r.width/2, r.y+r.height/2); return (e && (e===b || b.contains(e))) ? null : b.className.split(' ').pop()+' covered by '+(e ? (e.id||e.className||e.tagName) : 'nothing'); }).filter(Boolean)""")

        row = lambda cls: f'tr:has-text("Row one") .{cls}, .{cls}:near(:text("Row one"))'
        first = lambda cls: page.locator(f'.{cls}').first
        ACTIONS = {
            'cookies': ('btn-cookies-prof', '#close-cookie-modal', ['#close-cookie-modal']),
            'cli':     ('btn-export-cli',  '#close-cli-modal',    ['#close-cli-modal']),
            'edit':    ('btn-edit-prof',   '#modal-name',         ['#close-modal', '#close-modal-btn', '#save-modal-btn']),
            'launch':  ('btn-launch-prof', None,                  []),
        }
        ROW_MENU_ITEMS = ('btn-cookies-prof', 'btn-export-cli')
        def do(name, closer=None):
            cls, marker, closers = ACTIONS[name]
            if cls in ROW_MENU_ITEMS:
                page.locator('.btn-row-menu').first.click(timeout=4000); page.wait_for_selector('#gc-row-menu', timeout=4000)
            first(cls).click(timeout=4000)
            if marker: page.wait_for_selector(marker, timeout=4000)
            else: page.wait_for_timeout(300)
            if closer: page.click(closer, timeout=4000); page.wait_for_timeout(250)
        results = []
        for a in ACTIONS:
            for closer in (ACTIONS[a][2] or [None]):
                for b in ACTIONS:
                    tag = f'{a}[{closer}] then {b}'
                    try:
                        do(a, closer)
                        cov = covered()
                        if cov: problems.append(f'{tag}: {cov}')
                        n0 = len(launches)
                        do(b, None)
                        if b == 'launch' and len(launches) == n0: problems.append(f'{tag}: launch sent nothing')
                        # close whatever b opened
                        for sel in ('#close-cookie-modal', '#close-cli-modal', '#close-modal'):
                            if page.locator(sel).count(): page.click(sel); page.wait_for_timeout(200)
                        results.append((tag, 'ok'))
                    except Exception as e:
                        problems.append(f'{tag}: {type(e).__name__}: {str(e)[:160]}')
                        # recover so the next pair starts clean
                        page.reload(wait_until='networkidle'); page.wait_for_function('window.GC_HOST && window.GCRules')

        # ---- the rest of the new shell ---------------------------------------------------------------------------------------
        def expect(cond, msg):
            if not cond: problems.append(msg)
        state = lambda expr: page.evaluate('() => ' + expr)
        page.reload(wait_until='networkidle'); page.wait_for_function('window.GC_HOST && window.GCRules'); page.wait_for_timeout(400)

        # branding stays on the page
        expect(page.locator('.gc-wordmark').inner_text().strip() == 'GhostCore', 'wordmark missing')
        expect('anti-detect studio' in page.locator('.gc-tagline').inner_text().lower(), 'tagline missing')
        if os.path.exists(os.path.join(ROOT, 'assets', 'logo_emblem.png')):
            expect(page.evaluate("() => { const i = document.querySelector('.gc-logo img'); return !!i && i.complete && i.naturalWidth > 0; }"), 'logo image did not load')
        expect(page.locator('.gc-logo img').is_visible(), 'logo not visible')
        expect(page.locator('#bg-matrix-canvas').count() == 1, 'matrix dot background missing')
        expect(page.locator('#omni-rabbit-cursor-companion').count() >= 1 or page.locator('.rabbit-tracker').count() >= 1, 'rabbit missing')

        # menus: row menu closes on Escape, on an outside click and on a second click of its button
        btn = page.locator('.btn-row-menu').first
        btn.click(); page.wait_for_selector('#gc-row-menu')
        expect(page.locator('#gc-row-menu').is_visible(), 'row menu not visible')
        r = page.evaluate("() => { const m = document.getElementById('gc-row-menu').getBoundingClientRect(); return [m.left >= 0, m.top >= 0, m.right <= innerWidth, m.bottom <= innerHeight]; }")
        expect(all(r), f'row menu not fully on screen {r}')
        page.keyboard.press('Escape'); page.wait_for_timeout(150)
        expect(page.locator('#gc-row-menu').count() == 0, 'row menu stayed open after Escape')
        btn.click(); page.wait_for_selector('#gc-row-menu'); page.mouse.click(600, 40); page.wait_for_timeout(150)
        expect(page.locator('#gc-row-menu').count() == 0, 'row menu stayed open after an outside click')
        btn.click(); page.wait_for_selector('#gc-row-menu'); page.locator('.btn-row-menu').first.click(); page.wait_for_timeout(150)
        expect(page.locator('#gc-row-menu').count() == 0, 'row menu did not close on a second click of its button')
        page.click('#btn-more-menu'); page.wait_for_selector('#btn-backup-profiles')
        for sel in ('#btn-backup-profiles', '#btn-restore-profiles-label'):
            expect(page.locator(sel).is_visible(), f'{sel} missing in the more-actions menu')
        expect(page.locator('#btn-more-menu ~ .gc-menu #btn-quick-random-profile, .gc-menu #btn-quick-random-profile').count() == 0, 'Quick random profile is hidden inside the more-actions menu again')
        page.keyboard.press('Escape'); page.wait_for_timeout(150)
        expect(page.locator('#btn-backup-profiles').count() == 0, 'more menu stayed open after Escape')

        # Quick random profile sits on the page itself: visible, on the same row and just left of "New profile", and a click adds one profile
        qr = page.evaluate("""() => { const r = id => { const e = document.getElementById(id); if (!e) return null; const b = e.getBoundingClientRect(); return {x: b.x, y: b.y, w: b.width, h: b.height, top: document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2) === e || e.contains(document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2))}; };
            return {qr: r('btn-quick-random-profile'), np: r('btn-create-modal'), many: r('btn-bulk-create-modal'), more: r('btn-more-menu')}; }""")
        expect(qr['qr'] is not None and qr['qr']['w'] > 40 and qr['qr']['top'], 'Quick random profile is not a visible, clickable button on the page')
        if qr['qr'] and qr['np']:
            expect(qr['qr']['x'] + qr['qr']['w'] <= qr['np']['x'] + 1, 'Quick random profile is not to the left of New profile')
            expect(abs(qr['qr']['y'] - qr['np']['y']) < 4, 'Quick random profile is not on the same row as New profile')
            expect(qr['np']['x'] < qr['many']['x'] < qr['more']['x'], 'New profile / Create many / more-actions order changed')
        n1 = state('window.__GHOSTCORE_STATE__.profiles.length')
        page.click('#btn-quick-random-profile'); page.wait_for_timeout(500)
        expect(state('window.__GHOSTCORE_STATE__.profiles.length') == n1 + 1, 'Quick random profile did not add exactly one profile')
        page.locator('.btn-row-menu').first.click(); page.click('.btn-delete-prof'); page.click('#gc-ask-ok'); page.wait_for_timeout(500)

        # clone and delete from the row menu
        n0 = state('window.__GHOSTCORE_STATE__.profiles.length')
        page.locator('.btn-row-menu').first.click(); page.click('.btn-clone-prof'); page.wait_for_timeout(700)
        expect(state('window.__GHOSTCORE_STATE__.profiles.length') == n0 + 1, 'Clone from the row menu did not add a profile')
        expect(len(pec.stored_profiles(port)) == n0 + 1, 'the clone was not stored')
        page.locator('tr:has-text("(Copy)") .btn-row-menu').first.click(); page.click('.btn-delete-prof'); page.wait_for_selector('.gc-ask')
        expect(not page.locator('.gc-ask input[name=erase]').is_checked(), 'erasing the browser data is ticked by default')
        page.click('#gc-ask-cancel'); page.wait_for_timeout(200)
        expect(state('window.__GHOSTCORE_STATE__.profiles.length') == n0 + 1, 'Cancel in the delete question deleted the profile')
        page.locator('tr:has-text("(Copy)") .btn-row-menu').first.click(); page.click('.btn-delete-prof'); page.click('#gc-ask-ok'); page.wait_for_timeout(700)
        expect(state('window.__GHOSTCORE_STATE__.profiles.length') == n0, 'Delete from the row menu did not remove the profile')

        # selection bar: appears with a selection, Clone and Clear work
        expect(page.locator('#bulk-run-btn').count() == 0, 'selection bar visible with nothing selected')
        page.locator('.profile-checkbox').nth(0).check(); page.locator('.profile-checkbox').nth(1).check(); page.wait_for_timeout(200)
        expect('2 selected' in page.locator('.gc-bulkbar').inner_text(), 'selection bar does not count the selection')
        page.click('#bulk-clone-btn'); page.wait_for_timeout(700)
        expect(state('window.__GHOSTCORE_STATE__.profiles.length') == n0 + 2, 'bulk Clone did not add two profiles')
        page.locator('tr:has-text("(Copy)") .profile-checkbox').nth(0).check(); page.locator('tr:has-text("(Copy)") .profile-checkbox').nth(1).check()
        page.click('#bulk-delete-btn'); page.click('#gc-ask-ok'); page.wait_for_timeout(800)
        expect(state('window.__GHOSTCORE_STATE__.profiles.length') == n0, 'bulk Delete did not remove the clones')
        page.locator('.profile-checkbox').nth(0).check(); page.click('#bulk-clear-btn'); page.wait_for_timeout(150)
        expect(page.locator('.gc-bulkbar').count() == 0, 'Clear selection did not hide the selection bar')

        # Edit dialog: four steps, one visible at a time, typed values survive switching, Save stores it
        page.locator('.btn-edit-prof').first.click(); page.wait_for_selector('#modal-name')
        expect(page.locator('.gc-step-tab').count() == 4, 'edit dialog does not have four step tabs')
        expect(page.locator('.gc-step:visible').count() == 1, 'more than one step visible at once')
        expect(page.locator('#modal-beyond').is_visible(), 'the beyond-this-PC switch is not on the first step')
        order = page.evaluate("() => { const b = document.getElementById('modal-beyond'); const first = document.querySelector('#gc-modal-body input, #gc-modal-body select'); return first === b; }")
        expect(order, 'the beyond-this-PC switch is not the first control of the dialog')
        page.fill('#modal-name', 'Steps check name')
        for step, marker in (('hardware', '#modal-gpu'), ('network', '#modal-proxy-ip'), ('extras', '#modal-new-ext-path'), ('start', '#modal-name')):
            page.click(f'.gc-step-tab[data-step="{step}"]'); page.wait_for_timeout(150)
            expect(page.locator(marker).is_visible(), f'{marker} not visible on step {step}')
            expect(page.locator('.gc-step:visible').count() == 1, f'more than one step visible on {step}')
        expect(page.input_value('#modal-name') == 'Steps check name', 'a typed value was lost when switching steps')
        page.click('#save-modal-btn'); page.wait_for_timeout(700)
        expect(any(p.get('name') == 'Steps check name' for p in pec.stored_profiles(port)), 'Save from the stepped dialog did not store the edit')
        page.locator('.btn-edit-prof').first.click(); page.wait_for_selector('#modal-name')
        expect(page.locator('.gc-step-tab.active').inner_text().startswith('1.'), 'the dialog did not reopen on the first step')
        page.click('#close-modal-btn'); page.wait_for_timeout(200)

        # Proxies page: paste hints, add, per-row test button, export / clean up menus
        page.click('[data-nav="proxies"]'); page.wait_for_selector('#proxy-paste-area')
        page.fill('#proxy-paste-area', '192.0.2.10:8080:demo:demo\n198.51.100.7:1080\nnot a proxy')
        page.wait_for_timeout(150)
        expect(page.locator('#gc-paste-hints .gc-paste-hint').count() == 3, 'paste hints do not show one row per line')
        expect('Cannot read' in page.locator('#gc-paste-hints').inner_text(), 'a bad line is not flagged')
        expect(page.locator('#btn-import-all-pasted').inner_text().strip() == 'Add 2 proxies', 'add button does not count the readable lines')
        page.click('#btn-import-all-pasted'); page.wait_for_timeout(700)
        expect(state('window.__GHOSTCORE_STATE__.proxies.length') == 2, 'pasted proxies were not added')
        expect(page.locator('#proxy-paste-area').input_value() == 'not a proxy', 'after adding, the box does not hold exactly the lines that could not be read')
        page.fill('#proxy-paste-area', '')
        expect('Not tested yet' in page.locator('.gc-table').inner_text(), 'new proxies are shown as tested')
        page.click('#btn-export-menu'); page.wait_for_selector('#btn-export-txt-file')
        expect(page.locator('#btn-export-working-proxies').is_visible(), 'export working missing')
        page.keyboard.press('Escape'); page.wait_for_timeout(150)
        page.click('#btn-clean-menu'); page.wait_for_selector('#btn-delete-all-proxies')
        expect(page.locator('#btn-purge-dead-proxies').is_visible(), 'remove dead missing')
        page.click('#btn-delete-all-proxies'); page.click('#gc-ask-ok'); page.wait_for_timeout(700)
        expect(state('window.__GHOSTCORE_STATE__.proxies.length') == 0, 'Delete all proxies did not clear the pool')
        page.click('#gc-manual-proxy summary'); page.wait_for_timeout(150)
        for sel in ('#px-col-ip', '#px-col-port', '#btn-save-col-proxy'):
            expect(page.locator(sel).is_visible(), f'{sel} not usable in the by-hand form')
        page.fill('#px-col-ip', '203.0.113.5'); page.fill('#px-col-port', '3128'); page.click('#btn-save-col-proxy'); page.wait_for_timeout(600)
        expect(state('window.__GHOSTCORE_STATE__.proxies.length') == 1, 'the by-hand form did not add a proxy')
        page.click('[data-nav="profiles"]'); page.wait_for_timeout(300)
        print('shell checks (branding, menus, clone/delete, selection bar, edit steps, proxies page) ran')
        # status flips back after the launch stub (poll sees no pid)
        page.wait_for_timeout(2500)
        print('covered after everything:', covered())
        br.close()
finally:
    proc.terminate()
print('pairs tried:', len(results), '| problems:', len(problems))
for p in problems[:20]: print('  -', p)
print('console errors (other than 404):', log[:5])
print('404 on:', sorted(set(not_found)))
sys.exit(1 if problems or log else 0)

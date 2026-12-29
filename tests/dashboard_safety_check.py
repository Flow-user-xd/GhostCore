"""Nothing typed, saved or stored gets lost in the dashboard, and the person is always told what happened: the real page and the real server.
Every step here failed (or was impossible) before wave 4.
Run: python tests/dashboard_safety_check.py [--chromium PATH]        (needs Playwright and a Chromium)"""
import argparse
import json
import os
import re
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))
from playwright.sync_api import sync_playwright  # noqa: E402
import server_harness as h  # noqa: E402

problems = []


def expect(ok, text):
    print(('  ok    ' if ok else '  FAIL  ') + text)
    if not ok:
        problems.append(text)


def proxied(ip='203.0.113.5', port='1080', user='u', password='pw-1', **more):
    return dict({'enabled': True, 'type': 'SOCKS5', 'ip': ip, 'port': port, 'username': user, 'password': password}, **more)


def extension(server, name):
    """A small extension in a folder of this PC."""
    folder = os.path.join(server.tmp, 'ext_' + name)
    os.makedirs(folder)
    with open(os.path.join(folder, 'manifest.json'), 'w', encoding='utf-8') as f:
        json.dump({'manifest_version': 3, 'name': 'Helper ' + name, 'version': '1.0'}, f)
    return folder


class Dashboard:
    def __init__(self, pw, chromium, server):
        self.s = server
        self.br = pw.chromium.launch(executable_path=chromium, headless=True, args=['--no-sandbox'])
        self.ctx = self.br.new_context(viewport={'width': 1500, 'height': 1000}, accept_downloads=True)
        self.active = {'activePids': {}, 'launching': [], 'errors': {}, 'notes': {}}
        self.page = self.open()

    def open(self, live=False):
        page = self.ctx.new_page()
        page.on('pageerror', lambda e: problems.append('page error: ' + str(e)))
        page.on('dialog', lambda d: (problems.append('a browser message window came up: ' + d.message[:80]), d.accept()))
        if not live:                    # what runs is decided by the test, the change counter by the real server
            def answer(route):
                data = route.fetch().json()
                route.fulfill(json=dict(data, **self.active))
            page.route('**/api/profiles/active', answer)
        page.goto(f'http://127.0.0.1:{self.s.port}/?gc_token={h.TOKEN}')
        page.wait_for_selector('.btn-edit-prof, .gc-empty')
        page.wait_for_function('() => window.GC_HOST !== undefined && window.__GHOSTCORE_STATE__.revision > 0')
        return page

    def runs(self, **news):
        self.active.update(news)
        self.page.wait_for_timeout(2200)

    def edit(self, name, page=None):
        page = page or self.page
        page.locator(f'tr:has(td.gc-col-name:has-text("{name}")) .btn-edit-prof').first.click()
        page.wait_for_selector('#modal-name')

    def stored(self):
        return self.s.call('GET', '/api/profiles')[1]['profiles']

    def names(self):
        return [p['name'] for p in self.stored()]

    def toast(self, text, seconds=6):
        try:
            self.page.wait_for_selector(f'.gc-toast:has-text("{text}")', timeout=seconds * 1000)
            return True
        except Exception:
            print('       messages shown:', self.page.locator('.gc-toast').all_inner_texts())
            return False

    def clear_toasts(self):
        self.page.evaluate('() => document.querySelectorAll(".gc-toast").forEach(t => t.remove())')


def typed_text(d):
    print('typed text stays while other things change')
    page = d.page
    d.edit('Alpha')
    page.fill('#modal-name', 'My long new name')
    d.runs(activePids={'p-2': 'Port 9222'})
    expect(page.locator('#modal-name').count() == 1 and page.input_value('#modal-name') == 'My long new name', 'the editor keeps what is typed when another profile starts')
    d.s.call('POST', '/api/profiles/update', {'upsert': [h.profile('p-9', 'From another tab')]})
    page.wait_for_timeout(2200)
    expect(page.input_value('#modal-name') == 'My long new name', '... and when another tab adds a profile')
    page.click('#close-modal')
    expect('From another tab' in page.inner_text('.gc-table'), 'a change made in another tab appears by itself')
    page.locator('.btn-row-menu').first.click()
    page.click('.btn-cookies-prof')
    page.fill('#cookie-import-area', '[{"name":"a"}]')
    d.runs(activePids={})
    expect(page.input_value('#cookie-import-area') == '[{"name":"a"}]', 'the cookie window keeps the pasted cookies')
    page.keyboard.press('Escape')
    page.wait_for_selector('.gc-ask')
    page.click('#gc-ask-cancel')
    expect(page.input_value('#cookie-import-area') == '[{"name":"a"}]', 'Escape asks before pasted cookies are thrown away')
    page.click('#close-cookie-modal')
    page.click('[data-nav=proxies]')
    page.click('#gc-manual-proxy summary')
    page.fill('#px-col-ip', '192.0.2.77')
    page.fill('#proxy-paste-area', '192.0.2.78:1080')
    d.s.call('POST', '/api/proxies/update', {'upsert': [{'id': 'px-other', 'type': 'HTTP', 'ip': '192.0.2.50', 'port': '8080'}]})
    page.wait_for_selector('text=192.0.2.50')
    expect((page.input_value('#px-col-ip'), page.input_value('#proxy-paste-area')) == ('192.0.2.77', '192.0.2.78:1080'), 'the proxy forms keep what is typed when the list changes')
    page.fill('#proxy-paste-area', '')
    page.click('[data-nav=profiles]')
    d.s.call('POST', '/api/profiles/update', {'remove': ['p-9']})
    page.wait_for_timeout(2000)


def cancel_and_escape(d):
    print('Cancel really cancels')
    page = d.page
    d.edit('Alpha')
    page.fill('#modal-name', 'SHOULD NOT BE KEPT')
    page.click('.gc-step-tab[data-step=network]')
    page.select_option('#modal-proxy-webrtc', 'Disabled')
    page.click('.gc-step-tab[data-step=extras]')
    page.fill('#modal-new-ext-path', extension(d.s, 'one'))
    page.click('#btn-add-custom-ext')
    page.wait_for_selector('.gc-ask .gc-ext-head')
    page.click('#gc-ask-ok')
    page.wait_for_selector('.gc-ext-use')
    page.fill('#modal-new-ext-path', extension(d.s, 'two'))
    page.keyboard.press('Enter')
    page.check('.gc-ask input[name=inPlace]')
    page.click('#gc-ask-ok')
    page.wait_for_selector('.gc-ext-row')
    expect(page.locator('.gc-ext-use:checked').count() == 1 and page.locator('.gc-ext-row').count() == 1 and page.input_value('#modal-proxy-webrtc') == 'Disabled' and page.input_value('#modal-name') == 'SHOULD NOT BE KEPT',
           'adding an extension leaves everything else in the editor alone')
    page.locator('.btn-remove-ext').first.click()
    expect(page.locator('.gc-ext-row').count() == 0 and page.locator('.gc-ext-use:checked').count() == 1, 'an extension can be taken out again')
    page.click('#close-modal-btn')
    d.edit('Alpha')
    page.click('.gc-step-tab[data-step=extras]')
    expect(page.input_value('#modal-name') == 'Alpha' and page.locator('.gc-ext-use').count() == 1 and page.locator('.gc-ext-use:checked, .gc-ext-row').count() == 0, 'after Cancel the profile is as it was')
    page.keyboard.press('Escape')
    page.wait_for_timeout(200)
    expect(page.locator('#modal-name').count() == 0, 'Escape closes an editor without changes at once')
    d.edit('Alpha')
    page.fill('#modal-name', 'x')
    page.keyboard.press('Escape')
    page.wait_for_selector('.gc-ask')
    page.keyboard.press('Escape')
    page.wait_for_timeout(150)
    expect(page.locator('#modal-name').count() == 1 and page.locator('.gc-ask').count() == 0, 'Escape asks before typed changes are thrown away, and a second Escape goes back to them')
    page.click('#close-modal')


def slow_and_failing_saves(d):
    print('slow and failing saves')
    page = d.page
    page.evaluate('''() => { const f = window.fetch; window.fetch = function (u, o) {
        if (String(u).includes('/api/profiles/update') && !window.__slowOnce) { window.__slowOnce = 1; return new Promise(r => setTimeout(r, 2500)).then(() => f.call(window, u, o)); }
        return f.apply(window, arguments); }; }''')
    before = len(d.stored())
    page.click('#btn-quick-random-profile')
    page.wait_for_timeout(200)
    expect(page.locator('.btn-edit-prof').count() == before + 1, 'a new profile is shown at once, also while it is still being saved')
    d.edit('Beta')
    page.fill('#modal-name', 'Beta renamed')
    page.click('#save-modal-btn')
    page.wait_for_selector('#modal-name', state='detached')
    page.wait_for_timeout(3500)
    expect('Beta renamed' in d.names() and len(d.stored()) == before + 1, 'a rename during a slow save and the slow save itself are both stored')
    expect(page.locator('.btn-edit-prof').count() == before + 1 and 'Beta renamed' in page.inner_text('.gc-table'), '... and both are shown')

    d.clear_toasts()
    page.route('**/api/profiles/update', lambda r: r.fulfill(status=500, json={'success': False, 'error': 'Profiles could not be saved: disk full'}))
    page.click('#btn-quick-random-profile')
    expect(d.toast('disk full'), 'a save the server refuses is said, with the reason')
    page.wait_for_timeout(600)
    expect(page.locator('.btn-edit-prof').count() == before + 1, '... and the list shows what is really stored')
    d.edit('Beta')
    page.fill('#modal-name', 'Typed and not lost')
    page.click('#save-modal-btn')
    page.wait_for_selector('#modal-error:not([hidden])')
    expect('disk full' in page.inner_text('#modal-error') and page.input_value('#modal-name') == 'Typed and not lost', 'the editor stays open with everything in it when saving fails')
    page.unroute('**/api/profiles/update')
    page.click('#save-modal-btn')
    page.wait_for_selector('#modal-name', state='detached')
    expect('Typed and not lost' in d.names(), '... and saves on the second try')
    for value, what in (('70000', 'port'), ('', 'needs a port')):
        d.edit('Alpha')
        page.click('.gc-step-tab[data-step=network]')
        page.fill('#modal-proxy-ip', '1.2.3.4')
        page.fill('#modal-proxy-port', value)
        page.click('.gc-step-tab[data-step=start]')
        page.click('#save-modal-btn')
        page.wait_for_timeout(200)
        expect(what in page.inner_text('#modal-error') and page.is_visible('#modal-proxy-port'), f'a proxy with port {value!r} is not saved; the editor shows the field')
        page.click('#close-modal')


def two_tabs(d):
    print('two tabs')
    page, other = d.page, d.open(live=True)
    d.edit('Alpha', other)
    other.fill('#modal-name', 'Alpha from tab two')
    other.click('#save-modal-btn')
    other.wait_for_selector('#modal-name', state='detached')
    d.edit('Typed and not lost')                       # tab one has not looked at the server yet
    page.fill('#modal-name', 'Beta')
    page.click('#save-modal-btn')
    page.wait_for_selector('#modal-name', state='detached')
    page.wait_for_timeout(500)
    expect({'Alpha from tab two', 'Beta'} <= set(d.names()), 'a tab with an old list does not undo what another tab saved')
    page.wait_for_timeout(1800)
    expect('Alpha from tab two' in page.inner_text('.gc-table'), 'and shows it a moment later')
    d.edit('Alpha from tab two')
    page.fill('#modal-name', 'Alpha')
    page.click('#save-modal-btn')
    page.wait_for_selector('#modal-name', state='detached')
    other.close()


def starting(d):
    print('starting a profile')
    page = d.page
    d.clear_toasts()
    d.runs(launching=['p-1'])
    row = lambda: page.locator('tr:has(td.gc-col-name:has-text("Alpha"))').first.inner_text()
    notes = lambda: page.locator('tr:has(td.gc-col-name:has-text("Alpha")) + tr.gc-note-row').first.inner_text()          # a line of its own under the profile
    expect('STARTING' in row().upper() and page.locator('tr:has(td.gc-col-name:has-text("Alpha")) .btn-launch-prof').count() == 0, 'a profile that is starting says so and cannot be started twice')
    d.runs(launching=[], errors={'p-1': {'text': 'The browser <b>closed</b> right after it was started (code 3).', 'at': int(time.time())}})
    expect('NOT STARTED' in row().upper() and '(code 3)' in notes() and '<b>' in notes(), 'a start that failed is shown in the row, with the reason under it as plain text')
    expect(d.toast('was not started'), '... and in a message')
    d.runs(errors={}, activePids={'p-1': 'Port 9231'}, notes={'p-1': ['Proxy problem: the proxy refused the user name or password.']})
    expect('PORT 9231' in row().upper() and 'refused the user name' in notes(), 'a running profile shows its port and what is wrong with it')
    d.runs(activePids={}, notes={})
    expect(page.locator('tr.gc-note-row').count() == 0, 'and nothing under it when all is well')


def proxies(d):
    print('proxies')
    page = d.page
    d.clear_toasts()
    page.click('[data-nav=proxies]')
    page.wait_for_selector('#proxy-paste-area')
    lines = {'198.51.100.7:1080:bob:pa:ss': ('SOCKS5', '198.51.100.7', '1080', 'bob', 'pa:ss'), 'socks5://bob:p%40ss@198.51.100.8:1080': ('SOCKS5', '198.51.100.8', '1080', 'bob', 'p@ss'),
             'bob:p@ss@198.51.100.9:1080': ('SOCKS5', '198.51.100.9', '1080', 'bob', 'p@ss'), 'bob:secret:198.51.100.10:8080': ('HTTP', '198.51.100.10', '8080', 'bob', 'secret'),
             '[2001:db8::1]:1080:u:p': ('SOCKS5', '2001:db8::1', '1080', 'u', 'p'), 'socks4://198.51.100.12:1080': ('SOCKS4', '198.51.100.12', '1080', '', '')}
    page.fill('#proxy-paste-area', '\n'.join(lines) + '\n198.51.100.11:notaport')
    page.click('#btn-import-all-pasted')
    expect(d.toast('6 proxies added, 1 line could not be read'), 'every way sellers write a proxy is read; a line that is none is counted')
    pool = lambda: {p['ip']: (p['type'], p['ip'], p['port'], p.get('username', ''), p.get('password', '')) for p in d.s.call('GET', '/api/proxies')[1]['proxies']}
    expect(all(pool().get(v[1]) == v for v in lines.values()), 'type, address, port, name and password are all stored as written')
    count = len(pool())
    page.fill('#proxy-paste-area', '198.51.100.7:1080:bob:new-password\n198.51.100.8:1080:bob:p@ss')
    page.click('#btn-import-all-pasted')
    expect(d.toast('0 proxies added, 2 were there already (1 updated)') and len(pool()) == count and pool()['198.51.100.7'][4] == 'new-password', 'a second import adds nothing twice and takes a new password over')

    with page.expect_download() as dl:
        page.click('#btn-export-menu')
        page.click('#btn-export-txt-file')
        page.click('#gc-ask-ok')
    with open(dl.value.path(), encoding='utf-8') as f:
        text = f.read()
    expect('socks5://bob:p%40ss@198.51.100.8:1080' in text and 'socks4://198.51.100.12:1080' in text and 'http://bob:secret@198.51.100.10:8080' in text and '[2001:db8::1]' in text, 'the export keeps the type and every character of the login')

    page.route('**/api/proxy/test', lambda r: r.fulfill(json={'success': False, 'status': 'offline', 'error': 'It does not work: the proxy refused the user name or password.', 'kind': 'login'}))
    page.locator('tr:has-text("198.51.100.7") .btn-test-px-row').click()
    expect(d.toast('refused the user name or password'), 'a failed test says why')
    page.unroute('**/api/proxy/test')
    page.route('**/api/proxy/test', lambda r: r.fulfill(json={'success': True, 'status': 'online', 'latency': 210, 'detectedType': 'SOCKS5', 'exitIp': '192.0.2.99', 'location': '🇩🇪 Berlin, Germany', 'placeOf': 'exit'}))
    page.locator('tr:has-text("198.51.100.8") .btn-test-px-row').click()
    expect(d.toast('websites see 192.0.2.99'), 'a good test says which address websites see')
    page.unroute('**/api/proxy/test')

    page.click('[data-nav=profiles]')
    for i in range(2):
        page.locator('.profile-checkbox').nth(i).check()
    page.click('#bulk-proxy-btn')
    page.wait_for_selector('.gc-ask select')
    page.click('#gc-ask-ok')
    expect(d.toast('Proxies assigned to 2 profiles'), 'proxies can be given to several profiles at once')
    used = [p['proxy']['ip'] for p in d.stored()[:2]]
    expect(len(set(used)) == 2 and all(used), f'... one after the other from the list {used}')
    page.click('#bulk-proxy-btn')
    page.wait_for_selector('.gc-ask select')
    page.select_option('.gc-ask select', 'direct')
    page.click('#gc-ask-ok')
    expect(d.toast('set to a direct connection') and not any(p['proxy'].get('enabled') for p in d.stored()[:2]), '... and taken away again')
    page.click('#bulk-clear-btn')


def backup_and_restore(d):
    print('backup and restore')
    page, tmp = d.page, d.s.tmp
    d.clear_toasts()
    d.s.call('POST', '/api/profiles/save', {'profiles': [h.profile('p-1', 'Alpha', proxied()), h.profile('p-2', 'Beta')]})
    page.wait_for_function('() => window.__GHOSTCORE_STATE__.profiles.length === 2')

    def save(secret):
        page.click('#btn-more-menu')
        page.click('#btn-backup-profiles')
        page.wait_for_selector('.gc-ask')
        if secret:
            page.check('.gc-ask input[value=secret]')
            page.fill('.gc-ask input[name=password]', 'short')
            page.click('#gc-ask-ok')
            expect('at least 8' in page.inner_text('.gc-ask-error'), 'a short password for the file is refused')
            page.fill('.gc-ask input[name=password]', 'correct horse')
            page.fill('.gc-ask input[name=again]', 'correct horse')
        with page.expect_download() as dl:
            page.click('#gc-ask-ok')
        path = os.path.join(tmp, dl.value.suggested_filename)
        dl.value.save_as(path)
        with open(path, encoding='utf-8') as f:
            return path, f.read()

    plain, text = save(False)
    expect('pw-1' not in text and '"Alpha"' in text, 'a plain backup holds no proxy password')
    secret, text = save(True)
    expect('pw-1' not in text and 'Alpha' not in text and '203.0.113.5' not in text, 'an encrypted backup shows nothing')

    def restore(path, how=None, password=None, button='#gc-restore-ok'):
        d.clear_toasts()
        page.set_input_files('#btn-restore-profiles-file', path)
        page.wait_for_selector('.gc-ask')
        if password:
            page.fill('.gc-ask input[name=password]', password)
            page.click('#gc-ask-ok')
            page.wait_for_selector('#gc-restore-ok, .gc-toast-bad')
        if page.locator('#gc-restore-ok').count() == 0:
            return
        if how:
            page.check(f'.gc-ask input[value={how}]')
        page.click(button)
        page.wait_for_timeout(900)

    d.s.call('POST', '/api/profiles/save', {'profiles': [h.profile('p-1', 'Alpha changed', proxied()), h.profile('p-3', 'Only here')]})
    page.wait_for_function('() => window.__GHOSTCORE_STATE__.profiles.some(p => p.name === "Only here")')
    restore(plain, button='#gc-restore-cancel')
    expect(d.names() == ['Alpha changed', 'Only here'], 'Cancel in the restore question changes nothing')
    restore(plain, 'add')
    expect(d.names() == ['Alpha changed', 'Only here', 'Beta'], '"Add what is missing" adds, and leaves the rest alone')
    restore(plain, 'merge')
    expect(sorted(d.names()) == ['Alpha', 'Beta', 'Only here'], '"set the known ones back" does that and keeps the others')
    expect(next(p for p in d.stored() if p['id'] == 'p-1')['proxy']['password'] == 'pw-1', '... and a backup without passwords does not wipe out a stored one')
    d.runs(activePids={'p-3': 'Port 9222'})
    page.set_input_files('#btn-restore-profiles-file', plain)
    page.wait_for_selector('#gc-restore-ok')
    page.check('.gc-ask input[value=replace]')
    page.click('#gc-restore-ok')
    expect('is running' in page.inner_text('.gc-ask-error') and len(d.stored()) == 3, 'a running profile is not removed under its open browser')
    page.click('#gc-restore-cancel')
    d.runs(activePids={})
    restore(plain, 'replace')
    expect(sorted(d.names()) == ['Alpha', 'Beta'], '"Replace everything" leaves exactly the backup')

    d.clear_toasts()
    d.s.call('POST', '/api/profiles/save', {'profiles': []})
    d.s.call('POST', '/api/proxies/save', {'proxies': []})
    page.wait_for_function('() => window.__GHOSTCORE_STATE__.profiles.length === 0')
    restore(secret, password='wrong password')
    expect(d.toast('password is wrong') and d.names() == [], 'a wrong password for the file is said, and nothing is changed')
    restore(secret, 'add', password='correct horse')
    back = {p['id']: p for p in d.stored()}
    expect(sorted(back) == ['p-1', 'p-2'] and back['p-1']['proxy']['password'] == 'pw-1', 'the encrypted backup brings everything back, passwords included')
    expect(len(d.s.call('GET', '/api/proxies')[1]['proxies']) >= 1, '... and the proxy list')

    for content, what in (('not json', 'not a GhostCore backup'), ('[]', 'no profiles'), ('{"profiles": 5}', 'no profiles')):
        d.clear_toasts()
        path = os.path.join(tmp, 'bad.json')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(content)
        page.set_input_files('#btn-restore-profiles-file', path)
        expect(d.toast(what), f'a file with {content!r} is refused with a reason')
    old = [dict(h.profile('x', '<img src=x onerror=window.__hacked=1>', {'enabled': False, 'location': '"><img src=x onerror=window.__hacked=1>'}), id='../../evil', tags=['<script>window.__hacked=1</script>'], status='running', pid='Port 1')]
    path = os.path.join(tmp, 'old.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(old, f)
    restore(path, 'add')
    got = next((p for p in d.stored() if 'onerror' in p['name']), None)
    expect(got is not None and re.fullmatch(r'[A-Za-z0-9._-]{1,64}', got['id']) is not None, 'a backup of an older version is read; a dangerous id is replaced')
    page.locator('tr:has-text("onerror") .btn-row-menu').click()
    page.click('.btn-delete-prof')
    page.wait_for_selector('.gc-ask')
    page.click('#gc-ask-ok')
    expect(d.toast('is in the recycle bin') and page.evaluate('() => window.__hacked') is None, 'names with HTML in them stay text everywhere')

    here = proxied('127.0.0.1', privateNetwork=True)
    d.s.call('POST', '/api/profiles/save', {'profiles': [h.profile('mine', 'Mine', here, automationPort=True)]})
    page.wait_for_function('() => window.__GHOSTCORE_STATE__.profiles.length === 1')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({'ghostcoreBackup': 2, 'profiles': [h.profile('mine', 'Mine', here, automationPort=True), h.profile('theirs', 'Theirs', here, automationPort=True)]}, f)
    restore(path, 'merge')
    got = {p['id']: (p.get('automationPort'), p['proxy'].get('privateNetwork')) for p in d.stored()}
    expect(got == {'mine': (True, True), 'theirs': (None, None)} and d.toast('switched off now'), 'a file opens no automation port and no private network that was not open here before')


def server_gone(d):
    print('GhostCore stops and comes back')
    page = d.page
    page.unroute('**/api/profiles/active')
    d.s.stop()
    try:
        page.wait_for_selector('#gc-offline', timeout=12000)
        expect(True, 'the page says that GhostCore has stopped')
    except Exception:
        expect(False, 'the page says that GhostCore has stopped')
    d.s.start()
    try:
        page.wait_for_selector('#gc-offline', state='detached', timeout=12000)
        expect(True, '... and goes on by itself when it is back')
    except Exception:
        expect(False, '... and goes on by itself when it is back')
    expect(page.locator('.btn-edit-prof').count() == len(d.stored()), '... with the current list')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium', default=h.CHROMIUM)
    chromium = ap.parse_args().chromium
    start = [h.profile('p-1', 'Alpha'), h.profile('p-2', 'Beta')]
    with h.Server(start, [], env={'GHOSTCORE_CHROMIUM_PATH': sys.executable}) as s, sync_playwright() as pw:
        d = Dashboard(pw, chromium, s)
        for step in (typed_text, cancel_and_escape, slow_and_failing_saves, two_tabs, starting, proxies, backup_and_restore, server_gone):
            try:
                step(d)
            except Exception as e:
                problems.append(f'{step.__name__} stopped: {type(e).__name__}: {str(e)[:300]}')
                print('  FAIL ', problems[-1])
                d.page.close()
                d.active.update(activePids={}, launching=[], errors={}, notes={})
                d.page = d.open()
        d.br.close()
    print('problems:', len(problems))
    for p in problems:
        print(' -', p)
    sys.exit(1 if problems else 0)

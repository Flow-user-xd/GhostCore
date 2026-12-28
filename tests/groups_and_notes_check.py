"""Groups, notes, "last used" and the order of the list: the real page and the real server; when profiles were used is decided by the test.
Run: python tests/groups_and_notes_check.py [--chromium PATH]        (needs Playwright and a Chromium)"""
import argparse
import json
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
from playwright.sync_api import sync_playwright  # noqa: E402
import server_harness as h  # noqa: E402

problems = []
EVIL = '<img src=x onerror="window.__evil=1">'
DAY = 86400


def expect(ok, text):
    print(('  ok    ' if ok else '  FAIL  ') + text)
    if not ok:
        problems.append(text)


class Page:
    def __init__(self, browser, server):
        self.s, now = server, int(time.time())
        self.now, self.used, self.active = now, {'p-1': now - 3 * DAY, 'p-3': now - 40, 'p-4': now - 400 * DAY}, {}
        self.ctx = browser.new_context(viewport={'width': 1500, 'height': 1000}, accept_downloads=True, extra_http_headers={'X-GhostCore-Token': h.TOKEN})
        self.page = p = self.ctx.new_page()
        p.on('pageerror', lambda e: problems.append('page error: ' + str(e)))
        p.on('dialog', lambda d: (problems.append('a browser message window came up: ' + d.message[:80]), d.accept()))
        p.route('**/api/activity', lambda r: r.fulfill(json=dict(r.fetch().json(), used=self.used)))
        p.route('**/api/profiles/active', lambda r: r.fulfill(json=dict(r.fetch().json(), activePids=self.active)))
        self.open()

    def open(self):
        self.page.goto(f'http://127.0.0.1:{self.s.port}/')
        self.page.wait_for_selector('.btn-row-menu')
        self.page.wait_for_function('() => window.GC_HOST !== undefined && window.__GHOSTCORE_STATE__.activity')
        self.page.wait_for_timeout(100)

    def names(self):
        return self.page.eval_on_selector_all('.gc-table tbody td.gc-col-name > div:first-child', 'all => all.map(x => x.textContent)')

    def headings(self):
        return [' '.join(t.split()) for t in self.page.locator('.gc-group-row').all_inner_texts()]

    def stored(self, name):
        return next((p for p in self.s.call('GET', '/api/profiles')[1]['profiles'] if p['name'] == name), {})

    def until(self, look, ms=5000):
        for _ in range(ms // 100):
            if look():
                return True
            self.page.wait_for_timeout(100)
        return bool(look())

    def menu(self, pid, item):
        self.page.click(f'#btn-row-menu-{pid}')
        self.page.click(f'#gc-row-menu {item}')

    def row(self, pid):
        return self.page.locator(f'tr:has(.profile-checkbox[data-id="{pid}"])')


def one_profile(d):
    print('group and note of one profile')
    p = d.page
    expect(p.locator('#list-group').count() == 0, 'without groups there is no list of groups')
    d.menu('p-1', '.btn-memo-prof')
    p.wait_for_selector('.gc-ask')
    expect(p.evaluate('document.activeElement.name') == 'group', 'the cursor is in the first field')
    p.fill('.gc-ask input[name=group]', '  Shops   Berlin ')
    p.fill('.gc-ask textarea[name=notes]', 'Customer Miller\nsecond line ' + EVIL)
    p.click('#gc-ask-ok')
    expect(d.until(lambda: d.stored('Alpha').get('group') == 'Shops Berlin' and d.stored('Alpha').get('notes') == 'Customer Miller\nsecond line ' + EVIL), 'both are stored')
    row = d.row('p-1')
    expect(row.locator('.gc-chip-group').inner_text().strip() == 'Shops Berlin', 'the row shows the group')
    expect('Customer Miller' in row.locator('.gc-memo').inner_text() and row.locator('.gc-memo').get_attribute('title').endswith(EVIL), '... and the note')
    expect(not p.evaluate('window.__evil') and p.locator('#gc-page img[src=x]').count() == 0, 'text stays text')
    row.locator('.gc-memo').click()
    p.wait_for_selector('.gc-ask')
    expect(p.input_value('.gc-ask textarea[name=notes]').startswith('Customer Miller\nsecond'), 'a click on the note opens it, with its lines')
    p.fill('.gc-ask textarea[name=notes]', '')
    p.keyboard.press('Escape')
    expect(d.stored('Alpha').get('notes', '').startswith('Customer'), 'Escape changes nothing')
    d.menu('p-2', '.btn-memo-prof')
    p.fill('.gc-ask input[name=group]', 'shops berlin')
    p.keyboard.press('Enter')
    expect(d.until(lambda: d.stored('beta').get('group') == 'Shops Berlin'), 'the same name in small letters is the same group')
    expect(p.locator('#list-group').count() == 1, 'the list of groups is there now')


def the_editor(d):
    print('the editor')
    p = d.page
    p.click('.btn-edit-prof[data-id="p-3"]')
    p.fill('#modal-group', 'Mail')
    p.fill('#modal-notes', 'main address')
    p.click('#save-modal-btn')
    expect(d.until(lambda: d.stored('Gamma 10').get('group') == 'Mail' and d.stored('Gamma 10').get('notes') == 'main address'), 'group and note are saved with a profile')
    p.click('.btn-edit-prof[data-id="p-1"]')
    expect(p.input_value('#modal-group') == 'Shops Berlin' and p.input_value('#modal-notes').startswith('Customer Miller\nsecond'), 'the editor shows what is stored')
    p.fill('#modal-notes', '')
    p.keyboard.press('Escape')
    expect(p.locator('.gc-ask').count() == 1, 'closing with a changed note asks first')
    p.click('#gc-ask-ok')
    expect(d.stored('Alpha').get('notes', '').startswith('Customer'), '... and changes nothing')


def many_profiles(d):
    print('several profiles, and the list')
    p = d.page
    p.select_option('#list-group', 'g:Shops Berlin')
    expect(d.names() == ['Alpha', 'beta'], 'a group alone')
    p.click('#select-all-checkbox')
    expect('2 selected' in p.inner_text('.gc-bulkbar'), '"select all" selects only what is shown')
    p.click('#bulk-group-btn')
    p.wait_for_selector('.gc-ask')
    expect(p.input_value('.gc-ask input[name=group]') == 'Shops Berlin', 'it starts with the group they have in common')
    p.fill('.gc-ask input[name=group]', 'SHOPS berlin')
    p.click('#gc-ask-ok')
    expect(d.until(lambda: {d.stored('Alpha').get('group'), d.stored('beta').get('group')} == {'SHOPS berlin'}), 'a whole group can be renamed, also only in its spelling')
    expect(d.until(lambda: d.names() == ['Alpha', 'beta']) and p.input_value('#list-group') == 'g:SHOPS berlin', 'the list goes on showing it under its new name')
    expect(d.stored('Alpha').get('notes', '').startswith('Customer'), 'the notes stayed')
    p.click('#bulk-clear-btn')
    p.click('#btn-quick-random-profile')
    expect(d.until(lambda: len(d.names()) == 3), 'a new random profile lands in the group that is shown')
    p.click('#btn-create-modal')
    expect(p.input_value('#modal-group') == 'SHOPS berlin', '... and so does a new profile from the editor')
    p.keyboard.press('Escape')
    p.click('#btn-bulk-create-modal')
    expect(p.input_value('#bulk-group') == 'SHOPS berlin', '... and "Create many"')
    p.fill('#bulk-count', '2')
    p.fill('#bulk-group', 'mail')
    p.click('#btn-submit-bulk-create')
    expect(d.until(lambda: sum(x.get('group') == 'Mail' for x in d.s.call('GET', '/api/profiles')[1]['profiles']) == 3), '"Create many" puts all new ones into a group')
    p.reload()
    p.wait_for_selector('.btn-row-menu')
    expect(p.input_value('#list-group') == 'g:SHOPS berlin' and len(d.names()) == 3, 'the choice is still there after a reload')
    p.fill('#search-input', 'miller')
    expect(d.names() == ['Alpha'], 'the search looks into the notes')
    p.fill('#search-input', 'zzz')
    expect('No profile of the group "SHOPS berlin" matches your search.' in p.inner_text('.gc-empty'), 'it says why the list is empty')
    p.fill('#search-input', '')
    p.select_option('#list-group', 'none')
    expect(d.names() == ['delta 9'], 'the ones without a group')
    p.select_option('#list-group', 'all')
    d.row('p-1').locator('.gc-chip-group').click()
    expect(p.input_value('#list-group') == 'g:SHOPS berlin', 'a click on a group in a row shows it')
    d.row('p-1').locator('.gc-chip-group').click()
    expect(p.input_value('#list-group') == 'all', '... and a second click everything')
    random = [x['id'] for x in d.s.call('GET', '/api/profiles')[1]['profiles'] if x['id'] not in ('p-1', 'p-2', 'p-3', 'p-4')]
    d.s.call('POST', '/api/profiles/delete', {'ids': random})
    expect(d.until(lambda: len(d.names()) == 4), '(tidied up)')
    d.menu('p-1', '.btn-clone-prof')
    expect(d.until(lambda: d.stored('Alpha (Copy)').get('group') == 'SHOPS berlin') and 'notes' not in d.stored('Alpha (Copy)'), 'a clone is in the same group and has no note')
    d.s.call('POST', '/api/profiles/delete', {'ids': [d.stored('Alpha (Copy)')['id']]})
    d.until(lambda: len(d.names()) == 4)


def order(d):
    print('order and last use')
    p = d.page
    expect(d.names() == ['Alpha', 'beta', 'Gamma 10', 'delta 9'], 'as stored')
    p.select_option('#list-sort', 'name')
    expect(d.names() == ['Alpha', 'beta', 'delta 9', 'Gamma 10'], 'by name, small and capital letters alike')
    p.select_option('#list-sort', 'used')
    expect(d.names() == ['Gamma 10', 'Alpha', 'delta 9', 'beta'], 'last used first, the never used at the end')
    texts = {pid: d.row(pid).locator('.gc-used').inner_text() for pid in ('p-1', 'p-2', 'p-3', 'p-4')}
    expect(texts['p-1'] == 'used 3 days ago' and texts['p-2'] == 'never used' and texts['p-3'] == 'used just now' and texts['p-4'].startswith('used ') and str(time.localtime(d.now - 400 * DAY).tm_year) in texts['p-4'], f'in words: {texts}')
    expect(d.row('p-1').locator('.gc-used').get_attribute('title').startswith('Last used '), 'the exact time when the mouse rests on it')
    p.focus('#list-sort')
    d.used['p-2'] = d.now
    d.active['p-2'] = 'Active'
    expect(d.until(lambda: d.row('p-2').locator('.badge-active').count() == 1) and p.evaluate('document.activeElement.id') == 'list-sort', 'news come through although the list of orders has the focus')
    expect(d.until(lambda: d.names()[0] == 'beta'), 'a profile that was opened moves to the top')
    expect(d.row('p-2').locator('.gc-used').count() == 0, 'an open profile says "Running", not when it was used')
    d.active.clear()
    expect(d.until(lambda: d.row('p-2').locator('.gc-used').count() == 1 and d.row('p-2').locator('.gc-used').inner_text() == 'used just now'), 'after it was closed: just now')
    p.select_option('#list-sort', 'group')
    expect(d.names() == ['Gamma 10', 'Alpha', 'beta', 'delta 9'] and d.headings() == ['Mail 1 profile', 'SHOPS berlin 2 profiles', 'Without a group 1 profile'], f'by group, with headings: {d.headings()}')
    expect(p.locator('.gc-chip-group').count() == 0, 'then no row repeats its group')
    p.locator('.group-checkbox').nth(1).click()
    expect('2 selected' in p.inner_text('.gc-bulkbar') and p.locator('.group-checkbox').nth(1).is_checked(), 'the box of a heading selects the group')
    p.locator('.group-checkbox').nth(1).click()
    expect(p.locator('.gc-bulkbar').count() == 0, '... and takes it back')
    p.locator('.group-checkbox').nth(0).click()
    p.click('#bulk-group-btn')
    p.fill('.gc-ask input[name=group]', '')
    p.click('#gc-ask-ok')
    expect(d.until(lambda: 'group' not in d.stored('Gamma 10')) and d.until(lambda: d.headings()[-1] == 'Without a group 2 profiles'), 'an empty name takes profiles out of their group')
    p.select_option('#list-sort', 'added')


def backup(d):
    print('backup')
    p = d.page
    p.click('#btn-more-menu')
    p.click('#btn-backup-profiles')
    expect('your notes too' in p.inner_text('.gc-ask'), 'the backup without a password says that notes can be read')
    with p.expect_download() as got:
        p.click('#gc-ask-ok')
    with open(got.value.path(), encoding='utf-8') as f:
        kept = {x['name']: x for x in json.load(f)['profiles']}
    expect(kept['Alpha'].get('group') == 'SHOPS berlin' and kept['Alpha'].get('notes', '').startswith('Customer'), 'groups and notes are in the backup')


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--chromium', default=h.CHROMIUM)
    args = a.parse_args()
    profiles = [h.profile('p-1', 'Alpha'), h.profile('p-2', 'beta'), h.profile('p-3', 'Gamma 10'), h.profile('p-4', 'delta 9')]
    with sync_playwright() as p, h.Server(profiles=profiles) as s:
        browser = p.chromium.launch(executable_path=args.chromium, headless=True, args=['--no-sandbox'])
        d = Page(browser, s)
        for part in (one_profile, the_editor, many_profiles, order, backup):
            part(d)
        browser.close()
    print(f'\n{len(problems)} problem(s)' + ''.join('\n  - ' + x for x in problems))
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())

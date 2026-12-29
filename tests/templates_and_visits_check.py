"""Templates for new profiles, throw-away profiles, and whose address a proxy comes out at: the real page, the real server and a real browser.
Run: python tests/templates_and_visits_check.py [--chromium PATH]        (needs Playwright and a Chromium)"""
import argparse
import json
import os
import signal
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
from playwright.sync_api import sync_playwright  # noqa: E402
import cdp_client  # noqa: E402
import server_harness as h  # noqa: E402

problems = []
EVIL = '<img src=x onerror="window.__evil=1">'


def expect(ok, text):
    print(('  ok    ' if ok else '  FAIL  ') + text)
    if not ok:
        problems.append(text)


def proxy(n, code, place, **more):
    return dict({'id': f'px-{n}', 'type': 'SOCKS5', 'ip': f'203.0.113.{n}', 'port': '1080', 'username': f'u{n}', 'password': 'p', 'location': place, 'countryCode': code, 'country': place.split(', ')[-1],
                 'city': '', 'timezone': 'Europe/Berlin', 'exitIp': f'198.51.100.{n}', 'latency': 90 + n}, **more)


POOL = [proxy(1, 'DE', 'Frankfurt, Germany', network='Example Hosting GmbH', networkKind='hosting'), proxy(2, 'DE', 'Berlin, Germany', network='Deutsche Telekom AG', networkKind='isp'),
        proxy(3, 'DE', 'Munich, Germany', network='Only A Name' + EVIL, networkKind=''), proxy(4, 'IN', 'Mumbai, India', network='x', networkKind='constructor'), dict(proxy(5, 'FR', ''), countryCode='')]


class Page:
    def __init__(self, browser, server):
        self.s = server
        self.ctx = browser.new_context(viewport={'width': 1500, 'height': 1000}, accept_downloads=True, extra_http_headers={'X-GhostCore-Token': h.TOKEN})
        self.page = p = self.ctx.new_page()
        p.on('pageerror', lambda e: problems.append('page error: ' + str(e)))
        p.on('dialog', lambda d: (problems.append('a browser message window came up: ' + d.message[:80]), d.accept()))
        p.goto(f'http://127.0.0.1:{server.port}/')
        p.wait_for_selector('.btn-row-menu')
        p.wait_for_function('() => window.GC_HOST !== undefined && window.__GHOSTCORE_STATE__.activity')
        p.wait_for_timeout(100)

    def profiles(self):
        return self.s.call('GET', '/api/profiles')[1]['profiles']

    def stored(self, name):
        return next((p for p in self.profiles() if p['name'] == name), {})

    def templates(self):
        return self.s.call('GET', '/api/templates')[1]['templates']

    def until(self, look, ms=8000):
        for _ in range(ms // 100):
            if look():
                return True
            self.page.wait_for_timeout(100)
        return bool(look())

    def more(self, item):
        self.page.evaluate('window.scrollTo(0, 0)')
        self.page.wait_for_timeout(200)                     # (scrolling closes an open menu)
        self.page.click('#btn-more-menu')
        self.page.click(item)

    def row_menu(self, pid, item=None):
        self.page.click(f'#btn-row-menu-{pid}')
        words = self.page.locator('#gc-row-menu .gc-menu-item').all_inner_texts()
        if item:
            self.page.click(f'#gc-row-menu {item}')
        else:
            self.page.keyboard.press('Escape')
        return words

    def toast(self, part, ms=8000):
        return self.until(lambda: any(part in t for t in self.page.locator('.gc-toast span').all_inner_texts()), ms)

    def ok(self):
        self.page.click('#gc-ask-ok')


def whose_address(d):
    print('whose address a proxy comes out at')
    p = d.page
    p.click('[data-nav="proxies"]') if p.locator('[data-nav="proxies"]').count() else p.click('text=Proxies >> nth=0')
    p.wait_for_selector('.btn-test-px-row')
    chips = p.locator('.gc-chip-net')
    expect(chips.all_inner_texts()[:2] == ['Hosting company', 'Internet provider'], 'a hosting company and an internet provider are named')
    expect('Example Hosting GmbH' in chips.nth(0).get_attribute('title') and 'stricter' in chips.nth(0).get_attribute('title'), '... with the name and what it means')
    expect(chips.nth(2).inner_text() == 'Only A Name' + EVIL and not p.evaluate('window.__evil'), 'a network of unknown kind shows its name, as text')
    expect(chips.nth(3).inner_text() == 'x', 'a word that means something in the language of the page means nothing here')
    p.fill('#proxy-search-input', 'hosting')
    expect(d.until(lambda: p.locator('.btn-test-px-row').count() == 1), 'the search finds the hosting companies')
    p.fill('#proxy-search-input', '')
    p.route('**/api/proxy/test', lambda r: r.fulfill(json={'success': True, 'status': 'online', 'latency': 210, 'detectedType': 'SOCKS5', 'exitIp': '198.51.100.2', 'placeOf': 'exit', 'location': 'Berlin, Germany',
                                                           'network': 'Deutsche Telekom AG', 'networkKind': 'isp'}))
    p.click('.btn-test-px-row[data-id="px-2"]')
    expect(d.toast('websites see 198.51.100.2 (Berlin, Germany), an address of an internet provider (Deutsche Telekom AG)'), 'a test says it in words')
    p.unroute('**/api/proxy/test')
    p.click('[data-nav="profiles"]') if p.locator('[data-nav="profiles"]').count() else p.click('text=Profiles >> nth=0')
    p.wait_for_selector('.btn-row-menu')


def the_form(d):
    print('making and changing a template')
    p = d.page
    d.more('#btn-templates')
    expect('No templates yet' in p.inner_text('#gc-popup'), 'an empty list says how to make one')
    p.click('#btn-tpl-add')
    d.ok()
    expect('Give the template a name' in p.inner_text('.gc-ask-error'), 'it needs a name')
    p.fill('.gc-ask [name=name]', ' Shops  Germany ')
    for field, wrong, part in (('startUrl', 'example.com', 'full address'), ('languages', 'de,,en', 'language code'), ('languages', 'German language', 'language code'), ('extensions', 'C:\\a,b', 'comma')):
        p.fill(f'.gc-ask [name={field}]', wrong)
        d.ok()
        expect(part in p.inner_text('.gc-ask-error'), f'{field}: "{wrong}" is refused')
        p.fill(f'.gc-ask [name={field}]', '')
    options = p.locator('.gc-ask [name=proxy] option').all_inner_texts()
    expect(options == ['No proxy', 'A free one of the saved proxies (4 free)', 'Germany (2 free)', 'India (1 free)'], f'the countries of the saved proxies, with how many are free: {options}')
    p.select_option('.gc-ask [name=proxy]', 'free:DE')
    p.select_option('.gc-ask [name=webrtc]', 'Chrome')
    p.fill('.gc-ask [name=startUrl]', 'https://example.com/shop')
    p.fill('.gc-ask [name=extensions]', '"C:\\Tools\\one"\n\n  D:\\two.crx ')
    p.fill('.gc-ask [name=group]', 'shops')
    p.uncheck('.gc-ask [name=keepCache]')
    d.ok()
    expect(d.until(lambda: len(d.templates()) == 1), 'it is stored')
    t = d.templates()[0]
    expect((t['name'], t['proxy'], t['country'], t['webrtc'], t['startUrl'], t['extensions'], t['group'], t['keepCache'], t['throwAway'])
           == ('Shops Germany', 'free', 'DE', 'Chrome', 'https://example.com/shop', ['C:\\Tools\\one', 'D:\\two.crx'], 'Shops', False, False), f'... as it was typed, the group in its known spelling: {t}')
    words = p.inner_text('.gc-tpl-text')
    expect(all(x in words for x in ('a free proxy from Germany', 'Public IP only', 'opens https://example.com/shop', '2 extensions', 'group "Shops"', 'cache emptied')), f'the list says what is in it: {words!r}')
    p.click('.btn-tpl-change')
    expect(p.input_value('.gc-ask [name=name]') == 'Shops Germany' and p.input_value('.gc-ask [name=proxy]') == 'free:DE' and p.input_value('.gc-ask [name=extensions]') == 'C:\\Tools\\one\nD:\\two.crx'
           and not p.is_checked('.gc-ask [name=keepCache]'), 'the form shows what is stored')
    p.fill('.gc-ask [name=name]', 'Shops DE ' + EVIL[:40])
    d.ok()
    expect(d.until(lambda: d.templates()[0]['name'].startswith('Shops DE')) and len(d.templates()) == 1 and not p.evaluate('window.__evil'), 'changed, and text stays text')
    p.click('.btn-tpl-change')
    p.fill('.gc-ask [name=name]', 'Shops DE')
    d.ok()
    d.until(lambda: d.templates()[0]['name'] == 'Shops DE')
    p.click('#btn-tpl-add')
    p.fill('.gc-ask [name=name]', 'shops de')
    d.ok()
    expect('already a template' in p.inner_text('.gc-ask-error'), 'two templates cannot have one name')
    p.keyboard.press('Escape')
    p.route('**/api/templates/save', lambda r: r.fulfill(status=503, json={'success': False, 'error': 'the disk is full'}))
    p.click('#btn-tpl-add')
    p.fill('.gc-ask [name=name]', 'Lost?')
    p.fill('.gc-ask [name=startUrl]', 'https://example.org/typed')
    d.ok()
    expect(d.toast('the disk is full') and p.input_value('.gc-ask [name=startUrl]') == 'https://example.org/typed', 'when it cannot be stored, what was typed is still there')
    p.unroute('**/api/templates/save')
    p.keyboard.press('Escape')
    p.keyboard.press('Escape')
    expect(p.locator('#gc-popup > *').count() == 0, 'Escape closes the list')


def new_profiles(d):
    print('new profiles from a template')
    p = d.page
    p.click('#btn-create-modal')
    expect(p.locator('#gc-editor-template option').all_inner_texts() == ['No template: a random PC', 'Shops DE'], 'the window for a new profile offers the templates')
    p.select_option('#gc-editor-template', index=1)
    p.wait_for_timeout(200)
    expect(p.input_value('#modal-name') == 'Shops DE 1' and p.input_value('#modal-start-url') == 'https://example.com/shop' and p.input_value('#modal-group') == 'Shops'
           and p.input_value('#modal-proxy-ip') == '203.0.113.2' and not p.is_checked('#modal-keep-cache') and p.input_value('#modal-proxy-webrtc') == 'Chrome', 'the form is filled from it, with the first free German proxy')
    p.fill('#modal-name', 'typed by hand')
    p.select_option('#gc-editor-template', index=0)
    expect('is replaced' in p.inner_text('.gc-ask'), 'what was changed is not thrown away without a question')
    p.click('#gc-ask-cancel')
    expect(p.input_value('#gc-editor-template') != '' and p.input_value('#modal-name') == 'typed by hand', '... and "Cancel" leaves everything as it is')
    p.fill('#modal-name', 'Shops DE 1')
    p.click('#save-modal-btn')
    d.until(lambda: d.stored('Shops DE 1'))
    one = d.stored('Shops DE 1')
    expect(one.get('customExtensions') == ['C:\\Tools\\one', 'D:\\two.crx'] and one['proxy']['webrtc'] == 'Chrome' and one['proxy']['username'] == 'u2' and one.get('keepCache') is False
           and one['startUrl'] == 'https://example.com/shop' and one['group'] == 'Shops' and 'throwAway' not in one and 'isNew' not in one, 'the profile has what the template says')
    p.click('#btn-create-modal')
    p.wait_for_timeout(100)
    expect(p.input_value('#gc-editor-template') == '' and p.input_value('#modal-name') == 'New Custom Profile' and p.input_value('#modal-start-url') == '', 'the next new profile starts without a template')
    p.keyboard.press('Escape')

    p.click('#btn-bulk-create-modal')
    p.select_option('#bulk-template', index=1)
    expect(p.input_value('#bulk-proxy-mode') == 'free:DE' and p.input_value('#bulk-group') == 'Shops' and 'a free proxy from Germany' in p.inner_text('#bulk-template-about'), '"Create many" takes proxy and group over')
    p.fill('#bulk-count', '3')
    p.click('#btn-submit-bulk-create')
    expect('Only 1 free proxy is left. Create 1' in p.inner_text('#bulk-error'), 'three profiles do not get one proxy')
    p.fill('#bulk-count', '1')
    p.click('#btn-submit-bulk-create')
    expect(d.until(lambda: d.stored('Shops DE 2')) and d.stored('Shops DE 2')['proxy']['ip'] == '203.0.113.3' and d.stored('Shops DE 2').get('customExtensions') == ['C:\\Tools\\one', 'D:\\two.crx'], 'one does, and it has the rest too')
    p.click('#btn-bulk-create-modal')
    p.select_option('#bulk-template', index=1)
    expect(p.input_value('#bulk-proxy-mode') == 'free:DE' and 'No free proxy from Germany is left' in p.inner_text('#bulk-error'), 'when no proxy is free the window says so, and stays with what the template wants')
    p.click('#btn-submit-bulk-create')
    p.wait_for_timeout(300)
    expect('No free proxy from Germany is left' in p.inner_text('#bulk-error') and sum('Bulk' in x.get('tags', []) for x in d.profiles()) == 1, '... and nothing is made that would go out without a proxy')
    p.select_option('#bulk-template', index=0)
    p.select_option('#bulk-proxy-mode', 'free:')
    p.fill('#bulk-group', '')
    p.fill('#bulk-count', '2')
    p.click('#btn-submit-bulk-create')
    expect(d.until(lambda: sum('Bulk' in x.get('tags', []) for x in d.profiles()) == 3), 'without a template two more')
    used = [x['proxy']['ip'] for x in d.profiles() if x['proxy'].get('enabled')]
    expect(len(used) == len(set(used)) == 5, f'every profile has a proxy of its own: {used}')

    d.more('#btn-templates')
    p.click('.btn-tpl-new')
    expect(d.toast('No free proxy from Germany is left') and p.input_value('#modal-proxy-ip') == '' and p.input_value('#modal-name') == 'Shops DE 3', 'a new profile without a free proxy: the editor opens and says so')
    p.click('#save-modal-btn')
    expect('without a proxy' in p.inner_text('.gc-ask') and 'the address of this PC' in p.inner_text('.gc-ask'), '... and it is not saved without one unasked')
    p.click('#gc-ask-cancel')
    expect(p.locator('#modal-proxy-ip').is_visible() and not d.stored('Shops DE 3'), '"Choose a proxy" leads to the place where that is done')
    p.click('#save-modal-btn')
    d.ok()
    expect(d.until(lambda: d.stored('Shops DE 3')) and not d.stored('Shops DE 3')['proxy'].get('enabled'), 'who wants it without one gets it')
    d.s.call('POST', '/api/profiles/delete', {'ids': [d.stored('Shops DE 3')['id']], 'erase': True})
    d.until(lambda: p.locator('.btn-row-menu').count() == len(d.profiles()))
    d.more('#btn-templates')
    p.click('.btn-tpl-many')
    expect(p.input_value('#bulk-template') != '' and p.locator('.btn-tpl-new').count() == 0, '"Create many" of a template opens with it')
    p.keyboard.press('Escape')


def out_of_a_profile(d):
    print('a template out of a profile')
    p = d.page
    pid = d.stored('Shops DE 1')['id']
    d.row_menu(pid, '.btn-template-of')
    expect(p.input_value('.gc-ask [name=name]') == 'Shops' and p.input_value('.gc-ask [name=proxy]') == 'free:DE' and p.input_value('.gc-ask [name=startUrl]') == 'https://example.com/shop'
           and p.input_value('.gc-ask [name=webrtc]') == 'Chrome' and p.input_value('.gc-ask [name=group]') == 'Shops', 'the form is filled with what the profile has')
    p.check('.gc-ask [name=throwAway]')
    p.select_option('.gc-ask [name=proxy]', 'none')
    p.fill('.gc-ask [name=name]', 'One visit')
    d.ok()
    expect(d.until(lambda: len(d.templates()) == 2) and d.templates()[1]['throwAway'] is True, 'it is stored')


def one_visit(d):
    print('a throw-away profile')
    p = d.page
    d.more('#btn-throw-away')
    options = p.locator('.gc-ask [name=proxy] option').all_inner_texts()
    expect(p.input_value('.gc-ask [name=proxy]') == 'free:' and options[1].endswith('(0 free)') and len([o for o in options if o.startswith('[SOCKS5]')]) == 5, 'the window starts with "a free proxy", and says that none is; each can be chosen')
    d.ok()
    expect('No free proxy is left' in p.inner_text('.gc-ask-error'), 'nothing opens from the address of this PC unasked')
    p.select_option('.gc-ask [name=template]', label='Shops DE')
    d.ok()
    expect(p.input_value('.gc-ask [name=proxy]') == 'free:DE' and 'No free proxy from Germany is left' in p.inner_text('.gc-ask-error') and not d.stored('Throw-away 1'), '... also not when a template wants a proxy')
    p.select_option('.gc-ask [name=template]', label='One visit')
    expect(p.input_value('.gc-ask [name=url]') == 'https://example.com/shop' and p.input_value('.gc-ask [name=proxy]') == 'direct', 'the template fills in the start page, and that it works without a proxy')
    p.fill('.gc-ask [name=url]', 'example.com')
    d.ok()
    expect('full address' in p.inner_text('.gc-ask-error'), 'a start page is a full address')
    p.fill('.gc-ask [name=url]', '')
    d.ok()
    expect(d.until(lambda: d.stored('Throw-away 1')), 'the profile is made')
    one = d.stored('Throw-away 1')
    pid = one['id']
    expect(one.get('throwAway') is True and 'startUrl' not in one and one.get('customExtensions') == ['C:\\Tools\\one', 'D:\\two.crx'], '... marked, and with what the template says')
    expect(d.until(lambda: p.locator(f'tr:has(.profile-checkbox[data-id="{pid}"]) .badge-active').count() == 1, 30000), 'it opens at once')
    row = p.locator(f'tr:has(.profile-checkbox[data-id="{pid}"])')
    expect(row.locator('.gc-chip-once').inner_text() == 'Throw-away' and 'erases the profile' in row.locator('.btn-stop-prof').get_attribute('title'), 'the row says what it is, and what Stop does')
    words = d.row_menu(pid)
    expect(words[0] == 'Keep this profile' and not any('another PC' in w or 'CLI' in w for w in words), f'its menu offers to keep it, and nothing that would leave its data behind: {words}')
    folder = next(os.path.join(base, x) for base, dirs, _f in os.walk(d.s.tmp) for x in dirs if x.startswith(pid + '_'))
    os.kill(cdp_client.read_runtime_marker(folder)['pid'], signal.SIGTERM)                # the person closes the window
    expect(d.toast('"Throw-away 1" was closed and is erased', 20000), 'when its window is closed the page says that it is gone')
    expect(not d.stored('Throw-away 1') and not os.path.exists(folder) and row.count() == 0, 'it is gone: from the list, the disk and the page')

    d.more('#btn-throw-away')
    p.select_option('.gc-ask [name=template]', index=0)
    d.ok()
    d.until(lambda: d.stored('Throw-away 1'))
    pid = d.stored('Throw-away 1')['id']
    d.until(lambda: p.locator(f'tr:has(.profile-checkbox[data-id="{pid}"]) .badge-active').count() == 1, 30000)
    d.row_menu(pid, '.btn-keep-prof')
    expect(d.toast('stays from now on') and 'throwAway' not in d.stored('Throw-away 1') and p.locator('.gc-chip-once').count() == 0, '"Keep this profile" makes it an ordinary one')
    p.click(f'.btn-stop-prof[data-id="{pid}"]')
    d.until(lambda: p.locator(f'tr:has(.profile-checkbox[data-id="{pid}"]) .badge-active').count() == 0, 30000)
    p.wait_for_timeout(1500)
    expect(bool(d.stored('Throw-away 1')), '... which is still there after it was closed')
    p.click(f'.btn-edit-prof[data-id="{pid}"]')
    expect(p.locator('#modal-throw-away').count() == 0, 'an ordinary profile with a history cannot be turned into a throw-away one by accident')
    p.keyboard.press('Escape')

    p.click('#btn-create-modal')
    p.fill('#modal-name', 'Later')
    p.check('#modal-throw-away')
    p.click('#save-modal-btn')
    expect(d.until(lambda: d.stored('Later').get('throwAway') is True), 'a new profile can be made one in its window')
    pid = d.stored('Later')['id']
    p.click(f'.btn-edit-prof[data-id="{pid}"]')
    expect(p.is_checked('#modal-throw-away'), '... which shows the mark')
    p.keyboard.press('Escape')
    d.row_menu(pid, '.btn-delete-prof')
    expect(p.locator('.gc-ask input[name=erase]').count() == 0 and 'is erased with it' in p.inner_text('.gc-ask'), 'deleting one asks nothing about its data: that goes in any case')
    d.ok()
    expect(d.until(lambda: not d.stored('Later')) and not any('was closed and is erased' in t for t in p.locator('.gc-toast span').all_inner_texts()[-1:]), 'deleted, and not said twice')


def backup(d):
    print('backup')
    p = d.page
    d.s.call('POST', '/api/profiles/update', {'upsert': [h.profile('p-once', 'Not in the backup', throwAway=True)]})
    d.until(lambda: p.locator('.profile-checkbox[data-id="p-once"]').count() == 1)
    d.more('#btn-backup-profiles')
    expect('2 templates' in p.inner_text('.gc-ask') and 'left out' in p.inner_text('.gc-ask'), 'the window says what goes along and what does not')
    with p.expect_download() as got:
        d.ok()
    with open(got.value.path(), encoding='utf-8') as f:
        kept = json.load(f)
    expect('Not in the backup' not in [x['name'] for x in kept['profiles']] and [t['name'] for t in kept['templates']] == ['Shops DE', 'One visit'], 'templates are in it, throw-away profiles are not')
    kept['profiles'][0]['throwAway'] = True
    kept['templates'].append({'name': 'From the file', 'startUrl': 'https://example.net/', 'evil': EVIL})
    kept['templates'].append({'name': 'Broken', 'startUrl': 'javascript:1'})
    d.s.call('POST', '/api/templates/delete', {'id': d.templates()[0]['id']})
    d.until(lambda: p.evaluate('window.__GHOSTCORE_STATE__.templates.length') == 1)
    path = os.path.join(tempfile.mkdtemp(prefix='gc_backup_'), 'b.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(kept, f)
    p.set_input_files('#btn-restore-profiles-file', path)
    p.check('.gc-ask input[value=merge]')
    p.click('#gc-restore-ok')
    expect(d.toast('2 templates'), 'a restore brings the missing templates back')
    expect(sorted(t['name'] for t in d.templates()) == ['From the file', 'One visit', 'Shops DE'], '... the ones that are there stay, what cannot be used stays out')
    expect(not [x['name'] for x in d.profiles() if x.get('throwAway') and x['id'] != 'p-once'], 'a file never makes a profile erase itself')
    d.more('#btn-templates')
    p.locator('.btn-tpl-delete').nth(0).click()
    expect('stay as they are' in p.inner_text('.gc-ask'), 'deleting a template asks first')
    d.ok()
    expect(d.until(lambda: len(d.templates()) == 2) and d.until(lambda: p.locator('.gc-tpl').count() == 2), '... and does it')
    p.click('#close-templates')


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--chromium', default=h.CHROMIUM)
    args = a.parse_args()
    profiles = [h.profile('p-1', 'Shop', dict(POOL[0], enabled=True), group='Shops'), h.profile('p-2', 'Other')]
    with sync_playwright() as p, h.Server(profiles=profiles, proxies=POOL, browser=True) as s:
        browser = p.chromium.launch(executable_path=args.chromium, headless=True, args=['--no-sandbox'])
        d = Page(browser, s)
        for part in (whose_address, the_form, new_profiles, out_of_a_profile, one_visit, backup):
            part(d)
        browser.close()
    print(f'\n{len(problems)} problem(s)' + ''.join('\n  - ' + x for x in problems))
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())

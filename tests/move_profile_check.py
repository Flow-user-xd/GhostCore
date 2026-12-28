"""A whole profile in one encrypted file: saved in the dashboard of one GhostCore, brought in with the dashboard of another one.  Real pages, real servers, a real Chromium.
Run: python tests/move_profile_check.py [--chromium PATH]        (needs Playwright and a Chromium)"""
import argparse
import json
import os
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
from playwright.sync_api import sync_playwright  # noqa: E402
import server_harness as h  # noqa: E402

problems = []
EVIL = '<img src=x onerror="window.__evil=1">'
PASSWORD = 'correct horse battery'


def expect(ok, text):
    print(('  ok    ' if ok else '  FAIL  ') + text)
    if not ok:
        problems.append(text)


class Page:
    def __init__(self, browser, server, host=None):
        self.s = server
        self.ctx = browser.new_context(viewport={'width': 1400, 'height': 950}, accept_downloads=True, extra_http_headers={'X-GhostCore-Token': h.TOKEN})
        self.page = p = self.ctx.new_page()
        p.on('pageerror', lambda e: problems.append('page error: ' + str(e)))
        p.on('dialog', lambda d: (problems.append('a browser message window came up: ' + d.message[:80]), d.accept()))
        p.goto(f'http://127.0.0.1:{self.s.port}/')
        p.wait_for_function('() => window.GC_HOST !== undefined && window.__GHOSTCORE_STATE__.chromeAvailable')

    def toasts(self):
        return ' | '.join(self.page.locator('.gc-toast').all_inner_texts())

    def clear(self):
        self.page.evaluate("document.querySelectorAll('.gc-toast').forEach(t => t.remove())")

    def until(self, look, ms=30000):
        for _ in range(ms // 100):
            if look():
                return True
            self.page.wait_for_timeout(100)
        return bool(look())

    def profiles(self):
        return self.s.call('GET', '/api/profiles')[1]['profiles']

    def bring(self, path, password=PASSWORD):
        p = self.page
        self.clear()
        p.click('#btn-more-menu')
        with p.expect_file_chooser() as chooser:
            p.click('#btn-move-in')
        chooser.value.set_files(path)
        p.wait_for_selector('.gc-ask input[name=password]')
        p.fill('.gc-ask input[name=password]', password)
        p.click('#gc-ask-ok')


def saving(d, folder):
    print('saving')
    p = d.page
    d.s.call('POST', '/api/profiles/cookies/import', {'id': 'p-1', 'cookies': [{'name': 'login', 'value': 'alice', 'domain': '.shop.example', 'expirationDate': 4_000_000_000},
                                                                              {'name': 'two', 'value': '2', 'domain': 'mail.example', 'expirationDate': 4_000_000_000}]})
    store = os.path.join(d.s.tmp, 'GhostCoreProfiles', 'p-1_shop_berlin___1', 'Default', 'a new kind of store')
    os.makedirs(store)
    with open(os.path.join(store, 'blob'), 'wb') as f:
        f.write(os.urandom(3_600_000))
    p.click('#btn-row-menu-p-1')
    p.click('#gc-row-menu .btn-move-prof')
    text = p.inner_text('form.gc-ask')
    expect('you stay logged in' in text and all(t in text for t in ('saved in the browser itself', 'open tabs', 'USB and Bluetooth devices')) and 'Its browser is closed' in text, 'it says what goes along and what does not')
    p.click('#gc-ask-ok')
    expect('at least 10 characters' in p.inner_text('.gc-ask-error'), 'a password is needed')
    p.fill('.gc-ask input[name=password]', PASSWORD)
    p.fill('.gc-ask input[name=again]', PASSWORD + 'x')
    p.click('#gc-ask-ok')
    expect('not the same' in p.inner_text('.gc-ask-error'), '... twice the same one')
    p.fill('.gc-ask input[name=again]', PASSWORD)
    with p.expect_download(timeout=60000) as got:
        p.click('#gc-ask-ok')
    path = os.path.join(folder, got.value.suggested_filename)
    got.value.save_as(path)
    with open(path, 'rb') as f:
        data = f.read()
    expect(path.endswith('.gcprofile') and os.path.basename(path).startswith('Shop Berlin 1 20'), f'a file with the name of the profile: {os.path.basename(path)}')
    expect(data[:8] == b'GCPROFL1' and len(data) > 3_600_000, f'the whole profile is in it ({len(data)} bytes)')
    expect(not any(secret in data for secret in (b'alice', b'shop.example', b'Shop Berlin', b'px-user', b'px-secret')), 'nothing in it can be read')
    expect(d.until(lambda: 'is saved in one file' in d.toasts()) and p.locator('#gc-work').count() == 0, 'it says so and what to do next')
    # stopped in the middle
    d.clear()
    held = []
    p.route('**/api/profiles/pack', lambda r: held.append(r))                     # (an answer that never comes)
    p.click('#btn-row-menu-p-1')
    p.click('#gc-row-menu .btn-move-prof')
    p.fill('.gc-ask input[name=password]', PASSWORD)
    p.fill('.gc-ask input[name=again]', PASSWORD)
    p.click('#gc-ask-ok')
    p.wait_for_selector('#gc-work')
    d.until(lambda: held)
    p.click('#gc-work-stop')
    expect(d.until(lambda: 'Stopped. No file was saved.' in d.toasts()) and p.locator('#gc-work').count() == 0, 'it can be stopped')
    try:
        held[0].abort()
    except Exception:
        pass                                                                       # (the page has given it up already)
    p.unroute('**/api/profiles/pack')
    return path, data


def broken_files(d, folder, data):
    print('files that are not right')
    p = d.page
    head = 12 + int.from_bytes(data[8:12], 'big')
    whole = json.loads(data[12:head])['piece'] + 16
    pieces = [data[at:at + whole] for at in range(head, len(data), whole)]
    expect(len(pieces) >= 4, f'(the file has {len(pieces)} pieces)')

    def attempt(name, content, wanted):
        path = os.path.join(folder, name + '.gcprofile')
        with open(path, 'wb') as f:
            f.write(content)
        d.bring(path)
        # what comes first is right in some of them: say yes to it
        seen = d.until(lambda: wanted in d.toasts() or p.locator('.gc-ask-check, #gc-ask-ok:has-text("Bring it in")').count() > 0)
        if wanted not in d.toasts():
            p.click('#gc-ask-ok')
        expect(seen and d.until(lambda: wanted in d.toasts()), f'{name}: {d.toasts()[:110]}')
    d.bring(os.path.join(folder, 'good.gcprofile'), 'wrong password')
    expect(d.until(lambda: 'The password is wrong' in d.toasts()), 'a wrong password')
    attempt('another file', b'{"ghostcoreBackup": 2}' * 40, 'not a profile file of GhostCore')
    attempt('changed head', data[:20] + bytes([data[20] ^ 1]) + data[21:], 'Nothing was brought in')
    attempt('cut off between two pieces', data[:head] + b''.join(pieces[:-1]), 'not copied completely')
    attempt('cut off in a piece', data[:-1000], 'not copied completely')
    attempt('two pieces swapped', data[:head] + pieces[0] + pieces[2] + pieces[1] + b''.join(pieces[3:]), 'not copied completely')
    attempt('one bit in the last piece', data[:-500] + bytes([data[-500] ^ 1]) + data[-499:], 'not copied completely')
    expect(d.profiles() == [], 'nothing was brought in')
    expect([n for n in os.listdir(os.path.join(d.s.tmp, 'GhostCoreProfiles'))] == [], 'and nothing is left on the disk')


def bringing_in(d, path):
    print('bringing in')
    p = d.page
    d.bring(path)
    p.wait_for_selector('.gc-ask input[name=extensions]')
    text = p.inner_text('form.gc-ask')
    expect('Bring in "Shop Berlin # 1"?' in text and '2 cookies' in text and '1 extension' in text and EVIL in text, 'it says what is in the file')
    expect('somebody you trust' in text and not p.evaluate('window.__evil'), 'with a warning; and text stays text')
    p.click('#gc-ask-cancel')
    expect(d.until(lambda: 'Stopped. Nothing was brought in.' in d.toasts()) and d.profiles() == [], 'no means no')
    d.bring(path)
    p.wait_for_selector('.gc-ask input[name=extensions]')
    p.click('#gc-ask-ok')
    expect(d.until(lambda: p.locator('form.gc-ask h3').count() == 1 and p.inner_text('form.gc-ask h3') == 'The profile is here'), 'it is brought in')
    text = p.inner_text('form.gc-ask')
    expect('with 2 cookies and 1 extension' in text and 'CPU threads: 8 → ' in text and 'had to change' in text, 'and it says what is different on this PC: ' + ' '.join(text.split())[60:260])
    p.click('#gc-ask-ok')
    one = d.profiles()[0]
    expect((one['id'], one['name'], one.get('group')) == ('p-1', 'Shop Berlin # 1', 'Shops') and one['proxy']['password'] == 'px-secret', 'settings and proxy login are there')
    expect('Shop Berlin # 1' in p.inner_text('.gc-table'), 'the list shows it')
    cookies = d.s.call('GET', '/api/profiles/cookies/export?id=p-1')[1]['cookies']
    expect(sorted((c['name'], c['value'], c['domain']) for c in cookies) == [('login', 'alice', '.shop.example'), ('two', '2', 'mail.example')], 'the cookies are in its browser')
    folder = os.path.join(d.s.tmp, 'GhostCoreProfiles', 'p-1_shop_berlin___1')
    expect(os.path.getsize(os.path.join(folder, 'Default', 'a new kind of store', 'blob')) == 3_600_000, 'and so is everything else')
    expect(one['customExtensions'] == [os.path.join(folder, 'moved_extensions', '1_img_src_x_onerror_window_evil_1')], 'its extension has a folder of its own')
    d.bring(path)
    p.wait_for_selector('.gc-ask input[name=extensions]')
    expect('is in your list already' in p.inner_text('form.gc-ask'), 'a second time: it says that the profile is there')
    p.uncheck('.gc-ask input[name=extensions]')
    p.click('#gc-ask-ok')
    expect(d.until(lambda: len(d.profiles()) == 2) and [x for x in d.profiles() if x['id'] != 'p-1'][0].get('customExtensions') == [], 'a second one is made, without the extension')


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--chromium', default=h.CHROMIUM)
    args = a.parse_args()
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
        extension = os.path.join(folder, 'ext')
        os.makedirs(extension)
        with open(os.path.join(extension, 'manifest.json'), 'w', encoding='utf-8') as f:
            json.dump({'manifest_version': 3, 'name': EVIL, 'version': '1'}, f)
        proxy = {'enabled': True, 'type': 'SOCKS5', 'ip': '203.0.113.9', 'port': '1080', 'username': 'px-user', 'password': 'px-secret'}
        old = h.profile('p-1', 'Shop Berlin # 1', proxy=proxy, group='Shops', customExtensions=[extension])
        old['hardware'].update(cpuCores=8, memoryGb=16)
        browser = pw.chromium.launch(executable_path=args.chromium, headless=True, args=['--no-sandbox'])
        with h.Server(profiles=[old], browser=True, env={'GHOSTCORE_HOST_LIMITS': '0'}) as s:             # (a PC of any size)
            path, data = saving(Page(browser, s), folder)
        with open(os.path.join(folder, 'good.gcprofile'), 'wb') as f:
            f.write(data)
        with h.Server(profiles=[], browser=True) as s:                                                    # (this PC: fewer threads)
            d = Page(browser, s)
            broken_files(d, folder, data)
            bringing_in(d, path)
        browser.close()
    print(f'\n{len(problems)} problem(s)' + ''.join('\n  - ' + x for x in problems))
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())

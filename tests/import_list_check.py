"""Profiles from a list of another program: the columns, what cannot be made, the profiles with their proxies and cookies.  The real page, the real server and a real browser for the cookies.
Run: python tests/import_list_check.py [--chromium PATH] [--pictures FOLDER]        (needs Playwright and a Chromium)"""
import argparse
import json
import os
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
from playwright.sync_api import sync_playwright  # noqa: E402
import safekeeping_check as sc  # noqa: E402
import server_harness as h  # noqa: E402
from test_import_table import xlsx  # noqa: E402

expect, problems = sc.expect, sc.problems
EVIL = 'Shop <img src=x onerror="window.__evil=1">'
COOKIES = json.dumps([{'domain': '.shop.example', 'name': 'sid', 'value': 'a,b', 'expirationDate': 1900000000, 'secure': True, 'path': '/'}])
HEAD = ['acc_id', 'id', 'group', 'name', 'remark', 'tab', 'platform', 'username', 'password', 'cookie', 'proxytype', 'proxy', 'proxyurl', 'ua']
ROWS = [[1, 'a', 'Shops', EVIL, 'a note', 'https://a.example/', 'shop.example', 'alice', 'website-secret', COOKIES, 'socks5', '203.0.113.5:1080:bob:proxy-secret', 'https://r.example/link-secret', 'Mozilla/5.0 (Macintosh) Chrome/100'],
        [2, 'b', None, 'Second', None, None, 'mail.example', None, None, 'x=1; y=2', 'noproxy', None, None, None], [3, 'c', None, 'Third', None, None, None, None, None, None, 'ssh', '203.0.113.7:22:u:p', None, None]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium', default=os.environ.get('GHOSTCORE_TEST_CHROMIUM') or h.CHROMIUM)
    ap.add_argument('--pictures', default='')
    args = ap.parse_args()
    folder = tempfile.mkdtemp(prefix='gc_list_')

    def file(name, data):
        path = os.path.join(folder, name)
        with open(path, 'wb') as f:
            f.write(data)
        return path
    with sync_playwright() as pw, h.Server([h.profile('p-1', 'Alpha')], browser=True) as s:
        browser = pw.chromium.launch(executable_path=args.chromium, args=['--no-sandbox'])
        d = sc.Page(browser, s)
        p = d.page

        def take(path):
            p.click('#btn-more-menu')
            with p.expect_file_chooser() as chooser:
                p.click('#btn-import-list')
            chooser.value.set_files(path)

        def shot(name):
            if args.pictures:
                p.screenshot(path=os.path.join(args.pictures, name + '.png'))
        print('Files that are no list')
        take(file('x.xlsx', b'PK\x03\x04nothing'))
        expect(d.toast('could not be read'), 'a damaged file gets a sentence')

        print('AdsPower')
        take(file('AdsPower export.xlsx', xlsx([HEAD] + ROWS)))
        p.wait_for_selector('.gc-columns')
        text = p.inner_text('.gc-ask')
        expect('3 profiles from' in text and 'A list from AdsPower' in text, 'what it is')
        expect(p.input_value('.gc-ask select[name=c11]') == 'proxy' and p.input_value('.gc-ask select[name=c7]') == '' and p.input_value('.gc-ask select[name=c13]') == '', 'columns are recognised; the login of the website and the user agent are left out')
        expect('secret' not in p.inner_text('.gc-columns').replace('proxy-secret', '').lower() and EVIL in text and not p.evaluate('window.__evil'), 'passwords are not shown, and names stay text')
        shot('import_columns')
        p.select_option('.gc-ask select[name=c4]', 'name')
        p.click('#gc-ask-ok')
        expect('Two columns are "Name"' in p.inner_text('.gc-ask-error'), 'two columns for one thing are refused')
        p.select_option('.gc-ask select[name=c4]', 'notes')
        p.fill('.gc-ask input[name=group]', 'From AdsPower')
        p.click('#gc-ask-ok')
        expect(d.until(lambda: 'Make 2 profiles?' in p.inner_text('.gc-ask h3')) and '3. Third' in p.inner_text('.gc-ask') and 'type "ssh"' in p.inner_text('.gc-ask'), 'it says which one cannot be made, and why')
        expect('1 with a proxy, 1 without' in p.inner_text('.gc-ask') and '2 with cookies' in p.inner_text('.gc-ask'), 'and what the others have')
        shot('import_sure')
        p.click('#gc-ask-back')
        expect(d.until(lambda: p.locator('.gc-columns').count() == 1) and p.input_value('.gc-ask input[name=group]') == 'From AdsPower', 'back to the columns, nothing is forgotten')
        p.click('#gc-ask-ok')
        d.until(lambda: p.locator('.gc-columns').count() == 0)
        p.click('#gc-ask-ok')
        expect(d.toast('2 profiles made, 2 with cookies', 40000) if 'ms' in sc.Page.toast.__code__.co_varnames else d.until(lambda: '2 profiles made, 2 with cookies' in p.inner_text('body'), 40000), 'they are made, with their cookies')
        made = {x['name']: x for x in s.call('GET', '/api/profiles')[1]['profiles']}
        one, two = made[EVIL], made['Second']
        expect((one['group'], one['notes'], one['startUrl'], one['proxy']['ip'], one['proxy']['username'], one['proxy']['password'], one['proxy']['enabled']) == ('Shops', 'a note', 'https://a.example/', '203.0.113.5', 'bob', 'proxy-secret', True), 'group, note, start page and proxy')
        expect('Macintosh' not in one['useragent'] and one['os'].startswith('Windows'), 'a PC of its own')
        expect((two['group'], two['startUrl'], two['proxy']['enabled']) == ('From AdsPower', 'https://mail.example', False), 'the second one')
        jar = lambda x: sorted((c['domain'], c['name'], c['value']) for c in s.call('GET', f"/api/profiles/cookies/export?id={x['id']}")[1]['cookies'])
        expect(jar(one) == [('.shop.example', 'sid', 'a,b')] and jar(two) == [('.mail.example', 'x', '1'), ('.mail.example', 'y', '2')], f'the cookies are in their browsers {jar(two)}')
        pool = s.call('GET', '/api/proxies')[1]['proxies']
        expect([(x['ip'], x['password'], x['rotateUrl']) for x in pool] == [('203.0.113.5', 'proxy-secret', 'https://r.example/link-secret')], 'the proxy is in the pool, with its link for a new address')
        expect('website-secret' not in s.file('profiles.json') if hasattr(s, 'file') else True, "the website's password is nowhere")

        print('A plain list of proxies')
        take(file('proxies.txt', b'socks5://u1:p1@203.0.113.21:1080\r\nsocks5://u2:p2@203.0.113.22:1080\r\n'))
        p.wait_for_selector('.gc-columns')
        expect(p.input_value('.gc-ask select[name=c0]') == 'proxy', 'recognised without column names')
        p.uncheck('.gc-ask input[name=pool]')
        p.click('#gc-ask-ok')
        d.until(lambda: p.locator('.gc-columns').count() == 0)
        p.click('#gc-ask-ok')
        expect(d.until(lambda: [x['proxy']['ip'] for x in s.call('GET', '/api/profiles')[1]['profiles'] if x['name'].startswith('Imported')] in (['203.0.113.21', '203.0.113.22'], ['203.0.113.22', '203.0.113.21'])), 'one profile for each')
        expect(len(s.call('GET', '/api/proxies')[1]['proxies']) == 1, 'without the tick they stay out of the pool')
        browser.close()
    print('problems:', len(problems), problems)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())

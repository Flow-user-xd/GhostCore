"""The cookie window: websites with their number of cookies, exporting and deleting some of them, and the three ways to import.  The real page, the real server and a real browser for the profile.
Run: python tests/cookies_check.py [--chromium PATH] [--pictures FOLDER]        (needs Playwright and a Chromium)"""
import argparse
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
from playwright.sync_api import sync_playwright  # noqa: E402
import safekeeping_check as sc  # noqa: E402
import server_harness as h  # noqa: E402

expect, problems = sc.expect, sc.problems


def cookie(name, domain, value='1', **more):
    return dict({'name': name, 'domain': domain, 'value': value, 'path': '/', 'secure': True, 'expirationDate': 1900000000}, **more)


START = [cookie(f'c{n}', '.shop.example') for n in range(12)] + [cookie('sid', 'www.mail.example'), cookie('a', '.ads.example'), cookie('b', '.ads.example')] + [cookie('x', f'site-{n}.example') for n in range(14)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium', default=os.environ.get('GHOSTCORE_TEST_CHROMIUM') or h.CHROMIUM)
    ap.add_argument('--pictures', default='')
    args = ap.parse_args()
    with sync_playwright() as pw, h.Server([h.profile('p-1', 'Shop <b>Berlin</b>'), h.profile('p-2', 'New one')], browser=True) as s:
        browser = pw.chromium.launch(executable_path=args.chromium, args=['--no-sandbox'])
        d = sc.Page(browser, s)
        p = d.page

        def open_for(pid):
            p.click(f'.btn-row-menu[data-id="{pid}"], [data-menu-toggle="{pid}"]') if p.locator(f'.btn-row-menu[data-id="{pid}"], [data-menu-toggle="{pid}"]').count() else p.locator('.btn-row-menu').nth(int(pid[-1]) - 1).click()
            p.click(f'.btn-cookies-prof[data-id="{pid}"]')

        def have():
            return sorted((c['domain'], c['name'], c['value']) for c in s.call('GET', '/api/profiles/cookies/export?id=p-1')[1]['cookies'])

        def shot(name):
            if args.pictures:
                p.screenshot(path=os.path.join(args.pictures, name + '.png'))
        print('A profile that was never used')
        open_for('p-2')
        expect(d.until(lambda: p.inner_text('#cookie-count') == 'No cookies yet') and p.is_disabled('#btn-export-cookies') and p.is_disabled('#btn-clear-cookies'), 'nothing to export or delete')
        p.click('#close-cookie-modal')

        print('Websites')
        s.call('POST', '/api/profiles/cookies/import', {'id': 'p-1', 'cookies': START})
        open_for('p-1')
        expect(d.until(lambda: p.inner_text('#cookie-count') == '29 cookies of 17 websites'), f"how many there are: {p.inner_text('#cookie-count')}")
        expect('Shop <b>Berlin</b>' in p.inner_text('.gc-cookies h3'), "the profile's name stays text")
        expect('12' in p.inner_text('#cookie-sites label:has-text("shop.example")'), 'and how many each website has')
        shot('cookies')
        p.fill('#cookie-site-search', 'mail')
        expect(p.locator('#cookie-sites label').count() == 1, 'the search')
        p.check('#cookie-sites input[value="mail.example"]')
        p.fill('#cookie-site-search', '')
        expect(p.inner_text('#btn-export-cookies') == 'Export mail.example' and p.is_checked('#cookie-sites input[value="mail.example"]'), 'a tick stays when the search changes, and the button says what it does')
        with p.expect_download() as got:
            p.click('#btn-export-cookies')
        with open(got.value.path(), encoding='utf-8') as f:
            cookies = json.load(f)
        expect([c['domain'] for c in cookies] == ['www.mail.example'] and 'mail.example' in got.value.suggested_filename, f'only that website is in the file {got.value.suggested_filename}')
        p.uncheck('#cookie-sites input[value="mail.example"]')
        p.check('#cookie-sites input[value="ads.example"]')
        p.check('#cookie-sites input[value="site-3.example"]')
        expect(p.inner_text('#btn-clear-cookies') == 'Delete 2 websites…', 'two are ticked')
        p.click('#btn-clear-cookies')
        expect('ads.example' in p.inner_text('.gc-ask') and 'site-3.example' in p.inner_text('.gc-ask'), 'the question names them')
        p.click('#gc-ask-ok')
        expect(d.until(lambda: p.inner_text('#cookie-count') == '26 cookies of 15 websites') and '3 cookies deleted' in p.inner_text('#cookie-modal-msg') and p.inner_text('#btn-clear-cookies') == 'Delete all…', 'they are gone, the others stay')
        expect(len(have()) == 26, 'in the browser too')

        print('Importing')
        new = json.dumps([cookie('c1', '.shop.example', 'new'), cookie('login', 'shop.example', 'new')])
        p.fill('#cookie-import-area', new)
        p.click('#btn-import-cookies')
        expect(d.until(lambda: 'Imported 2 cookies' in p.inner_text('#cookie-modal-msg')) and p.inner_text('#cookie-count') == '27 cookies of 15 websites', 'added to what is there')
        p.fill('#cookie-import-area', new)
        p.check('input[name="cookie-mode"][value="sites"]')
        p.click('#btn-import-cookies')
        expect(d.until(lambda: '11 older cookies removed' in p.inner_text('#cookie-modal-msg')) and p.inner_text('#cookie-count') == '16 cookies of 15 websites', 'only the cookies of that website are replaced')
        expect([c for c in have() if 'shop' in c[0]] == [('.shop.example', 'c1', 'new'), ('shop.example', 'login', 'new')], 'what is in the browser now')
        p.fill('#cookie-import-area', new)
        p.check('input[name="cookie-mode"][value="all"]')
        p.click('#btn-import-cookies')
        expect('16 cookies of 15 websites' in p.inner_text('.gc-ask'), 'replacing everything asks first')
        p.click('#gc-ask-cancel')
        d.page.wait_for_timeout(300)
        expect(len(have()) == 16 and p.input_value('#cookie-import-area') == new, 'a no changes nothing')
        p.click('#btn-import-cookies')
        p.click('#gc-ask-ok')
        expect(d.until(lambda: p.inner_text('#cookie-count') == '2 cookies of 1 website'), 'a yes leaves only the new ones')
        shot('cookies_after')
        p.click('#btn-clear-cookies')
        p.click('#gc-ask-ok')
        expect(d.until(lambda: p.inner_text('#cookie-count') == 'No cookies yet') and have() == [], 'deleting all')
        browser.close()
    print('problems:', len(problems), problems)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())

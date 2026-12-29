"""Profiles with a password in the dashboard: setting one, opening with it, several at once, another one, none any more.  The real page, the real server and real browsers.
Run: python tests/profile_password_check.py [--chromium PATH] [--pictures FOLDER]        (needs Playwright and a Chromium)"""
import argparse
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
from playwright.sync_api import sync_playwright  # noqa: E402
import safekeeping_check as sc  # noqa: E402
import server_harness as h  # noqa: E402

expect, problems = sc.expect, sc.problems
PASSWORD, OTHER = 'correct horse battery', 'another one 123'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium', default=h.CHROMIUM)
    ap.add_argument('--pictures', default='')
    args = ap.parse_args()
    with sync_playwright() as pw, h.Server([h.profile('p-1', 'Shop'), h.profile('p-2', 'Mail'), h.profile('p-3', 'Free')], [], browser=True) as s:
        browser = pw.chromium.launch(executable_path=args.chromium, args=['--no-sandbox'])
        d = sc.Page(browser, s)
        p = d.page
        row = lambda name: p.locator('tr', has=p.locator(f'td:has-text("{name}")')).first
        status = lambda name: row(name).locator('.badge-active, .badge-stopped, .badge-starting, .badge-failed').first.text_content().strip()

        def window(name):
            row(name).locator('.btn-row-menu').click()
            p.click('.btn-password-prof')
            p.wait_for_selector('.gc-ask input[name=new]')

        def give(name, password):
            window(name)
            p.fill('.gc-ask input[name=new]', password)
            p.fill('.gc-ask input[name=again]', password)
            p.click('#gc-ask-ok')
            expect(d.until(lambda: row(name).locator('.gc-chip-lock').count() == 1), f'{name} shows that it has a password')
        print('Setting one')
        window('Shop')
        text = p.inner_text('.gc-ask')
        expect('Forgotten means lost' in text and 'encrypted whenever it is closed' in text, 'the window says what it does, and what it costs')
        if args.pictures:
            p.screenshot(path=os.path.join(args.pictures, 'profile_password.png'))
        p.fill('.gc-ask input[name=new]', 'short')
        p.click('#gc-ask-ok')
        expect('at least 8' in p.inner_text('.gc-ask'), 'a short one is refused')
        p.fill('.gc-ask input[name=new]', PASSWORD)
        p.fill('.gc-ask input[name=again]', PASSWORD + 'x')
        p.click('#gc-ask-ok')
        expect('not the same' in p.inner_text('.gc-ask'), 'and two different ones')
        p.click('#gc-ask-cancel')
        expect(row('Shop').locator('.gc-chip-lock').count() == 0, 'Cancel sets none')
        give('Shop', PASSWORD)
        expect(d.until(lambda: status('Shop') == 'Stopped'), 'it is encrypted at once')

        print('Opening it')
        row('Shop').locator('.btn-launch-prof').click()
        p.wait_for_selector('.gc-ask input[name=entered]')
        expect('Password of "Shop"' in p.inner_text('.gc-ask'), 'it asks for the password')
        p.click('#gc-ask-cancel')
        expect(status('Shop') == 'Stopped' and p.locator('.gc-note-row').count() == 0, 'a no leaves it closed, and is no error')
        row('Shop').locator('.btn-launch-prof').click()
        p.fill('.gc-ask input[name=entered]', 'wrong one')
        p.keyboard.press('Enter')
        expect(d.until(lambda: 'That is not the password' in p.inner_text('.gc-ask')), 'a wrong one is said, and asked again')
        p.fill('.gc-ask input[name=entered]', PASSWORD)
        p.keyboard.press('Enter')
        expect(d.until(lambda: status('Shop') == 'Running', 30000), 'the right one opens it')
        row('Shop').locator('.btn-stop-prof').click()
        expect(d.until(lambda: status('Shop') == 'Stopped', 20000), 'closed again')
        p.wait_for_timeout(1500)

        print('Several at once')
        give('Mail', PASSWORD)
        d.until(lambda: status('Mail') == 'Stopped')
        for name in ('Shop', 'Mail', 'Free'):
            row(name).locator('.profile-checkbox').check()
        p.click('#bulk-run-btn')
        p.wait_for_selector('.gc-ask input[name=entered]')
        p.fill('.gc-ask input[name=entered]', PASSWORD)
        p.click('#gc-ask-ok')
        expect(d.until(lambda: all(status(n) == 'Running' for n in ('Shop', 'Mail', 'Free')), 60000) and p.locator('.gc-ask').count() == 0, 'the same password is asked for once')
        s.call('POST', '/api/profiles/stop', {'id': 'p-1'})
        s.call('POST', '/api/profiles/stop', {'id': 'p-2'})
        d.until(lambda: status('Shop') == 'Stopped' and status('Mail') == 'Stopped', 20000)

        print('Another one, and none')
        window('Shop')
        p.fill('.gc-ask input[name=old]', 'wrong one')
        p.fill('.gc-ask input[name=new]', OTHER)
        p.fill('.gc-ask input[name=again]', OTHER)
        p.click('#gc-ask-ok')
        expect(d.until(lambda: 'That is not the password' in p.inner_text('.gc-ask')), 'the old one is needed')
        p.fill('.gc-ask input[name=old]', PASSWORD)
        p.fill('.gc-ask input[name=new]', OTHER)
        p.fill('.gc-ask input[name=again]', OTHER)
        p.click('#gc-ask-ok')
        expect(d.toast('has another password now'), 'changed')
        window('Shop')
        p.fill('.gc-ask input[name=old]', OTHER)
        p.click('#gc-ask-remove')
        expect(d.toast('has no password any more') and d.until(lambda: row('Shop').locator('.gc-chip-lock').count() == 0), 'removed')
        row('Shop').locator('.btn-launch-prof').click()
        expect(d.until(lambda: status('Shop') == 'Running', 30000) and p.locator('.gc-ask').count() == 0, 'and it opens without a question')
        browser.close()
    print('problems:', len(problems), problems)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())

"""The window "Check this profile" and the report: the real page and the real server; what the check finds is decided by the test.
Run: python tests/check_window_check.py [--chromium PATH]        (needs Playwright and a Chromium)"""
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
RESULT = {'ok': False, 'passed': 25, 'failed': 1, 'choices': ['There is no proxy, ' + EVIL], 'left_out': ['Your own extensions were left out.'],
          'groups': [{'key': 'browser', 'title': 'Browser and system', 'about': 'the version', 'passed': 20, 'failed': 0, 'good': ['user agent is Chrome', 'platform ' + EVIL], 'bad': [], 'notes': [{'text': 'measured', 'detail': '7 ms'}]},
                     {'key': 'traces', 'title': 'No trace of GhostCore', 'about': 'nothing tells', 'passed': 5, 'failed': 1, 'good': ['x'], 'notes': [],
                      'bad': [{'text': 'window holds the same names', 'detail': 'added: ' + EVIL, 'advice': 'This is not one of your settings.'}]}]}


def expect(ok, text):
    print(('  ok    ' if ok else '  FAIL  ') + text)
    if not ok:
        problems.append(text)


class Page:
    def __init__(self, browser, server):
        self.s, self.sent, self.check, self.refuse = server, [], {'state': 'none'}, ''
        self.ctx = browser.new_context(viewport={'width': 1400, 'height': 950}, accept_downloads=True, extra_http_headers={'X-GhostCore-Token': h.TOKEN})
        self.page = p = self.ctx.new_page()
        p.on('pageerror', lambda e: problems.append('page error: ' + str(e)))
        p.on('dialog', lambda d: (problems.append('a browser message window came up: ' + d.message[:80]), d.accept()))

        def check(route):
            if route.request.method == 'POST':
                self.sent.append(('check', json.loads(route.request.post_data)))
                if self.refuse:
                    return route.fulfill(status=409, json={'success': False, 'error': self.refuse})
                self.now('running', self.sent[-1][1]['id'], steps=["This PC's own browser opens the test page"])
            return route.fulfill(json=self.check)

        def stop(route):
            self.sent.append(('stop', None))
            self.check['state'] = 'stopped'
            route.fulfill(json={'success': True})
        p.route('**/api/profiles/check', check)
        p.route('**/api/profiles/check/stop', stop)
        self.open()

    def now(self, state, profile_id, **more):
        name = {'p-1': 'Shop Berlin', 'p-2': 'Direct'}[profile_id]
        self.check = dict({'state': state, 'id': profile_id, 'name': name, 'at': int(time.time()), 'steps': [], 'error': '', 'seconds': 12}, **more)

    def open(self):
        self.page.goto(f'http://127.0.0.1:{self.s.port}/')
        self.page.wait_for_selector('.btn-row-menu')

    def menu(self, profile_id):
        self.page.click(f'#btn-row-menu-{profile_id}')
        self.page.click('#gc-row-menu .btn-check-prof')
        self.page.wait_for_selector('#gc-check')
        self.page.wait_for_timeout(150)

    def text(self, selector='#gc-check'):
        return self.page.inner_text(selector) if self.page.query_selector(selector) else ''

    def until(self, selector, part, ms=4000):
        for _ in range(ms // 100):
            if part in self.text(selector):
                return True
            self.page.wait_for_timeout(100)
        return False


def before_the_check(d):
    print('the window before a check')
    p = d.page
    d.menu('p-1')
    expect('Check: Shop Berlin' in d.text() and 'leave them alone' in d.text() and 'cookies, logins and tabs are not touched' in d.text(), 'it says what will happen')
    expect('Your proxy is only asked where it comes out' in d.text(), '... also to the proxy')
    expect(p.get_attribute('#gc-check', 'role') == 'dialog', 'it is a dialog for a screen reader')
    p.keyboard.press('Escape')
    expect(not p.query_selector('#gc-check') and not d.sent, 'Escape closes it, and nothing was started')
    d.menu('p-2')
    expect('all test pages come from this PC' in d.text() and 'Your proxy' not in d.text(), 'a profile without a proxy: no word about one')
    p.click('#close-check')
    p.click('#btn-row-menu-p-1')
    p.click('#gc-row-menu .btn-sandbox-prof')
    p.click('#gc-popup .btn-check-prof')
    p.wait_for_selector('#btn-check-start')
    expect('Summary' not in d.text('#gc-popup'), 'the summary leads to the check')
    p.click('#close-check')


def a_check(d):
    print('a check')
    p = d.page
    d.menu('p-1')
    p.click('#btn-check-start')
    expect(d.until('#gc-check', "own browser opens the test page"), 'it says what happens now')
    expect(d.sent == [('check', {'id': 'p-1'})], 'the server was asked to check this profile')
    d.check['steps'].append('The profile opens it, in an empty folder of its own')
    expect(d.until('#gc-check', 'The profile opens it'), 'the next step appears by itself')
    expect(p.locator('.gc-check-steps li.done').count() == 1 and p.locator('.gc-check-steps li.now').count() == 1, 'one step is done, one goes on')
    p.click('#btn-check-stop')
    expect(d.until('#gc-check', 'The check was stopped.'), 'it can be stopped')
    expect(d.sent[-1][0] == 'stop' and p.inner_text('#btn-check-start') == 'Try again', '... and started again')
    p.click('#btn-check-start')
    d.now('done', 'p-1', result=RESULT)
    expect(d.until('#gc-check', '1 of 26 checks failed.'), 'the result comes by itself')
    groups = p.locator('.gc-check-group')
    expect(groups.nth(0).get_attribute('open') is not None and 'No trace of GhostCore' in groups.nth(0).inner_text(), 'what is wrong stands first and is open')
    expect(groups.nth(1).get_attribute('open') is None and '20 checks' in groups.nth(1).inner_text(), 'what is fine is one line')
    expect('Not true: window holds the same names' in d.text() and 'not one of your settings' in d.text(), 'it says what is wrong and what to do')
    expect('Chosen by you' in d.text() and 'Not part of this check' in d.text(), 'choices and what was left out')
    groups.nth(1).locator('summary').click()
    expect('user agent is Chrome' in groups.nth(1).inner_text() and 'measured: 7 ms' in groups.nth(1).inner_text(), 'a click shows the single checks')
    expect(EVIL in d.text() and not p.evaluate('window.__evil') and not p.locator('#gc-check img').count(), 'text from a page stays text')
    p.click('#close-check')
    d.menu('p-1')
    expect('1 of 26 checks failed.' in d.text(), 'the last result is there when the window is opened again')
    p.click('#close-check')
    d.menu('p-2')
    expect('Start the check' in d.text(), '... but not in the window of another profile')
    p.click('#close-check')


def in_the_background(d):
    print('a check while the window is closed')
    p = d.page
    d.menu('p-1')
    p.click('#btn-check-start')
    d.until('#gc-check', 'opens the test page')
    p.click('#close-check')
    d.menu('p-2')
    expect('"Shop Berlin" is being checked right now' in d.text() and not p.query_selector('#btn-check-start'), 'another profile has to wait, and says why')
    d.now('done', 'p-1', result=dict(RESULT, ok=True, failed=0, passed=26))
    expect(d.until('#gc-toasts', 'The check of "Shop Berlin" is finished. All 26 checks passed.'), 'a message says how it went')
    expect(d.until('#gc-check', 'Start the check'), '... and now it is the turn of the other one')
    d.refuse = 'Another profile is being checked right now.'
    p.click('#btn-check-start')
    expect(d.until('#gc-toasts', 'Another profile is being checked right now.'), 'a refusal of the server is shown')
    d.refuse = ''
    p.click('#close-check')
    d.now('running', 'p-1', steps=['Your proxy is asked where it comes out'])
    d.open()
    d.now('failed', 'p-1', error='The window of the check was closed before it was finished.')
    expect(d.until('#gc-toasts', 'was not finished. The window of the check was closed'), 'the page was loaded again in the middle: the message comes all the same')
    d.menu('p-1')
    expect('The window of the check was closed' in d.text() and 'Copy a report' in d.text() and p.inner_text('#btn-check-start') == 'Try again', 'a failure says why and offers a report')
    p.click('#btn-check-start')
    d.until('#gc-check', 'opens the test page')
    d.check = {'state': 'none'}
    expect(d.until('#gc-check', 'GhostCore was started again in the meantime'), 'GhostCore was started again in the middle: it does not wait for ever')
    p.click('#close-check')


def the_report(d):
    print('the report')
    p = d.page
    d.ctx.grant_permissions(['clipboard-write'])
    p.click('[data-nav=settings]')
    p.wait_for_selector('#btn-report')
    p.click('#btn-report')
    p.wait_for_selector('#gc-report')
    text = p.input_value('#gc-report')
    expect(text.startswith('GhostCore report, ') and 'Kill switch: ' in text and '2, 1 with a proxy' in text, 'the text is shown first')
    expect(not [x for x in ('Shop Berlin', '203.0.113.5', 'seller-login', 'seller-pass', h.TOKEN) if x in text], 'no name, address, login or code in it')
    p.click('#gc-ask-copy')
    expect(d.until('#gc-toasts', 'The report was copied.'), 'it is copied')
    p.evaluate("() => { const t = document.createElement('textarea'); t.id = 'paste-here'; document.body.append(t); t.focus(); }")
    p.keyboard.press('Control+V')
    p.wait_for_timeout(200)
    expect(p.input_value('#paste-here').strip() == text.strip(), '... as it was shown')
    p.evaluate("document.getElementById('paste-here').remove()")
    p.click('#btn-report')
    p.wait_for_selector('#gc-report')
    with p.expect_download() as got:
        p.click('#gc-ask-save')
    with open(got.value.path(), encoding='utf-8') as f:
        expect(f.read().startswith('GhostCore report, ') and got.value.suggested_filename.endswith('.txt'), 'or saved as a file')
    p.evaluate("() => { navigator.clipboard.writeText = () => Promise.reject(new Error('no')); }")
    p.click('#btn-report')
    p.wait_for_selector('#gc-report')
    with p.expect_download():
        p.click('#gc-ask-copy')
    expect(d.until('#gc-toasts', 'did not allow copying'), 'where copying is forbidden it becomes a file')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium', default=h.CHROMIUM)
    args = ap.parse_args()
    proxy = {'enabled': True, 'type': 'SOCKS5', 'ip': '203.0.113.5', 'port': '1080', 'username': 'seller-login', 'password': 'seller-pass'}
    with h.Server([h.profile('p-1', 'Shop Berlin', proxy), h.profile('p-2', 'Direct')], [], env={'GHOSTCORE_CHROMIUM_PATH': args.chromium}) as s, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=args.chromium, headless=True, args=['--no-sandbox'])
        for part in (before_the_check, a_check, in_the_background, the_report):
            part(Page(browser, s))
        browser.close()
    print('problems:', len(problems), *problems, sep='\n  ' if problems else ' ')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())

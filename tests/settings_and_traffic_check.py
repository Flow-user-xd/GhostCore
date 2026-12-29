"""The Settings page with the kill switch, the notice about a newer engine, the traffic numbers, the warnings about addresses and the switches in the editor: the real page
and the real server.
Run: python tests/settings_and_traffic_check.py [--chromium PATH]        (needs Playwright and a Chromium)"""
import argparse
import json
import os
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


def proxied(last, user):
    return {'enabled': True, 'type': 'SOCKS5', 'ip': '203.0.113.%d' % last, 'port': '1080', 'username': user, 'password': 'pw'}


class Page:
    """The dashboard.  What runs, what was counted and which engine is new is decided by the test; settings and profiles are the server's."""

    def __init__(self, browser, server):
        now = int(time.time())
        self.s, self.sent = server, []
        self.active = {'activePids': {}, 'launching': [], 'errors': {}, 'warnings': {}, 'notes': {}}
        self.news = {'installed': '158.0.8127.88', 'ours': True, 'newer': False, 'newest': None, 'later': False, 'tested': True, 'testedMajor': 158, 'safe': None, 'lookedAt': 0, 'from': '', 'allowed': True}
        self.activity = {'traffic': {'profiles': {}, 'proxies': {}, 'all': {'month': [0, 0], 'total': [0, 0], 'since': 0}}, 'exits': {}}
        self.engine = {'status': 'idle'}
        self.shield = {'available': True, 'why': '', 'on': False, 'there': False, 'wanted': False, 'offFor': [], 'busy': '', 'error': '', 'tested': None}
        self.now = now
        self.ctx = browser.new_context(viewport={'width': 1500, 'height': 1000})
        self.page = p = self.ctx.new_page()
        p.on('pageerror', lambda e: problems.append('page error: ' + str(e)))
        p.on('dialog', lambda d: (problems.append('a browser message window came up: ' + d.message[:80]), d.accept()))
        base = '**/api/'

        def body(route):
            return json.loads(route.request.post_data or '{}')

        def note(name, answer):
            def handle(route):
                self.sent.append((name, body(route)))
                route.fulfill(json=answer(body(route)))
            return handle

        def launch(route):
            self.sent.append(('launch', body(route)))
            self.active['errors'] = {}
            self.active['launching'] = [body(route)['id']]
            route.fulfill(json={'success': True})

        def later(b):
            self.news['later'] = True
            return self.news

        def reset(b):
            self.activity['traffic'] = {'profiles': {}, 'proxies': {}, 'all': {'month': [0, 0], 'total': [0, 0], 'since': 0}} if b.get('all') or b.get('proxies') else self.activity['traffic']
            if b.get('exits'):
                self.activity['exits'] = {}
            return self.activity

        def install(b):
            self.engine.update(status='downloading', percent=40)
            return {'success': True}

        def profiles(route):
            data = route.fetch().json()
            data.update(chromeAvailable=True, chromePath='x')
            route.fulfill(json=data)
        p.route(base + 'profiles', profiles)
        p.route(base + 'profiles/active', lambda r: r.fulfill(json=dict(r.fetch().json(), engineLook=self.news['lookedAt'], **self.active)))
        p.route(base + 'profiles/launch', launch)
        p.route(base + 'profiles/stop', note('stop', lambda b: (self.active['activePids'].pop(b['id'], None), {'success': True})[1]))
        p.route(base + 'activity', lambda r: r.fulfill(json=self.activity))
        p.route(base + 'activity/reset', note('reset', reset))
        p.route(base + 'system/engine-news', lambda r: r.fulfill(json=self.news))
        p.route(base + 'system/engine-later', note('later', later))
        p.route(base + 'system/engine-look', note('look', lambda b: (self.news.update(lookedAt=self.now), self.news)[1]))
        p.route(base + 'system/install-chromium', note('install', install))

        def shield(route):
            if route.request.method == 'POST':
                self.sent.append(('kill switch', body(route)))
                self.shield.update(busy='testing' if route.request.url.endswith('/test') else 'asking', error='')
            route.fulfill(json=self.shield)
        p.route(base + 'system/kill-switch', shield)
        p.route(base + 'system/kill-switch/test', shield)
        p.route(base + 'system/chromium-status', lambda r: r.fulfill(json={'installState': self.engine, 'chromeAvailable': True, 'chromePath': 'x'}))
        p.route(base + 'system/chromium-versions*', lambda r: r.fulfill(json={'versions': [], 'availableSeries': [], 'chromeAvailable': True, 'chromePath': 'x', 'installState': self.engine}))
        self.open()

    def open(self):
        self.page.goto(f'http://127.0.0.1:{self.s.port}/?gc_token={h.TOKEN}')
        self.page.wait_for_selector('.btn-edit-prof')
        self.page.wait_for_function('() => window.GC_HOST !== undefined && window.__GHOSTCORE_STATE__.revision > 0')

    def runs(self, **news):
        self.active.update(news)
        self.page.wait_for_timeout(2300)

    def text(self, selector):
        return self.page.locator(selector).first.inner_text() if self.page.locator(selector).count() else ''

    def stored(self, pid):
        return next(p for p in self.s.call('GET', '/api/profiles')[1]['profiles'] if p['id'] == pid)

    def toasts(self):
        return self.page.locator('.gc-toast').all_inner_texts()


def engine(d):
    p = d.page
    expect(p.locator('#gc-engine-news').count() == 0, 'no notice while there is no newer engine')
    d.news.update(newer=True, newest={'version': '158.0.8127.107', 'tag': '158.0.8127.107-1.1', 'major': '158'}, lookedAt=d.now)
    d.runs()
    expect('158.0.8127.107' in d.text('#gc-engine-news') and '158.0.8127.88' in d.text('#gc-engine-news'), 'the notice comes by itself once the server has looked, with both versions')
    expect('not tested' not in d.text('#gc-engine-news'), 'a tested series comes without a warning')
    p.click('#btn-engine-later')
    p.wait_for_timeout(400)
    expect(p.locator('#gc-engine-news').count() == 0 and ('later', {'version': '158.0.8127.107'}) in d.sent, '"Later" hides it and the server remembers that')
    expect(p.locator('.gc-new-dot').count() == 1, 'the engine box still says "new"')
    d.news.update(later=False, tested=False, newest={'version': '159.0.1.1', 'tag': '159.0.1.1-1.1', 'major': '159'}, safe=d.news['newest'], lookedAt=d.now + 1)
    d.runs(activePids={'p-1': 'Port 9222'})
    buttons = p.locator('.btn-engine-update').all_inner_texts()
    expect('not tested with series 159' in d.text('#gc-engine-news') and buttons == ['Update to 158.0.8127.107', 'Try 159.0.1.1'], 'an untested series is named, and the newest tested engine is offered first')
    d.news.update(safe=None, lookedAt=d.now + 2)
    d.runs()
    expect(p.locator('.btn-engine-update').all_inner_texts() == ['Try 159.0.1.1'], 'with the newest tested engine in use only "Try" is left')
    p.click('.btn-engine-update')
    p.wait_for_selector('.gc-ask')
    expect('closed first' in d.text('.gc-ask'), 'with an open profile it asks first')
    p.click('#gc-ask-cancel')
    expect(not any(n == 'install' for n, _b in d.sent), '"Not now" changes nothing')
    p.click('.btn-engine-update')
    p.click('#gc-ask-ok')
    p.wait_for_selector('text=Downloading')
    names = [n for n, _b in d.sent]
    expect('stop' in names and names.index('stop') < names.index('install'), 'the open profile is closed before the installation starts')
    expect(('install', {'version': '159.0.1.1-1.1'}) in d.sent, 'exactly the announced release is installed')
    expect(p.locator('#gc-engine-news').count() == 0, 'no notice while it is being installed')
    d.news.update(newer=False, installed='159.0.1.1')
    d.engine.update(status='ready', percent=100, version='159.0.1.1')
    p.wait_for_function("() => Array.from(document.querySelectorAll('.gc-toast')).some(t => t.textContent.includes('is installed'))", timeout=8000)
    p.wait_for_timeout(3200)
    expect(p.locator('#gc-engine-news').count() == 0 and p.locator('.gc-new-dot').count() == 0 and not p.evaluate('window.__GHOSTCORE_STATE__.chromiumInstallerOpen'), 'afterwards the notice is gone and the window closes')


def settings(d):
    p = d.page
    p.click('[data-nav=settings]')
    p.wait_for_function("() => document.querySelector('#set-engineCheck') && !document.querySelector('#set-engineCheck').disabled")
    state = lambda: {n: p.locator('#set-' + n).is_checked() for n in ('engineCheck', 'warnExitChange', 'askCountryChange', 'warnSharedExit')}
    expect(state() == {'engineCheck': True, 'warnExitChange': True, 'askCountryChange': False, 'warnSharedExit': True}, 'the switches show what is stored')
    p.click('#set-askCountryChange')
    p.click('text=Tell me when two profiles come out at the same address')
    p.wait_for_timeout(500)
    stored = d.s.call('GET', '/api/settings')[1]['settings']
    expect((stored['askCountryChange'], stored['warnSharedExit'], stored['engineCheck']) == (True, False, True), 'a click is stored at once, the others stay')
    p.route('**/api/settings', lambda r: r.fulfill(status=503, json={'success': False, 'error': 'settings.json is in use'}) if r.request.method == 'POST' else r.fallback())
    p.click('#set-engineCheck')
    p.wait_for_timeout(500)
    expect(p.locator('#set-engineCheck').is_checked() and any('in use' in t for t in d.toasts()), 'a change that cannot be stored jumps back and says why')
    p.unroute('**/api/settings')
    d.open()
    p.click('[data-nav=settings]')
    p.wait_for_timeout(600)
    expect(state() == {'engineCheck': True, 'warnExitChange': True, 'askCountryChange': True, 'warnSharedExit': False}, 'after a reload they are the same')
    d.news.update(lookedAt=0)
    p.click('#btn-engine-look')
    p.wait_for_timeout(400)
    expect(('look', {}) in d.sent and 'Last look' in d.text('#gc-engine-look'), '"Look now" asks and says when')
    p.click('[data-nav=profiles]')


def traffic(d):
    p = d.page
    one = lambda down, up, more=0: {'month': [down, up], 'total': [down + more, up], 'since': d.now - 86400}
    expect(d.text('[data-traffic=profiles][data-of=p-1]') == '', 'nothing counted, nothing shown')
    d.activity['traffic'] = {'profiles': {'p-1': one(1200000000, 34000000, 10 ** 9)}, 'proxies': {'px-1': one(1200000000, 48000000, 10 ** 9)}, 'all': one(1200000000, 48000000, 10 ** 9)}
    d.activity['exits'] = {'p-1': {'ip': '203.0.113.77', 'countryCode': 'DE', 'country': 'Germany', 'city': 'Berlin', 'at': d.now}}
    d.open()
    p.wait_for_function("() => document.querySelector('[data-traffic=profiles][data-of=\"p-1\"]').textContent")
    expect(d.text('[data-traffic=profiles][data-of=p-1]') == '1.23 GB this month', 'the profile shows its traffic of this month')
    expect(p.locator('[data-traffic=profiles][data-of=p-3]').count() == 0, 'a profile without a proxy shows none')
    p.wait_for_timeout(2500)                              # (the first look at the server may still draw the page once)
    p.evaluate("() => { document.querySelector('[data-traffic=profiles][data-of=\"p-1\"]').mark = 1; document.querySelector('.btn-edit-prof').mark = 1; }")
    d.activity['traffic']['profiles']['p-1'] = one(1300000000, 34000000)
    p.wait_for_function("() => document.querySelector('[data-traffic=profiles][data-of=\"p-1\"]').textContent.startsWith('1.33')", timeout=14000)
    expect(p.evaluate("() => document.querySelector('[data-traffic=profiles][data-of=\"p-1\"]').mark === 1 && document.querySelector('.btn-edit-prof').mark === 1"), 'new numbers replace only their own text, the page is not redrawn')
    p.locator('.btn-row-menu').first.click()
    p.click('.btn-sandbox-prof')
    summary = d.text('.gc-summary')
    expect('203.0.113.77 (Berlin, Germany)' in summary and '1.33 GB this month' in summary and 'kept between starts' in summary, 'the summary shows address, traffic and cache')
    p.click('#close-sandbox')
    p.click('[data-nav=proxies]')
    expect('1.25 GB this month' in d.text('tr:has(.btn-del-px-row)') and '2.25 GB since' in d.text('tr:has(.btn-del-px-row)'), 'the proxy shows this month and everything')
    p.click('.btn-reset-traffic')
    p.wait_for_selector('.gc-ask')
    p.click('#gc-ask-ok')
    p.wait_for_timeout(500)
    expect(('reset', {'proxies': ['px-1']}) in d.sent and 'this month' not in d.text('tr:has(.btn-del-px-row)'), '"Reset" asks, then sets this proxy to zero')
    p.click('[data-nav=settings]')
    p.wait_for_timeout(500)
    p.click('#btn-forget-exits')
    p.wait_for_timeout(400)
    expect(('reset', {'exits': True}) in d.sent and p.locator('#btn-forget-exits').is_disabled(), 'the stored addresses can be forgotten')
    p.click('#btn-reset-all-traffic')
    p.click('#gc-ask-ok')
    p.wait_for_timeout(400)
    expect(('reset', {'all': True}) in d.sent and 'Nothing has been counted' in d.text('#gc-traffic-all'), 'all counters can be set to zero')
    p.click('[data-nav=profiles]')


def warnings(d):
    p, now = d.page, int(time.time())
    text = 'It comes out at the same address (203.0.113.77) as "Beta <b>x</b>" (open now). A website can connect profiles that share an address.'
    d.runs(activePids={'p-1': 'Port 9222'}, warnings={'p-1': {'text': text, 'at': now + 5}}, notes={'p-1': [text]})
    expect(d.text('[data-notes-of=p-1]').strip() == text, 'the warning stands in full under its profile, and is text, not HTML')
    expect(sum(text in t for t in d.toasts()) == 1, 'and is announced')
    d.runs()
    expect(sum(text in t for t in d.toasts()) == 1, 'once, not at every look')
    fits = p.evaluate("() => { const r = document.querySelector('[data-notes-of=\"p-1\"] .gc-row-note').getBoundingClientRect(); return r.right <= innerWidth && r.width > 300; }")
    expect(fits, 'it fits into the window')
    d.runs(activePids={}, warnings={}, notes={}, errors={'p-2': {'text': 'It would come out in Paris, France.', 'at': now + 6, 'ask': 'country'}})
    row = 'tr:has(.btn-edit-prof[data-id=p-2])'
    expect('waiting for you' in d.text(row).lower() and 'Paris, France' in d.text('[data-notes-of=p-2]'), 'a start that waits for a yes says so')
    expect(any('waits for your yes' in t for t in d.toasts()), 'also as a message')
    p.click('.btn-launch-anyway')
    starts = False
    for _ in range(40):
        starts = 'starting' in d.text(row).lower()                    # (an answer that was on its way before the click can take it back for a moment)
        if starts:
            break
        p.wait_for_timeout(100)
    expect(('launch', {'id': 'p-2', 'front': True, 'accept': ['country']}) in d.sent and starts, '"Start anyway" starts it with the yes')
    d.runs(launching=[], errors={'p-2': {'text': 'The kill switch is meant to be on.', 'at': now + 8, 'ask': 'killswitch', 'accept': ['country', 'killswitch']}})
    p.click('.btn-launch-anyway')
    p.wait_for_timeout(300)
    expect(d.sent[-1] == ('launch', {'id': 'p-2', 'front': True, 'accept': ['country', 'killswitch']}), 'a second question does not forget the first yes')
    d.runs(launching=[], errors={'p-2': {'text': 'the proxy did not answer', 'at': now + 7}})
    expect('not started' in d.text(row).lower() and p.locator('.btn-launch-anyway').count() == 0, 'an ordinary failure has no such button')
    d.runs(errors={})
    p.locator('.btn-launch-prof[data-id=p-2]').click()
    p.wait_for_timeout(300)
    expect(d.sent[-1] == ('launch', {'id': 'p-2', 'front': True}), 'the normal start asks for the window and says yes to nothing')
    d.runs(launching=[])


def cache(d):
    p = d.page
    edit = lambda: (p.locator('.btn-edit-prof[data-id=p-1]').click(), p.wait_for_selector('#modal-name'))
    edit()
    expect(p.locator('#modal-keep-cache').is_checked(), 'the cache is kept unless the person says no')
    p.locator('#modal-keep-cache').click()
    p.click('#save-modal-btn')
    p.wait_for_selector('#modal-name', state='detached')
    expect(d.stored('p-1').get('keepCache') is False, 'the choice is stored')
    edit()
    expect(not p.locator('#modal-keep-cache').is_checked(), 'and shown again')
    p.locator('#modal-keep-cache').click()
    p.keyboard.press('Escape')
    p.wait_for_selector('.gc-ask')
    expect('lost' in d.text('.gc-ask'), 'closing with a changed switch asks first')
    p.click('#gc-ask-cancel')
    p.click('#save-modal-btn')
    p.wait_for_selector('#modal-name', state='detached')
    expect('keepCache' not in d.stored('p-1'), 'back to the default')


def kill_switch(d):
    p, box = d.page, '#gc-kill-switch'

    def shows(label, *texts, **news):
        d.shield.update(news)
        d.open()
        p.click('[data-nav=settings]')
        p.wait_for_function("() => !document.querySelector('#gc-kill-switch .badge').textContent.includes('…')")
        seen = d.text(box)
        ok = d.text(box + ' .badge').lower() == label.lower() and all(t in seen for t in texts)
        if not ok:
            print('       shown:', seen)
        return ok
    expect(shows('Off', 'Nothing outside the browser would stop it') and p.locator('#btn-kill-switch-on').is_enabled(), 'off: it says what that means')
    p.click('#btn-kill-switch-on')
    p.wait_for_selector('.gc-ask')
    expect('Network Command Shell' in d.text('.gc-ask'), 'before Windows asks, the page says what the question will look like')
    p.click('#gc-ask-cancel')
    p.wait_for_timeout(200)
    expect(not [1 for n, _b in d.sent if n == 'kill switch'], '"Cancel" changes nothing')
    p.click('#btn-kill-switch-on')
    p.click('#gc-ask-ok')
    p.wait_for_selector(box + ' .badge:has-text("Waiting for you")')
    expect(('kill switch', {'on': True}) in d.sent and p.locator('#btn-kill-switch-on').is_disabled(), 'then it waits for the answer to Windows')
    d.shield.update(busy='', error='You said no to the question of Windows, so nothing was changed.')
    p.wait_for_selector(box + ' .gc-row-note.bad')
    expect('You said no' in d.text(box) and p.locator('#btn-kill-switch-on').is_enabled(), 'a no is said, and it can be tried again')
    p.click('#btn-kill-switch-on')
    p.click('#gc-ask-ok')
    p.wait_for_selector(box + ' .badge:has-text("Waiting for you")')
    d.shield.update(busy='testing', on=True, wanted=True)
    p.wait_for_selector(box + ' .badge:has-text("Testing")')
    d.shield.update(busy='', tested={'at': d.now, 'result': 'refused'})
    p.wait_for_selector(box + ' .badge-active')
    expect('Windows refused a direct connection' in d.text(box), 'on: with the proof')
    p.click('#btn-kill-switch-test')
    p.wait_for_timeout(300)
    expect(d.sent[-1] == ('kill switch', {}) and 'testing' in d.text(box + ' .badge').lower(), '"Test it now" tries it again')
    d.shield.update(busy='')
    expect(shows('No effect', 'does not apply it', tested={'at': d.now, 'result': 'open'}), 'a rule that Windows ignores is not called "on"')
    expect(shows('No effect', 'switched off for public networks', tested=None, offFor=['public']), 'nor one behind a firewall that is switched off')
    expect(shows('On', 'no network right now', offFor=[], tested={'at': d.now, 'result': 'offline'}), 'without a network it says that it could not be tried')
    expect(shows('Missing', 'not in the Windows Firewall any more', on=False, tested=None) and p.locator('#btn-kill-switch-off').count() == 1, 'a rule somebody took away is missed')
    p.click('#btn-kill-switch-off')
    p.click('#gc-ask-ok')
    p.wait_for_timeout(300)
    expect(d.sent[-1] == ('kill switch', {'on': False}), 'it can be turned off for good')
    d.shield.update(busy='')
    expect(shows('Not right', 'does not cover everything', wanted=False, there=True) and p.locator('#btn-kill-switch-off').is_enabled() and p.locator('#btn-kill-switch-on').is_enabled(),
           'a rule that is there but not as it should be can be put right or taken away')
    d.shield.update(there=False)
    expect(shows('Not available', 'only on Windows', wanted=False, available=False, why='The kill switch works with the Windows Firewall, so only on Windows.')
           and p.locator('#btn-kill-switch-on').is_disabled(), 'elsewhere it says why there is none')
    p.click('[data-nav=profiles]')


def security_in_the_editor(d):
    p = d.page
    edit = lambda: (p.locator('.btn-edit-prof[data-id=p-1]').click(), p.wait_for_selector('#modal-name'))
    save = lambda: (p.click('#save-modal-btn'), p.wait_for_selector('#modal-name', state='detached'))
    edit()
    expect(not p.locator('#modal-automation').is_checked(), 'the automation port is closed unless the person opens it')
    p.locator('#modal-automation').click()
    p.click('.gc-step-tab[data-step=network]')
    expect(p.locator('#modal-private-row').is_hidden(), 'a proxy somewhere else: no question about private addresses')
    for address, local in (('192.168.1.5', True), ('8.8.8.8', False), ('localhost', True), ('172.20.0.1', True), ('172.32.0.1', False), ('gate.example.com', False), ('my-server', True), ('[::1]', True),
                           ('2001:db8::1', False), ('100.100.1.1', True), ('127.0.0.1', True)):
        p.fill('#modal-proxy-ip', address)
        if p.locator('#modal-private-row').is_visible() != local:
            expect(False, f'{address}: the question about private addresses is {"missing" if local else "shown"}')
    expect(p.locator('#modal-private-row').is_visible(), 'a proxy on this PC: the question is there')
    p.locator('#modal-private-network').click()
    save()
    stored = d.stored('p-1')
    expect(stored.get('automationPort') is True and stored['proxy'].get('privateNetwork') is True, 'both are stored')
    p.locator('.btn-row-menu').first.click()
    p.click('.btn-sandbox-prof')
    expect('every program on this PC can use it' in d.text('.gc-summary'), 'the summary says what an open port means')
    p.click('#close-sandbox')
    edit()
    expect(p.locator('#modal-automation').is_checked(), 'and shown again')
    p.locator('#modal-automation').click()
    p.click('.gc-step-tab[data-step=network]')
    p.fill('#modal-proxy-ip', '203.0.113.5')
    save()
    stored = d.stored('p-1')
    expect('automationPort' not in stored and 'privateNetwork' not in stored['proxy'], 'a proxy somewhere else needs no permission, so none is kept')
    d.runs(activePids={'p-1': 'Active', 'p-2': 'Port 9231'})
    row = lambda pid: d.text(f'tr:has(.btn-edit-prof[data-id={pid}])')
    expect('port' not in row('p-1').lower() and 'running' in row('p-1').lower() and 'port 9231' in row('p-2'), 'only a profile with an open port shows one')
    d.runs(activePids={})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium', default=h.CHROMIUM)
    args = ap.parse_args()
    profiles = [h.profile('p-1', 'Alpha', proxied(5, 'a')), h.profile('p-2', 'Beta', proxied(6, 'b')), h.profile('p-3', 'Gamma')]
    with h.Server(profiles, [dict(proxied(5, 'a'), id='px-1')], env={'GHOSTCORE_ENGINE_CHECK': '0'}) as s, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=args.chromium, headless=True, args=['--no-sandbox'])
        d = Page(browser, s)
        for part in (engine, settings, traffic, warnings, cache, kill_switch, security_in_the_editor):
            print(part.__name__)
            part(d)
        browser.close()
    print('\n%d problem(s)' % len(problems))
    for text in problems:
        print('  - ' + text)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())

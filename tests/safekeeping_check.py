"""What the dashboard keeps safe, with the real page and the real server: proxy passwords that never reach the page, the recycle bin, the password of the dashboard, the automatic
backup, and the notice after an update.
Run: python tests/safekeeping_check.py [--chromium PATH]        (needs Playwright and a Chromium)"""
import argparse
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
from playwright.sync_api import sync_playwright  # noqa: E402
import server_harness as h  # noqa: E402

problems = []
WORDS = {'p-1': 'alpha secret one', 'p-2': 'bravo:geheim@2✓', 'px-9': 'charlie secret pool'}


def expect(ok, text):
    print(('  ok    ' if ok else '  FAIL  ') + text)
    if not ok:
        problems.append(text)


def proxied(n, word, user='bob', **more):
    return {'enabled': True, 'type': 'SOCKS5', 'ip': f'203.0.113.{n}', 'port': '1080', 'username': user, 'password': word, **more}


class Page:
    """One dashboard as a person opens it.  Everything the server sends it is kept, to look for what must not be in there."""

    def __init__(self, browser, server, wait='.btn-row-menu'):
        self.s, self.sent, self.plain_wanted = server, [], False
        self.ctx = browser.new_context(viewport={'width': 1500, 'height': 1000}, accept_downloads=True)
        self.page = p = self.ctx.new_page()
        p.on('pageerror', lambda e: problems.append('page error: ' + str(e)))
        p.on('dialog', lambda d: (problems.append('a browser message window came up: ' + d.message[:80]), d.accept()))
        p.on('response', self._keep)
        p.goto(f'http://127.0.0.1:{server.port}/?gc_token={h.TOKEN}')
        if wait:
            p.wait_for_selector(wait)
            p.wait_for_function('() => window.GC_HOST !== undefined && window.__GHOSTCORE_STATE__.activity')
            p.wait_for_timeout(100)

    def _keep(self, response):
        if '/api/' in response.url and not self.plain_wanted:
            try:
                self.sent.append((response.url, response.text()))
            except Exception:
                pass                                         # (a redirect, or the page went on)

    def leaked(self):
        """The places a stored password got to: what the server sent, the page's own data, and the page as it is drawn."""
        self.page.wait_for_timeout(200)
        seen = self.sent + [('the state of the page', self.page.evaluate('JSON.stringify(window.__GHOSTCORE_STATE__)')), ('the page', self.page.content()),
                            ('the fields', self.page.evaluate('JSON.stringify(Array.from(document.querySelectorAll("input, textarea")).map(x => [x.value, { ...x.dataset }]))'))]
        return [where for where, text in seen for word in WORDS.values() if word in text or json.dumps(word)[1:-1] in text]

    def stored(self, pid):
        return next((p for p in self.s.call('GET', '/api/profiles')[1]['profiles'] if p['id'] == pid), {})

    def names(self):
        return [p['id'] for p in self.s.call('GET', '/api/profiles')[1]['profiles']]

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

    def toast(self, text, ms=8000):
        found = self.until(lambda: any(text in t for t in self.page.locator('.gc-toast').all_inner_texts()), ms)
        if not found:
            print('       messages shown:', self.page.locator('.gc-toast').all_inner_texts())
        return found

    def clear_toasts(self):
        self.page.evaluate("document.querySelectorAll('.gc-toast').forEach(t => t.remove())")

    def edit(self, pid, step='network'):
        self.page.click(f'.btn-edit-prof[data-id="{pid}"]')
        self.page.wait_for_selector('#modal-name')
        if step:
            self.page.click(f'.gc-step-tab[data-step="{step}"]')

    def save(self):
        self.page.click('#save-modal-btn')
        self.page.wait_for_selector('#modal-name', state='detached')


def passwords(browser):
    print('Proxy passwords stay in the server')
    profiles = [h.profile('p-1', 'Alpha', proxied(1, WORDS['p-1'])), h.profile('p-2', 'Bravo', proxied(2, WORDS['p-2'])), h.profile('p-3', 'Charlie')]
    pool = [{'id': 'px-1', **{k: v for k, v in proxied(1, WORDS['p-1']).items() if k != 'enabled'}}, {'id': 'px-9', **{k: v for k, v in proxied(9, WORDS['px-9']).items() if k != 'enabled'}}]
    with h.Server(profiles=profiles, proxies=pool) as s:
        d = Page(browser, s)
        p = d.page
        d.edit('p-1')
        field = p.locator('#modal-proxy-pass')
        expect((field.input_value(), field.get_attribute('placeholder')) == ('', 'Saved, not shown'), 'the field in the editor says that there is a password, and does not hold it')
        expect(not d.leaked(), f'nothing the page got or shows holds a password {d.leaked()[:3]}')
        d.save()
        expect(d.stored('p-1')['proxy']['password'] == WORDS['p-1'], 'saving without a change keeps it')
        d.edit('p-1')
        p.fill('#modal-proxy-port', '1081')
        p.fill('#modal-proxy-pass', 'typed')
        p.fill('#modal-proxy-pass', '')
        d.save()
        expect((d.stored('p-1')['proxy']['port'], d.stored('p-1')['proxy']['password']) == ('1081', WORDS['p-1']), 'another port, and a word typed and removed again: the stored one stays')
        d.edit('p-1')
        p.fill('#modal-proxy-pass', 'new word')
        d.save()
        expect(d.stored('p-1')['proxy']['password'] == 'new word', 'typing replaces it')
        d.edit('p-2')
        d.plain_wanted = True
        p.click('[data-shows="modal-proxy-pass"]')
        expect(d.until(lambda: field.input_value() == WORDS['p-2']) and field.get_attribute('type') == 'text', '"Show" fetches and shows it')
        p.click('[data-shows="modal-proxy-pass"]')
        expect(field.get_attribute('type') == 'password' and p.inner_text('[data-shows="modal-proxy-pass"]') == 'Show', '"Hide" hides it again')
        p.fill('#modal-proxy-pass', '')
        d.save()
        d.plain_wanted = False
        expect(d.stored('p-2')['proxy']['password'] == '' and d.stored('p-2')['proxy']['username'] == 'bob', 'shown and then deleted: it is gone')
        d.edit('p-3')
        expect(not p.locator('[data-shows="modal-proxy-pass"]').is_visible(), 'without a password there is nothing to show')
        p.select_option('#modal-quick-proxy-select', 'px-9')
        expect(field.get_attribute('placeholder') == 'Saved, not shown' and p.input_value('#modal-proxy-user') == 'bob', 'a saved proxy brings its login along')
        d.save()
        expect(d.stored('p-3')['proxy']['password'] == WORDS['px-9'], '... and the real password is stored in the profile')
        d.edit('p-3')
        p.fill('#modal-proxy-user', '')
        expect(field.get_attribute('placeholder') == 'Password', 'no user name any more: its password goes with it')
        p.fill('#modal-proxy-user', 'eve')
        d.save()
        expect((d.stored('p-3')['proxy']['username'], d.stored('p-3')['proxy']['password']) == ('eve', ''), '... and does not come back for another user')
        d.edit('p-3')
        for name in ('ip', 'port', 'user'):
            p.fill(f'#modal-proxy-{name}', '')
        d.save()
        expect(d.stored('p-3')['proxy']['enabled'] is False, 'empty fields mean a direct connection')
        # the pool
        p.click('.nav-btn[data-nav="proxies"]')
        p.fill('#proxy-paste-area', '203.0.113.9:1080:bob:other word\n203.0.113.1:1080:bob:' + WORDS['p-1'] + '\n203.0.113.4:1080:bob:four')
        d.sent.clear()
        p.click('#btn-import-all-pasted')
        expect(d.toast('1 proxy added, 2 were there already (1 updated)'), 'a second import knows which password is new, although the page does not know the old ones')
        p.evaluate("window.__GHOSTCORE_STATE__.proxyPasteText = ''")
        d.plain_wanted = True
        p.click('[data-menu-toggle="export"]')
        with p.expect_download() as got:
            p.click('#btn-export-txt-file')
            p.click('#gc-ask-ok')
        text = open(got.value.path(), encoding='utf-8', newline='').read()
        expect(text.splitlines() == ['socks5://bob:alpha%20secret%20one@203.0.113.1:1080', 'socks5://bob:other%20word@203.0.113.9:1080', 'socks5://bob:four@203.0.113.4:1080'], 'the exported file has the passwords')
        d.ctx.close()


def recycle_bin(browser):
    print('Recycle bin')
    evil = 'Delta <img src=x onerror="window.__evil=1">'
    with h.Server(profiles=[h.profile('p-1', 'Alpha', proxied(1, WORDS['p-1']), group='Shops'), h.profile('p-2', 'Bravo'), h.profile('p-3', 'Visit', throwAway=True), h.profile('p-4', evil)]) as s:
        folder = os.path.join(s.tmp, 'GhostCoreProfiles', 'p-1_alpha', 'Default')
        os.makedirs(folder)
        with open(os.path.join(folder, 'Cookies'), 'wb') as f:
            f.write(b'x' * 3_000_000)
        d = Page(browser, s)
        p = d.page

        def ask_to_delete(*pids):
            if len(pids) == 1:
                p.click(f'#btn-row-menu-{pids[0]}')
                p.click('#gc-row-menu .btn-delete-prof')
            else:
                for pid in pids:
                    p.check(f'.profile-checkbox[data-id="{pid}"]')
                p.click('#bulk-delete-btn')
            p.wait_for_selector('form.gc-ask')
            return p.inner_text('form.gc-ask')

        def menu_word():
            p.evaluate('window.scrollTo(0, 0)')
            p.wait_for_timeout(200)
            p.click('#btn-more-menu')
            word = p.inner_text('#btn-bin')
            p.keyboard.press('Escape')
            return word
        words = ask_to_delete('p-1')
        expect('recycle bin' in words and '30 days' in words and not p.is_checked('.gc-ask input[name=erase]'), 'the question says where it goes, and erasing for good has to be ticked')
        p.click('#gc-ask-ok')
        expect(d.toast('"Alpha" is in the recycle bin for 30 days') and d.names() == ['p-2', 'p-3', 'p-4'], 'it is out of the list')
        expect(menu_word() == 'Recycle bin (1)…', 'the menu says how many are in there')
        p.click('.gc-toast-do')
        expect(d.toast('"Alpha" is back') and 'p-1' in d.names() and d.stored('p-1')['proxy']['password'] == WORDS['p-1'] and os.path.isdir(folder), '"Undo" brings everything back')
        expect(d.until(lambda: p.locator('.btn-row-menu').count() == 4) and menu_word() == 'Recycle bin…', '... into the list, and out of the bin')
        d.clear_toasts()
        words = ask_to_delete('p-3')
        expect('throw-away profile' in words and p.locator('.gc-ask input[name=erase]').count() == 0, 'a throw-away profile is erased, as before')
        p.click('#gc-ask-cancel')
        words = ask_to_delete('p-1', 'p-2', 'p-4', 'p-3')
        expect('They go into the recycle bin' in words and 'Throw-away profiles are erased in any case' in words, 'several at once')
        p.click('#gc-ask-cancel')
        p.uncheck('.profile-checkbox[data-id="p-3"]')
        p.click('#bulk-delete-btn')
        p.click('#gc-ask-ok')
        expect(d.toast('3 profiles are in the recycle bin for 30 days') and d.names() == ['p-3'], '... are out of the list')
        d.clear_toasts()
        d.more('#btn-bin')
        p.wait_for_selector('form.gc-ask')
        words = p.inner_text('form.gc-ask')
        expect('Alpha' in words and 'Shops' in words and '3.0 MB' in words and 'erased for good on' in words and evil in words and not p.evaluate('window.__evil'), 'the bin shows name, group, size and day; a name stays text')
        p.click('#gc-ask-back')
        expect('Tick at least one' in p.inner_text('.gc-ask-error'), 'nothing ticked: it says so')
        p.check('.gc-ask input[data-all]')
        expect(p.locator('.gc-ask input[name=ids]:checked').count() == 3, '"All" ticks all')
        p.uncheck('.gc-ask input[data-all]')
        p.check('.gc-ask input[value="p-2"]')
        p.click('#gc-ask-back')
        expect(d.toast('"Bravo" is back') and set(d.names()) == {'p-2', 'p-3'}, 'the ticked one comes back')
        d.more('#btn-bin')
        p.wait_for_selector('form.gc-ask')
        p.check('.gc-ask input[data-all]')
        p.click('#gc-ask-erase')
        expect(d.until(lambda: 'Erase 2 profiles for good?' in p.inner_text('form.gc-ask')), 'erasing asks once more')
        p.click('#gc-ask-cancel')
        expect(os.path.isdir(folder), '"Cancel" erases nothing')
        d.more('#btn-bin')
        p.wait_for_selector('form.gc-ask')
        p.check('.gc-ask input[data-all]')
        p.click('#gc-ask-erase')
        p.wait_for_selector('#gc-ask-ok')
        p.click('#gc-ask-ok')
        expect(d.toast('2 profiles erased for good') and not os.path.exists(os.path.dirname(folder)), 'then everything is gone')
        d.clear_toasts()
        d.more('#btn-bin')
        expect(d.toast('The recycle bin is empty'), 'an empty bin says so')
        ask_to_delete('p-2')
        p.check('.gc-ask input[name=erase]')
        p.click('#gc-ask-ok')
        expect(d.toast('1 profile erased for good') and s.call('GET', '/api/profiles/bin')[1]['profiles'] == [], 'ticked in the question: it never gets into the bin')
        d.ctx.close()


def lock(browser):
    print('Password and lock')
    word = 'correct horse ✓'
    s = h.Server(profiles=[h.profile('p-1', 'Alpha', proxied(1, WORDS['p-1']))], proxies=[{'id': 'px-1', **{k: v for k, v in proxied(1, WORDS['p-1']).items() if k != 'enabled'}}], start=False)
    with open(os.path.join(s.app, 'dashboard_lock.py'), 'a', encoding='utf-8') as f:            # here five minutes are over after fifteen seconds, and "just now" after three
        f.write('\nFRESH_SECONDS = 3\n_idle = Lock._idle\nLock._idle = lambda self: _idle(self) * 20\n')
    with s.start():
        d = Page(browser, s)
        p = d.page
        expect(p.locator('#btn-lock-now').count() == 0, 'without a password there is nothing to lock')
        p.click('.nav-btn[data-nav="settings"]')
        p.wait_for_selector('#set-engineCheck:not([disabled])')
        p.click('#btn-password-set')
        p.fill('.gc-ask input[name=new]', 'short')
        p.click('#gc-ask-ok')
        expect('at least 6' in p.inner_text('.gc-ask-error'), 'a short password is refused')
        p.fill('.gc-ask input[name=new]', word)
        p.fill('.gc-ask input[name=again]', word + 'x')
        p.click('#gc-ask-ok')
        expect('not the same' in p.inner_text('.gc-ask-error'), '... and one that was typed differently the second time')
        p.fill('.gc-ask input[name=again]', word)
        p.click('#gc-ask-ok')
        expect(d.toast('has a password now') and p.locator('#btn-lock-now').is_visible() and p.input_value('#set-lock-minutes') == '15', 'it is set: "Lock now" is there, and 15 minutes are chosen')
        p.select_option('#set-lock-minutes', '30')
        expect(d.until(lambda: s.call('GET', '/api/settings')[1]['settings']['lockMinutes'] == 30), 'the minutes are stored')
        p.click('#btn-lock-now')
        p.wait_for_selector('input[name=password]')
        expect('is locked' in p.inner_text('h1') and 'Alpha' not in p.content() and p.locator('script').count() == 0, '"Lock now": a page that asks for the password, and nothing else')
        p.fill('input[name=password]', 'wrong')
        p.keyboard.press('Enter')
        p.wait_for_selector('.bad')
        expect('not the password' in p.inner_text('.bad'), 'a wrong one is refused')
        p.fill('input[name=password]', word)
        p.keyboard.press('Enter')
        p.wait_for_selector('.btn-row-menu')
        expect(True, 'the right one opens the dashboard')
        # something secret, more than "just now" later
        p.wait_for_timeout(3500)
        d.edit('p-1')
        d.plain_wanted = True
        p.click('[data-shows="modal-proxy-pass"]')
        p.wait_for_selector('.gc-ask input[name=entered]')
        p.fill('.gc-ask input[name=entered]', 'wrong')
        p.click('#gc-ask-ok')
        expect(d.until(lambda: p.locator('.gc-ask .gc-ask-error').first.is_visible() and 'not the password' in p.inner_text('.gc-ask-body')), 'a stored proxy password is shown only after the password of the dashboard')
        p.fill('.gc-ask input[name=entered]', word)
        p.click('#gc-ask-ok')
        expect(d.until(lambda: p.input_value('#modal-proxy-pass') == WORDS['p-1']), '... and then without another click')
        p.click('#close-modal')
        p.wait_for_timeout(3500)
        d.more('#btn-backup-profiles')
        p.check('.gc-ask input[value=secret]')
        p.fill('.gc-ask input[name=password]', 'for the file')
        p.fill('.gc-ask input[name=again]', 'for the file')
        p.click('#gc-ask-ok')
        p.wait_for_selector('.gc-ask input[name=entered]')
        p.click('#gc-ask-cancel')
        expect(d.toast('Type the password of the dashboard again first'), 'saying no gives nothing out')
        # it locks itself
        p.click('.nav-btn[data-nav="settings"]')
        p.wait_for_selector('#set-lock-minutes:not([disabled])')
        p.select_option('#set-lock-minutes', '5')
        p.mouse.move(400, 400)
        soon = d.until(lambda: p.locator('#gc-locks-soon').count() == 1, 16000)
        expect(soon and 'locks itself in' in p.inner_text('#gc-locks-soon'), 'nobody there: it says that it will lock itself')
        p.mouse.move(500, 420)
        expect(d.until(lambda: p.locator('#gc-locks-soon').count() == 0, 1000), 'moving the mouse is enough to stay')
        p.wait_for_timeout(9000)
        expect(p.locator('.nav-btn').count() > 0, '... and the time starts again')
        try:
            p.wait_for_selector('input[name=password]', timeout=20000)
            expect(True, 'after that it locks itself')
        except Exception:
            expect(False, 'after that it locks itself')
        expect(s.call('GET', '/api/profiles')[0] == 200, 'scripts with the token go on')
        s.stop()
        s.start()
        p.goto(f'http://127.0.0.1:{s.port}/?gc_token={h.TOKEN}')
        expect(p.locator('input[name=password]').count() == 1, 'the link of start.bat leads to the same question')
        p.fill('input[name=password]', word)
        p.keyboard.press('Enter')
        p.wait_for_selector('.btn-row-menu')
        p.click('.nav-btn[data-nav="settings"]')
        p.wait_for_selector('#btn-password-remove')
        p.click('#btn-password-remove')
        p.fill('.gc-ask input[name=old]', 'wrong')
        p.click('#gc-ask-ok')
        expect(d.until(lambda: 'not the password' in p.inner_text('.gc-ask-body')), 'removing it takes the password')
        p.fill('.gc-ask input[name=old]', word)
        p.click('#gc-ask-ok')
        expect(d.toast('no password any more') and p.locator('#btn-lock-now').count() == 0, '... then it is gone')
        d.ctx.close()


def automatic_backup(browser):
    print('Automatic backup')
    s = h.Server(profiles=[h.profile('p-1', 'Alpha', proxied(1, WORDS['p-1']))], start=False)
    drive = os.path.join(s.tmp, 'home', 'OneDrive')
    os.makedirs(drive)
    s.env.update(OneDrive=drive, HOME=os.path.join(s.tmp, 'home'))
    with s.start():
        d = Page(browser, s)
        p = d.page
        p.click('.nav-btn[data-nav="settings"]')
        p.wait_for_selector('#btn-auto-backup-set:not([disabled])')
        expect('Cookies and logins are not in it' in p.inner_text('#gc-auto-backup'), 'it says what is in the file and what is not')
        p.click('#btn-auto-backup-set')
        expect(p.input_value('.gc-ask input[name=folder]') == drive and 'OneDrive' in p.inner_text('.gc-ask-body'), 'the OneDrive folder is suggested')
        p.fill('.gc-ask input[name=folder]', os.path.join(s.tmp, 'not there'))
        p.fill('.gc-ask input[name=filePassword]', 'short')
        p.click('#gc-ask-ok')
        expect('at least 8' in p.inner_text('.gc-ask-error'), 'a short password is refused')
        for field in ('filePassword', 'again'):
            p.fill(f'.gc-ask input[name={field}]', 'long enough')
        p.click('#gc-ask-ok')
        expect(d.until(lambda: p.locator('.gc-ask').count() and 'does not exist' in p.inner_text('.gc-ask-body')), 'a folder that is not there is refused, and what was typed stays')
        p.click('.gc-ask [data-place]')
        expect(p.input_value('.gc-ask input[name=folder]') == drive, 'one click chooses the suggested one')
        for field in ('filePassword', 'again'):
            p.fill(f'.gc-ask input[name={field}]', 'long enough')
        p.click('#gc-ask-ok')
        place = os.path.join(drive, 'GhostCore backups')
        expect(d.toast('The first backup is in') and len(os.listdir(place)) == 1, 'the first file is written at once')
        words = p.inner_text('#gc-auto-backup')
        expect(place in words and '1 profile and 0 proxies' in words and 'Last backup' in words, 'the page says where it is and what is in it')
        p.click('#btn-auto-backup-now')
        expect(d.toast('The backup is written'), '"Back up now"')
        os.rename(drive, drive + ' away')
        d.clear_toasts()
        p.click('#btn-auto-backup-now')
        expect(d.toast('Is its drive connected?') and d.until(lambda: 'Is its drive connected?' in p.inner_text('#gc-backup-state')), 'the drive is not there: said in words')
        with open(os.path.join(s.app, 'auto_backup.json'), encoding='utf-8') as f:
            note = json.load(f)
        note['problem']['since'] -= 5 * 86400
        s.stop()
        with open(os.path.join(s.app, 'auto_backup.json'), 'w', encoding='utf-8') as f:
            json.dump(note, f)
        s.start()
        p.click('.nav-btn[data-nav="profiles"]')
        expect(d.until(lambda: p.locator('#gc-no-backup').count() == 1, 15000), 'after some days without a backup every page says so')
        p.click('#btn-backup-settings')
        p.wait_for_selector('#gc-auto-backup')
        os.rename(drive + ' away', drive)
        # what was written opens with "Restore from a backup file", passwords included
        s.call('POST', '/api/profiles/delete', {'ids': ['p-1'], 'erase': True})
        p.click('.nav-btn[data-nav="profiles"]')
        p.wait_for_selector('.gc-empty')
        p.set_input_files('#btn-restore-profiles-file', os.path.join(place, os.listdir(place)[0]))
        p.fill('.gc-ask input[name=password]', 'long enough')
        p.click('#gc-ask-ok')
        p.click('#gc-restore-ok')
        expect(d.until(lambda: d.names() == ['p-1']) and d.stored('p-1')['proxy']['password'] == WORDS['p-1'], 'the file brings the profile back, with its proxy password')
        expect(not d.leaked(), 'and the page has seen none')
        p.click('.nav-btn[data-nav="settings"]')
        p.wait_for_selector('#btn-auto-backup-off')
        p.click('#btn-auto-backup-off')
        expect(d.toast('is off') and p.locator('#btn-auto-backup-now').count() == 0 and len(os.listdir(place)) == 1, 'switched off: the files stay')
        d.ctx.close()


def token(browser):
    print('The page for somebody who is not logged in')
    with h.Server(profiles=[h.profile('p-1', 'Alpha')]) as s:
        p = browser.new_context().new_page()
        p.goto(f'http://127.0.0.1:{s.port}/')
        expect('ghostcore.token' in p.inner_text('main') and 'Alpha' not in p.content(), 'it says where the token is')
        p.fill('input[name=token]', 'gc2_wrong')
        p.keyboard.press('Enter')
        p.wait_for_selector('.bad')
        expect('not the text in ghostcore.token' in p.inner_text('.bad'), 'a wrong token is refused')
        p.fill('input[name=token]', h.TOKEN)
        p.keyboard.press('Enter')
        p.wait_for_selector('.btn-row-menu')
        expect(h.TOKEN not in p.url, 'the right one opens the dashboard')
        p.context.close()


def after_an_update(browser):
    print('A newer GhostCore in the folder')
    with h.Server(profiles=[h.profile('p-1', 'Alpha')]) as s:
        d = Page(browser, s)
        p = d.page
        expect(p.locator('#gc-newer').count() == 0, 'no notice without a reason')
        with open(os.path.join(s.app, 'voices.py'), 'a', encoding='utf-8') as f:
            f.write('# a newer version\n')
        expect(d.until(lambda: p.locator('#gc-newer').count() == 1, 25000), 'a file of the program is another one: the dashboard says so')
        words = p.inner_text('#gc-newer')
        expect('was updated' in words and 'start.bat, after you have closed its window' in words and p.locator('#btn-start-again').count() == 0, 'without the icon it says how to start it again')
        # with the icon there is a button; the program that would be started is played by the check
        p.route('**/api/version', lambda r: r.fulfill(json=dict(r.fetch().json(), icon=True)))
        p.reload()
        p.wait_for_selector('#btn-start-again', timeout=25000)
        asked, build = [], ['same']
        p.route('**/api/system/restart', lambda r: (asked.append(1), r.fulfill(json={'success': True})))
        p.click('#btn-start-again')
        expect(d.until(lambda: 'starts again' in p.inner_text('#gc-newer')) and asked == [1], '"Start again" asks the server and says that it takes a moment')
        p.route('**/api/version', lambda r: r.fulfill(json=dict(r.fetch().json(), icon=True, build='newer')))
        with p.expect_navigation(timeout=10000):
            pass
        p.wait_for_selector('.btn-row-menu')
        expect(p.evaluate('window.GC_BUILD') == 'newer' and build, '... and loads itself again as soon as the new one answers')
        # a server from before this version does not say which build it is
        p.route('**/api/version', lambda r: r.fulfill(json={'major': '158', 'full': '158.0.8127.88', 'icon': True}))
        p.reload()
        p.wait_for_selector('#gc-newer')
        expect(p.locator('#btn-start-again').count() == 0 and 'start it once more with start.bat' in p.inner_text('#gc-newer'), 'the new page with an old server: a notice without a button')
        d.ctx.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium', default=h.CHROMIUM)
    ap.add_argument('--only', default='', help='the name of one part, for example lock')
    args = ap.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=args.chromium, headless=True, args=['--no-sandbox'])
        for part in (passwords, recycle_bin, lock, automatic_backup, token, after_an_update):
            if args.only in ('', part.__name__):
                part(browser)
        browser.close()
    print('problems:', len(problems), problems[:10])
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())

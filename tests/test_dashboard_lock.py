"""The password of the dashboard (dashboard_lock.py): what it lets through, when it locks itself, and what it never says.

Run: python -m unittest tests.test_dashboard_lock -v"""
import base64
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.parse
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app_settings  # noqa: E402
import dashboard_lock  # noqa: E402
import server  # noqa: E402
import server_harness as h  # noqa: E402

WORD = 'correct horse ✓'


class Clock:
    """Both clocks of the module: the one of the PC, which can be set, and the one that only goes on."""

    def __init__(self):
        self.wall, self.steady = 1_800_000_000.0, 5000.0

    def time(self):
        return self.wall

    def monotonic(self):
        return self.steady

    def sleep(self, seconds):
        self.go(seconds)

    def go(self, seconds):
        self.wall += seconds
        self.steady += seconds


class TheLock(unittest.TestCase):
    def setUp(self):
        self.folder, self.clock, self.minutes = tempfile.mkdtemp(prefix='gc_lock_'), Clock(), 15
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.path = os.path.join(self.folder, 'password.json')
        for p in (mock.patch.object(dashboard_lock, 'time', self.clock), mock.patch.object(dashboard_lock, 'ROUNDS', 1000)):
            p.start()
            self.addCleanup(p.stop)
        self.lock = self.again()

    def again(self):
        """As after a new start of GhostCore."""
        return dashboard_lock.Lock(self.path, b'secret', lambda: self.minutes)

    def refused(self, *what, lock=None):
        with self.assertRaises(dashboard_lock.LockError) as e:
            getattr(lock or self.lock, what[0])(*what[1:])
        return str(e.exception)

    def test_without_a_password_everything_is_open(self):
        self.assertEqual((self.lock.is_set(), self.lock.is_open(), self.lock.admits([]), self.lock.is_fresh([]), self.lock.locks_in()), (False, True, True, True, None))

    def test_set_enter_change_remove(self):
        self.assertIn('at least 6', self.refused('change', None, 'short'))
        self.assertFalse(os.path.exists(self.path))
        first = self.lock.change(None, WORD)
        self.assertTrue(self.lock.is_set() and self.lock.admits([first]) and self.lock.is_fresh([first]))
        self.assertFalse(self.lock.admits([]) or self.lock.admits(['x', '', None, first + 'x', first[:-1], '.' + first]))
        with open(self.path, encoding='utf-8') as f:
            text = f.read()
        self.assertNotIn('horse', text)
        self.assertEqual(self.refused('change', 'wrong', 'another one'), 'This is not the password.')
        self.assertEqual(self.refused('change', None, 'another one'), 'This is not the password.')
        second = self.lock.change(WORD, 'another one')
        self.assertEqual((self.lock.admits([first]), self.lock.admits([second])), (False, True), 'other browsers have to type the new one')
        self.assertEqual(self.refused('enter', WORD), 'This is not the password.')
        self.lock.enter('another one')
        self.lock.change('another one', '')
        self.assertEqual((self.lock.is_set(), os.path.exists(self.path), self.lock.admits([])), (False, False, True))
        self.assertFalse(self.again().is_set())

    def test_after_a_new_start_it_is_locked(self):
        ticket = self.lock.change(None, WORD)
        new = self.again()
        self.assertEqual((new.is_set(), new.is_open(), new.admits([ticket])), (True, False, False))
        other = new.enter(WORD)
        self.assertEqual((new.admits([other]), new.admits([ticket]), new.admits([ticket, other])), (True, False, True))

    def test_it_locks_itself(self):
        ticket = self.lock.change(None, WORD)
        self.clock.go(14 * 60)
        self.assertEqual((self.lock.is_open(), self.lock.locks_in()), (True, 60))
        self.lock.used(120)
        self.assertEqual(self.lock.locks_in(), 13 * 60, 'somebody was there two minutes ago')
        self.lock.used(3600)
        self.assertEqual(self.lock.locks_in(), 13 * 60, 'an older report changes nothing')
        self.clock.go(13 * 60)
        self.assertEqual((self.lock.is_open(), self.lock.admits([ticket]), self.lock.locks_in()), (False, False, None))
        self.lock.used()
        self.assertFalse(self.lock.is_open(), 'using it does not open it again')
        self.assertTrue(self.lock.admits([self.lock.enter(WORD)]))
        self.assertFalse(self.lock.admits([ticket]), 'nor does an old ticket, after somebody else has opened it')

    def test_never_by_itself(self):
        ticket, self.minutes = self.lock.change(None, WORD), 0
        self.clock.go(10 ** 6)
        self.assertEqual((self.lock.admits([ticket]), self.lock.locks_in()), (True, None))

    def test_the_clock_of_the_pc_is_set_back_or_stands_still(self):
        self.lock.change(None, WORD)
        self.clock.steady += 15 * 60
        self.clock.wall -= 7200
        self.assertFalse(self.lock.is_open())
        self.lock.enter(WORD)
        self.clock.wall += 15 * 60                              # (the PC slept)
        self.assertFalse(self.lock.is_open())

    def test_lock_now(self):
        ticket = self.lock.change(None, WORD)
        self.lock.lock()
        self.assertEqual((self.lock.is_open(), self.lock.admits([ticket])), (False, False))

    def test_it_was_typed_in_just_now(self):
        ticket = self.lock.change(None, WORD)
        self.clock.go(290)
        self.assertTrue(self.lock.is_fresh([ticket]))
        self.clock.go(20)
        self.assertFalse(self.lock.is_fresh([ticket]))
        self.assertTrue(self.lock.is_fresh([ticket, self.lock.enter(WORD)]))
        self.clock.wall -= 7200
        self.assertFalse(self.lock.is_fresh([ticket]), 'not in the future either')

    def test_wrong_tries_have_to_wait(self):
        self.lock.change(None, WORD)
        self.assertEqual([self.refused('enter', w) for w in ('a', None, 5)], ['This is not the password.'] * 3)
        self.assertEqual(self.refused('enter', WORD), 'Too many wrong tries. Wait 5 seconds.', 'the right one waits as well')
        waits = []
        for _ in range(6):
            self.clock.go(61)
            self.refused('enter', 'wrong')
            waits.append(self.refused('enter', WORD))
        self.assertEqual([int(w.split('Wait ')[1].split()[0]) for w in waits], [10, 20, 40, 60, 60, 60])
        self.clock.go(61)
        self.lock.enter(WORD)
        self.assertEqual(self.refused('enter', 'wrong'), 'This is not the password.', 'and counting starts again')
        self.assertTrue(self.lock.enter(WORD))

    def test_a_damaged_file_means_locked(self):
        self.lock.change(None, WORD)
        with open(self.path, encoding='utf-8') as f:
            good = json.load(f)
        for text in ('', '{', '[]', '{}', json.dumps({**good, 'hash': 'AAAA'}), json.dumps({**good, 'rounds': 10 ** 12}), json.dumps({**good, 'salt': 5}), json.dumps({**good, 'salt': ''})):
            with open(self.path, 'w', encoding='utf-8') as f:
                f.write(text)
            new = self.again()
            self.assertEqual((new.is_set(), new.is_open(), new.admits(['x'])), (True, False, False), text)
            self.assertIn('damaged', self.refused('enter', WORD, lock=new), text)
            self.assertIn('damaged', self.refused('change', WORD, 'something new', lock=new), text)

    def test_a_file_that_cannot_be_read_or_written(self):
        with mock.patch('builtins.open', side_effect=PermissionError(13, 'Permission denied')):
            new = self.again()
        self.assertEqual((new.is_set(), new.is_open()), (True, False))
        self.assertIn('could not be read', self.refused('enter', WORD, lock=new))
        with mock.patch.object(dashboard_lock.os, 'replace', side_effect=PermissionError(13, 'Permission denied')):
            self.assertIn('the same as before', self.refused('change', None, WORD))
        self.assertEqual((self.lock.is_set(), os.listdir(self.folder)), (False, []))

    def test_what_is_stored(self):
        self.lock.change(None, WORD)
        with open(self.path, encoding='utf-8') as f:
            one = json.load(f)
        self.lock.change(WORD, WORD)
        with open(self.path, encoding='utf-8') as f:
            two = json.load(f)
        self.assertNotEqual((one['salt'], one['hash']), (two['salt'], two['hash']), 'the same password looks different every time')
        self.assertEqual((len(base64.b64decode(one['salt'])), len(base64.b64decode(one['hash']))), (16, 32))
        self.assertGreaterEqual(app_settings.DEFAULTS['lockMinutes'], 5)


class InTheServer(unittest.TestCase):
    def setUp(self):
        self.s = h.Server(profiles=[h.profile('p-1', 'One', {'enabled': True, 'type': 'SOCKS5', 'ip': '203.0.113.5', 'port': '1080', 'username': 'bob', 'password': 'pw-secret'})],
                          proxies=[{'id': 'px-1', 'type': 'SOCKS5', 'ip': '203.0.113.5', 'port': '1080', 'username': 'bob', 'password': 'pw-secret'}])
        self.addCleanup(self.s.close)
        self.jar = {}
        self.visit('GET', '/?gc_token=' + h.TOKEN)

    def visit(self, method, path, body=None, headers=None, jar=None):
        """As a browser: with its cookies and without the token."""
        jar = self.jar if jar is None else jar
        cookies = {'Cookie': '; '.join(f'{k}={v}' for k, v in jar.items())} if jar else {}
        if isinstance(body, str):
            headers = dict(headers or {}, **{'Content-Type': 'application/x-www-form-urlencoded'})
        status, answered, data = self.s.raw(method, path, body, token=None, headers=dict(cookies, **(headers or {})))
        if answered.get('set-cookie'):
            name, _, value = answered['set-cookie'].split(';')[0].partition('=')
            jar[name] = value
        try:
            data = json.loads(data)
        except ValueError:
            data = data.decode('utf-8', 'replace')
        return status, answered, data

    def set_password(self, new=WORD, old=None):
        status, _headers, answer = self.visit('POST', '/api/lock/password', {'old': old, 'new': new})
        self.assertEqual(status, 200, answer)
        return answer

    def test_the_way_in(self):
        self.assertEqual(self.set_password(), {'success': True, 'hasPassword': True})
        self.assertEqual(self.visit('GET', '/api/profiles')[0], 200, 'whoever sets it is in')
        self.assertTrue(self.visit('GET', '/api/profiles')[2]['hasPassword'])
        other = {}
        status, headers, _ = self.visit('GET', '/?gc_token=' + h.TOKEN, jar=other)
        self.assertEqual((status, headers['location'], set(other)), (302, '/', {'gc_session'}), 'the token alone, or the link of start.bat ...')
        status, _, page = self.visit('GET', '/', jar=other)
        self.assertEqual(status, 401)
        self.assertIn('Type the password of the dashboard', page)
        self.assertNotIn('ghostcore.token', page)
        for method, path, body in (('GET', '/api/profiles', None), ('GET', '/app.js', None), ('GET', '/api/version', None), ('POST', '/api/profiles/launch', {'id': 'p-1'}), ('POST', '/api/lock/confirm', {'entered': WORD})):
            status, headers, _ = self.visit(method, path, body, jar=other)
            self.assertEqual((status, headers.get('x-ghostcore-locked')), (401, '1'), path)
        form = lambda word: 'password=' + urllib.parse.quote(word)
        status, _, page = self.visit('POST', '/login', form('wrong <b>'), jar=other)
        self.assertEqual((status, 'This is not the password.' in page, set(other)), (401, True, {'gc_session'}))
        self.assertEqual(self.visit('POST', '/login', form(''), jar=other)[0], 401)
        status, headers, _ = self.visit('POST', '/login', form(WORD), jar=other)
        self.assertEqual((status, headers['location'], set(other)), (302, '/', {'gc_session', 'gc_unlock'}))
        self.assertIn('HttpOnly; SameSite=Strict', headers['set-cookie'])
        self.assertEqual((self.visit('GET', '/', jar=other)[0], self.visit('GET', '/api/profiles', jar=other)[0]), (200, 200))
        self.assertEqual(self.visit('GET', '/api/profiles')[0], 200, 'the first one is still in')
        # without being logged in the password is not even looked at
        status, _, page = self.visit('POST', '/login', form(WORD), jar={})
        self.assertEqual((status, 'ghostcore.token' in page), (401, True))

    def test_scripts_and_the_take_over_go_on(self):
        self.set_password()
        self.visit('POST', '/api/lock/now', {})
        self.assertEqual(self.visit('GET', '/api/profiles')[0], 401)
        status, answer = self.s.call('GET', '/api/profiles')
        self.assertEqual((status, answer['profiles'][0]['proxy']['password']), (200, 'pw-secret'))
        self.assertEqual(self.s.call('POST', '/api/session/login-code', {})[0], 200)
        self.assertEqual(self.s.call('POST', '/api/proxies/export', {'ids': ['px-1']})[1]['count'], 1)

    def test_locked_now_and_after_a_new_start(self):
        self.assertEqual(self.visit('POST', '/api/lock/now', {})[0], 409, 'no password, no lock')
        self.set_password()
        self.assertEqual(self.visit('POST', '/api/lock/now', {})[0], 200)
        self.assertEqual(self.visit('GET', '/api/profiles')[0], 401)
        self.visit('POST', '/login', 'password=' + urllib.parse.quote(WORD))
        self.assertEqual(self.visit('GET', '/api/profiles')[0], 200)
        self.s.stop()
        self.s.start()
        status, headers, _ = self.visit('GET', '/api/profiles/active')
        self.assertEqual((status, headers.get('x-ghostcore-locked')), (401, '1'))

    def test_removing_it_takes_the_password(self):
        self.set_password()
        status, _, answer = self.visit('POST', '/api/lock/password', {'old': 'wrong', 'new': ''})
        self.assertEqual((status, answer['error']), (400, 'This is not the password.'))
        self.assertEqual(self.s.call('POST', '/api/lock/password', {'new': ''})[0], 400, 'also for a script')
        self.assertTrue(os.path.isfile(os.path.join(self.s.app, 'password.json')))
        self.assertEqual(self.set_password('', WORD)['hasPassword'], False)
        self.assertFalse(os.path.exists(os.path.join(self.s.app, 'password.json')))

    def test_what_is_secret_is_asked_for_once_more(self):
        kept = self.visit('GET', '/api/proxies')[2]['proxies'][0]['password']
        secret = [('POST', '/api/proxy/password', {'password': kept}), ('POST', '/api/proxies/export', {'ids': ['px-1']}), ('POST', '/api/backup', {'filePassword': 'long enough'}),
                  ('GET', '/api/profiles/cookies/export?id=p-1', None), ('POST', '/api/lock/sure', {})]
        for method, path, body in secret:
            self.assertEqual(self.visit(method, path, body)[0], 200, f'{path}: nobody asks without a password')
        self.set_password()
        for method, path, body in secret:
            self.assertEqual(self.visit(method, path, body)[0], 200, f'{path}: it was typed in just now')
        # the server's idea of "just now" is over at once
        self.s.stop()
        with open(os.path.join(self.s.app, 'dashboard_lock.py'), 'a', encoding='utf-8') as f:
            f.write('\nFRESH_SECONDS = -1\n')
        self.s.start()
        self.visit('POST', '/login', 'password=' + urllib.parse.quote(WORD))
        for method, path, body in secret + [('POST', '/api/profiles/pack', {'id': 'p-1'})]:
            status, _, answer = self.visit(method, path, body)
            self.assertEqual((status, answer.get('ask')), (403, 'password'), path)
        self.assertEqual(self.visit('POST', '/api/backup', {})[0], 200, 'a backup without passwords has none in it')
        self.assertEqual(self.visit('GET', '/api/profiles')[0], 200)
        self.assertEqual(self.visit('POST', '/api/lock/confirm', {'entered': 'wrong'})[0], 400)
        self.assertEqual(self.visit('POST', '/api/lock/confirm', {'entered': WORD})[0], 200)

    def test_how_long_until_it_locks(self):
        left = lambda idle: self.visit('GET', '/api/profiles/active', headers={'X-GhostCore-Idle': idle})[2]['locksIn']
        self.assertIsNone(left('0'))
        self.set_password()
        self.assertEqual(self.visit('POST', '/api/settings', {'lockMinutes': 5})[2]['settings']['lockMinutes'], 5)
        self.assertIn(left('0'), (299, 300))
        for odd in ('-5', 'x', '1' * 40, '\u0663', ''):
            self.assertIn(left(odd.encode('utf-8').decode('latin-1')), range(290, 301), odd)
        self.assertEqual(self.visit('POST', '/api/settings', {'lockMinutes': 0})[0], 200)
        self.assertIsNone(left('0'))
        for wrong in (7, -1, True, '15', 1e9, None):
            self.assertEqual(self.visit('POST', '/api/settings', {'lockMinutes': wrong})[0], 400, wrong)

    def test_the_log_never_holds_it(self):
        self.set_password('a-very-special-word')
        self.visit('POST', '/login', 'password=another-special-word')
        self.visit('POST', '/api/lock/now', {})
        self.s.stop()
        text = self.s.file('ghostcore.log') + self.s.output()
        self.assertNotIn('special-word', text)
        self.assertIn('A wrong password was typed in', text)


class TheMenuOfTheIcon(unittest.TestCase):
    def words(self, **lock):
        profiles = [h.profile('p-1', 'Secret name'), h.profile('p-2', 'Other name')]
        stand_in = mock.Mock(**{f'{k}.return_value': v for k, v in lock.items()})
        with mock.patch.multiple(server, dash_lock=stand_in, load_profiles=lambda: profiles, running_processes={'p-1': {}}, _launching={}, sweep_closed_browsers=lambda: None, _last_used=lambda: {}):
            return [getattr(i, 'text', '') for i in server.icon_menu()]

    def test_locked_it_shows_no_names(self):
        words = self.words(is_open=False, is_set=True)
        self.assertEqual([w for w in words if w], ['Open the dashboard', 'Locked, one profile is open', 'Exit GhostCore'])

    def test_open_it_can_be_locked(self):
        self.assertIn('Lock the dashboard', self.words(is_open=True, is_set=True))
        self.assertIn('Secret name', self.words(is_open=True, is_set=True))
        self.assertNotIn('Lock the dashboard', self.words(is_open=True, is_set=False))


if __name__ == '__main__':
    unittest.main()

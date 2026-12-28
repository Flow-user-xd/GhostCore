"""report.py: the text behind "Copy a report" must not hold anything secret, and must still be of use."""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import report  # noqa: E402

PROFILES = [{'id': 'prof-1766', 'name': 'Shop Berlin', 'tags': ['Windows 11', 'RTX 4070', 'Kunde Meier'], 'startUrl': 'https://shop.example.com/login', 'notes': 'pays late',
             'proxy': {'enabled': True, 'ip': 'gate.seller.example', 'port': '7000', 'username': 'user-zone_abc', 'password': 'Pa$$w@rd!'}},
            {'id': 'prof-2', 'name': 'Mail', 'proxy': {'enabled': False}}]
PROXIES = [{'ip': '203.0.113.77', 'port': '8080', 'username': 'bob', 'password': 'geheim', 'name': 'Berlin fast one', 'exitIp': '198.51.100.9'}]
TOKEN = 'gc2_' + 'x' * 40


class Masking(unittest.TestCase):
    def setUp(self):
        with mock.patch.object(report.getpass, 'getuser', lambda: 'Anna'), mock.patch.object(report.os.path, 'expanduser', lambda p: '/x/annam'), mock.patch.object(report.socket, 'gethostname', lambda: 'ANNAS-PC'):
            self.mask = report.Mask(report.known_secrets(PROFILES, PROXIES, TOKEN))

    def test_nothing_that_is_stored_gets_through(self):
        text = ('Profile \'Shop Berlin\' (prof-1766, Kunde Meier, "pays late") starts https://shop.example.com/login over socks5://' + PROFILES[0]['proxy']['username'] + ':' + PROFILES[0]['proxy']['password'] + '@gate.seller.example:7000, '
                'Mail uses bob:geheim at 203.0.113.77 (Berlin fast one), came out at 198.51.100.9, token ' + TOKEN + r' C:\Users\Anna\Downloads on ANNAS-PC')
        got = self.mask(text, log=True)
        for secret in ('Shop Berlin', 'prof-1766', 'Meier', 'late', 'example', 'zone', 'Pa$$', 'rd!', 'bob', 'geheim', '203.0', 'fast one', '198.51', 'xxxx', 'Anna', 'ANNAS', 'Mail'):
            self.assertNotIn(secret, got)
        self.assertIn('[profile 1]', got)
        self.assertIn('[profile 2]', got)

    def test_a_password_is_masked_inside_of_something_too(self):
        self.assertNotIn('geheim', self.mask('url=xgeheimy&b=1'))
        self.assertEqual(self.mask('bobby and bob'), 'bobby and [login]')             # a login only where it stands alone

    def test_what_nobody_stored(self):
        for text, kept in (('a@b.example wrote', 'wrote'), ('it is 8.8.4.4 now', 'it is'), ('or 2001:db8::7 or [2001:db8::7]:443', 'or'), ('Proxy-Authorization: Basic dXNlcjpwYXNz', 'Basic [login]'),
                           ('http://me:pw@web.example.org:81/p?q=1 failed', 'failed'), ('key dGVzdHRlc3R0ZXN0dGVzdHRlc3R0ZXN0MTIz', 'key'), ('/home/anna/x and D:\\Users\\Anna\\x', '\\x')):
            got = self.mask(text)
            self.assertIn(kept, got)
            self.assertIn('[', got, text)
            for part in ('a@b', '8.8', 'db8', 'dXNl', 'pw@', 'example', 'dGVz', 'nna'):
                self.assertNotIn(part, got, text)

    def test_the_folder_of_the_person(self):
        self.assertEqual(self.mask(r'"C:\Users\Anna Maria\Downloads\GhostCore" and C:\Users\Bob'), r'"C:\Users\[user]\Downloads\GhostCore" and C:\Users\[user]')
        self.assertNotIn('annam', self.mask('folder of annam'))

    def test_what_helps_stays(self):
        for text in ('2026-12-28 15:22:18,123 [ERROR] x', 'Chromium 158.0.8127.88, Windows 10.0.26100', 'http://127.0.0.1:3000/x and ::1 and 0.0.0.0', 'http://leak.test/page', 'RTX 4070 on Windows 11',
                     "('Asia/Calcutta', 'Europe/Berlin')", '{"host/ipv4-private": 1}', '12:30:45:67', 'ANGLE (AMD, AMD Radeon(TM) Graphics (0x00001638) Direct3D11 vs_5_0 ps_5_0, D3D11)'):
            self.assertEqual(self.mask(text), text)

    def test_websites_in_the_log(self):
        self.assertEqual(self.mask('shop.somewhere.de:443 refused, see profiles.json, server.py and cdp_client.CdpError', log=True), '[website]:443 refused, see profiles.json, server.py and cdp_client.CdpError')

    def test_very_short_names_are_left_alone(self):
        mask = report.Mask({'a': '[profile 1]', 'ab': '[profile 2]'})
        self.assertEqual(mask('a cab ab'), 'a cab ab')


class TheLog(unittest.TestCase):
    def test_the_last_warnings_with_what_belongs_to_them(self):
        now = time.time()
        at = lambda hours: time.strftime('%Y-%m-%d %H:%M:%S,000', time.localtime(now - hours * 3600))
        lines = [f'{at(60)} [ERROR] too old', f'{at(5)} [INFO] nothing', f'{at(4)} [ERROR] it broke', 'Traceback:', '  File "x.py"', 'ValueError: 7', f'{at(3)} [INFO] fine', f'{at(2)} [WARNING] careful']
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'g.log')
            with open(path, 'w', encoding='utf-8') as f:
                f.write('\n'.join(lines))
            got = report.last_warnings(path, now)
            self.assertEqual([g.split('] ', 1)[1] for g in got], ['it broke\nTraceback:\n  File "x.py"\nValueError: 7', 'careful'])
            self.assertEqual(len(report.last_warnings(path, now, count=1)), 1)
            with open(path, 'a', encoding='utf-8') as f:
                f.write(f'\n{at(1)} [ERROR] start ' + 'z' * 5000 + ' the end')
            long = report.last_warnings(path, now)[-1]
            self.assertLess(len(long), 800)
            self.assertTrue(long.endswith('the end') and 'start' in long)
        self.assertEqual(report.last_warnings(os.path.join(folder, 'gone.log')), [])


class TheText(unittest.TestCase):
    CHECK = {'name': 'Shop Berlin', 'at': 1798452803, 'seconds': 12, 'claims': 'Windows 11, 4 threads',
             'result': {'ok': False, 'passed': 9, 'failed': 1, 'choices': ['No proxy.'], 'left_out': [],
                        'groups': [{'key': 'traces', 'title': 'No trace of GhostCore', 'passed': 9, 'failed': 1, 'good': ['a'], 'bad': [{'text': 'window holds the same names', 'detail': 'added: 203.0.113.77', 'advice': 'x'}],
                                    'notes': [{'text': 'parallel workers', 'detail': '4 at a time'}]}]}}

    def test_a_report(self):
        mask = report.Mask(report.known_secrets(PROFILES, PROXIES, TOKEN))
        text = report.text([('GhostCore', 'abc'), ('Profiles', '2')], mask, self.CHECK, ['2026-12-28 15:00:00,000 [WARNING] Shop Berlin at 203.0.113.77\nsecond line'], now=1798452900)
        for part in ('GhostCore: abc', 'Check of [profile 1]', '1 of 10 checks FAILED', 'WRONG No trace of GhostCore: 9 passed, 1 failed', 'FAILED  window holds the same names  ->  added: [address]', 'parallel workers  ->  4 at a time',
                     'Chosen in the profile', '[WARNING] [profile 1] at [address]\n      second line'):
            self.assertIn(part, text)
        self.assertNotIn('Not part of the check', text)

    def test_a_check_that_was_not_finished(self):
        text = report.text([], report.Mask({'Shop Berlin': '[profile 1]'}), {'name': 'Shop Berlin', 'at': 1798452803, 'seconds': 3, 'error': 'The window was closed.'})
        self.assertRegex(text, r'Check of \[profile 1\] \(.*, 3 s\): NOT FINISHED\. The window was closed\.')

    def test_without_a_check_and_without_warnings(self):
        text = report.text([('GhostCore', 'abc')], report.Mask())
        self.assertIn('  none', text)
        self.assertNotIn('Check of', text)


if __name__ == '__main__':
    unittest.main()

"""What GhostCore remembers about the use of profiles: traffic counters and the last address of every profile (activity.py), and the program's settings (app_settings.py).
Run: python -m unittest tests.test_activity -v"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import activity  # noqa: E402
import app_settings  # noqa: E402

PROXY = {'ip': '203.0.113.5', 'port': '1080', 'username': 'customer-4711', 'password': 'never-stored'}
BERLIN = {'ip': '203.0.113.7', 'countryCode': 'DE', 'country': 'Germany', 'city': 'Berlin', 'proxy': 'a:1'}
MUNICH = dict(BERLIN, ip='203.0.113.8', city='Munich')
PARIS = {'ip': '198.51.100.9', 'countryCode': 'FR', 'country': 'France', 'city': 'Paris', 'proxy': 'a:1'}
TOKYO = {'ip': '198.51.100.20', 'countryCode': 'JP', 'country': 'Japan', 'city': 'Tokyo', 'proxy': 'a:1'}


class InAFolder(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = os.path.join(self.folder.name, 'activity.json')

    def fresh(self):
        """A new start of GhostCore: only what is in the file is known."""
        return activity.Activity(self.path)


class Traffic(InAFolder):
    def test_a_proxy_is_known_by_its_address_and_a_fingerprint_of_the_user_name(self):
        key = activity.proxy_key(PROXY)
        self.assertRegex(key, r'^203\.0\.113\.5:1080#[0-9a-f]{12}$')
        self.assertNotEqual(key, activity.proxy_key(dict(PROXY, username='customer-4712')), 'two logins at one gateway are two counters')
        self.assertEqual(key, activity.proxy_key(dict(PROXY, password='x', type='HTTP', port=1080)), 'a corrected type or a new password is still the same proxy')
        self.assertEqual(activity.proxy_key({'ip': '[2001:DB8::1]', 'port': '8080'}), '[2001:db8::1]:8080')
        self.assertEqual(activity.proxy_key({'enabled': False}), '')

    def test_counts_per_profile_and_proxy_and_survives_a_restart(self):
        a, key = self.fresh(), activity.proxy_key(PROXY)
        a.add('p-1', key, 1000, 10)
        a.add('p-2', key, 500, 5)
        a.add('', key, 7, 3)                                       # a test of the proxy belongs to no profile
        a.save()
        b = self.fresh()
        self.assertEqual(b.traffic('profiles', 'p-1')['total'], [1000, 10])
        self.assertEqual((b.traffic('proxies', key)['total'], b.traffic('proxies', key)['month']), ([1507, 18], [1507, 18]))
        self.assertIsNone(b.traffic('profiles', 'p-3'))
        with open(self.path, encoding='utf-8') as f:
            text = f.read()
        self.assertNotIn('customer-4711', text)
        self.assertNotIn('never-stored', text)
        self.assertEqual(os.listdir(self.folder.name), ['activity.json'], 'no backups of a file that changes every minute')

    def test_a_new_month_starts_at_zero_and_the_total_goes_on(self):
        a = self.fresh()
        with mock.patch.object(activity.time, 'strftime', lambda form, *t: '2026-11'):
            a.add('p-1', '', 100, 1)
        with mock.patch.object(activity.time, 'strftime', lambda form, *t: '2026-12'):
            a.add('p-1', '', 20, 2)
            self.assertEqual((a.traffic('profiles', 'p-1')['month'], a.traffic('profiles', 'p-1')['total']), ([20, 2], [120, 3]))
        with mock.patch.object(activity.time, 'strftime', lambda form, *t: '2027-01'):
            self.assertEqual(a.traffic('profiles', 'p-1')['month'], [0, 0])

    def test_months_older_than_a_year_are_dropped(self):
        a = self.fresh()
        for i in range(20):
            with mock.patch.object(activity.time, 'strftime', lambda form, *t, i=i: '%d-%02d' % (2026 + i // 12, i % 12 + 1)):
                a.add('p-1', '', 1, 0)
        a.save()
        with open(self.path, encoding='utf-8') as f:
            entry = json.load(f)['profiles']['p-1']
        self.assertEqual((len(entry['months']), min(entry['months']), entry['total']), (activity.MONTHS_KEPT, '2026-08', [20, 0]))

    def test_many_connections_at_once_lose_nothing(self):
        a = self.fresh()

        def one():
            for _ in range(500):
                a.add('p-1', 'k', 3, 1)
        threads = [threading.Thread(target=one) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(a.traffic('profiles', 'p-1')['total'], [12000, 4000])

    def test_the_file_is_written_now_and_then_not_for_every_byte(self):
        a = self.fresh()
        a.add('p-1', 'k', 1, 1)
        a.save(force=False)
        self.assertGreater(json.load(open(self.path, encoding='utf-8'))['since'], 0, 'the beginning of the record is written at once')
        a.add('p-1', 'k', 5, 5)
        a.save(force=False)
        self.assertEqual(json.load(open(self.path, encoding='utf-8'))['profiles']['p-1']['total'], [1, 1])
        a._saved -= activity.SAVE_EVERY + 1
        a.save(force=False)
        self.assertEqual(json.load(open(self.path, encoding='utf-8'))['profiles']['p-1']['total'], [6, 6])
        changed = os.path.getmtime(self.path)
        a._saved -= activity.SAVE_EVERY + 1
        os.utime(self.path, (changed - 50, changed - 50))
        a.save(force=False)
        self.assertEqual(os.path.getmtime(self.path), changed - 50, 'nothing new: not written again')

    def test_without_a_file_nothing_is_read_or_written(self):
        a = activity.Activity(None)
        a.add('p-1', 'k', 5, 5)
        a.came_out('p-1', BERLIN)
        a.reset(everything=True)
        a.save()
        self.assertEqual((a.last_exit('p-1')['ip'], os.listdir(self.folder.name)), (BERLIN['ip'], []))

    def test_reset(self):
        a = self.fresh()
        for name in ('p-1', 'p-2'):
            a.add(name, 'k-' + name, 5, 5)
        a.reset(profiles=['p-1'], proxies=['k-p-2', 'not there'])
        self.assertEqual((set(a.all_traffic('profiles')), set(a.all_traffic('proxies'))), ({'p-2'}, {'k-p-1'}))
        a.add('p-1', '', 1, 0)
        self.assertEqual(a.traffic('profiles', 'p-1')['total'], [1, 0])
        a.came_out('p-1', BERLIN)
        a.reset(everything=True)
        self.assertEqual((a.all_traffic('profiles'), a.all_traffic('proxies')), ({}, {}))
        self.assertIsNotNone(a.last_exit('p-1'), 'the counters are something else than the addresses')

    def test_a_file_with_nonsense_in_it_does_no_harm(self):
        for text in ('', 'nonsense', '[]', '{"profiles": 5, "proxies": [1], "exits": "x"}',
                     '{"profiles": {"p": {"total": [1]}, "q": {"total": [-5, 2]}, "r": 7, "s": {"total": [true, 1]}, "good": {"total": [4, 2], "months": {"2026-12": "x"}, "since": "y"}}, "exits": {"p": {}, "q": 3}}'):
            with open(self.path, 'w', encoding='utf-8') as f:
                f.write(text)
            activity.store._REGISTRY.pop(os.path.abspath(self.path), None)
            a = self.fresh()
            self.assertLessEqual(set(a.all_traffic('profiles')), {'good'}, text)
            self.assertEqual(a.all_exits(), {})
            a.add('good', 'k', 1, 1)
            a.save()
            self.assertIsNotNone(self.fresh().traffic('profiles', 'good'))


class WhereProfilesComeOut(InAFolder):
    def test_the_first_start_says_nothing(self):
        self.assertEqual(activity.exit_change(None, BERLIN), ('', ''))
        self.assertEqual(activity.exit_change({}, BERLIN), ('', ''))

    def test_the_same_address_is_no_change_whatever_a_lookup_service_calls_the_place(self):
        self.assertEqual(activity.exit_change(BERLIN, dict(BERLIN, countryCode='AT', country='Austria')), ('', ''))
        six = dict(BERLIN, ip='2001:db8:1:2::10')
        self.assertEqual(activity.exit_change(six, dict(six, ip='2001:db8:1:2:ffff::99', countryCode='FR')), ('', ''), 'one IPv6 connection has many addresses')
        self.assertEqual(activity.exit_change(six, dict(six, ip='2001:db8:1:3::10'))[0], 'address')

    def test_another_country(self):
        kind, text = activity.exit_change(dict(BERLIN, at=time.time()), PARIS)
        self.assertEqual(kind, 'country')
        for part in ('Paris, France (198.51.100.9)', 'Berlin, Germany (203.0.113.7)', 'today at', 'security check'):
            self.assertIn(part, text)
        self.assertNotIn('new proxy', text)
        self.assertIn('with its new proxy', activity.exit_change(BERLIN, dict(PARIS, proxy='b:2'))[1])

    def test_another_address_in_the_same_country(self):
        kind, text = activity.exit_change(BERLIN, MUNICH)
        self.assertEqual(kind, 'address')
        self.assertIn('203.0.113.8', text)
        self.assertEqual(activity.exit_change(BERLIN, dict(MUNICH, proxy='b:2')), ('', ''), 'the person has just given it another proxy')

    def test_a_rotating_proxy_is_mentioned_once_and_a_steady_one_again_after_it_was_steady(self):
        a, said = self.fresh(), []
        for place in (BERLIN, MUNICH, dict(BERLIN, ip='203.0.113.9'), dict(BERLIN, ip='203.0.113.10'), dict(BERLIN, ip='203.0.113.10'), MUNICH):
            before = a.last_exit('p-1')
            kind = activity.exit_change(before, place)[0]
            said.append(bool(kind) and not activity.changes_all_the_time(before, kind))
            a.came_out('p-1', place)
        self.assertEqual(said, [False, True, False, False, False, True])

    def test_a_proxy_that_changes_the_country_all_the_time_is_mentioned_twice(self):
        a, said = self.fresh(), []
        for place in (BERLIN, PARIS, TOKYO, BERLIN, PARIS, PARIS, TOKYO):
            before = a.last_exit('p-1')
            kind = activity.exit_change(before, place)[0]
            said.append(bool(kind) and not activity.changes_all_the_time(before, kind))
            a.came_out('p-1', place)
        self.assertEqual(said, [False, True, True, False, False, False, True])

    def test_profiles_at_one_address(self):
        a = self.fresh()
        with mock.patch.object(activity.time, 'time', lambda: 1e9):
            a.came_out('long ago', BERLIN)
        a.came_out('p-1', BERLIN)
        a.came_out('p-2', PARIS)
        self.assertEqual([name for name, _at in a.same_exit('p-3', BERLIN['ip'])], ['p-1'])
        self.assertEqual(a.same_exit('p-1', BERLIN['ip']), [], 'a profile shares nothing with itself')
        text = activity.shared_exit(BERLIN['ip'], [('Shop', time.time(), True), ('Second', time.time(), False), ('C', time.time(), False), ('D', 1, False), ('E', 1, False)])
        for part in ('203.0.113.7', '"Shop" (open now)', '"Second" (last start today at', 'and 2 more'):
            self.assertIn(part, text)
        self.assertNotIn('"D"', text)

    def test_deleted_profiles_are_forgotten(self):
        a = self.fresh()
        for name in ('p-1', 'p-2', 'p-3'):
            a.add(name, 'k', 1, 1)
            a.came_out(name, BERLIN)
        a.forget(['p-1'])
        a.keep_only(['p-3', 'new'])
        b = self.fresh()
        self.assertEqual((set(b.all_traffic('profiles')), set(b.all_exits()), set(b.all_traffic('proxies'))), ({'p-3'}, {'p-3'}, {'k'}))
        b.forget_exits()
        self.assertEqual((self.fresh().all_exits(), set(self.fresh().all_traffic('profiles'))), ({}, {'p-3'}))

    def test_days_in_words(self):
        now = time.time()
        self.assertRegex(activity.when(now), r'^today at \d\d:\d\d$')
        self.assertRegex(activity.when(1766500000), r'^on 23 Dec 2025$')


class Settings(InAFolder):
    def test_defaults_changes_and_a_restart(self):
        path = os.path.join(self.folder.name, 'settings.json')
        s = app_settings.Settings(path)
        self.assertEqual((s.get('engineCheck'), s.get('askCountryChange')), (True, False))
        self.assertTrue(s.change({'askCountryChange': True})['askCountryChange'])
        again = app_settings.Settings(path)
        self.assertEqual((again.get('askCountryChange'), again.get('engineCheck')), (True, True))

    def test_nothing_unknown_and_nothing_of_the_wrong_type_gets_in(self):
        s = app_settings.Settings(os.path.join(self.folder.name, 'settings.json'))
        for bad in ({}, None, {'nope': 1}, {'engineCheck': 'yes'}, {'engineCheck': 1}, {'engineLaterUntil': True}, {'engineLaterUntil': -1}, {'engineLater': 5}, {'engineCheck': False, 'nope': 1}):
            with self.assertRaises(ValueError, msg=bad):
                s.change(bad)
        self.assertEqual(s.all(), app_settings.DEFAULTS)

    def test_a_file_changed_by_hand(self):
        path = os.path.join(self.folder.name, 'settings.json')
        with open(path, 'w', encoding='utf-8') as f:
            json.dump({'engineCheck': 'no', 'warnSharedExit': False, 'evil': '<script>', 'engineLater': 'x' * 500}, f)
        known = app_settings.Settings(path).all()
        self.assertEqual((known['engineCheck'], known['warnSharedExit'], 'evil' in known, len(known['engineLater'])), (True, False, False, app_settings.TEXT_LIMIT))


if __name__ == '__main__':
    unittest.main()

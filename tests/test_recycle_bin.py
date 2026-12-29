"""The recycle bin: a deleted profile can be brought back for 30 days, with everything its browser stored, and "for good" means for good.

Run: python -m unittest tests.test_recycle_bin -v"""
import json
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server  # noqa: E402
import server_harness as h  # noqa: E402

DAY = 86400


def proxied(word='pw-secret'):
    return {'enabled': True, 'type': 'SOCKS5', 'ip': '203.0.113.5', 'port': '1080', 'username': 'bob', 'password': word}


class WithServer(unittest.TestCase):
    def setUp(self):
        self.s = h.Server(profiles=[h.profile('p-1', 'One', proxied(), notes='mine'), h.profile('p-2', 'Two'), h.profile('p-3', 'Three', throwAway=True)])
        self.addCleanup(self.s.close)
        self.home = os.path.join(self.s.tmp, 'GhostCoreProfiles')

    def folder(self, name):
        path = os.path.join(self.home, name, 'Default')
        os.makedirs(path)
        with open(os.path.join(path, 'Cookies'), 'wb') as f:
            f.write(b'x' * 2 * 1024 * 1024)
        return os.path.join(self.home, name)

    def ids(self):
        return [p['id'] for p in self.s.call('GET', '/api/profiles')[1]['profiles']]

    def binned(self):
        return {p['id']: p for p in self.s.call('GET', '/api/profiles/bin')[1]['profiles']}

    def delete(self, *ids, erase=False):
        return self.s.call('POST', '/api/profiles/delete', {'ids': list(ids), 'erase': erase})


class DeletingAndBringingBack(WithServer):
    def test_everything_comes_back(self):
        one = self.folder('p-1_one')
        before = next(p for p in self.s.call('GET', '/api/profiles')[1]['profiles'] if p['id'] == 'p-1')
        status, answer = self.delete('p-1')
        self.assertEqual((status, [p['id'] for p in answer['profiles']], answer['binned']), (200, ['p-2', 'p-3'], 1))
        found = self.binned()['p-1']
        self.assertEqual((found['name'], found['megabytes'], found['erasedAt'] - found['deletedAt']), ('One', 2.0, 30 * DAY))
        self.assertLess(abs(found['deletedAt'] - time.time()), 20)
        self.assertEqual(self.s.call('GET', '/api/profiles/leftovers')[1]['folders'], [], 'its folder is not left over')
        self.assertEqual(self.s.call('POST', '/api/profiles/launch', {'id': 'p-1'})[0], 404)
        status, answer = self.s.call('POST', '/api/profiles/bin/restore', {'ids': ['p-1', 'p-77']})
        self.assertEqual((status, answer['restored'], answer['binned'], self.ids()), (200, ['p-1'], 0, ['p-1', 'p-2', 'p-3']))
        after = next(p for p in answer['profiles'] if p['id'] == 'p-1')
        self.assertEqual((after['notes'], after['proxy']['password'], after['hardware'], after['name']), ('mine', 'pw-secret', before['hardware'], 'One'))
        self.assertTrue(os.path.isfile(os.path.join(one, 'Default', 'Cookies')))
        self.assertEqual(self.s.call('POST', '/api/profiles/bin/restore', {'ids': ['p-1']})[0], 404)

    def test_erased_for_good_at_once(self):
        one = self.folder('p-1_one')
        self.s.call('POST', '/api/profiles/update', {'upsert': [h.profile('p-2', 'Two again')]})                       # (now the backups know them)
        self.assertIn('One', self.s.file('profiles.json.bak'))
        status, answer = self.delete('p-1', erase=True)
        self.assertEqual((status, answer['binned'], self.binned(), os.path.exists(one)), (200, 0, {}, False))
        for name in ('profiles.json', 'profiles.json.bak', os.path.join('backups', os.listdir(os.path.join(self.s.app, 'backups'))[0])):
            self.assertNotIn('"One"', self.s.file(name), name)
            self.assertIn('Two', self.s.file(name), name)

    def test_erased_for_good_from_the_bin(self):
        one, two = self.folder('p-1_one'), self.folder('p-2_two')
        self.delete('p-1', 'p-2')
        status, answer = self.s.call('POST', '/api/profiles/bin/erase', {'ids': ['p-1', 'p-3', 'nobody']})
        self.assertEqual((status, answer, set(self.binned())), (200, {'success': True, 'notErased': [], 'binned': 1}, {'p-2'}))
        self.assertEqual((os.path.exists(one), os.path.exists(two)), (False, True))
        self.assertNotIn('"One"', self.s.file('recycle_bin.json') + self.s.file('profiles.json') + self.s.file('profiles.json.bak'))
        self.assertEqual(self.ids(), ['p-3'], 'the list is not touched')
        for bad in ({}, {'ids': []}, {'ids': ['../x']}, {'ids': 'p-2'}):
            self.assertEqual(self.s.call('POST', '/api/profiles/bin/erase', bad)[0], 400, bad)

    def test_throw_away_profiles_never_go_there(self):
        three = self.folder('p-3_three')
        self.assertEqual(self.delete('p-3')[1]['binned'], 0)
        self.assertEqual((os.path.exists(three), self.binned()), (False, {}))

    def test_whatever_leaves_the_list_is_kept(self):
        """Also when the whole list is replaced (a backup is restored), or a script takes one out."""
        self.s.call('POST', '/api/profiles/save', {'profiles': [h.profile('p-2', 'Two'), h.profile('p-9', 'Nine')]})
        self.assertEqual(set(self.binned()), {'p-1'}, 'and a throw-away profile is not')
        self.s.call('POST', '/api/profiles/update', {'remove': ['p-9']})
        self.assertEqual(set(self.binned()), {'p-1', 'p-9'})
        self.s.call('POST', '/api/profiles/save', {'profiles': [h.profile('p-1', 'One from the backup'), h.profile('p-2', 'Two')]})
        self.assertEqual(set(self.binned()), {'p-9'}, 'one that comes back into the list by another way leaves the bin')

    def test_the_counters_stay_until_it_is_erased(self):
        with open(os.path.join(self.s.app, 'activity.json'), 'w', encoding='utf-8') as f:
            json.dump({'since': 1690000000, 'used': {pid: {'opened': 1700000000, 'closed': 0, 'times': 3} for pid in ('p-1', 'p-2')}}, f)
        self.s.stop()
        self.s.start()
        used = lambda: self.s.call('GET', '/api/activity')[1]['used'].get('p-1')
        self.assertEqual(used(), 1700000000)
        self.delete('p-1')
        self.s.call('POST', '/api/profiles/save', {'profiles': [h.profile('p-2', 'Two')]})
        self.s.call('POST', '/api/profiles/bin/restore', {'ids': ['p-1']})
        self.assertEqual(used(), 1700000000)
        self.delete('p-1')
        self.s.call('POST', '/api/profiles/bin/erase', {'ids': ['p-1']})
        self.assertIsNone(used())

    def test_a_profile_from_another_pc_does_not_take_its_place(self):
        """Without a folder the id looks free."""
        self.delete('p-1')
        with mock.patch.object(server.erasing, 'binned_ids', lambda: {'p-1'}), mock.patch.object(server, 'load_profiles', lambda: []):
            record = {'id': 'p-1', 'name': 'One'}
            server.moving._place_for(record)
        self.assertNotEqual(record['id'], 'p-1')
        self.assertEqual(record['fingerprintSeed'], 'p-1', 'it keeps its noise')

    def test_a_broken_file_harms_nobody(self):
        self.delete('p-1')
        entries = json.loads(self.s.file('recycle_bin.json'))
        for text in ('{', '{"a": 1}', 'null', json.dumps([1, None, {}, {'profile': 5}, {'profile': {'id': '../../x'}}, {'deletedAt': 'soon', 'profile': entries[0]['profile']}])):
            self.s.stop()
            with open(os.path.join(self.s.app, 'recycle_bin.json'), 'w', encoding='utf-8') as f:
                f.write(text)
            self.s.start()
            self.assertEqual(self.s.call('GET', '/api/profiles/bin')[0], 200, text)
            self.assertEqual(self.ids(), ['p-2', 'p-3'], text)
        self.assertEqual(set(self.binned()), {'p-1'})
        self.assertGreater(self.binned()['p-1']['deletedAt'], time.time() - 60, 'without a proper date the 30 days start now')

    def test_the_password_is_not_in_the_file(self):
        """Sealed like the ones in the list; here, without Windows, that means: whatever protect_all makes of it."""
        self.delete('p-1')
        with open(server.erasing.__file__, encoding='utf-8') as f:
            self.assertIn('_bin_store.write(secure_store.protect_all(fresh + kept)', f.read())


class AfterThirtyDays(unittest.TestCase):
    def setUp(self):
        self.now, self.erased, self.dropped, self.listed = 2_000_000_000, [], [], set()
        old = lambda pid, days: {'deletedAt': self.now - days * DAY, 'profile': {'id': pid, 'name': pid.upper()}}
        self.entries = [old('new', 1), old('nearly', 29.9), old('old', 30.1), old('busy', 40), old('back', 50), old('empty', 60)]

        def erase(path):
            if path == 'busy':
                raise OSError('its browser is still open')
            if path == 'empty':
                raise ValueError('this folder does not look like browser data')
            self.erased.append(path)
        for name, value in {'_bin_entries': lambda: list(self.entries), 'erase_browser_data': erase, 'get_profile_user_data_dir': lambda pid: pid, '_profile_ids': lambda: {'back'},
                            '_change_bin': lambda add=(), drop=(): self.dropped.extend(drop), 'forget_for_good': lambda ids: None}.items():
            p = h.patched(**{name: value})
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(server.time, 'time', lambda: self.now)
        p.start()
        self.addCleanup(p.stop)

    def test_only_old_ones_are_erased(self):
        server.erasing.empty_old_bin()
        self.assertEqual(self.erased, ['old'])
        self.assertEqual(sorted(self.dropped), ['back', 'empty', 'old'], 'one that is open stays for the next try; one that is in the list again keeps its data')

    def test_a_wrong_clock_in_the_past_erases_nothing(self):
        self.now -= 4000 * DAY
        server.erasing.empty_old_bin()
        self.assertEqual((self.erased, self.dropped), ([], []))


if __name__ == '__main__':
    unittest.main()

"""Throw-away profiles: good for one visit, erased with everything GhostCore has about them when their browser is closed, by whomever and whenever.
The second half starts real browsers.  Run: python -m unittest tests.test_throw_away -v      (needs Chromium on Linux: GHOSTCORE_TEST_CHROMIUM)"""
import json
import os
import signal
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
import cdp_client  # noqa: E402
import server  # noqa: E402
import store  # noqa: E402
import server_harness as h  # noqa: E402
from server_harness import Server, need_browser, profile  # noqa: E402
from test_round_one import OwnFiles  # noqa: E402

SECRET = 'a-note-nobody-may-find'


def once(pid, **more):
    return profile(pid, more.pop('name', 'One visit'), throwAway=True, notes=SECRET, **more)


def until(look, seconds=20):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if look():
            return True
        time.sleep(0.1)
    return bool(look())


class Copies(unittest.TestCase):
    """store.scrub(): the backups of a list forget what the list was promised to forget."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, 'profiles.json')
        self.store = store.JsonStore(self.path)
        for names in (['a'], ['a', 'x'], ['a', 'x', 'b'], ['a', 'b']):
            self.store.write([{'id': n} for n in names])

    def copies(self):
        out = {}
        for folder, _dirs, files in os.walk(os.path.dirname(self.path)):
            for name in files:
                with open(os.path.join(folder, name), encoding='utf-8') as f:
                    out[name] = f.read()
        return out

    @staticmethod
    def without_x(data):
        return [d for d in data if d['id'] != 'x'] if any(d['id'] == 'x' for d in data) else None

    def test_every_copy_forgets_it_and_keeps_the_rest(self):
        self.assertIn('"x"', self.copies()['profiles.json.bak'])
        self.assertEqual(self.store.scrub(self.without_x), [])
        after = self.copies()
        self.assertGreaterEqual(len(after), 4, sorted(after))
        self.assertFalse([n for n, text in after.items() if '"x"' in text])
        self.assertEqual(json.loads(after['profiles.json.bak']), [{'id': 'a'}, {'id': 'b'}])
        self.assertEqual(self.store.read(), [{'id': 'a'}, {'id': 'b'}])

    def test_the_daily_copies_too(self):
        folder = os.path.join(os.path.dirname(self.path), store.DAILY_FOLDER)
        os.makedirs(folder, exist_ok=True)
        for name, data in (('profiles-2026-12-01.json', [{'id': 'x'}, {'id': 'c'}]), ('proxies-2026-12-01.json', [{'id': 'x'}])):
            with open(os.path.join(folder, name), 'w', encoding='utf-8') as f:
                json.dump(data, f)
        self.store.scrub(self.without_x)
        self.assertEqual(json.loads(self.copies()['profiles-2026-12-01.json']), [{'id': 'c'}])
        self.assertIn('"x"', self.copies()['proxies-2026-12-01.json'], 'a copy of another list is not touched')

    def test_a_damaged_copy_does_no_harm(self):
        with open(self.path + '.bak.1', 'w', encoding='utf-8') as f:
            f.write('{"x"')
        self.assertEqual(self.store.scrub(self.without_x), [])
        self.assertNotIn('"x"', self.copies()['profiles.json.bak'])


class Rules(OwnFiles):
    """The decisions, without a browser: a profile list in memory, folders on the disk."""

    def setUp(self):
        super().setUp()
        self.profiles[:] = [once('p-1'), profile('p-2', 'Ordinary')]
        self.stored = mock.Mock()
        self.stored.read = lambda default=None: self.profiles
        self.data = os.path.join(self.folder, 'data')
        for pid in ('p-1', 'p-2'):
            os.makedirs(os.path.join(self.data, pid, 'Default'))
        for name, value in (('_profiles_store', self.stored), ('PROFILES_BASE_DIR', self.data), ('get_profile_user_data_dir', lambda pid: os.path.join(self.data, pid)), ('_doomed', {}),
                            ('update_profiles', self.update),
                            ('launch_errors', {})):
            patch = h.patched(**{name: value})
            patch.start()
            self.addCleanup(patch.stop)

    def update(self, upsert=(), remove=(), position='start', for_good=()):
        self.assertEqual(set(remove), set(for_good), 'never into the recycle bin')
        self.profiles[:] = [p for p in self.profiles if p['id'] not in remove]

    def left(self):
        return [p['id'] for p in self.profiles], sorted(os.listdir(self.data))

    def test_closed_is_erased_and_the_others_are_left_alone(self):
        self.activity.opened('p-1')
        self.activity.add('p-1', 'k', 5, 5)
        server.erasing.throw_away('p-1')
        self.assertTrue(until(lambda: not server.erasing._doomed))
        server.erasing.throw_away('p-2')
        self.assertEqual(self.left(), (['p-2'], ['p-2']))
        self.assertEqual((self.activity.all_used(), self.activity.all_traffic('profiles')), ({}, {}))
        self.assertEqual(self.stored.scrub.call_count, 1)

    def test_a_browser_that_ends_starts_it(self):
        server.running_processes['p-1'] = {'id': 'p-1', 'pid': 1, 'port': None, 'line': None, 'bridge': None, 'user_data_dir': os.path.join(self.data, 'p-1')}
        server._forget_process('p-1')
        self.assertTrue(until(lambda: self.left() == (['p-2'], ['p-2'])))

    def test_kept_in_time(self):
        self.profiles[0].pop('throwAway')
        self.assertTrue(server.erasing.erase_throw_away('p-1'))
        self.assertEqual(self.left(), (['p-1', 'p-2'], ['p-1', 'p-2']))

    def test_one_that_is_open_again_stays_until_it_is_closed(self):
        server.running_processes['p-1'] = {'id': 'p-1'}
        self.assertTrue(server.erasing.erase_throw_away('p-1'))
        self.assertEqual(self.left()[0], ['p-1', 'p-2'])

    def test_a_file_in_use_is_tried_again_and_the_person_hears_about_it(self):
        with mock.patch.object(server.erasing, 'erase_browser_data', side_effect=PermissionError(13, 'Permission denied')):
            self.assertFalse(server.erasing.erase_throw_away('p-1'))
        self.assertGreater(server.erasing._doomed['p-1'], time.time())
        said = server.launch_errors['p-1']
        self.assertIn('Permission denied', said['text'])
        self.assertTrue(said['erase'])
        self.assertEqual(self.left()[0], ['p-1', 'p-2'], 'an entry whose data is still there stays visible')
        with self.assertRaises(server.api.ApiError) as refused, mock.patch.object(server, 'get_chrome_executable', lambda: 'chrome'), mock.patch.object(server, '_repair_profiles'), \
                mock.patch.object(server, '_host'), mock.patch.object(server.host_info, 'start_background'):
            server.api.api_launch(None, {'id': 'p-1'})
        self.assertIn('being erased', str(refused.exception))
        self.assertNotIn('p-1', server._launching)
        self.assertTrue(server.erasing.erase_throw_away('p-1'))
        self.assertEqual((self.left(), server.launch_errors, server.erasing._doomed), ((['p-2'], ['p-2']), {}, {}))

    def test_at_the_start_only_those_that_were_opened(self):
        self.profiles.append(once('p-3'))
        self.profiles.append(once('p-4'))
        os.makedirs(os.path.join(self.data, 'p-3', 'Default'))                      # (cookies were brought in, but nobody opened it yet)
        os.makedirs(os.path.join(self.data, 'p-4', 'Default'))
        with mock.patch.object(server.cdp_client, 'read_runtime_marker', lambda folder: {'port': 1} if folder.endswith('p-4') else {}):       # open when the PC went off
            self.activity.opened('p-1')
            self.activity.opened('p-2')
            server.erasing.erase_closed_throw_aways()
            self.assertTrue(until(lambda: not server.erasing._doomed))
        self.assertEqual(self.left(), (['p-2', 'p-3'], ['p-2', 'p-3']))

    def test_it_is_no_profile_to_take_along(self):
        with self.assertRaises(server.api.ApiError) as refused:
            server.api.api_pack(None, {'id': 'p-1'})
        self.assertIn('Keep this profile', str(refused.exception))
        with self.assertRaises(server.api.ApiError) as refused:
            server.api._profile_from_query(mock.Mock(query={'id': 'p-1'}))
        self.assertIn('erases it afterwards', str(refused.exception))
        self.assertNotIn('throwAway', server.moving._MOVED_KEYS, 'one that is brought in is an ordinary profile')

    def test_only_a_clear_yes_counts(self):
        for value in (1, 'true', 'yes', {}, None, False):
            self.assertNotIn('throwAway', server.api_input._checked_profiles([dict(profile('p-9'), throwAway=value)])[0], value)
        self.assertIs(server.api_input._checked_profiles([once('p-9')])[0]['throwAway'], True)

    def test_tidying_up_leaves_what_is_being_erased_right_now(self):
        for name in ('_erasing_old', '_erasing_mine'):
            os.makedirs(os.path.join(self.data, name))
        with mock.patch.object(server.erasing, '_passing', {'_erasing_mine'}):
            server.erasing.tidy_profiles_folder()
        self.assertEqual(sorted(os.listdir(self.data)), ['_erasing_mine', 'p-1', 'p-2'])


class RealBrowsers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        need_browser()

    def traces(self, s, *words):
        """Every file in the home folder of this server that holds one of these words or lies in a folder named like that, apart from the log."""
        found = []
        for folder, _dirs, files in os.walk(s.tmp):
            for name in files:
                if name.endswith(('.log', '.py')) or name == 'out.txt':
                    continue
                try:
                    with open(os.path.join(folder, name), 'rb') as f:
                        data = f.read()
                except OSError:
                    continue
                found += [(os.path.join(folder, name), w) for w in words if w.encode() in data or w in folder]
        return found

    @staticmethod
    def browser_of(folder):
        return cdp_client.read_runtime_marker(folder)['pid']

    def ids(self, s):
        return [p['id'] for p in s.call('GET', '/api/profiles')[1]['profiles']]

    def open(self, s, pid):
        answer = s.call('POST', '/api/profiles/launch', {'id': pid})[1]
        active = s.wait_active([pid])
        self.assertIn(pid, active['activePids'], active)
        return answer['userDataDir']

    def test_closing_the_window_erases_everything(self):
        with Server(profiles=[once('visit-1', startUrl='about:blank'), profile('p-2', 'Ordinary')], browser=True) as s:
            s.call('POST', '/api/profiles/update', {'upsert': [once('visit-1', startUrl='about:blank')]})
            folder = self.open(s, 'visit-1')
            self.assertTrue(os.path.isdir(os.path.join(folder, 'Default')))
            self.assertIn('visit-1', s.call('GET', '/api/activity')[1]['used'])
            self.assertEqual({w for _file, w in self.traces(s, 'visit-1', SECRET)}, {'visit-1', SECRET}, 'while it is open there is something to find')
            pid = self.browser_of(folder)
            os.kill(pid, signal.SIGTERM)                                            # as if the person had closed the window
            self.assertTrue(until(lambda: self.ids(s) == ['p-2']), s.output()[-1500:])
            self.assertFalse(os.path.exists(folder))
            self.assertFalse([n for n in os.listdir(os.path.dirname(folder)) if n.startswith('_erasing_')])
            self.assertEqual(self.traces(s, 'visit-1', SECRET), [])
            self.assertEqual(s.call('GET', '/api/activity')[1]['used'], {})

    def test_stop_and_keep(self):
        with Server(profiles=[once('visit-1'), once('visit-2')], browser=True) as s:
            first = self.open(s, 'visit-1')
            self.assertEqual(s.call('POST', '/api/profiles/stop', {'id': 'visit-1'})[1]['outcome'], 'graceful')
            self.assertTrue(until(lambda: self.ids(s) == ['visit-2']), s.output()[-1500:])
            self.assertFalse(os.path.exists(first))
            second = self.open(s, 'visit-2')
            s.call('POST', '/api/profiles/update', {'upsert': [{k: v for k, v in once('visit-2').items() if k != 'throwAway'}]})       # "Keep this profile", while it is open
            s.call('POST', '/api/profiles/stop', {'id': 'visit-2'})
            time.sleep(1.5)
            self.assertEqual(self.ids(s), ['visit-2'])
            self.assertTrue(os.path.isdir(second))

    def test_closed_while_ghostcore_did_not_run(self):
        with Server(profiles=[once('visit-1'), once('visit-2')], browser=True) as s:
            folder = self.open(s, 'visit-1')
            pid = self.browser_of(folder)
            s.stop()
            s.start()
            self.assertIn('visit-1', s.wait_active(['visit-1'])['activePids'], 'it is taken over, not erased')
            s.stop(kill=True)
            os.kill(pid, signal.SIGTERM)
            until(lambda: not os.path.exists(f'/proc/{pid}'))
            self.assertTrue(os.path.isdir(folder))
            s.start()
            self.assertTrue(until(lambda: self.ids(s) == ['visit-2']), s.output()[-1500:])
            self.assertFalse(os.path.exists(folder))
            self.assertEqual(self.traces(s, 'visit-1'), [])

    def test_deleting_one_by_hand_takes_its_data_along(self):
        with Server(profiles=[once('visit-1'), profile('p-2', 'Ordinary')], browser=True) as s:
            folder = self.open(s, 'visit-1')
            answer = s.call('POST', '/api/profiles/delete', {'ids': ['visit-1'], 'erase': False})[1]
            self.assertEqual(answer['notErased'], [])
            self.assertEqual([p['id'] for p in answer['profiles']], ['p-2'])
            self.assertFalse(os.path.exists(folder))
            self.assertEqual(self.traces(s, 'visit-1', SECRET), [])

    def test_the_end_of_ghostcore_waits_for_it(self):
        with Server(profiles=[once('visit-1')], browser=True) as s:
            folder = self.open(s, 'visit-1')
            s.call('POST', '/api/system/exit', {'close': True})
            s.proc.wait(40)
            self.assertFalse(os.path.exists(folder))
            self.assertEqual(json.loads(s.file('profiles.json')), [])
            self.assertEqual(self.traces(s, 'visit-1', SECRET), [])


if __name__ == '__main__':
    unittest.main()

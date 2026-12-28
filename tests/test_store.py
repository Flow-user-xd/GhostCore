"""JsonStore: atomic writes, rotating backups, recovery from a damaged file, concurrent writers.
Run: python -m unittest discover -s tests -v"""
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import store  # noqa: E402


class JsonStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='gc_store_')
        self.path = os.path.join(self.tmp, 'data.json')
        self.s = store.JsonStore(self.path)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def load(path):
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)

    def names(self):
        return sorted(os.listdir(self.tmp))

    def test_missing_file_returns_default(self):
        self.assertEqual(self.s.read([1]), [1])
        self.assertIsNone(self.s.read())

    def test_round_trip_and_unicode(self):
        data = {'name': 'Kaffee ☕ 日本', 'n': [1, 2, 3]}
        self.s.write(data)
        self.assertEqual(self.s.read(), data)
        self.assertEqual(self.load(self.path), data)

    def test_no_temp_files_left_behind(self):
        for i in range(5):
            self.s.write({'i': i})
        self.assertFalse([n for n in self.names() if n.endswith('.tmp')])

    def test_unserialisable_data_leaves_the_file_untouched(self):
        self.s.write({'ok': 1})
        with self.assertRaises(TypeError):
            self.s.write({'bad': object()})
        self.assertEqual(self.s.read(), {'ok': 1})
        self.assertFalse([n for n in self.names() if n.endswith('.tmp')])

    def test_backups_rotate_and_hold_older_versions(self):
        for i in range(5):
            self.s.write({'v': i})
        self.assertEqual(self.load(self.path)['v'], 4)
        self.assertEqual(self.load(self.path + '.bak')['v'], 3)
        self.assertEqual(self.load(self.path + '.bak.1')['v'], 2)
        self.assertEqual(self.load(self.path + '.bak.2')['v'], 1)
        self.assertFalse(os.path.exists(self.path + '.bak.3'))

    def test_identical_write_does_not_churn_backups(self):
        self.s.write({'v': 1})
        self.s.write({'v': 2})
        before = self.load(self.path + '.bak')
        for _ in range(4):
            self.s.write({'v': 2})
        self.assertEqual(self.load(self.path + '.bak'), before)
        self.assertFalse(os.path.exists(self.path + '.bak.1'))

    def test_damaged_file_is_quarantined_and_backup_restored(self):
        self.s.write({'v': 1})
        self.s.write({'v': 2})
        with open(self.path, 'w') as f:
            f.write('{"v": 2, "broken')
        self.s = store.JsonStore(self.path)                                   # a new start of GhostCore: only the files are left
        self.assertEqual(self.s.read({'default': True}), {'v': 1})
        self.assertTrue([n for n in self.names() if '.corrupt-' in n])      # kept for inspection, taken out of the way
        self.assertEqual(self.load(self.path), {'v': 1})                       # the backup is the main file again ...
        self.assertEqual(self.s.read({'default': True}), {'v': 1})             # ... so the second read says the same as the first

    def test_damaged_file_never_enters_the_backup_chain(self):
        self.s.write({'v': 1})
        self.s.write({'v': 2})
        with open(self.path, 'w') as f:
            f.write('garbage')
        self.s.write({'v': 3})                                    # writing over a damaged file
        for suffix in ('.bak', '.bak.1', '.bak.2'):
            p = self.path + suffix
            if os.path.exists(p):
                self.load(p)                                              # every backup must still parse

    def test_damaged_file_without_backup_returns_default(self):
        with open(self.path, 'w') as f:
            f.write('not json')
        self.assertEqual(self.s.read({'default': True}), {'default': True})

    def test_update_is_read_modify_write(self):
        self.s.write({'n': 0})
        result = self.s.update(lambda d: {**d, 'n': d['n'] + 1}, {'n': 0})
        self.assertEqual(result, {'n': 1})
        self.assertEqual(self.s.read(), {'n': 1})

    def test_update_can_mutate_in_place(self):
        self.s.write([1])
        self.s.update(lambda d: d.append(2), [])
        self.assertEqual(self.s.read(), [1, 2])

    def test_concurrent_updates_lose_nothing(self):
        self.s.write({'n': 0})

        def bump():
            for _ in range(15):
                self.s.update(lambda d: {'n': d['n'] + 1}, {'n': 0})

        threads = [threading.Thread(target=bump) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(self.s.read()['n'], 90)

    # ---- wave 4: a locked, missing or repeatedly read file -------------------------------------------------------------
    def _lock_main(self, times):
        """The next `times` reads of the main file fail the way they do on Windows while another program holds it."""
        real, left = store.JsonStore._parse, {'n': times}

        def parse(path):
            if path == self.path and left['n'] > 0:
                left['n'] -= 1
                raise PermissionError(13, 'The process cannot access the file because it is being used by another process')
            return real(path)
        store.JsonStore._parse = staticmethod(parse)
        self.addCleanup(setattr, store.JsonStore, '_parse', staticmethod(real))

    def test_a_briefly_locked_file_is_read_again_and_never_moved_away(self):
        self.s.write([1])
        self.s.write([1, 2])
        self._lock_main(3)
        self.assertEqual(self.s.read('default'), [1, 2])                       # the newest content, not the backup
        self.assertFalse([n for n in self.names() if '.corrupt-' in n])

    def test_a_file_that_stays_locked_gives_the_last_good_content(self):
        self.s.write([1, 2])
        self._lock_main(1000)
        old, store.LOCK_RETRIES = store.LOCK_RETRIES, 2
        self.addCleanup(setattr, store, 'LOCK_RETRIES', old)
        self.assertEqual(self.s.read('default'), [1, 2])
        self.assertTrue(os.path.exists(self.path))
        with self.assertRaises(store.StoreError):                             # nothing read before: say so, do not invent a default
            store.JsonStore(self.path).read('default')

    def test_a_missing_file_with_a_backup_is_restored(self):
        self.s.write([1])
        self.s.write([1, 2])
        os.remove(self.path)
        fresh = store.JsonStore(self.path)
        self.assertEqual(fresh.read('default'), [1])
        self.assertEqual(self.load(self.path), [1])

    def test_damage_while_running_loses_not_even_the_last_change(self):
        self.s.write([1])
        self.s.write([1, 2])
        with open(self.path, 'w') as f:
            f.write('[1, ')
        self.assertEqual(self.s.read('default'), [1, 2])
        self.assertEqual(self.load(self.path), [1, 2])

    def test_the_first_change_of_a_day_keeps_a_copy_for_two_weeks(self):
        folder = os.path.join(self.tmp, store.DAILY_FOLDER)
        os.makedirs(folder)
        stem = os.path.splitext(os.path.basename(self.path))[0]
        for day in range(1, 21):
            with open(os.path.join(folder, f'{stem}-2026-01-{day:02d}.json'), 'w') as f:
                f.write('[0]')
        with open(os.path.join(folder, 'something-else.json'), 'w') as f:
            f.write('{}')
        self.s.write(['yesterday'])
        for n in range(5):
            self.s.write(['today', n])
        today = [n for n in os.listdir(folder) if not n.startswith(f'{stem}-2026-01-') and n != 'something-else.json']
        self.assertEqual(len(today), 1)
        self.assertEqual(self.load(os.path.join(folder, today[0])), ['yesterday'])
        self.assertEqual(len([n for n in os.listdir(folder) if n.startswith(stem)]), store.DAILY_KEEP)
        self.assertIn('something-else.json', os.listdir(folder))

    def test_an_empty_list_is_not_worth_a_daily_copy(self):
        self.s.write([])
        self.s.write(['a'])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, store.DAILY_FOLDER)))

    def test_write_failure_raises_store_error(self):
        blocked = store.JsonStore(os.path.join(self.tmp, 'no-such-dir', 'x.json'))
        with self.assertRaises(store.StoreError):
            blocked.write({'a': 1})

    def test_get_store_returns_one_store_per_path(self):
        self.assertIs(store.get_store(self.path), store.get_store(os.path.join(self.tmp, '.', 'data.json')))


if __name__ == '__main__':
    unittest.main()

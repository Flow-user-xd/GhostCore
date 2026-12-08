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
        self.assertEqual(self.s.read({'default': True}), {'v': 1})
        self.assertTrue([n for n in self.names() if '.corrupt-' in n])
        self.assertFalse(os.path.exists(self.path))             # taken out of the way, not left to be copied into backups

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

    def test_write_failure_raises_store_error(self):
        blocked = store.JsonStore(os.path.join(self.tmp, 'no-such-dir', 'x.json'))
        with self.assertRaises(store.StoreError):
            blocked.write({'a': 1})

    def test_get_store_returns_one_store_per_path(self):
        self.assertIs(store.get_store(self.path), store.get_store(os.path.join(self.tmp, '.', 'data.json')))


if __name__ == '__main__':
    unittest.main()

"""The automatic backup (auto_backup.py): written when something changed, into the right folder, readable again, and nobody else's file is touched.

Run: python -m unittest tests.test_auto_backup -v"""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import auto_backup  # noqa: E402
import sealed_file  # noqa: E402
import secure_store  # noqa: E402
import server_harness as h  # noqa: E402

WORD = 'correct horse'
DAY = 86400


class TheBackup(unittest.TestCase):
    def setUp(self):
        self.tmp, self.now = tempfile.mkdtemp(prefix='gc_backup_'), time.time()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.usb, self.app = os.path.join(self.tmp, 'usb'), os.path.join(self.tmp, 'app')
        os.makedirs(self.usb), os.makedirs(os.path.join(self.app, 'sub'))
        self.content = {'ghostcoreBackup': 2, 'created': '1', 'passwords': True, 'profiles': [{'id': 'p-1', 'proxy': {'password': 'pw-secret'}}], 'proxies': [], 'templates': []}
        for p in (mock.patch.object(sealed_file, 'ROUNDS', 1000), mock.patch.dict(os.environ, {'COMPUTERNAME': 'MY PC_1'}), mock.patch.object(auto_backup.time, 'time', lambda: self.now)):
            p.start()
            self.addCleanup(p.stop)
        self.b = self.again()

    def again(self):
        auto_backup.store._REGISTRY.clear()                  # (a new program, which knows only the file)
        return auto_backup.AutoBackup(os.path.join(self.app, 'auto_backup.json'), lambda: json.loads(json.dumps(self.content)), [self.app])

    def refused(self, what, *arguments):
        with self.assertRaises(auto_backup.BackupError) as e:
            getattr(self.b, what)(*arguments)
        return str(e.exception)

    def files(self):
        folder = os.path.join(self.usb, 'GhostCore backups')
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else []

    def inside(self, name, password=WORD):
        with open(os.path.join(self.usb, 'GhostCore backups', name), encoding='utf-8') as f:
            text = f.read()
        self.assertNotIn('pw-secret', text)
        return sealed_file.unseal(json.loads(text), password)

    def test_setting_it_up_makes_the_first_one(self):
        self.assertEqual((self.b.state(), self.b.is_due(), self.b.reminder()), ({'set': False}, False, ''))
        self.b.set_up(self.usb, WORD)
        self.assertEqual(len(self.files()), 1)
        self.assertRegex(self.files()[0], r'^ghostcore_backup_MY-PC-1_\d{4}-\d\d-\d\d\.json$')
        self.assertEqual(self.inside(self.files()[0]), self.content)
        state = self.again().state()
        self.assertEqual((state['set'], state['folder'], state['last']['profiles'], state['last']['proxies'], state['problem']), (True, self.usb, 1, 0, None))
        self.assertNotIn('digest', state['last'])
        with open(os.path.join(self.app, 'auto_backup.json'), encoding='utf-8') as f:
            text = f.read()
        self.assertNotIn(WORD, text)
        self.assertNotIn('pw-secret', text)

    def test_the_key_is_sealed_like_the_proxy_passwords(self):
        class Windows:
            name = 'dpapi'
            protect = staticmethod(lambda data: b'sealed' + data[::-1])
            unprotect = staticmethod(lambda data: data[6:][::-1])
        secure_store._set_backend_for_tests(Windows())
        self.addCleanup(secure_store._set_backend_for_tests, None)
        self.b.set_up(self.usb, WORD)
        with open(os.path.join(self.app, 'auto_backup.json'), encoding='utf-8') as f:
            self.assertTrue(json.load(f)['key'].startswith(secure_store.PREFIX))
        self.b = self.again()
        self.b.run()
        self.assertEqual(self.inside(self.files()[0]), self.content)
        # another Windows user, or another PC: said at once, and nothing is overwritten
        with mock.patch.object(secure_store, 'reveal_secret', lambda v: v):
            before = open(os.path.join(self.app, 'auto_backup.json'), encoding='utf-8').read()
            self.assertIn('another Windows user', self.refused('run'))
            self.assertIn('another Windows user', self.b.reminder())
            self.assertIn('another Windows user', self.b.state()['problem']['text'])
            self.assertEqual(open(os.path.join(self.app, 'auto_backup.json'), encoding='utf-8').read(), before)
            self.assertIn('Choose a password', self.refused('set_up', self.usb, ''))

    def test_folders_that_are_refused(self):
        for folder, why in (('', 'Choose a folder'), (None, 'Choose a folder'), ('Backups', 'whole path'), ('\\\\server\\share', 'network address'), ('//server/share', 'network address'), ('/\\server\\x', 'network address'),
                            (os.path.join(self.usb, 'not there'), 'does not exist'), (self.app, 'own folders'), (os.path.join(self.app, 'sub'), 'own folders'),
                            (os.path.join(self.usb, '..', 'app'), 'own folders')):
            self.assertIn(why, self.refused('set_up', folder, WORD), folder)
        self.assertIn('at least 8', self.refused('set_up', self.usb, 'short'))
        self.assertIn('Choose a password', self.refused('set_up', self.usb, ''))
        self.assertEqual((self.b.state(), self.files()), ({'set': False}, []))
        self.assertIn('not set up', self.refused('run'))
        os.makedirs(self.app + ' two')
        self.b.set_up(f'  "{self.app} two"  ', WORD)         # a name that only begins like ours, copied with its quotation marks

    def test_when_one_is_due(self):
        self.b.set_up(self.usb, WORD)
        self.assertFalse(self.b.is_due())
        self.now += 2 * 3600
        self.content['created'] = 'later'
        self.assertFalse(self.b.is_due(), 'nothing changed')
        self.content['profiles'].append({'id': 'p-2'})
        self.assertTrue(self.b.is_due())
        self.b.run_if_due()
        self.assertEqual((len(self.files()), len(self.inside(self.files()[0])['profiles'])), (1, 2), 'the file of the same day is replaced')
        self.content['profiles'].append({'id': 'p-3'})
        self.assertFalse(self.b.is_due(), 'at most once an hour')
        self.now += 3601
        self.assertTrue(self.b.is_due())
        self.b.run()
        self.now += 3601
        self.assertFalse(self.b.is_due())
        os.remove(os.path.join(self.usb, 'GhostCore backups', self.files()[0]))
        self.assertTrue(self.b.is_due(), 'somebody deleted the file')

    def test_the_drive_is_not_there(self):
        self.b.set_up(self.usb, WORD)
        os.rename(self.usb, self.usb + '-away')
        self.now += 2 * 3600
        self.content['profiles'] = []
        self.b.run_if_due()
        state = self.b.state()
        self.assertIn('Is its drive connected?', state['problem']['text'])
        since = state['problem']['since']
        self.assertEqual((self.b.reminder(), os.path.exists(self.usb)), ('', False), 'not a word yet, and no folder is made where the drive was')
        self.assertFalse(self.b.is_due())
        for _ in range(4):
            self.now += DAY
            self.assertTrue(self.b.is_due())
            self.b.run_if_due()
        self.assertEqual(self.b.state()['problem']['since'], since)
        self.assertIn('Is its drive connected?', self.b.reminder())
        os.rename(self.usb + '-away', self.usb)
        self.now += 3601
        self.b.run_if_due()
        self.assertEqual((self.b.state()['problem'], self.b.reminder(), self.inside(self.files()[-1])['profiles']), (None, '', []))

    def test_old_files_go_and_nobody_elses(self):
        self.b.set_up(self.usb, WORD)
        folder, good = os.path.join(self.usb, 'GhostCore backups'), open(os.path.join(self.usb, 'GhostCore backups', self.files()[0]), encoding='utf-8').read()
        ours = [f'ghostcore_backup_MY-PC-1_2025-01-{n:02d}.json' for n in range(1, 21)]
        foreign = ['ghostcore_backup_OTHER_2024-01-01.json', 'ghostcore_backup_MY-PC-1_2024-01-01 (copy).json', 'photo.jpg', 'ghostcore_backup_MY-PC-1_2024-01-01.json.tmp']
        for name in ours + foreign:
            with open(os.path.join(folder, name), 'w', encoding='utf-8') as f:
                f.write(good)
        with open(os.path.join(folder, 'ghostcore_backup_MY-PC-1_2023-01-01.json'), 'w', encoding='utf-8') as f:
            f.write('my own notes')
        self.b.run()
        left = self.files()
        self.assertEqual([n for n in left if n in ours], ours[-13:], 'today and thirteen older ones')
        self.assertTrue(set(foreign) < set(left))
        self.assertIn('ghostcore_backup_MY-PC-1_2023-01-01.json', left, 'the name alone is not enough')

    def test_a_file_that_is_not_what_was_written_does_not_count(self):
        self.b.set_up(self.usb, WORD)
        last = self.b.state()['last']
        self.now += 2 * 3600
        with mock.patch.object(sealed_file, 'unseal', lambda *a, **k: {'something': 'else'}):
            self.assertIn('not the one that was written', self.refused('run'))
        self.assertEqual(self.b.state()['last'], last)
        with mock.patch.object(auto_backup.os, 'fsync', side_effect=OSError(28, 'No space left on device')):
            self.assertIn('No space left', self.refused('run'))
        self.assertEqual([n for n in self.files() if n.endswith('.tmp')], [])
        self.assertEqual(self.inside(self.files()[0]), self.content, 'the one from before is still whole')

    def test_another_folder_and_another_password(self):
        self.b.set_up(self.usb, WORD)
        other = os.path.join(self.tmp, 'other')
        os.makedirs(other)
        self.b.set_up(other, '')
        self.usb, was = other, self.usb
        self.assertEqual(self.inside(self.files()[0]), self.content, 'the same password as before')
        self.b.set_up(other, 'another word')
        self.assertEqual(self.inside(self.files()[0], 'another word'), self.content)
        with self.assertRaises(sealed_file.SealError):
            self.inside(self.files()[0])
        self.b.switch_off()
        self.assertEqual((self.b.state(), self.b.is_due(), len(self.files())), ({'set': False}, False, 1))
        self.assertTrue(os.path.isdir(os.path.join(was, 'GhostCore backups')))

    def test_a_broken_note_means_not_set_up(self):
        for text in ('{', '[]', '{"folder": 5}', '{"folder": "/x"}', '{"folder": "/x", "salt": "%", "rounds": 1, "key": ""}'):
            with open(os.path.join(self.app, 'auto_backup.json'), 'w', encoding='utf-8') as f:
                f.write(text)
            self.b = self.again()
            self.assertEqual((self.b.state(), self.b.is_due(), self.b.reminder()), ({'set': False}, False, ''), text)

    def test_places_on_this_pc(self):
        home = os.path.join(self.tmp, 'home')
        os.makedirs(os.path.join(home, 'OneDrive')), os.makedirs(os.path.join(home, 'Dropbox'))
        with mock.patch.dict(os.environ, {'HOME': home, 'USERPROFILE': home, 'OneDrive': os.path.join(home, 'OneDrive'), 'OneDriveConsumer': os.path.join(home, 'gone')}):
            found = [f for f in auto_backup.suggestions() if f['folder'].startswith(home)]
        self.assertEqual([(os.path.basename(f['folder']), f['what']) for f in found], [('OneDrive', 'OneDrive'), ('Dropbox', 'Dropbox')])


class InTheServer(unittest.TestCase):
    def test_from_the_dashboard_to_a_restore(self):
        with h.Server(profiles=[h.profile('p-1', 'One', {'enabled': True, 'type': 'SOCKS5', 'ip': '203.0.113.5', 'port': '1080', 'username': 'bob', 'password': 'pw-secret'}), h.profile('p-2', throwAway=True)]) as s:
            usb = os.path.join(s.tmp, 'usb')
            os.makedirs(usb)
            self.assertEqual(s.call('GET', '/api/auto-backup')[1]['set'], False)
            self.assertEqual(s.call('POST', '/api/auto-backup/now', {})[0], 409)
            for wrong in ({}, {'folder': 5}, {'folder': usb}, {'folder': usb, 'filePassword': 'short'}, {'folder': s.app, 'filePassword': WORD}, {'folder': os.path.join(s.tmp, 'GhostCoreProfiles'), 'filePassword': WORD}):
                self.assertEqual(s.call('POST', '/api/auto-backup', wrong)[0], 400, wrong)
            status, answer = s.call('POST', '/api/auto-backup', {'folder': usb, 'filePassword': WORD})
            self.assertEqual((status, answer['set'], answer['last']['profiles']), (200, True, 1), answer)
            self.assertEqual(s.call('POST', '/api/auto-backup/now', {})[0], 200)
            with open(os.path.join(answer['place'], answer['last']['file']), encoding='utf-8') as f:
                file = json.load(f)
            inside = s.call('POST', '/api/backup/open', {'file': file, 'filePassword': WORD})[1]['content']
            self.assertEqual([(p['id'], p['proxy']['password']) for p in inside['profiles']], [('p-1', 'pw-secret')])
            self.assertEqual(s.call('GET', '/api/profiles/active')[1]['noBackup'], '')
            self.assertEqual(s.call('POST', '/api/auto-backup/off', {})[1]['set'], False)
            self.assertNotIn('pw-secret', s.file('ghostcore.log'))


if __name__ == '__main__':
    unittest.main()

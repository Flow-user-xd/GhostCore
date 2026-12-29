"""Profiles with a password (vault.py): encrypted while closed, and at no moment, whatever is interrupted, without one complete copy.
The last class starts real browsers.  Run: python -m unittest tests.test_vault -v      (it needs Chromium on Linux: GHOSTCORE_TEST_CHROMIUM)"""
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
import sealed_file  # noqa: E402
import vault  # noqa: E402
from server_harness import Server, need_browser, profile  # noqa: E402

PASSWORD, OTHER = 'correct horse battery', 'another one 123'
SECRET = b'a-cookie-nobody-may-read'


try:
    os.fsencode('日本')
    WORDS = 'Ünïcode 日本'
except UnicodeEncodeError:                                  # (a system whose file names cannot hold it)
    WORDS = 'Ünïcode'


def tree(folder):
    """{path: content} of everything below a folder."""
    out = {}
    for root, _dirs, files in os.walk(folder):
        for name in files:
            path = os.path.join(root, name)
            with open(path, 'rb') as f:
                out[os.path.relpath(path, folder).replace(os.sep, '/')] = f.read()
    return out


def quick(test):
    """600,000 rounds for each password would make these tests slow."""
    patch = mock.patch.object(sealed_file, 'ROUNDS', 10)
    patch.start()
    test.addCleanup(patch.stop)


class Files(unittest.TestCase):
    def setUp(self):
        if not sealed_file.available():
            self.skipTest('nothing to encrypt with')
        quick(self)
        self.base = tempfile.mkdtemp(prefix='gc_vault_')
        self.addCleanup(shutil.rmtree, self.base, True)
        self.said = []
        self.v, self.folder = vault.Vaults(self.base, self.said.append), os.path.join(self.base, 'p-1_shop')
        rnd = random.Random(5)
        self.put({'Local State': b'{}', 'Default/Network/Cookies': SECRET * 50, 'Default/empty': b'', 'Default/big': rnd.randbytes(2 * vault.BLOCK + 17) + bytes(3 * vault.BLOCK), 'Default/exact': rnd.randbytes(vault.BLOCK),
                  'Default/IndexedDB/https_a.test_0.indexeddb.leveldb/000003.log': SECRET, f'Default/{WORDS}/ü': b'u', **{f'Default/n{i}': rnd.randbytes(i * 37) for i in range(60)}})
        self.whole = tree(self.folder)
        self.put({'Default/Cache/Cache_Data/f_1': SECRET, 'Default/Code Cache/js/x': SECRET, 'GPUCache/data_1': b'x', 'Crashpad/reports/1.dmp': SECRET, 'ghostcore_ext/config.js': b'x'})

    def put(self, files):
        for name, content in files.items():
            path = os.path.join(self.folder, *name.split('/'))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'wb') as f:
                f.write(content)

    def names(self):
        return sorted(os.listdir(self.base))

    def lock(self):
        self.v.set('p-1', PASSWORD)
        self.assertTrue(self.v.close('p-1', self.folder, shutil.rmtree))

    def unlock(self, password=PASSWORD):
        self.v.open('p-1', self.folder, self.v.key('p-1', password))
        return tree(self.folder)

    def test_there_and_back(self):
        os.utime(os.path.join(self.folder, 'Default', 'n5'), (1_700_000_000, 1_700_000_000))
        self.lock()
        self.assertEqual(self.names(), ['p-1.vault'], 'nothing else is left, and no key')
        with open(self.v.path('p-1'), 'rb') as f:
            stored = f.read()
        for word in (SECRET, PASSWORD.encode(), b'Cookies', b'indexeddb'):
            self.assertNotIn(word, stored)
        self.assertTrue(self.v.has('p-1'))
        self.assertEqual(self.unlock(), self.whole, 'everything but the caches')
        self.assertEqual(os.path.getmtime(os.path.join(self.folder, 'Default', 'n5')), 1_700_000_000)
        self.assertEqual(self.names(), ['p-1.key', 'p-1.vault', 'p-1_shop'])
        self.put({'Default/new': b'later'})
        os.remove(os.path.join(self.folder, 'Default', 'n1'))
        self.v.close('p-1', self.folder, shutil.rmtree)
        now = self.unlock()
        self.assertEqual((now['Default/new'], 'Default/n1' in now), (b'later', False))

    def test_only_with_the_password(self):
        self.lock()
        for wrong in ('', 'x', PASSWORD + ' ', PASSWORD.upper()):
            self.assertIsNone(self.v.key('p-1', wrong))
        with self.assertRaises(vault.VaultError):
            vault.unpack(self.v.path('p-1'), os.path.join(self.base, 'x'), os.urandom(32))

    def test_another_password_and_none(self):
        self.lock()
        self.assertFalse(self.v.change('p-1', 'wrong', OTHER))
        self.assertTrue(self.v.change('p-1', PASSWORD, OTHER))
        self.assertIsNone(self.v.key('p-1', PASSWORD))
        self.assertEqual(self.unlock(OTHER), self.whole)
        self.assertTrue(self.v.change('p-1', OTHER, PASSWORD), 'while it is open')
        self.v.close('p-1', self.folder, shutil.rmtree)
        self.assertIsNone(self.v.key('p-1', OTHER))
        self.assertFalse(self.v.remove('p-1', self.folder, OTHER))
        self.assertTrue(self.v.remove('p-1', self.folder, PASSWORD))
        self.assertEqual((self.names(), tree(self.folder), self.v.has('p-1')), (['p-1_shop'], self.whole, False))

    def test_a_password_before_the_first_start(self):
        self.v.set('p-2', PASSWORD)
        folder = os.path.join(self.base, 'p-2_new')
        self.v.close('p-2', folder, shutil.rmtree)
        self.assertTrue(self.v.has('p-2'))
        self.v.open('p-2', folder, self.v.key('p-2', PASSWORD))
        self.assertEqual(os.listdir(folder), [])

    # ---- what is interrupted
    def test_the_end_comes_while_it_is_encrypted(self):
        """At every step of closing: afterwards the folder is still complete, or the new file is, and doing it again finishes the job."""
        self.lock()
        self.unlock()
        self.put({'Default/newest': b'state'})
        want = tree(self.folder)

        class End(BaseException):
            pass
        real = {name: getattr(os, name) for name in ('replace', 'fsync', 'remove')}
        for name, at in (('fsync', 1), ('replace', 1), ('remove', 1)):
            calls = []

            def ends(*args, name=name, at=at, calls=calls):
                calls.append(args)
                if len(calls) == at:
                    raise End
                return real[name](*args)
            with mock.patch.object(vault.os, name, ends), self.assertRaises(End):
                self.v.close('p-1', self.folder, shutil.rmtree)
            again = vault.Vaults(self.base, self.said.append)                                    # GhostCore starts again
            again.tidy()
            self.assertEqual(again.held(), ['p-1'], name)
            self.assertFalse([n for n in self.names() if n.endswith('.new')], name)
            if os.path.isdir(self.folder):
                self.assertEqual(tree(self.folder), want, name)
            again.close('p-1', self.folder, shutil.rmtree)
            self.assertEqual(self.names(), ['p-1.vault'], name)
            self.assertEqual(self.unlock(), want, name)

    def test_a_file_that_is_still_in_use(self):
        self.lock()
        self.unlock()

        def refuses(folder):
            raise PermissionError(13, 'Permission denied')
        with self.assertRaises(PermissionError):
            self.v.close('p-1', self.folder, refuses)
        self.assertEqual((self.v.held(), tree(self.folder)), (['p-1'], self.whole))
        self.assertTrue(self.v.close('p-1', self.folder, shutil.rmtree))
        self.assertEqual(self.names(), ['p-1.vault'])

    def test_it_is_opened_again_before_it_was_encrypted(self):
        self.lock()
        self.unlock()
        self.put({'Default/newest': b'state'})
        self.assertIn('Default/newest', self.unlock(), 'the folder is the newest state, not the file')

    def test_the_end_comes_while_it_is_decrypted(self):
        self.lock()
        with open(self.v.path('p-1'), 'rb') as f:
            before = f.read()
        with mock.patch.object(vault.os, 'rename', side_effect=OSError(5, 'end')), self.assertRaises(OSError):
            self.unlock()
        self.assertEqual(self.names(), ['p-1.vault'])
        self.v._hold('p-1', vault.read_record(self.v.path('p-1'))[0], self.v.key('p-1', PASSWORD))         # the end came right after the key was written
        self.assertTrue(self.v.close('p-1', self.folder, shutil.rmtree))
        with open(self.v.path('p-1'), 'rb') as f:
            self.assertEqual(f.read(), before, 'no empty folder takes the place of the data')
        self.assertEqual((self.names(), self.unlock()), (['p-1.vault'], self.whole))

    def test_a_folder_that_does_not_belong_to_it(self):
        self.lock()
        self.put({'Default/stranger': b'x'})
        self.assertFalse(self.v.close('p-1', self.folder, shutil.rmtree), 'without a key nothing is encrypted over the data')
        self.assertEqual(self.unlock(), self.whole)
        aside = [n for n in self.names() if n.startswith('_aside_p-1_')]
        self.assertEqual(tree(os.path.join(self.base, aside[0])), {'Default/stranger': b'x'})
        self.assertIn(aside[0], self.said[0])

    def test_no_room_on_the_disk(self):
        self.v.set('p-1', PASSWORD)
        with mock.patch.object(vault.shutil, 'disk_usage', return_value=mock.Mock(free=1 << 20)), self.assertRaisesRegex(vault.VaultError, 'not enough room'):
            self.v.close('p-1', self.folder, shutil.rmtree)
        self.assertEqual(self.v.held(), ['p-1'])
        self.assertIn('Default/n5', tree(self.folder))

    # ---- what is changed
    def test_every_change_is_noticed(self):
        self.lock()
        path, key = self.v.path('p-1'), self.v.key('p-1', PASSWORD)
        with open(path, 'rb') as f:
            good = f.read()
        begin = vault.read_record(path)[1]
        blocks, at = [], begin
        while at < len(good):
            size = 4 + int.from_bytes(good[at:at + 4], 'big')
            blocks.append(good[at:at + size])
            at += size
        self.assertGreater(len(blocks), 3)
        flip = lambda n: good[:n] + bytes([good[n] ^ 1]) + good[n + 1:]
        damaged = {'one bit': flip(begin + 1000), 'the last bit': flip(len(good) - 1), 'a length': flip(begin), 'cut': good[:-1], 'without the last block': good[:begin] + b''.join(blocks[:-1]),
                   'without the first': good[:begin] + b''.join(blocks[1:]), 'two changed places': good[:begin] + b''.join([blocks[1], blocks[0], *blocks[2:]]), 'something after it': good + b'x', 'nothing': good[:begin],
                   'the start': b'x' + good[1:], 'the mark': good.replace(b'"mark": "', b'"mark": "AAAA', 1)}
        for name, content in damaged.items():
            with open(path, 'wb') as f:
                f.write(content)
            with self.assertRaises(vault.VaultError, msg=name):
                self.v.open('p-1', self.folder, key)
            self.assertEqual(self.names(), ['p-1.vault'], name)
        with open(path, 'wb') as f:
            f.write(good)
        self.assertEqual(self.unlock(), self.whole)

    def test_forget(self):
        self.lock()
        self.unlock()
        self.v.forget('p-1')
        self.assertEqual(self.names(), ['p-1_shop'])


class WithBrowsers(unittest.TestCase):
    def setUp(self):
        need_browser()
        if not sealed_file.available():
            self.skipTest('nothing to encrypt with')
        self.s = Server([profile('p-1', 'Shop'), profile('p-2', 'Plain')], [], browser=True)
        self.addCleanup(self.s.close)
        self.data = os.path.join(self.s.tmp, 'GhostCoreProfiles')

    def post(self, path, body, status=200):
        got, answer = self.s.call('POST', path, body)
        self.assertEqual(got, status, answer)
        return answer

    def names(self, pid='p-1'):
        return sorted(n for n in (os.listdir(self.data) if os.path.isdir(self.data) else []) if pid in n)

    def until(self, look, seconds=20):
        end = time.time() + seconds
        while time.time() < end and not look():
            time.sleep(0.1)
        self.assertTrue(look(), self.s.output()[-1500:])

    def encrypted(self):
        self.until(lambda: self.names() == ['p-1.vault'] and not self.s.call('GET', '/api/profiles/active')[1]['encrypting'])

    def shown(self, pid='p-1'):
        return next(p for p in self.s.call('GET', '/api/profiles')[1]['profiles'] if p['id'] == pid)

    def cookies(self):
        answer = self.s.call('GET', '/api/profiles/cookies/export?id=p-1')[1]
        return [c['name'] for c in answer['cookies']] if answer['success'] else answer['error']

    def give_it_a_cookie_and_a_password(self):
        self.post('/api/profiles/cookies/import', {'id': 'p-1', 'cookies': json.dumps([{'name': 'login', 'value': SECRET.decode(), 'domain': 'shop.test', 'path': '/', 'expires': time.time() + 9e6}])})
        self.assertEqual(self.post('/api/profiles/password', {'id': 'p-1', 'new': PASSWORD})['locked'], True)
        self.encrypted()

    def test_a_life_with_a_password(self):
        self.assertIn('at least 8', self.post('/api/profiles/password', {'id': 'p-1', 'new': 'short'}, 400)['error'])
        self.give_it_a_cookie_and_a_password()
        self.assertEqual((self.shown().get('locked'), self.shown('p-2').get('locked')), (True, None))
        self.assertNotIn('locked', self.s.file('profiles.json'))
        # closed: nobody gets at it
        self.assertIn('encrypted while it is closed', self.cookies())
        for path, body in (('/api/profiles/cookies/import', {'id': 'p-1', 'cookies': json.dumps([{'name': 'a', 'value': 'b', 'domain': 'x.test'}])}), ('/api/profiles/cookies/clear', {'id': 'p-1'})):
            self.assertIn('encrypted while it is closed', self.post(path, body)['error'])
        for path in ('/api/profiles/cookies/sites?id=p-1', '/api/profile/prepare-cli?id=p-1'):
            self.assertEqual(self.s.call('GET', path)[0], 409, path)
        self.assertEqual(self.s.call('POST', '/api/profiles/pack', {'id': 'p-1', 'close': True})[0], 409)
        self.assertEqual(self.names(), ['p-1.vault'], 'and nothing made a new folder for it')
        # opening
        answer = self.post('/api/profiles/launch', {'id': 'p-1'}, 423)
        self.assertEqual((answer['ask'], answer.get('wrong')), ('password', None))
        self.assertEqual(self.post('/api/profiles/launch', {'id': 'p-1', 'password': 'not this one'}, 423)['wrong'], True)
        self.post('/api/profiles/launch', {'id': 'p-1', 'password': PASSWORD})
        self.assertIn('p-1', self.s.wait_active(['p-1'])['activePids'])
        self.assertEqual(self.cookies(), ['login'])
        self.assertIn('p-1.key', self.names())
        # closing
        self.post('/api/profiles/stop', {'id': 'p-1'})
        self.encrypted()
        # another password, then none
        self.assertEqual(self.post('/api/profiles/password', {'id': 'p-1', 'old': 'wrong one', 'new': OTHER}, 423)['ask'], 'password')
        self.post('/api/profiles/password', {'id': 'p-1', 'old': PASSWORD, 'new': OTHER})
        self.post('/api/profiles/password', {'id': 'p-1', 'old': PASSWORD}, 423)
        self.assertEqual(self.post('/api/profiles/password', {'id': 'p-1', 'old': OTHER})['locked'], False)
        self.assertEqual((self.shown().get('locked'), len(self.names())), (None, 1))
        self.assertEqual(self.cookies(), ['login'])

    def test_ghostcore_is_killed_while_it_is_open(self):
        self.give_it_a_cookie_and_a_password()
        self.post('/api/profiles/launch', {'id': 'p-1', 'password': PASSWORD})
        self.s.wait_active(['p-1'])
        folder = next(n for n in self.names() if n.startswith('p-1_'))
        self.s.stop(kill=True)
        subprocess.run(['pkill', '-9', '-f', os.path.join(self.data, folder)])
        time.sleep(0.5)
        self.assertEqual(self.names(), ['p-1.key', 'p-1.vault', folder], 'the power is gone')
        self.s.start()
        self.encrypted()
        self.post('/api/profiles/launch', {'id': 'p-1', 'password': PASSWORD})
        self.s.wait_active(['p-1'])
        self.assertEqual(self.cookies(), ['login'])

    def test_it_stays_open_while_ghostcore_starts_again(self):
        self.give_it_a_cookie_and_a_password()
        self.post('/api/profiles/launch', {'id': 'p-1', 'password': PASSWORD})
        pid = self.s.wait_active(['p-1'])
        self.s.stop(kill=True)
        self.s.start()
        self.assertEqual(set(self.s.wait_active(['p-1'])['activePids']), set(pid['activePids']))
        time.sleep(1)
        self.assertIn('p-1.key', self.names(), 'an open one is left alone')
        self.assertTrue(self.post('/api/profiles/launch', {'id': 'p-1'})['alreadyRunning'], 'and needs no password')
        self.post('/api/profiles/stop', {'id': 'p-1'})
        self.encrypted()

    def test_the_bin_and_the_end(self):
        self.give_it_a_cookie_and_a_password()
        self.post('/api/profiles/delete', {'ids': ['p-1']})
        self.assertEqual([p['id'] for p in self.s.call('GET', '/api/profiles/bin')[1]['profiles']], ['p-1'])
        self.post('/api/profiles/bin/restore', {'ids': ['p-1']})
        self.assertTrue(self.shown()['locked'])
        self.post('/api/profiles/launch', {'id': 'p-1', 'password': PASSWORD})
        self.s.wait_active(['p-1'])
        self.post('/api/profiles/delete', {'ids': ['p-1']})
        self.encrypted()
        self.post('/api/profiles/bin/erase', {'ids': ['p-1']})
        self.assertEqual(self.names(), [])

    def test_a_file_without_a_profile_is_a_leftover(self):
        self.give_it_a_cookie_and_a_password()
        os.rename(os.path.join(self.data, 'p-1.vault'), os.path.join(self.data, 'p-9.vault'))
        left = self.s.call('GET', '/api/profiles/leftovers')[1]['folders']
        self.assertEqual([f['folder'] for f in left], ['p-9.vault'])
        self.post('/api/profiles/leftovers/erase', {'folders': ['p-9.vault']})
        self.assertEqual(self.names('p-9'), [])


if __name__ == '__main__':
    unittest.main()

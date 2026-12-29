"""Unit tests for secure_store (run: python -m unittest discover -s tests -v).

A fake reversible backend stands in for Windows DPAPI so the logic is tested on any OS.
`python secure_store.py` performs the real DPAPI round trip on Windows."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import secure_store as ss  # noqa: E402


class FakeBackend:
    name = 'fake'

    MAGIC = b'FAKE1'

    def protect(self, data):
        return self.MAGIC + bytes(b ^ 0x5A for b in data)[::-1]

    def unprotect(self, data):
        if not data.startswith(self.MAGIC):
            raise ValueError('not sealed by this backend (other user / other machine)')
        return bytes(b ^ 0x5A for b in data[len(self.MAGIC):][::-1])


class BrokenBackend:
    name = 'broken'

    def protect(self, data):
        return b'x'

    def unprotect(self, data):
        return b'not what went in'


class SecureStoreTests(unittest.TestCase):
    def setUp(self):
        ss._set_backend_for_tests(FakeBackend())

    def tearDown(self):
        ss._set_backend_for_tests(None)

    def test_round_trip(self):
        for text in ('hunter2', 'p@ss w0rd ✓', 'a' * 5000, 'quote"and\\backslash'):
            sealed = ss.protect_secret(text)
            self.assertTrue(ss.is_protected(sealed))
            self.assertNotIn(text, sealed)
            self.assertEqual(ss.reveal_secret(sealed), text)

    def test_idempotent_and_empty(self):
        sealed = ss.protect_secret('abc')
        self.assertEqual(ss.protect_secret(sealed), sealed)
        self.assertEqual(ss.protect_secret(''), '')
        self.assertIsNone(ss.protect_secret(None))
        self.assertEqual(ss.reveal_secret('plain old text'), 'plain old text')

    def test_broken_backend_never_loses_the_password(self):
        ss._set_backend_for_tests(BrokenBackend())
        self.assertEqual(ss.protect_secret('keep-me'), 'keep-me')

    def test_undecryptable_value_is_returned_unchanged(self):
        foreign = ss.PREFIX + 'AAAA'
        self.assertEqual(ss.reveal_secret(foreign), foreign)
        self.assertEqual(ss.protect_secret(foreign), foreign)       # never re-encrypted / overwritten
        self.assertEqual(ss.reveal_secret(ss.PREFIX + '***not base64***'), ss.PREFIX + '***not base64***')

    def test_no_backend_leaves_plain_text(self):
        ss._set_backend_for_tests(None)
        # behave like a system without DPAPI.  The platform has to be faked too: on Windows a missing backend is looked for again (see
        # BackendRetryTests), so this test found the real DPAPI there and failed, on GitHub's Windows runners among others.
        with mock.patch.object(ss.sys, 'platform', 'linux'):
            self.assertEqual(ss.protect_secret('abc'), 'abc')
            self.assertFalse(ss.is_available())

    def test_nested_structures_and_input_not_mutated(self):
        data = {'profiles': [{'id': 'a', 'proxy': {'host': 'h', 'password': 'pw1'}}], 'list': [{'password': 'pw2'}, {'password': ''}], 'note': 'password'}
        before = json.dumps(data, sort_keys=True)
        sealed = ss.protect_all(data)
        self.assertEqual(json.dumps(data, sort_keys=True), before)
        self.assertTrue(ss.is_protected(sealed['profiles'][0]['proxy']['password']))
        self.assertTrue(ss.is_protected(sealed['list'][0]['password']))
        self.assertEqual(sealed['list'][1]['password'], '')
        self.assertEqual(sealed['note'], 'password')
        self.assertEqual(ss.count_plaintext(sealed), 0)
        self.assertEqual(ss.count_plaintext(data), 2)
        self.assertEqual(ss.reveal_all(sealed), data)

    def test_migrate_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'proxies.json')
            original = {'proxies': [{'host': 'h', 'username': 'u', 'password': 'secret-pass'}]}
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(original, f)
            self.assertEqual(ss.migrate_file(path), 'migrated')
            with open(path, encoding='utf-8') as f:
                raw = f.read()
            self.assertNotIn('secret-pass', raw)
            self.assertEqual(ss.load_json_revealed(path), original)
            self.assertEqual(ss.migrate_file(path), 'clean')
            self.assertFalse(os.path.exists(path + '.migrating'))

    def test_a_key_is_sealed_or_not_stored(self):
        """Found by GitHub's security check on 2026-12-29: when Windows' encryption failed at that moment, the key of the automatic backup was written in plain text."""
        self.assertTrue(ss.is_protected(ss.seal_key('a-key')))
        self.assertEqual(ss.reveal_secret(ss.seal_key('a-key')), 'a-key')
        with mock.patch.object(ss, '_RETRY_AFTER', 0), mock.patch.object(ss.time, 'sleep') as slept:
            ss._set_backend_for_tests(BrokenBackend())
            with mock.patch.object(ss.sys, 'platform', 'win32'), self.assertRaises(ss.CannotSeal) as e:
                ss.seal_key('another-key')
            self.assertNotIn('another-key', str(e.exception))
            self.assertEqual(slept.call_count, 1, 'a second try, after a moment')
            with mock.patch.object(ss.sys, 'platform', 'linux'):
                self.assertEqual(ss.seal_key('another-key'), 'another-key')

    def test_nobody_stores_a_key_that_could_not_be_sealed(self):
        import auto_backup
        import vault
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ss, 'protect_secret', lambda value: value), mock.patch.object(ss.sys, 'platform', 'win32'), mock.patch.object(ss.time, 'sleep'):
            backup = auto_backup.AutoBackup(os.path.join(d, 'auto_backup.json'), lambda: {}, [])
            with self.assertRaises(auto_backup.BackupError):
                backup._note({'folder': d, 'salt': b's', 'rounds': 1, 'key': b'k' * 32, 'last': None, 'problem': None})
            with self.assertRaises(OSError):
                vault.Vaults(d, lambda text: None)._hold('p-1', {'rounds': 1, 'salt': '', 'key': ''}, b'k' * 32)
            self.assertEqual(os.listdir(d), [])

    def test_a_file_that_is_half_sealed(self):
        """Found 2026-12-29 on the user's PC: the password was sealed by a version that did not seal user names yet.  Compared with its opened self the file looked changed,
        so it was left alone at every start, with the user name in plain text."""
        with tempfile.TemporaryDirectory() as d:
            path, sealed, foreign = os.path.join(d, 'proxies.json'), ss.protect_secret('pw-1'), ss.PREFIX + 'AAAA'
            original = [{'id': 'px-1', 'username': 'name', 'password': sealed, 'latency': 90}, {'id': 'px-2', 'username': 'n2', 'password': foreign, 'rotateUrl': 'https://x.example/new'}, {'id': 'px-3', 'username': '', 'password': ''}]
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(original, f)
            self.assertEqual(ss.migrate_file(path), 'migrated')
            with open(path, encoding='utf-8') as f:
                text = f.read()
            rows = json.loads(text)
            self.assertEqual([rows[0]['password'], rows[1]['password']], [sealed, foreign], 'what was sealed is the same text, also when it cannot be opened here')
            for word in ('"name"', '"n2"', 'x.example'):
                self.assertNotIn(word, text)
            self.assertEqual([(r['id'], r['username'], r.get('rotateUrl')) for r in ss.load_json_revealed(path)], [('px-1', 'name', None), ('px-2', 'n2', 'https://x.example/new'), ('px-3', '', None)])
            self.assertEqual((rows[0]['latency'], rows[2]), (90, original[2]))
            self.assertEqual(ss.migrate_file(path), 'clean')

    def test_only_a_file_that_opens_to_the_same_replaces_the_old_one(self):
        before = [{'username': 'name', 'password': ss.protect_secret('pw'), 'port': '1080', 'n': [1, 2]}]
        def after(**change):
            return [dict(ss.protect_all(before)[0], **change)]
        self.assertTrue(ss._only_sealed(before, after()))
        for change in ({'username': 'name'}, {'username': ss.protect_secret('other')}, {'username': ss.PREFIX + 'AAAA'}, {'username': ''}, {'password': ss.protect_secret('pw2')}, {'password': 'pw'}, {'port': 1080}, {'n': [1]}, {'more': 1}):
            self.assertFalse(ss._only_sealed(before, after(**change)), change)
        self.assertFalse(ss._only_sealed(before, []))
        self.assertFalse(ss._only_sealed([{'port': 1}], [{'port': True}]))

    def test_the_start_of_ghostcore_seals_every_copy(self):
        os.environ.setdefault('GHOSTCORE_API_TOKEN', 'unit-test-token-0123456789abcdef0123456789')
        import server
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(os.path.join(d, 'backups'))
            names = ['proxies.json', 'proxies.json.bak', 'proxies.json.bak.1', 'proxies.json.bak.2', 'backups/proxies-2026-12-28.json', 'profiles.json', 'backups/profiles-2026-12-29.json', 'recycle_bin.json']
            others = ['backups/proxies-notes.json', 'backups/settings-2026-12-29.json']
            for n in names + others:
                with open(os.path.join(d, n), 'w', encoding='utf-8') as f:
                    json.dump([{'username': 'somebody', 'password': ss.protect_secret('pw')}], f)
            with mock.patch.multiple(server, PROFILES_FILE=os.path.join(d, 'profiles.json'), PROXIES_FILE=os.path.join(d, 'proxies.json'), BIN_FILE=os.path.join(d, 'recycle_bin.json')), \
                    self.assertLogs('GhostCore', 'INFO') as said:
                server._seal_stored_passwords()
            plain = []
            for n in names + others:
                with open(os.path.join(d, n), encoding='utf-8') as f:
                    if 'somebody' in f.read():
                        plain.append(n)
            self.assertEqual(plain, others, 'only what is not one of these lists is left alone')
            self.assertFalse([l for l in said.output if 'WARNING' in l], said.output)

    def test_migrate_failure_leaves_original(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'profiles.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump([{'password': 'pw'}], f)
            ss._set_backend_for_tests(BrokenBackend())
            self.assertIn(ss.migrate_file(path), ('failed', 'skipped'))
            with open(path, encoding='utf-8') as f:
                self.assertEqual(json.load(f), [{'password': 'pw'}])

    def test_missing_or_invalid_file_is_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(ss.migrate_file(os.path.join(d, 'nope.json')), 'skipped')
            bad = os.path.join(d, 'bad.json')
            with open(bad, 'w') as f:
                f.write('{not json')
            self.assertEqual(ss.migrate_file(bad), 'skipped')


class BackendRetryTests(unittest.TestCase):
    """A failed DPAPI self-test used to be remembered for the life of the process (seen once on a real PC: 'unavailable' at
    start-up although `python secure_store.py` worked).  It is now repeated after a short pause and says why it failed."""

    def setUp(self):
        from unittest import mock
        self.mock = mock
        ss._set_backend_for_tests(None)
        self.addCleanup(ss._set_backend_for_tests, None)

    def flaky(self, failures):
        calls = {'n': 0}

        class Flaky(FakeBackend):
            def __init__(self):
                calls['n'] += 1
                if calls['n'] <= failures:
                    raise OSError('DPAPI call failed (error 5)')
        return Flaky, calls

    def test_a_failure_is_reported_and_retried_after_the_pause(self):
        Flaky, calls = self.flaky(1)
        with self.mock.patch.object(ss.sys, 'platform', 'win32'), self.mock.patch.object(ss, '_DpapiBackend', Flaky):
            self.assertFalse(ss.is_available())
            self.assertIn('OSError', ss.last_error())
            self.assertIn('error 5', ss.last_error())
            self.assertFalse(ss.is_available(), 'inside the pause the failure is not retried on every call')
            self.assertEqual(calls['n'], 1)
            ss._backend_failed_at -= ss._RETRY_AFTER + 1
            self.assertTrue(ss.is_available())
            self.assertEqual(ss.last_error(), '')
            self.assertTrue(ss.protect_secret('pw').startswith(ss.PREFIX))

    def test_a_success_is_kept(self):
        Flaky, calls = self.flaky(0)
        with self.mock.patch.object(ss.sys, 'platform', 'win32'), self.mock.patch.object(ss, '_DpapiBackend', Flaky):
            for _ in range(3):
                self.assertTrue(ss.is_available())
            self.assertEqual(calls['n'], 1)

    def test_a_self_test_that_does_not_round_trip_is_a_failure_with_a_reason(self):
        class Wrong(FakeBackend):
            def unprotect(self, data):
                return b'something else'
        with self.mock.patch.object(ss.sys, 'platform', 'win32'), self.mock.patch.object(ss, '_DpapiBackend', Wrong):
            self.assertFalse(ss.is_available())
            self.assertIn('round-trip', ss.last_error())
            self.assertEqual(ss.protect_secret('pw'), 'pw', 'never seal with a backend that cannot read it back')

    def test_other_systems_say_so_and_do_not_retry(self):
        with self.mock.patch.object(ss.sys, 'platform', 'linux'):
            self.assertFalse(ss.is_available())
            self.assertEqual(ss.last_error(), 'not running on Windows')
            ss._backend_failed_at -= 100
            self.assertFalse(ss.is_available())


if __name__ == '__main__':
    unittest.main()

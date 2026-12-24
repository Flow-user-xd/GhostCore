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

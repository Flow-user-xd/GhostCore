"""tools/secret_scan.py: what may be committed.  The examples are put together from pieces, so that this file does not stop the scan itself."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'tools'))
sys.path.insert(0, TOOLS)
import secret_scan  # noqa: E402


class SecretScanTests(unittest.TestCase):
    def write(self, d, name, text):
        path = os.path.join(d, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
        return path

    def test_private_file_names_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ('profiles.json', 'proxies.json', 'proxies.json.bak', 'a/profiles.json', 'x.bak', 'ghostcore.log', 'ghostcore.token', 'profiles.json.bak.1', 'proxies.json.corrupt-20260101-000000', 'cookies_Rig_prof-1.json',
                         'profiles-2026-12-26.json', 'proxies-2026-12-26.json', 'host_snapshot.json', 'activity.json', 'settings.json', 'settings.json.bak', 'templates.json', 'timetable.json', 'recycle_bin.json', 'auto_backup.json', 'password.json', 'script_tokens.json', 'ghostcore_backup_2026-12-29T12-00-00.json', 'x/ghostcore_backup_PC_2026-12-29.json',
                         'ghostcore_start.log', 'Shop Berlin 2026-12-28.gcprofile', 'moved/x.GCPROFILE', 'prof-1.vault', 'x/prof-1.key'):
                self.assertTrue(secret_scan.scan_file(self.write(d, name, '{}')), name)
            self.assertTrue(secret_scan.scan('backups/anything.txt', b'x'))
            self.assertTrue(secret_scan.scan('extension_library/abc/manifest.json', b'x'))
            self.assertTrue(secret_scan.scan('activity.json.corrupt-20260101-000000', b'{}'))
            self.assertFalse(secret_scan.scan('.vscode/settings.json', b'{}'), 'the settings of an editor')
            self.assertFalse(secret_scan.scan('src/templates.json', b'{}'), 'some other program\'s templates')
            self.assertFalse(secret_scan.scan('src/data/proxyLine.js', b'x'))
            self.assertFalse(secret_scan.scan('tests/test_profiles.py', b'x'))

    def test_proxy_url_login_blocked_but_placeholders_allowed(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(secret_scan.scan_file(self.write(d, 'a.md', 'use http://' + 'alice' + ':' + 's3cretpw' + '@gate.some-seller.io:8080 here')))
            self.assertTrue(secret_scan.scan_file(self.write(d, 'a2.md', 'use socks5://' + 'alice' + ':' + 's3cretpw' + '@192.168.1.20:1080 here')))
            self.assertFalse(secret_scan.scan_file(self.write(d, 'a3.md', 'use http://' + 'alice' + ':' + 's3cretpw' + '@203.0.113.7:8080 here')), 'an address reserved for examples')
            self.assertFalse(secret_scan.scan_file(self.write(d, 'a4.md', 'use http://' + 'alice' + ':' + 's3cretpw' + '@[2001:db8::7]:8080 here')))
            self.assertFalse(secret_scan.scan_file(self.write(d, 'b.md', 'format: http://' + 'user:password' + '@host:port')))
            self.assertFalse(secret_scan.scan_file(self.write(d, 'c.md', 'see https://example.com/a:b')))

    def test_the_way_proxy_sellers_write_a_login(self):
        for line, bad in (('45.94.10.7:12323:' + 'k29dmw' + ':' + 'Xy7tR2', True), ('gate.some-seller.io:7000:' + 'user-k29' + ':' + 'Xy7tR2', True), ('203.0.113.7:1080:bob:secret1', False),
                          ('1.2.3.4:8080:bob:secret1', False), ('45.94.10.7:12323:user:pass', False), ('at 12:30:45:123 it began', False), ('server.py:123:45:678', False), ('C:/a:1:b:c', False)):
            self.assertEqual(bool(secret_scan.scan('list', line.encode())), bad, line)

    def test_keys(self):
        for text in ('gc_' + 'A1b2' * 12, 'gc2_' + 'A1b2' * 12, 'ghp_' + 'A1b2' * 10, 'AKIA' + 'ABCD1234' * 2, '-----BEGIN ' + 'RSA PRIVATE KEY-----', '-----BEGIN ' + 'PRIVATE KEY-----'):
            self.assertTrue(secret_scan.scan('notes.md', ('here: ' + text + '\n').encode()), text)

    def test_text_is_known_by_its_content_not_by_its_ending(self):
        """.env and files without an ending were never looked at before"""
        line = ('http://' + 'alice' + ':' + 's3cretpw' + '@gate.some-seller.io:8080')
        for name in ('.env', 'NOTES', 'list.csv', 'a.log.old'):
            self.assertTrue(secret_scan.scan(name, line.encode()), name)
        self.assertTrue(secret_scan.scan('from_notepad.txt', line.encode('utf-16')))
        self.assertEqual(secret_scan.scan('picture.png', b'\x89PNG\r\n\x1a\n\0\0\0' + line.encode()), [])

    def test_the_name_is_judged_inside_the_project(self):
        """a project that lies in a folder called "backups" is not a backup"""
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, 'backups', 'GhostCore')
            self.write(root, 'server.py', 'print(1)\n')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(secret_scan.main([root]), 0)
                self.write(root, 'backups/x.txt', 'print(1)\n')
                self.assertEqual(secret_scan.main([root]), 1)

    def test_json_password_values(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(secret_scan.scan_file(self.write(d, 'cfg.json', json.dumps({'proxy': {'password': 'hunter22'}}))))
            self.assertFalse(secret_scan.scan_file(self.write(d, 'cfg2.json', json.dumps({'proxy': {'password': ''}}))))

    def test_sealed_blob_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(secret_scan.scan_file(self.write(d, 'x.txt', 'ghostcore-dpapi:v1:' + 'A' * 40)))

    def test_the_project_itself_is_clean(self):
        """An invented login in a test is enough to stop every commit and the run on GitHub."""
        found, looked = {}, 0
        for folder, dirs, files in os.walk(os.path.dirname(TOOLS)):
            dirs[:] = [d for d in dirs if d not in secret_scan.SKIP_DIRS and d not in ('_retired', 'backups')]
            for name in files:
                if name.endswith(('.py', '.js', '.css', '.html', '.md', '.bat', '.yml', '.txt')) and not name.startswith('cookies'):
                    path, looked = os.path.join(folder, name), looked + 1
                    problems = secret_scan.scan_file(path)
                    if problems:
                        found[path] = problems
        self.assertGreater(looked, 100)
        self.assertEqual(found, {})

    def test_clean_source_passes(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(secret_scan.scan_file(self.write(d, 'ok.py', 'password = input("pw")\nprint(1)\n')), [])


@unittest.skipUnless(shutil.which('git'), 'needs git')
class CommitTests(unittest.TestCase):
    """in a real repository, through the hook"""
    LOGIN = 'http://' + 'alice' + ':' + 's3cretpw' + '@gate.some-seller.io:8080\n'

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='ghostcore scan ')
        self.addCleanup(shutil.rmtree, self.dir, True)
        os.makedirs(os.path.join(self.dir, 'tools'))
        for name in ('secret_scan.py', 'install_git_hooks.py'):
            shutil.copy(os.path.join(TOOLS, name), os.path.join(self.dir, 'tools'))
        self.git('init', '-q')
        self.git('config', 'user.name', 'test')
        self.git('config', 'user.email', 'test@example.com')
        run = subprocess.run([sys.executable, os.path.join('tools', 'install_git_hooks.py')], cwd=self.dir, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def git(self, *args):
        env = {**os.environ, 'PATH': os.path.dirname(sys.executable) + os.pathsep + os.environ['PATH']}
        return subprocess.run(['git', *args], cwd=self.dir, capture_output=True, text=True, env=env)

    def put(self, name, text):
        with open(os.path.join(self.dir, name), 'w', encoding='utf-8') as f:
            f.write(text)

    def commit(self):
        run = self.git('commit', '-q', '-m', 'x')
        return run.returncode == 0, run.stdout + run.stderr

    def test_a_clean_commit_goes_through(self):
        self.put('a.txt', 'hello\n')
        self.git('add', '-A')
        ok, text = self.commit()
        self.assertTrue(ok, text)

    def test_what_is_staged_counts_not_what_the_file_holds_by_now(self):
        self.put('a.txt', self.LOGIN)
        self.git('add', '-A')
        self.put('a.txt', 'removed, but not staged again\n')
        ok, text = self.commit()
        self.assertFalse(ok, text)
        self.assertIn('BLOCKED a.txt', text)
        self.assertNotIn('s3cretpw', text)
        self.git('add', '-A')
        ok, text = self.commit()
        self.assertTrue(ok, text)

    def test_a_name_with_an_accent_is_looked_at_too(self):
        self.put('caf\u00e9.txt', self.LOGIN)
        self.git('add', '-A')
        ok, text = self.commit()
        self.assertFalse(ok, text)
        run = subprocess.run([sys.executable, os.path.join('tools', 'secret_scan.py'), '--all'], cwd=self.dir, capture_output=True, text=True)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)


if __name__ == '__main__':
    unittest.main()

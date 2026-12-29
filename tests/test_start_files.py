"""start.bat and its helpers.  The structure is checked everywhere; on Windows start.bat --check is really run (it goes through all steps without starting the server).

Found 2026-12-26: Windows' own python.exe, which only opens the Microsoft Store, was taken for Python; pip ran on every start and needed the internet; the Python it offered no
longer got security fixes; the files had Unix line endings, with which cmd can miss a jump label.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import check_requirements  # noqa: E402
import pin_requirements  # noqa: E402

FILES = ('start.bat', 'switch_engine.bat', 'test_fingerprint.bat', os.path.join('tools', 'find_python.bat'))


def raw(name):
    with open(os.path.join(ROOT, name), 'rb') as f:
        return f.read()


class Structure(unittest.TestCase):
    def test_windows_line_endings_and_plain_ascii(self):
        for name in FILES:
            data = raw(name)
            self.assertEqual(data.count(b'\n'), data.count(b'\r\n'), name)
            self.assertTrue(data.isascii(), name)
        self.assertIn(b'*.bat text eol=crlf', raw('.gitattributes'))

    def test_every_jump_has_its_label(self):
        for name in FILES:
            text = raw(name).decode()
            labels = {l.lower() for l in re.findall(r'^:([A-Za-z_]\w*)', text, re.M)}
            jumps = {j.lower() for j in re.findall(r'(?:goto|call) :(\w+)', text)}
            self.assertEqual(jumps - labels, set(), name)
            self.assertEqual(labels - jumps, set(), name + ': a label nobody jumps to')

    def test_no_file_starts_a_bare_python(self):
        """every start goes through find_python.bat, which asks a candidate for its version"""
        for name in FILES[:3]:
            text = raw(name).decode()
            self.assertIn('call "%~dp0tools\\find_python.bat"', text)
            self.assertEqual([l for l in text.splitlines() if re.match(r'\s*(python|py|%PY%)(?!\w)', l)], [], name + ': "call %PY%", because it can be a batch file (pyenv)')

    def test_a_downloaded_installer_is_only_started_with_a_valid_signature(self):
        text = raw('start.bat').decode()
        check, start = text.index('Get-AuthenticodeSignature'), text.index('"%INSTALLER%" /passive')
        self.assertLess(check, start)
        self.assertIn('if %errorlevel% neq 0 goto :installer_refused', text[check:start])
        self.assertIn('Python Software Foundation', text[check:start])


    def test_the_file_may_be_replaced_while_ghostcore_runs(self):
        """Windows reads a batch file by position, also after hours.  What follows server.py is in one pair of brackets with it, which is read before it runs.  And a window that an older
        start.bat opened goes on at byte 4129 of whatever the file is by then: the same lines stand there."""
        data = raw('start.bat')
        block = re.search(rb'\r\n\(\r\ncall %PY% server\.py\r\n(.*?)\r\n\)\r\n', data, re.S)
        self.assertEqual(block[1].split(b'\r\n'), [b'echo.', b'echo   GhostCore has stopped.', b'pause', b'exit /b 0'])
        self.assertEqual(block.start(1), 4129)
        self.assertEqual(data.count(b'server.py'), 1)


class Packages(unittest.TestCase):
    def test_versions(self):
        for have, rules, ok in (('17.4', '>=12.0,<18', True), ('12.0', '>=12.0,<18', True), ('12', '>=12.0', True), ('11.0.3', '>=12.0,<18', False), ('18.0', '>=12.0,<18', False), ('9.1', '>=12', False),
                                ('17.4rc1', '<18', True), ('1.10', '>1.9', True), ('2.0', '!=2.0', False), ('2', '==2.0', True), ('5.1', '', True)):
            self.assertIs(check_requirements.fits(have, rules), ok, (have, rules))

    def test_problems(self):
        def installed(name):
            if name == 'gone':
                raise check_requirements.metadata.PackageNotFoundError(name)
            return '3.0'
        text = '# a comment\n\n#   accepted: gone >=1\n# accepted: old >=4\n# accepted: fine >=3,<4\nfine==3.1 --hash=sha256:00\n'
        with open(os.devnull, 'w') as quiet:
            out, sys.stdout = sys.stdout, quiet
            try:
                found = check_requirements.problems(text, installed)
            finally:
                sys.stdout = out
        self.assertEqual(found, ['gone is missing', 'old 3.0 does not fit >=4'])
        self.assertEqual(len(check_requirements.problems('websockets>=12\n', installed)), 1, 'a file without such a line: not everything is fine then')

    def test_what_pip_installs_is_one_file_for_each_python(self):
        with open(os.path.join(ROOT, 'requirements.txt'), encoding='utf-8') as f:
            text = f.read()
        pins = re.findall(r'^(\S+)==([\d.]+) ; python_version (>=|<) "3.11" \\\n((?:    --hash=sha256:[0-9a-f]{64}(?: \\)?\n)+)', text, re.M)
        self.assertEqual([(p[0], p[2]) for p in pins], [('websockets', '>='), ('websockets', '<')])
        self.assertFalse([l for l in text.splitlines() if l and not l.startswith(('#', 'websockets==', '    --hash='))], 'one line without a hash, and pip refuses the whole file')
        for name, version, _, hashes in pins:
            self.assertTrue(check_requirements.fits(version, dict(check_requirements.accepted(text))[name]), version)
            self.assertGreaterEqual(hashes.count('sha256'), 4)

    def test_writing_it_for_another_version(self):
        names = ['cp310-cp310-win_amd64', 'cp311-cp311-win_amd64', 'cp314-cp314-win32', 'cp314-cp314t-win_amd64', 'cp311-cp311-macosx_11_0_arm64', 'cp312-cp312-manylinux1_x86_64.manylinux_2_28_x86_64', 'py3-none-any',
                 'cp312-cp312-musllinux_1_2_x86_64']
        files = [{'filename': f'websockets-17.9-{n}.whl', 'digests': {'sha256': f'{i:064x}'}} for i, n in enumerate(names)] + [{'filename': 'websockets-17.9.tar.gz', 'digests': {'sha256': 'f' * 64}}]
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(pin_requirements, 'FILE', os.path.join(folder, 'requirements.txt')), mock.patch('builtins.print'):
            pin_requirements.main(['17.9'], lambda version: files)
            with open(pin_requirements.FILE, encoding='utf-8') as f:
                newer, older = f.read().split('websockets==')[1:]
            self.assertEqual([int(h, 16) for h in re.findall(r'sha256:(\w+)', newer)], [1, 5, 2, 3, 6])
            self.assertEqual([int(h, 16) for h in re.findall(r'sha256:(\w+)', older)], [0, 6])
            for wrong in ([], ['newest'], ['1.0', '2.0', '3.0']):
                with self.assertRaises(SystemExit):
                    pin_requirements.main(wrong, lambda version: files)
            with self.assertRaises(SystemExit):
                pin_requirements.main(['17.9'], lambda version: files[4:])

    def test_this_installation_fits_its_own_file(self):
        run = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'check_requirements.py')], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


@unittest.skipUnless(os.name == 'nt', 'runs on Windows')
class ReallyRun(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='ghost core (test) ')               # a folder name with spaces and brackets
        os.makedirs(os.path.join(self.dir, 'tools'))
        os.makedirs(os.path.join(self.dir, 'browser_core'))
        for name in ('start.bat', 'requirements.txt', os.path.join('tools', 'find_python.bat'), os.path.join('tools', 'check_requirements.py')):
            shutil.copy(os.path.join(ROOT, name), os.path.join(self.dir, name))
        self.engine = os.path.join(self.dir, 'browser_core', 'chrome.exe')
        open(self.engine, 'wb').close()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def check(self, **env):
        run = subprocess.run(['cmd', '/c', 'start.bat', '--check'], cwd=self.dir, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120, env={**os.environ, **env})
        return run.returncode, run.stdout + run.stderr

    def test_everything_is_there(self):
        code, text = self.check()
        self.assertIn('check: everything is there', text)
        self.assertEqual(code, 0, text)
        self.assertRegex(text, r'Python 3\.\d+')
        self.assertIn('websockets', text)

    def test_what_is_missing_is_named(self):
        os.unlink(self.engine)
        code, text = self.check()
        self.assertIn('check: the browser engine is missing', text)
        self.assertNotEqual(code, 0)
        with open(os.path.join(self.dir, 'requirements.txt'), 'a') as f:
            f.write('# accepted: a-package-that-does-not-exist >=1\n')
        code, text = self.check()
        self.assertIn('check: a package is missing', text)
        self.assertNotEqual(code, 0)

    def test_the_stores_python_is_not_taken_for_python(self):
        """(the keys in capitals, as os.environ has them on Windows: the same name twice in one environment is a coin toss)"""
        fake = os.path.join(self.dir, 'fake')
        os.makedirs(fake)
        for name in ('python.bat', 'py.bat'):                                    # as Windows' own: a message and error 9009
            with open(os.path.join(fake, name), 'w') as f:
                f.write('@echo Python was not found; run without arguments to install from the Microsoft Store\r\n@exit /b 9009\r\n')
        system = os.path.join(os.environ['SystemRoot'], 'System32')
        code, text = self.check(PATH=fake + ';' + system, LOCALAPPDATA=self.dir, PROGRAMFILES=self.dir)
        self.assertIn('check: no Python 3.10 or newer', text)
        self.assertNotEqual(code, 0)


if __name__ == '__main__':
    unittest.main()

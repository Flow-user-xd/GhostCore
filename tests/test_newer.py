"""After an update: does the running GhostCore notice that a newer one lies in the folder, and does "Start again" work?

Run: python -m unittest tests.test_newer -v"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server  # noqa: E402
import server_harness as h  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Noticing(unittest.TestCase):
    def setUp(self):
        self.folder, self.now = tempfile.mkdtemp(prefix='gc_newer_'), 1000.0
        self.addCleanup(shutil.rmtree, self.folder, True)
        for name in ('server.py', 'store.py'):
            self.write(name, f'# {name}, version 1')
        self.write('app.js', '// 1')
        for p in (mock.patch.object(server, 'BASE_DIR', self.folder), mock.patch.dict(server._newer, {'at': 0.0, 'seen': None, 'judged': None, 'is': False}),
                  mock.patch.object(server.time, 'time', lambda: self.now)):
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(server, 'BUILD', server._build_id())
        p.start()
        self.addCleanup(p.stop)

    def write(self, name, text, when=None):
        path = os.path.join(self.folder, name)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
        self.count = getattr(self, 'count', 1_700_000_000) + 5
        os.utime(path, (when or self.count,) * 2)

    def look(self, seconds=5):
        self.now += seconds
        return server.newer_in_folder()

    def test_an_update_is_noticed_once_it_is_complete(self):
        self.assertEqual([self.look() for _ in range(3)], [False] * 3)
        self.write('server.py', '# server.py, version 2')
        self.assertFalse(self.look(), 'it may still be on its way')
        self.write('voices.py', '# new in version 2')
        self.assertFalse(self.look())
        self.assertTrue(self.look())
        self.assertTrue(self.look())

    def test_the_old_files_again(self):
        self.write('store.py', '# store.py, version 2')
        self.assertTrue([self.look() for _ in range(3)][-1])
        self.write('store.py', '# store.py, version 1')
        self.assertFalse([self.look() for _ in range(3)][-1])

    def test_pages_and_dates_alone_are_no_new_program(self):
        self.write('app.js', '// 2')
        self.write('server.py', '# server.py, version 1')
        self.assertEqual([self.look() for _ in range(3)], [False] * 3)

    def test_the_files_are_only_read_when_something_is_different(self):
        self.look(), self.look(), self.look()
        with mock.patch.object(server, '_build_id', side_effect=AssertionError('read again')):
            self.assertEqual([self.look() for _ in range(5)] + [self.look(0.5)], [False] * 6)

    def test_a_file_that_cannot_be_looked_at(self):
        with mock.patch.object(server.os, 'scandir', side_effect=PermissionError(13, 'in use')):
            self.assertFalse(self.look())


class StartingAgain(unittest.TestCase):
    def ask(self, icon=True, **busy):
        """The program that would be started, or the sentence of the refusal."""
        patches = {'running_processes': {}, '_launching': {}, '_incoming': {}, **busy}
        with mock.patch.dict(server.tray_icon._icon, {'tray': object() if icon else None}), h.patched(**patches), mock.patch.object(server.subprocess, 'Popen') as start:
            try:
                self.assertEqual(server.api.api_restart(None, {}), {'success': True})
            except server.api.ApiError as e:
                self.assertEqual((e.status, start.called), (409, False))
                return str(e)
            return start.call_args

    def test_it_starts_what_start_bat_starts_without_a_second_page(self):
        call = self.ask()
        self.assertEqual(call.args[0], [sys.executable, os.path.join(ROOT, 'tools', 'start_in_tray.py'), '--no-browser'])
        self.assertEqual(call.kwargs['cwd'], ROOT)

    def test_it_waits_for_what_must_not_be_cut_off(self):
        self.assertIn('Stop it first', self.ask(running_processes={'p-1': {}}))
        self.assertIn('Stop it first', self.ask(_launching={'p-1': None}))
        self.assertIn('busy', self.ask(_check={'state': 'running'}))
        self.assertIn('busy', self.ask(chromium_install_state={'status': 'downloading'}))
        self.assertIn('busy', self.ask(_incoming={'t': {}}))
        self.assertIn('window of its own', self.ask(icon=False))

    def test_what_the_page_is_told(self):
        with h.Server() as s:
            self.assertEqual(s.call('GET', '/api/version')[1]['build'], server.BUILD)
            self.assertIs(s.call('GET', '/api/profiles/active')[1]['newer'], False)
            self.assertEqual(s.call('POST', '/api/system/restart', {})[0], 409)                     # (it runs in a window here)
            self.assertEqual(s.raw('POST', '/api/system/restart', {}, token=None)[0], 401)


@unittest.skipIf(sys.platform == 'win32', 'the same with the icon: tests/test_tray.py and the bench')
class ForReal(unittest.TestCase):
    """The new one takes the place of the old one on the same port, and the login of the open page stays good."""

    def test_the_new_one_answers_in_the_place_of_the_old_one(self):
        with h.Server(profiles=[h.profile('p-1')], start=False) as s:
            # The icon exists only on Windows: here the program believes that it has one.
            with open(os.path.join(s.app, 'server.py'), 'a', encoding='utf-8') as f:
                f.write('\n')
            with open(os.path.join(s.app, 'believes.py'), 'w', encoding='utf-8') as f:
                f.write("import sys, server\nserver.tray_icon._icon['tray'] = type('Icon', (), {'stop': lambda self: None})()\nsys.exit(server.main(['--no-browser']))\n")
            with open(os.path.join(s.tmp, 'out.txt'), 'a', encoding='utf-8') as out:
                old = subprocess.Popen([sys.executable, 'believes.py'], cwd=s.app, env=s.env, stdout=out, stderr=out)
            try:
                first = self.until(lambda: s.call('GET', '/api/version')[1]['build'])
                cookie = s.raw('GET', '/?gc_token=' + h.TOKEN, token=None)[1]['set-cookie'].split(';')[0]
                with open(os.path.join(s.app, 'voices.py'), 'a', encoding='utf-8') as f:
                    f.write('# one line more\n')
                self.until(lambda: s.call('GET', '/api/profiles/active')[1]['newer'])
                self.assertEqual(s.call('POST', '/api/system/restart', {}), (200, {'success': True}))
                second = self.until(lambda: {s.call('GET', '/api/version')[1]['build']} - {first}, 60).pop()
                self.assertEqual(old.wait(20), 0)
                self.assertNotEqual(second, first)
                self.assertIs(s.call('GET', '/api/profiles/active')[1]['newer'], False)
                self.assertEqual(s.raw('GET', '/api/version', token=None, headers={'Cookie': cookie})[0], 200, 'the open page is still logged in')
            finally:
                try:
                    s.call('POST', '/api/system/exit', {'close': True})
                except OSError:
                    pass
                if old.poll() is None:
                    old.kill()
                    old.wait(5)

    def until(self, look, seconds=30):
        end = time.time() + seconds
        while time.time() < end:
            try:
                found = look()
                if found:
                    return found
            except (OSError, KeyError, TypeError):
                pass
            time.sleep(0.2)
        self.fail('it did not happen in time')


if __name__ == '__main__':
    unittest.main()

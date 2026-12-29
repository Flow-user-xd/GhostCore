"""The icon beside the clock, the start without a window, and the end of the program.  What stands in the menu is tested everywhere; the icon itself only on Windows.
Run: python -m unittest discover -s tests -v"""
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests'), os.path.join(ROOT, 'tools')]
import server  # noqa: E402
import server_harness as h  # noqa: E402
import start_in_tray  # noqa: E402
import tray  # noqa: E402


class Names(unittest.TestCase):
    def test_a_name_as_a_menu_shows_it(self):
        self.assertEqual(tray.shown('Shop & Co'), 'Shop && Co')
        self.assertEqual(tray.shown(' two\nlines\t'), 'two lines')
        self.assertEqual(len(tray.shown('x' * 500)), tray.LONGEST)
        self.assertEqual(tray.shown('Ä' * tray.LONGEST), 'Ä' * tray.LONGEST)


class TheMenu(unittest.TestCase):
    def menu(self, running=(), starting=(), used=None):
        profiles = [{'id': f'p-{n}', 'name': name} for n, name in enumerate(['Zebra', 'alpha', 'Mail & Co', ''])]
        with mock.patch.multiple(server, running_processes={p: {'pid': 100 + n} for n, p in enumerate(running)}, _launching={p: None for p in starting}, load_profiles=lambda: profiles,
                                 _last_used=lambda: used or {}, sweep_closed_browsers=lambda: None):
            return server.icon_menu()

    def texts(self, items):
        return [None if i is tray.LINE else (i.text, self.texts(i.sub)) if i.sub is not None else i.text for i in items]

    def test_nothing_open(self):
        items = self.menu(used={'p-2': 50, 'p-0': 40})
        self.assertEqual(self.texts(items), ['Open the dashboard', None, 'No profile is open', ('Start a profile', ['Mail & Co', 'Zebra', 'alpha', 'p-3']), None, 'Show the log', 'Exit GhostCore'])
        self.assertTrue(items[0].main and items[0].do is server.open_dashboard)
        self.assertIsNone(items[2].do, 'it is only a text')

    def test_open_ones_with_what_can_be_done(self):
        texts = self.texts(self.menu(running=['p-0', 'p-1'], starting=['p-2']))
        windows = ['Show its windows', 'Stop']
        self.assertEqual(texts, ['Open the dashboard', None, ('alpha', windows), ('Zebra', windows), 'Mail & Co (starting)', 'Stop all 2', ('Start a profile', ['p-3']), None, 'Show the log', 'Exit GhostCore'])

    def test_each_line_means_its_own_profile(self):
        stopped = []
        with mock.patch.object(server, 'stop_profile', stopped.append):
            for item in self.menu(running=['p-0', 'p-1'])[2:4]:
                item.sub[1].do()
        self.assertEqual(stopped, ['p-1', 'p-0'])

    def test_exit_asks_when_profiles_are_open(self):
        for count, answer, wanted in ((0, None, [True]), (1, 'yes', [True]), (2, 'no', [False]), (2, 'cancel', [])):
            ended, icon = [], mock.Mock()
            icon.ask.return_value = answer
            with mock.patch.multiple(server, running_processes={str(n): {} for n in range(count)}, _icon={'tray': icon}, end_program=ended.append):
                server._exit_from_icon()
            self.assertEqual((ended, icon.ask.called), (wanted, count > 0), (count, answer))

    def test_a_start_that_fails_is_told_by_the_icon(self):
        for error, title, opened in (({'text': 'The proxy does not answer.'}, 'Shop: not started', 0), ({'text': 'Another country.', 'ask': 'country'}, 'Shop: waits for your yes', 1)):
            icon, pages = mock.Mock(), []
            with mock.patch.multiple(server, _icon={'tray': icon}, launch_errors={'p-1': error}, _launching={}, api_launch=lambda req, data: {}, open_dashboard=lambda: pages.append(1)):
                server._start_from_icon('p-1', 'Shop')
            icon.say.assert_called_once_with(title, error['text'])
            self.assertEqual(len(pages), opened)
        icon = mock.Mock()
        with mock.patch.multiple(server, _icon={'tray': icon}, api_launch=mock.Mock(side_effect=server.ApiError(500, 'No engine.'))):
            server._start_from_icon('p-1', 'Shop')
        icon.say.assert_called_once_with('Shop: not started', 'No engine.')
        icon = mock.Mock()
        with mock.patch.multiple(server, _icon={'tray': icon}, launch_errors={}, _launching={}, api_launch=lambda req, data: {}, running_processes={'p-1': {'warnings': ['Another address.']}}):
            server._start_from_icon('p-1', 'Shop')
        icon.say.assert_called_once_with('Shop', 'Another address.')


class StartWithoutAWindow(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.said = os.path.join(folder.name, 'said.log')
        patch = mock.patch.multiple(start_in_tray, SAID=self.said, PATIENCE=20)
        patch.start()
        self.addCleanup(patch.stop)

    def start(self, code):
        out, kept = [], []
        real = start_in_tray.start
        with mock.patch.object(start_in_tray, 'start', lambda command, f: kept.append(real(command, f)) or kept[0]), mock.patch('builtins.print', lambda *a: out.append(' '.join(a))):
            answer = start_in_tray.main([], [sys.executable, '-c', code])
        self.addCleanup(lambda: (kept[0].kill(), kept[0].wait()))
        return answer, '\n'.join(out), kept[0]

    def test_it_waits_until_the_server_answers_and_leaves_it_running(self):
        answer, out, program = self.start("import time; time.sleep(1); print('  GhostCore dashboard: http://localhost:1/', flush=True); time.sleep(30)")
        self.assertEqual((answer, program.poll()), (0, None))
        self.assertIn('beside the clock', out)

    def test_it_runs_already(self):
        answer, out, _p = self.start("print('GhostCore is already running.')")
        self.assertEqual((answer, out), (0, '  GhostCore is already running.'))

    def test_it_does_not_start(self):
        answer, out, _p = self.start("import sys; print('line 1'); sys.exit('Port 3000 is used by other.exe')")
        self.assertEqual(answer, 1)
        self.assertIn('Port 3000 is used by other.exe', out)
        self.assertEqual(self.start('import sys; sys.exit(3)')[1], '  It ended at once (code 3) and said nothing.')

    def test_nobody_answers(self):
        with mock.patch.object(start_in_tray, 'PATIENCE', 1):
            answer, out, _p = self.start('import time; time.sleep(30)')
        self.assertEqual(answer, 1)
        self.assertIn('did not answer within 1 seconds', out)


class ASecondStart(unittest.TestCase):
    """Something listens on the port already.  Without a window the person sees nothing but what the starter shows, and that stays on the screen only when the start did not succeed."""
    def start(self, answers, free=True):
        asked, opened, said = [], [], []

        def ask(method, path, token, timeout=5.0):
            asked.append(path)
            if path == '/api/session/login-code':
                self.assertGreaterEqual(timeout, 15, 'one that is just starting on a slow PC answers late, and would be taken for an old one')
            return answers.get(path, (None, {}))
        with mock.patch.multiple(server, _ask_local=ask, _wait_for_free_port=lambda seconds: free, _open_in_browser=opened.append, _listening_pids=lambda port: [4711], _process_image_name=lambda pid: 'other.exe'), \
                mock.patch.object(server.cdp_client, 'kill_process_tree', side_effect=AssertionError('nothing is killed')), mock.patch('builtins.print', lambda *a, **k: said.append(' '.join(a))):
            with self.assertLogs(server.logger, 'ERROR') if not answers else mock.MagicMock():
                return server.hand_over(), asked, opened, ' '.join(said)

    @staticmethod
    def hello(build, running):
        return {'/api/session/login-code': (200, {'app': 'GhostCore', 'build': build, 'running': running, 'code': 'c0de'})}

    def test_the_same_one_opens_the_dashboard(self):
        for running in (0, 2):
            answer, asked, opened, said = self.start(self.hello(server.BUILD, running))
            self.assertEqual((answer, asked, len(opened)), (None, ['/api/session/login-code'], 1))
            self.assertIn('already running', said)

    def test_an_older_one_gives_way(self):
        answer, asked, opened, _said = self.start(self.hello('older', 0))
        self.assertEqual((answer, asked, opened), (True, ['/api/session/login-code', '/api/system/quit'], []))

    def test_an_older_one_with_open_profiles_stays_and_that_is_no_success(self):
        answer, asked, opened, said = self.start(self.hello('older', 1))
        self.assertEqual((answer, asked, len(opened)), (False, ['/api/session/login-code'], 1))
        self.assertIn('has open profiles', said)

    def test_another_program(self):
        self.assertIs(self.start({})[0], False)

    def test_two_at_the_same_moment(self):
        """start.bat clicked twice: whichever is slower finds the port taken, and must not report a failure"""
        with h.Server(profiles=[h.profile('p-1')], start=False) as s:
            both = [subprocess.Popen([sys.executable, 'server.py', '--no-browser'], cwd=s.app, env=s.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) for _ in range(2)]
            try:
                deadline = time.time() + 40
                while all(p.poll() is None for p in both) and time.time() < deadline:
                    time.sleep(0.1)
                self.assertEqual(sorted(str(p.poll()) for p in both), ['0', 'None'])
                self.assertEqual(s.call('GET', '/api/version')[0], 200)
            finally:
                for p in both:
                    if p.poll() is None:
                        p.kill()
                    p.communicate()


class TheEnd(unittest.TestCase):
    def test_exit_with_and_without_the_browsers(self):
        h.need_browser()
        for close in (True, False):
            with h.Server(profiles=[h.profile('p-1')], browser=True) as s:
                self.assertIs(s.call('GET', '/api/version')[1]['icon'], False)
                s.call('POST', '/api/profiles/launch', {'id': 'p-1'})
                s.wait_active(['p-1'])
                pid = int(subprocess.run(['pgrep', '-of', os.path.join(s.tmp, 'GhostCoreProfiles')], capture_output=True, text=True).stdout.split()[0])
                self.assertEqual(s.call('POST', '/api/system/exit', {'close': close}), (200, {'success': True}))
                self.assertEqual(s.proc.wait(30), 0)
                there = os.path.exists(f'/proc/{pid}') and 'Z' not in open(f'/proc/{pid}/stat', encoding='utf-8').read().rsplit(')', 1)[1][:3]
                self.assertEqual(there, not close)
                if there:
                    os.kill(pid, 9)

    def test_only_with_a_login(self):
        with h.Server() as s:
            self.assertEqual(s.raw('POST', '/api/system/exit', {'close': True}, token=None)[0], 401)
            time.sleep(0.8)
            self.assertIsNone(s.proc.poll())


class AfterLaunch(unittest.TestCase):
    """Who clicks "Launch" wants to see the window; a script leaves the person's windows alone."""

    def launch(self, front, **patches):
        profile, laid = {'id': 'prof-t', 'name': 'Shop'}, patches.pop('lay_on_top', mock.Mock(return_value=True))
        with mock.patch.multiple(server, load_profiles=lambda: [profile], open_profile=lambda *a, **k: {'pid': 77, 'port': None, 'notes': [], 'warnings': []}, running_processes={}, launch_errors={}), \
                mock.patch.multiple(tray, AVAILABLE=patches.get('windows', True), lay_on_top=laid), mock.patch.object(server.time, 'sleep'):
            server._launch_in_background(profile, None, front=front)
            return laid, dict(server.launch_errors), sorted(server.running_processes)

    def test_its_window_is_laid_over_the_others(self):
        laid, errors, running = self.launch(True)
        laid.assert_called_once_with(77)
        self.assertEqual((errors, running), ({}, ['prof-t']))

    def test_not_for_a_script_and_not_on_another_system(self):
        self.assertFalse(self.launch(False)[0].called)
        self.assertFalse(self.launch(True, windows=False)[0].called)

    def test_a_window_that_comes_late_or_never(self):
        self.assertEqual(self.launch(True, lay_on_top=mock.Mock(side_effect=[False, False, True]))[0].call_count, 3)
        self.assertEqual(self.launch(True, lay_on_top=mock.Mock(return_value=False))[0].call_count, 20)
        _laid, errors, running = self.launch(True, lay_on_top=mock.Mock(side_effect=OSError('no desktop')))
        self.assertEqual((errors, running), ({}, ['prof-t']), 'the profile runs all the same')


# A program with one window; its handle is printed, and it ends with its standard input.
WINDOW = r'''
import ctypes, sys, threading
from ctypes import wintypes as w
user = ctypes.WinDLL('user32')
user.CreateWindowExW.restype, user.CreateWindowExW.argtypes = w.HWND, [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[ctypes.c_int] * 4, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
window = user.CreateWindowExW(0, 'Static', sys.argv[1], 0x10CF0000, 40, 40, 500, 300, None, None, None, None)
print(window, flush=True)
threading.Thread(target=lambda: (sys.stdin.read(), user.PostThreadMessageW(first, 0x0012, 0, 0)), daemon=True).start()
first = ctypes.WinDLL('kernel32').GetCurrentThreadId()
m = w.MSG()
while user.GetMessageW(ctypes.byref(m), None, 0, 0) > 0:
    user.DispatchMessageW(ctypes.byref(m))
'''


@unittest.skipUnless(tray.AVAILABLE, 'only on Windows')
class OnTop(unittest.TestCase):
    """Windows opens the window of a program that nobody works with behind the others: "Launch" lays it over them."""

    def order(self, *windows):
        """These windows, the one on top first."""
        import ctypes
        found = []
        look = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(lambda window, _more: found.append(window) or 1)
        ctypes.WinDLL('user32').EnumWindows(look, None)
        return [x for x in found if x in windows]

    def test_a_covered_window_comes_above_the_others(self):
        import ctypes
        programs = []
        try:
            for name in ('below', 'above'):
                programs.append(subprocess.Popen([sys.executable, '-c', WINDOW, name], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
                programs[-1].window = int(programs[-1].stdout.readline())
            below, above = programs
            user = ctypes.WinDLL('user32')
            user.SetWindowPos.argtypes = [ctypes.c_void_p] * 2 + [ctypes.c_int] * 4 + [ctypes.c_uint]
            user.SetWindowPos(above.window, 0, 0, 0, 0, 0, 0x13)
            self.assertEqual(self.order(below.window, above.window), [above.window, below.window])
            self.assertTrue(tray.lay_on_top(below.pid))
            end = time.time() + 8
            while self.order(below.window, above.window)[0] != below.window and time.time() < end:
                time.sleep(0.05)
            self.assertEqual(self.order(below.window, above.window), [below.window, above.window])
            time.sleep(0.3)
            self.assertFalse(user.GetWindowLongW(ctypes.c_void_p(below.window), -20) & 8, 'it must not stay "always on top"')
            self.assertFalse(tray.lay_on_top(0))
        finally:
            for program in programs:
                program.communicate('', timeout=10)


@unittest.skipUnless(tray.AVAILABLE, 'only on Windows')
class TheIcon(unittest.TestCase):
    """(On a server without a taskbar the icon itself cannot be shown; its window and menu work all the same.)"""

    def test_click_menu_and_end(self):
        import ctypes
        did, problems, tip = [], [], ['GhostCore']
        items = [tray.Item('Open', do=lambda: did.append('open'), main=True), tray.LINE, tray.Item('Shop & Co', sub=[tray.Item('Stop', do=lambda: did.append('stop'))]), tray.Item('nothing')]
        icon = tray.Tray('GhostCore test', os.path.join(ROOT, 'favicon.ico'), lambda: items, lambda: did.append('click'), lambda: tip[0], lambda: did.append('ended'), problems.append)
        icon.say('early', 'before the window is there')
        thread = threading.Thread(target=icon.run, daemon=True)
        thread.start()
        self.assertTrue(icon.ready.wait(20))
        self.assertEqual(ctypes.sizeof(tray._Icon), 976 if sys.maxsize > 2 ** 32 else 956)
        self.assertTrue(icon._picture)
        post = icon._user.PostMessageW

        def until(look):
            deadline = time.time() + 8
            while not look() and time.time() < deadline:
                time.sleep(0.05)
            return bool(look())
        icon.new_style = True
        post(icon.window, tray._FROM_ICON, 0, 1 << 16 | tray._SELECT)
        self.assertTrue(until(lambda: did == ['click']), did)
        actions = []
        menu = icon.build(items, actions)
        self.assertEqual(icon._user.GetMenuItemCount(ctypes.c_void_p(menu)), 4)
        for do in actions:
            do()
        self.assertEqual(did, ['click', 'open', 'stop'])
        icon._user.DestroyMenu(menu)
        post(icon.window, tray._END, 1, 0)
        self.assertTrue(until(lambda: did[-1] == 'ended'))
        icon.stop()
        thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(problems, [])

    def test_what_goes_wrong_in_an_action_is_told(self):
        problems = []
        icon = tray.Tray('x', '', list, None, problem=problems.append)
        icon.run_aside(lambda: 1 / 0)
        time.sleep(0.5)
        self.assertEqual(problems, ['ZeroDivisionError: division by zero'])


if __name__ == '__main__':
    unittest.main()

"""Arranging the windows of the open profiles (window_layout.py): where they go, and, on Windows, that they really go there.

Run: python -m unittest tests.test_window_layout -v"""
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server  # noqa: E402
import window_layout as wl  # noqa: E402
from test_tray import WINDOW  # noqa: E402


class Places(unittest.TestCase):
    def test_every_window_is_on_the_screen_and_big_enough(self):
        for area in ((0, 0, 1920, 1040), (0, 0, 1366, 728), (-2560, 100, 2560, 1400), (1920, 0, 1080, 1880), (0, 0, 3840, 2100), (0, 40, 800, 560)):
            left, top, width, height = area
            for how in ('tile', 'cascade'):
                for n in range(1, 41):
                    spots = wl.places(n, area, how)
                    self.assertEqual(len(spots), n)
                    for x, y, w, h in spots:
                        self.assertTrue(left <= x and top <= y and x + w <= left + width and y + h <= top + height, (area, how, n, x, y, w, h))
                        self.assertTrue(w >= 330 and h >= 210, (area, how, n, w, h))

    def test_side_by_side_nothing_is_covered(self):
        area = (0, 0, 1920, 1040)
        for n in range(1, 10):
            spots = wl.places(n, area, 'tile')
            self.assertEqual(sum(w * h for _x, _y, w, h in spots), 1920 * 1040, f'{n} windows use the whole screen')
            for i, (x, y, w, h) in enumerate(spots):
                for x2, y2, w2, h2 in spots[i + 1:]:
                    self.assertTrue(x + w <= x2 or x2 + w2 <= x or y + h <= y2 or y2 + h2 <= y)
        self.assertEqual(wl.places(2, area, 'tile'), [(0, 0, 960, 1040), (960, 0, 960, 1040)])
        self.assertEqual(wl.places(2, (0, 0, 1080, 1880), 'tile'), [(0, 0, 1080, 940), (0, 940, 1080, 940)], 'an upright screen')

    def test_one_behind_the_other_shows_every_title(self):
        spots = wl.places(5, (0, 0, 1920, 1040), 'cascade')
        self.assertEqual(len({(x, y) for x, y, _w, _h in spots}), 5)
        self.assertTrue(all(b[1] - a[1] >= 30 for a, b in zip(spots, spots[1:])))


class OverTheApi(unittest.TestCase):
    def ask(self, data, moved=1, available=True, running=(('p-1', 11), ('p-2', 22))):
        with mock.patch.object(server, 'running_processes', {k: {'pid': v} for k, v in running}), mock.patch.multiple(wl, AVAILABLE=available, arrange=mock.Mock(return_value=moved)) as _:
            return server.api.api_windows(None, data), wl.arrange.call_args

    def test_the_open_ones_are_moved(self):
        self.assertEqual(self.ask({'ids': ['p-1', 'p-2', 'p-3'], 'how': 'tile', 'screen': 1}, 2), ({'success': True, 'windows': 2}, mock.call([11, 22], 'tile', 1)))
        self.assertEqual(self.ask({'ids': ['p-2'], 'how': 'front'})[1], mock.call([22], 'front', 0))

    def test_what_is_refused(self):
        for status, data, more in ((400, {'ids': ['p-1'], 'how': 'upside down'}, {}), (400, {'ids': ['p-1'], 'how': 'tile', 'screen': '1'}, {}), (400, {'ids': 'p-1', 'how': 'tile'}, {}), (400, {'ids': ['../x'], 'how': 'tile'}, {}),
                                   (501, {'ids': ['p-1'], 'how': 'tile'}, {'available': False}), (409, {'ids': ['p-1'], 'how': 'tile'}, {'moved': 0})):
            with self.assertRaises(server.api.ApiError) as problem:
                self.ask(data, **more)
            self.assertEqual(problem.exception.status, status, data)


@unittest.skipUnless(wl.AVAILABLE, 'only on Windows')
class RealWindows(unittest.TestCase):
    def setUp(self):
        import ctypes
        from ctypes import wintypes as w
        self.user = ctypes.WinDLL('user32')
        self.user.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
        self.user.IsIconic.argtypes = self.user.IsZoomed.argtypes = [w.HWND]
        self.user.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
        self.programs = []
        for name in ('one', 'two', 'three'):
            self.programs.append(subprocess.Popen([sys.executable, '-c', WINDOW, name], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
            self.programs[-1].window = int(self.programs[-1].stdout.readline())
        self.addCleanup(lambda: [p.communicate('', timeout=10) for p in self.programs])

    def rect(self, program):
        import ctypes
        from ctypes import wintypes as w
        r = w.RECT()
        self.user.GetWindowRect(program.window, ctypes.byref(r))
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    def until(self, look):
        end = time.time() + 8
        while not look() and time.time() < end:
            time.sleep(0.05)
        return look()

    def test_they_go_where_they_should(self):
        one, two, three = self.programs
        main = wl.screens()[0]
        self.assertTrue(main['main'] and main['width'] > 0, main)
        area = (main['x'], main['y'], main['width'], main['height'])
        self.user.ShowWindow(two.window, 3)                                         # one in full size, one in the taskbar
        self.user.ShowWindow(three.window, 6)
        self.assertTrue(self.until(lambda: self.user.IsZoomed(two.window) and self.user.IsIconic(three.window)))
        for how in ('tile', 'cascade'):
            self.assertEqual(wl.arrange([p.pid for p in self.programs], how), 3)
            wanted = wl.places(3, area, how)
            self.assertTrue(self.until(lambda: [self.rect(p) for p in self.programs] == wanted), (how, [self.rect(p) for p in self.programs], wanted))
            self.assertFalse(any(self.user.IsIconic(p.window) or self.user.IsZoomed(p.window) for p in self.programs))
        self.assertEqual(wl.arrange([one.pid, two.pid], 'minimize'), 2)
        self.assertTrue(self.until(lambda: self.user.IsIconic(one.window) and self.user.IsIconic(two.window)) and not self.user.IsIconic(three.window))
        before = self.rect(three)
        self.assertEqual(wl.arrange([one.pid, three.pid], 'front'), 2)
        self.assertTrue(self.until(lambda: self.rect(one) == wl.places(3, area, 'cascade')[0]), 'back where it was')
        self.assertEqual(self.rect(three), before, 'brought forward, not moved')
        for how in wl.HOW:
            self.assertEqual(wl.arrange([0], how), 0)


if __name__ == '__main__':
    unittest.main()

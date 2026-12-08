"""GhostCore is Windows-only: profiles saved by older versions with a macOS / Linux / mobile claim are converted.
Run: python -m unittest discover -s tests -v"""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import os_support  # noqa: E402
import gpu_strings  # noqa: E402

MAC = {
    'id': 'p1', 'name': 'Old Mac', 'os': 'macOS Sonoma', 'group': 'Mac', 'tags': ['macOS', 'work'],
    'useragent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36',
    'resolution': {'width': 1728, 'height': 1117, 'dpr': 2},
    'hardware': {'webGlVendor': 'Google Inc. (Apple)', 'webGlRenderer': 'ANGLE (Apple, ANGLE Metal Renderer: Apple M3 Max, Unspecified Version)'},
}
LINUX = {
    'id': 'p2', 'name': 'Old Linux', 'os': 'Ubuntu 24.04 LTS', 'group': 'Linux Workstations', 'tags': ['Ubuntu'],
    'useragent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
    'hardware': {'webGlVendor': 'Google Inc. (NVIDIA Corporation)', 'webGlRenderer': 'ANGLE (NVIDIA Corporation, NVIDIA GeForce RTX 4090/PCIe/SSE2, OpenGL 4.5.0 NVIDIA 535.154.05)'},
}
WINDOWS = {
    'id': 'p3', 'name': 'Win', 'os': 'Windows 11', 'group': 'Desktops', 'tags': ['Windows 11'],
    'useragent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36',
    'resolution': {'width': 1920, 'height': 1080, 'dpr': 1.25},
    'hardware': {'webGlVendor': 'Google Inc. (NVIDIA)', 'webGlRenderer': 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)'},
}


class ConversionTests(unittest.TestCase):
    def check_is_windows(self, p):
        self.assertTrue(p['os'].startswith('Windows'))
        self.assertIn('Windows NT 10.0', p['useragent'])
        self.assertNotIn('Macintosh', p['useragent'])
        self.assertNotIn('Linux', p['useragent'])
        self.assertTrue(gpu_strings.is_real_shape(p['hardware']['webGlVendor'], p['hardware']['webGlRenderer']))
        self.assertNotIn(p.get('group'), ('Mac', 'Linux Workstations'))
        self.assertFalse({str(t).lower() for t in p.get('tags', [])} & {'macos', 'ubuntu', 'linux'})

    def test_mac_profile_becomes_windows_and_keeps_its_chrome_major(self):
        p = copy.deepcopy(MAC)
        reasons = os_support.to_windows(p)
        self.assertTrue(reasons)
        self.check_is_windows(p)
        self.assertIn('Chrome/130.0.0.0', p['useragent'])
        self.assertEqual(p['resolution']['dpr'], 1, 'a Retina scale factor means nothing on the converted profile')
        self.assertEqual(p['tags'], ['Windows 11', 'work'])
        self.assertEqual(p['name'], 'Old Mac', 'only the system claim changes')

    def test_linux_profile_becomes_windows(self):
        p = copy.deepcopy(LINUX)
        self.assertTrue(os_support.to_windows(p))
        self.check_is_windows(p)

    def test_windows_profile_is_left_exactly_as_it_was(self):
        p = copy.deepcopy(WINDOWS)
        self.assertEqual(os_support.to_windows(p), [])
        self.assertEqual(p, WINDOWS)

    def test_conversion_is_idempotent(self):
        p = copy.deepcopy(MAC)
        os_support.to_windows(p)
        again = copy.deepcopy(p)
        self.assertEqual(os_support.to_windows(again), [])
        self.assertEqual(again, p)

    def test_junk_input_does_not_raise(self):
        for junk in (None, [], 'x', {}, {'os': None, 'hardware': 'nope'}):
            os_support.to_windows(junk)


class ShippedCodeTests(unittest.TestCase):
    def test_no_os_choice_is_offered_anywhere(self):
        root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
        for fname in ('app.js', 'index.html'):
            with open(os.path.join(root, fname), encoding='utf-8') as f:
                text = f.read()
            for word in ('Macintosh', 'MacIntel', 'Ubuntu', 'Fedora', 'macOS Sonoma', 'Linux x86_64'):
                self.assertNotIn(word, text, f'{fname} still offers {word}')


if __name__ == '__main__':
    unittest.main()

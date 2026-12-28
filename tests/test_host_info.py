"""host_info: what this PC really is.  The snapshot parser, the cache and its invalidation, the system fallback and the Windows
platformVersion rule.  The browser run itself is exercised by tests/mismatch_probe (real Chromium).
Run: python -m unittest discover -s tests -v"""
import json
import os
import platform
import socket
import sys
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
import host_info  # noqa: E402

REAL_WIN11 = {   # what a real Chromium 152 on the Windows 11 test PC posted (tests/mismatch_probe report)
    'threads': 12, 'deviceMemory': 16, 'screen': [1920, 1080], 'avail': [1920, 1032], 'dpr': 1,
    'uad': {'platformVersion': '19.0.0', 'architecture': 'x86'}, 'uadPlatform': 'Windows',
    'gl': {'vendor': 'Google Inc. (AMD)', 'renderer': 'ANGLE (AMD, AMD Radeon(TM) Graphics (0x00001681) Direct3D11 vs_5_0 ps_5_0, D3D11)'},
    'webgpu': {'vendor': 'amd', 'architecture': 'rdna-2'},
}


class PageServerTests(unittest.TestCase):
    def test_nobody_can_share_the_port_of_the_page_our_browser_reads(self):
        """On Windows any program could take the visitors of a port that was opened with SO_REUSEADDR, Python's usual setting."""
        server = host_info.PageServer(('127.0.0.1', 0), BaseHTTPRequestHandler)
        try:
            other = socket.socket()
            other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            with other, self.assertRaises(OSError):
                other.bind(server.server_address[:2])
                other.listen()
            self.assertEqual((server.server_name, server.server_port), server.server_address[:2])
        finally:
            server.server_close()


class ParseTests(unittest.TestCase):
    def test_windows_11_is_recognised_from_the_platform_version(self):
        h = host_info._from_browser(REAL_WIN11, '152.0.1')
        self.assertEqual((h['source'], h['threads'], h['deviceMemory'], h['screen'], h['dpr'], h['os'], h['platformVersion']),
                         ('browser', 12, 16, [1920, 1080], 1.0, 'Windows 11', '19.0.0'))

    def test_windows_10_is_recognised(self):
        raw = dict(REAL_WIN11, uad={'platformVersion': '10.0.0'})
        self.assertEqual(host_info._from_browser(raw, 'k')['os'], 'Windows 10')

    def test_a_page_that_saw_nothing_is_not_trusted(self):
        self.assertIsNone(host_info._from_browser({}, 'k'))
        self.assertIsNone(host_info._from_browser({'error': 'x'}, 'k'))
        self.assertIsNone(host_info._from_browser({'threads': 4}, 'k'))      # no screen

    def test_scale_is_kept(self):
        raw = dict(REAL_WIN11, dpr=1.25, screen=[1536, 864])
        h = host_info._from_browser(raw, 'k')
        self.assertEqual((h['dpr'], h['screen']), (1.25, [1536, 864]))


class PlatformVersionTests(unittest.TestCase):
    def test_own_system_uses_the_real_value(self):
        host = {'os': 'Windows 11', 'platformVersion': '19.0.0'}
        self.assertEqual(host_info.platform_version_for('Windows 11', host), '19.0.0')

    def test_windows_10_is_always_10(self):
        self.assertEqual(host_info.platform_version_for('Windows 10', {'os': 'Windows 11', 'platformVersion': '19.0.0'}), '10.0.0')
        self.assertEqual(host_info.platform_version_for('Windows 10', None), '10.0.0')

    def test_unknown_windows_11_gets_a_generic_value(self):
        self.assertEqual(host_info.platform_version_for('Windows 11', None), '15.0.0')


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='gc_host_')
        self.file = os.path.join(self.tmp, 'host_snapshot.json')
        self._old = (host_info.SNAPSHOT_FILE, host_info._cache, host_info._inflight, host_info._chrome_key)
        host_info.SNAPSHOT_FILE = self.file
        host_info._cache = None
        host_info._inflight = None
        host_info._chrome_key = lambda path: '152.0.7977.82'

    def tearDown(self):
        host_info.SNAPSHOT_FILE, host_info._cache, host_info._inflight, host_info._chrome_key = self._old

    def test_snapshot_is_stored_and_read_back(self):
        h = host_info._from_browser(REAL_WIN11, '152.0.7977.82')
        host_info._write_file(h, '152.0.7977.82')
        host_info._cache = None
        got = host_info.current('chrome.exe')
        self.assertEqual((got['source'], got['threads'], got['os']), ('browser', 12, 'Windows 11'))

    def test_a_new_browser_version_discards_the_snapshot(self):
        host_info._write_file(host_info._from_browser(REAL_WIN11, 'old'), 'old')
        host_info._cache = None
        self.assertEqual(host_info.current('chrome.exe')['source'], 'system')

    def test_a_new_windows_build_discards_the_snapshot(self):
        host_info._write_file(host_info._from_browser(REAL_WIN11, '152.0.7977.82'), '152.0.7977.82')
        with open(self.file, encoding='utf-8') as f:
            doc = json.load(f)
        doc['windowsBuild'] = 'some other build'
        with open(self.file, 'w', encoding='utf-8') as f:
            json.dump(doc, f)
        host_info._cache = None
        self.assertEqual(host_info.current('chrome.exe')['source'], 'system')

    def test_corrupt_snapshot_is_ignored(self):
        with open(self.file, 'w', encoding='utf-8') as f:
            f.write('{not json')
        self.assertEqual(host_info.current('chrome.exe')['source'], 'system')

    def test_invalidate_removes_the_file(self):
        host_info._write_file(host_info._from_browser(REAL_WIN11, '152.0.7977.82'), '152.0.7977.82')
        host_info.invalidate()
        self.assertFalse(os.path.exists(self.file))

    def test_limits_can_be_switched_off(self):
        host_info._write_file(host_info._from_browser(REAL_WIN11, '152.0.7977.82'), '152.0.7977.82')
        host_info._cache = None
        os.environ['GHOSTCORE_HOST_LIMITS'] = '0'
        try:
            self.assertIsNone(host_info.limits('chrome.exe'))
        finally:
            del os.environ['GHOSTCORE_HOST_LIMITS']
        self.assertEqual(host_info.limits('chrome.exe')['threads'], 12)

    def test_system_values_have_threads_and_memory(self):
        s = host_info.system_values()
        self.assertEqual(s['source'], 'system')
        self.assertGreaterEqual(s['threads'] or 0, 1)
        self.assertIn(s['deviceMemory'], (2, 4, 8, 16, 32))


if __name__ == '__main__':
    unittest.main()


class AvailInsetTests(unittest.TestCase):
    """screen.availHeight / availWidth: the taskbar of this PC when the claim is its own system, else the usual one."""

    def test_real_value_on_the_pcs_own_system(self):
        h = host_info._from_browser(REAL_WIN11, 'k')
        self.assertEqual(host_info.avail_inset('Windows 11', h), (0, 48))          # 1080 - 1032, as measured on the real PC

    def test_a_hidden_taskbar_is_zero(self):
        h = host_info._from_browser(dict(REAL_WIN11, avail=[1920, 1080]), 'k')
        self.assertEqual(host_info.avail_inset('Windows 11', h), (0, 0))

    def test_other_systems_get_their_usual_taskbar(self):
        h = host_info._from_browser(REAL_WIN11, 'k')
        self.assertEqual(host_info.avail_inset('Windows 10', h), (0, 40))
        self.assertEqual(host_info.avail_inset('Windows 11', None), (0, 48))
        self.assertEqual(host_info.avail_inset('Windows 10', {}), (0, 40))

    def test_a_taskbar_at_a_side_or_nonsense_is_not_trusted(self):
        side = host_info._from_browser(dict(REAL_WIN11, avail=[1860, 1080]), 'k')
        self.assertEqual(host_info.avail_inset('Windows 11', side), (0, 48))
        huge = host_info._from_browser(dict(REAL_WIN11, avail=[1920, 500]), 'k')
        self.assertEqual(host_info.avail_inset('Windows 11', huge), (0, 48))


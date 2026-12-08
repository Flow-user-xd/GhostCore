"""Installed-Chromium version detection: must read chrome.exe itself and ignore stale '<version>.manifest' files.
Run: python -m unittest discover -s tests -v"""
import os
import shutil
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import stealth_engine  # noqa: E402


VS_KEY = 'VS_VERSION_INFO'.encode('utf-16-le')

# Real bytes from chrome.exe 158.0.8127.88 (Ungoogled Chromium, Windows x64), 48 before and 24 after the four signature bytes, at the
# first place they occur: the constant of a version-resource check inside the program's own CODE, 1 MB before the real block.
# GhostCore once read the bytes behind it as version 256.47404.40680.0.
CODE_DECOY = bytes.fromhex('2430488b05949008004831e048894424284c8b7a0849c1e7034d85ff0f84b50000004889ce4c8b224531ed0f57f648bd'
                           'bd04effe00000100488d7c24204b8b1c2cb900010000e89e')


def version_resource(version=(152, 0, 7977, 82)):
    """What a real VERSIONINFO resource looks like: wLength, wValueLength, wType, the key, padding, then VS_FIXEDFILEINFO."""
    ms, ls = (version[0] << 16) | version[1], (version[2] << 16) | version[3]
    return (struct.pack('<HHH', 0x048C, 0x34, 0) + VS_KEY + b'\x00\x00' + b'\x00\x00' +
            struct.pack('<IIIIII', 0xFEEF04BD, 0x00010000, ms, ls, ms, ls))


def fake_exe(path, version=(152, 0, 7977, 82), junk=4096, before=b''):
    """A file that contains a VS_FIXEDFILEINFO block like a real Windows executable (`before`: bytes placed ahead of it)."""
    with open(path, 'wb') as f:
        f.write(b'MZ' + b'\x00' * junk + before + b'\x00' * 64 + version_resource(version) + b'\x00' * junk)


class PeVersionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='gc_ver_')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_reads_product_version(self):
        exe = os.path.join(self.tmp, 'chrome.exe')
        fake_exe(exe, (152, 0, 7977, 82))
        self.assertEqual(stealth_engine._read_pe_product_version(exe), '152.0.7977.82')

    def test_ignores_a_signature_followed_by_nonsense(self):
        exe = os.path.join(self.tmp, 'chrome.exe')
        fake_exe(exe, (153, 0, 8010, 36))
        self.assertEqual(stealth_engine._read_pe_product_version(exe), '153.0.8010.36')

    def test_a_signature_inside_program_code_is_not_a_version_block(self):
        exe = os.path.join(self.tmp, 'chrome.exe')
        fake_exe(exe, (158, 0, 8127, 88), before=b'\x90' * 200 + CODE_DECOY + b'\x90' * 200)
        self.assertEqual(stealth_engine._read_pe_product_version(exe), '158.0.8127.88')

    def test_only_the_code_constant_gives_no_version(self):
        exe = os.path.join(self.tmp, 'chrome.exe')
        with open(exe, 'wb') as f:
            f.write(b'MZ' + b'\x00' * 2000 + CODE_DECOY + b'\x00' * 2000)
        self.assertIsNone(stealth_engine._read_pe_product_version(exe))

    def test_the_old_reader_would_have_taken_the_decoy(self):
        # documents why the key check exists: the decoy passes every other test the reader makes
        ms, ls = struct.unpack_from('<II', CODE_DECOY, 48 + 16)
        parts = (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)
        self.assertEqual(struct.unpack_from('<I', CODE_DECOY, 48 + 4)[0], 0x00010000)
        self.assertTrue(60 <= parts[0] <= 400 and parts[2] > 0, parts)

    def test_file_without_version_resource(self):
        exe = os.path.join(self.tmp, 'other.exe')
        with open(exe, 'wb') as f:
            f.write(b'MZ' + b'\x00' * 5000)
        self.assertIsNone(stealth_engine._read_pe_product_version(exe))

    def test_missing_file(self):
        self.assertIsNone(stealth_engine._read_pe_product_version(os.path.join(self.tmp, 'nope.exe')))

    def test_stale_manifests_do_not_win_by_being_higher(self):
        exe = os.path.join(self.tmp, 'chrome.exe')
        open(exe, 'wb').close()
        now = 1_800_000_000
        os.utime(exe, (now, now))
        for version, offset in (('148.0.7778.215', -5_000_000), ('152.0.7977.82', 2), ('153.0.8010.36', -9_000_000),
                                ('153.0.8010.52', -1_000_000)):
            p = os.path.join(self.tmp, version + '.manifest')
            open(p, 'w').close()
            os.utime(p, (now + offset, now + offset))
        self.assertEqual(stealth_engine._manifest_version_next_to(exe), '152.0.7977.82')

    def test_no_manifests(self):
        exe = os.path.join(self.tmp, 'chrome.exe')
        open(exe, 'wb').close()
        self.assertIsNone(stealth_engine._manifest_version_next_to(exe))

    def test_missing_executable_gives_the_documented_fallback(self):
        self.assertEqual(stealth_engine._detect_installed_chromium_version(os.path.join(self.tmp, 'gone.exe')),
                         stealth_engine._VERSION_FALLBACK)

    @unittest.skipUnless(sys.platform == 'win32', 'exercises the Windows branch')
    def test_windows_branch_uses_the_pe_resource(self):
        exe = os.path.join(self.tmp, 'chrome.exe')
        fake_exe(exe, (152, 0, 7977, 82))
        self.assertEqual(stealth_engine._detect_installed_chromium_version(exe), ('152', '152.0.7977.82'))


class UserAgentSyncTests(unittest.TestCase):
    def test_old_and_new_majors_are_rewritten_to_the_installed_one(self):
        major, _ = stealth_engine.get_installed_chromium_version()
        for old in ('120.0.0.0', '130.0.6723.92', '199.0.0.0'):
            ua = f'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{old} Safari/537.36'
            self.assertIn(f'Chrome/{major}.0.0.0', stealth_engine.sanitize_user_agent(ua))

    def test_other_parts_of_the_ua_are_kept(self):
        ua = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36'
        out = stealth_engine.sanitize_user_agent(ua)
        self.assertIn('(Windows NT 10.0; Win64; x64)', out)
        self.assertTrue(out.endswith('Safari/537.36'))

    def test_non_windows_or_empty_user_agents_become_windows(self):
        for ua in ('', 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36',
                   'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36'):
            out = stealth_engine.sanitize_user_agent(ua)
            self.assertIn('(Windows NT 10.0; Win64; x64)', out)
            self.assertNotIn('Linux', out)
            self.assertNotIn('Macintosh', out)


if __name__ == '__main__':
    unittest.main()

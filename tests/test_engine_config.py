"""What the per-profile extension (config.js) is told about the screen: the CSS-pixel screen of this PC (claimed panel divided by its real
Windows scale) and the taskbar inset.  Both the extension getters and the DevTools emulation read the same numbers.
Run: python -m unittest discover -s tests -v"""
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
import stealth_engine as eng  # noqa: E402

HOST_125 = dict(source='browser', threads=20, deviceMemory=32, screen=[2048, 1152], avail=[2048, 1104], dpr=1.25, os='Windows 11', platformVersion='19.0.0')
HOST_100 = dict(source='browser', threads=12, deviceMemory=16, screen=[1920, 1080], avail=[1920, 1032], dpr=1.0, os='Windows 11', platformVersion='19.0.0')


def config_of(host, width, height, os_name='Windows 11'):
    with tempfile.TemporaryDirectory() as d, mock.patch.object(eng, '_host', lambda limits=True, wait=15.0: host):
        ext = eng.prepare_profile_extension('p1', d, 'Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)',
                                            8, 16, width=width, height=height, useragent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36',
                                            os_name=os_name, cdp_workers=True)
        text = open(os.path.join(ext, 'config.js'), encoding='utf-8').read()
    return {k: int(v) for k, v in re.findall(r'^\s+(width|height|availInsetW|availInsetH): (\d+)', text, re.M)}


class ConfigScreenTests(unittest.TestCase):
    def test_screen_is_in_css_pixels_at_a_scale_above_100_percent(self):
        cfg = config_of(HOST_125, 2560, 1440)
        self.assertEqual((cfg['width'], cfg['height']), (2048, 1152))         # 2560 / 1.25, 1440 / 1.25
        with mock.patch.object(eng, '_host', lambda limits=True, wait=15.0: HOST_125):
            self.assertEqual(tuple(eng.claimed_screen(2560, 1440)), (2048, 1152))   # the DevTools emulation / window size get the same

    def test_screen_at_100_percent_is_the_panel(self):
        cfg = config_of(HOST_100, 1920, 1080)
        self.assertEqual((cfg['width'], cfg['height']), (1920, 1080))

    def test_taskbar_is_the_real_one_on_the_pcs_own_system(self):
        cfg = config_of(HOST_100, 1920, 1080)
        self.assertEqual((cfg['availInsetW'], cfg['availInsetH']), (0, 48))
        cfg = config_of(HOST_125, 2560, 1440)
        self.assertEqual((cfg['availInsetW'], cfg['availInsetH']), (0, 48))   # 1152 - 1104

    def test_windows_10_claim_gets_the_windows_10_taskbar(self):
        cfg = config_of(HOST_100, 1920, 1080, os_name='Windows 10')
        self.assertEqual((cfg['availInsetW'], cfg['availInsetH']), (0, 40))

    def test_unknown_pc_gets_defaults(self):
        cfg = config_of(None, 1920, 1080)
        self.assertEqual((cfg['width'], cfg['height'], cfg['availInsetW'], cfg['availInsetH']), (1920, 1080, 0, 48))


def reported_by_config(host, threads, memory, beyond):
    """(cpuCores, memoryGb) written into the per-profile config.js for a claim of threads/memory."""
    with tempfile.TemporaryDirectory() as d, mock.patch.object(eng, '_host', lambda limits=True, wait=15.0: host):
        ext = eng.prepare_profile_extension('p2', d, 'Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4090 Laptop GPU (0x00002757) Direct3D11 vs_5_0 ps_5_0, D3D11)',
                                            threads, memory, width=1920, height=1080,
                                            useragent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36',
                                            os_name='Windows 11', cdp_workers=True, beyond_pc=beyond)
        text = open(os.path.join(ext, 'config.js'), encoding='utf-8').read()
    cores = int(re.search(r'cpuCores: (\d+)', text).group(1))
    mem = int(re.search(r'memoryGb: (\d+)', text).group(1))
    return cores, mem


class BeyondPcTests(unittest.TestCase):
    """A profile with the "allow claims this PC cannot really have" switch reports its own threads and memory; every other profile
    is held to this PC.  config.js and claimed_hardware (DevTools) must agree."""

    def test_without_the_switch_the_pc_is_the_limit(self):
        with mock.patch.object(eng, '_host', lambda limits=True, wait=15.0: HOST_100):
            self.assertEqual(eng.claimed_hardware(24, 32), (12, 16))
            self.assertEqual(eng.claimed_hardware(24, 32, beyond_pc=False), (12, 16))
        self.assertEqual(reported_by_config(HOST_100, 24, 32, False), (12, 16))

    def test_with_the_switch_the_profiles_own_values_are_used(self):
        with mock.patch.object(eng, '_host', lambda limits=True, wait=15.0: HOST_100):
            self.assertEqual(eng.claimed_hardware(24, 32, beyond_pc=True), (24, 32))
            self.assertEqual(eng.claimed_hardware(24, 64, beyond_pc=True), (24, 32), 'a 64 GB machine reports the largest value Chrome shows: 32')
        self.assertEqual(reported_by_config(HOST_100, 24, 32, True), (24, 32))

    def test_the_switch_is_for_the_profile_that_has_it(self):
        self.assertEqual(reported_by_config(HOST_100, 24, 32, True), (24, 32))
        self.assertEqual(reported_by_config(HOST_100, 24, 32, False), (12, 16))

    def test_a_claim_within_the_pc_is_the_same_either_way(self):
        for beyond in (False, True):
            self.assertEqual(reported_by_config(HOST_100, 8, 16, beyond), (8, 16))

    def test_the_screen_and_taskbar_do_not_change_with_the_switch(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(eng, '_host', lambda limits=True, wait=15.0: HOST_125):
            ext = eng.prepare_profile_extension('p3', d, 'Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)',
                                                8, 16, width=2560, height=1440, useragent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/153.0.0.0',
                                                os_name='Windows 11', cdp_workers=True, beyond_pc=True)
            text = open(os.path.join(ext, 'config.js'), encoding='utf-8').read()
        cfg = {k: int(v) for k, v in re.findall(r'^\s+(width|height|availInsetW|availInsetH): (\d+)', text, re.M)}
        self.assertEqual((cfg['width'], cfg['height']), (2048, 1152))


if __name__ == '__main__':
    unittest.main()

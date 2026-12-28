"""Profile hardware rules (profile_rules.py): the catalog describes real machines, every generator (preset, random, bulk, quick
random, defaults) produces ONE believable machine on every kind of PC, and normalize_profile() repairs anything else.
Run: python -m unittest discover -s tests -v"""
import copy
import os
import random
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
import gpu_strings  # noqa: E402
import profile_rules as pr  # noqa: E402

HOSTS = {
    'unknown': None,
    'system-only': dict(source='system', threads=12, deviceMemory=16, screen=None, dpr=None, os='Windows 11'),
    'this-pc (12 threads, 16 GB, FHD 100%, Win11)': dict(source='browser', threads=12, deviceMemory=16, screen=[1920, 1080], dpr=1.0, os='Windows 11'),
    'old-win10 (8 threads, 8 GB, 1366x768)': dict(source='browser', threads=8, deviceMemory=8, screen=[1366, 768], dpr=1.0, os='Windows 10'),
    'big-4k-150% (32 threads, 32 GB)': dict(source='browser', threads=32, deviceMemory=32, screen=[2560, 1440], dpr=1.5, os='Windows 11'),
    'qhd-125% (20 threads, 32 GB)': dict(source='browser', threads=20, deviceMemory=32, screen=[2048, 1152], dpr=1.25, os='Windows 11'),
    'laptop-fhd-125% (16 threads, 16 GB)': dict(source='browser', threads=16, deviceMemory=16, screen=[1536, 864], dpr=1.25, os='Windows 11'),
}
TINY = dict(source='browser', threads=4, deviceMemory=4, screen=[1366, 768], dpr=1.0, os='Windows 10')   # smaller than any machine in the catalog


def as_profile(hw, name='x'):
    return {'name': name, 'os': hw['os'], 'resolution': dict(hw['resolution']), 'hardware': dict(hw['hardware']), 'useragent': ''}


class CatalogTests(unittest.TestCase):
    def test_every_gpu_string_is_what_a_real_chrome_prints(self):
        for g in pr.GPUS:
            with self.subTest(gpu=g.key):
                self.assertTrue(gpu_strings.is_real_shape(g.vendor, g.renderer), g.renderer)
                self.assertEqual(g.vendor, 'Google Inc. (%s)' % g.token)
                self.assertEqual(pr.gpu_spec(g.vendor, g.renderer), g)

    def test_every_preset_is_a_machine_its_gpu_comes_in(self):
        for p in pr.PRESETS:
            g = pr.GPU_BY_KEY[p.gpu]
            with self.subTest(preset=p.id):
                self.assertIn(p.threads, g.threads, 'threads of the CPU do not fit the GPU class')
                self.assertIn(p.ram, g.ram)
                self.assertIn(tuple(p.panel), [(w, h) for w, h, _s in pr.PANELS[g.kind]])
                self.assertIn(p.threads, pr.THREAD_CHOICES)
                self.assertIn(p.ram, pr.RAM_CHOICES)

    def test_laptop_gpus_only_in_laptop_presets_and_desktop_gpus_only_in_desktops(self):
        for p in pr.PRESETS:
            g = pr.GPU_BY_KEY[p.gpu]
            laptop_cat = 'laptop' in p.category.lower() or 'ultrabook' in p.category.lower()
            with self.subTest(preset=p.id):
                self.assertEqual(g.kind.startswith('laptop'), laptop_cat, '%s (%s) is in category %s' % (g.name, g.kind, p.category))
                if g.kind == 'laptop-dgpu':
                    self.assertRegex(g.name, r'Laptop GPU$|^AMD Radeon RX \d{4}M$')

    def test_names_are_unique_and_ids_are_unique(self):
        self.assertEqual(len({p.id for p in pr.PRESETS}), len(pr.PRESETS))
        self.assertEqual(len({g.key for g in pr.GPUS}), len(pr.GPUS))
        self.assertEqual(len({g.renderer for g in pr.GPUS}), len(pr.GPUS))

    def test_real_captured_amd_680m_is_in_the_catalog(self):
        # captured on a real Windows PC (Ryzen 6000, Chromium 152): this exact string, WebGPU amd / rdna-2
        r = 'ANGLE (AMD, AMD Radeon(TM) Graphics (0x00001681) Direct3D11 vs_5_0 ps_5_0, D3D11)'
        self.assertEqual(pr.gpu_spec('Google Inc. (AMD)', r).key, 'amd680m')
        self.assertEqual(gpu_strings.webgpu_adapter(r), ('amd', 'rdna-2'))

    def test_old_780m_name_is_rewritten_to_the_one_chrome_prints(self):
        old = 'ANGLE (AMD, AMD Radeon 780M Graphics (0x000015BF) Direct3D11 vs_5_0 ps_5_0, D3D11)'
        p = {'os': 'Windows 11', 'resolution': {'width': 1920, 'height': 1200}, 'hardware': {'cpuCores': 16, 'memoryGb': 16, 'webGlVendor': 'Google Inc. (AMD)', 'webGlRenderer': old}}
        pr.normalize_profile(p, None)
        self.assertEqual(p['hardware']['webGlRenderer'], 'ANGLE (AMD, AMD Radeon(TM) 780M Graphics (0x000015BF) Direct3D11 vs_5_0 ps_5_0, D3D11)')

    def test_device_memory_values_follow_chrome_152(self):
        self.assertEqual([pr.device_memory(x) for x in (1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 128)], [2, 2, 2, 4, 4, 8, 8, 16, 16, 32, 32, 32, 32])      # halves round down, like Chrome


class GeneratorTests(unittest.TestCase):
    def check_machine(self, hw, host, label):
        p = as_profile(hw)
        self.assertEqual(pr.issues(p, host), [], label)
        self.assertEqual(pr.hard_issues(p, host), [], label)
        g = pr.gpu_spec(hw['hardware']['webGlVendor'], hw['hardware']['webGlRenderer'])
        self.assertIsNotNone(g, label)
        self.assertEqual(hw['hardware']['webGlVendor'], g.vendor, label)
        if host:
            if host.get('threads'):
                self.assertLessEqual(hw['hardware']['cpuCores'], host['threads'], label)
            if host.get('deviceMemory'):
                self.assertEqual(pr.device_memory(hw['hardware']['memoryGb']), host['deviceMemory'], label)      # the Device-Memory header shows the real bucket
            if host.get('os'):
                self.assertEqual(hw['os'], host['os'], label)
            if host.get('screen'):
                cw, ch = pr.css_screen(p, host)
                self.assertGreaterEqual(cw, host['screen'][0], label)
                self.assertGreaterEqual(ch, host['screen'][1], label)

    def test_every_fitting_preset_gives_one_believable_machine_on_every_pc(self):
        for hname, host in HOSTS.items():
            fits = pr.fitting_presets(host)
            self.assertTrue(fits, 'no preset fits %s' % hname)
            for pre in fits:
                self.check_machine(pr.profile_from_preset(pre, host), host, '%s / %s' % (hname, pre.id))

    def test_random_hardware_is_always_believable(self):
        rng = random.Random(20260101)
        for hname, host in HOSTS.items():
            for _ in range(400):
                self.check_machine(pr.random_hardware(rng, host), host, hname)

    def test_random_hardware_by_category_is_believable(self):
        rng = random.Random(7)
        for hname, host in HOSTS.items():
            for cat in pr.CATEGORIES:
                for _ in range(40):
                    hw = pr.random_hardware(rng, host, cat)
                    self.check_machine(hw, host, '%s / %s' % (hname, cat))

    def test_random_hardware_varies_but_stays_inside_the_pc(self):
        rng = random.Random(3)
        host = HOSTS['this-pc (12 threads, 16 GB, FHD 100%, Win11)']
        seen = {pr.random_hardware(rng, host)['hardware']['webGlRenderer'] for _ in range(300)}
        self.assertGreaterEqual(len(seen), 6, 'randomisation collapsed to a handful of machines')

    def test_a_pc_smaller_than_every_preset_still_gets_a_clean_machine(self):
        rng = random.Random(5)
        for _ in range(100):
            hw = pr.random_hardware(rng, TINY)
            p = as_profile(hw)
            self.assertEqual(pr.hard_issues(p, TINY), [])
            self.assertLessEqual(hw['hardware']['cpuCores'], 4)
            self.assertEqual(pr.device_memory(hw['hardware']['memoryGb']), 4)

    def test_presets_that_do_not_fit_say_why(self):
        host = HOSTS['this-pc (12 threads, 16 GB, FHD 100%, Win11)']
        pre = pr.PRESET_BY_ID['desk-i9-14900k-4090']                                 # usually sold with 32 GB or more
        why = pr.preset_fit_problems(pre, host)
        self.assertTrue(any('threads' in w for w in why), why)
        self.assertTrue(any('memory' in w for w in why), why)
        self.assertEqual(pr.preset_fit_problems(pr.PRESET_BY_ID['desk-i7-12700k-3070ti'], host), ['needs 20 threads, this PC has 12'], 'a machine that is also sold with 16 GB')

    def test_unknown_pc_allows_every_preset(self):
        self.assertEqual(len(pr.fitting_presets(None)), len(pr.PRESETS))


class NormalizeTests(unittest.TestCase):
    CORES = [None, 0, -4, 'abc', 3, 6, 10, 12, 16, 24, 100]
    RAMS = [None, 0, 'x', 3, 12, 16, 48, 64, 256]
    RES = [(None, None), (0, 0), (50, 50), (1366, 768), (1920, 1080), (2560, 1600), (9000, 9000), (3840, 2160)]
    OSES = [None, 'macOS', 'Windows 7', 'Windows 10', 'Windows 11', 'Linux']
    GPUS = [('Google Inc. (AMD)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4090 (0x00002684) Direct3D11 vs_5_0 ps_5_0, D3D11)'),
            ('', ''), (None, None), ('Google Inc. (Intel)', 'Adreno (TM) 512'), ('Apple', 'Apple M2'),
            ('Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce GTX 9999 Direct3D11 vs_5_0 ps_5_0)'),
            ('Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 Direct3D11 vs_5_0 ps_5_0)')]

    def corpus(self):
        rng = random.Random(99)
        for _ in range(600):
            v, r = rng.choice(self.GPUS)
            w, h = rng.choice(self.RES)
            yield {'os': rng.choice(self.OSES), 'resolution': {'width': w, 'height': h, 'dpr': rng.choice([None, 1, 2])},
                   'hardware': {'cpuCores': rng.choice(self.CORES), 'memoryGb': rng.choice(self.RAMS), 'webGlVendor': v, 'webGlRenderer': r},
                   'useragent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/152.0.0.0'}

    def test_any_input_comes_out_believable_and_stable(self):
        for hname, host in list(HOSTS.items()) + [('tiny', TINY)]:
            for p in self.corpus():
                q = copy.deepcopy(p)
                pr.normalize_profile(q, host)
                with self.subTest(host=hname, profile=p):
                    self.assertEqual(pr.hard_issues(q, host), [])
                    self.assertEqual(q['resolution']['dpr'], 1)
                    again = copy.deepcopy(q)
                    self.assertEqual(pr.normalize_profile(again, host), [], 'second pass changed something')
                    self.assertEqual(again, q)

    def test_vendor_is_derived_from_the_renderer(self):
        # the editor bug: vendor says AMD, renderer says NVIDIA
        p = {'os': 'Windows 11', 'resolution': {'width': 1920, 'height': 1080}, 'hardware': {'cpuCores': 8, 'memoryGb': 16, 'webGlVendor': 'Google Inc. (AMD)',
             'webGlRenderer': 'ANGLE (NVIDIA, NVIDIA GeForce RTX 3080 (0x00002206) Direct3D11 vs_5_0 ps_5_0, D3D11)'}}
        pr.normalize_profile(p, None)
        self.assertEqual(p['hardware']['webGlVendor'], 'Google Inc. (NVIDIA)')

    def test_a_valid_gpu_is_never_swapped(self):
        for g in pr.GPUS:
            p = {'os': 'Windows 11', 'resolution': {'width': 1920, 'height': 1080}, 'hardware': {'cpuCores': 12, 'memoryGb': 16, 'webGlVendor': g.vendor, 'webGlRenderer': g.renderer}}
            pr.normalize_profile(p, HOSTS['this-pc (12 threads, 16 GB, FHD 100%, Win11)'])
            self.assertEqual(p['hardware']['webGlRenderer'], g.renderer, g.key)

    def test_unknown_gpu_becomes_one_of_the_same_maker(self):
        p = {'os': 'Windows 11', 'resolution': {'width': 1920, 'height': 1080}, 'hardware': {'cpuCores': 8, 'memoryGb': 16, 'webGlVendor': 'Google Inc. (NVIDIA)',
             'webGlRenderer': 'ANGLE (NVIDIA, NVIDIA GeForce GTX 9999 Direct3D11 vs_5_0 ps_5_0)'}}
        notes = pr.normalize_profile(p, HOSTS['this-pc (12 threads, 16 GB, FHD 100%, Win11)'])
        self.assertTrue(notes)
        self.assertEqual(pr.gpu_spec(p['hardware']['webGlVendor'], p['hardware']['webGlRenderer']).token, 'NVIDIA')

    def test_threads_never_exceed_the_pc_and_memory_matches_it(self):
        host = HOSTS['this-pc (12 threads, 16 GB, FHD 100%, Win11)']
        g = pr.GPU_BY_KEY['rtx4090']
        p = {'os': 'Windows 10', 'resolution': {'width': 1366, 'height': 768}, 'hardware': {'cpuCores': 32, 'memoryGb': 64, 'webGlVendor': g.vendor, 'webGlRenderer': g.renderer}}
        pr.normalize_profile(p, host)
        self.assertEqual((p['hardware']['cpuCores'], p['hardware']['memoryGb'], p['os']), (12, 16, 'Windows 11'))
        self.assertEqual((p['resolution']['width'], p['resolution']['height']), (1920, 1080))

    def test_screen_smaller_than_the_real_one_is_raised(self):
        host = HOSTS['qhd-125% (20 threads, 32 GB)']      # pages on this PC see 2048 x 1152
        g = pr.GPU_BY_KEY['rtx4070']
        p = {'os': 'Windows 11', 'resolution': {'width': 1920, 'height': 1080}, 'hardware': {'cpuCores': 20, 'memoryGb': 32, 'webGlVendor': g.vendor, 'webGlRenderer': g.renderer}}
        pr.normalize_profile(p, host)
        self.assertEqual(pr.css_screen(p, host), (2048, 1152))

    def test_reported_values(self):
        host = HOSTS['this-pc (12 threads, 16 GB, FHD 100%, Win11)']
        p = {'hardware': {'cpuCores': 24, 'memoryGb': 64}}
        self.assertEqual(pr.reported_threads(p, host), 12)
        self.assertEqual(pr.reported_device_memory(p, host), 16)
        self.assertEqual(pr.reported_device_memory({'hardware': {'cpuCores': 4, 'memoryGb': 8}}, host), 16, 'a lower claim would contradict the header')
        self.assertEqual(pr.reported_threads(p, None), 24)
        self.assertEqual(pr.reported_device_memory(p, None), 32)


THIS_PC = HOSTS['this-pc (12 threads, 16 GB, FHD 100%, Win11)']


def _profile_on(gpu_key, threads, ram, host_os='Windows 11', beyond=None, size=(1920, 1080)):
    g = pr.GPU_BY_KEY[gpu_key]
    hw = {'cpuCores': threads, 'memoryGb': ram, 'webGlVendor': g.vendor, 'webGlRenderer': g.renderer}
    if beyond is not None:
        hw['beyondPc'] = beyond
    return {'os': host_os, 'resolution': {'width': size[0], 'height': size[1], 'dpr': 1}, 'hardware': hw}


class WideChoiceTests(unittest.TestCase):
    """What the editor offers on a 12-thread / 16 GB PC: unusual is selectable (with a warning), impossible is not, and the switch
    "allow claims this PC cannot really have" lifts the limits for one profile only."""

    def test_unusual_pairings_are_selectable_not_greyed(self):
        host = THIS_PC
        for key in ('rtx4090', 'rtx4080s', 'rtx4080', 'rtx3090', 'rtx3080ti', 'rx7900xtx', 'rx7900xt'):
            g = pr.GPU_BY_KEY[key]
            self.assertIn(12, pr.allowed_threads(g, host), key)
            self.assertIn(16, pr.allowed_ram(g, host), key)

    def test_unusual_pairing_is_a_warning_not_an_error(self):
        p = _profile_on('rtx4090', 12, 16)
        codes = [i[0] for i in pr.issues(p, THIS_PC)]
        self.assertEqual(sorted(codes), ['soft:ram-rare', 'soft:threads-rare'])
        self.assertEqual(pr.hard_issues(p, THIS_PC), [])
        ok = _profile_on('rtx3060', 12, 16)
        self.assertEqual(pr.issues(ok, THIS_PC), [])

    def test_a_card_that_cannot_exist_at_12_threads_stays_greyed(self):
        for g in pr.GPUS:
            if min(g.threads) > 12:
                self.assertEqual(pr.allowed_threads(g, THIS_PC), [], g.key)

    def test_iris_xe_comes_with_12_threads(self):
        self.assertIn(12, pr.allowed_threads(pr.GPU_BY_KEY['iris_xe'], THIS_PC))

    def test_more_machines_fit_a_12_thread_pc(self):
        self.assertEqual(len(pr.PRESETS), len({x.id for x in pr.PRESETS}), 'duplicate preset id')
        self.assertGreaterEqual(len(pr.fitting_presets(THIS_PC)), 21)
        for pre in pr.fitting_presets(THIS_PC):
            self.assertEqual(pr.preset_fit_problems(pre, THIS_PC), [], pre.id)

    def test_defaults_and_generators_prefer_the_usual_pairing(self):
        # a card that has a usual minimum is not paired below it while a usual value is available
        host = dict(THIS_PC, threads=32, deviceMemory=32)
        for key, (t, r) in pr._USUAL_MIN.items():
            g = pr.GPU_BY_KEY[key]
            ts, rs = pr.allowed_threads(g, host), pr.allowed_ram(g, host)
            if ts and rs:
                self.assertGreaterEqual(pr._usual_first(ts, t)[0], t, key)
                self.assertGreaterEqual(pr._usual_first(rs, r)[0], r, key)
        rng = random.Random(7)
        for _ in range(300):
            hw = pr.random_hardware(rng, THIS_PC)
            self.assertEqual(pr.hard_issues(hw_to_profile(hw), THIS_PC), [])

    def test_switch_lifts_the_pc_limits_for_that_profile_only(self):
        host = THIS_PC
        off = _profile_on('rtx4090l', 24, 32)
        on = _profile_on('rtx4090l', 24, 32, beyond=True)
        self.assertTrue(pr.hard_issues(off, host), 'without the switch the profile claims more than this PC')
        self.assertEqual(pr.hard_issues(on, host), [])
        self.assertEqual(pr.reported_threads(off, host), 12)
        self.assertEqual(pr.reported_threads(on, host), 24)
        self.assertEqual(pr.reported_device_memory(off, host), 16)
        self.assertEqual(pr.reported_device_memory(on, host), 32)
        # a second profile on the same PC is untouched
        self.assertEqual(pr.reported_threads(_profile_on('rtx3060', 24, 16), host), 12)

    def test_switch_says_what_a_website_could_catch(self):
        host = THIS_PC
        on = _profile_on('rtx4090l', 24, 32, beyond=True, size=(2560, 1440))
        diffs = dict(pr.host_differences(on, host))
        self.assertIn('threads', diffs)
        self.assertIn('memory', diffs)
        codes = [i[0] for i in pr.issues(on, host)]
        for c in diffs:
            self.assertIn('soft:beyond-' + c, codes)
        same = _profile_on('rtx3060', 12, 16, beyond=True)
        self.assertEqual(pr.host_differences(same, host), [])
        self.assertFalse([i for i in pr.issues(same, host) if i[0].startswith('soft:beyond')])
        smaller = _profile_on('rtx3060', 12, 16, beyond=True, size=(1366, 768))
        self.assertIn('screen', dict(pr.host_differences(smaller, host)))
        self.assertEqual(pr.host_differences(_profile_on('rtx3060', 24, 16), host), [], 'no switch, nothing to report')

    def test_the_system_stays_the_pcs_own_even_with_the_switch(self):
        p = _profile_on('rtx3060', 12, 16, host_os='Windows 10', beyond=True)
        pr.normalize_profile(p, THIS_PC)
        self.assertEqual(p['os'], 'Windows 11')

    def test_switch_is_only_true_when_it_is_true(self):
        for raw in ('true', 1, 'yes', None, [], {}):
            p = _profile_on('rtx3060', 24, 16, beyond=raw)
            pr.normalize_profile(p, THIS_PC)
            self.assertIs(p['hardware'].get('beyondPc', False) is True, False, raw)
            self.assertLessEqual(p['hardware']['cpuCores'], 12, raw)

    def test_normalize_keeps_a_beyond_machine_and_snaps_back_without_the_switch(self):
        p = _profile_on('rtx4090l', 24, 32, beyond=True)
        notes = pr.normalize_profile(p, THIS_PC)
        self.assertEqual((p['hardware']['cpuCores'], p['hardware']['memoryGb']), (24, 32), notes)
        self.assertIs(p['hardware']['beyondPc'], True)
        again = copy.deepcopy(p)
        self.assertEqual(pr.normalize_profile(again, THIS_PC), [])
        p['hardware']['beyondPc'] = False
        pr.normalize_profile(p, THIS_PC)
        self.assertLessEqual(p['hardware']['cpuCores'], 12)
        self.assertEqual(pr.device_memory(p['hardware']['memoryGb']), 16)

    def test_every_card_and_preset_is_claimable_with_the_switch(self):
        eff = pr.limits_off(THIS_PC)
        self.assertIsNone(eff['threads'])
        self.assertEqual(eff['os'], THIS_PC['os'])
        for g in pr.GPUS:
            if pr.gpu_windows_ok(g, THIS_PC):
                self.assertTrue(pr.allowed_threads(g, eff) and pr.allowed_ram(g, eff) and pr.allowed_panels(g, eff), g.key)
        self.assertGreater(len(pr.fitting_presets(eff)), len(pr.fitting_presets(THIS_PC)))

    def test_unknown_pc_is_unchanged_by_the_switch(self):
        self.assertIsNone(pr.limits_off(None))
        self.assertEqual(pr.reported_threads(_profile_on('rtx4090l', 24, 32, beyond=True), None), 24)


def hw_to_profile(hw):
    return {'os': hw['os'], 'resolution': dict(hw['resolution']), 'hardware': dict(hw['hardware']), 'useragent': ''}


if __name__ == '__main__':
    unittest.main()

"""The pool Randomize draws from must be wide (so a random profile is rarely a copy of the PC it runs on) and every entry must be real.

Fix 7 added 30 graphics chips and 53 machines, wave 5 another 10 and 46.  These tests keep three promises:
  * every PCI id is the one in the public PCI-ID listing (the numbers below were checked against pci-ids.ucw.cz, versions 2026.12.04 and 2026.12.27),
  * every CPU label carries the thread count that CPU really has,
  * on a 12-thread / 16 GB laptop (the PC this was built on) a random profile is the PC's own graphics chip only rarely.
"""
import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import gpu_strings  # noqa: E402
import profile_rules as pr  # noqa: E402

# key -> (PCI device id, name in the listing).  Independent copy of the numbers: editing a row by mistake breaks this test.
LISTING = {
    'gtx1050ti': (0x1C82, 'GeForce GTX 1050 Ti'), 'gtx1060': (0x1C03, 'GeForce GTX 1060 6GB'), 'gtx1650': (0x1F82, 'GeForce GTX 1650'),
    'gtx1650s': (0x2187, 'GeForce GTX 1650 SUPER'), 'gtx1660': (0x2184, 'GeForce GTX 1660'), 'gtx1660ti': (0x2182, 'GeForce GTX 1660 Ti'),
    'rtx2060': (0x1F08, 'GeForce RTX 2060'), 'rtx2060s': (0x1F06, 'GeForce RTX 2060 SUPER'), 'rtx2070': (0x1F02, 'GeForce RTX 2070'),
    'rtx2070s': (0x1E84, 'GeForce RTX 2070 SUPER'), 'rtx3050ti_l': (0x25A0, 'GeForce RTX 3050 Ti Mobile'),
    'rtx3060_l': (0x2520, 'GeForce RTX 3060 Mobile'), 'arc_a380': (0x56A5, 'Arc A380'), 'arc_a580': (0x56A2, 'Arc A580'),
    'uhd620': (0x5917, 'Kaby Lake-R GT2 [UHD Graphics 620]'), 'iris_xe_tgl': (0x9A49, '11th Gen Core Processor GT2 [Iris Xe Graphics]'),
    'uhd730_rkl': (0x4C8B, 'RocketLake-S GT1 [UHD Graphics 730]'), 'uhd630_h': (0x3E9B, 'CoffeeLake-H GT2 [UHD Graphics 630]'),
    'rx570': (0x67DF, 'Radeon RX 570'), 'rx580': (0x67DF, 'Radeon RX 580'), 'rx5500xt': (0x7340, 'Radeon RX 5500'),
    'rx5700xt': (0x731F, 'Radeon RX 5700 XT'), 'rx6500xt': (0x743F, 'Radeon RX 6500 XT'), 'rx6600': (0x73FF, 'Radeon RX 6600'),
    'rx6600xt': (0x73FF, 'Radeon RX 6600 XT'), 'rx6650xt': (0x73EF, 'Radeon RX 6650 XT'), 'rx6700xt': (0x73DF, 'Radeon RX 6700 XT'),
    'rx7600': (0x7480, 'Radeon RX 7600'), 'vega_renoir': (0x1636, 'Renoir [Radeon Vega Series]'),
    'vega_cezanne': (0x1638, 'Cezanne [Radeon Vega Series]'),
    'rx6400': (0x743F, 'Radeon RX 6400'), 'rx6750xt': (0x73DF, 'Radeon RX 6750 XT'), 'rx6800': (0x73BF, 'Radeon RX 6800'), 'rx6900xt': (0x73BF, 'Radeon RX 6900 XT'),
    'rx6950xt': (0x73A5, 'Radeon RX 6950 XT'), 'rx6500m': (0x743F, 'Radeon RX 6500M'), 'rx6600m': (0x73FF, 'Radeon RX 6600M'), 'rx6700m': (0x73DF, 'Radeon RX 6700M'),
    'rx6800m': (0x73DF, 'Radeon RX 6800M'), 'radeon_raphael': (0x164E, 'Raphael'),
}

# CPU label -> threads the CPU really has (cores x SMT; Intel hybrid cores counted as the OS counts them).  Every CPU a fix-7 preset
# names must be here, so a new row cannot go in with a guessed thread count.
CPU_THREADS = {
    'Core i5-8250U': 8, 'Core i7-8550U': 8, 'Core i5-8300H': 8, 'Core i7-8750H': 12, 'Core i7-9750H': 12, 'Core i5-1135G7': 8,
    'Core i7-1165G7': 8, 'Ryzen 5 4500U': 6, 'Ryzen 5 4600U': 12, 'Ryzen 7 4700U': 8, 'Ryzen 5 5600U': 12, 'Ryzen 5 5600H': 12,
    'Core i5-11400H': 12, 'Core i5-12450H': 12, 'Core i3-8100': 4, 'Core i5-8400': 6, 'Core i7-8700': 12, 'Core i3-9100F': 4,
    'Core i5-9400F': 6, 'Core i7-9700': 8, 'Core i3-10100F': 8, 'Core i5-10400F': 12, 'Core i5-11400F': 12, 'Core i5-11400': 12,
    'Ryzen 5 2600': 12, 'Ryzen 5 3500': 6, 'Ryzen 3 3100': 8, 'Ryzen 5 3600': 12, 'Ryzen 5 4500': 12, 'Ryzen 5 5500': 12,
    'Ryzen 5 5600': 12, 'Ryzen 5 5600X': 12, 'Core i5-12400F': 12, 'Ryzen 5 7500F': 12, 'Ryzen 5 7600': 12,
    'Ryzen 7 5800H': 16, 'Ryzen 9 5900HX': 16, 'Ryzen 7 5800U': 16, 'Core i3-12100F': 8, 'Core i5-10400': 12, 'Ryzen 7 5800X': 16, 'Ryzen 9 5900X': 24, 'Ryzen 7 5800X3D': 16,
    'Ryzen 7 7700X': 16, 'Ryzen 5 7600X': 12, 'Ryzen 7 7700': 16, 'Ryzen 9 7900': 24, 'Ryzen 7 3700X': 16,
}

# The PC this was developed on (what host_info reads from a real browser): Windows 11 laptop, Ryzen 6000 with a Radeon 680M.
HOST = {'source': 'browser', 'threads': 12, 'deviceMemory': 16, 'screen': [1920, 1080], 'avail': [1920, 1032], 'dpr': 1.0,
        'os': 'Windows 11', 'platformVersion': '19.0.0',
        'gpu': {'webgl': {'vendor': 'Google Inc. (AMD)', 'renderer': 'ANGLE (AMD, AMD Radeon(TM) Graphics (0x00001681) Direct3D11 vs_5_0 ps_5_0, D3D11)'}}}
HOST_W10_8T = {'source': 'browser', 'threads': 8, 'deviceMemory': 8, 'screen': [1920, 1080], 'avail': [1920, 1040], 'dpr': 1.0,
               'os': 'Windows 10', 'platformVersion': '10.0.0', 'gpu': {}}


def _fix7_presets():
    ids = {r[0] for r in pr._PRESET_ROWS_FIX7}
    return [p for p in pr.PRESETS if p.id in ids]


class IdsAreTheListings(unittest.TestCase):
    def test_every_new_gpu_has_the_listed_id(self):
        keys = {r[0] for r in pr._GPU_ROWS_FIX7}
        self.assertEqual(keys, set(LISTING), 'a new GPU row has no entry in LISTING (or the reverse)')
        for key, (dev, _name) in LISTING.items():
            g = pr.GPU_BY_KEY[key]
            self.assertEqual(g.pci, dev, key)
            self.assertIn('(0x%08X)' % dev, g.renderer, key)

    def test_names_that_several_chips_share_keep_every_chip_apart(self):
        by_name = {}
        for g in pr.GPUS:
            by_name.setdefault((g.token, g.name), []).append(g)
        for key, ids in gpu_strings.SHARED_NAME_IDS.items():
            rows = by_name[key]
            self.assertEqual({g.pci for g in rows}, set(ids), key)
            self.assertEqual(len({g.renderer for g in rows}), len(rows), key)
        # the old shape of the name (no id) still means the first row, i.e. what older profiles meant
        self.assertEqual(pr.gpu_spec('Google Inc. (AMD)', 'ANGLE (AMD, AMD Radeon(TM) Graphics Direct3D11 vs_5_0 ps_5_0)').key, 'amd680m')
        self.assertEqual(pr.gpu_spec(pr.GPU_BY_KEY['vega_cezanne'].vendor, pr.GPU_BY_KEY['vega_cezanne'].renderer).key, 'vega_cezanne')

    def test_webgpu_names_exist_for_every_gpu(self):
        for g in pr.GPUS:
            vendor, arch = gpu_strings.webgpu_adapter(g.renderer)
            self.assertTrue(vendor and arch, '%s has no WebGPU vendor / architecture in the Dawn table' % g.key)


class MachinesAreReal(unittest.TestCase):
    def test_cpu_thread_counts(self):
        presets = _fix7_presets()
        self.assertGreaterEqual(len(presets), 50)
        for p in presets:
            self.assertIn(p.cpu, CPU_THREADS, '%s: add the CPU to CPU_THREADS (with its real thread count)' % p.id)
            self.assertEqual(p.threads, CPU_THREADS[p.cpu], '%s: %s has %d threads' % (p.id, p.cpu, CPU_THREADS[p.cpu]))

    def test_every_preset_is_something_its_graphics_class_comes_with(self):
        for p in pr.PRESETS:
            g = pr.GPU_BY_KEY[p.gpu]
            self.assertIn(p.threads, g.threads, p.id)
            self.assertIn(p.ram, g.ram, p.id)
            self.assertTrue(any((w, h) == tuple(p.panel) for w, h, _s in pr.PANELS[g.kind]), p.id)
            if g.max_pixels:
                self.assertLessEqual(p.panel[0] * p.panel[1], g.max_pixels, p.id)

    def test_budget_cards_never_get_a_big_screen(self):
        for g in pr.GPUS:
            if not g.max_pixels:
                continue
            for host in (HOST, HOST_W10_8T, None):
                for pan in pr.allowed_panels(g, host):
                    self.assertLessEqual(pan['w'] * pan['h'], g.max_pixels, g.key)

    def test_old_cards_are_not_paired_with_a_cpu_that_is_newer_than_they_are_sold_with(self):
        # Windows 11 needs an 8th-generation Intel / Ryzen 2000 or newer: no preset names an older CPU.
        for p in _fix7_presets():
            self.assertNotRegex(p.cpu, r'^Core i[357]-[1-7]\d{3}[A-Z]*$', p.id)
            self.assertNotRegex(p.cpu, r'^Ryzen \d 1\d{3}', p.id)


class PoolIsWide(unittest.TestCase):
    def _odds(self, host):
        fit = pr.fitting_presets(host)
        gpu, threads = {}, {}
        for p in fit:
            gpu[p.gpu] = gpu.get(p.gpu, 0) + 1.0 / len(fit)
            threads[p.threads] = threads.get(p.threads, 0) + 1.0 / len(fit)
        return fit, gpu, threads

    def test_on_a_12_thread_16gb_laptop(self):
        fit, gpu, threads = self._odds(HOST)
        self.assertGreaterEqual(len(fit), 60)                     # was 21
        self.assertGreaterEqual(len(gpu), 35)                     # was 15 different graphics chips
        self.assertEqual(set(threads), {4, 6, 8, 12})             # was 12 only
        self.assertLessEqual(gpu['amd680m'], 0.02)                # the PC's own chip: was 4.7 % of all draws
        self.assertLessEqual(max(gpu.values()), 0.08)             # no single card dominates

    def test_the_pcs_exact_machine_is_rare(self):
        rng = random.Random(11)
        n, same = 6000, 0
        for _ in range(n):
            hw = pr.random_hardware(rng, HOST)
            h, r = hw['hardware'], hw['resolution']
            if (h['webGlRenderer'] == HOST['gpu']['webgl']['renderer'] and h['cpuCores'] == 12 and h['memoryGb'] == 16
                    and (r['width'], r['height']) == (1920, 1080)):
                same += 1
        self.assertEqual(same, 0)                                 # fix 20: never this PC's own machine (was 2.3 %, then under 2 %)

    def test_random_draws_are_always_believable(self):
        for host in (HOST, HOST_W10_8T, None):
            rng = random.Random(5)
            for _ in range(1500):
                hw = pr.random_hardware(rng, host)
                self.assertEqual(pr.hard_issues(hw, host), [], hw['presetName'])

    def test_a_preset_screen_is_more_likely_than_any_other_of_its_class(self):
        # realism: a laptop that shipped with a 1080p panel is mostly drawn with it, not with an ultrawide
        rng = random.Random(3)
        seen = {}
        for _ in range(4000):
            hw = pr.random_hardware(rng, HOST, 'Desktops & workstations')
            r = hw['resolution']
            seen[(r['width'], r['height'])] = seen.get((r['width'], r['height']), 0) + 1
        top = max(seen, key=seen.get)
        self.assertEqual(top, (1920, 1080))
        self.assertLess(seen.get((3840, 2160), 0) / 4000.0, 0.07)   # 4K: Steam October 2026 5.05 %; exact odds here 5.0 % since fix 20 (4.4 % before)


if __name__ == '__main__':
    unittest.main()

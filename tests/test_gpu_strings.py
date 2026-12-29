"""WebGL strings: every preset must look like what a real, current Chrome reports for that OS, and old-shape strings must
be upgraded without being damaged.  Run: python -m unittest discover -s tests -v"""
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
import gpu_strings  # noqa: E402

UA = {'windows': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/152.0.0.0',
      'mac': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/152.0.0.0',   # only used to prove it is refused
      'linux': 'Mozilla/5.0 (X11; Linux x86_64) Chrome/152.0.0.0'}


def read_catalog():
    """[(name, category, os, vendor, renderer)] for the presets and [(vendor, renderer)] for the GPU list of the generated
    src/data/deviceCatalog.js (its data is one JSON object)."""
    import json
    with open(os.path.join(ROOT, 'src', 'data', 'deviceCatalog.js'), encoding='utf-8') as f:
        text = f.read()
    start = text.index('var data = ') + len('var data = ')
    end = text.index(';\n  if (typeof module', start)
    data = json.loads(text[start:end])
    gpus = {g['key']: g for g in data['gpus']}
    presets = [(p['name'], p['category'], 'Windows 11', gpus[p['gpu']]['vendor'], gpus[p['gpu']]['renderer']) for p in data['presets']]
    return presets, [(g['vendor'], g['renderer']) for g in data['gpus']]


class CatalogShapeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.presets, cls.webgl_list = read_catalog()

    def test_catalog_was_read(self):
        import profile_rules
        self.assertEqual(len(self.presets), len(profile_rules.PRESETS))
        self.assertGreaterEqual(len(self.presets), 50)
        self.assertEqual(len(self.webgl_list), len(profile_rules.GPUS))

    def test_catalog_is_windows_only(self):
        for name, _c, os_name, vendor, renderer in self.presets:
            with self.subTest(preset=name):
                self.assertRegex(os_name, r'^Windows', f'{name}: only Windows presets are supported')
                self.assertNotRegex(renderer, r'Metal|OpenGL|Mesa|Apple', name)
        with open(os.path.join(ROOT, 'src', 'data', 'deviceCatalog.js'), encoding='utf-8') as f:
            text = '\n'.join(l for l in f.read().splitlines() if not l.lstrip().startswith('//'))   # the header comment names them
        self.assertNotRegex(text, r'Macintosh|X11; Linux|Apple M\d|Ubuntu|macOS')

    def test_every_preset_has_the_real_windows_shape(self):
        for name, category, os_name, vendor, renderer in self.presets:
            with self.subTest(preset=name):
                m = gpu_strings._WIN_REAL.match(renderer)
                self.assertIsNotNone(m, renderer)
                self.assertEqual(vendor, f"Google Inc. ({m.group('v')})")
                key = (m.group('v'), m.group('name'))
                self.assertIn(int(m.group('id'), 16), {gpu_strings.PCI_IDS[key]} | set(gpu_strings.SHARED_NAME_IDS.get(key, {})))
                self.assertTrue(gpu_strings.is_real_shape(vendor, renderer))

    def test_catalog_strings_are_a_fixed_point_of_normalize(self):
        for name, _c, _os, vendor, renderer in self.presets:
            self.assertEqual(gpu_strings.normalize(vendor, renderer, UA['windows']), (vendor, renderer, ''), name)

    def test_laptops_do_not_report_desktop_graphics_cards(self):
        for name, category, _os, _v, renderer in self.presets:
            if 'laptop' in category.lower() or 'ultrabook' in category.lower():
                self.assertNotRegex(renderer, r'GeForce RTX \d{4}( Ti| SUPER)? \(', f'{name}: a laptop reports "... Laptop GPU"')

    def test_webgl_dropdown_list_is_real_shape(self):
        for vendor, renderer in self.webgl_list:
            self.assertTrue(gpu_strings.is_real_shape(vendor, renderer), (vendor, renderer))

    def test_generated_catalog_is_up_to_date(self):
        res = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'build_catalog.py'), '--check'],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_no_legacy_gpu_string_left_in_shipped_code(self):
        legacy = re.compile(r'ANGLE \((NVIDIA|Intel|AMD), [^\n"\'`]+? Direct3D11 vs_5_0 ps_5_0\)')
        # (the tests and tools talk about the old form on purpose)
        for fname in ('app.js', 'server.py', 'launcher_bat.py', 'api.py', 'stealth_engine.py', os.path.join('ghostcore_extension', 'inject.js')):
            with open(os.path.join(ROOT, fname), encoding='utf-8') as f:
                self.assertIsNone(legacy.search(f.read()), f'{fname} still contains an old-shape GPU string')


class NormalizeTests(unittest.TestCase):
    def test_windows_old_shape_gets_id_and_suffix(self):
        v, r, note = gpu_strings.normalize('Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 Direct3D11 vs_5_0 ps_5_0)', UA['windows'])
        self.assertEqual(r, 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)')
        self.assertEqual(v, 'Google Inc. (NVIDIA)')
        self.assertTrue(note)

    def test_wrong_vendor_is_corrected_to_match_the_renderer(self):
        v, _r, _n = gpu_strings.normalize('Google Inc. (Intel)', 'ANGLE (AMD, AMD Radeon RX 7900 XTX Direct3D11 vs_5_0 ps_5_0)', UA['windows'])
        self.assertEqual(v, 'Google Inc. (AMD)')

    def test_names_containing_parentheses_survive(self):
        _v, r, _n = gpu_strings.normalize('Google Inc. (Intel)', 'ANGLE (Intel, Intel(R) UHD Graphics 770 Direct3D11 vs_5_0 ps_5_0)', UA['windows'])
        self.assertEqual(r, 'ANGLE (Intel, Intel(R) UHD Graphics 770 (0x00004680) Direct3D11 vs_5_0 ps_5_0, D3D11)')

    def test_already_correct_strings_are_untouched(self):
        pair = ('Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 3080 (0x00002206) Direct3D11 vs_5_0 ps_5_0, D3D11)')
        self.assertEqual(gpu_strings.normalize(*pair, UA['windows']), (*pair, ''))

    def test_other_shader_models_in_real_strings_are_accepted(self):
        pair = ('Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 3080 (0x00002206) Direct3D11 vs_5_1 ps_5_1, D3D11)')
        self.assertTrue(gpu_strings.is_real_shape(*pair))

    def test_non_windows_gpu_strings_are_refused_with_a_warning(self):
        for pair in (('Google Inc. (Apple)', 'ANGLE (Apple, ANGLE Metal Renderer: Apple M3 Pro, Unspecified Version)'),
                     ('Google Inc. (NVIDIA Corporation)', 'ANGLE (NVIDIA Corporation, NVIDIA GeForce RTX 4090/PCIe/SSE2, OpenGL 4.5.0 NVIDIA 535.154.05)')):
            v, r, note = gpu_strings.normalize(*pair, UA['windows'])
            self.assertEqual((v, r), pair, 'the string is never rewritten into another OS')
            self.assertTrue(note.startswith('WARNING'), pair)

    def test_unknown_gpu_is_left_alone_with_a_warning(self):
        pair = ('Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 9999 Direct3D11 vs_5_0 ps_5_0)')
        v, r, note = gpu_strings.normalize(*pair, UA['windows'])
        self.assertEqual((v, r), pair)
        self.assertTrue(note.startswith('WARNING'))

    def test_mac_or_linux_ua_with_direct3d_warns(self):
        for fam in ('mac', 'linux'):
            _v, _r, note = gpu_strings.normalize('Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4090 Direct3D11 vs_5_0 ps_5_0)', UA[fam])
            self.assertTrue(note.startswith('WARNING'), fam)

    def test_custom_and_odd_strings_pass_through(self):
        for pair in (('Google Inc.', 'ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver)'),
                     ('', ''), (None, None)):
            self.assertEqual(gpu_strings.normalize(*pair, UA['windows'])[2], '')

    def test_pci_ids_are_unique_per_name_and_well_formed(self):
        for (vendor, name), dev in gpu_strings.PCI_IDS.items():
            self.assertTrue(0x1000 <= dev <= 0xFFFF, name)
            self.assertIn(vendor, ('NVIDIA', 'Intel', 'AMD'))
        for key in gpu_strings.UNVERIFIED:
            self.assertIn(key, gpu_strings.PCI_IDS)


class WebGpuAdapterTests(unittest.TestCase):
    """GPUAdapterInfo vendor / architecture come from Dawn's gpu_info.json, keyed by the PCI id inside the WebGL renderer."""
    EXPECT = {
        'ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)': ('nvidia', 'lovelace'),
        'ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 (0x00002503) Direct3D11 vs_5_0 ps_5_0, D3D11)': ('nvidia', 'ampere'),
        'ANGLE (NVIDIA, NVIDIA GeForce GTX 1660 SUPER (0x000021C4) Direct3D11 vs_5_0 ps_5_0, D3D11)': ('nvidia', 'turing'),
        'ANGLE (AMD, AMD Radeon RX 7900 XTX (0x0000744C) Direct3D11 vs_5_0 ps_5_0, D3D11)': ('amd', 'rdna-3'),
        'ANGLE (AMD, AMD Radeon RX 6800 XT (0x000073BF) Direct3D11 vs_5_0 ps_5_0, D3D11)': ('amd', 'rdna-2'),
        'ANGLE (Intel, Intel(R) UHD Graphics 630 (0x00003E92) Direct3D11 vs_5_0 ps_5_0, D3D11)': ('intel', 'gen-9'),
        'ANGLE (Intel, Intel(R) Iris(R) Xe Graphics (0x000046A6) Direct3D11 vs_5_0 ps_5_0, D3D11)': ('intel', 'gen-12-lp'),
        'ANGLE (Intel, Intel(R) Arc(TM) A770 Graphics (0x000056A0) Direct3D11 vs_5_0 ps_5_0, D3D11)': ('intel', 'gen-12-hp'),
        'ANGLE (Intel, Intel(R) Arc(TM) Graphics (0x00007D55) Direct3D11 vs_5_0 ps_5_0, D3D11)': ('intel', 'xe-lpg'),
    }

    def test_known_gpus(self):
        for renderer, want in self.EXPECT.items():
            self.assertEqual(gpu_strings.webgpu_adapter(renderer), want, renderer)

    def test_every_catalog_gpu_has_a_vendor_and_architecture(self):
        presets, webgl_list = read_catalog()
        for renderer in {p[4] for p in presets} | {r for _v, r in webgl_list}:
            vendor, arch = gpu_strings.webgpu_adapter(renderer)
            self.assertIn(vendor, ('nvidia', 'amd', 'intel'), renderer)
            self.assertTrue(arch, f'no Dawn architecture for {renderer}')

    def test_unknown_inputs(self):
        self.assertEqual(gpu_strings.webgpu_adapter(''), ('', ''))
        self.assertEqual(gpu_strings.webgpu_adapter('ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver)'), ('', ''))
        # a vendor Dawn knows with a device id it has no entry for: vendor yes, architecture empty (as Chrome does)
        self.assertEqual(gpu_strings.webgpu_adapter('ANGLE (NVIDIA, NVIDIA Future GPU (0x0000FFFF) Direct3D11 vs_5_0 ps_5_0, D3D11)'), ('nvidia', ''))


if __name__ == '__main__':
    unittest.main()

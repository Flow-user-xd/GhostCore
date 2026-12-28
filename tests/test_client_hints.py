"""The browser-brand list must be the one real Chrome builds for that major version (Chromium's own algorithm), so that
the Sec-CH-UA header and navigator.userAgentData.brands cannot disagree with each other or with a real browser.
Run: python -m unittest discover -s tests -v"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import client_hints  # noqa: E402

# Sec-CH-UA values real Chrome releases send.  120, 124 and 126 were checked against real browsers earlier; 125 and 131 are values
# remembered from real traffic (not captured on this machine); the Chromium 153 two-entry form was measured on an untouched build.
REAL = {
    120: '"Not_A Brand";v="8", "Chromium";v="120", "Google Chrome";v="120"',
    124: '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
    125: '"Google Chrome";v="125", "Chromium";v="125", "Not.A/Brand";v="24"',
    126: '"Not/A)Brand";v="8", "Chromium";v="126", "Google Chrome";v="126"',
    131: '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
}


class BrandListTests(unittest.TestCase):
    def test_matches_real_chrome_for_known_versions(self):
        for major, want in REAL.items():
            brands, _full = client_hints.brand_lists(major, google_chrome=True)
            self.assertEqual(client_hints.sec_ch_ua(brands), want, major)

    def test_chromium_only_form_measured_on_153(self):
        brands, _ = client_hints.brand_lists(153, google_chrome=False)
        self.assertEqual(client_hints.sec_ch_ua(brands), '"Chromium";v="153", "Not_A Brand";v="8"')

    def test_full_version_list_uses_the_full_version_and_grease_suffix(self):
        brands, full = client_hints.brand_lists(124, '124.0.6367.91', google_chrome=True)
        self.assertEqual([b['brand'] for b in brands], [b['brand'] for b in full], 'same brands in the same order')
        by = {b['brand']: b['version'] for b in full}
        self.assertEqual(by['Chromium'], '124.0.6367.91')
        self.assertEqual(by['Google Chrome'], '124.0.6367.91')
        self.assertEqual(by['Not-A.Brand'], '99.0.0.0')

    def test_deterministic_and_a_permutation_for_every_major(self):
        for major in range(100, 200):
            a = client_hints.brand_lists(major)
            self.assertEqual(a, client_hints.brand_lists(major))
            names = sorted(b['brand'] for b in a[0])
            self.assertEqual(sorted(['Chromium', 'Google Chrome', client_hints.grease_brand(major)]), names)
            self.assertEqual(len(set(names)), 3)

    def test_engine_and_extension_read_the_same_list(self):
        import stealth_engine
        ua = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36'
        meta = stealth_engine.build_ua_override_params(ua, 'Google Inc. (NVIDIA)', 'x')['userAgentMetadata']
        brands, full = client_hints.brand_lists(126, meta['fullVersion'], google_chrome=True)
        self.assertEqual(meta['brands'], brands)
        self.assertEqual(meta['fullVersionList'], full)
        self.assertEqual((meta['platform'], meta['mobile'], meta['architecture']), ('Windows', False, 'x86'))


class NoHeaderRewritingTests(unittest.TestCase):
    def test_extension_no_longer_rewrites_request_headers(self):
        root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'ghostcore_extension'))
        with open(os.path.join(root, 'background.js'), encoding='utf-8') as f:
            code = '\n'.join(l for l in f.read().splitlines() if not l.lstrip().startswith('//'))   # the header comment names them
        self.assertFalse('modifyHeaders' in code, 'two writers for one signal: the native override is the only one')
        self.assertFalse('Sec-CH-UA' in code)
        with open(os.path.join(root, 'manifest.json'), encoding='utf-8') as f:
            permissions = json.load(f)['permissions']
        # Rules that older versions stored in a profile stay in its files; without this permission the browser ignores them (measured 2026-12-26).
        self.assertFalse([p for p in permissions if p.startswith('declarativeNetRequest')])


if __name__ == '__main__':
    unittest.main()

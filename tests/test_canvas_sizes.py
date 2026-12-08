"""No canvas size may be exempt from the canvas noise.

Older versions skipped canvases of exactly 240x60 and 21x120 pixels ("integrity canvases").  240x60 is the size BrowserLeaks' canvas test
draws at, so that test (and any page drawing at that size) got the machine's own hash, the same in every profile.  These tests keep it
gone: a source check (always runs) and a real-browser check (runs when Playwright and a Chromium are available).
"""
import hashlib
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import stealth_engine as se

CHROMIUM = os.environ.get('GHOSTCORE_TEST_CHROMIUM', '/opt/pw-browsers/chromium-1243/chrome-linux64/chrome')

# The classic canvas test: an orange rectangle, blue text and translucent green text on top of it.
DRAW = """([w, h]) => {
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  const x = c.getContext('2d');
  x.textBaseline = 'alphabetic'; x.font = "14px 'Arial'";
  x.fillStyle = '#f60'; x.fillRect(125, 1, 62, 20);
  x.fillStyle = '#069'; x.fillText('BrowserLeaks,com <canvas> 1.0', 2, 15);
  x.fillStyle = 'rgba(102, 204, 0, 0.7)'; x.fillText('BrowserLeaks,com <canvas> 1.0', 4, 17);
  return c.toDataURL();
}"""
SIZES = [(240, 60), (21, 120), (241, 60), (300, 60), (2000, 200)]


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


class NoSizeExemptionInSource(unittest.TestCase):
    def test_page_script_has_no_size_exemption(self):
        js = _read('ghostcore_extension', 'inject.js')
        self.assertNotIn('isIntegrityCanvas', js)
        self.assertIsNone(re.search(r'w\s*===\s*240\s*&&\s*h\s*===\s*60', js))
        self.assertIsNone(re.search(r'w\s*===\s*21\s*&&\s*h\s*===\s*120', js))

    def test_worker_shim_has_no_size_exemption(self):
        py = _read('stealth_engine.py')
        self.assertNotIn('integrity(', py)
        self.assertIsNone(re.search(r'w\s*===\s*240\s*&&\s*h\s*===\s*60', py))
        self.assertIsNone(re.search(r'w\s*===\s*21\s*&&\s*h\s*===\s*120', py))


def _cfg(seed):
    s = se.compute_profile_fingerprint_seeds(seed)
    return {'canvasR': s['canvasR'], 'canvasG': s['canvasG'], 'canvasB': s['canvasB'], 'canvasStride': s['canvasStride'],
            'canvasSalt': s['canvasSalt'], 'canvasPhase': s['canvasPhase'], 'audioNoise': s['audioNoise']}


def _hashes(playwright, cfg):
    inject = _read('ghostcore_extension', 'inject.js')
    browser = playwright.chromium.launch(executable_path=CHROMIUM, headless=True, args=['--no-sandbox'])
    try:
        ctx = browser.new_context()
        if cfg is not None:
            ctx.add_init_script('window.__ghost_tmp_cfg__ = ' + json.dumps(cfg) + ';\n' + inject)
        page = ctx.new_page()
        page.goto('about:blank')
        return {'%dx%d' % (w, h): hashlib.md5(page.evaluate(DRAW, [w, h]).encode()).hexdigest() for w, h in SIZES}
    finally:
        browser.close()


class EverySizeGetsPerProfileNoise(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise unittest.SkipTest('Playwright is not installed')
        if not os.path.exists(CHROMIUM):
            raise unittest.SkipTest('no Chromium at %s (set GHOSTCORE_TEST_CHROMIUM)' % CHROMIUM)
        with sync_playwright() as pw:
            cls.plain = _hashes(pw, None)
            cls.a = _hashes(pw, _cfg('canvas-size-profile-A'))
            cls.b = _hashes(pw, _cfg('canvas-size-profile-B'))

    def test_every_size_differs_from_a_browser_without_ghostcore(self):
        for size in self.plain:
            self.assertNotEqual(self.a[size], self.plain[size], 'a %s canvas came back un-noised' % size)

    def test_every_size_differs_between_two_profiles(self):
        for size in self.plain:
            self.assertNotEqual(self.a[size], self.b[size], 'a %s canvas is the same in two profiles' % size)


if __name__ == '__main__':
    unittest.main()

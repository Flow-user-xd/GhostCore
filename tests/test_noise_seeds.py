"""Canvas / audio noise seeds: every profile must get its own pattern, and the same profile must always get the same one.
Run: python -m unittest discover -s tests -v"""
import json
import os
import re
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import stealth_engine  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
N = 3000


def seeds_for(n=N):
    return [stealth_engine.compute_profile_fingerprint_seeds('prof-%d' % (1796000000000 + i * 7919)) for i in range(n)]


class SeedTests(unittest.TestCase):
    def test_same_profile_same_seeds(self):
        a = stealth_engine.compute_profile_fingerprint_seeds('prof-123')
        b = stealth_engine.compute_profile_fingerprint_seeds('prof-123')
        self.assertEqual(a, b)

    def test_ranges(self):
        for s in seeds_for(500):
            for k in ('canvasR', 'canvasG', 'canvasB'):
                self.assertIn(s[k], (-1, 0, 1))
            self.assertTrue(4 <= s['canvasStride'] <= 11)
            self.assertTrue(0 <= s['canvasPhase'] < s['canvasStride'])
            self.assertTrue(0 <= s['canvasSalt'] < 2 ** 32)
            self.assertTrue(1e-8 <= s['audioNoise'] <= 1.1e-7)
            self.assertTrue(s['canvasR'] or s['canvasG'] or s['canvasB'], 'noise must never be all zero')

    def test_seeds_are_wide(self):
        seeds = seeds_for()
        # The old scheme (delta + stride only) had 208 possible patterns. Salt and phase must make collisions rare.
        self.assertGreater(len({s['canvasSalt'] for s in seeds}), N * 0.999)
        self.assertGreater(len({s['audioNoise'] for s in seeds}), N * 0.99)

    def test_canvas_dict_carries_everything_the_workers_need(self):
        d = stealth_engine._canvas_seed_dict('prof-42')
        self.assertEqual(set(d), {'r', 'g', 'b', 'stride', 'salt', 'phase'})

    def test_config_template_prints_new_values(self):
        with open(os.path.join(ROOT, 'stealth_engine.py'), encoding='utf-8') as f:
            src = f.read()
        self.assertIn("canvasSalt: {seeds['canvasSalt']}", src)
        self.assertIn("canvasPhase: {seeds['canvasPhase']}", src)
        self.assertIn(".16f", src)


def noise_module_js():
    """inject.js's pixel-noise helpers (pixelNoise, isRichPixels, noiseRegion ...) wrapped as makeNoise(cfg) -> {functions}."""
    with open(os.path.join(ROOT, 'ghostcore_extension', 'inject.js'), encoding='utf-8') as f:
        src = f.read().replace('\r\n', '\n')
    i = src.index('  const noiseSalt = (cfg.canvasSalt | 0);')
    end = '  const MIN_NOISE_PIXELS = 64;'
    j = src.index(end) + len(end)
    return ('function makeNoise(cfg) {\n'
            '  const rShift = cfg.canvasR || 13, gShift = cfg.canvasG || 17, bShift = cfg.canvasB || 23, pixelStride = cfg.canvasStride || 8;\n'
            + src[i:j] + '\n  return { pixelNoise, isRichPixels, noiseRegion, MIN_NOISE_PIXELS, pixelStride };\n}\n')


def run_node(js, stdin='', timeout=120):
    out = subprocess.run(['node', '-e', js], input=stdin, capture_output=True, text=True, encoding='utf-8', timeout=timeout)
    if out.returncode != 0:
        raise AssertionError(out.stderr[:800])
    return json.loads(out.stdout)


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class NoisePatternTests(unittest.TestCase):
    """Runs the real noise functions from inject.js in Node over a fixed picture."""

    def test_distinct_patterns_and_max_change(self):
        js = noise_module_js() + r"""
const seeds = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const W = 120, H = 70, base = new Uint8ClampedArray(W * H * 4);
let x = 12345; for (let i = 0; i < base.length; i += 4) { x = (x * 1103515245 + 12345) & 0x7fffffff; base[i] = x & 255; base[i+1] = (x >> 8) & 255; base[i+2] = (x >> 16) & 255; base[i+3] = 255; }
const crypto = require('crypto'); const seen = new Set(); let maxDelta = 0;
for (const s of seeds) {
  const n = makeNoise(s), d = Uint8ClampedArray.from(base); n.noiseRegion(d, 0, 0, W, H, 0);
  for (let i = 0; i < d.length; i++) { const df = Math.abs(d[i] - base[i]); if (df > maxDelta) maxDelta = df; }
  seen.add(crypto.createHash('sha1').update(d).digest('hex'));
}
console.log(JSON.stringify({distinct: seen.size, maxDelta}));
"""
        res = run_node(js, json.dumps(seeds_for(2000)), 300)
        self.assertGreater(res['distinct'], 1990, 'old scheme had only 208 possible patterns')
        self.assertLessEqual(res['maxDelta'], 1, 'noise must stay within one level per channel')

    def test_a_pixel_gets_the_same_change_whatever_block_it_is_read_in(self):
        """Reading a canvas in pieces and reading it whole must agree (the old index-keyed noise did not)."""
        s = stealth_engine.compute_profile_fingerprint_seeds('prof-blocks')
        js = noise_module_js() + "const cfg = " + json.dumps(s) + r""";
const N = makeNoise(cfg);
const W = 200, H = 120, base = new Uint8ClampedArray(W * H * 4); let x = 99;
for (let i = 0; i < base.length; i += 4) { x = (x * 1103515245 + 12345) & 0x7fffffff; base[i] = x & 255; base[i+1] = (x >> 8) & 255; base[i+2] = (x >> 16) & 255; base[i+3] = 255; }
const whole = Uint8ClampedArray.from(base); N.noiseRegion(whole, 0, 0, W, H, 0);
let bad = 0, checked = 0;
for (const [bx, by, bw, bh] of [[0,0,8,8],[37,21,53,29],[199,119,1,1],[5,100,64,20],[100,0,100,120]]) {
  const blk = new Uint8ClampedArray(bw * bh * 4);
  for (let j = 0; j < bh; j++) for (let i = 0; i < bw; i++) for (let c = 0; c < 4; c++) blk[(j * bw + i) * 4 + c] = base[((by + j) * W + bx + i) * 4 + c];
  N.noiseRegion(blk, bx, by, bw, bh, 0);
  for (let j = 0; j < bh; j++) for (let i = 0; i < bw; i++) for (let c = 0; c < 3; c++) { checked++; if (blk[(j * bw + i) * 4 + c] !== whole[((by + j) * W + bx + i) * 4 + c]) bad++; }
}
// WebGL readPixels: rows run bottom-to-top; the same pixel must be changed the same way as in the top-left canvas
const flipped = new Uint8ClampedArray(base.length);
for (let y = 0; y < H; y++) for (let i = 0; i < W * 4; i++) flipped[(H - 1 - y) * W * 4 + i] = base[y * W * 4 + i];
N.noiseRegion(flipped, 0, 0, W, H, H);
let badFlip = 0;
for (let y = 0; y < H; y++) for (let i = 0; i < W * 4; i++) if (flipped[(H - 1 - y) * W * 4 + i] !== whole[y * W * 4 + i]) badFlip++;
let touched = 0; for (let i = 0; i < whole.length; i += 4) if (whole[i] !== base[i] || whole[i+1] !== base[i+1] || whole[i+2] !== base[i+2]) touched++;
console.log(JSON.stringify({bad, checked, badFlip, touchedShare: touched / (W * H), stride: N.pixelStride}));
"""
        res = run_node(js, '', 60)
        self.assertEqual(res['bad'], 0)
        self.assertEqual(res['badFlip'], 0, 'readPixels and the 2D canvas must describe the same noisy picture')
        self.assertGreater(res['checked'], 20000)
        # about one pixel in `stride` is touched (a channel with delta 0 does not change, so allow a wide band)
        self.assertLess(res['touchedShare'], 1.0 / res['stride'] + 0.03)
        self.assertGreater(res['touchedShare'], 0.2 / res['stride'])

    def test_rules_about_flat_content_tiny_reads_and_attached_canvases(self):
        with open(os.path.join(ROOT, 'ghostcore_extension', 'inject.js'), encoding='utf-8') as f:
            src = f.read()
        self.assertIn('const MIN_NOISE_PIXELS = 64;', src)
        for needle in ('isRichPixels(d, w)', 'isRichPixels(view, w)'):
            self.assertIn(needle, src)
        self.assertNotIn('canvas.isConnected', src, 'attached canvases must be covered too')


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class WorkerParityTests(unittest.TestCase):
    """The worker shim carries its own copy of the noise function: it must give the page's answer for every pixel."""

    def shim_function(self, name):
        m = re.search(r'var %s = function \(x, y\) \{.*?\n      \};' % name, stealth_engine._WORKER_SHIM, re.S)
        self.assertIsNotNone(m, name)
        return m.group(0)

    def test_pixel_function_is_identical_in_page_and_worker(self):
        for seed in ('prof-a', 'prof-b', 'prof-1796000000123'):
            s = stealth_engine.compute_profile_fingerprint_seeds(seed)
            js = (noise_module_js() + "const cfg = " + json.dumps(s) + r""";
const N = makeNoise(cfg);
const SALT = (cfg.canvasSalt | 0), STRIDE = cfg.canvasStride || 8, PHASE = (((cfg.canvasPhase | 0) % STRIDE) + STRIDE) % STRIDE;
""" + self.shim_function('pixelNoise') + r"""
let diff = 0, n = 0;
for (let y = 0; y < 400; y++) for (let x = 0; x < 600; x++) { n++; if (N.pixelNoise(x, y) !== pixelNoise(x, y)) diff++; }
console.log(JSON.stringify({diff, n}));
""")
            self.assertEqual(run_node(js, '', 60)['diff'], 0, seed)

    def test_generated_shim_is_valid_javascript_and_carries_the_gpu(self):
        import tempfile
        renderer = 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)'
        shim = stealth_engine.build_worker_shim(16, 'Google Inc. (NVIDIA)', renderer, 'Win32', extra={'hardwareConcurrency': 8},
                                                canvas=stealth_engine._canvas_seed_dict('prof-w'))
        with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False, encoding='utf-8') as f:
            f.write(shim)
        try:
            res = subprocess.run(['node', '--check', f.name], capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(res.returncode, 0, res.stderr[:400])
        finally:
            os.unlink(f.name)
        self.assertIn('"lovelace"', shim)
        self.assertIn('"nvidia"', shim)
        for placeholder in ('__VENDOR__', '__RENDERER__', '__MEM__', '__PLATFORM__', '__EXTRA__', '__CANVAS__', '__GPU__', '__GC_SHIM__'):
            self.assertNotIn(placeholder, shim)
        self.assertNotIn('MAX_TEXTURE', shim, 'limits are no longer faked')
        self.assertNotIn('getSupportedExtensions', shim, 'extension lists are no longer filtered')


if __name__ == '__main__':
    unittest.main()

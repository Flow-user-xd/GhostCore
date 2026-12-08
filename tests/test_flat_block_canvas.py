"""Pixelscan's mandatory canvas-noise test (2026-12-06) and the rule that keeps hard-edged content exact.

Pixelscan's browser card turns red when its "canvas noise" test fails.  The test (CoreTestsService.canvasNoiseOn2d in Pixelscan's page
code) draws 14 solid colours as 5x5 blocks on a 70x5 canvas, sends the canvas through toDataURL, loads the result as an image, draws it on
a second canvas and reads every block back: ONE pixel that is not the drawn colour fails the test.  GhostCore added noise to every
picture with 8 or more different colours, so this picture - 14 colours, no anti-aliasing - was noised and failed in every profile.

The rule now (inject.js isRichPixels, copied into the worker shim as `rich`): a picture is noised only when it has 8 colours AND at least 8
pixels that differ from BOTH neighbours on a row or a column (anti-aliased text edges, curves, gradients - what really differs between
machines).  Flat fills, QR codes and hard-edged colour blocks stay exactly as drawn.

The node tests always run when node is installed; the browser tests run when Playwright and a Chromium are available.
"""
import json
import os
import re
import shutil
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))
import stealth_engine  # noqa: E402
from test_noise_seeds import noise_module_js, run_node  # noqa: E402
import test_creepjs_tells as ct  # noqa: E402

HELPERS = r"""
const mkBuf = (w, h, fn) => { const d = new Uint8ClampedArray(w * h * 4); for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { const c = fn(x, y), o = (y * w + x) * 4; d[o] = c[0]; d[o + 1] = c[1]; d[o + 2] = c[2]; d[o + 3] = c.length > 3 ? c[3] : 255; } return d; };
const BLOCKS = [[255,0,0],[0,255,0],[0,0,255],[255,255,0],[255,0,255],[0,255,255],[1,1,1],[254,254,254],[0,0,0],[51,51,51],[102,102,102],[153,153,153],[204,204,204],[255,255,255]];
const cases = {
  flat: [mkBuf(64, 64, () => [100, 150, 200]), 64],
  pixelscanBlocks: [mkBuf(70, 5, (x) => BLOCKS[Math.floor(x / 5)]), 70],
  tallBlocks: [mkBuf(70, 40, (x) => BLOCKS[Math.floor(x / 5)]), 70],
  checker: [mkBuf(64, 64, (x, y) => ((x >> 2) + (y >> 2)) & 1 ? [0, 0, 0] : [255, 255, 255]), 64],
  wideStripes: [mkBuf(240, 20, (x) => [Math.floor(x / 6) * 6 % 256, 40, 90]), 240],
  hGradient: [mkBuf(200, 20, (x) => [x, 255 - x, 90]), 200],
  vGradient: [mkBuf(40, 200, (x, y) => [y, 100, 255 - y]), 40],
  diagonalEdges: [mkBuf(60, 60, (x, y) => { const dd = Math.hypot(x - 29.5, y - 29.5); const v = Math.max(0, Math.min(1, 20.5 - dd)); const g = Math.round(255 * (1 - v)); return [g, g, 200 - (g >> 2)]; }), 60],
};
"""


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class RichnessRule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        js = (noise_module_js() + HELPERS + r"""
const N = makeNoise({});
const out = {};
for (const k in cases) out[k] = N.isRichPixels(cases[k][0], cases[k][1]);
console.log(JSON.stringify(out));
""")
        cls.rich = run_node(js, '', 60)

    def test_flat_and_hard_edged_pictures_are_left_exactly_as_drawn(self):
        for k in ('flat', 'pixelscanBlocks', 'tallBlocks', 'checker', 'wideStripes'):
            self.assertFalse(self.rich[k], k)

    def test_anti_aliased_and_gradient_pictures_still_get_the_noise(self):
        for k in ('hGradient', 'vGradient', 'diagonalEdges'):
            self.assertTrue(self.rich[k], k)

    def test_the_worker_copy_gives_the_pages_answer_for_every_kind_of_picture(self):
        m = re.search(r'      var rich = function \(d, w\) \{.*?\n', stealth_engine._WORKER_SHIM)
        self.assertIsNotNone(m, 'the worker shim has no rich(d, w)')
        js = (noise_module_js() + HELPERS + m.group(0) + r"""
const N = makeNoise({});
let same = 0, diff = [];
const extra = {};
let seed = 12345; const rnd = () => (seed = (Math.imul(seed, 1103515245) + 12345) >>> 0) / 4294967296;
extra.noise = [mkBuf(50, 30, () => [Math.floor(rnd() * 256), Math.floor(rnd() * 256), Math.floor(rnd() * 256)]), 50];
extra.fewSoft = [mkBuf(50, 30, (x, y) => (x === 10 && y < 5) ? [x * 9 % 256, 0, 0] : [7, 7, 7]), 50];
extra.transparentEdges = [mkBuf(60, 30, (x, y) => [0, 0, 0, (x * 7 + y * 3) % 256]), 60];
extra.oddWidth = [mkBuf(37, 29, (x, y) => [(x * 5) % 256, (y * 11) % 256, 9]), 37];
for (const set of [cases, extra]) for (const k in set) { if (N.isRichPixels(set[k][0], set[k][1]) === rich(set[k][0], set[k][1])) same++; else diff.push(k); }
console.log(JSON.stringify({same, diff}));
""")
        res = run_node(js, '', 60)
        self.assertEqual(res['diff'], [])
        self.assertGreaterEqual(res['same'], 12)

    def test_the_rule_is_applied_in_every_read_path(self):
        with open(os.path.join(ROOT, 'ghostcore_extension', 'inject.js'), encoding='utf-8') as f:
            src = f.read()
        self.assertEqual(src.count('isRichPixels('), 3, 'definition + 2D / WebGL read paths')
        self.assertIn('!isRichPixels(d, w)', src)
        self.assertIn('!isRichPixels(view, w)', src)
        for call in ('rich(res.data, res.width)', 'rich(id.data, w)', 'rich(view, w)'):
            self.assertIn(call, stealth_engine._WORKER_SHIM)


# Pixelscan's canvasNoiseOn2d, step for step (its `finally { return o }` keeps the result of the LAST block; every block is checked here).
PIXELSCAN = r"""async () => {
 const s=[[255,0,0],[0,255,0],[0,0,255],[255,255,0],[255,0,255],[0,255,255],[1,1,1],[254,254,254],[0,0,0],[51,51,51],[102,102,102],[153,153,153],[204,204,204],[255,255,255]];
 const info = {};
 const e = async (n, t) => {
  const r = document.createElement('canvas'); document.body.append(r);
  try {
   const a = r.toDataURL.toString(); info.nativeShape = ([42, 38].indexOf(a.length) !== -1 && /(native code)/.test(a));
   Object.assign(r, {width: n * s.length, height: t});
   const c = r.getContext('2d');
   s.forEach((I, N) => { c.fillStyle = '#' + I.map(X => X.toString(16).padStart(2, '0')).join(''); c.fillRect(n * N, 0, n * (1 + N), t); });
   const m = r.toDataURL(), f = document.createElement('img');
   await new Promise(I => { f.onload = () => I(); f.src = m; });
   const x = document.createElement('canvas'); Object.assign(x, {width: n * s.length, height: t});
   const M = x.getContext('2d'); M.drawImage(f, 0, 0);
   const per = s.map((I, N) => { const X = M.getImageData(n * N, 0, n, t).data, B = new Uint32Array(X.buffer), J = new Map(); B.forEach(U => J.set(U, (J.get(U) || 0) + 1)); const re = new Uint32Array(new Uint8Array([...I, 255]).buffer)[0]; return (J.has(re) ? J.get(re) : 0) === n * t; });
   info.allBlocks = per.every(Boolean); return m;
  } finally { document.body.removeChild(r); }
 };
 const [n, t] = await Promise.all([e(5, 5), e(5, 5)]);
 info.identical = n === t; return info;
}"""

# A BrowserLeaks / FingerprintJS style picture: text, a gradient, an arc.  Returns a hash of what the page reads.
TEXT_PICTURE = r"""() => {
 const c = document.createElement('canvas'); c.width = 240; c.height = 60; const x = c.getContext('2d');
 const g = x.createLinearGradient(0, 0, 240, 0); g.addColorStop(0, '#f60'); g.addColorStop(1, '#09f'); x.fillStyle = g; x.fillRect(0, 0, 240, 60);
 x.font = '18px Arial'; x.fillStyle = '#222'; x.fillText('Cwm fjordbank glyphs vext quiz', 8, 36);
 x.beginPath(); x.arc(200, 30, 18, 0, 6.28); x.strokeStyle = '#fff'; x.stroke();
 const d = x.getImageData(0, 0, 240, 60).data; let h = 7; for (let i = 0; i < d.length; i++) h = (Math.imul(h, 31) + d[i]) >>> 0; return h;
}"""


class PixelscanCanvasTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        jobs = [(PIXELSCAN, None)] + [(PIXELSCAN, ct._cfg(s)) for s in ('profile-A', 'profile-B', 'profile-C', 'prof-1796000000123')]
        cls.px = ct._collect(jobs)
        cls.pic = ct._collect([(TEXT_PICTURE, None), (TEXT_PICTURE, ct._cfg('profile-A')), (TEXT_PICTURE, ct._cfg('profile-B'))])

    def test_untouched_browser_passes(self):
        self.assertTrue(self.px[0]['allBlocks'])

    def test_every_profile_passes_every_block_and_both_runs_agree(self):
        for i, r in enumerate(self.px[1:], 1):
            self.assertTrue(r['allBlocks'], 'profile %d: a colour block came back different' % i)
            self.assertTrue(r['identical'], 'profile %d: the two runs differ' % i)
            self.assertTrue(r['nativeShape'], 'profile %d: toDataURL does not print as native' % i)

    def test_a_text_picture_still_differs_from_the_real_machine_and_between_profiles(self):
        plain, a, b = self.pic
        self.assertNotEqual(a, plain)
        self.assertNotEqual(b, plain)
        self.assertNotEqual(a, b)


if __name__ == '__main__':
    unittest.main()

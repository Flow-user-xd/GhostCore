"""Pixelscan's mandatory canvas-noise test (2026-12-06).

Pixelscan's browser card turns red when its "canvas noise" test fails.  The test (CoreTestsService.canvasNoiseOn2d in Pixelscan's page code) draws 14 solid colours as
5x5 blocks on a 70x5 canvas, sends the canvas through toDataURL, loads the result as an image, draws it on a second canvas and reads every block back: ONE pixel that
is not the drawn colour fails the test.  GhostCore once added noise to every picture with 8 or more different colours, so this one was noised and failed in every
profile.  Now only soft edges of text and shapes get noise (the rules: inject.js coverGraphics, test_canvas_rules.py); here is the scanner's own test, step for step.
"""
import unittest

from tests.page_script import launch, need_browser, page_of, profile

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
        with need_browser()() as pw:
            browser = launch(pw)
            try:
                cls.untouched = page_of(browser).evaluate(PIXELSCAN)
                cls.profiles = {s: page_of(browser, profile(s)).evaluate(PIXELSCAN) for s in ('profile-A', 'profile-B', 'profile-C', 'prof-1796000000123')}
                cls.pic = [page_of(browser, cfg).evaluate(TEXT_PICTURE) for cfg in (None, profile('profile-A'), profile('profile-B'))]
            finally:
                browser.close()

    def test_untouched_browser_passes(self):
        self.assertTrue(self.untouched['allBlocks'])

    def test_every_profile_passes_every_block_and_both_runs_agree(self):
        for name, r in self.profiles.items():
            self.assertTrue(r['allBlocks'], name + ': a colour block came back different')
            self.assertTrue(r['identical'], name + ': the two runs differ')
            self.assertTrue(r['nativeShape'], name + ': toDataURL does not print as native')

    def test_a_text_picture_still_differs_from_the_real_machine_and_between_profiles(self):
        self.assertEqual(len(set(self.pic)), 3)


if __name__ == '__main__':
    unittest.main()

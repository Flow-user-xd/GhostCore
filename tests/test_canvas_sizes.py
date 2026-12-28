"""No canvas may be exempt from the canvas noise because of its size, its name, or because a picture was drawn on it.

Older versions skipped canvases of exactly 240x60 and 21x120 pixels ("integrity canvases"); 240x60 is the size BrowserLeaks' canvas test draws at, so that test got
the machine's own hash, the same in every profile.  Until wave 4 the same was true for a canvas whose id contained "captcha", and for every canvas on which
drawImage had been used: copying a canvas once was enough to see the PC's own picture.
"""
import hashlib
import unittest

from tests.page_script import launch, need_browser, page_of, profile, read, worker_script

# The classic canvas test: an orange rectangle, blue text and translucent green text on top of it.
DRAW = """async (sizes) => {
  const draw = c => { const x = c.getContext('2d');
    x.textBaseline = 'alphabetic'; x.font = "14px 'Arial'";
    x.fillStyle = '#f60'; x.fillRect(125, 1, 62, 20);
    x.fillStyle = '#069'; x.fillText('BrowserLeaks,com <canvas> 1.0', 2, 15);
    x.fillStyle = 'rgba(102, 204, 0, 0.7)'; x.fillText('BrowserLeaks,com <canvas> 1.0', 4, 17); return c; };
  const make = (w, h, id) => { const c = document.createElement('canvas'); c.width = w; c.height = h; if (id) c.id = id; return c; };
  const copy = async (from, how) => { const c = make(240, 60); c.getContext(how === 'bitmaprenderer' ? how : '2d')[how === 'bitmaprenderer' ? 'transferFromImageBitmap' : 'drawImage'](from, 0, 0); return c.toDataURL(); };
  const out = {};
  for (const [w, h] of sizes) out[w + 'x' + h] = draw(make(w, h)).toDataURL();
  out['a canvas called captcha'] = draw(make(240, 60, 'captcha-canvas')).toDataURL();
  const shown = draw(make(240, 60)); document.body.appendChild(shown); out['a canvas on the page'] = shown.toDataURL();
  const c = draw(make(240, 60)); out['copied to another canvas'] = await copy(c, '2d');
  out['copied twice'] = await (async () => { const a = make(240, 60); a.getContext('2d').drawImage(c, 0, 0); return copy(a, '2d'); })();
  out['through an ImageBitmap'] = await copy(await createImageBitmap(c), '2d');
  out['shown by a bitmaprenderer canvas'] = await copy(await createImageBitmap(c), 'bitmaprenderer');
  const off = draw(new OffscreenCanvas(240, 60)); out['from an OffscreenCanvas'] = await copy(off, '2d');
  out['from transferToImageBitmap'] = await copy(draw(new OffscreenCanvas(240, 60)).transferToImageBitmap(), '2d');
  const picture = make(240, 60), x = picture.getContext('2d'), dot = new Image(); dot.src = make(1, 1).toDataURL(); await dot.decode(); x.drawImage(dot, 0, 0); draw(picture);
  out['a picture first, then text'] = picture.toDataURL();
  const svg = new Image(); svg.src = 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="240" height="60"><text x="2" y="30" font-family="Arial" font-size="18">SVG draws text too</text></svg>'); await svg.decode();
  out['text inside an SVG picture'] = await copy(svg, '2d');
  const blob = new Image(); blob.src = URL.createObjectURL(new Blob(['<svg xmlns="http://www.w3.org/2000/svg" width="240" height="60"><text x="2" y="30" font-family="Arial" font-size="18">SVG draws text too</text></svg>'], { type: 'image/svg+xml' })); await blob.decode();
  out['text inside an SVG from a blob address'] = await copy(blob, '2d');
  const frame = document.createElement('iframe'); document.body.appendChild(frame); const F = frame.contentWindow;
  const read = (P, name, self, ...a) => P.prototype[name].call(self, ...a);
  out["read with another frame's toDataURL"] = read(F.HTMLCanvasElement, 'toDataURL', draw(make(240, 60)));
  out["read with another frame's getImageData"] = Array.from(read(F.CanvasRenderingContext2D, 'getImageData', draw(make(240, 60)).getContext('2d'), 0, 0, 240, 60).data).join();
  return out; }"""
SIZES = [(240, 60), (21, 120), (241, 60), (300, 60), (2000, 200), (16, 20)]


def _hashes(playwright, cfg):
    browser = launch(playwright)
    try:
        page = page_of(browser, cfg)
        got = {k: hashlib.md5(v.encode()).hexdigest() for k, v in page.evaluate(DRAW, SIZES).items()}
        return got, page.evaluate('() => window.__report || []')
    finally:
        browser.close()


class EveryCanvasGetsTheProfilesNoise(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with need_browser()() as pw:
            cls.plain, _ = _hashes(pw, None)
            cls.a, cls.report = _hashes(pw, profile('canvas-size-profile-A'))
            cls.b, _ = _hashes(pw, profile('canvas-size-profile-B'))
            cls.again, _ = _hashes(pw, profile('canvas-size-profile-A'))

    def test_the_script_ran_without_an_error_of_its_own(self):
        self.assertEqual(self.report, [])

    def test_no_canvas_shows_the_pcs_own_picture(self):
        for name in self.plain:
            self.assertNotEqual(self.a[name], self.plain[name], name + ': the picture of the PC itself')

    def test_every_canvas_differs_between_two_profiles(self):
        for name in self.plain:
            self.assertNotEqual(self.a[name], self.b[name], name + ': the same picture in two profiles')

    def test_the_same_profile_gives_the_same_picture_every_time(self):
        self.assertEqual(self.a, self.again)

    def test_a_copy_shows_the_same_picture_as_the_original(self):
        """in the untouched browser as well: whatever a page compares, the profile answers like a real machine"""
        for name in ('copied to another canvas', 'copied twice', 'through an ImageBitmap', 'a canvas on the page', 'a canvas called captcha', "read with another frame's toDataURL"):
            self.assertEqual(self.plain[name], self.plain['240x60'], name + ' (untouched browser)')
            self.assertEqual(self.a[name], self.a['240x60'], name)


class NoSizeExemptionInSource(unittest.TestCase):
    def test_neither_script_knows_a_size_or_a_name(self):
        for text in (read('ghostcore_extension', 'inject.js').split('// Not done any more')[0], worker_script('x')):
            for word in ('=== 240', '=== 60', '=== 120', 'captcha', '.id', 'isConnected'):
                self.assertNotIn(word, text)


if __name__ == '__main__':
    unittest.main()

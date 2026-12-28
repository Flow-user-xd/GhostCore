"""Every way of reading one canvas must give the same pixels, noise or not.

BrowserScan's "Canvas Tampering" line is three canvas checks merged into one (rules isCanvasNative, isOSCCorrect, isCNTCorrect;
isOSCCorrect also passes when the isCIDCorrect check does).  Two of them compare the same picture read through different canvas
functions, so a noise that differs between those functions looks like tampering:

  * OSC: the same 240x60 scene on a canvas element and on an OffscreenCanvas; canvas.toDataURL() must equal
    offscreen.convertToBlob() read as a data URL.
  * CID: getImageData() of a canvas must equal the pixels of an <img> decoded from the same canvas' toDataURL().
  * CNT: a flat fill covering the whole canvas must read the same whatever was drawn below it.
  * NATIVE: canvas.toDataURL.toString() must still contain "native".

Two faults broke this (found on 2026-12-05 with BrowserScan's own code, decoded from dist/YCmE8la_.js): the noise changed colour values of semi-transparent
pixels, which a canvas stores premultiplied by alpha, so they did not survive the write-back that toDataURL does; and OffscreenCanvas.convertToBlob in the page
script skipped the noise altogether while its getImageData had it.  Since wave 4 one function decides for every way of reading (test_canvas_rules.py has
the general rules); this file keeps the scanner's own checks and the comparison of a page with its workers.

The browser tests run when Playwright and a Chromium are available (GHOSTCORE_TEST_CHROMIUM).
"""
import hashlib
import unittest

from tests.page_script import launch, need_browser, page_of, profile, worker_script


# BrowserScan's canvas rules, ported from its bundle (2026-12-05).  D is FingerprintJS' text scene; J / F are the CNT pair.
RULES = r"""async () => {
  const wait = () => new Promise(r => setTimeout(r, 0));
  const O = () => { const t = document.createElement('canvas'); t.width = 1; t.height = 1; const e = t.getContext && t.getContext('2d'); return [t, e]; };
  const P = (x, t) => !!(t && x.toDataURL) && x.toDataURL().indexOf('data:image/png;base64') !== -1;
  const TEXT = 'Cwm fjordbank gly \u{1F603}';
  const D = async (x, t) => { x.width = 240; x.height = 60; t.textBaseline = 'alphabetic'; t.fillStyle = '#f60'; t.fillRect(100, 1, 62, 20); t.fillStyle = '#069'; t.font = '11pt "Times New Roman"';
    t.fillText(TEXT, 2, 15); await wait(); t.fillStyle = 'rgba(102, 204, 0, 0.2)'; t.font = '18pt Arial'; t.fillText(TEXT, 4, 45); };
  const J = async (x, t) => { x.width = 240; x.height = 60; t.textBaseline = 'alphabetic'; t.fillStyle = '#069'; t.font = '11pt "Times New Roman"'; t.fillText(TEXT, 2, 15); await wait();
    t.fillStyle = 'rgba(102, 204, 0, 0.2)'; t.font = '18pt Arial'; t.fillText(TEXT, 4, 45); t.fillStyle = '#f60'; t.fillRect(0, 0, 240, 60); };
  const F = async (x, t) => { x.width = 240; x.height = 60; t.fillStyle = '#f60'; t.fillRect(0, 0, 240, 60); };
  const decode = (url) => new Promise(res => { const n = new Image; n.onload = () => { const c = document.createElement('canvas'); c.width = 240; c.height = 60; const x = c.getContext('2d'); x.drawImage(n, 0, 0); res(x.getImageData(0, 0, 240, 60).data); }; n.src = url; });
  const blobUrl = (b) => new Promise(r => { const f = new FileReader; f.onload = () => r(f.result); f.readAsDataURL(b); });
  const diff = (a, b) => { let n = 0, partial = 0; for (let i = 0; i < a.length; i += 4) { if (a[i] !== b[i] || a[i + 1] !== b[i + 1] || a[i + 2] !== b[i + 2] || a[i + 3] !== b[i + 3]) { n++; if (a[i + 3] !== 255) partial++; } } return {pixels: n, partialAlpha: partial}; };
  const out = {};
  out.native = /native/i.test(O()[0].toDataURL.toString());
  out.osc = await (async () => { const x = new OffscreenCanvas(240, 60), t = x.getContext('2d'), [e, a] = O(); await D(e, a); await D(x, t); const o = e.toDataURL();
    return await new Promise(c => { x.convertToBlob().then(r => { const i = new FileReader; i.readAsDataURL(r); i.addEventListener('load', A => c(A.target.result === o), false); }); }); })();
  out.cnt = await (async () => { const [t, e] = O(), [a, o] = O(); await J(a, o); await F(t, e); return t.toDataURL() === a.toDataURL(); })();
  out.cid = await (async () => { const [t, e] = O(), [a, o] = O(); await D(t, e); const c = t.toDataURL(); a.width = 240; a.height = 60;
    return await new Promise(s => { const n = new Image; n.onload = function () { o.drawImage(n, 0, 0); s(diff(e.getImageData(0, 0, 240, 60).data, o.getImageData(0, 0, 240, 60).data)); }; n.src = c; }); })();
  // all four ways of reading the same scene, pixel by pixel
  const html = document.createElement('canvas'), hx = html.getContext('2d'); await D(html, hx);
  const off = new OffscreenCanvas(240, 60), ox = off.getContext('2d'); await D(off, ox);
  const Hg = hx.getImageData(0, 0, 240, 60).data, Hu = await decode(html.toDataURL()), Og = ox.getImageData(0, 0, 240, 60).data, Ou = await decode(await blobUrl(await off.convertToBlob()));
  const blobHtml = await new Promise(r => html.toBlob(r)); const Hb = await decode(await blobUrl(blobHtml));
  out.paths = {'html getImageData vs toDataURL': diff(Hg, Hu), 'html getImageData vs toBlob': diff(Hg, Hb), 'offscreen getImageData vs convertToBlob': diff(Og, Ou), 'html vs offscreen getImageData': diff(Hg, Og), 'html vs offscreen picture': diff(Hu, Ou)};
  out.pixels = Array.from(Hg);
  // other scenes: what the profile's noise does to their data URL
  const scene = (w, h, f) => { const c = document.createElement('canvas'); c.width = w; c.height = h; const x = c.getContext('2d'); f(x); return c.toDataURL(); };
  out.scenes = {
    text240: scene(240, 60, x => { x.textBaseline = 'alphabetic'; x.fillStyle = '#f60'; x.fillRect(100, 1, 62, 20); x.fillStyle = '#069'; x.font = '11pt "Times New Roman"'; x.fillText(TEXT, 2, 15); x.fillStyle = 'rgba(102, 204, 0, 0.2)'; x.font = '18pt Arial'; x.fillText(TEXT, 4, 45); }),
    leaks220: scene(220, 30, x => { x.textBaseline = 'alphabetic'; x.font = "14px 'Arial'"; x.fillStyle = '#f60'; x.fillRect(125, 1, 62, 20); x.fillStyle = '#069'; x.fillText('BrowserLeaks,com <canvas> 1.0', 2, 15); x.fillStyle = 'rgba(102, 204, 0, 0.7)'; x.fillText('BrowserLeaks,com <canvas> 1.0', 4, 17); }),
    geometry122: scene(122, 110, x => { x.globalCompositeOperation = 'multiply'; for (const [c, px, py] of [['#f2f', 40, 40], ['#2ff', 80, 40], ['#ff2', 60, 80]]) { x.fillStyle = c; x.beginPath(); x.arc(px, py, 40, 0, Math.PI * 2, true); x.closePath(); x.fill(); } x.fillStyle = '#f9c'; x.arc(60, 60, 60, 0, Math.PI * 2, true); x.arc(60, 60, 20, 0, Math.PI * 2, true); x.fill('evenodd'); }),
  };
  return out;
}"""


def _run(playwright, cfg):
    browser = launch(playwright)
    try:
        return page_of(browser, cfg).evaluate(RULES)
    finally:
        browser.close()


class ReadPathsAgree(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with need_browser()() as pw:
            cls.plain = _run(pw, None)
            cls.a = _run(pw, profile('profile-A'))
            cls.b = _run(pw, profile('profile-B'))

    def test_browserscan_rules_hold_in_a_profile(self):
        for name, r in (('A', self.a), ('B', self.b)):
            self.assertTrue(r['native'], name)
            self.assertEqual(r['cid']['pixels'], 0, name + ': getImageData differs from the picture decoded from toDataURL')
            self.assertTrue(r['cnt'], name)
            # the untouched browser is the yardstick for OffscreenCanvas vs canvas element (their rendering may differ by GPU)
            self.assertTrue(r['osc'] or not self.plain['osc'], name + ': toDataURL differs from convertToBlob')

    def test_every_read_path_gives_the_same_pixels(self):
        for name, r in (('A', self.a), ('B', self.b)):
            for path, d in r['paths'].items():
                self.assertEqual(d['pixels'], 0, '%s: %s differ in %d pixels (%d semi-transparent)' % (name, path, d['pixels'], d['partialAlpha']))

    def test_noise_is_still_there_and_per_profile(self):
        for scene in ('text240', 'leaks220', 'geometry122'):
            ha, hb, hp = (hashlib.md5(r['scenes'][scene].encode()).hexdigest() for r in (self.a, self.b, self.plain))
            self.assertNotEqual(ha, hp, scene + ': profile A equals the untouched browser')
            self.assertNotEqual(hb, hp, scene + ': profile B equals the untouched browser')
            self.assertNotEqual(ha, hb, scene + ': two profiles give the same picture')


class WorkerMatchesPage(unittest.TestCase):
    """A worker must draw the same noise as its page for the same scene (both run the same lines)."""
    SCENE = """const D = (x) => { x.textBaseline = 'alphabetic'; x.fillStyle = '#f60'; x.fillRect(100, 1, 62, 20); x.fillStyle = '#069'; x.font = '11pt Arial';
      x.fillText('Cwm fjordbank gly', 2, 15); x.fillStyle = 'rgba(102, 204, 0, 0.2)'; x.font = '18pt Arial'; x.fillText('Cwm fjordbank gly', 4, 45); };"""

    @classmethod
    def setUpClass(cls):
        sync_playwright = need_browser()
        seed = 'profile-A'
        body = cls.SCENE + """
        onmessage = async () => { const o = new OffscreenCanvas(240, 60), x = o.getContext('2d'); D(x);
          const gid = Array.from(x.getImageData(0, 0, 240, 60).data); const b = await o.convertToBlob(); const u = new Uint8Array(await b.arrayBuffer());
          let h = 0; for (let i = 0; i < u.length; i++) h = (Math.imul(h, 31) + u[i]) | 0; postMessage({gid, pngHash: h, pngLen: u.length}); };"""
        page_js = """async (src) => {
          %s
          const o = new OffscreenCanvas(240, 60), x = o.getContext('2d'); D(x);
          const gid = Array.from(x.getImageData(0, 0, 240, 60).data); const b = await o.convertToBlob(); const u = new Uint8Array(await b.arrayBuffer());
          let h = 0; for (let i = 0; i < u.length; i++) h = (Math.imul(h, 31) + u[i]) | 0;
          const w = new Worker(URL.createObjectURL(new Blob([src], {type: 'text/javascript'})));
          const fromWorker = await new Promise((res, rej) => { w.onmessage = e => res(e.data); w.onerror = e => rej(e.message); w.postMessage(1); });
          return {page: {gid, pngHash: h, pngLen: u.length}, worker: fromWorker};
        }""" % cls.SCENE
        with sync_playwright() as pw:
            browser = launch(pw)
            try:
                cls.res = page_of(browser, profile(seed)).evaluate(page_js, worker_script(seed) + '\n' + body)
            finally:
                browser.close()

    def test_worker_and_page_read_the_same_pixels(self):
        self.assertEqual(self.res['page']['gid'], self.res['worker']['gid'])

    def test_worker_and_page_encode_the_same_picture(self):
        self.assertEqual((self.res['page']['pngLen'], self.res['page']['pngHash']), (self.res['worker']['pngLen'], self.res['worker']['pngHash']))


if __name__ == '__main__':
    unittest.main()

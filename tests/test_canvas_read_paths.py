"""Every way of reading one canvas must give the same pixels, noise or not.

BrowserScan's "Canvas Tampering" line is three canvas checks merged into one (rules isCanvasNative, isOSCCorrect, isCNTCorrect;
isOSCCorrect also passes when the isCIDCorrect check does).  Two of them compare the same picture read through different canvas
functions, so a noise that differs between those functions looks like tampering:

  * OSC: the same 240x60 scene on a canvas element and on an OffscreenCanvas; canvas.toDataURL() must equal
    offscreen.convertToBlob() read as a data URL.
  * CID: getImageData() of a canvas must equal the pixels of an <img> decoded from the same canvas' toDataURL().
  * CNT: a flat fill covering the whole canvas must read the same whatever was drawn below it.
  * NATIVE: canvas.toDataURL.toString() must still contain "native".

Two faults broke this (found on 2026-12-05 with BrowserScan's own code, decoded from dist/YCmE8la_.js): the noise changed colour values of
semi-transparent pixels, which a canvas stores premultiplied by alpha, so they did not survive the write-back that toDataURL does; and
OffscreenCanvas.convertToBlob in the page script skipped the noise altogether (the context type is only recorded for canvas
elements) while its getImageData had it.  The noise now changes fully opaque pixels only, and every OffscreenCanvas gets it once.

The browser tests run when Playwright and a Chromium are available (GHOSTCORE_TEST_CHROMIUM); the source guards always run.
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


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


class SourceGuards(unittest.TestCase):
    def test_page_noise_changes_only_opaque_pixels(self):
        js = _read('ghostcore_extension', 'inject.js')
        body = js[js.index('function noiseRegion('):]
        body = body[:body.index('return true;')]
        self.assertIn('d[o + 3] !== 255', body)
        self.assertNotIn('d[o + 3] === 0', body)

    def test_worker_shim_noise_changes_only_opaque_pixels(self):
        py = _read('stealth_engine.py')
        body = py[py.index('var region = function'):]
        body = body[:body.index('var origin = function')]
        self.assertIn('d[o + 3] !== 255', body)
        self.assertNotIn('d[o + 3] === 0', body)

    def test_convert_to_blob_uses_the_browsers_own_get_image_data_and_every_offscreen_canvas(self):
        js = _read('ghostcore_extension', 'inject.js')
        i = js.index('const patchedConvertToBlob')
        body = js[i:js.index("targetWin.OffscreenCanvas.prototype.convertToBlob = makeNative", i)]
        self.assertIn('origOffGetImageData', body)          # not the patched getImageData: that would add the noise twice
        self.assertNotIn('canvasContextMap', body)          # context types are only tracked for canvas elements
        self.assertNotIn('offCtx.getImageData(0, 0, this.width, this.height)', body.replace('origOffGetImageData ? Reflect.apply(origOffGetImageData, offCtx, [0, 0, this.width, this.height]) : offCtx.getImageData(0, 0, this.width, this.height)', ''))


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


def _cfg(seed):
    s = se.compute_profile_fingerprint_seeds(seed)
    return {'canvasR': s['canvasR'], 'canvasG': s['canvasG'], 'canvasB': s['canvasB'], 'canvasStride': s['canvasStride'],
            'canvasSalt': s['canvasSalt'], 'canvasPhase': s['canvasPhase'], 'audioNoise': s['audioNoise']}


def _run(playwright, cfg):
    inject = _read('ghostcore_extension', 'inject.js')
    browser = playwright.chromium.launch(executable_path=CHROMIUM, headless=True,
                                         args=['--no-sandbox', '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'])
    try:
        ctx = browser.new_context()
        if cfg is not None:
            ctx.add_init_script('window.__ghost_tmp_cfg__ = ' + json.dumps(cfg) + ';\n' + inject)
        page = ctx.new_page()
        page.goto('about:blank')
        return page.evaluate(RULES)
    finally:
        browser.close()


class ReadPathsAgree(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise unittest.SkipTest('Playwright is not installed')
        if not os.path.exists(CHROMIUM):
            raise unittest.SkipTest('no Chromium at %s (set GHOSTCORE_TEST_CHROMIUM)' % CHROMIUM)
        with sync_playwright() as pw:
            cls.plain = _run(pw, None)
            cls.a = _run(pw, _cfg('profile-A'))
            cls.b = _run(pw, _cfg('profile-B'))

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

    def test_only_opaque_pixels_change(self):
        p, a = self.plain['pixels'], self.a['pixels']
        changed = 0
        for i in range(0, len(p), 4):
            if p[i:i + 4] != a[i:i + 4]:
                changed += 1
                self.assertEqual(p[i + 3], 255, 'a semi-transparent pixel was changed at index %d' % (i // 4))
                self.assertEqual(a[i + 3], 255)
        self.assertGreater(changed, 40, 'the noise changed almost nothing')


class WorkerMatchesPage(unittest.TestCase):
    """The worker shim must draw the same noise as the page for the same scene (same pixel function, same opaque-only rule)."""
    SCENE = """const D = (x) => { x.textBaseline = 'alphabetic'; x.fillStyle = '#f60'; x.fillRect(100, 1, 62, 20); x.fillStyle = '#069'; x.font = '11pt Arial';
      x.fillText('Cwm fjordbank gly', 2, 15); x.fillStyle = 'rgba(102, 204, 0, 0.2)'; x.font = '18pt Arial'; x.fillText('Cwm fjordbank gly', 4, 45); };"""

    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise unittest.SkipTest('Playwright is not installed')
        if not os.path.exists(CHROMIUM):
            raise unittest.SkipTest('no Chromium at %s (set GHOSTCORE_TEST_CHROMIUM)' % CHROMIUM)
        seed = 'profile-A'
        shim = se.build_worker_shim(8, 'Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4060 Ti (0x00002803) Direct3D11 vs_5_0 ps_5_0, D3D11)',
                                    'Windows', canvas=se._canvas_seed_dict(seed))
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
        inject = _read('ghostcore_extension', 'inject.js')
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=CHROMIUM, headless=True, args=['--no-sandbox'])
            try:
                ctx = browser.new_context()
                ctx.add_init_script('window.__ghost_tmp_cfg__ = ' + json.dumps(_cfg(seed)) + ';\n' + inject)
                page = ctx.new_page()
                page.goto('about:blank')
                cls.res = page.evaluate(page_js, shim + '\n' + body)
            finally:
                browser.close()

    def test_worker_and_page_read_the_same_pixels(self):
        self.assertEqual(self.res['page']['gid'], self.res['worker']['gid'])

    def test_worker_and_page_encode_the_same_picture(self):
        self.assertEqual((self.res['page']['pngLen'], self.res['page']['pngHash']), (self.res['worker']['pngLen'], self.res['worker']['pngHash']))


if __name__ == '__main__':
    unittest.main()

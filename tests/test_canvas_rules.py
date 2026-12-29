"""Where the canvas noise must NOT be, and that it is the same from every side.

A page knows what a filled rectangle, a crisp line, a decoded picture or its own pixels have to look like, so a change there is proof of tampering - and it breaks real
sites: map libraries read heights out of the pixels of picture tiles.  And a page can read one canvas in many ways (whole, in parts, pixel by pixel, as numbers from
0 to 1, by writing it back and reading it again): all of them have to agree.  Each check runs in an untouched browser as well, which is the yardstick.
"""
import unittest

from tests.page_script import launch, need_browser, page_of, profile, worker_script

PAGE = r"""async (workerScript) => {
  const out = {}, mk = (w, h) => { const c = document.createElement('canvas'); c.width = w; c.height = h; return c; };
  const same = (a, b) => { let n = 0; for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) n++; return n; };
  const text = (x, colour = '#069') => { x.fillStyle = colour; x.font = '18px Arial'; x.fillText('Cwm fjordbank glyphs', 6, 40); };
  const scene = x => { x.fillStyle = '#fff'; x.fillRect(0, 0, 240, 60); x.fillStyle = '#f60'; x.fillRect(100, 1, 62, 50); text(x); x.fillStyle = 'rgba(102,204,0,0.4)'; x.fillText('Cwm fjordbank glyphs', 9, 44); };
  const glass = x => { text(x); x.fillStyle = 'rgba(200,30,90,0.6)'; x.beginPath(); x.arc(120, 30, 22.5, 0, 7); x.fill(); };
  const decode = async url => { const i = new Image(); i.src = url; await i.decode(); return i; };

  // ---- 1. known pixels -------------------------------------------------------------------------------------------------------------------------------------
  // MapLibre's own test for a tampered canvas: 5 x 5 rectangles of one pixel, every byte equal to its position
  for (const [kind, c] of [['page', mk(5, 5)], ['offscreen', new OffscreenCanvas(5, 5)]]) {
    const x = c.getContext('2d', { willReadFrequently: true }); let wrong = 0;
    for (let i = 0; i < 25; i++) { x.fillStyle = `rgb(${i * 4},${i * 4 + 1},${i * 4 + 2})`; x.fillRect(i % 5, i / 5 | 0, 1, 1); }
    x.getImageData(0, 0, 5, 5).data.forEach((v, i) => { if (i % 4 !== 3 && v !== i) wrong++; });
    out['known pixels, ' + kind] = wrong;
  }
  { const c = mk(64, 32), x = c.getContext('2d'), want = []; let s = 7; const rnd = () => (s = Math.imul(s, 48271) % 2147483647, Math.abs(s) % 256);
    for (let y = 0; y < 32; y++) for (let i = 0; i < 64; i++) { const p = [rnd(), rnd(), rnd()]; want.push(...p, 255); x.fillStyle = `rgb(${p})`; x.fillRect(i, y, 1, 1); }
    out['random pixels'] = same(x.getImageData(0, 0, 64, 32).data, want);
    const again = mk(64, 32).getContext('2d'); again.drawImage(await decode(c.toDataURL()), 0, 0); out['random pixels, through toDataURL'] = same(again.getImageData(0, 0, 64, 32).data, want);
    const mine = mk(64, 32).getContext('2d'); mine.putImageData(new ImageData(new Uint8ClampedArray(want), 64, 32), 0, 0); out['pixels the page wrote'] = same(mine.getImageData(0, 0, 64, 32).data, want);
    // pictures: as an <img>, as an ImageBitmap (map tiles)
    const png = mk(64, 32); png.getContext('2d').putImageData(new ImageData(new Uint8ClampedArray(want), 64, 32), 0, 0); const url = png.toDataURL(), blob = await (await fetch(url)).blob();
    for (const [name, picture] of [['img', await decode(url)], ['ImageBitmap', await createImageBitmap(blob)], ['ImageBitmap of an img', await createImageBitmap(await decode(url))]]) { const p = mk(64, 32).getContext('2d'); p.drawImage(picture, 0, 0); out['a picture as ' + name] = same(p.getImageData(0, 0, 64, 32).data, want); }
    // the same in a worker, which gets the picture from the page
    const w = new Worker(URL.createObjectURL(new Blob([workerScript, `
      onmessage = async e => { const { bitmap, blob } = e.data, read = b => { const x = new OffscreenCanvas(64, 32).getContext('2d'); x.drawImage(b, 0, 0); return Array.from(x.getImageData(0, 0, 64, 32).data); };
        const text = new OffscreenCanvas(240, 60), x = text.getContext('2d'); x.font = '18px Arial'; x.fillText('Cwm fjordbank glyphs', 6, 40);
        const copy = new OffscreenCanvas(240, 60).getContext('2d'); copy.drawImage(text, 0, 0); const moved = new OffscreenCanvas(240, 60).getContext('2d'), whole = Array.from(x.getImageData(0, 0, 240, 60).data); moved.drawImage(text.transferToImageBitmap(), 0, 0);
        postMessage({ sent: read(bitmap), made: read(await createImageBitmap(blob)), text: whole, copied: Array.from(copy.getImageData(0, 0, 240, 60).data), moved: Array.from(moved.getImageData(0, 0, 240, 60).data) }); };`], { type: 'text/javascript' })));
    const bitmap = await createImageBitmap(blob); w.postMessage({ bitmap, blob }, [bitmap]);
    const r = await new Promise((ok, no) => { w.onmessage = e => ok(e.data); w.onerror = e => no(new Error(e.message)); });
    out['a tile sent to a worker'] = same(r.sent, want); out['a tile made in a worker'] = same(r.made, want);
    out['worker: a copy differs'] = same(r.text, r.copied) + same(r.text, r.moved);
    out.workerText = r.text;
  }
  // ---- 2. on a canvas with text: the even parts, crisp lines, the exact colour of the letters ----------------------------------------------------------------
  { const c = mk(240, 60), x = c.getContext('2d'); scene(x); const d = x.getImageData(102, 2, 58, 18).data; let wrong = 0; for (let i = 0; i < d.length; i += 4) if (d[i] !== 255 || d[i + 1] !== 102 || d[i + 2] !== 0 || d[i + 3] !== 255) wrong++;
    out['even area beside the text'] = wrong; }
  { const c = mk(60, 60), x = c.getContext('2d'); x.fillStyle = '#fff'; x.fillRect(0, 0, 60, 60); x.strokeStyle = '#000'; x.lineWidth = 1; for (let i = 0; i < 5; i++) { x.beginPath(); x.moveTo(5.5 + i * 11, 0); x.lineTo(5.5 + i * 11, 60); x.moveTo(0, 5.5 + i * 11); x.lineTo(60, 5.5 + i * 11); x.stroke(); }
    const colours = new Set(new Uint32Array(x.getImageData(0, 0, 60, 60).data.buffer)); out['crisp lines: colours'] = colours.size; }
  { const c = mk(240, 60), x = c.getContext('2d'); x.font = '26px Arial'; x.fillStyle = 'rgb(0, 102, 153)'; x.fillText('Cwm fjordbank gly', 6, 40); const d = x.getImageData(0, 0, 240, 60).data, colours = new Set(), byAlpha = {}; for (let i = 0; i < d.length; i += 4) { if (d[i + 3] === 255) colours.add([d[i], d[i + 1], d[i + 2]].join()); else if (d[i + 3]) (byAlpha[d[i + 3]] = byAlpha[d[i + 3]] || new Set()).add([d[i], d[i + 1], d[i + 2]].join()); }
    out['one colour of text: opaque colours'] = [...colours].join(' '); out.byAlpha = Object.fromEntries(Object.entries(byAlpha).map(([k, v]) => [k, [...v]])); }
  { const c = mk(256, 40), x = c.getContext('2d'), g = x.createLinearGradient(0, 0, 256, 0); g.addColorStop(0, '#000'); g.addColorStop(1, '#fff'); x.fillStyle = g; x.fillRect(0, 0, 256, 40); x.fillStyle = '#c00'; x.font = '9px Arial'; x.fillText('small', 4, 36);
    const d = x.getImageData(0, 0, 256, 20).data; let back = 0; for (let y = 0; y < 20; y++) for (let i = 1; i < 256; i++) if (d[(y * 256 + i) * 4] < d[(y * 256 + i - 1) * 4]) back++; out['a gradient that goes backwards'] = back; }

  // ---- 3. every way of reading gives the same --------------------------------------------------------------------------------------------------------------
  const sides = {};
  for (const [name, draw, settings] of [['opaque', scene, {}], ['transparent', glass, {}], ['no alpha', scene, { alpha: false }], ['wide colours', scene, { colorSpace: 'display-p3' }], ['read often', glass, { willReadFrequently: true }], ['16-bit numbers', glass, { colorType: 'float16' }]]) {
    const c = mk(240, 60), x = c.getContext('2d', settings); draw(x);
    const space = settings.colorSpace || 'srgb', whole = x.getImageData(0, 0, 240, 60).data, at = (px, py) => whole.subarray((py * 240 + px) * 4, (py * 240 + px) * 4 + 4), r = {};
    r.twice = same(whole, x.getImageData(0, 0, 240, 60).data);
    let parts = 0;
    for (const [bx, by, bw, bh] of [[0, 0, 7, 5], [30, 20, 9, 9], [90, 10, 80, 30], [239, 59, 1, 1], [200, 50, -40, -20], [-5, -5, 30, 30], [220, 40, 60, 60]]) {
      const b = x.getImageData(bx, by, bw, bh), X = Math.min(bx, bx + bw), Y = Math.min(by, by + bh);
      for (let py = 0; py < b.height; py++) for (let px = 0; px < b.width; px++) { const cx = X + px, cy = Y + py; if (cx < 0 || cy < 0 || cx >= 240 || cy >= 60) continue; parts += same(b.data.subarray((py * b.width + px) * 4, (py * b.width + px) * 4 + 4), at(cx, cy)); } }
    r.parts = parts;
    let single = 0; for (let i = 0; i < 700; i++) { const px = (i * 37) % 240, py = (i * 11) % 60; single += same(x.getImageData(px, py, 1, 1).data, at(px, py)); } r.single = single;
    const url = mk(240, 60).getContext('2d', { colorSpace: space }); url.drawImage(await decode(c.toDataURL()), 0, 0); r.toDataURL = same(url.getImageData(0, 0, 240, 60).data, whole);
    const png = mk(240, 60).getContext('2d', { colorSpace: space }); png.drawImage(await createImageBitmap(await new Promise(ok => c.toBlob(ok))), 0, 0); r.toBlob = same(png.getImageData(0, 0, 240, 60).data, whole);
    let last = x.getImageData(0, 0, 240, 60); for (let i = 0; i < 12; i++) { x.putImageData(last, 0, 0); last = x.getImageData(0, 0, 240, 60); } r.writtenBack = same(last.data, whole);
    try { const f = x.getImageData(0, 0, 240, 60, { pixelFormat: 'rgba-float16' }).data; r.numbers = f instanceof Uint8ClampedArray ? 'not supported' : (() => { let n = 0; for (let i = 0; i < f.length; i++) if (Math.abs(f[i] * 255 - whole[i]) > 0.55) n++; return n; })(); } catch (e) { r.numbers = 'not supported'; }
    sides[name] = r; if (name === 'transparent') out.glass = Array.from(whole); if (name === 'opaque') out.scene = Array.from(whole);
  }
  out.sides = sides;
  // ---- 4. an argument is asked for its number once ---------------------------------------------------------------------------------------------------------------
  { const c = mk(50, 50), x = c.getContext('2d'); text(x); let asked = 0; const n = v => ({ valueOf() { asked++; return v; } }); x.getImageData(n(0), n(0), n(10), n(10)); out['asked for a number'] = asked; }
  out.report = window.__report || [];
  return out; }"""

WEBGL = r"""() => {
  const out = {}, same = (a, b) => { let n = 0; for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) n++; return n; };
  const draw = (type, w = 200, h = 120) => { const c = document.createElement('canvas'); c.width = w; c.height = h; const g = c.getContext(type, { preserveDrawingBuffer: true }), p = g.createProgram();
    for (const [t, s] of [[g.VERTEX_SHADER, 'attribute vec2 a; varying vec2 v; void main(){ v = a * 0.5 + 0.5; gl_Position = vec4(a, 0.0, 1.0); }'], [g.FRAGMENT_SHADER, 'precision mediump float; varying vec2 v; void main(){ gl_FragColor = vec4(v, 0.5, 1.0); }']]) { const k = g.createShader(t); g.shaderSource(k, s); g.compileShader(k); g.attachShader(p, k); }
    g.linkProgram(p); g.useProgram(p); g.bindBuffer(g.ARRAY_BUFFER, g.createBuffer()); g.bufferData(g.ARRAY_BUFFER, new Float32Array([-0.9, -0.8, 0.95, -0.6, 0.1, 0.9]), g.STATIC_DRAW); g.enableVertexAttribArray(0); g.vertexAttribPointer(0, 2, g.FLOAT, false, 0, 0);
    const paint = () => { g.clearColor(0, 0, 0, 1); g.clear(g.COLOR_BUFFER_BIT); g.drawArrays(g.TRIANGLES, 0, 3); }; paint(); return [c, g, paint]; };
  for (const type of ['webgl', 'webgl2']) {
    const [c, g, paint] = draw(type), W = 200, H = 120, r = {}, whole = new Uint8Array(W * H * 4); g.readPixels(0, 0, W, H, g.RGBA, g.UNSIGNED_BYTE, whole);
    const flat = document.createElement('canvas'); flat.width = W; flat.height = H; const x = flat.getContext('2d'); x.drawImage(c, 0, 0); const copy = x.getImageData(0, 0, W, H).data; let differ = 0;
    for (let y = 0; y < H; y++) differ += same(copy.subarray(y * W * 4, (y + 1) * W * 4), whole.subarray((H - 1 - y) * W * 4, (H - y) * W * 4)); r['a copy on a 2D canvas'] = differ;
    const again = new Uint8Array(whole.length); g.readPixels(0, 0, W, H, g.RGBA, g.UNSIGNED_BYTE, again); r.twice = same(whole, again);
    const part = new Uint8Array(70 * 50 * 4); g.readPixels(60, 30, 70, 50, g.RGBA, g.UNSIGNED_BYTE, part); let parts = 0; for (let y = 0; y < 50; y++) parts += same(part.subarray(y * 280, (y + 1) * 280), whole.subarray(((30 + y) * W + 60) * 4, ((30 + y) * W + 130) * 4)); r['a part'] = parts;
    r.pixels = Array.from(whole);
    // a buffer of the program's own (object picking, calculations), and a handful of pixels: numbers, not a picture
    const f = g.createFramebuffer(), t = g.createTexture(); g.bindTexture(g.TEXTURE_2D, t); g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, W, H, 0, g.RGBA, g.UNSIGNED_BYTE, null); g.bindFramebuffer(g.FRAMEBUFFER, f); g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0, g.TEXTURE_2D, t, 0); paint();
    const own = new Uint8Array(W * H * 4); g.readPixels(0, 0, W, H, g.RGBA, g.UNSIGNED_BYTE, own); r.ownBuffer = Array.from(own); g.bindFramebuffer(g.FRAMEBUFFER, null);
    const few = new Uint8Array(5 * 5 * 4); g.readPixels(98, 58, 5, 5, g.RGBA, g.UNSIGNED_BYTE, few); r.few = Array.from(few);
    r.error = g.getError(); r.url = c.toDataURL();
    const ext = g.getExtension('WEBGL_debug_renderer_info'); r.names = ['37446', 37446, 37446.7, { valueOf: () => 37446 }].map(k => g.getParameter(k)); r.plainName = g.getParameter(g.RENDERER);
    out[type] = r;
  }
  out.report = window.__report || [];
  return out; }"""


# A canvas on a graphics card.  It keeps colours multiplied by their transparency, and somebody has to divide them again for a page.  In Chrome 158 on Windows that is the
# processor for a block of less than 64 x 64 pixels and for a canvas that a page has read twice (it moves to the processor's memory then), and the card for the rest.  A
# Radeon cuts the result to a 16-bit number before it rounds, so 127.6 is 127 there and 128 for the processor.  (Found with a profile check on a real one: the first
# read of a text differed from the second in 63 bytes.)  Here the page is told what such a card says for the first CARD reads.
CARD = r"""(() => {
  const reads = new WeakMap(), there = new WeakSet(), limit = %s;
  const cut = v => { if (!v) return 0; const u = 2 ** (Math.floor(Math.log2(v)) - 10); return Math.floor(v / u) * u; };
  for (const name of ['CanvasRenderingContext2D', 'OffscreenCanvasRenderingContext2D']) {
    const P = self[name].prototype, read = P.getImageData, draw = P.drawImage;
    const onCard = x => (reads.get(x) || 0) < limit && (there.has(x) || !x.getContextAttributes().willReadFrequently);
    P.drawImage = function drawImage(source, ...where) {                                     // a canvas on which one from the card is drawn moves to the card as well
      const from = source instanceof HTMLCanvasElement && source.getContext('2d');
      if (from && name[0] === 'C' && onCard(from)) there.add(this);
      return draw.call(this, source, ...where);
    };
    P.getImageData = function getImageData(...args) {
      const answer = read.apply(this, args), card = onCard(this), d = answer.data; if (!there.has(this)) reads.set(this, (reads.get(this) || 0) + 1);
      if (!card || answer.width * answer.height < 4096 || this.getContextAttributes().colorType === 'float16' || !(d instanceof Uint8ClampedArray)) return answer;
      for (let i = 0; i < d.length; i += 4) {
        const a = d[i + 3];
        if (a && a < 255) for (let c = i; c < i + 3; c++) d[c] = Math.floor(cut(((d[c] * a + 127) / 255 | 0) / a) * 255 + 0.5);
      }
      return answer;
    };
  }
})()"""


class Exactness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with need_browser()() as pw:
            browser = launch(pw)
            try:
                cls.plain = page_of(browser).evaluate(PAGE, '')
                cls.mine = {s: page_of(browser, profile(s)).evaluate(PAGE, worker_script(s)) for s in ('rules-A', 'rules-B')}
                cls.plain_gl = page_of(browser).evaluate(WEBGL)
                cls.gl = {s: page_of(browser, profile(s)).evaluate(WEBGL) for s in ('rules-A', 'rules-B')}
            finally:
                browser.close()

    def test_the_script_ran_without_an_error_of_its_own(self):
        for r in (*self.mine.values(), *self.gl.values()):
            self.assertEqual(r['report'], [])

    def test_what_a_page_knows_stays_exact(self):
        exact = [k for k, v in self.plain.items() if isinstance(v, (int, str))]
        self.assertGreater(len(exact), 14)
        for name in exact:
            for seed, r in self.mine.items():
                self.assertEqual(r[name], self.plain[name], '%s (%s)' % (name, seed))
        for name in ('known pixels, page', 'known pixels, offscreen', 'random pixels', 'pixels the page wrote', 'a picture as img', 'a picture as ImageBitmap', 'a tile sent to a worker',
                     'even area beside the text', 'a gradient that goes backwards'):
            self.assertEqual(self.plain[name], 0, name + ' (untouched browser)')
        self.assertEqual(self.plain['crisp lines: colours'], 2)
        self.assertEqual(self.plain['one colour of text: opaque colours'], '0,102,153')
        self.assertEqual(self.plain['asked for a number'], 4)

    def test_every_way_of_reading_agrees(self):
        for seed, r in self.mine.items():
            for canvas, ways in r['sides'].items():
                for way, differ in ways.items():
                    plain = self.plain['sides'][canvas][way]
                    if canvas == '16-bit numbers' and way in ('toDataURL', 'toBlob'):          # read back on a canvas of 8 bits, which rounds once more
                        self.assertLess(abs(differ - plain), 120, '%s canvas, %s (%s): %s, untouched %s' % (canvas, way, seed, differ, plain))
                        continue
                    if 'not supported' in (differ, plain):
                        self.assertEqual(differ, plain)
                    else:                           # 0 for both, unless this browser draws with a real graphics card (see CARD)
                        self.assertLessEqual(differ, plain, '%s canvas, %s (%s): more than in the untouched browser' % (canvas, way, seed))

    def test_the_noise_is_there_small_and_different(self):
        for picture in ('scene', 'glass', 'workerText'):
            p, a, b = (r[picture] for r in (self.plain, self.mine['rules-A'], self.mine['rules-B']))
            for d in (a, b):
                changed = [i for i in range(0, len(p), 4) if p[i:i + 4] != d[i:i + 4]]
                self.assertGreater(len(changed), 15, picture)
                for i in changed:
                    if p[i + 3] == 255:
                        self.assertEqual(d[i + 3], 255)
                        self.assertTrue(all(abs(p[i + c] - d[i + c]) <= 1 for c in range(3)))
                    else:
                        self.assertEqual(abs(p[i + 3] - d[i + 3]), 1)
                        self.assertTrue(0 < d[i + 3] < 255)
            self.assertNotEqual(a, b, picture)

    def test_a_word_of_one_colour_has_one_colour_for_every_transparency(self):
        """A stored colour is rounded by its transparency, always the same way.  Whatever transparency the noise picks, the colour has to be the one this browser gives with it."""
        levels = 0
        for r in self.mine.values():
            for alpha, colours in r['byAlpha'].items():
                self.assertEqual(len(colours), 1, 'transparency %s: %s' % (alpha, colours))
                if alpha in self.plain['byAlpha']:
                    levels += 1
                    self.assertEqual(colours, self.plain['byAlpha'][alpha], 'transparency ' + alpha)
        self.assertGreater(levels, 200)

    def test_webgl(self):
        for seed, r in self.gl.items():
            for type_ in ('webgl', 'webgl2'):
                mine, plain = r[type_], self.plain_gl[type_]
                for way in ('a copy on a 2D canvas', 'twice', 'a part'):
                    self.assertEqual((mine[way], plain[way]), (0, 0), '%s %s (%s)' % (type_, way, seed))
                self.assertEqual(mine['ownBuffer'], plain['ownBuffer'], type_ + ': numbers from a buffer of its own changed')
                self.assertEqual(mine['few'], plain['few'], type_ + ': a handful of pixels changed')
                self.assertEqual((mine['error'], plain['error']), (0, 0))
                self.assertNotEqual(mine['url'], plain['url'])
                changed = [i for i in range(len(plain['pixels'])) if plain['pixels'][i] != mine['pixels'][i]]
                self.assertGreater(len(changed), 100)
                self.assertTrue(all(abs(plain['pixels'][i] - mine['pixels'][i]) == 1 for i in changed))
                self.assertEqual(set(mine['names']), {'ANGLE (NVIDIA, NVIDIA GeForce RTX 4060 Ti (0x00002803) Direct3D11 vs_5_0 ps_5_0, D3D11)'}, 'the real card shows')
                self.assertEqual(mine['plainName'], plain['plainName'])
        self.assertNotEqual(self.gl['rules-A']['webgl']['url'], self.gl['rules-B']['webgl']['url'])


class OnAGraphicsCard(unittest.TestCase):
    """The checks of a canvas read from every side once more, with a card that divides its own way (CARD)."""

    @classmethod
    def setUpClass(cls):
        with need_browser()() as pw:
            browser = launch(pw)
            try:
                cls.seen = {limit: {seed: page_of(browser, seed and profile(seed), before=CARD % limit).evaluate(PAGE, worker_script(seed or 'x'))
                                    for seed in (None, 'rules-A', 'rules-B', 'rules-C')} for limit in ('1', 'Infinity')}
            finally:
                browser.close()

    def test_the_card_shows(self):
        """In the untouched browser reads by the card and reads by the processor differ, and reads by the same one do not."""
        moved, stays = (self.seen[limit][None]['sides']['transparent'] for limit in ('1', 'Infinity'))
        for way in ('twice', 'parts', 'single', 'writtenBack'):
            self.assertGreater(moved[way], 0, way)
        self.assertGreater(stays['parts'], 0)
        self.assertEqual((stays['twice'], stays['toDataURL'], stays['toBlob']), (0, 0, 0))

    def test_a_profile_adds_no_difference(self):
        for limit, seen in self.seen.items():
            plain = seen[None]['sides']
            for seed in ('rules-A', 'rules-B', 'rules-C'):
                self.assertEqual(seen[seed]['report'], [])
                for canvas, ways in seen[seed]['sides'].items():
                    for way, differ in ways.items():
                        if differ != 'not supported' and canvas != '16-bit numbers':
                            self.assertLessEqual(differ, plain[canvas][way], '%s canvas, %s (%s, %s reads by the card)' % (canvas, way, seed, limit))


BUFFERS = r"""() => {
  // a picture with slow and quick ramps, read by the processor (into an array) and by the graphics card (into a PIXEL_PACK_BUFFER)
  const out = { bound: true }, c = document.createElement('canvas'); c.width = 64; c.height = 48;
  const gl = c.getContext('webgl2', { preserveDrawingBuffer: true }), P = gl.PIXEL_PACK_BUFFER, shader = (t, s) => { const x = gl.createShader(t); gl.shaderSource(x, s); gl.compileShader(x); return x; }, p = gl.createProgram();
  gl.attachShader(p, shader(gl.VERTEX_SHADER, 'attribute vec2 a; varying vec2 v; void main() { v = a; gl_Position = vec4(a, 0., 1.); }'));
  gl.attachShader(p, shader(gl.FRAGMENT_SHADER, 'precision highp float; varying vec2 v; void main() { gl_FragColor = vec4(sin(v.x * 3.1) * .5 + .5, v.y * .5 + .5, cos(v.x * v.y * 7.) * .5 + .5, 1.); }'));
  gl.linkProgram(p); gl.useProgram(p); gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0); gl.drawArrays(gl.TRIANGLES, 0, 3);
  const array = (x, y, w, h) => { const d = new Uint8Array(w * h * 4).fill(7); gl.readPixels(x, y, w, h, gl.RGBA, gl.UNSIGNED_BYTE, d); return d; };
  const buffer = (x, y, w, h, at) => {
    const b = gl.createBuffer(), all = new Uint8Array(at + w * h * 4 + 8), d = new Uint8Array(all.length); gl.bindBuffer(P, b); gl.bufferData(P, all.fill(7), gl.STREAM_READ);
    gl.readPixels(x, y, w, h, gl.RGBA, gl.UNSIGNED_BYTE, at); if (gl.getParameter(gl.PIXEL_PACK_BUFFER_BINDING) !== b) out.bound = false;
    gl.getBufferSubData(P, 0, d); gl.bindBuffer(P, null);
    out.around = (out.around || 0) + d.subarray(0, at).filter(v => v !== 7).length + d.subarray(at + w * h * 4).filter(v => v !== 7).length; return d.subarray(at, at + w * h * 4); };
  const differ = (a, b) => { let n = 0; for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) n++; return n; };
  out.ways = [[0, 0, 64, 48, 0], [5, 7, 31, 20, 12], [-4, -4, 80, 60, 4]].map(r => differ(array(...r), buffer(...r)));
  out.picture = Array.from(array(0, 0, 64, 48));
  // a buffer of the page's own to draw into: numbers, which stay exact
  const f = gl.createFramebuffer(), t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 64, 48, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
  gl.bindFramebuffer(gl.FRAMEBUFFER, f); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0); gl.drawArrays(gl.TRIANGLES, 0, 3); out.own = Array.from(buffer(0, 0, 64, 48, 0)); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  // what the browser refuses stays refused, with one error each
  out.errors = [gl.getError()]; gl.bindBuffer(P, gl.createBuffer()); gl.bufferData(P, 100, gl.STREAM_READ); gl.readPixels(0, 0, 64, 48, gl.RGBA, gl.UNSIGNED_BYTE, 0); out.errors.push(gl.getError(), gl.getError()); gl.bindBuffer(P, null);
  gl.readPixels(0, 0, 64, 48, gl.RGBA, gl.UNSIGNED_BYTE, 0); out.errors.push(gl.getError(), gl.getError());
  out.report = window.__report || []; return out;
}"""


class PixelBuffers(unittest.TestCase):
    """WebGL 2 can read a picture into a buffer of the graphics card, which a page looks at later (added in round 6: it showed this PC's own picture there)."""

    @classmethod
    def setUpClass(cls):
        with need_browser()() as pw:
            browser = launch(pw)
            try:
                cls.seen = {seed: page_of(browser, seed and profile(seed)).evaluate(BUFFERS) for seed in (None, 'rules-A', 'rules-B')}
            finally:
                browser.close()

    def test_both_ways_show_the_same_picture(self):
        for seed, seen in self.seen.items():
            self.assertEqual((seen['ways'], seen['around'], seen['bound'], seen['report']), ([0, 0, 0], 0, True, []), seed)
        self.assertEqual(len({str(s['picture']) for s in self.seen.values()}), 3, 'untouched, and one for each profile')

    def test_numbers_and_errors_stay_as_they_are(self):
        for seen in self.seen.values():
            self.assertEqual(seen['own'], self.seen[None]['own'])
            self.assertEqual(seen['errors'], [0, 1282, 0, 1282, 0])


if __name__ == '__main__':
    unittest.main()

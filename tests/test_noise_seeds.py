"""Canvas / audio noise seeds: every profile must get its own pattern, and the same profile must always get the same one.
The rules of the noise itself are in test_canvas_rules.py (real browser) and below (the function alone, run by Node).
Run: python -m unittest discover -s tests -v"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from tests.page_script import RENDERER, VENDOR, read, se

N = 3000


def seeds_for(n=N):
    return [se.compute_profile_fingerprint_seeds('prof-%d' % (1796000000000 + i * 7919)) for i in range(n)]


class SeedTests(unittest.TestCase):
    def test_same_profile_same_seeds(self):
        self.assertEqual(se.compute_profile_fingerprint_seeds('prof-123'), se.compute_profile_fingerprint_seeds('prof-123'))

    def test_ranges(self):
        for s in seeds_for(500):
            self.assertIn(s['canvasStride'], (1, 2, 3))
            self.assertTrue(0 <= s['canvasPhase'] < s['canvasStride'])
            self.assertTrue(0 <= s['canvasSalt'] < 2 ** 32)
            self.assertTrue(1e-8 <= s['audioNoise'] <= 1.1e-7)

    def test_seeds_are_wide(self):
        seeds = seeds_for()
        self.assertGreater(len({s['canvasSalt'] for s in seeds}), N * 0.999)
        self.assertGreater(len({s['audioNoise'] for s in seeds}), N * 0.99)

    def test_workers_get_the_same_numbers(self):
        s = se.compute_profile_fingerprint_seeds('prof-42')
        self.assertEqual(se._canvas_seed_dict('prof-42'), {'stride': s['canvasStride'], 'salt': s['canvasSalt'], 'phase': s['canvasPhase']})


class OneSourceForPagesAndWorkers(unittest.TestCase):
    """The worker script is put together from the page script's own lines, so the two cannot drift apart."""

    def test_the_worker_script_contains_the_shared_lines(self):
        js = read('ghostcore_extension', 'inject.js')
        self.assertEqual(js.count('// >>> shared with workers'), 1)
        self.assertEqual(js.count('\n  // <<< shared with workers'), 1)
        shim = se.build_worker_shim(16, VENDOR, RENDERER, 'Win32', extra={'hardwareConcurrency': 8}, canvas=se._canvas_seed_dict('prof-w'))
        lines = [l.strip() for l in shim.split('\n')]
        for line in se.shared_script().split('\n'):
            if not line.endswith('// without DevTools'):
                self.assertIn(line.strip(), lines)
        self.assertNotIn('function coverGraphics', read('stealth_engine.py'), 'a second copy')
        for name in ('coverGraphics', 'function alter(', 'function ramp('):
            self.assertIn(name, shim)
        self.assertIsNone(re.search(r'__[A-Z_]+__', shim), 'a placeholder was not filled in')

    def test_a_value_that_looks_like_a_placeholder_stays_text(self):
        shim = se.build_worker_shim(16, VENDOR, 'ANGLE (__SHARED__ __TOKEN__)', 'Win32', canvas=se._canvas_seed_dict('x'))
        self.assertIn('"renderer": "ANGLE (__SHARED__ __TOKEN__)"', shim)

    @unittest.skipUnless(shutil.which('node'), 'node is not installed')
    def test_both_scripts_are_valid_javascript_and_plain_ascii(self):
        """one character outside ASCII would double the memory the script takes in every tab"""
        for text in (se.build_worker_shim(16, VENDOR, RENDERER, 'Win32', canvas=se._canvas_seed_dict('x'), rtc_off=True), se.page_script(), se.page_script(with_devtools=False)):
            run = subprocess.run(['node', '--check', '-'], input=text, capture_output=True, text=True, encoding='utf-8', timeout=60)
            self.assertEqual(run.returncode, 0, run.stderr[:500])
            self.assertTrue(text.isascii())

    def test_every_worker_script_has_a_name_of_its_own_in_error_stacks(self):
        a, b = (se.build_worker_shim(16, VENDOR, RENDERER, 'Win32') for _ in range(2))
        name = [re.search(r'//# sourceURL=(gc[0-9a-f]{10})\n$', s).group(1) for s in (a, b)]
        self.assertNotEqual(*name)
        self.assertIn("const OWN = '%s'" % name[0], a)


class FunctionsPrintAsNative(unittest.TestCase):
    """V8 prints "function name() { [native code] }" by itself when a function's bracket is more than 65535 characters away from its name (inject.js, METHOD)."""

    def test_every_replaced_function_has_a_literal_of_its_own_name(self):
        js = read('ghostcore_extension', 'inject.js')
        methods = re.findall(r'^    (\w+): f => \(\{ (\w+)/\*far\*/\(\.\.\.args\) \{ return f\(this, args\); \} \}\)\.(\w+),?(?: +// (?:without DevTools|for voices))?$', js, re.M)
        getters = re.findall(r"^    (\w+): f => getterIn\(\{ get (\w+)/\*far\*/\(\) \{ return f\(this\); \} \}, '(\w+)'\),?(?: +// (?:without DevTools|for voices))?$", js, re.M)
        self.assertEqual(len(methods) + len(getters), len(re.findall(r'\w/\*far\*/\(', js)))
        for name, literal, taken in methods + getters:
            self.assertEqual((name, name), (literal, taken))
        for call, known in ((r"hook\([^,()]+(?:\([^()]*\))?[^,()]*, '(\w+)'", methods), (r"(?:fixedGetter|hookGetter)\([^,()]+, '(\w+)'", getters)):
            for name in re.findall(call, js):
                self.assertIn(name, [k[0] for k in known], 'replaced without a literal: ' + name)

    def test_the_distance_is_there_in_what_a_profile_gets(self):
        self.assertGreaterEqual(len(se.FAR), 65536)
        with tempfile.TemporaryDirectory() as d:
            ext = se.prepare_profile_extension('p1', d, VENDOR, RENDERER, 8, 16, cdp_workers=True)
            with open(os.path.join(ext, 'inject.js'), encoding='utf-8') as f:
                written = f.read()
        self.assertEqual(written, se.page_script())
        for text in (written, se.page_script(with_devtools=False)):
            self.assertNotIn('/*far*/', text)
            self.assertIn('getImageData' + se.FAR + '(...args)', text)
            self.assertIn('get deviceMemory' + se.FAR + '()', text)

    def test_devtools_sends_workers_a_short_text_that_makes_the_distance_itself(self):
        """a service worker already runs while it waits for its values"""
        shim = se.build_worker_shim(8, VENDOR, RENDERER, 'Win32', canvas=se._canvas_seed_dict('x'))
        sent = se.build_cdp_settings('ua', 1920, 1080, VENDOR, RENDERER, 8, 16, fingerprint_seed='x')['worker_shim']
        self.assertLess(len(sent), 40000)
        self.assertTrue(sent.startswith('(0, eval)("') and sent.endswith(".split('/*far*/').join(' '.repeat(%d)))" % len(se.FAR)), sent[:40] + sent[-60:])
        self.assertIn('getImageData/*far*/(...args)', shim)
        self.assertEqual(se.evaluated_worker_shim('a"/*far*/b'), '(0, eval)("a\\"/*far*/b".split(\'/*far*/\').join(\' \'.repeat(65536)))')

    def test_what_stands_in_for_devtools_is_left_out_while_it_is_on(self):
        self.assertIn('get userAgent' + se.FAR, se.page_script(with_devtools=False))
        self.assertNotIn('get userAgent' + se.FAR, se.page_script())
        worker = se.build_worker_shim(8, VENDOR, RENDERER, 'Win32', extra={'hardwareConcurrency': 8})
        self.assertNotIn('get userAgent/*far*/', worker)
        self.assertIn('get userAgent/*far*/', se.build_worker_shim(8, VENDOR, RENDERER, 'Win32', extra={'userAgent': 'x'}))

    def test_nothing_patches_to_string_any_more(self):
        for text in (read('ghostcore_extension', 'inject.js').split('// Not done any more')[0], read('stealth_engine.py')):
            self.assertNotIn("'toString', ", text)
            self.assertNotIn('new Proxy(', text)


def noise_js():
    """The page script's noise function as makeNoise({stride, salt, phase}) -> alter."""
    js = read('ghostcore_extension', 'inject.js')
    body = js[js.index('    // Is v on a ramp from a to b?'):js.index('    // How far a canvas or a picture depends on the machine')]
    line = re.search(r'^    const STRIDE = .*$', js, re.M).group(0)
    return 'const RIM = %s;\nfunction makeNoise(N) {\n  const imul = Math.imul;\n%s\n%s\n  return alter;\n}\n' % (re.search(r'const RIM = (\d+)', js).group(1), line, body)


def run_node(js, stdin='', timeout=120):
    """(from a file: Windows takes command lines of up to 32,766 characters only, and the page script grows)"""
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, 'test.js')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(js)
        out = subprocess.run(['node', path], input=stdin, capture_output=True, text=True, encoding='utf-8', timeout=timeout)
    if out.returncode != 0:
        raise AssertionError(out.stderr[:800])
    return json.loads(out.stdout)


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class NoiseFunctionTests(unittest.TestCase):
    """alter(bytes, w, h, x0, y0, rim, flip, soft, slow): the pixels of a block that lies at (x0, y0) of a canvas."""

    PICTURES = r"""
        // a soft-edged disc on white, four rings on nothing, a crisp chess board, crisp lines, an even area, a slow gradient
        const W = 64, H = 48, make = f => { const d = new Uint8ClampedArray(W * H * 4); for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) d.set(f(x, y), (y * W + x) * 4); return d; };
        const soft = (x, y) => Math.max(0, Math.min(1, 15.5 - Math.hypot(x - 31.3, y - 23.6)));
        const mix = (a, b, t) => Math.round(a + (b - a) * t);
        const pics = {
          disc: make((x, y) => { const t = soft(x, y); return [mix(255, 20, t), mix(255, 90, t), mix(255, 160, t), 255]; }),
          glass: make((x, y) => [20, 90, 160, Math.round(255 * Math.max(...[5, 10, 15, 20].map(r => Math.max(0, Math.min(1, 1.6 - Math.abs(r - Math.hypot(x - 31.3, y - 23.6)))))))]),
          chess: make((x, y) => ((x >> 3) + (y >> 3)) % 2 ? [0, 102, 153, 255] : [255, 102, 0, 255]),
          lines: make((x, y) => x % 5 === 0 || y % 7 === 0 ? [0, 0, 0, 255] : [255, 255, 255, 255]),
          even: make(() => [255, 102, 0, 255]),
          slow: make((x, y) => [mix(255, 0, x / 640), mix(0, 255, y / 480), 77, 255]),
        };
        // [changed pixels, largest change]; the colour of a half-transparent pixel counts as a canvas keeps it, multiplied by the transparency
        const kept = (d, i, k) => k === 3 ? d[i + 3] : Math.round(d[i + k] * d[i + 3] / 255);
        const count = (a, b) => { let n = 0, most = 0; for (let i = 0; i < a.length; i += 4) { let c = 0; for (let k = 0; k < 4; k++) { if (a[i + k] !== b[i + k]) c = 1; most = Math.max(most, Math.abs(kept(a, i, k) - kept(b, i, k))); } n += c; } return [n, most]; };
        const go = (alter, pic, slow = false) => { const d = pic.slice(); alter(d, W, H, 0, 0, 0, 0, 1, slow); return d; };
    """

    def test_only_soft_edges_change_and_by_one_step_at_most(self):
        seeds = [se._canvas_seed_dict(s) for s in ('a', 'b', 'c', 'prof-1', 'prof-2')]
        rows = run_node(noise_js() + self.PICTURES + "const out = %s.map(N => { const alter = makeNoise(N); const r = {}; for (const k in pics) { r[k] = count(pics[k], go(alter, pics[k])); } r.slowInWebgl = count(pics.slow, go(alter, pics.slow, true)); return r; }); console.log(JSON.stringify(out));" % json.dumps(seeds))
        for r in rows:
            for even in ('chess', 'lines', 'even', 'slow'):
                self.assertEqual(r[even], [0, 0], even)
            for edge in ('disc', 'glass', 'slowInWebgl'):
                self.assertGreater(r[edge][0], 5, edge)
                self.assertEqual(r[edge][1], 1, edge)

    def test_the_answer_does_not_depend_on_the_block_or_on_how_often(self):
        res = run_node(noise_js() + self.PICTURES + """
        const alter = makeNoise(%s), out = {};
        for (const k of ['disc', 'glass']) {
          const whole = go(alter, pics[k]);
          const again = whole.slice(); alter(again, W, H, 0, 0, 0, 0, 1, false);
          let differ = 0, reads = 0;
          for (const [bx, by, bw, bh] of [[0, 0, 5, 5], [20, 9, 30, 11], [31, 23, 1, 1], [16, 24, 1, 1], [40, 30, 24, 18], [-3, -2, 20, 20], [60, 44, 9, 9]]) {
            // the block with a rim on every side, as noisyBlock reads it; outside the canvas there is nothing
            const Z = RIM, wide = bw + 2 * Z, high = bh + 2 * Z, d = new Uint8ClampedArray(wide * high * 4);
            for (let y = 0; y < high; y++) for (let x = 0; x < wide; x++) { const cx = bx - Z + x, cy = by - Z + y; if (cx >= 0 && cy >= 0 && cx < W && cy < H) d.set(pics[k].subarray((cy * W + cx) * 4, (cy * W + cx) * 4 + 4), (y * wide + x) * 4); }
            alter(d, wide, high, bx - Z, by - Z, Z, 0, 1, false);
            for (let y = 0; y < bh; y++) for (let x = 0; x < bw; x++) { const cx = bx + x, cy = by + y; if (cx < 0 || cy < 0 || cx >= W || cy >= H) continue; reads++; for (let c = 0; c < 4; c++) if (d[((y + Z) * wide + x + Z) * 4 + c] !== whole[(cy * W + cx) * 4 + c]) { differ++; break; } }
          }
          out[k] = { again: count(whole, again)[0], differ, reads };
        }
        console.log(JSON.stringify(out));""" % json.dumps(se._canvas_seed_dict('prof-7')))
        for k, r in res.items():
            self.assertGreater(r['reads'], 800)
            self.assertEqual((r['again'], r['differ']), (0, 0), k)

    def test_half_transparent_colours_follow_the_renderers_own_rounding(self):
        """Chrome's own renderer and a graphics card round differently; in both, a shape of one colour has exactly one colour for every transparency."""
        res = run_node(noise_js() + self.PICTURES + """
        const cut = v => { if (!v) return 0; const u = 2 ** (Math.floor(Math.log2(v)) - 10); return Math.floor(v / u) * u; };                    // a 16-bit number, cut
        const ways = { card: (c, a) => Math.floor(c * a / 255 + 0.5), radeon: (c, a) => Math.floor(cut(c * a / 65025) * 255 + 0.5), chrome: (c, a) => c * (a + 1) >> 8 }, out = [];
        for (const way in ways) for (const col of [[0, 102, 153], [200, 30, 90], [17, 130, 201], [255, 170, 3]]) for (const strong of [1, 0.6, 0.2]) for (const N of %s) {
          const read = a => a === 255 ? col : col.map(c => Math.min(255, Math.round(ways[way](c, a) * 255 / a))), rings = (x, y) => pics.glass[(y * W + x) * 4 + 3];
          const pic = make((x, y) => { const a = Math.round(rings(x, y) * strong); return a ? [...read(a), a] : [0, 0, 0, 0]; }), d = go(makeNoise(N), pic); let changed = 0, odd = 0;
          for (let i = 0; i < d.length; i += 4) { if (d[i + 3] !== pic[i + 3]) { changed++; if (read(d[i + 3]).some((v, c) => v !== d[i + c])) odd++; } else if (d[i] !== pic[i] || d[i + 1] !== pic[i + 1] || d[i + 2] !== pic[i + 2]) odd++; }
          out.push([way, changed, odd]); }
        console.log(JSON.stringify(out));""" % json.dumps([se._canvas_seed_dict('round-%d' % i) for i in range(12)]))
        for way in ('card', 'radeon', 'chrome'):
            changed, odd = (sum(r[k] for r in res if r[0] == way) for k in (1, 2))
            self.assertGreater(changed, 2000, way)
            self.assertLess(odd / changed, 0.001, way)

    def test_it_makes_no_difference_who_divides(self):
        """A canvas keeps colours multiplied by their transparency.  Processor and graphics card divide them again in ways of their own (inject.js, WHO DIVIDES), and a page that
        reads twice, or decodes toDataURL and reads that, sees both.  Whoever divides: the same pixels change, to the same values, also after a picture was written back."""
        res = run_node(noise_js() + r"""
        let s = 7; const rnd = n => { s = Math.imul(s ^ s >>> 15, 0x2C1B3C6D); s = Math.imul(s ^ s >>> 12, 0x297A2D39); s ^= s >>> 15; return (s >>> 0) / 4294967296 * n; };
        const cut = v => { if (!v) return 0; const u = 2 ** (Math.floor(Math.log2(v)) - 10); return Math.floor(v / u) * u; }, near = (c, a) => (c * a + 127) / 255 | 0, even = q => { const n = Math.floor(q), f = q - n; return f === 0.5 ? n + (n & 1) : Math.round(q); };
        const divide = { processor: (k, a) => even(255 * k / a), radeon: (k, a) => Math.floor(cut(k / a) * 255 + 0.5), leansUp: (k, a) => Math.min(255, Math.floor(255 * k / a + 0.6)), leansDown: (k, a) => Math.max(0, Math.ceil(255 * k / a - 0.6)) };
        const read = (K, who) => { const d = new Uint8ClampedArray(K.length); for (let i = 0; i < K.length; i += 4) { const a = d[i + 3] = K[i + 3]; if (a) for (let c = i; c < i + 3; c++) d[c] = a === 255 ? K[c] : divide[who](K[c], a); } return d; };
        const write = d => { const K = new Uint8Array(d.length); for (let i = 0; i < d.length; i += 4) { const a = K[i + 3] = d[i + 3]; for (let c = i; c < i + 3; c++) K[c] = near(d[c], a); } return K; };
        const differ = (a, b) => { let n = 0; for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) n++; return n; }, out = { changed: 0, soft: 0, dividers: 0, decoded: 0, writtenBack: 0, plain: 0 };
        for (let t = 0; t < 400; t++) {
          const w = 40 + rnd(50) | 0, h = 30 + rnd(30) | 0, K = new Uint8Array(w * h * 4), N = { stride: 1 + (t % 3), salt: rnd(4294967296) | 0, phase: rnd(3) | 0 }, alter = makeNoise(N), noisy = d => { const e = d.slice(); alter(e, w, h, 0, 0, 0, 0, 1, false); return e; };
          for (let n = 0; n < 4; n++) {                                          // letters and shapes of some colours, some of them see-through, one over the other
            const colour = [rnd(256) | 0, rnd(256) | 0, rnd(256) | 0], strong = rnd(1) < 0.4 ? 0.1 + rnd(0.9) : 1, thick = 0.3 + rnd(4), cx = rnd(w), cy = rnd(h), r = 3 + rnd(25), line = rnd(1) < 0.5, dir = rnd(6.3);
            for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
              const far = (line ? Math.abs((x - cx) * Math.cos(dir) + (y - cy) * Math.sin(dir)) : Math.abs(Math.hypot(x - cx, y - cy) - r)) - thick / 2, a = Math.round(Math.max(0, Math.min(1, 0.5 - far)) * strong * 255), i = (y * w + x) * 4;
              if (!a) continue;
              K[i + 3] = Math.min(255, a + near(K[i + 3], 255 - a)); for (let c = 0; c < 3; c++) K[i + c] = Math.min(K[i + 3], near(colour[c], a) + near(K[i + c], 255 - a)); } }
          const plain = read(K, 'processor'), mine = noisy(plain), P = write(mine);
          for (let i = 0; i < K.length; i += 4) if (K[i + 3] && K[i + 3] < 255) { out.soft++; if (mine[i + 3] !== plain[i + 3]) out.changed++; }
          for (const who in divide) {
            const first = read(K, who), got = noisy(first);
            for (let i = 0; i < K.length; i += 4) if (first[i] !== got[i] || first[i + 1] !== got[i + 1] || first[i + 2] !== got[i + 2] || first[i + 3] !== got[i + 3] || mine[i + 3] !== plain[i + 3]) out.dividers += differ(got.subarray(i, i + 4), mine.subarray(i, i + 4));
            out.decoded += differ(read(P, who), got);                              // toDataURL, decoded, drawn on another canvas and read by this one
            out.plain += differ(read(K, who), plain);
          }
          let last = mine; for (let n = 0; n < 4; n++) last = noisy(read(write(last), 'processor')); out.writtenBack += differ(last, mine);
        }
        console.log(JSON.stringify(out));""")
        self.assertGreater(res['plain'], 1000, 'the dividers have to differ on the picture itself')
        self.assertGreater(res['changed'] / res['soft'], 0.04)
        self.assertEqual((res['dividers'], res['decoded'], res['writtenBack']), (0, 0, 0), res)

    def test_a_webgl_picture_read_from_the_bottom_gets_the_same_change(self):
        res = run_node(noise_js() + self.PICTURES + """
        const alter = makeNoise(%s), top = pics.disc.slice(), turn = d => { const r = new Uint8ClampedArray(d.length); for (let y = 0; y < H; y++) r.set(d.subarray(y * W * 4, (y + 1) * W * 4), (H - 1 - y) * W * 4); return r; };
        alter(top, W, H, 0, 0, 0, 0, 0, true);
        const bottom = turn(pics.disc); alter(bottom, W, H, 0, 0, 0, H, 0, true);
        console.log(JSON.stringify([count(top, turn(bottom))[0], count(top, pics.disc)[0]]));""" % json.dumps(se._canvas_seed_dict('prof-8')))
        self.assertEqual(res[0], 0)
        self.assertGreater(res[1], 10)

    def test_every_profile_gets_a_pattern_of_its_own(self):
        seeds = [se._canvas_seed_dict('prof-%d' % (1796000000000 + i * 7919)) for i in range(400)]
        res = run_node(noise_js() + self.PICTURES + "const own = go(() => {}, pics.disc).join(); const all = new Set(); let same = 0; for (const N of %s) { const t = go(makeNoise(N), pics.disc).join(); all.add(t); if (t === own) same++; } console.log(JSON.stringify([all.size, same]));" % json.dumps(seeds))
        self.assertEqual(res, [400, 0])

    def test_neighbours_two_steps_apart_never_change_places(self):
        """Noise that turned a clearly brighter pixel into the darker one would be visible in every soft edge."""
        res = run_node(noise_js() + self.PICTURES + """
        const d = go(makeNoise(%s), pics.disc), p = pics.disc; let wrong = 0, pairs = 0;
        for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) for (const [nx, ny] of [[x + 1, y], [x, y + 1]]) for (let c = 0; c < 3; c++) {
          if (nx >= W || ny >= H) continue;
          const i = (y * W + x) * 4 + c, n = (ny * W + nx) * 4 + c;
          if (Math.abs(p[i] - p[n]) < 2) continue;
          pairs++; if (Math.sign(p[i] - p[n]) !== Math.sign(d[i] - d[n])) wrong++; }
        console.log(JSON.stringify([wrong, pairs]));""" % json.dumps(se._canvas_seed_dict('prof-9')))
        self.assertEqual(res[0], 0)
        self.assertGreater(res[1], 400)


if __name__ == '__main__':
    unittest.main()

"""Three tells CreepJS found in the page script (2026-12-06), and the checks that keep them away.

CreepJS (open source, github.com/abrahamjuliot/creepjs) was run against the page script in a real Chromium with and without a
profile.  The untouched browser has 0 "lies"; the profile had 212 of them, from three causes:

  1. CROSS-REALM toString (206 of the 212).  CreepJS makes an empty iframe and takes the browser's pristine Function.prototype.toString
     from it, then prints every function it tests with that one.  The page script runs its own copy inside every frame, but a function
     it made in the PAGE is foreign to the copy in the fresh frame, whose toString printed the wrapper's real source
     ("getImageData(...args) { try { return Reflect.apply(fn, this, args); } ...") instead of "function getImageData() { [native code] }".
     Every patched function then failed "failed toString".  A Proxy around the wrapper hides the text but is itself caught by CreepJS's
     proxy tests on Function.prototype.toString (error type / stack / recursion), so the fix is to let each copy recognise the other
     copies' functions by their source text (all copies are the same script) and print them as native.
  2. PLUGINS ("invalid mimetype").  The stand-in Plugin objects had enumerable name / filename / description / length / methods, so
     Object.values(plugin) held strings, not MimeType objects.  The browser's own list (already Chrome's five PDF viewers) is now used as it
     is; the stand-ins exist only for an engine that reports none, and have the shape of the real objects.
  3. AUDIO ("sample noise detected").  (a) AudioBuffer.copyToChannel wrote the page's own samples and the next getChannelData then added
     noise to them; samples the page wrote itself now read back exactly.  (b) the noise landed on sample 0..99 of a rendered signal, which
     is exactly zero in the browser's own output; exact zeros now stay zeros.

The browser tests run when Playwright and a Chromium are available (GHOSTCORE_TEST_CHROMIUM); the source guards always run.
"""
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
    def test_every_exposed_function_goes_through_register(self):
        js = _read('ghostcore_extension', 'inject.js')
        self.assertEqual(js.count('nativeMap.set('), 1, 'only register() may write nativeMap: a function set directly is not known to the other realms')
        self.assertIn('const ownSources = new Set();', js)
        self.assertIn('ownSources.has(src)', js)

    def test_no_proxy_is_used_for_native_looking_functions(self):
        js = _read('ghostcore_extension', 'inject.js')
        self.assertNotIn('new Proxy(', js, 'a Proxy on Function.prototype.toString or a wrapper is caught by CreepJS\'s proxy tests')

    def test_builtin_plugin_list_is_used_when_the_browser_has_one(self):
        js = _read('ghostcore_extension', 'inject.js')
        self.assertIn('nativeListOk', js)
        self.assertIn('if (!nativeListOk && window.Navigator', js)

    def test_stand_in_plugin_keeps_only_mime_entries_enumerable(self):
        js = _read('ghostcore_extension', 'inject.js')
        i = js.index('const pluginObjs = pluginsData.map')
        body = js[i:js.index('// Point each mimeType', i)]
        self.assertNotIn("Object.defineProperty(obj, 'name', { value: p.name, enumerable: true", body)
        self.assertNotIn('obj.item =', body)
        self.assertIn('hidden(', body)

    def test_audio_noise_skips_exact_zeros_and_copy_to_channel_is_covered(self):
        js = _read('ghostcore_extension', 'inject.js')
        i = js.index('7. AUDIOCONTEXT FINGERPRINT NOISE')
        body = js[i:js.index('8. (removed) speech voices', i)]
        self.assertIn('if (data[i] !== 0) data[i] = data[i] + audioNoise', body)
        self.assertIn('if (destination[i] !== 0) destination[i] = destination[i] + audioNoise', body)
        self.assertIn("makeNative(patchedCopyTo, 'copyToChannel')", body)


def _cfg(seed):
    s = se.compute_profile_fingerprint_seeds(seed)
    return {'canvasR': s['canvasR'], 'canvasG': s['canvasG'], 'canvasB': s['canvasB'], 'canvasStride': s['canvasStride'],
            'canvasSalt': s['canvasSalt'], 'canvasPhase': s['canvasPhase'], 'audioNoise': s['audioNoise']}


# What the page sees through a pristine realm (an empty iframe), the way CreepJS reads it.
REALM = r"""() => {
  const out = {};
  const f = document.createElement('iframe'); document.body.appendChild(f);
  const pristine = f.contentWindow.Function.prototype.toString;
  const sameRealm = Function.prototype.toString;
  const getter = (proto, name) => Object.getOwnPropertyDescriptor(proto, name).get;
  const subjects = {
    'canvas.toDataURL': HTMLCanvasElement.prototype.toDataURL,
    'canvas.toBlob': HTMLCanvasElement.prototype.toBlob,
    'ctx.getImageData': CanvasRenderingContext2D.prototype.getImageData,
    'offscreen.convertToBlob': window.OffscreenCanvas && OffscreenCanvas.prototype.convertToBlob,
    'audio.getChannelData': AudioBuffer.prototype.getChannelData,
    'audio.copyFromChannel': AudioBuffer.prototype.copyFromChannel,
    'audio.copyToChannel': AudioBuffer.prototype.copyToChannel,
    'navigator.hardwareConcurrency': getter(Navigator.prototype, 'hardwareConcurrency'),
    'navigator.platform': getter(Navigator.prototype, 'platform'),
    'navigator.userAgent': getter(Navigator.prototype, 'userAgent'),
    'navigator.plugins': getter(Navigator.prototype, 'plugins'),
    'screen.width': getter(Screen.prototype, 'width'),
    'webgl.getParameter': WebGLRenderingContext.prototype.getParameter,
    'Function.prototype.toString': Function.prototype.toString,
  };
  out.pristine = {}; out.same = {};
  for (const [k, fn] of Object.entries(subjects)) {
    if (typeof fn !== 'function') continue;
    out.pristine[k] = pristine.call(fn);
    out.same[k] = sameRealm.call(fn);
  }
  // the second test CreepJS makes: the printed text of toString's own toString
  out.pristineOfToString = pristine.call(sameRealm.toString);
  const errOf = (fn) => { try { fn(); return null; } catch (e) { return { name: e.constructor.name, message: e.message, stack: String(e.stack) }; } };
  out.badThis = errOf(() => sameRealm.call({}));
  out.badThisPristine = errOf(() => pristine.call({}));
  out.protoCall = errOf(() => Object.create(sameRealm).toString());
  out.isExtension = /chrome-extension:\/\/|inject\.js/.test((out.badThis && out.badThis.stack) + ((out.protoCall && out.protoCall.stack) || ''));
  return out;
}"""

PLUGINS = r"""() => {
  const out = {};
  const p = navigator.plugins, m = navigator.mimeTypes;
  out.pluginNames = Array.from(p).map(x => x.name);
  out.mimeTypes = Array.from(m).map(x => x.type);
  out.pluginProto = Object.getPrototypeOf(p) === PluginArray.prototype;
  out.firstPluginKeys = Object.keys(p[0] || {});
  out.valuesAreMimeTypes = Object.values(p[0] || {}).length > 0 && Object.values(p[0]).every(v => Object.getPrototypeOf(v).constructor.name === 'MimeType');
  out.allPluginsValid = Array.from(p).every(pl => Object.values(pl).length > 0 && Object.values(pl).every(v => Object.getPrototypeOf(v).constructor.name === 'MimeType'));
  out.enabledPluginNames = Array.from(m).map(x => x.enabledPlugin && x.enabledPlugin.name);
  out.byName = !!p['PDF Viewer'] && p['PDF Viewer'].name === 'PDF Viewer';
  out.plainProps = Object.getOwnPropertyNames(p).filter(n => isNaN(+n));
  return out;
}"""

# CreepJS' AudioBuffer checks (src/audio/index.ts), as written there.
AUDIO = r"""async () => {
  const out = {};
  const TRAP = Math.random();
  const length = 2000;
  const rnd = (a, b) => Math.floor(Math.random() * (b - a + 1)) + a;
  const copyFrom = (rand, buffer, copy) => {
    const max = 20, start = rnd(275, buffer.length - (max + 1)), mid = start + max / 2, end = start + max;
    buffer.getChannelData(0)[start] = rand; buffer.getChannelData(0)[mid] = rand; buffer.getChannelData(0)[end] = rand;
    buffer.copyFromChannel(copy, 0);
    const attack = [buffer.getChannelData(0)[start] === 0 ? Math.random() : 0, buffer.getChannelData(0)[mid] === 0 ? Math.random() : 0, buffer.getChannelData(0)[end] === 0 ? Math.random() : 0];
    return [...new Set([...buffer.getChannelData(0), ...copy, ...attack])].filter(x => x !== 0);
  };
  const copyTo = (rand, buffer, copy) => {
    buffer.copyToChannel(copy.map(() => rand), 0);
    const frequency = buffer.getChannelData(0)[0];
    return [...buffer.getChannelData(0)].map(x => x !== frequency || !x ? Math.random() : x).filter(x => x !== frequency);
  };
  const a = copyFrom(TRAP, new AudioBuffer({ length, sampleRate: 44100 }), new Float32Array(length));
  const b = copyTo(TRAP, new AudioBuffer({ length, sampleRate: 44100 }), new Float32Array(length));
  out.trapUnique = [...new Set([...a, ...b])].length;           // 1 in every real browser

  // a rendered signal, the way fingerprinting scripts make one
  const ctx = new OfflineAudioContext(1, 5000, 44100);
  const osc = ctx.createOscillator(); osc.type = 'triangle'; osc.frequency.value = 10000;
  const comp = ctx.createDynamicsCompressor();
  osc.connect(comp); comp.connect(ctx.destination); osc.start(0);
  const buf = await ctx.startRendering();
  const viaCopy = new Float32Array(5000); buf.copyFromChannel(viaCopy, 0);
  const viaGet = buf.getChannelData(0);
  out.zeroHead = [...viaGet.slice(0, 100)].filter(x => x !== 0).length;      // the browser's own output is silent here
  out.copyEqualsGet = viaCopy.every((v, i) => v === viaGet[i]);
  out.nonZero = [...viaGet].filter(x => x !== 0).length;
  out.sum = [...viaGet.slice(4500)].reduce((s, x) => s + x, 0);
  out.getTwice = (() => { const x = buf.getChannelData(0); return x.every((v, i) => v === viaGet[i]); })();
  return out;
}"""

FALLBACK_PRELUDE = r"""
// an engine that reports no plugins: the stand-ins have to carry the page's view
Object.defineProperty(Navigator.prototype, 'plugins', { get() { return Object.create(PluginArray.prototype); }, configurable: true });
Object.defineProperty(Navigator.prototype, 'mimeTypes', { get() { return Object.create(MimeTypeArray.prototype); }, configurable: true });
"""


def _launch(pw):
    return pw.chromium.launch(executable_path=CHROMIUM, headless=True, args=['--no-sandbox', '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'])


def _run(pw, script, cfg, prelude=''):
    inject = _read('ghostcore_extension', 'inject.js')
    browser = _launch(pw)
    try:
        ctx = browser.new_context()
        if cfg is not None:
            # the stack of a real content script names the extension; the sourceURL gives a test script the same frame
            ctx.add_init_script(prelude + 'window.__ghost_tmp_cfg__ = ' + json.dumps(cfg) + ';\n' + inject +
                                '\n//# sourceURL=chrome-extension://ghostcore/inject.js')
        elif prelude:
            ctx.add_init_script(prelude)
        page = ctx.new_page()
        page.goto('about:blank')
        return page.evaluate(script)
    finally:
        browser.close()


def _collect(jobs):
    """Run every (script, cfg, prelude) job in its own browser; skip the class when Playwright or a Chromium is missing."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise unittest.SkipTest('Playwright is not installed')
    if not os.path.exists(CHROMIUM):
        raise unittest.SkipTest('no Chromium at %s (set GHOSTCORE_TEST_CHROMIUM)' % CHROMIUM)
    with sync_playwright() as pw:
        return [_run(pw, *job) for job in jobs]


class CrossRealmToString(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plain, cls.a, cls.b = _collect([(REALM, None), (REALM, _cfg('profile-A')), (REALM, _cfg('profile-B'))])

    def test_a_fresh_frame_prints_every_patched_function_as_the_browser_does(self):
        for name, r in (('A', self.a), ('B', self.b)):
            for k, expected in self.plain['pristine'].items():
                self.assertEqual(r['pristine'].get(k), expected, '%s: %s printed %r through a fresh frame' % (name, k, r['pristine'].get(k)))

    def test_same_realm_output_is_unchanged(self):
        for name, r in (('A', self.a), ('B', self.b)):
            for k, expected in self.plain['same'].items():
                self.assertEqual(r['same'].get(k), expected, '%s: %s' % (name, k))

    def test_every_printed_text_is_the_native_shape(self):
        shape = re.compile(r'^function (get )?[A-Za-z_$][\w$]*\(\) \{ \[native code\] \}$')
        for name, r in (('A', self.a), ('B', self.b)):
            for k, v in r['pristine'].items():
                self.assertRegex(v, shape, '%s: %s' % (name, k))
            self.assertEqual(r['pristineOfToString'], self.plain['pristineOfToString'])

    def test_toString_errors_are_the_browsers_own(self):
        for name, r in (('A', self.a), ('B', self.b)):
            for key in ('badThis', 'badThisPristine', 'protoCall'):
                self.assertEqual((r[key] or {}).get('name'), (self.plain[key] or {}).get('name'), name + ': ' + key)
                self.assertEqual((r[key] or {}).get('message'), (self.plain[key] or {}).get('message'), name + ': ' + key)
            self.assertFalse(r['isExtension'], name + ': an error from Function.prototype.toString shows a frame of this script')


class Plugins(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plain, cls.a, cls.fallback = _collect([(PLUGINS, None), (PLUGINS, _cfg('profile-A')), (PLUGINS, _cfg('profile-A'), FALLBACK_PRELUDE)])

    def test_the_browsers_own_list_is_left_alone(self):
        self.assertEqual(self.a, self.plain)

    def test_every_plugin_holds_mime_type_objects_only(self):
        for r in (self.plain, self.a, self.fallback):
            self.assertTrue(r['valuesAreMimeTypes'])
            self.assertTrue(r['allPluginsValid'])

    def test_stand_ins_look_like_chromes_pdf_viewers(self):
        r = self.fallback
        self.assertEqual(r['pluginNames'], ['PDF Viewer', 'Chrome PDF Viewer', 'Chromium PDF Viewer', 'Microsoft Edge PDF Viewer', 'WebKit built-in PDF'])
        self.assertEqual(r['mimeTypes'], ['application/pdf', 'text/pdf'])
        self.assertEqual(r['firstPluginKeys'], ['0', '1'])
        self.assertTrue(r['byName'])


class AudioLooksUntouched(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plain, cls.a, cls.b = _collect([(AUDIO, None), (AUDIO, _cfg('profile-A')), (AUDIO, _cfg('profile-B'))])

    def test_samples_the_page_wrote_read_back_exactly(self):
        self.assertEqual(self.plain['trapUnique'], 1)
        for name, r in (('A', self.a), ('B', self.b)):
            self.assertEqual(r['trapUnique'], 1, name + ': CreepJS would report "sample noise detected"')

    def test_the_silent_start_of_a_rendered_signal_stays_exactly_zero(self):
        self.assertEqual(self.plain['zeroHead'], 0)
        for name, r in (('A', self.a), ('B', self.b)):
            self.assertEqual(r['zeroHead'], 0, name)
            self.assertEqual(r['nonZero'], self.plain['nonZero'], name + ': a zero sample became non-zero or the other way round')

    def test_both_read_paths_agree_and_repeat(self):
        for name, r in (('A', self.a), ('B', self.b)):
            self.assertTrue(r['copyEqualsGet'], name)
            self.assertTrue(r['getTwice'], name)

    def test_the_audio_fingerprint_is_still_individual(self):
        self.assertNotEqual(self.a['sum'], self.plain['sum'])
        self.assertNotEqual(self.a['sum'], self.b['sum'])


if __name__ == '__main__':
    unittest.main()

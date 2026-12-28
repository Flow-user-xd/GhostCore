"""CreepJS' checks of sounds and plugins (2026-12-06), as written there, and what a wider look at sounds adds.

CreepJS (open source, github.com/abrahamjuliot/creepjs) reported "sample noise detected": AudioBuffer.copyToChannel wrote the page's own samples and the next
getChannelData added noise to them, and the noise also landed on the silent start of a rendered sound.  Samples the page wrote read back exactly, and silence stays silent.
Its checks of replaced functions ("lies") are part of test_native_look.py, which looks at every function.

The tests run when Playwright and a Chromium are available (GHOSTCORE_TEST_CHROMIUM).
"""
import unittest

from tests.page_script import launch, need_browser, page_of, profile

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
  // the same sound read with the functions of another frame, before and after
  const f = document.createElement('iframe'); document.body.appendChild(f); const other = f.contentWindow.AudioBuffer.prototype, copy2 = new Float32Array(5000), kept = Float32Array.from(viaGet);
  other.copyFromChannel.call(buf, copy2, 0); const again = other.getChannelData.call(buf, 0); let differ = 0; for (let i = 0; i < 5000; i++) if (copy2[i] !== kept[i] || again[i] !== kept[i]) differ++; out.throughAnotherFrame = differ;
  // a sound with a pause at the start
  const ctx2 = new OfflineAudioContext(1, 8000, 44100), osc2 = ctx2.createOscillator(), comp2 = ctx2.createDynamicsCompressor(); osc2.type = 'triangle'; osc2.connect(comp2); comp2.connect(ctx2.destination); osc2.start(0.05);
  const late = (await ctx2.startRendering()).getChannelData(0); out.lateHead = late.slice(0, 1500).filter(v => v !== 0).length; out.late = late.slice(4000).reduce((s, v) => s + Math.abs(v), 0);
  out.getTwice = (() => { const x = buf.getChannelData(0); return x.every((v, i) => v === viaGet[i]); })();
  return out;
}"""


class AudioLooksUntouched(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with need_browser()() as pw:
            browser = launch(pw)
            try:
                cls.plain = page_of(browser).evaluate(AUDIO)
                cls.a, cls.b, cls.again = (page_of(browser, profile(s)).evaluate(AUDIO) for s in ('profile-A', 'profile-B', 'profile-A'))
                cls.sums = [page_of(browser, profile('audio-%d' % i)).evaluate(AUDIO)['sum'] for i in range(12)]
                cls.lists = [page_of(browser, cfg).evaluate(PLUGINS) for cfg in (None, profile('profile-A'))]
            finally:
                browser.close()

    def test_the_plugin_list_is_the_browsers_own(self):
        """in 2026 it already is Chrome's list of five PDF viewers; stand-in objects gave themselves away ("invalid mimetype")"""
        self.assertEqual(self.lists[1], self.lists[0])
        self.assertTrue(self.lists[0]['allPluginsValid'])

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
        self.assertEqual(self.a['sum'], self.again['sum'], 'the same profile, another day')
        self.assertEqual(len({self.plain['sum'], *self.sums}), 13)
        for value in self.sums:                                   # as far apart as two real machines: about the fifth digit
            self.assertLess(abs(value - self.plain['sum']) / abs(self.plain['sum']), 1e-4)

    def test_another_frames_functions_give_the_same_samples(self):
        self.assertEqual(self.plain['throughAnotherFrame'], 0)
        for r in (self.a, self.b):
            self.assertEqual(r['throughAnotherFrame'], 0)

    def test_a_sound_that_starts_late_is_not_the_pcs_own(self):
        """the start of a rendered sound was looked at only for 500 samples: with a longer pause the PC's own samples came out"""
        self.assertEqual(len({self.plain['late'], self.a['late'], self.b['late']}), 3)
        self.assertEqual({r['lateHead'] for r in (self.plain, self.a, self.b)}, {0})


if __name__ == '__main__':
    unittest.main()

"""The choice "Canvas and sound" of a profile: its own noise, or this PC's own picture and sound, untouched (hardware.canvasNoise = 'Real').
Run: python -m unittest tests.test_canvas_choice -v"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.page_script import RENDERER, VENDOR, config_of_file, launch, need_browser, page_of, profile, se
import profile_check
import profile_rules
import server
from tests import server_harness as h

NOISE = ('canvasStride', 'canvasSalt', 'canvasPhase', 'audioNoise')
LOOK = r"""async () => {
  const c = document.createElement('canvas'); c.width = 240; c.height = 60; const x = c.getContext('2d'); x.font = '18px Arial'; x.fillStyle = '#069'; x.fillText('Cwm fjordbank glyphs', 6, 40); x.beginPath(); x.arc(200, 30, 20, 0, 7); x.fill();
  const g = document.createElement('canvas'); g.width = g.height = 64; const gl = g.getContext('webgl', { preserveDrawingBuffer: true }), info = gl.getExtension('WEBGL_debug_renderer_info');
  const a = new OfflineAudioContext(1, 5000, 44100), o = a.createOscillator(); o.type = 'triangle'; o.frequency.value = 10000; const k = a.createDynamicsCompressor(); o.connect(k); k.connect(a.destination); o.start(0); const s = (await a.startRendering()).getChannelData(0);
  const hash = d => { let n = 7; for (const v of d) n = Math.imul(n, 31) + Math.round(v * 1e9) | 0; return n; };
  return { picture: hash(x.getImageData(0, 0, 240, 60).data), url: c.toDataURL().length + c.toDataURL().slice(-60), sound: hash(s), card: gl.getParameter(info.UNMASKED_RENDERER_WEBGL), own: Object.getOwnPropertyDescriptor(CanvasRenderingContext2D.prototype, 'getImageData').value.length, report: window.__report || [] };
}"""


class TheChoice(unittest.TestCase):
    def test_only_the_word_real_switches_the_noise_off(self):
        for said, kept in ((None, 'Noise'), ('Noise', 'Noise'), ('Real', 'Real'), ('real', 'Noise'), ('Off', 'Noise'), (True, 'Noise'), ({}, 'Noise')):
            p = h.profile('p-1')
            p['hardware']['canvasNoise'] = said
            profile_rules.normalize_profile(p, None)
            self.assertEqual(p['hardware']['canvasNoise'], kept, said)
            self.assertIs(server.launch_arguments(p)[0]['noise'], kept == 'Noise')

    def test_the_page_keeps_it_the_same_way(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('Node is not installed')
        script = '''const R = require(process.argv[1]); console.log(JSON.stringify([undefined, 'Noise', 'Real', 'Off'].map(v => {
            const p = JSON.parse(process.argv[2]); p.hardware.canvasNoise = v; R.normalizeProfile(p, null); return p.hardware.canvasNoise; })));'''
        out = subprocess.run([node, '-e', script, os.path.join(h.ROOT, 'src', 'data', 'profileRules.js'), json.dumps(h.profile('p-1'))], capture_output=True, text=True)
        self.assertEqual(json.loads(out.stdout or 'null'), ['Noise', 'Noise', 'Real', 'Noise'], out.stderr[-500:])

    def test_the_extension_and_the_workers_get_no_numbers(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        for noise in (True, False):
            for devtools in (True, False):
                cfg = config_of_file(se.prepare_profile_extension('p-1', folder, VENDOR, RENDERER, 4, 8, cdp_workers=devtools, noise=noise))
                self.assertEqual([k in cfg for k in NOISE], [noise] * 4)
                self.assertEqual('coverGraphics(self, null, gpu, 0)' in cfg['workerShim'], not noise and not devtools)
        self.assertNotEqual(*(se.build_cdp_settings('', 1920, 1080, VENDOR, RENDERER, 4, 8, noise=noise)['worker_shim'] for noise in (True, False)))

    def test_what_a_check_expects_and_says(self):
        p = h.profile('p-1')
        words = 'this PC\'s own, without noise'
        self.assertFalse([c for c in profile_check.choices(p, None, None, {}) if words in c])
        p['hardware']['canvasNoise'] = 'Real'
        self.assertEqual(len([c for c in profile_check.choices(p, None, None, {}) if words in c]), 1)


class InTheBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with need_browser()() as pw:
            browser = launch(pw)
            try:
                plain = {k: v for k, v in profile('choice').items() if k not in NOISE}
                cls.seen = {name: page_of(browser, cfg).evaluate(LOOK) for name, cfg in (('untouched', None), ('noise', profile('choice')), ('real', plain))}
            finally:
                browser.close()

    def test_without_noise_picture_and_sound_are_the_pcs_own(self):
        own, real, noise = (self.seen[k] for k in ('untouched', 'real', 'noise'))
        for what in ('picture', 'url', 'sound'):
            self.assertEqual(real[what], own[what], what)
            self.assertNotEqual(noise[what], own[what], what)
        self.assertEqual(real['card'], RENDERER, 'the name of the card is another matter')
        self.assertEqual((real['report'], noise['report']), ([], []))


if __name__ == '__main__':
    unittest.main()

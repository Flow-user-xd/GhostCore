"""Which graphics cards a random profile may be: relatives of the real card (same maker and generation), because a profile changes only the name of the card.
The server (profile_rules.py) and the dashboard (src/data/profileRules.js) must choose alike; both are run with the same scripted choices.
Run: python -m unittest discover -s tests -v   (the node part is skipped without node)"""
import json
import os
import random
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
import app_settings  # noqa: E402
import gpu_strings  # noqa: E402
import profile_check  # noqa: E402
import profile_rules as pr  # noqa: E402
import server_harness as h  # noqa: E402

NODE = shutil.which('node')


def renderer(maker, name, number):
    return f'ANGLE ({maker}, {name} (0x{number:08X}) Direct3D11 vs_5_0 ps_5_0, D3D11)'


def pc(card, threads=12, memory=16, webgpu=None, **more):
    """A PC with this card: a key of the catalog or a whole WebGL string."""
    text = pr.GPU_BY_KEY[card].renderer if card in pr.GPU_BY_KEY else card
    host = dict(source='browser', threads=threads, deviceMemory=memory, screen=[1920, 1080], dpr=1.0, os='Windows 11', gpu={'webgl': {'vendor': '', 'renderer': text}, 'webgpu': webgpu}, **more)
    return dict(host, family=list(pr.host_family(host)))


REAL = pc('amd680m', webgpu={'vendor': 'amd', 'architecture': 'rdna-2'})          # the PC this was built on
NEWEST = renderer('NVIDIA', 'NVIDIA GeForce RTX 5070', 0x2F04)
UNKNOWN_ID = renderer('NVIDIA', 'NVIDIA GeForce RTX 9999', 0x7777)


class Family(unittest.TestCase):
    def test_of_this_pc(self):
        self.assertEqual(pr.host_family(REAL), ('amd', 'rdna-2'))
        self.assertEqual(pr.host_family(pc(NEWEST)), ('nvidia', 'blackwell'), 'also a card that is not in the catalog')
        self.assertEqual(pr.host_family(pc(UNKNOWN_ID)), ('nvidia', ''))
        self.assertEqual(pr.host_family(pc(UNKNOWN_ID, webgpu={'vendor': 'nvidia', 'architecture': 'Rubin'})), ('nvidia', 'rubin'), 'a card newer than our table: what Chrome says itself')
        self.assertEqual(pr.host_family(pc(UNKNOWN_ID, webgpu={'vendor': 'intel', 'architecture': 'xe-lpg'})), ('nvidia', ''), '(a second card in the PC does not count)')
        for host in (None, {}, {'gpu': None}, {'gpu': {'webgl': None, 'webgpu': None}}, {'gpu': 5}, pc('ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver)')):
            self.assertEqual(pr.host_family(host), ('', ''), host)

    def test_every_card_of_the_catalog_has_one_with_a_name(self):
        for g in pr.GPUS:
            self.assertIn(tuple(g.family), pr.FAMILY_NAMES, g.key)
        self.assertEqual(pr.family_name(('nvidia', 'rubin')), 'NVIDIA rubin')
        self.assertEqual((pr.family_name(('amd', '')), pr.family_name(('', ''))), ('AMD', ''))

    def test_kinship(self):
        kin = {key: pr.kinship(pr.GPU_BY_KEY[key], REAL) for key in ('amd680m', 'rx6600', 'rx6400', 'radeon_raphael', 'rx7600', 'vega_cezanne', 'rtx3060', 'uhd770')}
        self.assertEqual(kin, {'amd680m': 'same', 'rx6600': 'same', 'rx6400': 'same', 'radeon_raphael': 'same', 'rx7600': 'maker', 'vega_cezanne': 'maker', 'rtx3060': 'other', 'uhd770': 'other'})
        self.assertEqual(pr.kinship(pr.GPU_BY_KEY['rtx3060'], pc(UNKNOWN_ID)), 'maker')
        self.assertEqual(pr.kinship(pr.GPU_BY_KEY['rtx3060'], None), '')

    def test_the_real_names_of_two_older_cards(self):
        self.assertIn('ANGLE (AMD, Radeon RX 580 Series (0x000067DF)', pr.GPU_BY_KEY['rx580'].renderer, 'their drivers print no "AMD" in front')
        old = renderer('AMD', 'AMD Radeon RX 580 Series', 0x67DF)
        self.assertEqual(gpu_strings.normalize('Google Inc. (AMD)', old)[1], pr.GPU_BY_KEY['rx580'].renderer, 'a profile that was made with the old name gets the right one')
        self.assertEqual(pr.gpu_spec('Google Inc. (AMD)', old).key, 'rx580')


class RandomProfiles(unittest.TestCase):
    def drawn(self, host, strict, n=1500, category=None):
        rng = random.Random(4)
        return [pr.PRESET_BY_ID[pr.random_hardware(rng, host, category, strict)['presetId']] for _ in range(n)]

    def test_on_the_real_pc_all_are_related_and_there_is_enough_to_choose_from(self):
        found, ring = pr.related_presets(REAL)
        self.assertEqual(ring, 'same')
        self.assertGreaterEqual(len(found), 30)
        self.assertGreaterEqual(len({p.gpu for p in found}), 10)
        seen = self.drawn(REAL, True)
        self.assertEqual({p.id for p in seen}, {p.id for p in found}, 'every one of them can come up')
        self.assertEqual({tuple(pr.GPU_BY_KEY[p.gpu].family) for p in seen}, {('amd', 'rdna-2')})
        self.assertFalse(any(pr.is_this_machine(p, REAL) for p in seen))

    def test_switched_off_every_maker_comes_up(self):
        self.assertEqual({pr.GPU_BY_KEY[p.gpu].token for p in self.drawn(REAL, False)}, {'AMD', 'NVIDIA', 'Intel'})

    def test_a_family_that_is_too_small_is_filled_up_with_the_makers_other_cards(self):
        for card, maker in ((NEWEST, 'NVIDIA'), (UNKNOWN_ID, 'NVIDIA'), (renderer('AMD', 'AMD Radeon RX 9070 XT', 0x7550), 'AMD')):
            found, ring = pr.related_presets(pc(card))
            self.assertEqual((ring, {pr.GPU_BY_KEY[p.gpu].token for p in found}), ('maker', {maker}), card)
            self.assertGreater(len(found), 10)

    def test_without_a_known_card_nothing_is_left_out(self):
        host = pc('ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver)')
        self.assertEqual(pr.related_presets(host), (pr.fitting_presets(host), ''))
        self.assertEqual(pr.related_presets(None), (list(pr.PRESETS), ''))

    def test_in_a_category_without_relatives_the_family_comes_first(self):
        self.assertEqual({tuple(pr.GPU_BY_KEY[p.gpu].family) for p in self.drawn(REAL, True, 200, 'Laptops & ultrabooks')}, {('amd', 'rdna-2')})

    def test_every_draw_is_one_believable_machine_on_all_kinds_of_pcs(self):
        for card in ('amd680m', 'rtx4060', 'uhd770', 'rx580', 'arc_a750', NEWEST):
            for threads, memory in ((4, 8), (8, 8), (12, 16), (12, 32), (16, 32), (32, 32)):
                host, rng = pc(card, threads, memory), random.Random(9)
                for _ in range(60):
                    hw = pr.random_hardware(rng, host, None, True)
                    self.assertEqual(pr.hard_issues(hw, host), [], (card, threads, memory, hw['presetName']))

    def test_another_memory_size_of_the_same_machine_is_as_real(self):
        host = pc('rtx3060', 12, 32)                          # no machine in the table has 12 threads and 32 GB
        fits = pr.fitting_presets(host)
        self.assertGreater(len(fits), 50)
        self.assertTrue(all(pr.profile_from_preset(p, host)['hardware']['memoryGb'] == 32 for p in fits))
        self.assertEqual(pr.preset_name(pr.PRESET_BY_ID['desk-i5-12400-3060'], host), 'Core i5-12400 · RTX 3060 · 32 GB · 1920×1080')
        self.assertEqual(pr.preset_name(pr.PRESET_BY_ID['desk-i5-12400-3060'], REAL), 'Core i5-12400 · RTX 3060 · 16 GB · 1920×1080')
        self.assertIn('is not sold with the memory this PC has (8 GB)', pr.preset_fit_problems(pr.PRESET_BY_ID['desk-r7-5800x-3070'], pc('rtx3060', 16, 8)))


class TheSwitch(unittest.TestCase):
    def test_it_is_on_until_the_person_says_otherwise(self):
        self.assertIs(app_settings.DEFAULTS['strictGpu'], True)
        self.assertIn('strictGpu', app_settings.SWITCHES)

    def test_the_page_can_change_it(self):
        with h.Server() as s:
            self.assertEqual(s.call('GET', '/api/host')[1]['host']['family'], ['', ''], '(this server was told not to look at the card)')
            self.assertIs(s.call('GET', '/api/settings')[1]['settings']['strictGpu'], True)
            self.assertIs(s.call('POST', '/api/settings', {'strictGpu': False})[1]['settings']['strictGpu'], False)
            self.assertEqual(s.call('POST', '/api/settings', {'strictGpu': 'no'})[0], 400)


class InTheCheck(unittest.TestCase):
    PLACE = {'timezone_id': '', 'locale': '', 'accept_language': '', 'geolocation': None}

    def says(self, key, host=REAL):
        g = pr.GPU_BY_KEY[key]
        profile = {'hardware': {'webGlVendor': g.vendor, 'webGlRenderer': g.renderer}, 'proxy': {'enabled': False}}
        return [t for t in profile_check.choices(profile, host, {}, self.PLACE) if 'graphics card' in t]

    def test_an_unrelated_card_is_named_as_a_choice(self):
        self.assertEqual(self.says('rx6600'), [])
        self.assertIn('called NVIDIA GeForce RTX 3060. The real card is from AMD (Radeon RX 6000 and 680M (RDNA 2)).', self.says('rtx3060')[0])
        self.assertIn('called AMD Radeon RX 7600. The real card is of another generation', self.says('rx7600')[0])
        self.assertEqual(self.says('rtx3060', None), [])


JS = r"""
const R = require(process.argv[1]);
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
class Seq { constructor(a) { this.a = a; this.i = 0; } choice(list) { const v = this.a[this.i++ % this.a.length]; return list[v % list.length]; } }
const out = {};
for (const [name, host] of Object.entries(input.hosts)) {
  const [list, ring] = R.relatedPresets(host);
  out[name] = { list: list.map(p => p.id), ring, family: R.familyName(R.hostFamily(host)), kin: R.data.gpus.map(g => R.kinship(g, host)), names: R.data.presets.map(p => R.presetName(p, host)),
    problems: R.data.presets.map(p => R.presetFitProblems(p, host)),
    picks: input.seqs.map(s => [R.randomHardware(new Seq(s), host, null, true), R.randomHardware(new Seq(s), host, 'Laptops & ultrabooks', true), R.randomHardware(new Seq(s), host, null, false)]) };
}
process.stdout.write(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, 'node is not installed')
class TheDashboardChoosesAlike(unittest.TestCase):
    def test_all_answers_are_the_same(self):
        hosts = {'real': REAL, 'newest': pc(NEWEST), 'unknown': pc(UNKNOWN_ID), 'big': pc('rtx4090', 32, 32), 'small': pc('uhd620', 8, 8), 'four': pc('gtx1050ti', 4, 16), 'none': None}
        seqs = [[i, i * 7 % 13, i * 5 % 11] for i in range(70)]
        res = subprocess.run([NODE, '-e', JS, os.path.join(ROOT, 'src', 'data', 'profileRules.js')], input=json.dumps({'hosts': hosts, 'seqs': seqs}), capture_output=True, text=True,
                             encoding='utf-8', timeout=120)
        self.assertEqual(res.returncode, 0, res.stderr)
        got = json.loads(res.stdout)
        for name, host in hosts.items():
            found, ring = pr.related_presets(host)
            self.assertEqual((got[name]['list'], got[name]['ring']), ([p.id for p in found], ring), name)
            self.assertEqual(got[name]['family'], pr.family_name(pr.host_family(host)), name)
            self.assertEqual(got[name]['kin'], [pr.kinship(g, host) for g in pr.GPUS], name)
            self.assertEqual(got[name]['names'], [pr.preset_name(p, host) for p in pr.PRESETS], name)
            self.assertEqual(got[name]['problems'], [pr.preset_fit_problems(p, host) for p in pr.PRESETS], name)
            want = [[pr.random_hardware(h_seq(s), host, None, True), pr.random_hardware(h_seq(s), host, 'Laptops & ultrabooks', True), pr.random_hardware(h_seq(s), host, None, False)] for s in seqs]
            self.assertEqual(got[name]['picks'], json.loads(json.dumps(want)), name)


class h_seq:
    """A scripted rng: choice(list) takes the next number of the script modulo the list length (same as the JS test)."""
    def __init__(self, a):
        self.a, self.i = a, 0

    def choice(self, lst):
        v = self.a[self.i % len(self.a)]
        self.i += 1
        return lst[v % len(lst)]


if __name__ == '__main__':
    unittest.main()

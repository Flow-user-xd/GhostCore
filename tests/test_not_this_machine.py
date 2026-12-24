"""Fix 20: a random profile never describes THIS PC (its own graphics card with its own thread count and memory); a profile made by hand
may.  A random profile that is the real machine would look like the browser the user opens every day.  The dashboard
(src/data/profileRules.js) and the server (profile_rules.py) must agree: both are run with the same scripted choices.
Run: python -m unittest discover -s tests -v   (the node part is skipped without node)"""
import json
import os
import random
import shutil
import subprocess
import sys
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
import profile_rules as pr  # noqa: E402

NODE = shutil.which('node')
# what the host snapshot of the user's PC holds (host_snapshot.json, 8 Dec 2026): Ryzen 5 6600H, Radeon 680M, 12 threads, 16 GB, 1080p
REAL_GL = {'vendor': 'Google Inc. (AMD)', 'renderer': 'ANGLE (AMD, AMD Radeon(TM) Graphics (0x00001681) Direct3D11 vs_5_0 ps_5_0, D3D11)'}
PC = dict(source='browser', threads=12, deviceMemory=16, screen=[1920, 1080], dpr=1.0, os='Windows 11',
          gpu={'webgl': REAL_GL, 'webgpu': {'vendor': 'amd', 'architecture': 'rdna-2'}})
NO_GPU = {k: v for k, v in PC.items() if k != 'gpu'}
OWN_ID = 'ultra-r5-6600h'


class Seq:
    """A scripted rng: choice(list) takes the next number of the script modulo the list length (same as the JS test)."""
    def __init__(self, a):
        self.a, self.i = a, 0

    def choice(self, lst):
        v = self.a[self.i % len(self.a)]
        self.i += 1
        return lst[v % len(lst)]


class HostGpuTests(unittest.TestCase):
    def test_the_real_strings_of_this_pc_are_the_catalogs_680m(self):
        self.assertEqual(pr.host_gpu(PC).key, 'amd680m')

    def test_an_unknown_card_or_no_snapshot_means_unknown(self):
        swift = {'gpu': {'webgl': {'vendor': 'Google Inc. (Google)', 'renderer': 'ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver)'}}}
        for host in (None, NO_GPU, {'gpu': None}, {'gpu': {'webgl': None}}, {'gpu': {'webgl': {}}}, swift):
            with self.subTest(host=host):
                self.assertIsNone(pr.host_gpu(host))

    def test_exactly_one_preset_is_this_machine(self):
        own = [p.id for p in pr.PRESETS if pr.is_this_machine(p, PC)]
        self.assertEqual(own, [OWN_ID])
        self.assertIn(OWN_ID, [p.id for p in pr.fitting_presets(PC)])

    def test_without_the_gpu_nothing_is_this_machine(self):
        self.assertEqual([p.id for p in pr.PRESETS if pr.is_this_machine(p, NO_GPU)], [])
        self.assertEqual([p.id for p in pr.PRESETS if pr.is_this_machine(p, None)], [])

    def test_the_same_card_with_other_threads_is_another_machine(self):
        self.assertFalse(pr.is_this_machine(pr.PRESET_BY_ID['ultra-r7-6800h'], PC))      # Radeon 680M, 16 threads: not this PC's 12


class RandomDrawTests(unittest.TestCase):
    def test_pick_preset_never_returns_this_machine(self):
        n = len(pr.fitting_presets(PC))
        picked = {pr.pick_preset(Seq([i]), PC).id for i in range(n)}
        self.assertNotIn(OWN_ID, picked)
        self.assertEqual(len(picked), n - 1)                                  # every other fitting preset can still be drawn

    def test_the_same_script_on_a_pc_without_gpu_data_can_return_it(self):    # proves the test above would catch a missing rule
        n = len(pr.fitting_presets(NO_GPU))
        self.assertIn(OWN_ID, {pr.pick_preset(Seq([i]), NO_GPU).id for i in range(n)})

    def test_many_random_profiles(self):
        rng = random.Random(5)
        ids = [pr.random_hardware(rng, PC)['presetId'] for _ in range(3000)]
        self.assertNotIn(OWN_ID, ids)
        rng = random.Random(5)
        self.assertIn(OWN_ID, [pr.random_hardware(rng, NO_GPU)['presetId'] for _ in range(3000)])

    def test_the_category_filter_still_works(self):
        for i in range(40):
            p = pr.pick_preset(Seq([i]), PC, 'Desktops & workstations')
            self.assertEqual(p.category, 'Desktops & workstations')

    def test_when_this_machine_is_all_there_is_it_is_still_drawn(self):
        own = pr.PRESET_BY_ID[OWN_ID]
        with mock.patch.object(pr, 'fitting_presets', lambda host=None: [own]):
            self.assertEqual(pr.pick_preset(Seq([0]), PC).id, OWN_ID)

    def test_a_profile_made_by_hand_may_be_this_machine(self):
        hw = pr.profile_from_preset(pr.PRESET_BY_ID[OWN_ID], PC)
        self.assertEqual(hw['hardware']['cpuCores'], 12)
        self.assertEqual(hw['hardware']['webGlRenderer'], REAL_GL['renderer'])
        prof = {'os': hw['os'], 'resolution': hw['resolution'], 'hardware': hw['hardware']}
        self.assertEqual(pr.hard_issues(prof, PC), [])


JS = r"""
const R = require(process.argv[1]);
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
class Seq { constructor(a) { this.a = a; this.i = 0; } choice(list) { const v = this.a[this.i++ % this.a.length]; return list[v % list.length]; } }
const out = {};
for (const [name, host] of Object.entries(input.hosts)) {
  const g = R.hostGpu(host);
  out[name] = { gpu: g ? g.key : null,
    own: R.data.presets.filter(p => R.isThisMachine(p, host)).map(p => p.id),
    picks: input.seqs.map(s => [R.pickPreset(new Seq(s), host).id, R.pickPreset(new Seq(s), host, 'Desktops & workstations').id]) };
}
process.stdout.write(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, 'node is not installed')
class JsMatchesPythonTests(unittest.TestCase):
    def test_the_dashboard_makes_the_same_choices(self):
        hosts = {'pc': PC, 'no-gpu': NO_GPU, 'none': None}
        seqs = [[i] for i in range(90)] + [[3, 7, 11], [0, 0, 1]]
        res = subprocess.run([NODE, '-e', JS, os.path.join(ROOT, 'src', 'data', 'profileRules.js')],
                             input=json.dumps({'hosts': hosts, 'seqs': seqs}), capture_output=True, text=True, encoding='utf-8', timeout=120)
        self.assertEqual(res.returncode, 0, res.stderr)
        got = json.loads(res.stdout)
        for name, host in hosts.items():
            g = pr.host_gpu(host)
            self.assertEqual(got[name]['gpu'], g.key if g else None, name)
            self.assertEqual(got[name]['own'], [p.id for p in pr.PRESETS if pr.is_this_machine(p, host)], name)
            want = [[pr.pick_preset(Seq(s), host).id, pr.pick_preset(Seq(s), host, 'Desktops & workstations').id] for s in seqs]
            self.assertEqual(got[name]['picks'], want, name)
        self.assertEqual(got['pc']['own'], [OWN_ID])
        self.assertTrue(all(OWN_ID not in pair for pair in got['pc']['picks']))


if __name__ == '__main__':
    unittest.main()

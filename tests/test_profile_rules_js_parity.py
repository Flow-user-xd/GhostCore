"""The dashboard (src/data/profileRules.js) and the server (profile_rules.py) must apply the same rules.  Both are run with the same
scripted choices on the same PCs and profiles and every answer is compared.  Needs `node`; skipped without it.
Run: python -m unittest discover -s tests -v"""
import json
import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(__file__))
import profile_rules as pr  # noqa: E402
from test_profile_rules import HOSTS, TINY, NormalizeTests  # noqa: E402

NODE = shutil.which('node')

JS = r"""
const R = require(process.argv[1]);
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
class Seq { constructor(a) { this.a = a; this.i = 0; } choice(list) { const v = this.a[this.i++ % this.a.length]; return list[v % list.length]; } }
const out = { fitting: {}, presets: {}, random: {}, normalized: [], issues: [], reported: [], diffs: [], off: {} };
for (const [name, host] of Object.entries(input.hosts)) {
  out.fitting[name] = R.fittingPresets(host).map(p => p.id);
  out.off[name] = [R.fittingPresets(R.limitsOff(host)).map(p => p.id), R.limitsOff(host)];
  out.presets[name] = {};
  for (const p of R.data.presets) out.presets[name][p.id] = [R.profileFromPreset(p, host), R.presetFitProblems(p, host)];
  out.random[name] = input.seqs.map(s => { const q = new Seq(s); return [R.randomHardware(q, host), R.randomHardware(q, host, 'Desktops & workstations')]; });
}
for (const [hname, p] of input.corpus) {
  const q = JSON.parse(JSON.stringify(p));
  const notes = R.normalizeProfile(q, input.hosts[hname]);
  out.normalized.push([q, notes]);
  out.issues.push(R.issues(q, input.hosts[hname]));
  out.reported.push([R.reportedThreads(q, input.hosts[hname]), R.reportedDeviceMemory(q, input.hosts[hname]), R.cssScreen(q, input.hosts[hname])]);
  out.diffs.push(R.hostDifferences(q, input.hosts[hname]));
}
process.stdout.write(JSON.stringify(out));
"""


class Seq:
    def __init__(self, a):
        self.a, self.i = a, 0

    def choice(self, lst):
        v = self.a[self.i % len(self.a)]
        self.i += 1
        return lst[v % len(lst)]


@unittest.skipUnless(NODE, 'node is not installed')
class ParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        hosts = dict(HOSTS)
        hosts['tiny'] = TINY
        seqs = [[(i * 7 + j * 13 + 5) % 97 for j in range(12)] for i in range(25)]
        corpus = []
        nt = NormalizeTests()
        for hname in hosts:
            for n, p in enumerate(nt.corpus()):
                if n % 12 == 0:
                    corpus.append([hname, p])
                if n % 12 == 6:      # the same kind of profiles with the "beyond this PC" switch: on, and some values that are not even booleans
                    p['hardware']['beyondPc'] = [True, True, 'true', 1, False][(n // 12) % 5]
                    corpus.append([hname, p])
        cls.hosts, cls.seqs, cls.corpus = hosts, seqs, corpus
        res = subprocess.run([NODE, '-e', JS, os.path.join(ROOT, 'src', 'data', 'profileRules.js')],
                             input=json.dumps({'hosts': hosts, 'seqs': seqs, 'corpus': corpus}), capture_output=True, text=True, encoding='utf-8', timeout=120)
        if res.returncode != 0:
            raise RuntimeError(res.stderr)
        cls.js = json.loads(res.stdout)

    def test_fitting_presets_match(self):
        for name, host in self.hosts.items():
            self.assertEqual(self.js['fitting'][name], [p.id for p in pr.fitting_presets(host)], name)

    def test_machines_from_presets_match(self):
        for name, host in self.hosts.items():
            for pre in pr.PRESETS:
                py = pr.profile_from_preset(pre, host)
                js, why = self.js['presets'][name][pre.id]
                self.assertEqual(js, py, f'{name} / {pre.id}')
                self.assertEqual(why, pr.preset_fit_problems(pre, host), f'{name} / {pre.id}')

    def test_random_machines_match(self):
        for name, host in self.hosts.items():
            for k, s in enumerate(self.seqs):
                q = Seq(s)
                py = [pr.random_hardware(q, host), pr.random_hardware(q, host, 'Desktops & workstations')]
                self.assertEqual(self.js['random'][name][k], py, f'{name} / seq {k}')

    def test_limits_off_and_the_machines_it_allows_match(self):
        for name, host in self.hosts.items():
            js_ids, js_host = self.js['off'][name]
            off = pr.limits_off(host)
            self.assertEqual(js_host, off, name)
            self.assertEqual(js_ids, [p.id for p in pr.fitting_presets(off)], name)

    def test_normalize_issues_and_reported_values_match(self):
        import copy
        for k, (hname, p) in enumerate(self.corpus):
            host = self.hosts[hname]
            q = copy.deepcopy(p)
            notes = pr.normalize_profile(q, host)
            js_q, js_notes = self.js['normalized'][k]
            with self.subTest(host=hname, profile=p):
                self.assertEqual(js_q['hardware']['cpuCores'], q['hardware']['cpuCores'])
                self.assertEqual(js_q['hardware']['memoryGb'], q['hardware']['memoryGb'])
                self.assertEqual(js_q['hardware']['webGlRenderer'], q['hardware']['webGlRenderer'])
                self.assertEqual(js_q['hardware']['webGlVendor'], q['hardware']['webGlVendor'])
                self.assertEqual(js_q['resolution'], q['resolution'])
                self.assertEqual(js_q['os'], q['os'])
                self.assertEqual(len(js_notes), len(notes))
                self.assertEqual([i[0] for i in self.js['issues'][k]], [i[0] for i in pr.issues(q, host)])
                self.assertEqual(self.js['reported'][k], [pr.reported_threads(q, host), pr.reported_device_memory(q, host), list(pr.css_screen(q, host))])
                self.assertEqual([c for c, _t in self.js['diffs'][k]], [c for c, _t in pr.host_differences(q, host)])
                self.assertEqual(js_q['hardware'].get('beyondPc') is True, q['hardware'].get('beyondPc') is True)


if __name__ == '__main__':
    unittest.main()

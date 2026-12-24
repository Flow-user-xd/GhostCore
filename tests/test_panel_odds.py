"""Randomize must give ultrawide screens about as often as real PCs have them (fix 9).

Before fix 9 a random profile on a 12-thread / 16 GB / 1080p PC had a 2560x1080 screen in 8 % and a 3440x1440 screen in 3.6 % of the
draws (3 of 8 quick profiles in a row were ultrawide).  Valve's Steam Hardware Survey of August 2026 lists them at 0.67 % and 3.12 % of
Windows primary displays, an audience of gamers.  The weights in profile_rules.py (PANEL_PICK_WEIGHT, OWN_PANEL_PICK_WEIGHT,
RARE_PANEL_PICK_WEIGHT) bring the two to about 0.5 % and 2 %.  The editor still offers every screen: only the randomizer's odds change.
Fix 20 adds 1920x1200 to the rare screens (weight 1): a 16:10 panel, 2.97 % of Windows primary displays in the Steam survey of October
2026, but 18.7 % of random profiles on a typical PC before (every class lists it, three laptop presets own it).
Run: python -m unittest discover -s tests -v   (the node part is skipped without node)
"""
import json
import os
import random
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(__file__))
import profile_rules as pr  # noqa: E402
from test_profile_rules import HOSTS, THIS_PC  # noqa: E402

NODE = shutil.which('node')
ULTRAWIDE = ((2560, 1080), (3440, 1440))


def shares(host):
    """Exact chance that a random profile on `host` gets each screen: the preset is uniform among the ones that fit, the screen is
    drawn from panel_pool."""
    fits = pr.fitting_presets(host)
    out = {}
    for p in fits:
        pool = pr.panel_pool(pr.allowed_panels(pr.GPU_BY_KEY[p.gpu], host), p.panel)
        for x in pool:
            wh = (x['w'], x['h'])
            out[wh] = out.get(wh, 0.0) + 1.0 / len(pool) / len(fits)
    return out


class UltrawideOddsTests(unittest.TestCase):
    def test_exact_odds_on_this_pc(self):
        s = shares(THIS_PC)
        self.assertAlmostEqual(sum(s.values()), 1.0, places=9)
        self.assertLessEqual(s[(2560, 1080)], 0.01)                   # Steam: 0.67 %; was 7.96 %
        self.assertGreaterEqual(s[(2560, 1080)], 0.002)               # still possible
        self.assertLessEqual(s[(3440, 1440)], 0.03)                   # Steam: 3.12 % (gamers); was 3.64 %
        self.assertGreaterEqual(s[(3440, 1440)], 0.01)
        self.assertLessEqual(s[(2560, 1080)] + s[(3440, 1440)], 0.035)    # was 11.6 %
        self.assertEqual(max(s, key=s.get), (1920, 1080))             # the ordinary screen is still the most common

    def test_1920x1200_is_a_few_percent_not_a_fifth(self):                # fix 20
        s = shares(THIS_PC)
        self.assertLessEqual(s[(1920, 1200)], 0.06)                   # Steam, October 2026: 2.97 %; was 18.7 %
        self.assertGreaterEqual(s[(1920, 1200)], 0.02)                # the laptop presets that own it still draw it
        self.assertEqual(max(s, key=s.get), (1920, 1080))
        self.assertGreater(s[(2560, 1440)], 0.18)                     # 1440p keeps its share (Steam: 21.8 %)
        self.assertAlmostEqual(sum(s.values()), 1.0, places=9)

    def test_drawn_profiles_match_the_exact_odds_for_1920x1200(self):   # fix 20
        rng = random.Random(22)
        n, hits = 30000, 0
        for _ in range(n):
            r = pr.random_hardware(rng, THIS_PC)['resolution']
            if (r['width'], r['height']) == (1920, 1200):
                hits += 1
        self.assertGreater(hits / n, 0.025)
        self.assertLess(hits / n, 0.065)                              # was 18.7 %

    def test_ordinary_screens_keep_their_odds_relative_to_each_other(self):
        pool = pr.panel_pool(pr.allowed_panels(pr.GPU_BY_KEY['rtx3060'], THIS_PC), (1920, 1080))
        count = {}
        for x in pool:
            count[(x['w'], x['h'])] = count.get((x['w'], x['h']), 0) + 1
        self.assertEqual(count[(1920, 1080)], 4 * count[(2560, 1440)])    # the preset's own screen: four times as likely (as before)
        self.assertLess(count[(1920, 1200)], count[(2560, 1440)] // 10)   # fix 20: a 16:10 panel, 2.97 % on Steam (was as likely as 1440p)
        self.assertEqual(count[(3840, 2160)], count[(2560, 1440)])
        self.assertLess(count[(2560, 1080)], count[(2560, 1440)] // 10)
        self.assertLess(count[(3440, 1440)], count[(2560, 1440)])

    def test_every_screen_of_the_class_can_still_be_drawn(self):
        for g in pr.GPUS:
            for host in (THIS_PC, HOSTS['big-4k-150% (32 threads, 32 GB)'], None):
                panels = pr.allowed_panels(g, host)
                if not panels:
                    continue
                pool = pr.panel_pool(panels, (panels[0]['w'], panels[0]['h']))
                self.assertEqual({(x['w'], x['h']) for x in pool}, {(x['w'], x['h']) for x in panels}, g.key)

    def test_an_ultrawide_preset_screen_would_still_be_the_likely_one(self):
        pool = pr.panel_pool(pr.allowed_panels(pr.GPU_BY_KEY['rtx3060'], THIS_PC), (3440, 1440))
        mine = sum(1 for x in pool if (x['w'], x['h']) == (3440, 1440))
        self.assertEqual(mine, pr.OWN_PANEL_PICK_WEIGHT)

    def test_drawn_profiles_match_the_exact_odds(self):
        rng = random.Random(21)
        n, wide = 30000, 0
        for _ in range(n):
            r = pr.random_hardware(rng, THIS_PC)['resolution']
            if (r['width'], r['height']) in ULTRAWIDE:
                wide += 1
        self.assertGreater(wide / n, 0.012)
        self.assertLess(wide / n, 0.04)                               # was 11.6 %

    def test_every_screen_is_still_offered_by_the_editor_and_believable_by_hand(self):
        g = pr.GPU_BY_KEY['rtx3060']
        self.assertTrue({(x['w'], x['h']) for x in pr.allowed_panels(g, THIS_PC)} >= set(ULTRAWIDE))
        for wh in ULTRAWIDE:
            hw = pr.profile_from_preset(next(p for p in pr.fitting_presets(THIS_PC) if p.gpu == 'rtx3060'), THIS_PC, panel=wh)
            self.assertEqual((hw['resolution']['width'], hw['resolution']['height']), wh)
            prof = {'os': hw['os'], 'resolution': hw['resolution'], 'hardware': hw['hardware']}
            self.assertEqual(pr.hard_issues(prof, THIS_PC), [])

    def test_the_catalog_for_the_dashboard_carries_the_weights(self):
        pick = pr.catalog_for_js()['panelPick']
        self.assertEqual(pick['normal'], pr.PANEL_PICK_WEIGHT)
        self.assertEqual(pick['own'], pr.OWN_PANEL_PICK_WEIGHT)
        self.assertEqual({(w, h): n for w, h, n in pick['rare']}, pr.RARE_PANEL_PICK_WEIGHT)
        self.assertEqual(set(pr.RARE_PANEL_PICK_WEIGHT), set(ULTRAWIDE) | {(1920, 1200)})


JS = r"""
const R = require(process.argv[1]);
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const out = [];
for (const c of input) {
  const g = R.data.gpus.find(x => x.key === c.gpu);
  out.push(R.panelPool(R.allowedPanels(g, c.host), c.own).map(x => [x.w, x.h]));
}
process.stdout.write(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, 'node is not installed')
class JsMatchesPythonTests(unittest.TestCase):
    def test_the_dashboard_draws_from_the_same_list(self):
        cases = []
        for hname, host in HOSTS.items():
            for g in pr.GPUS:
                for own in ((1920, 1080), (2560, 1440), (3440, 1440)):
                    cases.append({'gpu': g.key, 'host': host, 'own': list(own), 'h': hname})
        res = subprocess.run([NODE, '-e', JS, os.path.join(ROOT, 'src', 'data', 'profileRules.js')],
                             input=json.dumps([{k: v for k, v in c.items() if k != 'h'} for c in cases]),
                             capture_output=True, text=True, encoding='utf-8', timeout=120)
        self.assertEqual(res.returncode, 0, res.stderr)
        got = json.loads(res.stdout)
        self.assertEqual(len(got), len(cases))
        for c, pool in zip(cases, got):
            want = [(x['w'], x['h']) for x in pr.panel_pool(pr.allowed_panels(pr.GPU_BY_KEY[c['gpu']], c['host']), tuple(c['own']))]
            self.assertEqual([tuple(x) for x in pool], want, '%s / %s / %s' % (c['h'], c['gpu'], c['own']))


if __name__ == '__main__':
    unittest.main()

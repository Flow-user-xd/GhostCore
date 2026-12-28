"""Fix 18: every row of the profile list shows the profile's WebRTC mode (and no longer the "#Chrome" tag).

The list helpers (GC_WEBRTC_TEXT, gcWebrtcInfo, gcRowTags, gcProfileMatches) are cut out of app.js and run in node with the real
src/data/profileRules.js, so what is tested is the code the dashboard runs.  The real page is checked by tests/webrtc_editor_check.py
(needs Playwright and a Chromium).  Needs `node`; skipped without it.
Run: python -m unittest discover -s tests -v"""
import json
import os
import re
import shutil
import subprocess
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
NODE = shutil.which('node')


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


def _helpers():
    src = _read('app.js')
    start = src.index('const GC_WEBRTC_TEXT')
    end = src.index('function renderProfileView()')
    return re.search(r'^ *const gcGroupOf = .*$', src, re.M)[0] + '\n' + src[start:end]


PROFILES = [
    {'name': 'legacy', 'tags': ['Custom', 'Chrome'], 'proxy': {'webrtc': 'Proxy IP'}},
    {'name': 'nothing', 'tags': ['Randomized', 'Chrome']},
    {'name': 'public', 'tags': ['Custom', 'Chrome'], 'proxy': {'webrtc': 'Chrome'}},
    {'name': 'off', 'tags': ['Bulk', 'Windows'], 'proxy': {'webrtc': 'Disabled'}, 'group': 'Shops Berlin', 'notes': 'Ask Ina\nabout the login'},
    {'name': 'proxied', 'tags': [' chrome ', 'x'], 'proxy': {'enabled': True, 'ip': '1.2.3.4', 'port': '1080', 'webrtc': 'Chrome'}},
    {'name': 'plain', 'os': 'Windows 11', 'browser': 'Chrome 158', 'proxy': {'ip': '9.9.9.9'}},
]
JS = r"""
const R = require(process.argv[1]);
function gcR() { return R; }
%s
const profiles = JSON.parse(process.argv[2]);
const out = { info: profiles.map(gcWebrtcInfo), tags: profiles.map(gcRowTags), text: GC_WEBRTC_TEXT,
              hits: {} };
for (const q of JSON.parse(process.argv[3])) out.hits[q] = profiles.filter(p => gcProfileMatches(p, q)).map(p => p.name);
process.stdout.write(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, 'node is not installed')
class ListHelpers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        queries = ['', 'webrtc', 'public ip', 'engine', 'disable', 'chrome', 'custom', '1.2.3.4', 'nomatch', 'shops', 'about the']
        res = subprocess.run([NODE, '-e', JS % _helpers(), os.path.join(ROOT, 'src', 'data', 'profileRules.js'), json.dumps(PROFILES), json.dumps(queries)],
                             capture_output=True, text=True, encoding='utf-8', timeout=60)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_each_profile_shows_the_mode_the_editor_would_open_with(self):
        got = [(i['mode'], i['label']) for i in self.out['info']]
        self.assertEqual(got, [('Engine', 'Engine default'), ('Engine', 'Engine default'), ('Chrome', 'Public IP only'),
                               ('Disabled', 'Disable WebRTC'), ('Chrome', 'Public IP only'), ('Engine', 'Engine default')])

    def test_the_words_are_the_ones_of_the_dropdown_in_the_editor(self):
        options = re.findall(r'<option value="(Engine|Chrome|Disabled)" \$\{rtc === \'\w+\' \? \'selected\' : \'\'\}>([^<]+)</option>', _read('app.js'))
        self.assertEqual(len(options), 3)
        self.assertEqual({k: v for k, v in options}, {k: v[0] for k, v in self.out['text'].items()})

    def test_the_chrome_tag_is_not_listed_but_the_others_are(self):
        self.assertEqual(self.out['tags'], [['Custom'], ['Randomized'], ['Custom'], ['Bulk', 'Windows'], ['x'], []])

    def test_the_hover_text_names_the_mode_and_the_proxy_rule_only_for_a_proxied_profile(self):
        titles = [i['title'] for i in self.out['info']]
        for t, label in zip(titles, ['Engine default', 'Engine default', 'Public IP only', 'Disable WebRTC', 'Public IP only', 'Engine default']):
            self.assertTrue(t.startswith('WebRTC: ' + label + '.'), t)
        self.assertEqual([('skip the proxy' in t) for t in titles], [False, False, False, False, True, False])

    def test_the_search_finds_profiles_by_their_webrtc_words(self):
        h = self.out['hits']
        self.assertEqual(h[''], [p['name'] for p in PROFILES])
        self.assertEqual(h['webrtc'], [p['name'] for p in PROFILES])
        self.assertEqual(h['public ip'], ['public', 'proxied'])
        self.assertEqual(h['engine'], ['legacy', 'nothing', 'plain'])
        self.assertEqual(h['disable'], ['off'])
        self.assertEqual(h['chrome'], ['legacy', 'nothing', 'public', 'proxied', 'plain'])  # the tag is still searchable, and the browser name
        self.assertEqual(h['custom'], ['legacy', 'public'])
        self.assertEqual(h['1.2.3.4'], ['proxied'])
        self.assertEqual(h['nomatch'], [])

    def test_the_search_finds_groups_and_notes(self):
        self.assertEqual((self.out['hits']['shops'], self.out['hits']['about the']), (['off'], ['off']))


class WiredIntoTheDashboard(unittest.TestCase):
    def test_the_row_uses_the_helpers_and_the_list_and_select_all_share_one_search_rule(self):
        src = _read('app.js')
        self.assertIn('gcRowTags(p).map(', src)
        self.assertNotIn("(p.tags || []).map(t => `<span class=\"gc-chip\">", src)
        self.assertIn('class="gc-chip gc-chip-rtc"', src)
        self.assertEqual(len(re.findall(r'gcProfileMatches\(p, q\)', src)), 2, 'its definition, and gcShownProfiles')
        self.assertIn('const filtered = gcShownProfiles()', src)
        self.assertIn('choose(gcShownProfiles(), selectAllCb.checked)', src)
        self.assertIn('.gc-chip-rtc', _read('index.css'))


if __name__ == '__main__':
    unittest.main()

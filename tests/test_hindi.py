"""src/data/hindi.js: the dashboard in Hindi.  The page itself is looked at by tests/look_and_keys_check.py.
Run: python -m unittest tests.test_hindi -v          (needs Node)"""
import html
import json
import os
import re
import shutil
import subprocess
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
NODE = shutil.which('node')
# Texts the page puts together out of pieces, so they do not stand in one place of a source file
PUT_TOGETHER = {'WebRTC · Public IP only', 'WebRTC · Engine default', 'Without pictures', 'total ·', 'working ·', 'By group', 'Go to Profiles', 'Go to Proxies', 'Go to Settings', 'Dark look', 'Light look',
                'One browser is open and will be closed.', 'Hide', 'Bring the open window forward', 'launch', "RAM Memory (this PC's size)",
                'They go into the recycle bin with everything: settings, cookies and logins. For 30 days you can bring them back (⋯, Recycle bin).',
                'Erase them for good now, with everything their browsers stored: cookies, logins, history. This cannot be undone.',
                'This proxy needs a login. Started this way the browser asks for the user name and password in a window.',
                'GhostCore runs in a window of its own. It ends when that window is closed, or here. Closing this page ends nothing.'}
# ... and long ones: at least their beginning stands there
BEGINNING = ('GhostCore keeps copies of your lists for two weeks, but on the same disk.',)


def source():
    out = []
    for name in ('app.js', 'rabbit.js', 'api.py', 'data_saver.py', 'places.py', os.path.join('src', 'data', 'proxyLine.js')):
        with open(os.path.join(ROOT, name), encoding='utf-8') as f:
            out.append(f.read())
    return re.sub(r'\s+', ' ', html.unescape('\n'.join(out).replace("\\'", "'").replace('\\n', ' ')))


@unittest.skipUnless(NODE, 'Node is not installed')
class Hindi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        script = "const h = require(process.argv[1]); process.stdout.write(JSON.stringify({ texts: h.TEXTS, said: JSON.parse(process.argv[2]).map(([t, hint]) => h.say(t, hint)) }));"
        cls.asked = [
            ('Launch', False, 'खोलें'), ('  Launch \n', False, 'खोलें'), ('1 profile', False, '1 प्रोफ़ाइल'), ('12 profiles', False, '12 प्रोफ़ाइलें'), ('used 5 min ago', False, '5 मिनट पहले इस्तेमाल हुई'),
            ('NVIDIA GeForce RTX 4090 — needs 12+ threads, this PC has 2', False, 'NVIDIA GeForce RTX 4090 — 12+ थ्रेड चाहिए, इस PC में 2 हैं'), ('Cookies of "Launch"', False, '"Launch" की कुकीज़'),
            ('"Shop" was not started: The recycle bin is empty.', False, '"Shop" नहीं खुली: रीसायकल बिन ख़ाली है।'), ('Not saved: disk full', False, 'सेव नहीं हुआ: disk full'),
            ('Select Alpha', True, 'Alpha चुनें'), ('Select Alpha', False, ''), ('A sentence nobody translated.', False, ''), ('1920 x 1080', False, ''), ('', False, ''), ('constructor', False, ''), ('x' * 5000, False, ''),
            ('Alpha shop', False, ''), ('Germany (3 free)', False, 'Germany (3 ख़ाली)'),
        ]
        run = subprocess.run([NODE, '-e', script, os.path.join(ROOT, 'src', 'data', 'hindi.js'), json.dumps([a[:2] for a in cls.asked])], capture_output=True, text=True, encoding='utf-8', timeout=60)
        assert run.returncode == 0, run.stderr
        got = json.loads(run.stdout)
        cls.texts, cls.said = got['texts'], got['said']

    def test_what_it_says(self):
        for (text, _, want), said in zip(self.asked, self.said):
            self.assertEqual(said, want, text[:60])

    def test_every_entry_still_stands_on_the_page(self):
        """Whoever changes an English text finds out here that it has a Hindi one."""
        page = source()
        gone = [t for t in self.texts if t not in PUT_TOGETHER and t not in page and not t.startswith(BEGINNING)]
        self.assertEqual(gone, [])
        for words in BEGINNING:
            self.assertIn(words, page)

    def test_every_translation_is_one(self):
        for english, hindi in self.texts.items():
            self.assertRegex(hindi, r'[\u0900-\u097f]', english)
            self.assertNotIn(hindi, self.texts, 'its own Hindi would be translated once more')
            self.assertEqual(re.findall(r'[⚙✓💻🎮🎨🌐⚡📍🧩➕👯🎲🌟]|https?://\S+|\d+\. ', english)[:1], re.findall(r'[⚙✓💻🎮🎨🌐⚡📍🧩➕👯🎲🌟]|https?://\S+|\d+\. ', hindi)[:1], english)
            self.assertEqual(english.endswith('…'), hindi.endswith('…'), english)
            self.assertNotRegex(hindi, r'<|>|\{|\}', english)

    def test_the_page_loads_it_before_it_draws_anything(self):
        with open(os.path.join(ROOT, 'index.html'), encoding='utf-8') as f:
            page = f.read()
        self.assertLess(page.index('src/data/hindi.js'), page.index('app.js'))


if __name__ == '__main__':
    unittest.main()

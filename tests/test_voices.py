"""The voices for reading aloud (speechSynthesis): Chrome's network voices in every profile, and the Windows voices of the profile's language instead of this PC's own.

The browser tests load GhostCore's extension as a profile gets it.  This PC's voices are played by a second extension, because a Chromium on Linux has none.
Run: python -m unittest tests.test_voices -v"""
import asyncio
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

from tests.page_script import ARGS, CHROMIUM, RENDERER, VENDOR, need_browser, read, se

import cdp_client
import cdp_supervisor
import check_rules
import geo_lookup
import host_info
import voices

US = voices.windows_voices('en-US')
GERMAN = ['Microsoft Hedda - German (Germany)', 'Microsoft Katja - German (Germany)', 'Microsoft Stefan - German (Germany)']


class Names(unittest.TestCase):
    def test_chromes_network_voices(self):
        self.assertEqual((len(voices.GOOGLE), len({n for n, _l in voices.GOOGLE})), (19, 19))
        self.assertEqual(voices.GOOGLE[0], ('Google Deutsch', 'de-DE'))
        self.assertEqual(voices.GOOGLE[-1], ('Google 國語（臺灣）', 'zh-TW'))

    def test_windows_voices(self):
        self.assertEqual([n for n, _l in US], ['Microsoft David - English (United States)', 'Microsoft Mark - English (United States)', 'Microsoft Zira - English (United States)'])
        names = [n for tag in voices._WINDOWS for n, _l in voices.windows_voices(tag)]
        self.assertEqual(len(names), len(set(names)))
        for tag in voices._WINDOWS:
            alphabetical = [n for n, _l in voices.windows_voices(tag)]
            self.assertEqual(alphabetical, sorted(alphabetical), 'the order of the registry')
        self.assertEqual(voices.windows_voices('sv-SE'), [('Microsoft Bengt - Swedish', 'sv-SE')], 'written as Windows writes it')

    def test_languages(self):
        for tag, language in (('de-AT', 'de-DE'), ('de', 'de-DE'), ('es-AR', 'es-MX'), ('es-ES', 'es-ES'), ('es', 'es-MX'), ('pt-PT', 'pt-PT'), ('pt-BR;q=0.9', 'pt-BR'), ('zh-Hant-TW', 'zh-TW'),
                              ('zh-Hant', 'zh-TW'), ('zh', 'zh-CN'), ('en-NZ', 'en-GB'), ('en-PH', 'en-US'), ('en', 'en-US'), ('nn-NO', 'nb-NO'), ('fr-LU', 'fr-FR'), ('fr-CA', 'fr-CA'),
                              ('lt-LT', ''), ('uk-UA', ''), ('', ''), (None, '')):
            self.assertEqual(voices._language(tag), language, tag)

    def test_every_country_a_proxy_can_be_in_has_an_answer(self):
        for code in list(geo_lookup._ENGLISH) + list(geo_lookup._NATIONAL):
            tag = geo_lookup.languages_for(code)[0]
            offered, shown = voices.for_profile(tag, US)
            self.assertEqual([o[0] for o in offered][-19:], [n for n, _l in voices.GOOGLE], code)
            if shown:
                self.assertEqual({l.split('-')[0] for n, l, _r in offered if n in shown}, {tag.split('-')[0]}, code)


class WhatAProfileGets(unittest.TestCase):
    def names(self, tag, own):
        offered, shown = voices.for_profile(tag, own)
        return [name for name, _language, network in offered if not network], shown

    def test_voices_that_fit_stay_as_they_are(self):
        for tag, own in (('en-US', US), ('en-GB', US), ('en-IN', US), ('en-IN', voices.windows_voices('en-IN') + US), ('lt-LT', US), ('', US), ('de-DE', voices.windows_voices('de-DE')),
                         ('de-CH', voices.windows_voices('de-DE') + US)):
            self.assertEqual(self.names(tag, own), ([], None), (tag, own))

    def test_a_german_profile_on_an_american_windows(self):
        self.assertEqual(self.names('de-DE', US), (GERMAN, GERMAN))
        self.assertEqual(self.names('de-DE', US + voices.windows_voices('de-DE')), ([], GERMAN), 'what this PC has is not offered twice, only put first')

    def test_an_american_profile_on_a_german_windows(self):
        names = [n for n, _l in US]
        self.assertEqual(self.names('en-US', voices.windows_voices('de-DE')), (names, names))
        self.assertEqual(self.names('uk-UA', voices.windows_voices('de-DE')), (names, names), 'a Windows in a language without voices has the English ones')
        self.assertEqual(self.names('en-US', US + voices.windows_voices('hi-IN')), ([], names))

    def test_a_pc_without_voices_or_one_nobody_could_ask(self):
        self.assertEqual(self.names('de-DE', []), (GERMAN, None), 'there is nothing to hide')
        self.assertEqual(self.names('de-DE', None), ([], None))

    def test_what_the_extension_is_told(self):
        entry = voices.manifest_entry(voices.for_profile('de-DE', US)[0])['voices']
        self.assertEqual((len(entry), entry[0]['voice_name'], entry[0]['remote'], entry[3]['voice_name'], entry[3]['remote']), (22, GERMAN[0], False, 'Google Deutsch', True))
        for v in entry:
            self.assertIn('end', v['event_types'], 'without it the browser goes on with the next text at once')
            self.assertLessEqual(set(v['event_types']), {'start', 'end', 'word', 'sentence', 'marker', 'error'}, 'another word, and the browser refuses the whole extension')
            self.assertTrue(v['voice_name'] and v['lang'])

    def test_the_folder_of_a_profile(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch('sys.stdout'):
            for own, count, shown in ((US, 22, GERMAN), (voices.windows_voices('de-DE'), 19, None), (None, 19, None)):
                with mock.patch.object(host_info, 'installed_voices', lambda: own):
                    ext = se.prepare_profile_extension('p', folder, VENDOR, RENDERER, 8, 16, accept_language='de-DE,de;q=0.9')
                manifest, script, config = (read(ext, name) for name in ('manifest.json', 'inject.js', 'config.js'))
                self.assertEqual(len(json.loads(manifest)['tts_engine']['voices']), count)
                self.assertEqual('getVoices: f =>' in script, bool(shown), 'the page script has the functions only when something has to be hidden')
                self.assertEqual('"voices": null' in config, not shown)


class FakeKey:
    def __init__(self, tree):
        self.tree = tree

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def fake_registry(tree):
    """winreg with this content: {'HKLM': {'SOFTWARE\\...': {'values': {...}, 'keys': [...]}}}"""
    def open_key(root, path, *_access):
        where, path = (root.tree if isinstance(root, FakeKey) else (root, '')), path
        full = (where[0], (where[1] + '\\' if where[1] else '') + path)
        if not any(p == full[1] or p.startswith(full[1] + '\\') for p in tree.get(full[0], {})):
            raise FileNotFoundError(2, 'not there')
        return FakeKey(full)

    def children(key):
        root, path = key.tree
        out = []
        for p in tree[root]:
            if p.startswith(path + '\\') and p[len(path) + 1:].split('\\')[0] not in out:
                out.append(p[len(path) + 1:].split('\\')[0])
        return out

    def value(key, name):
        found = tree[key.tree[0]].get(key.tree[1], {})
        if name not in found:
            raise FileNotFoundError(2, 'not there')
        return found[name], 1
    return types.SimpleNamespace(HKEY_LOCAL_MACHINE='HKLM', HKEY_CURRENT_USER='HKCU', KEY_READ=1, KEY_WOW64_64KEY=256, OpenKey=open_key, QueryInfoKey=lambda key: (len(children(key)), 0, 0),
                                 EnumKey=lambda key, n: children(key)[n], QueryValueEx=value)


ONECORE, SAPI = r'SOFTWARE\Microsoft\Speech_OneCore\Voices', r'SOFTWARE\Microsoft\Speech\Voices'


def token(place, name, text, language):
    return {f'{place}\\Tokens\\{name}': {'': text}, f'{place}\\Tokens\\{name}\\Attributes': {'Language': language}}


class ThisPc(unittest.TestCase):
    def read(self, machine, person=None):
        with mock.patch.dict(sys.modules, winreg=fake_registry({'HKLM': machine, 'HKCU': person or {}})):
            return host_info.installed_voices()

    OWN = {**token(ONECORE, 'MSTTS_V110_deDE_KatjaM', 'Microsoft Katja - German (Germany)', '407'), **token(ONECORE, 'MSTTS_V110_enUS_DavidM', 'Microsoft David - English (United States)', '409'),
           **token(ONECORE, 'MSTTS_V110_enUS_ZiraM', 'Microsoft Zira - English (United States)', '409;9'), **token(SAPI, 'TTS_MS_EN-US_ZIRA_11.0', 'Microsoft Zira Desktop - English (United States)', '409')}

    def test_the_newer_place_and_the_default_voice_first(self):
        self.assertEqual(self.read(self.OWN), [('Microsoft Katja - German (Germany)', 'de-DE'), ('Microsoft David - English (United States)', 'en-US'), ('Microsoft Zira - English (United States)', 'en-US')])
        chosen = {ONECORE: {'DefaultTokenId': 'HKEY_LOCAL_MACHINE\\' + ONECORE + r'\Tokens\MSTTS_V110_enUS_ZiraM'}}
        self.assertEqual([n.split()[1] for n, _l in self.read(self.OWN, chosen)], ['Zira', 'Katja', 'David'])

    def test_an_older_windows_and_none(self):
        old = {k: v for k, v in self.OWN.items() if k.startswith(SAPI)}
        self.assertEqual(self.read(old), [('Microsoft Zira Desktop - English (United States)', 'en-US')])
        self.assertIsNone(self.read({}))

    def test_a_voice_with_strange_entries(self):
        strange = {**token(ONECORE, 'A', 'Odd one', 'zz'), **token(ONECORE, 'B', 'Unknown language', 'FFFF'), **token(ONECORE, 'C', '', '409')}
        self.assertEqual(self.read(strange), [('Odd one', ''), ('Unknown language', '')])

    @unittest.skipUnless(sys.platform == 'win32', 'the registry of Windows')
    def test_the_real_registry(self):
        found = host_info.installed_voices()
        self.assertTrue(found is None or all(name and isinstance(language, str) for name, language in found), found)


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class Speaking(unittest.TestCase):
    """background.js with a made-up browser around it: who speaks, and when the page's text ends."""

    JS = r"""
    const vm = require('vm'), fs = require('fs'), on = {}, log = [], timers = new Map(); let ids = 0, now = 1000, speaking = null;
    const event = name => ({ addListener: f => { (on[name] = on[name] || []).push(f); } }), fire = (name, ...a) => (on[name] || []).forEach(f => f(...a));
    const input = JSON.parse(fs.readFileSync(0, 'utf8'));
    const self = {}, navigator = { onLine: input.online !== false };
    const chrome = { runtime: { id: 'x' }, webNavigation: { onBeforeNavigate: event('before'), onCommitted: event('committed') }, webRequest: { onAuthRequired: event('auth') },
      tabs: { update: () => Promise.resolve(), onRemoved: event('removed'), query: (q, f) => f([{ id: 7 }]) },
      tts: { getVoices: f => f(input.voices.filter(v => !v.extensionId || now >= (input.listed || 0))), speak: (text, o, done) => { speaking = o; log.push(['heard', text, o.voiceName, o.rate, o.pitch, o.volume, o.enqueue]); done(); }, stop: () => log.push(['silence']) },
      ttsEngine: { onSpeak: event('speak'), onStop: event('stop'), onPause: event('pause'), onResume: event('resume') } };
    const setTimeout_ = (f, ms, ...a) => { timers.set(++ids, { f: () => f(...a), at: now + ms }); return ids; }, clearTimeout_ = id => timers.delete(id);
    const pass = ms => { now += ms; for (const [id, t] of [...timers]) if (t.at <= now) { timers.delete(id); t.f(); } };
    vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), { self, navigator, chrome, importScripts() {}, fetch: () => Promise.resolve(), console, setTimeout: setTimeout_, clearTimeout: clearTimeout_, Date: { now: () => now } });
    for (const [what, ...a] of input.steps) {
      if (what === 'speak') fire('speak', a[0], a[1], e => log.push([e.type, e.charIndex]));
      else if (what === 'pass') pass(a[0]);
      else if (what === 'event') speaking.onEvent({ type: a[0] });
      else if (what === 'there') log.push(self.voicesAreThere === true);
      else fire(what, ...a);
      log.push('-');
    }
    console.log(JSON.stringify(log));
    """

    def run_steps(self, own, *steps, **more):
        ask = [{'voiceName': n, 'lang': l} for n, l in own] + [{'voiceName': 'Google Deutsch', 'lang': 'de-DE', 'extensionId': 'x'}]
        run = subprocess.run(['node', '-e', self.JS, os.path.join(se.EXTENSION_TEMPLATE_DIR, 'background.js')], input=json.dumps({'voices': ask, 'steps': steps, **more}), capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr[:800])
        out, part = [], []
        for x in json.loads(run.stdout):
            if x == '-':
                out.append(part)
                part = []
            else:
                part.append(x)
        return out

    def test_a_voice_of_this_pc_reads_once_the_pages_text_has_ended(self):
        out = self.run_steps(US, ['speak', 'Hello there', {'lang': 'en-US', 'voiceName': 'Google US English', 'rate': 1.5, 'pitch': 0, 'volume': 0.5}])
        self.assertEqual(out[0], [['start', 0], ['end', 11], ['heard', 'Hello there', US[0][0], 1.5, 0, 0.5, True]])

    def test_the_voice_that_fits_best(self):
        own = US + voices.windows_voices('en-GB') + voices.windows_voices('de-DE')
        for lang, name in (('en-GB', 'George'), ('de-AT', 'Hedda'), ('de-DE', 'Hedda'), ('en-AU', 'David'), ('ja-JP', 'David'), (None, 'David')):
            said = self.run_steps(own, ['speak', 'x', {'lang': lang}])[0][-1]
            self.assertIn(f'Microsoft {name} ', said[2], lang)
            self.assertEqual(said[3:6], [1, 1, 1])

    def test_a_text_without_volume_takes_its_time(self):
        out = self.run_steps(US, ['speak', 'x' * 100, {'volume': 0}], ['pass', 6000], ['pass', 800], ['pass', 60000])
        self.assertEqual(out, [[['start', 0]], [], [['end', 100]], []])
        fast = self.run_steps(US, ['speak', 'x' * 100, {'volume': 0, 'rate': 2}], ['pass', 3500])
        self.assertEqual(fast[1], [['end', 100]])

    def test_without_any_voice_nothing_is_heard_and_nothing_hangs(self):
        self.assertEqual(self.run_steps([], ['speak', 'word', {}], ['pass', 1000]), [[['start', 0]], [['end', 4]]])
        self.assertEqual(self.run_steps(US, ['speak', '  ', {}], ['pass', 1000]), [[['start', 0]], [['end', 2]]])

    def test_stop_and_pause(self):
        self.assertEqual(self.run_steps(US, ['speak', 'x' * 10, {'volume': 0}], ['stop'], ['pass', 60000]), [[['start', 0]], [], []])
        out = self.run_steps(US, ['speak', 'x' * 10, {'volume': 0}], ['pass', 500], ['pause'], ['pass', 60000], ['resume'], ['resume'], ['pass', 300], ['pass', 100])
        self.assertEqual(out[1:], [[], [], [], [], [], [], [['end', 10]]])

    def test_it_says_when_the_browser_has_its_voices(self):
        """The supervisor holds the first page until then."""
        wait = [['there']] + [x for _n in range(9) for x in (['pass', 10], ['there'])]
        said = [part for part in self.run_steps(US, *wait, listed=1050) if part]
        self.assertEqual(said, [[False]] * 5 + [[True]] * 5)
        self.assertEqual(self.run_steps(US, ['there'], listed=10 ** 9, online=False), [[True]], 'without a network the browser does not list network voices')
        self.assertEqual(self.run_steps(US, *([['pass', 10]] * 305), ['there'], listed=10 ** 9)[-1], [True], 'it does not go on asking for ever')

    def test_a_page_that_is_closed_or_left_falls_silent(self):
        go = {'frameId': 0, 'tabId': 7}
        for step, silent in ((['removed', 7], True), (['removed', 8], False), (['committed', go], True), (['committed', dict(go, tabId=9)], False), (['committed', dict(go, frameId=3)], False)):
            self.assertEqual(self.run_steps(US, ['speak', 'x', {}], step)[1], [['silence']] if silent else [], step)
        self.assertEqual(self.run_steps(US, ['speak', 'x', {}], ['event', 'end'], ['removed', 7])[2], [], 'it had ended already')


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = (b'<!doctype html><title>t</title><script>window.seen = [speechSynthesis.getVoices().length]; speechSynthesis.addEventListener("voiceschanged", () => { seen.push(speechSynthesis.getVoices().length); '
                b'if (seen.length === 2) fetch("/saw?" + seen[1]); });'
                b'</script><button>go</button><iframe srcdoc="x"></iframe><iframe sandbox="allow-same-origin" srcdoc="x"></iframe>')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:                                    # (the browser has gone in the meantime)
            pass

    def log_message(self, *a):
        pass


LIST = r"""(W) => { const list = W.speechSynthesis.getVoices(), clone = v => { try { structuredClone(v); return 'cloned'; } catch (e) { return e.name; } };
  return { voices: list.map(v => [v.name, v.lang, v.localService, v.default, v.voiceURI === v.name]), array: list instanceof W.Array && Array.isArray(list), fresh: list !== W.speechSynthesis.getVoices(),
    same: list.length ? list[0] === W.speechSynthesis.getVoices()[0] : null, real: list.every(v => v instanceof W.SpeechSynthesisVoice && Object.prototype.toString.call(v) === '[object SpeechSynthesisVoice]'),
    clone: list.length ? clone(list[0]) : '', own: list.length ? Object.getOwnPropertyNames(list[0]) : null }; }"""
LOOK = r"""() => { const P = SpeechSynthesis.prototype, V = SpeechSynthesisVoice.prototype, d = Object.getOwnPropertyDescriptor(P, 'getVoices'), g = Object.getOwnPropertyDescriptor(V, 'default');
  const fails = f => { try { f(); return 'no error'; } catch (e) { return [e.name, e.message, String(e.stack).split('\n').length, String(e.stack).includes('chrome-extension')]; } };
  const text = f => [Function.prototype.toString.call(f), f.name, f.length, Object.getOwnPropertyNames(f).sort().join(), 'prototype' in f, Object.getPrototypeOf(f) === Function.prototype];
  return { getVoices: text(d.value), flags: [d.writable, d.enumerable, d.configurable], getter: text(g.get), getterFlags: [g.enumerable, g.configurable, g.set === undefined],
    wrong: fails(() => d.value.call({})), wrongVoice: fails(() => g.get.call({})), made: fails(() => new d.value()), sub: fails(() => { class X extends d.value {} }), keys: Object.getOwnPropertyNames(P).join() + Object.getOwnPropertyNames(V).join() }; }"""
SPEAK = r"""([name, volume, then]) => new Promise(done => { const out = [], u = new SpeechSynthesisUtterance('Good morning.'), t = performance.now(); u.voice = speechSynthesis.getVoices().find(v => v.name === name);
  u.volume = volume; for (const e of ['start', 'end', 'error']) u.addEventListener(e, x => { out.push([e, x.error || '', Math.round(performance.now() - t)]); if (e === 'start' && then) speechSynthesis[then]();
    if (e !== 'start') done(out); }); speechSynthesis.speak(u); setTimeout(() => done(out), 8000); })"""


class InTheBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sync_playwright = need_browser()
        cls.dir = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.dir, True)
        cls.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Site)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        cls.own = os.path.join(cls.dir, 'own')                                     # plays the voices of Windows
        os.makedirs(cls.own)
        with open(os.path.join(cls.own, 'manifest.json'), 'w', encoding='utf-8') as f:
            json.dump({'manifest_version': 3, 'name': 'own', 'version': '1.0', 'permissions': ['ttsEngine'], 'background': {'service_worker': 'b.js'},
                       'tts_engine': voices.manifest_entry([(n, l, False) for n, l in US])}, f)
        with open(os.path.join(cls.own, 'b.js'), 'w', encoding='utf-8') as f:
            f.write("chrome.ttsEngine.onSpeak.addListener((t, o, s) => { s({ type: 'start', charIndex: 0 }); s({ type: 'end', charIndex: t.length }); }); chrome.ttsEngine.onStop.addListener(() => {});")

    def open(self, languages, own, with_own=True):
        """A page in a browser with the extension of a profile in these languages, on a PC with these voices."""
        folder = tempfile.mkdtemp(dir=self.dir)
        with mock.patch.object(host_info, 'installed_voices', lambda: own), mock.patch('sys.stdout'):
            ext = se.prepare_profile_extension('p', folder, VENDOR, RENDERER, 8, 16, accept_language=languages)
        loaded = ','.join([ext] + ([self.own] if with_own else []))
        ctx = self.pw.chromium.launch_persistent_context(folder, executable_path=CHROMIUM, headless=False, ignore_default_args=['--disable-extensions'],
                                                         args=ARGS + ['--headless=new', '--load-extension=' + loaded, '--disable-features=DisableLoadExtensionCommandLineSwitch'])
        self.addCleanup(ctx.close)
        worker = next((w for w in ctx.service_workers if w.url.endswith('_background.js')), None) or ctx.wait_for_event('serviceworker', lambda w: w.url.endswith('_background.js'))
        worker.evaluate("""async n => { for (let i = 0; i < 1000; i++) { if (self.voicesAreThere === true && new Set((await chrome.tts.getVoices()).map(v => v.extensionId)).size === n) return;
            await new Promise(r => setTimeout(r, 10)); } }""", 2 if with_own else 1)                   # (GhostCore holds the first page until then, see TheFirstPage)
        page = ctx.new_page()
        page.goto(f'http://127.0.0.1:{self.server.server_address[1]}/')
        page.wait_for_function('() => [window, frames[0], frames[1]].map(w => w.speechSynthesis.getVoices().length).every(n => n)')          # (each frame asks for itself)
        page.wait_for_timeout(700)
        return page

    def test_an_ordinary_profile_has_chromes_list_and_an_untouched_browser(self):
        page = self.open('en-US,en;q=0.9', US)
        got = page.evaluate(f'({LIST})(window)')
        names = [v[0] for v in got['voices']]
        self.assertEqual(sorted(names), sorted([n for n, _l in US] + [n for n, _l in voices.GOOGLE]))
        self.assertEqual([v[:3] for v in got['voices'] if not v[2]], [[n, l, False] for n, l in voices.GOOGLE], 'in the order of Chrome')
        self.assertEqual([v[3] for v in got['voices']], [True] + [False] * 21)
        look = page.evaluate(f'({LOOK})()')
        self.assertEqual(look['getVoices'][0], 'function getVoices() { [native code] }')
        self.assertEqual(page.evaluate(SPEAK, ['Google US English', 0, ''])[0][0], 'start')

    def test_a_german_profile_shows_german_voices_and_not_those_of_this_pc(self):
        page = self.open('de-DE,de;q=0.9', US)
        wanted = [[n, 'de-DE', True, n == GERMAN[0], True] for n in GERMAN] + [[n, l, False, False, True] for n, l in voices.GOOGLE]
        for W in ('window', 'frames[0]', 'frames[1]'):
            got = page.evaluate(f'({LIST})({W})')
            self.assertEqual(got['voices'], wanted, W)
            self.assertEqual({k: got[k] for k in ('array', 'fresh', 'same', 'real', 'clone', 'own')}, {'array': True, 'fresh': True, 'same': True, 'real': True, 'clone': 'DataCloneError', 'own': []}, W)
        self.assertEqual(page.evaluate("speechSynthesis.getVoices().filter(v => /David|Zira|Mark/.test(v.name)).length"), 0)
        self.assertNotIn(True, [n in (3, 25) for n in page.evaluate('seen')], 'not even for a moment')

    def test_the_two_functions_look_like_the_browsers_own(self):
        plain, covered = self.open('en-US,en;q=0.9', US).evaluate(f'({LOOK})()'), self.open('de-DE,de;q=0.9', US).evaluate(f'({LOOK})()')
        self.assertEqual(covered, plain)

    def test_speaking(self):
        page = self.open('de-DE,de;q=0.9', US)
        page.click('button')
        for name in (GERMAN[1], 'Google Deutsch'):
            out = page.evaluate(SPEAK, [name, 0, ''])
            self.assertEqual([e[0] for e in out], ['start', 'end'], out)
            self.assertGreater(out[1][2] - out[0][2], 600, 'it takes the time it would take')
        out = page.evaluate(SPEAK, ['Google Deutsch', 0, 'cancel'])
        self.assertEqual([e[:2] for e in out], [['start', ''], ['error', 'interrupted']])
        self.assertEqual([e[0] for e in page.evaluate(SPEAK, [GERMAN[0], 1, ''])], ['start', 'end'])


class TheFirstPage(unittest.TestCase):
    """A page asks for the list once.  The first page of a start must not ask before the extension's service worker is there, or it goes without its voices until it is closed."""

    def first_list(self, patience=cdp_supervisor.VOICES_SECONDS):
        """How many voices the first page of a fresh start is told about at first, when the service worker comes a second late; and the seconds until the page asks."""
        need_browser()
        folder, saw, real = tempfile.mkdtemp(prefix='gc_first_'), [], cdp_supervisor.CdpSupervisor._on_attached

        async def late(line, p):
            if (p.get('targetInfo') or {}).get('url', '').startswith('chrome-extension://'):
                await asyncio.sleep(1.0)
            await real(line, p)

        class Page(Site):
            def do_GET(self):
                if self.path.startswith('/saw?'):
                    saw.append(int(self.path[5:]))
                super().do_GET()
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Page)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        engine, details = os.path.join(folder, 'chrome.sh'), {}
        with open(engine, 'w', encoding='utf-8') as f:
            f.write(f'#!/bin/sh\nexec "{CHROMIUM}" --no-sandbox --headless=new --disable-gpu "$@"\n')
        os.chmod(engine, 0o755)
        try:
            with mock.patch('sys.stdout'), mock.patch.object(cdp_supervisor.CdpSupervisor, '_on_attached', late), mock.patch.object(cdp_supervisor, 'VOICES_SECONDS', patience):
                pid = se.launch_stealth_profile('v1', 'v1', 1920, 1080, '', '', cpu_cores=8, memory_gb=16, webgl_vendor=VENDOR, webgl_renderer=RENDERER, url=f'http://127.0.0.1:{server.server_address[1]}/', wait=True,
                                                details=details, engine=engine, profiles_dir=folder, keep_open=False)[0]
                begun = time.time()
                while not saw and time.time() < begun + 8:
                    time.sleep(0.02)
                return saw[0] if saw else 0, time.time() - begun
        finally:
            if details.get('where'):
                se.stop_supervisor(details['where'])
                cdp_client.close_browser(details['where'], pid, timeout=10)
            server.shutdown()
            server.server_close()
            shutil.rmtree(folder, True)

    def test_it_is_told_about_all_voices_at_once(self):
        self.assertEqual(self.first_list()[0], 19)

    def test_it_does_not_wait_for_ever(self):
        found, seconds = self.first_list(patience=0.2)
        self.assertEqual(found, 0)                                                      # (this is what the waiting is good for)
        self.assertLess(seconds, 3)


class TheCheckOfAProfile(unittest.TestCase):
    """What "Check this profile" says about the voices (check_rules)."""

    def found(self, listed, own=US, tag='en-US', plain=None, **rest):
        """{part of a name: right?} for a page that lists these voices, on a PC with these ones."""
        def report(names, **more):
            tags = {name: tag_of_it for name, tag_of_it in list(voices.GOOGLE) + [v for t in voices._WINDOWS for v in voices.windows_voices(t)]}
            return dict({'list': [[name, tags[name], name not in dict(voices.GOOGLE), n == 0] for n, name in enumerate(names)], 'frame': True, 'real': True}, **more)
        out = {}
        exp = {'langs': [tag, 'en'], 'voices': voices.for_profile(tag, own), 'pc_voices': own}
        seen = report(listed, **rest) if isinstance(listed, list) else listed
        check_rules._voices(seen, report([n for n, _l in own or US]) if plain is None else plain, exp,
                            lambda name, right, detail='', of=None: out.__setitem__(name, bool(right)), lambda name, detail='', of=None: out.__setitem__(name, None))
        return out

    def wrong(self, *args, **kw):
        return [name for name, right in self.found(*args, **kw).items() if right is not True]

    NETWORK, OWN = [n for n, _l in voices.GOOGLE], [n for n, _l in US]

    def test_what_is_right(self):
        self.assertEqual(self.wrong(self.OWN + self.NETWORK), [])
        self.assertEqual(self.wrong(GERMAN + self.NETWORK, tag='de-DE'), [])
        self.assertEqual(self.wrong(GERMAN + self.NETWORK, tag='de-DE', own=[], plain={'list': []}), [], 'a PC without voices')
        self.assertEqual(self.wrong(self.OWN + self.NETWORK, own=None), [], 'nobody could ask the registry')
        self.assertEqual(self.wrong(self.OWN + self.NETWORK, tag='lt-LT'), [], 'Windows has no voice in Lithuanian')
        self.assertEqual(self.wrong(self.OWN, online=False), [], 'a PC that is offline')
        self.assertEqual(len(self.found(GERMAN + self.NETWORK, tag='de-DE')), 5)

    def test_what_is_wrong(self):
        self.assertIn('network voices', self.wrong(self.OWN)[0], 'the engine alone')
        said = self.wrong(self.OWN + self.NETWORK, tag='de-DE')
        self.assertEqual([part in ' | '.join(said) for part in ('are the ones of Windows', 'speaks the profile')], [True, True], said)
        self.assertEqual(self.wrong(self.OWN + self.NETWORK, frame=False), ['they are the browser\'s own objects, and a frame has the same list'])
        self.assertEqual(self.wrong(self.OWN + self.NETWORK, real=False), ['they are the browser\'s own objects, and a frame has the same list'])
        self.assertIn('the first of these voices is the default one, and no other', self.wrong([]))
        other = [('Microsoft Zira - English (United States)', 'en-US')]
        said = self.wrong(self.OWN[2:] + self.NETWORK, own=other, plain={'list': [[n, 'en-US', True, n == self.OWN[0]] for n in self.OWN]})
        self.assertIn('GhostCore knows this PC\'s voices as the browser lists them', said)
        self.assertIn('registry', check_rules.advice(check_rules.Finding('FAIL', said[-1], '', 'hardware')))

    def test_what_could_not_be_read(self):
        self.assertEqual(self.found('ERR:no answer within 12 s'), {'the voices for reading aloud can be read': False})
        for plain in ('ERR:no answer within 12 s', {}, None):
            self.assertEqual(self.found(self.OWN, plain=plain or 'nothing'), {'the voices for reading aloud were not compared': None})


class TheExtensionSaysWhatItDoes(unittest.TestCase):
    def test_no_address_of_google_is_asked(self):
        code = read('ghostcore_extension', 'background.js')
        self.assertNotIn('speech-api', code)
        self.assertEqual(code.count('fetch('), 1, "only the bridge's own address")


if __name__ == '__main__':
    unittest.main()

"""Fix 22: the order of the request headers.

What was found (2026-12-08, tls.peet.ws, a profile against an untouched browser of the same engine): the TLS fingerprints (JA4, PeetPrint) and the HTTP/2
fingerprint were identical, and the request headers were the same except for ONE thing: `accept-language` stood right after `user-agent` in the profile
and last in the untouched browser.  The cause is the DevTools call that sets the user agent: when it carries `acceptLanguage`, Chrome writes that header at
the place of the user agent.  Header order is part of what bot managers measure (JA4H hashes it), and an ordinary Chrome has only one.

The fix: the profile's language list is written into the browser's OWN language setting (`intl.accept_languages` in the profile's Preferences, what a person
sets in chrome://settings/languages) and the DevTools override no longer carries `acceptLanguage`.  Chrome then builds the header itself, in its own place,
and navigator.languages says the same in pages and workers.

These tests pin the derivation of the header, what goes into the Preferences, which launches leave the override alone, and (browser tests, skipped without
Playwright and a Chromium) that the header order of a profile equals the untouched browser's, in the page and in a worker, for the default language and for
three other language lists, and that the old way really does move the header (so this test would notice the problem coming back).
Run: python -m unittest discover -s tests -v"""
import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
import profile_rules  # noqa: E402
import stealth_engine as se  # noqa: E402

CHROMIUM = os.environ.get('GHOSTCORE_TEST_CHROMIUM', '/opt/pw-browsers/chromium-1243/chrome-linux64/chrome')
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36'
HOST = dict(source='browser', threads=12, deviceMemory=16, screen=[1920, 1080], avail=[1920, 1032], dpr=1.0, os='Windows 11', platformVersion='19.0.0')


def _settings(accept_language='', locale='', **kw):
    with mock.patch.object(se, '_host', lambda limits=True, wait=15.0: HOST):
        return se.build_cdp_settings(UA, 1920, 1080, 'Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4060 Ti (0x00002803) Direct3D11 vs_5_0 ps_5_0, D3D11)',
                                     8, 16, 'Europe/Berlin', locale, accept_language, 'seed', 'p1', **kw)


class HeaderFromList(unittest.TestCase):
    def test_the_header_chrome_builds(self):
        h = profile_rules.accept_language_header
        self.assertEqual(h(['en-US', 'en']), 'en-US,en;q=0.9')
        self.assertEqual(h(['de-DE', 'de']), 'de-DE,de;q=0.9')
        self.assertEqual(h(['de-DE', 'de', 'en-US', 'en']), 'de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7')
        self.assertEqual(h(['en-IN', 'en', 'hi', 'en-US']), 'en-IN,en;q=0.9,hi;q=0.8,en-US;q=0.7')
        self.assertEqual(h(['fr']), 'fr')

    def test_a_string_and_weights_in_the_input_give_the_same_header(self):
        self.assertEqual(profile_rules.accept_language_header('de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7'), 'de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7')
        self.assertEqual(profile_rules.accept_language_header(' en-US , en '), 'en-US,en;q=0.9')

    def test_the_weight_stops_at_0_1(self):
        langs = ['a%d' % i for i in range(14)]
        parts = profile_rules.accept_language_header(langs).split(',')
        self.assertEqual(parts[0], 'a0')
        self.assertEqual(parts[1], 'a1;q=0.9')
        self.assertEqual(parts[9], 'a9;q=0.1')
        self.assertTrue(all(p.endswith(';q=0.1') for p in parts[9:]))

    def test_empty_input_is_an_empty_header(self):
        self.assertEqual(profile_rules.accept_language_header([]), '')
        self.assertEqual(profile_rules.accept_language_header(''), '')

    def test_valid_language_lists(self):
        v = profile_rules.valid_language_list
        for ok in (['en-US', 'en'], 'de-DE,de,en-US,en', ['zh-Hans-CN', 'zh'], ['es-419'], ['pt-BR']):
            self.assertTrue(v(ok), ok)
        for bad in ([], '', ['auto', 'en'], ['en US'], ['en-US;q=0.9'], ['*'], ['e'], ['en-'], ['en_US']):
            self.assertFalse(v(bad), bad)


class PlainList(unittest.TestCase):
    def test_the_profiles_list_without_weights(self):
        self.assertEqual(se.plain_language_list('de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7', 'de-DE'), ['de-DE', 'de', 'en-US', 'en'])

    def test_without_an_accept_language_the_locale_then_english(self):
        self.assertEqual(se.plain_language_list('', 'fr-FR'), ['fr-FR', 'en'])
        self.assertEqual(se.plain_language_list('   ', 'ja-JP'), ['ja-JP', 'en'])

    def test_without_either_it_is_english_us(self):
        self.assertEqual(se.plain_language_list('', ''), ['en-US', 'en'])
        self.assertEqual(se.plain_language_list(None, None), ['en-US', 'en'])

    def test_the_override_still_carries_the_same_list_as_before_the_refactor(self):
        with mock.patch.object(se, '_host', lambda limits=True, wait=15.0: HOST):
            for al, loc, want in (('de-DE,de;q=0.9', 'de-DE', 'de-DE,de'), ('', 'fr-FR', 'fr-FR,en'), ('', '', 'en-US,en'),
                                  ('en-IN,en;q=0.9,hi;q=0.8,en-US;q=0.7', 'en-IN', 'en-IN,en,hi,en-US')):
                self.assertEqual(se.build_ua_override_params(UA, 'v', 'r', al, loc)['acceptLanguage'], want, (al, loc))


class WriteIntoPreferences(unittest.TestCase):
    def test_the_list_is_written_as_chrome_stores_it(self):
        prefs = {}
        self.assertTrue(se.apply_accept_languages(prefs, 'de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7', 'de-DE'))
        self.assertEqual(prefs, {'intl': {'accept_languages': 'de-DE,de,en-US,en'}})

    def test_other_settings_stay(self):
        prefs = {'intl': {'selected_languages': 'x', 'accept_languages': 'ja'}, 'extensions': {'ui': {'developer_mode': True}}}
        self.assertTrue(se.apply_accept_languages(prefs, '', ''))
        self.assertEqual(prefs['intl'], {'selected_languages': 'x', 'accept_languages': 'en-US,en'})
        self.assertEqual(prefs['extensions'], {'ui': {'developer_mode': True}})

    def test_an_old_list_of_the_profile_is_replaced_every_time(self):
        prefs = {}
        se.apply_accept_languages(prefs, 'de-DE,de', 'de-DE')
        se.apply_accept_languages(prefs, 'en-US,en;q=0.9', 'en-US')
        self.assertEqual(prefs['intl']['accept_languages'], 'en-US,en')

    def test_an_intl_entry_that_is_not_a_dict_is_replaced(self):
        prefs = {'intl': 'broken'}
        self.assertTrue(se.apply_accept_languages(prefs, '', 'es-ES'))
        self.assertEqual(prefs['intl'], {'accept_languages': 'es-ES,en'})

    def test_a_language_that_is_not_a_plain_tag_writes_nothing(self):
        prefs = {'intl': {'accept_languages': 'keep'}}
        self.assertFalse(se.apply_accept_languages(prefs, '', 'auto'))
        self.assertEqual(prefs, {'intl': {'accept_languages': 'keep'}})

    def test_prefs_that_are_not_a_dict_write_nothing(self):
        self.assertFalse(se.apply_accept_languages([], '', 'de-DE'))
        self.assertFalse(se.apply_accept_languages(None, '', 'de-DE'))

    def test_the_switch_turns_it_off(self):
        for value in ('0', ' 0 '):
            with mock.patch.dict(os.environ, {'GHOSTCORE_ACCEPT_LANG_PREF': value}):
                prefs = {}
                self.assertFalse(se.apply_accept_languages(prefs, '', 'de-DE'))
                self.assertEqual(prefs, {})
        with mock.patch.dict(os.environ, {'GHOSTCORE_ACCEPT_LANG_PREF': '1'}):
            self.assertTrue(se.apply_accept_languages({}, '', 'de-DE'))


class DevToolsOverride(unittest.TestCase):
    def test_the_default_still_sends_the_languages(self):
        """Without the setting in the Preferences the override is what keeps Accept-Language and navigator.languages right (the old behaviour)."""
        self.assertEqual(_settings('de-DE,de;q=0.9', 'de-DE')['ua_override']['acceptLanguage'], 'de-DE,de')

    def test_with_the_setting_in_the_preferences_the_override_does_not_carry_it(self):
        s = _settings('de-DE,de;q=0.9', 'de-DE', languages_in_prefs=True)
        self.assertNotIn('acceptLanguage', s['ua_override'])

    def test_everything_else_in_the_override_is_unchanged(self):
        a = _settings('de-DE,de;q=0.9', 'de-DE')['ua_override']
        b = _settings('de-DE,de;q=0.9', 'de-DE', languages_in_prefs=True)['ua_override']
        self.assertEqual({k: v for k, v in a.items() if k != 'acceptLanguage'}, b)
        self.assertEqual(b['userAgent'], UA)
        self.assertEqual(b['platform'], 'Win32')
        self.assertIn('brands', b['userAgentMetadata'])

    def test_the_rest_of_the_settings_does_not_change(self):
        a, b = _settings('de-DE,de;q=0.9', 'de-DE'), _settings('de-DE,de;q=0.9', 'de-DE', languages_in_prefs=True)
        for k in ('timezone', 'locale', 'cores', 'screen'):
            self.assertEqual(a[k], b[k], k)
        self.assertEqual(len(a['worker_shim']), len(b['worker_shim']))          # (it carries a random token per call, so not the text)
        self.assertIn('coverGraphics', b['worker_shim'])

    def test_the_other_users_of_the_list_still_get_it(self):
        """navigator.languages in config.js and the worker answer come from the same list; only the DevTools call drops it."""
        with mock.patch.object(se, '_host', lambda limits=True, wait=15.0: HOST):
            self.assertEqual(se.build_ua_override_params(UA, 'v', 'r', 'de-DE,de;q=0.9', 'de-DE')['acceptLanguage'], 'de-DE,de')


class LaunchWritesTheSetting(unittest.TestCase):
    @staticmethod
    def _launch(accept_language, locale, env=None, existing_prefs=None, settings_seen=None):
        class FakeProc:
            pid = 4242

        class FakeSupervisor:
            def __init__(self, port, settings, log=print):
                if settings_seen is not None:
                    settings_seen.append(settings)

            def start(self):
                return self

        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(se, 'PROFILES_DIR', d), \
                mock.patch.object(se, '_host', lambda limits=True, wait=15.0: HOST), \
                mock.patch.object(se, '_supervisor_enabled', lambda port=None: True), \
                mock.patch.object(se, 'CHROME_EXEC', '/nonexistent/chrome'), \
                mock.patch.object(se.subprocess, 'Popen', lambda args, **kw: FakeProc()), \
                mock.patch.dict(sys.modules, {'cdp_supervisor': mock.Mock(CdpSupervisor=FakeSupervisor)}), \
                mock.patch.dict(os.environ, env or {}):
            if existing_prefs is not None:
                udd = se.resolve_user_data_dir(d, 'lp1', 'lp1')
                os.makedirs(os.path.join(udd, 'Default'))
                with open(os.path.join(udd, 'Default', 'Preferences'), 'w', encoding='utf-8') as f:
                    f.write(existing_prefs if isinstance(existing_prefs, str) else json.dumps(existing_prefs))
            se.launch_stealth_profile('lp1', 'lp1', 1920, 1080, UA, '', 9222, 'about:blank', cpu_cores=8, memory_gb=16,
                                      timezone_id='Europe/Berlin', locale=locale, accept_language=accept_language)
            udd = se.resolve_user_data_dir(d, 'lp1', 'lp1')
            with open(os.path.join(udd, 'Default', 'Preferences'), encoding='utf-8') as f:
                return json.load(f)

    def test_the_preferences_get_the_profiles_languages_and_the_override_drops_them(self):
        seen = []
        prefs = self._launch('de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7', 'de-DE', settings_seen=seen)
        self.assertEqual(prefs['intl']['accept_languages'], 'de-DE,de,en-US,en')
        self.assertNotIn('acceptLanguage', seen[0]['ua_override'])

    def test_a_profile_with_no_language_gets_english_us(self):
        seen = []
        prefs = self._launch('', '', settings_seen=seen)
        self.assertEqual(prefs['intl']['accept_languages'], 'en-US,en')
        self.assertNotIn('acceptLanguage', seen[0]['ua_override'])

    def test_the_search_settings_and_other_preferences_are_still_written(self):
        prefs = self._launch('en-US,en;q=0.9', 'en-US', existing_prefs={'foo': {'bar': 1}})
        self.assertEqual(prefs['foo'], {'bar': 1})
        self.assertIn('default_search_provider_data', prefs)
        self.assertTrue(prefs['extensions']['ui']['developer_mode'])

    def test_a_profile_that_changed_language_gets_the_new_list(self):
        prefs = self._launch('en-US,en;q=0.9', 'en-US', existing_prefs={'intl': {'accept_languages': 'ja-JP,ja'}})
        self.assertEqual(prefs['intl']['accept_languages'], 'en-US,en')

    def test_with_the_switch_off_the_override_carries_the_languages_again(self):
        seen = []
        prefs = self._launch('de-DE,de;q=0.9', 'de-DE', env={'GHOSTCORE_ACCEPT_LANG_PREF': '0'}, settings_seen=seen)
        self.assertNotIn('intl', prefs)
        self.assertEqual(seen[0]['ua_override']['acceptLanguage'], 'de-DE,de')

    def test_an_unreadable_preferences_file_is_replaced_and_still_works(self):
        seen = []
        prefs = self._launch('fr-FR,fr;q=0.9', 'fr-FR', existing_prefs='{ this is not json', settings_seen=seen)
        self.assertEqual(prefs['intl']['accept_languages'], 'fr-FR,fr')
        self.assertNotIn('acceptLanguage', seen[0]['ua_override'])

    def test_a_language_that_is_no_tag_keeps_the_old_way(self):
        seen = []
        prefs = self._launch('', 'auto', settings_seen=seen)
        self.assertNotIn('intl', prefs)
        self.assertIn('acceptLanguage', seen[0]['ua_override'])


# ---------------------------------------------------------------------------------------------------------------------
# a real browser, and a server that records the request exactly as it arrived
# ---------------------------------------------------------------------------------------------------------------------
class _RawServer:
    """Accepts requests and keeps their raw header lines in order (http.server would hide nothing, but this shows the bytes)."""

    def __init__(self):
        self.requests = []
        self.sock = socket.socket()
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(16)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(c,), daemon=True).start()

    def _one(self, c):
        data = b''
        c.settimeout(2)
        try:
            while b'\r\n\r\n' not in data:
                chunk = c.recv(65536)
                if not chunk:
                    break
                data += chunk
        except Exception:
            pass
        head = data.decode('latin1').split('\r\n\r\n')[0].split('\r\n')
        path = head[0].split(' ')[1] if head and ' ' in head[0] else ''
        self.requests.append((path, [tuple(l.split(':', 1)) for l in head[1:] if ':' in l]))
        if path.startswith('/worker.js'):
            body, ctype = b'onmessage=async()=>{const r=await fetch("/from-worker");postMessage(r.status)}', b'text/javascript'
        else:
            body, ctype = b'<html><body>ok</body></html>', b'text/html'
        try:
            c.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: ' + ctype + b'\r\nContent-Length: %d\r\nConnection: close\r\n\r\n' % len(body) + body)
        finally:
            c.close()

    def close(self):
        self.sock.close()

    def names(self, path):
        for p, headers in reversed(self.requests):
            if p.split('?')[0] == path:
                return [n.strip().lower() for n, _ in headers], {n.strip().lower(): v.strip() for n, v in headers}
        return None, None


PAGE_SCRIPT = """async () => {
  const w = new Worker('/worker.js');
  await new Promise(r => { w.onmessage = r; w.postMessage(1); });
  await fetch('/from-page');
  return { langs: navigator.languages.join('|'), workerLangs: await new Promise(r => { const b = new Worker(URL.createObjectURL(new Blob(['postMessage(navigator.languages.join("|"))']))); b.onmessage = e => r(e.data); }) };
}"""


def _meta():
    with mock.patch.object(se, '_host', lambda limits=True, wait=15.0: HOST):
        return se.build_ua_override_params(UA, 'v', 'r', '', '')['userAgentMetadata']


def _run(pw, srv, prefs_languages=None, override=None):
    """One browser: optional Preferences with a language list, optional DevTools user-agent override; returns the header names of the page navigation, of a
    request the page makes, of a request a worker makes, and navigator.languages in the page and in a worker."""
    ud = tempfile.mkdtemp(prefix='gc_hdr_')
    if prefs_languages is not None:
        os.makedirs(os.path.join(ud, 'Default'))
        with open(os.path.join(ud, 'Default', 'Preferences'), 'w', encoding='utf-8') as f:
            json.dump({'intl': {'accept_languages': prefs_languages}}, f)
    ctx = pw.chromium.launch_persistent_context(ud, executable_path=CHROMIUM, headless=True, no_viewport=True, args=['--no-sandbox'])
    try:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        if override is not None:
            cdp = ctx.new_cdp_session(page)
            cdp.send('Emulation.setUserAgentOverride', override)
        srv.requests.clear()
        page.goto('http://127.0.0.1:%d/nav' % srv.port)
        res = page.evaluate(PAGE_SCRIPT)
        page.wait_for_timeout(300)
    finally:
        ctx.close()
    out = {'langs': res['langs'], 'workerLangs': res['workerLangs']}
    for key, path in (('nav', '/nav'), ('page', '/from-page'), ('worker', '/from-worker')):
        names, values = srv.names(path)
        out[key], out[key + 'Values'] = names, values
    return out


class HeaderOrderInTheBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise unittest.SkipTest('Playwright is not installed')
        if not os.path.exists(CHROMIUM):
            raise unittest.SkipTest('no Chromium at %s (set GHOSTCORE_TEST_CHROMIUM)' % CHROMIUM)
        cls.pw = sync_playwright().start()
        cls.srv = _RawServer()
        base = {'userAgent': UA, 'platform': 'Win32', 'userAgentMetadata': _meta()}
        try:
            cls.untouched = _run(cls.pw, cls.srv)
            cls.untouched_ua = _run(cls.pw, cls.srv, override=dict(base))              # only the user agent and client hints: the baseline of an identity override
            cls.old_way = _run(cls.pw, cls.srv, override=dict(base, acceptLanguage='de-DE,de'))
            cls.fixed = {}
            for label, al, loc in (('default', '', ''), ('de', 'de-DE,de;q=0.9', 'de-DE'), ('ja', 'ja-JP,ja;q=0.9,en-US;q=0.8,en;q=0.7', 'ja-JP'),
                                   ('in', 'en-IN,en;q=0.9,hi;q=0.8,en-US;q=0.7', 'en-IN')):
                prefs = {}
                assert se.apply_accept_languages(prefs, al, loc)
                with mock.patch.object(se, '_host', lambda limits=True, wait=15.0: HOST):
                    ov = se.build_cdp_settings(UA, 1920, 1080, 'v', 'r', 8, 16, 'Europe/Berlin', loc, al, 'seed', 'p1', languages_in_prefs=True)['ua_override']
                cls.fixed[label] = (al, loc, _run(cls.pw, cls.srv, prefs_languages=prefs['intl']['accept_languages'], override=ov))
        except Exception:
            cls.srv.close()
            cls.pw.stop()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()
        cls.pw.stop()

    def test_an_untouched_browser_sends_accept_language_last(self):
        self.assertEqual(self.untouched['nav'][-1], 'accept-language')
        self.assertEqual(self.untouched['page'][-1], 'accept-language')

    def test_the_old_way_moved_the_header_up_to_the_user_agent(self):
        """The reason for fix 22.  With acceptLanguage in the DevTools override the header leaves its place (last) and joins the user agent's group:
        right after User-Agent in a page load, behind User-Agent and Sec-CH-UA in a request the page makes.  (A worker is only reached by the
        supervisor, which this plain browser does not run, so it is not part of this test.)  If this ever fails the engine changed and the fix
        may not be needed any more."""
        for key in ('nav', 'page'):
            names = self.old_way[key]
            self.assertNotEqual(names[-1], 'accept-language', key)
            self.assertLess(names.index('user-agent'), names.index('accept-language'), key)
            self.assertLess(names.index('accept-language'), names.index('accept'), key)
            self.assertNotEqual(names, self.untouched_ua[key], key)
        self.assertEqual(self.old_way['nav'][self.old_way['nav'].index('user-agent') + 1], 'accept-language')

    def test_an_identity_override_without_languages_leaves_the_order_alone(self):
        for key in ('nav', 'page', 'worker'):
            self.assertEqual([n for n in self.untouched_ua[key] if not n.startswith('sec-ch-')], [n for n in self.untouched[key] if not n.startswith('sec-ch-')], key)

    def test_the_fixed_profile_keeps_the_untouched_order_for_every_language(self):
        for label, (al, loc, run) in self.fixed.items():
            for key in ('nav', 'page', 'worker'):
                self.assertEqual(run[key][-1], 'accept-language', (label, key))
                self.assertEqual(run[key], self.untouched_ua[key], (label, key))

    def test_the_header_is_the_profiles_list_in_chromes_format(self):
        for label, (al, loc, run) in self.fixed.items():
            want = profile_rules.accept_language_header(se.plain_language_list(al, loc))
            for key in ('nav', 'page', 'worker'):
                self.assertEqual(run[key + 'Values']['accept-language'], want, (label, key))

    def test_navigator_languages_agree_in_the_page_and_in_a_worker(self):
        for label, (al, loc, run) in self.fixed.items():
            want = '|'.join(se.plain_language_list(al, loc))
            self.assertEqual(run['langs'], want, label)
            self.assertEqual(run['workerLangs'], want, label)

    def test_user_agent_and_client_hints_are_still_the_profiles(self):
        for label, (al, loc, run) in self.fixed.items():
            for key in ('nav', 'page', 'worker'):
                self.assertEqual(run[key + 'Values']['user-agent'], UA, (label, key))
            for key in ('nav', 'page'):
                self.assertIn('sec-ch-ua', run[key + 'Values'], (label, key))
                self.assertIn('sec-ch-ua-platform', run[key + 'Values'], (label, key))


class HeaderOrderWithTheSupervisor(unittest.TestCase):
    """The real thing: the browser as GhostCore starts it (the language list in the Preferences) with the DevTools supervisor attached, which also
    configures every worker.  Compared with the old way (acceptLanguage in the override), which moves the header in the page AND in a worker."""
    REAL = CHROMIUM.replace('/chrome-linux64/', '/real/chrome-linux64/')

    @classmethod
    def setUpClass(cls):
        try:
            import websockets  # noqa: F401
        except ImportError:
            raise unittest.SkipTest('the websockets package is not installed')
        cls.binary = cls.REAL if os.path.exists(cls.REAL) else CHROMIUM
        if not os.path.exists(cls.binary):
            raise unittest.SkipTest('no Chromium at %s (set GHOSTCORE_TEST_CHROMIUM)' % CHROMIUM)
        cls.srv = _RawServer()
        cls.runs = {}
        try:
            for label, in_prefs, al, loc in (('old', False, 'de-DE,de;q=0.9', 'de-DE'), ('de', True, 'de-DE,de;q=0.9', 'de-DE'), ('default', True, '', ''),
                                              ('in', True, 'en-IN,en;q=0.9,hi;q=0.8,en-US;q=0.7', 'en-IN')):
                cls.runs[label] = cls._run(in_prefs, al, loc)
        except Exception:
            cls.srv.close()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    @classmethod
    def _run(cls, in_prefs, al, loc):
        import asyncio
        import subprocess
        import time
        import urllib.request
        import websockets
        from cdp_supervisor import CdpSupervisor
        ud = tempfile.mkdtemp(prefix='gc_sup_')
        os.makedirs(os.path.join(ud, 'Default'))
        prefs = {}
        if in_prefs:
            assert se.apply_accept_languages(prefs, al, loc)
        with open(os.path.join(ud, 'Default', 'Preferences'), 'w', encoding='utf-8') as f:
            json.dump(prefs, f)
        sock = socket.socket()
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
        sock.close()
        proc = subprocess.Popen([cls.binary, '--no-sandbox', '--headless=new', '--user-data-dir=' + ud, '--remote-debugging-port=%d' % port, '--no-first-run', 'about:blank'],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        sup = None
        try:
            for _ in range(60):
                try:
                    urllib.request.urlopen('http://127.0.0.1:%d/json/version' % port, timeout=1)
                    break
                except Exception:
                    time.sleep(0.2)
            st = _settings(al, loc, start_url='http://127.0.0.1:%d/nav' % cls.srv.port, languages_in_prefs=in_prefs)
            cls.srv.requests.clear()
            sup = CdpSupervisor(port, st, log=lambda m: None).start()
            sup.ready.wait(15)
            time.sleep(1.5)

            async def drive():
                tabs = json.load(urllib.request.urlopen('http://127.0.0.1:%d/json' % port))
                page = [x for x in tabs if x['type'] == 'page'][0]
                async with websockets.connect(page['webSocketDebuggerUrl'], max_size=None) as ws:
                    await ws.send(json.dumps({'id': 1, 'method': 'Runtime.evaluate', 'params': {'expression': '(' + PAGE_SCRIPT + ')()', 'awaitPromise': True, 'returnByValue': True}}))
                    while True:
                        m = json.loads(await ws.recv())
                        if m.get('id') == 1:
                            return m['result']['result'].get('value')
            res = asyncio.run(drive())
            time.sleep(0.5)
        finally:
            if sup is not None:
                sup.stop()
            proc.kill()
            time.sleep(0.3)
        out = {'langs': res['langs'], 'workerLangs': res['workerLangs']}
        for key, path in (('nav', '/nav'), ('page', '/from-page'), ('worker', '/from-worker')):
            names, values = cls.srv.names(path)
            out[key], out[key + 'Values'] = names, values
        return out

    def test_the_old_way_moves_the_header_in_the_page_and_in_a_worker(self):
        for key in ('nav', 'page', 'worker'):
            names = self.runs['old'][key]
            self.assertNotEqual(names[-1], 'accept-language', key)
            self.assertLess(names.index('user-agent'), names.index('accept-language'), key)

    def test_with_fix_22_the_header_is_last_in_the_page_and_in_a_worker(self):
        for label in ('de', 'default', 'in'):
            for key in ('nav', 'page', 'worker'):
                self.assertEqual(self.runs[label][key][-1], 'accept-language', (label, key))

    def test_the_other_headers_keep_their_places(self):
        for label in ('de', 'default', 'in'):
            for key in ('nav', 'page', 'worker'):
                self.assertEqual([n for n in self.runs[label][key] if n != 'accept-language'], [n for n in self.runs['old'][key] if n != 'accept-language'], (label, key))

    def test_header_and_navigator_languages_say_the_profiles_list_everywhere(self):
        for label, al, loc in (('de', 'de-DE,de;q=0.9', 'de-DE'), ('default', '', ''), ('in', 'en-IN,en;q=0.9,hi;q=0.8,en-US;q=0.7', 'en-IN')):
            plain = se.plain_language_list(al, loc)
            want = profile_rules.accept_language_header(plain)
            run = self.runs[label]
            for key in ('nav', 'page', 'worker'):
                self.assertEqual(run[key + 'Values']['accept-language'], want, (label, key))
            self.assertEqual((run['langs'], run['workerLangs']), ('|'.join(plain), '|'.join(plain)), label)

    def test_the_user_agent_override_is_still_applied_in_the_page_and_in_a_worker(self):
        for label in ('de', 'default', 'in'):
            for key in ('nav', 'page', 'worker'):
                self.assertEqual(self.runs[label][key + 'Values']['user-agent'], UA, (label, key))


if __name__ == '__main__':
    unittest.main()

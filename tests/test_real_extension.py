"""The extension as the browser runs it: loaded from a profile's folder, with its service worker, its window and its page script, in a real Chromium.

  * words typed into the address bar become a search, real addresses are never touched (a page of a Korean, Portuguese or Turkish site used to be sent to a search engine, and
    a mistyped address - with everything private in it - as well);
  * header rules that an older version stored in a profile are dead without the permission for them;
  * a page sees nothing of the extension, on a secure and on an ordinary address.

Runs when Playwright and a Chromium are available.  Chromium takes an unpacked extension from the command line; Google's own Chrome does not.
"""
import http.server
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest

from tests.page_script import ARGS, CHROMIUM, RENDERER, VENDOR, need_browser, read, se

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36'

ADDRESSES = [                                                            # as the engine writes typed words into an address, and real ones
    ('http://cats/', 'cats'), ('http://red%20shoes/', 'red shoes'), ('http://c++%20tutorial/', 'c++ tutorial'), ('http://"exact%20phrase"/', '"exact phrase"'),
    ('http://node.js/', 'node.js'), ('http://report.pdf/', 'report.pdf'), ('http://at&t/', 'at&t'), ('http://what%20is%20node.js/', 'what is node.js'),
    ('http://xn--hllo-bpa/', 'h\u00e9llo'), ('http://xn--hllo%20wrld-bbb0p/', 'h\u00e9llo w\u00f6rld'), ('http://xn--%20-ogh5elf3k2bdn4g3c/', '\u0939\u093f\u0928\u094d\u0926\u0940 \u0917\u093e\u0928\u0947'),
    ('http://naver.kr/', ''), ('http://correios.pt/', ''), ('http://sabah.tr/', ''), ('http://uol.mx/', ''), ('http://example.com/', ''), ('http://museum.museum/', ''), ('http://my.app/', ''),
    ('http://xn--p1ai.xn--p1ai/', ''), ('http://192.168.1.1/', ''), ('http://3.0.0.14/', ''), ('http://[::1]/', ''), ('http://localhost/', ''), ('http://localhost:3000/', ''), ('http://nas:5000/', ''),
    ('http://nas/files', ''), ('http://nas/?q=1', ''), ('http://me@example.com/', ''), ('https://cats/', ''), ('http://intranet-tool.exampel.com/reset?token=SECRET', ''), ('chrome://settings/', ''),
    ('https://www.google.com/sorry/index?continue=https://www.google.com/search%3Fq%3Dmy%2Bsearch', ''),
]


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class WordsOrAddress(unittest.TestCase):
    def test_every_kind(self):
        js = """
        const vm = require('vm'), fs = require('fs'); let listener = null, opened = null;
        const chrome = { webNavigation: { onBeforeNavigate: { addListener: f => { listener = f; } } }, webRequest: { onAuthRequired: { addListener() {} } }, tabs: { update: (id, o) => { opened = o.url; return Promise.resolve(); } } };
        const self = { __GHOST_CONFIG: { searchUrl: 'https://search.test/?q={searchTerms}' } };
        vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), { self, chrome, importScripts() {}, fetch: () => Promise.resolve(), console, setTimeout });
        const go = (url, more) => { opened = null; listener({ frameId: 0, tabId: 1, url, ...more }); return opened; };
        console.log(JSON.stringify({ all: JSON.parse(process.argv[2]).map(u => go(u)), frame: go('http://cats/', { frameId: 5 }), prerender: go('http://cats/', { documentLifecycle: 'prerender' }) }));"""
        run = subprocess.run(['node', '-e', js, os.path.join(se.EXTENSION_TEMPLATE_DIR, 'background.js'), json.dumps([a for a, _ in ADDRESSES])], capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr[:600])
        from urllib.parse import quote
        res = json.loads(run.stdout)
        for (address, words), got in zip(ADDRESSES, res['all']):
            self.assertEqual(got, 'https://search.test/?q=' + quote(words, safe="!'()*~-_.") if words else None, address)
        self.assertEqual((res['frame'], res['prerender']), (None, None))


class Manifest(unittest.TestCase):
    def test_the_extension_asks_for_what_it_uses(self):
        m = json.loads(read('ghostcore_extension', 'manifest.json'))
        code = read('ghostcore_extension', 'background.js') + read('ghostcore_extension', 'popup.js')
        self.assertEqual(sorted(m['permissions']), ['tts', 'ttsEngine', 'webNavigation', 'webRequest', 'webRequestAuthProvider'])
        for name in m['permissions']:
            if name != 'webRequestAuthProvider':
                self.assertIn('chrome.%s.' % name, code)
        self.assertNotIn('tts_engine', m)                            # the voices differ from profile to profile: written when it starts (stealth_engine._renew_version)
        self.assertNotIn('web_accessible_resources', m)              # a page could ask for them and find the extension
        script = m['content_scripts'][0]
        self.assertEqual((script['world'], script['run_at'], script['all_frames'], script['match_origin_as_fallback']), ('MAIN', 'document_start', True, True))

    def test_nothing_unused_lies_in_the_folder(self):
        m, folder = read('ghostcore_extension', 'manifest.json'), se.EXTENSION_TEMPLATE_DIR
        for name in os.listdir(folder):
            if os.path.isfile(os.path.join(folder, name)) and name != 'manifest.json':
                self.assertTrue(name in m or name in read('ghostcore_extension', 'popup.html') or name in read('ghostcore_extension', 'background.js'), name + ' is not used')


class Site(http.server.BaseHTTPRequestHandler):
    headers_seen = []

    def do_GET(self):
        Site.headers_seen.append((self.path, self.headers.get('X-Old-Rule')))
        body = b'<!doctype html><title>t</title><body>text'
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


SEES = r"""() => {
  const stack = f => { try { f(); return ''; } catch (e) { return String(e.stack); } };
  return { gpu: (() => { const g = document.createElement('canvas').getContext('webgl'); const e = g.getExtension('WEBGL_debug_renderer_info'); return g.getParameter(e.UNMASKED_RENDERER_WEBGL); })(),
    left: Object.getOwnPropertyNames(window).filter(k => /ghost|omni|gc_/i.test(k)), stacks: [() => document.createElement('canvas').getContext('2d').getImageData(0, 0, 0, 0), () => Object.getOwnPropertyDescriptor(Screen.prototype, 'width').get.call({}), () => new Uint8Array(-1)].map(stack).join(),
    text: Function.prototype.toString.call(CanvasRenderingContext2D.prototype.getImageData), message: (() => { try { structuredClone(HTMLCanvasElement.prototype.toDataURL); } catch (e) { return e.message; } })(),
    memory: 'deviceMemory' in navigator, battery: typeof BatteryManager, resources: performance.getEntriesByType('resource').map(e => e.name).filter(n => n.startsWith('chrome-extension')).length, screen: [screen.width, screen.height] }; }"""


class InTheBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sync_playwright = need_browser()
        cls.dir = tempfile.mkdtemp()
        cls.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Site)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.port = cls.server.server_address[1]
        cls.pw = sync_playwright().start()
        cls.contexts = []

    @classmethod
    def tearDownClass(cls):
        for ctx in cls.contexts:
            try:
                ctx.close()
            except Exception:
                pass
        cls.pw.stop()
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def start(self, folder, extension):
        ctx = self.pw.chromium.launch_persistent_context(folder, executable_path=CHROMIUM, headless=True, ignore_default_args=['--disable-extensions', '--disable-component-extensions-with-background-pages'],
                                                         args=[*ARGS, '--headless=new', '--load-extension=' + extension, '--disable-extensions-except=' + extension, '--host-resolver-rules=MAP *.test 127.0.0.1'])
        self.contexts.append(ctx)
        return ctx

    def extension_id(self, ctx, name='GhostCore'):
        for _ in range(60):
            for worker in ctx.service_workers:
                if worker.evaluate('chrome.runtime.getManifest().name').startswith(name):
                    return worker.url.split('/')[2]
            ctx.pages[0].wait_for_timeout(100)
        self.fail('the extension was not loaded')

    def test_a_profile_with_the_real_extension(self):
        folder = os.path.join(self.dir, 'profile')
        ext = se.prepare_profile_extension('real-1', folder, VENDOR, RENDERER, 8, 16, timezone_id='Europe/Berlin', width=1920, height=1080, useragent=UA, accept_language='de-DE,de;q=0.9', cdp_workers=True, proxied=False)
        ctx = self.start(folder, ext)
        own = self.extension_id(ctx)
        page = ctx.pages[0]
        for host, secure in (('127.0.0.1', True), ('ordinary.test', False)):
            page.goto('http://%s:%d/' % (host, self.port))
            r = page.evaluate(SEES)
            self.assertEqual(r['gpu'], RENDERER, host)
            self.assertEqual((r['left'], r['resources']), ([], 0), host)
            self.assertNotIn('chrome-extension', r['stacks'])
            self.assertEqual(r['text'], 'function getImageData() { [native code] }')
            self.assertIn('function toDataURL() { [native code] } could not be cloned', r['message'])
            self.assertEqual((r['memory'], r['battery'] == 'function'), (secure, secure), host + ': interfaces a secure page has and an ordinary one has not')
        # the extension's own window shows the profile's values
        popup = ctx.new_page()
        popup.goto('chrome-extension://%s/popup.html' % own)
        shown = {k: popup.inner_text('#' + k) for k in ('network', 'gpu', 'hardware', 'screen', 'zone', 'language', 'webrtc')}
        self.assertEqual(shown['gpu'], 'NVIDIA GeForce RTX 4060 Ti')
        self.assertEqual(shown['zone'], 'Berlin')
        self.assertEqual(shown['language'], 'de-DE, de')
        self.assertEqual(shown['webrtc'], 'engine default')
        self.assertEqual(shown['network'], 'direct, no proxy')
        self.assertRegex(shown['hardware'], r'^\d+ threads \W \d+ GB$')
        self.assertNotIn('not set', ' '.join(shown.values()))

    def test_typed_words_are_searched(self):
        folder = os.path.join(self.dir, 'words')
        ext = se.prepare_profile_extension('real-2', folder, VENDOR, RENDERER, 8, 16, useragent=UA, cdp_workers=True)
        text = read('ghostcore_extension', 'config.js')
        self.assertNotIn('cfg', text, 'the placeholder holds no settings')
        cfg = se.GOOGLE_SEARCH['url']
        self.assertIn('{searchTerms}', cfg)
        with open(os.path.join(ext, 'config.js'), encoding='utf-8') as f:
            settings = f.read()
        with open(os.path.join(ext, 'config.js'), 'w', encoding='utf-8') as f:       # a search engine that answers here
            f.write(settings.replace(cfg, 'http://search.test:%d/find?q={searchTerms}' % self.port))
        ctx = self.start(folder, ext)
        self.extension_id(ctx)
        page = ctx.pages[0]
        for address, words in (('http://red%20shoes/', 'red%20shoes'), ('http://cats/', 'cats')):
            try:
                page.goto(address, timeout=5000)
            except Exception:
                pass                                                                  # the first navigation is replaced
            for _ in range(100):
                if page.url.endswith('/find?q=' + words):
                    break
                page.wait_for_timeout(100)
            self.assertTrue(page.url.endswith('/find?q=' + words), '%s became %s' % (address, page.url))
        page.goto('http://real-site.test:%d/page' % self.port)
        self.assertTrue(page.url.endswith('/page'))

    def test_there_is_no_incognito_window(self):
        """an incognito window runs without the extension: pages there would see this PC"""
        folder = os.path.join(self.dir, 'incognito')
        ext = se.prepare_profile_extension('real-3', folder, VENDOR, RENDERER, 8, 16, useragent=UA, cdp_workers=True)
        self.assertTrue(se.prepare_preferences(folder, 'de-DE,de;q=0.9', 'de-DE'))
        ctx = self.start(folder, ext)
        self.extension_id(ctx)
        worker = next(w for w in ctx.service_workers if w.evaluate('chrome.runtime.getManifest().name').startswith('GhostCore'))
        self.assertEqual(worker.evaluate("() => chrome.windows.create({ incognito: true }).then(() => 'opened', e => e.message)"), 'Incognito mode is disabled.')

    def test_rules_stored_by_an_older_version_are_dead(self):
        folder, ext = os.path.join(self.dir, 'rules'), os.path.join(self.dir, 'rules_ext')
        os.makedirs(ext)
        with open(os.path.join(ext, 'manifest.json'), 'w') as f:
            json.dump({'manifest_version': 3, 'name': 'Old version', 'version': '1.0', 'permissions': ['declarativeNetRequest', 'declarativeNetRequestWithHostAccess'], 'host_permissions': ['<all_urls>'], 'background': {'service_worker': 'sw.js'}}, f)
        with open(os.path.join(ext, 'sw.js'), 'w') as f:
            f.write("chrome.runtime.onInstalled.addListener(async () => { await chrome.declarativeNetRequest.updateDynamicRules({ removeRuleIds: [1], addRules: [{ id: 1, priority: 1, action: { type: 'modifyHeaders', requestHeaders: [{ header: 'X-Old-Rule', operation: 'set', value: 'yes' }] }, condition: { resourceTypes: ['main_frame'] } }] }); self.done = true; });")
        address = 'http://127.0.0.1:%d/' % self.port
        ctx = self.start(folder, ext)
        self.extension_id(ctx, 'Old version')
        ctx.pages[0].wait_for_timeout(800)
        ctx.pages[0].goto(address + 'old')
        ctx.close()
        for name in os.listdir(se.EXTENSION_TEMPLATE_DIR):
            src = os.path.join(se.EXTENSION_TEMPLATE_DIR, name)
            shutil.copytree(src, os.path.join(ext, name)) if os.path.isdir(src) else shutil.copy(src, ext)
        ctx = self.start(folder, ext)
        self.extension_id(ctx)
        ctx.pages[0].goto(address + 'new')
        seen = dict(Site.headers_seen)
        self.assertEqual((seen['/old'], seen['/new']), ('yes', None))


if __name__ == '__main__':
    unittest.main()

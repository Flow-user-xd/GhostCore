"""What a profile leaves out to save traffic (data_saver.py): the rules, and what a real browser then asks for.

Run: python -m unittest tests.test_data_saver -v"""
import http.server
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import data_saver  # noqa: E402
import profile_check  # noqa: E402
import profile_move  # noqa: E402
import server  # noqa: E402
import server_harness as h  # noqa: E402
from tests.page_script import ARGS, CHROMIUM, RENDERER, VENDOR, need_browser, se  # noqa: E402


class Choices(unittest.TestCase):
    def test_only_a_clear_yes_counts(self):
        for value, wanted in (({'images': True, 'video': False, 'ads': 'yes'}, {'images': True}), ({'all': True}, {}), (None, {}), ('images', {}), (['images'], {}), ({k: True for k in data_saver.KINDS}, dict.fromkeys(data_saver.KINDS, True))):
            self.assertEqual(data_saver.clean(value), wanted, value)
        p, q = h.profile('p-1', saver={'images': True, 'x': 1}), h.profile('p-2', saver={'images': 1})
        server.api_input._checked_profiles([p, q])
        self.assertEqual((p['saver'], 'saver' in q), ({'images': True}, False))
        self.assertEqual(server.api_input._checked_template({'name': 'T', 'saver': {'ads': True, 'z': True}})['saver'], {'ads': True})
        self.assertEqual(server.launch_arguments(p)[0]['saver'], {'images': True})

    def test_in_words(self):
        self.assertEqual([data_saver.words(s) for s in ({}, {'ads': True}, {'video': True, 'images': True}, dict.fromkeys(data_saver.KINDS, True))],
                         ['', 'advertising', 'pictures and video', 'pictures, video and advertising'])
        said = ' '.join(profile_check.choices(h.profile('p-1', saver={'images': True}), {}, {}, {}))
        self.assertIn('leaves out pictures', said)
        self.assertNotIn('leaves out', ' '.join(profile_check.choices(h.profile('p-1'), {}, {}, {})))

    def test_the_rules_have_the_form_the_browser_wants(self):
        self.assertEqual(data_saver.rules({}), [])
        rules = data_saver.rules(dict.fromkeys(data_saver.KINDS, True))
        self.assertEqual([r['id'] for r in rules], list(range(1, len(rules) + 1)))
        for r in rules:
            self.assertEqual(r['action'], {'type': 'block'})
            self.assertNotIn('main_frame', r['condition']['resourceTypes'], 'a page the person opens always opens')
            for domain in r['condition'].get('requestDomains', []):
                self.assertRegex(domain, r'^[a-z0-9-]+(\.[a-z0-9-]+)+$')
        video = re.compile(data_saver._VIDEO_FILE, re.I)
        for address, wanted in (('https://x.test/a/seg-1.m4s?token=1.txt', True), ('https://x.test/live/12.TS', True), ('https://x.test/watch?v=a.mp4', False), ('https://x.test/app.tsx', False), ('https://x.test/main.js', False),
                                ('https://x.test/list.m3u8#t', True), ('https://x.mp4.test/', False)):
            self.assertEqual(bool(video.search(address)), wanted, address)
        for needed in ('googletagmanager.com', 'google.com', 'gstatic.com', 'recaptcha.net', 'stripe.com', 'paypal.com', 'cloudflare.com', 'hcaptcha.com', 'facebook.net', 'cookielaw.org'):
            self.assertNotIn(needed, data_saver._AD_HOSTS, 'pages do not work without it')


class Site(http.server.BaseHTTPRequestHandler):
    PAGE = b"""<!doctype html><link rel="stylesheet" href="/style.css"><img src="/a.png"><video src="/v.mp4" preload="auto"></video><iframe src="http://ads.doubleclick.net:PORT/frame"></iframe>
<script>window.got = {}; for (const [k, u] of [['part', '/seg.m4s'], ['data', '/x.json'], ['ad', 'http://www.googlesyndication.com:PORT/ad.js']]) fetch(u, { mode: 'no-cors' }).then(() => { got[k] = 1; }, () => { got[k] = 0; });</script>"""
    seen = []

    def do_GET(self):
        Site.seen.append((self.headers.get('Host', '').split(':')[0], self.path.split('?')[0], self.headers.get('X-Old-Rule')))
        body = self.PAGE.replace(b'PORT', str(self.server.server_address[1]).encode()) if self.path == '/' else b'x'
        self.send_response(200)
        self.send_header('Content-Type', {'/': 'text/html', '/a.png': 'image/png', '/v.mp4': 'video/mp4', '/style.css': 'text/css'}.get(self.path, 'text/plain'))
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class InTheBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sync_playwright = need_browser()
        cls.dir = tempfile.mkdtemp(prefix='gc_saver_')
        cls.addClassCleanup(shutil.rmtree, cls.dir, True)
        cls.web = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Site)
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.web.server_close)
        cls.addClassCleanup(cls.web.shutdown)
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)

    def visit(self, folder, saver, before=None):
        """What the browser asked for when it opened one page; the first page of a start, as every page."""
        ext = se.prepare_profile_extension('saver-1', folder, VENDOR, RENDERER, 8, 16, cdp_workers=True, saver=saver)
        return self.open(folder, ext)

    def open(self, folder, ext, wait=900):
        Site.seen.clear()
        ctx = self.pw.chromium.launch_persistent_context(folder, executable_path=CHROMIUM, headless=True, ignore_default_args=['--disable-extensions', '--disable-component-extensions-with-background-pages'],
                                                         args=[*ARGS, '--headless=new', '--load-extension=' + ext, '--disable-extensions-except=' + ext, '--host-resolver-rules=MAP * 127.0.0.1'])
        try:
            page = ctx.pages[0]
            page.goto('http://127.0.0.1:%d/' % self.web.server_address[1])
            page.wait_for_timeout(wait)
            return {path for _host, path, _rule in Site.seen}, page.evaluate('window.got'), [rule for _h, _p, rule in Site.seen if rule]
        finally:
            ctx.close()

    def test_what_is_left_out_is_not_asked_for(self):
        folder, everything = os.path.join(self.dir, 'one'), {'/', '/a.png', '/v.mp4', '/seg.m4s', '/x.json', '/style.css', '/ad.js', '/frame'}
        for saver, missing in (({}, set()), ({'images': True}, {'/a.png'}), ({'video': True}, {'/v.mp4', '/seg.m4s'}), ({'ads': True}, {'/ad.js', '/frame'}), ({'images': True, 'video': True, 'ads': True}, {'/a.png', '/v.mp4', '/seg.m4s', '/ad.js', '/frame'}), ({}, set())):
            asked, got, _rules = self.visit(folder, saver)
            self.assertEqual(asked & everything, everything - missing, f'{saver}, in the same profile one start after the other')
            self.assertEqual(got['data'], 1)

    def test_only_a_profile_that_wants_it_has_the_permission(self):
        for saver, wanted in ((None, False), ({}, False), ({'ads': True}, True)):
            ext = se.prepare_profile_extension('saver-2', os.path.join(self.dir, 'two'), VENDOR, RENDERER, 8, 16, cdp_workers=True, saver=saver)
            with open(os.path.join(ext, 'manifest.json'), encoding='utf-8') as f:
                manifest = json.load(f)
            self.assertEqual(('declarativeNetRequest' in manifest['permissions'], 'declarative_net_request' in manifest, os.path.exists(os.path.join(ext, se.SAVER_FILE))), (wanted,) * 3, saver)

    def test_header_rules_of_an_older_version_stay_dead(self):
        """They were stored in the profile, with a permission the extension has given up since.  This one needs that permission again."""
        folder = os.path.join(self.dir, 'three')
        ext, foreign = os.path.join(folder, 'ghostcore_ext'), os.path.join(self.dir, 'other extension')
        rule = "chrome.runtime.onInstalled.addListener(async () => { await chrome.declarativeNetRequest.updateDynamicRules({ removeRuleIds: [1], addRules: [{ id: 1, priority: 1, action: { type: 'modifyHeaders', " \
               "requestHeaders: [{ header: 'X-Old-Rule', operation: 'set', value: '%s' }] }, condition: { resourceTypes: ['main_frame', 'image'] } }] }); });"
        for place, word in ((ext, 'old'), (foreign, 'other')):
            os.makedirs(place)
            with open(os.path.join(place, 'manifest.json'), 'w') as f:
                json.dump({'manifest_version': 3, 'name': 'Old', 'version': '1.0', 'permissions': ['declarativeNetRequest'], 'host_permissions': ['<all_urls>'], 'background': {'service_worker': 'sw.js'}}, f)
            with open(os.path.join(place, 'sw.js'), 'w') as f:
                f.write(rule % word)
        self.open(folder, ext, wait=1500)
        asked, _got, rules = self.open(folder, ext)
        self.assertIn('old', rules, 'the older version really stored one')
        self.open(folder, foreign, wait=1500)
        stored = os.path.join(folder, 'Default', 'DNR Extension Rules')
        self.assertEqual(len(os.listdir(stored)), 2)
        asked, _got, rules = self.visit(folder, {'ads': True})
        self.assertEqual((rules, '/ad.js' in asked), ([], False))
        self.assertIn(profile_move.extension_ids(foreign)[0], os.listdir(stored), 'what another extension has stored is not touched')


if __name__ == '__main__':
    unittest.main()

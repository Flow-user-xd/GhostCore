"""New tabs under the DevTools supervisor: they load at once, and their first script already sees the profile's values.

Found 2026-12-27: Chromium 158 opens the page behind a link with target="_blank" (which has no opener) without a renderer, so nothing there can answer before the page is
resumed.  The supervisor sent its settings one by one, waited for each answer (10 s) and resumed last: such a tab stayed empty for 50 s.  Popups with an opener
(window.open), which the tests and the probe used, were not affected.  Now all settings and the go-ahead go out in one burst.
The browser runs without TZ in its environment, because that variable would hide a missing time zone (Windows has no such help).
Run: python -m unittest tests.test_supervisor_new_tabs -v      (needs Chromium on Linux: GHOSTCORE_TEST_CHROMIUM)"""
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
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))
import cdp_client  # noqa: E402
from cdp_supervisor import CdpSupervisor  # noqa: E402
from server_harness import CHROMIUM, UA, need_browser  # noqa: E402
from test_supervisor_service_worker import RESUME, Browser, attached, run  # noqa: E402

PAGE = b'''<!doctype html><title>x</title>
<a id="blank" target="_blank" href="http://two.test/blank">a</a> <a id="same" target="_blank" href="/same">a</a> <a id="opener" target="_blank" rel="opener" href="http://two.test/opener">a</a>
<form id="form" target="_blank" action="http://two.test/form"></form><iframe src="http://three.test/frame"></iframe>
<script>
  // what the very first script of the page sees
  const first = [Intl.DateTimeFormat().resolvedOptions().timeZone, new Date(2026, 0, 1).getTimezoneOffset(), navigator.hardwareConcurrency, screen.width, JSON.stringify(navigator.userAgentData)];
  fetch('/seen', { method: 'POST', body: JSON.stringify([location.host + location.pathname, first]) });
</script>'''
WANT = ['Asia/Tokyo', -540, 3, 1500, '{"brands":[{"brand":"Chromium","version":"158"}],"mobile":false,"platform":"Windows"}']
SITES = ('one.test', 'two.test', 'three.test')
SETTINGS = {'ua_override': {'userAgent': UA, 'platform': 'Win32', 'userAgentMetadata': {
                'brands': [{'brand': 'Chromium', 'version': '158'}], 'fullVersionList': [], 'fullVersion': '158.0.0.0', 'platform': 'Windows', 'platformVersion': '15.0.0',
                'architecture': 'x86', 'model': '', 'mobile': False}},
            'timezone': 'Asia/Tokyo', 'locale': 'ja-JP', 'cores': 3, 'screen': {'width': 1500, 'height': 900}, 'geolocation': {},
            'bridge_auth': {'host': '127.0.0.1', 'port': 9, 'username': 'x', 'password': 'y'}}               # as in a proxied profile: page loads pass through Fetch


class NewTabs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        need_browser()
        cls.seen, cls.asked = {}, {}

        class Site(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                cls.asked[self.headers['Host'] + self.path.split('?')[0]] = dict(self.headers)
                self.answer(PAGE)

            def do_POST(self):
                where, first = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                cls.seen[where] = (time.time(), first)
                self.answer(b'')

            def answer(self, body):
                self.send_response(200)
                self.send_header('Content-Type', 'text/html')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        cls.web = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Site)
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.port, cls.folder = cdp_client.reserve_port(), tempfile.mkdtemp(prefix='gc_tabs_')
        env = {k: v for k, v in os.environ.items() if k != 'TZ'}
        cls.proc = subprocess.Popen([CHROMIUM, '--no-sandbox', '--headless=new', '--disable-gpu', f'--user-data-dir={cls.folder}', f'--remote-debugging-port={cls.port}', '--no-first-run',
                                     '--no-proxy-server', f'--user-agent={UA}', '--unsafely-treat-insecure-origin-as-secure=' + ','.join('http://' + s for s in SITES), f'--host-resolver-rules=MAP * 127.0.0.1:{cls.web.server_address[1]}', '--silent-launch'],
                                    env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.sup = CdpSupervisor(cls.port, dict(SETTINGS, open_window=True, start_url='http://one.test/'), log=lambda m: None).start()
        if not cls.sup.ready.wait(40):
            cls.tearDownClass()
            raise AssertionError('the supervisor did not get ready')
        cls.wait_for('one.test/')

    @classmethod
    def tearDownClass(cls):
        cls.sup.stop()
        cdp_client.close_browser(cls.port, cls.proc.pid, timeout=10)
        cdp_client.kill_process_tree(cls.proc.pid)
        cdp_client.release_port(cls.port)
        cls.web.shutdown()
        shutil.rmtree(cls.folder, ignore_errors=True)

    @classmethod
    def wait_for(cls, where, limit=20.0):
        end = time.time() + limit
        while where not in cls.seen and time.time() < end:
            time.sleep(0.05)
        return cls.seen.get(where, (0, None))

    def in_first_page(self, expression):
        """Run something in the first tab over the supervisor's own connection, as if the person had clicked."""
        sup = self.sup
        sid = next(s for s, (_tid, kind) in sup._sessions.items() if kind == 'page' and s in self.first_sessions())
        asyncio.run_coroutine_threadsafe(sup._try(sid, 'Runtime.evaluate', {'expression': expression, 'userGesture': True}), sup._loop).result(15)

    def first_sessions(self):
        with cdp_client.CdpConnection(self.port, timeout=10) as c:
            first = next(t['targetId'] for t in c.call('Target.getTargets')['targetInfos'] if t['url'] == 'http://one.test/')
        return [s for s, (tid, _kind) in self.sup._sessions.items() if tid == first]

    def opens(self, where, how):
        self.seen.pop(where, None)
        t0 = time.time()
        how()
        at, first = self.wait_for(where)
        self.assertIsNotNone(first, f'{where} did not load')
        self.assertLess(at - t0, 3.0, f'{where} took {at - t0:.1f} s')
        self.assertEqual(first, WANT, f'{where}: what its first script saw')

    def test_every_way_a_page_opens_a_tab(self):
        self.assertEqual(self.seen['one.test/'][1], WANT)
        frame = self.wait_for('three.test/frame')[1]
        self.assertEqual(frame[:3] + frame[4:], WANT[:3] + WANT[4:], 'a frame of another site')               # (its screen is the page script's job)
        click = lambda i: lambda: self.in_first_page(f'document.getElementById("{i}").click()')
        self.opens('two.test/blank', click('blank'))
        self.opens('one.test/same', click('same'))
        self.opens('two.test/opener', click('opener'))
        self.opens('two.test/form', lambda: self.in_first_page('document.getElementById("form").submit()'))
        self.opens('two.test/noopener', lambda: self.in_first_page('window.open("http://two.test/noopener", "_blank", "noopener")'))
        self.opens('two.test/window', lambda: self.in_first_page('window.open("http://two.test/window")'))
        self.assertEqual(self.sup.stats['auth_given_up'], 0)

    def test_the_first_window_and_every_tab_ghostcore_opens_itself(self):
        """They open empty and get their address when they have their settings.  (Opened with the address, as for a while on 28 Dec 2026, the page is sometimes quicker, and the
        first request always goes out before the tab can log in to the bridge.)"""
        self.assertEqual(self.seen['one.test/'][1], WANT, 'the first window')
        self.assertEqual(self.asked['one.test/'].get('Sec-Fetch-Site'), 'none', 'like an address the person typed')
        for i in range(8):
            self.sup.open_tab(f'http://two.test/own{i}')
        for i in range(8):
            self.assertEqual(self.wait_for(f'two.test/own{i}')[1], WANT)
            self.assertEqual(self.asked[f'two.test/own{i}'].get('Sec-Fetch-Site'), 'none')

    def test_a_tab_another_program_opens_with_an_address_in_it(self):
        """The browser does not hold these, so on a very busy machine a page can be quicker than its settings.  Before the change not a single one was right."""
        right = []
        for i in range(6):
            with cdp_client.CdpConnection(self.port, timeout=10) as c:
                c.call('Target.createTarget', {'url': f'http://two.test/outside{i}'})
            right.append(self.wait_for(f'two.test/outside{i}')[1] == WANT)
        self.assertGreaterEqual(sum(right), 4, right)


class TheOrder(unittest.TestCase):
    """without a browser: the recorder stays silent until a page is resumed, like the page behind a target="_blank" link"""
    def test_a_silent_page_gets_all_settings_and_then_the_go_ahead_at_once(self):
        for kind in ('page', 'iframe'):
            sup = Browser(silent_until_resumed=(kind,))
            run(sup._on_attached(attached('s1', kind, 'T1')), limit=2)
            sent = sup.methods('s1')
            self.assertEqual((sent.count(RESUME), sent[0]), (1, 'Target.setAutoAttach'))
            settings = [i for i, m in enumerate(sent) if m.startswith('Emulation.')]
            self.assertGreaterEqual(len(settings), 4)
            self.assertLess(max(settings), sent.index(RESUME), kind)

    def test_a_second_session_does_not_hold_it_up(self):
        class BothNeeded(Browser):
            """the page only runs (and answers) once every session has said go"""
            async def _try(self, sid, method, params=None):
                self.calls.append((sid, method))
                if method == RESUME:
                    self.go = getattr(self, 'go', set()) | {sid}
                    return {}
                while len(getattr(self, 'go', ())) < 2:
                    await asyncio.sleep(0.01)
                return {}
        sup = BothNeeded()

        async def both():
            await asyncio.gather(sup._on_attached(attached('s1', 'page', 'T1')), sup._on_attached(attached('s2', 'page', 'T1')))
        run(both(), limit=3)

    def test_a_page_that_is_not_held_is_not_resumed(self):
        sup = Browser(silent_until_resumed=())
        run(sup._on_attached(attached('s1', 'page', 'T1', waiting=False)))
        self.assertNotIn(RESUME, sup.methods('s1'))


if __name__ == '__main__':
    unittest.main()

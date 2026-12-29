"""Service and shared workers under the DevTools supervisor, with a real browser: the first line of their script and every later answer show the profile's values, whatever happens to them.

Found 2026-12-29, all of it with the engine GhostCore uses:
  * An installed service worker (its script comes from the disk) was quicker than its settings in a browser that was started again: its first lines read this PC's own core count.
  * Closing the tab a service worker was first used in took the time zone of the worker with it: from then on it showed this PC's own.
  * A service worker whose process was gone (a crashed tab) never came back: it was held at its next start and nobody let it go, and every page behind it waited for ever.
  * A service worker is never stopped while a debugger is attached to it: the ones of all visited websites stayed in memory until the profile was closed.
The browser runs without TZ in its environment, because that variable would hide a missing time zone (Windows has no such help).
Run: python -m unittest tests.test_supervisor_workers -v      (needs Chromium on Linux: GHOSTCORE_TEST_CHROMIUM)"""
import http.server
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
import cdp_client  # noqa: E402
import cdp_supervisor  # noqa: E402
from server_harness import CHROMIUM, UA, need_browser  # noqa: E402

try:
    from websockets.sync.client import connect
except ImportError:
    connect = None

VALUES = 'const values = () => [navigator.hardwareConcurrency, Intl.DateTimeFormat().resolvedOptions().timeZone, new Date(2026, 0, 1).getTimezoneOffset(), navigator.platform];\nconst first = values();\n'
SERVICE = (VALUES + '''const id = Math.random();
self.addEventListener('install', e => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(clients.claim()));
self.addEventListener('fetch', e => { if (e.request.url.endsWith('/ask')) e.respondWith(new Response(JSON.stringify([first, values(), id]))); });''').encode()
SHARED = (VALUES + 'onconnect = e => { e.ports[0].onmessage = () => e.ports[0].postMessage([first, values(), 0]); };').encode()
WANT = [3, 'Asia/Tokyo', -540, 'Win32']
SHIM = "Object.defineProperty(Object.getPrototypeOf(navigator), 'platform', { get: () => 'Win32', configurable: true, enumerable: true });"
SETTINGS = {'ua_override': {'userAgent': UA, 'platform': 'Win32', 'userAgentMetadata': {
                'brands': [{'brand': 'Chromium', 'version': '158'}], 'fullVersionList': [], 'fullVersion': '158.0.0.0', 'platform': 'Windows', 'platformVersion': '15.0.0',
                'architecture': 'x86', 'model': '', 'mobile': False}},
            'timezone': 'Asia/Tokyo', 'locale': 'ja-JP', 'cores': 3, 'geolocation': {}, 'worker_shim': SHIM}


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        kind, body = ('text/javascript', SERVICE if self.path.startswith('/sw') else SHARED) if '.js' in self.path else ('text/html', b'<!doctype html><title>x</title>') if '/ask' not in self.path else ('application/json', b'"not from the worker"')
        self.send_response(200)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class Browser:
    """The engine with the supervisor, and tabs a test can steer."""

    def __init__(self, folder, url):
        self.folder, self.port, self.number = folder, cdp_client.reserve_port(), 0
        env = {k: v for k, v in os.environ.items() if k != 'TZ'}
        self.proc = subprocess.Popen([CHROMIUM, '--no-sandbox', '--headless=new', '--disable-gpu', f'--user-data-dir={folder}', f'--remote-debugging-port={self.port}', '--no-first-run', '--no-proxy-server',
                                      f'--user-agent={UA}', '--silent-launch'], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.said, begin = [], time.time()
        self.sup = cdp_supervisor.CdpSupervisor(self.port, dict(SETTINGS, open_window=True, start_url=url), log=lambda m: self.said.append(f'{time.time() - begin:.1f} {m}')).start()
        if not self.sup.ready.wait(40):
            self.close()
            raise AssertionError('the supervisor did not get ready')

    def ask(self, path, method='GET'):
        with urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{self.port}/json/{path}', method=method), timeout=10) as r:
            return json.loads(r.read())

    def tabs(self, part=''):
        return [t['id'] for t in self.ask('list') if t['type'] == 'page' and part in t['url']]

    def tab(self, url):
        tid = self.ask('new?about:blank', 'PUT')['id']
        self.go(tid, url)
        return tid

    def call(self, tid, method, params=None, seconds=15):
        with connect(f'ws://127.0.0.1:{self.port}/devtools/page/{tid}', max_size=None, open_timeout=10) as ws:
            ws.send(json.dumps({'id': 1, 'method': method, 'params': params or {}}))
            end = time.time() + seconds
            while True:
                message = json.loads(ws.recv(timeout=max(0.01, end - time.time())))
                if message.get('id') == 1:
                    return message.get('result')

    def go(self, tid, url):
        self.call(tid, 'Page.navigate', {'url': url})
        end = time.time() + 10
        while time.time() < end and self.js(tid, 'location.href + document.readyState') != url + 'complete':
            time.sleep(0.05)

    def js(self, tid, text, seconds=15):
        answer = self.call(tid, 'Runtime.evaluate', {'expression': text, 'awaitPromise': True, 'returnByValue': True}, seconds)
        return answer['result'].get('value') if answer else None                 # (None: just then the tab was between two pages)

    def renderers(self):
        found = []
        for line in subprocess.run(['ps', '-eo', 'pid,args'], capture_output=True, text=True).stdout.splitlines():
            if self.folder in line and '--type=renderer' in line:
                found.append(int(line.split()[0]))
        return found

    def close(self):
        self.sup.stop()
        self.proc.terminate()
        self.proc.wait(15)


ASK = "fetch('ask').then(r => r.json())"
ASK_SHARED = "new Promise(ok => { const w = new SharedWorker('/shared.js'); w.port.onmessage = e => ok(e.data); w.port.postMessage(1); })"


def install(names):
    """Registers one service worker per folder and waits until all of them run the show."""
    return '''Promise.all(%s.map(n => navigator.serviceWorker.register('/sw.js?' + n, { scope: '/' + n + '/' }).then(r => new Promise(ok => {
        const t = setInterval(() => { if (r.active && r.active.state === 'activated') { clearInterval(t); ok(1); } }, 20); })))).then(a => a.length)''' % json.dumps(names)


@unittest.skipIf(connect is None, 'needs websockets')
class Workers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        need_browser()
        cls.web = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Site)
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.url = f'http://localhost:{cls.web.server_address[1]}/'

    @classmethod
    def tearDownClass(cls):
        cls.web.shutdown()
        cls.web.server_close()

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix='gc_workers_')
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.browser = None
        self.addCleanup(lambda: self.browser and self.browser.close())
        self.start()

    def start(self):
        self.browser = Browser(self.folder, self.url)
        end, self.page = time.time() + 15, None
        while time.time() < end:                      # (the list names the address as soon as the tab is on its way there, and for a moment the empty page again: ask the page itself)
            for tid in self.browser.tabs():
                if self.browser.js(tid, 'location.href + document.readyState') == self.url + 'complete':
                    self.page = tid
                    return
            time.sleep(0.05)
        self.fail(f'the start page is not there: {self.browser.ask("list")} {self.browser.sup.stats} {self.browser.said[-12:]}')

    def fits(self, answer, when):
        self.assertIsInstance(answer, list, when)
        self.assertEqual(answer[:2], [WANT, WANT], f'{when}: the first line, and now')
        return answer[2]

    def test_an_installed_one_in_a_browser_that_is_started_again(self):
        names = [f'p{n}' for n in range(8)]
        self.assertEqual(self.browser.js(self.page, install(names)), len(names))
        self.browser.go(self.page, self.url + 'p0/')
        self.fits(self.browser.js(self.page, ASK), 'new')
        self.browser.close()
        self.start()
        for name in names:                                                    # each of them starts now, from the disk
            self.browser.go(self.page, f'{self.url}{name}/')
            self.fits(self.browser.js(self.page, ASK), name)

    def test_the_tab_it_was_first_used_in_is_closed(self):
        self.browser.js(self.page, install(['a']))
        self.browser.go(self.page, self.url + 'a/')
        self.fits(self.browser.js(self.page, ASK_SHARED), 'shared')
        first = self.fits(self.browser.js(self.page, ASK), 'new')
        for when in ('the first tab closed', 'the second one too'):
            tab = self.browser.tab(self.url + 'a/')
            self.fits(self.browser.js(tab, ASK_SHARED), 'shared')
            self.browser.call(tab, 'Target.closeTarget', {'targetId': self.page})
            self.page = tab
            time.sleep(1)
            self.assertEqual(self.fits(self.browser.js(tab, ASK), when), first, 'still the same instance')
            self.fits(self.browser.js(tab, ASK_SHARED), 'shared, ' + when)

    def test_its_process_is_gone(self):
        self.browser.js(self.page, install(['a']))
        self.browser.go(self.page, self.url + 'a/')
        first = self.fits(self.browser.js(self.page, ASK), 'new')
        for pid in self.browser.renderers():
            os.kill(pid, signal.SIGKILL)
        time.sleep(0.5)
        self.browser.go(self.page, self.url + 'a/')                           # (the page itself comes through the worker)
        self.assertNotEqual(self.fits(self.browser.js(self.page, ASK, 8), 'after a crash'), first)
        self.assertEqual(self.browser.js(self.page, '[navigator.hardwareConcurrency, Intl.DateTimeFormat().resolvedOptions().timeZone, new Date(2026, 0, 1).getTimezoneOffset()]'), WANT[:3], 'the page too')

    def test_the_ones_of_closed_websites_do_not_stay(self):
        with mock.patch.multiple(cdp_supervisor, LOOK_SECONDS=0.2, ALONE_SECONDS=1):
            self.browser.close()
            self.start()
            self.browser.js(self.page, install(['a']))
            self.browser.go(self.page, self.url + 'a/')
            first = self.fits(self.browser.js(self.page, ASK), 'new')
            time.sleep(2)
            self.assertNotIn('let_go', self.browser.sup.stats, 'its page is open')
            self.browser.go(self.page, 'about:blank')
            time.sleep(2.5)
            self.assertEqual(self.browser.sup.stats.get('let_go'), 1)
            self.browser.go(self.page, self.url + 'a/')                       # back before the browser stopped it
            self.assertEqual(self.browser.js(self.page, ASK)[1], WANT)
            self.browser.go(self.page, 'about:blank')
            end = time.time() + 60
            while time.time() < end and [t for t in self.browser.ask('list') if t['type'] == 'service_worker' and self.url in t['url']]:
                time.sleep(1)
            self.assertLess(time.time(), end, 'the browser stops it as usual')
            self.browser.go(self.page, self.url + 'a/')
            self.assertNotEqual(self.fits(self.browser.js(self.page, ASK), 'started again'), first)


if __name__ == '__main__':
    unittest.main()

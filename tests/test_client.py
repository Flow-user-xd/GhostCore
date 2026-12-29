"""ghostcore_client.py and the two examples, against a real server with real browsers.
Run: python -m unittest tests.test_client -v      (needs Chromium on Linux: GHOSTCORE_TEST_CHROMIUM; Playwright, and puppeteer-core in GHOSTCORE_TEST_NODE_PATH, when they are there)"""
import http.server
import os
import shutil
import subprocess
import sys
import threading
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
import ghostcore_client  # noqa: E402
from ghostcore_client import GhostCore, GhostCoreError  # noqa: E402
from server_harness import Server, need_browser, profile  # noqa: E402


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b'<!doctype html><title>It works</title>'
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class Client(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        need_browser()
        cls.s = Server([profile('p-1', 'Shop Berlin'), profile('p-2', 'Twin'), profile('p-3', 'Twin'), profile('p-4', 'Locked')], [], browser=True)
        cls.web = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Site)
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.url = f'http://127.0.0.1:{cls.web.server_address[1]}/'
        cls.g = GhostCore(cls.s.token, f'http://127.0.0.1:{cls.s.port}/')

    @classmethod
    def tearDownClass(cls):
        cls.web.shutdown()
        cls.web.server_close()
        cls.s.close()

    def status(self, pid):
        return next(p['status'] for p in self.g.profiles() if p['id'] == pid)

    def fails(self, words, call, *args, **more):
        with self.assertRaises(GhostCoreError) as e:
            call(*args, **more)
        self.assertIn(words, str(e.exception))
        return e.exception

    def test_open_look_close(self):
        with self.g.opened('Shop Berlin') as shop:
            self.assertEqual((shop.id, shop.was_open, self.status('p-1')), ('p-1', False, 'running'))
            self.assertRegex(shop.address, r'^http://127\.0\.0\.1:\d+$')
            with self.g.opened('p-1') as again:
                self.assertEqual((again.address, again.was_open), (shop.address, True))
            self.assertEqual(self.status('p-1'), 'running', 'it was open before, so it stays open')
        self.assertEqual(self.status('p-1'), 'stopped')

    def test_what_goes_wrong_is_said(self):
        self.assertEqual(self.fails('There is no profile "Nobody"', self.g.start, 'Nobody').status, 404)
        self.assertIn('p-2, p-3', str(self.fails('2 profiles are called "Twin"', self.g.start, 'Twin')))
        self.assertEqual(self.fails('', GhostCore('wrong', self.g.address).profiles).status, 401)
        self.assertEqual(self.fails('Does it run?', GhostCore('x', 'http://127.0.0.1:9').profiles).status, 0)
        self.g.start('p-2', automation=False)
        self.fails('without an automation port', self.g.start, 'p-2')
        self.g.stop('p-2')
        self.g.call('/api/profiles/password', {'id': 'p-4', 'new': 'correct horse'})
        self.assertEqual(self.fails('has a password', self.g.start, 'Locked').ask, 'password')
        with self.g.opened('Locked', password='correct horse') as it:
            self.assertTrue(it.address)

    def test_where_the_token_comes_from(self):
        folder = os.path.join(self.s.tmp, 'script')
        os.makedirs(folder)
        shutil.copy(os.path.join(ROOT, 'ghostcore_client.py'), folder)
        env = {k: v for k, v in os.environ.items() if not k.startswith('GHOSTCORE_')}
        run = lambda **more: subprocess.run([sys.executable, '-c', 'import ghostcore_client as c; print(c.GhostCore().token)'], cwd=folder, env={**env, **more}, capture_output=True, text=True)
        self.assertIn('No token', run().stderr)
        self.assertEqual(run(GHOSTCORE_TOKEN='abc').stdout.strip(), 'abc')
        with open(os.path.join(folder, 'ghostcore.token'), 'w', encoding='utf-8') as f:
            f.write('def\n')
        self.assertEqual(run().stdout.strip(), 'def')

    def test_a_proxy_of_the_system_is_not_asked(self):
        with mock.patch.dict(os.environ, {'http_proxy': 'http://127.0.0.1:9', 'HTTP_PROXY': 'http://127.0.0.1:9', 'no_proxy': '', 'NO_PROXY': ''}):
            self.assertEqual(len(self.g.profiles()), 4)

    def example(self, *command, **more):
        env = {**os.environ, 'GHOSTCORE_URL': self.g.address, 'GHOSTCORE_TOKEN': self.s.token, **more}
        return subprocess.run([*command, 'Shop Berlin', self.url], env=env, capture_output=True, text=True, timeout=90)

    def test_the_playwright_example(self):
        try:
            import playwright  # noqa: F401
        except ImportError:
            self.skipTest('Playwright is not installed')
        done = self.example(sys.executable, os.path.join(ROOT, 'examples', 'playwright_example.py'))
        self.assertEqual((done.stdout.strip(), done.returncode), ('It works', 0), done.stderr[-800:])
        self.assertEqual(self.status('p-1'), 'stopped')

    def test_the_puppeteer_example(self):
        where = os.environ.get('GHOSTCORE_TEST_NODE_PATH', '')
        if not shutil.which('node') or not os.path.isdir(os.path.join(where, 'puppeteer-core')):
            self.skipTest('puppeteer-core is not installed')
        done = self.example('node', os.path.join(ROOT, 'examples', 'puppeteer_example.js'), NODE_PATH=where)
        self.assertEqual((done.stdout.strip(), done.returncode), ('It works', 0), done.stderr[-800:])
        self.assertEqual(self.status('p-1'), 'stopped')


class WithoutABrowser(unittest.TestCase):
    def test_the_examples_are_well_written(self):
        for name in ('playwright_example.py',):
            with open(os.path.join(ROOT, 'examples', name), encoding='utf-8') as f:
                compile(f.read(), name, 'exec')
        if shutil.which('node'):
            done = subprocess.run(['node', '--check', os.path.join(ROOT, 'examples', 'puppeteer_example.js')], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('ghostcore_client import GhostCore', ghostcore_client.__doc__)


if __name__ == '__main__':
    unittest.main()

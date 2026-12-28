"""Starting and ending browsers through the real server with a real Chromium: profiles started together, a window the person closes, a GhostCore
restart while browsers are open, and a browser that does not start.
Run: python -m unittest tests.test_launch_and_restart -v      (needs Chromium on Linux: GHOSTCORE_TEST_CHROMIUM)"""
import asyncio
import http.server
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))
import cdp_client  # noqa: E402
from server_harness import Server, need_browser, profile  # noqa: E402


class SocksProxy:
    """A small SOCKS5 proxy with a login that sends every connection to one local web server and remembers the names it was asked for."""

    def __init__(self, web_port, user=b'shop', password=b'right'):
        self.web_port, self.user, self.password, self.asked = web_port, user, password, []
        self.sock = socket.socket()
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(50)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(c,), daemon=True).start()

    def _one(self, c):
        try:
            head = c.recv(2)
            c.recv(head[1])
            c.sendall(b'\x05\x02')
            c.recv(1)
            user = c.recv(c.recv(1)[0])
            password = c.recv(c.recv(1)[0])
            c.sendall(b'\x01\x00' if (user, password) == (self.user, self.password) else b'\x01\x01')
            if (user, password) != (self.user, self.password):
                return c.close()
            kind = c.recv(4)[3]
            name = c.recv(c.recv(1)[0]).decode() if kind == 3 else socket.inet_ntoa(c.recv(4)) if kind == 1 else c.recv(16).hex()
            port = int.from_bytes(c.recv(2), 'big')
            self.asked.append((name, port))
            if port != 80:
                c.sendall(b'\x05\x05\x00\x01\x00\x00\x00\x00\x00\x00')
                return c.close()
            c.sendall(b'\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00')
            up = socket.create_connection(('127.0.0.1', self.web_port))
            for a, b in ((c, up), (up, c)):
                threading.Thread(target=self._pump, args=(a, b), daemon=True).start()
        except (OSError, IndexError):
            c.close()

    @staticmethod
    def _pump(a, b):
        try:
            while True:
                data = a.recv(65536)
                if not data:
                    break
                b.sendall(data)
        except OSError:
            pass
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b'<!doctype html><title>shop</title><script>document.title = Intl.DateTimeFormat().resolvedOptions().timeZone</script>'
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def in_new_tab(port, url, wait=8.0):
    """Open a tab in the browser on `port` and return its title once it has loaded (the page writes its time zone there)."""
    with cdp_client.CdpConnection(port, timeout=20) as c:
        target = c.call('Target.createTarget', {'url': url})['targetId']
        deadline, info = time.time() + wait, {}
        while time.time() < deadline:
            info = next((t for t in c.call('Target.getTargets')['targetInfos'] if t['targetId'] == target), {})
            if '/' in info.get('title', '') and info['title'] not in url:          # (until the page has a title of its own, the browser calls it by its address)
                break
            time.sleep(0.2)
        c.call('Target.closeTarget', {'targetId': target})
        return info.get('title', '')


def open_with_port(s, pid):
    """Start the profile with an automation port and wait for it; returns the port (these tests look into the browser from outside)."""
    s.call('POST', '/api/profiles/launch', {'id': pid, 'automation': True})
    return int(s.wait_active([pid])['activePids'][pid].split()[1])


class WithBrowser(unittest.TestCase):
    """Browsers with the automation port switched on.  (Without it nobody but GhostCore can look into them: see OnThePrivateLine.)"""

    @classmethod
    def setUpClass(cls):
        need_browser()
        cls.web = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Page)
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.upstream = SocksProxy(cls.web.server_address[1])

    @classmethod
    def tearDownClass(cls):
        cls.web.shutdown()

    def proxied(self, pid, zone='Asia/Tokyo'):
        return profile(pid, pid, {'enabled': True, 'type': 'SOCKS5', 'ip': '127.0.0.1', 'port': str(self.upstream.port), 'username': 'shop', 'password': 'right',
                                  'timezone': zone, 'locale': 'ja-JP', 'acceptLanguage': 'ja-JP,ja;q=0.9'})

    def test_profiles_started_together_get_a_port_and_an_identity_of_their_own(self):
        places = {'p-de': ('Europe/Berlin', 'de-DE'), 'p-jp': ('Asia/Tokyo', 'ja-JP'), 'p-br': ('America/Sao_Paulo', 'pt-BR')}
        profiles = [profile(i, i, {'enabled': True, 'type': 'SOCKS5', 'ip': '127.0.0.1', 'port': str(self.upstream.port), 'username': 'shop', 'password': 'right',
                                   'timezone': z, 'locale': l, 'acceptLanguage': l}) for i, (z, l) in places.items()]
        with Server(profiles, [], browser=True) as s:
            threads = [threading.Thread(target=s.call, args=('POST', '/api/profiles/launch', {'id': i, 'automation': True})) for i in places]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            active = s.wait_active(places)
            self.assertEqual(set(active['activePids']), set(places), s.output()[-1500:])
            ports = {i: int(v.split()[1]) for i, v in active['activePids'].items()}
            self.assertEqual(len(set(ports.values())), 3)
            self.assertEqual({i: in_new_tab(p, 'http://shop.test/') for i, p in ports.items()}, {i: z for i, (z, _l) in places.items()})
            # a second click on "Run" starts nothing new
            self.assertTrue(s.call('POST', '/api/profiles/launch', {'id': 'p-de'})[1]['alreadyRunning'])

    def test_every_start_is_as_good_as_the_first(self):
        """The browser stores an extension's service worker at the first start.  From the second one on, ours had the bridge password of the first: it never reported in, the
        first page waited three seconds, and a tab opened by a script did not load."""
        with Server([self.proxied('p-1')], [], browser=True) as s:
            for start in range(3):
                port = open_with_port(s, 'p-1')
                t0 = time.time()
                self.assertEqual(in_new_tab(port, f'http://shop.test/{start}'), 'Asia/Tokyo', f'start {start}: the page did not load')
                self.assertLess(time.time() - t0, 2.5, f'start {start}')
                for _ in range(40):
                    bridge = s.call('GET', '/api/profiles/diagnostics')[1]['profiles']['p-1']['bridge']
                    if bridge['extensionReady']:
                        break
                    time.sleep(0.1)
                self.assertTrue(bridge['extensionReady'], f'start {start}: the extension did not report in')
                self.assertEqual(s.call('POST', '/api/profiles/stop', {'id': 'p-1'})[1]['outcome'], 'graceful')

    def test_after_a_restart_of_ghostcore_an_open_browser_gets_its_proxy_and_time_zone_back(self):
        with Server([self.proxied('p-1')], [], browser=True) as s:
            port = open_with_port(s, 'p-1')
            self.assertEqual(in_new_tab(port, 'http://shop.test/one'), 'Asia/Tokyo')
            s.stop(kill=True)
            time.sleep(1.0)
            self.assertNotEqual(in_new_tab(port, 'http://shop.test/two', 3), 'Asia/Tokyo', 'without GhostCore there is no way out: the browser must not go around the proxy')
            before = len(self.upstream.asked)
            s.start()
            active = s.wait_active(['p-1'])
            self.assertEqual(active['notes'], {}, s.output()[-1500:])
            time.sleep(1.5)
            self.assertEqual(in_new_tab(port, 'http://shop.test/three'), 'Asia/Tokyo', s.output()[-2500:])
            self.assertIn(('shop.test', 80), self.upstream.asked[before:])
            self.assertEqual(s.call('POST', '/api/profiles/stop', {'id': 'p-1'})[1]['outcome'], 'graceful')

    def test_a_profile_whose_proxy_was_changed_in_the_meantime_is_not_connected_to_the_new_one(self):
        with Server([self.proxied('p-1')], [], browser=True) as s:
            s.call('POST', '/api/profiles/launch', {'id': 'p-1'})
            s.wait_active(['p-1'])
            s.stop(kill=True)
            stored = json.loads(s.file('profiles.json'))
            stored[0]['proxy']['ip'] = '127.0.0.2'
            with open(os.path.join(s.app, 'profiles.json'), 'w', encoding='utf-8') as f:
                json.dump(stored, f)
            s.start()
            active = s.wait_active(['p-1'])
            self.assertIn('lost its proxy connection', ' '.join(active['notes'].get('p-1', [])))

    def test_a_window_closed_by_the_person_leaves_no_open_port_behind(self):
        with Server([self.proxied('p-1')], [], browser=True) as s:
            port = open_with_port(s, 'p-1')
            bridge = int(re.search(r'Proxy Bridge active: 127\.0\.0\.1:(\d+)', s.output()).group(1))
            socket.create_connection(('127.0.0.1', bridge), timeout=2).close()
            cdp_client.close_browser(port, timeout=10)
            for _ in range(40):                      # nobody has to look at the dashboard for this
                time.sleep(0.25)
                try:
                    socket.create_connection(('127.0.0.1', bridge), timeout=1).close()
                except OSError:
                    break
            else:
                self.fail('the proxy connection of the closed window is still open')
            self.assertEqual(s.call('GET', '/api/profiles/active')[1]['activePids'], {})

    def test_the_start_page_is_opened_with_the_profiles_time_zone(self):
        p = self.proxied('p-1')
        p['startUrl'] = 'http://shop.test/start'
        with Server([p], [], browser=True) as s:
            port = open_with_port(s, 'p-1')
            with cdp_client.CdpConnection(port, timeout=20) as c:
                for _ in range(40):
                    titles = [t.get('title') for t in c.call('Target.getTargets')['targetInfos'] if t.get('type') == 'page']
                    if 'Asia/Tokyo' in titles:
                        break
                    time.sleep(0.25)
            self.assertIn('Asia/Tokyo', titles)

    def test_a_profile_deleted_while_it_starts_leaves_no_window_and_no_folder(self):
        with Server([self.proxied('p-1'), self.proxied('p-2')], [], browser=True) as s:
            started = s.call('POST', '/api/profiles/launch', {'id': 'p-1', 'automation': True})[1]
            folder = started['userDataDir']
            status, answer = s.call('POST', '/api/profiles/delete', {'ids': ['p-1'], 'erase': True})
            self.assertEqual((status, answer['notErased'], [p['id'] for p in answer['profiles']]), (200, [], ['p-2']), s.output()[-1500:])
            time.sleep(1.0)
            active = s.call('GET', '/api/profiles/active')[1]
            self.assertEqual((active['activePids'], active['launching']), ({}, []))
            self.assertIsNone(cdp_client.browser_version_info(started['port'], 1.0), 'a window without a profile is still open')
            self.assertFalse(os.path.exists(folder))

    def test_overrides_come_back_after_the_devtools_connection_was_lost(self):
        """The supervisor's connection breaks and the browser is too busy to answer for a moment: that is no reason to give up on it for good."""
        import cdp_supervisor
        import stealth_engine
        real, down = cdp_client.browser_ws_url, {'until': 0.0}

        def slow(port, timeout=1.5):
            return None if time.time() < down['until'] else real(port, timeout)

        def zone(port, where):
            """(the browser does not hold a tab that is opened from outside, so on a busy machine its first script can be quicker than the settings: look more than once)"""
            for _ in range(8):
                seen = in_new_tab(port, 'http://shop.test/' + where)
                if seen == 'Asia/Tokyo':
                    break
                time.sleep(0.5)
            return seen
        with Server([], [], browser=True) as s:
            port = cdp_client.reserve_port()
            folder = os.path.join(s.tmp, 'lone')
            proc = subprocess.Popen([s.env['GHOSTCORE_CHROMIUM_PATH'], f'--user-data-dir={folder}', f'--remote-debugging-port={port}', '--no-first-run', '--no-proxy-server',
                                     '--host-resolver-rules=MAP shop.test 127.0.0.1:%d' % self.web.server_address[1], 'about:blank'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            sup = None
            try:
                with mock.patch.object(cdp_supervisor.cdp_client, 'browser_ws_url', slow):
                    sup = cdp_supervisor.CdpSupervisor(port, {'timezone': 'Asia/Tokyo', 'expected_pid': proc.pid, 'user_data_dir': folder}, log=lambda m: None).start()
                    self.assertTrue(sup.ready.wait(30))
                    self.assertEqual(zone(port, 'a'), 'Asia/Tokyo')
                    down['until'] = time.time() + 2.5
                    asyncio.run_coroutine_threadsafe(sup._ws._ws.close(), sup._loop).result(10)
                    time.sleep(3.0)
                    self.assertEqual((zone(port, 'b'), sup.state), ('Asia/Tokyo', 'active'))
                    cdp_client.close_browser(port, proc.pid, timeout=10)
                    for _ in range(40):
                        if sup.state == 'ended':
                            break
                        time.sleep(0.25)
                    self.assertEqual(sup.state, 'ended', 'a closed browser is not waited for')
            finally:
                if sup:
                    sup.stop()
                stealth_engine.stop_supervisor(port)
                cdp_client.kill_process_tree(proc.pid)
                cdp_client.release_port(port)


class WithoutBrowser(unittest.TestCase):
    """What the person is told when a start does not work."""

    @unittest.skipIf(sys.platform == 'win32', 'uses a shell script as the browser')
    def test_a_browser_that_ends_at_once_is_reported_and_leaves_nothing_behind(self):
        with Server([profile('p-1', 'Alpha', {'enabled': True, 'type': 'HTTP', 'ip': '127.0.0.1', 'port': '9', 'timezone': 'UTC'})], [], start=False) as s:
            broken = os.path.join(s.tmp, 'broken.sh')
            with open(broken, 'w', encoding='utf-8') as f:
                f.write('#!/bin/sh\nexit 3\n')
            os.chmod(broken, 0o755)
            s.env['GHOSTCORE_CHROMIUM_PATH'] = broken
            s.start()
            status, answer = s.call('POST', '/api/profiles/launch', {'id': 'p-1'})
            self.assertEqual((status, answer['success']), (200, True))
            for _ in range(60):
                active = s.call('GET', '/api/profiles/active')[1]
                if active['errors']:
                    break
                time.sleep(0.25)
            self.assertIn('closed right after it was started (code 3)', active['errors']['p-1']['text'])
            self.assertEqual((active['activePids'], active['launching']), ({}, []))
            bridge = int(re.search(r'Proxy Bridge active: 127\.0\.0\.1:(\d+)', s.output()).group(1))
            with self.assertRaises(OSError):
                socket.create_connection(('127.0.0.1', bridge), timeout=1).close()

    def test_a_profile_that_wants_a_proxy_is_never_started_without_one(self):
        bad = [('', '1080'), ('1.2.3.4', ''), ('1.2.3.4', '70000'), ('1.2.3.4', 'abc'), ('user:pw@1.2.3.4', '1080'), ('1.2.3.4/x', '1080')]
        profiles = [profile(f'p-{i}', f'p {i}', {'enabled': True, 'type': 'SOCKS5', 'ip': ip, 'port': port}) for i, (ip, port) in enumerate(bad)]
        with Server(profiles, [], env={'GHOSTCORE_CHROMIUM_PATH': sys.executable}) as s:
            for i, address in enumerate(bad):
                status, answer = s.call('POST', '/api/profiles/launch', {'id': f'p-{i}'})
                self.assertEqual(status, 400, address)
                self.assertIn('proxy', answer['error'].lower(), address)
            self.assertEqual(s.call('GET', '/api/profiles/active')[1]['launching'], [])

    def test_a_missing_engine_and_a_missing_profile_say_so(self):
        with Server([profile('p-1')], [], env={'GHOSTCORE_CHROMIUM_PATH': '/no/such/browser'}) as s:
            if not s.call('GET', '/api/profiles')[1]['chromeAvailable']:
                status, answer = s.call('POST', '/api/profiles/launch', {'id': 'p-1'})
                self.assertEqual((status, answer.get('notInstalled')), (500, True))
            status, answer = s.call('POST', '/api/profiles/launch', {'id': 'nobody'})
            self.assertEqual(status, 404)
            self.assertIn('does not exist', answer['error'])


class WhatABackupFileMayName(unittest.TestCase):
    """A profile can come from somebody else's backup file."""

    def test_a_start_page_is_an_address_and_never_a_switch(self):
        import server
        for text, page in (('https://example.com/a?b=1', 'https://example.com/a?b=1'), ('http://example.com', 'http://example.com'), ('--proxy-server=http://203.0.113.9:1', 'about:blank'),
                           ('javascript:alert(1)', 'about:blank'), ('file:///C:/x', 'about:blank'), ('', 'about:blank'), (None, 'about:blank'), (['--x'], 'about:blank'),
                           ('https://example.com/ --load-extension=x', 'about:blank')):
            seen = {}

            def launch(**kw):
                seen.update(kw)
                kw['details']['user_data_dir'] = self.id()
                return 1, 2, None
            p = dict(profile('p-1'), startUrl=text)
            with mock.patch.object(server.stealth_engine, 'launch_stealth_profile', launch), mock.patch.object(server.cdp_client, 'write_runtime_marker'):
                server.open_profile(p, 2)
            self.assertEqual(seen['url'], page, text)

    def test_an_extension_on_another_computer_is_not_even_looked_at(self):
        import stealth_engine
        paths = ['\\\\server\\share\\ext', '//server/share/ext.crx', '"\\\\server\\share\\ext"', '\\\\?\\UNC\\server\\share\\ext', '/\\server/share']
        with mock.patch.object(stealth_engine.os.path, 'exists', side_effect=AssertionError('asked')):
            good, notes = stealth_engine.usable_extensions(paths, 'x')
        self.assertEqual((good, len(notes)), ([], len(paths)))
        self.assertIn('another computer', notes[0])


class ExtensionFiles(unittest.TestCase):
    def test_the_browser_sees_a_new_extension_at_every_start(self):
        import stealth_engine
        with tempfile.TemporaryDirectory() as folder:
            seen = []
            for now in (1.9e9, 1.9e9 + 0.002, 1.9e9 + 70000):
                with mock.patch.object(stealth_engine.time, 'time', lambda now=now: now):
                    stealth_engine._copy_extension(folder)
                with open(os.path.join(folder, 'manifest.json'), encoding='utf-8') as f:
                    manifest = json.load(f)
                worker = manifest['background']['service_worker']
                self.assertEqual([n for n in os.listdir(folder) if n.endswith('background.js')], sorted(['background.js', worker], key=os.listdir(folder).index), 'files of earlier starts are gone')
                with open(os.path.join(folder, worker), encoding='utf-8') as f, open(os.path.join(ROOT, 'ghostcore_extension', 'background.js'), encoding='utf-8') as own:
                    self.assertEqual(f.read(), own.read())
                self.assertRegex(manifest['version'], r'^\d+(\.\d+){3}$')
                self.assertTrue(all(int(part) < 65536 for part in manifest['version'].split('.')))
                self.assertEqual(manifest['version_name'].count('.'), 2)
                seen.append((manifest['version'], worker))
        self.assertEqual(len({v for v, _w in seen}), 3)
        self.assertEqual(len({w for _v, w in seen}), 3)


class BrowserEnvironment(unittest.TestCase):
    def test_ghostcores_own_variables_stay_out_of_the_browser(self):
        import stealth_engine
        from unittest import mock
        with mock.patch.dict(os.environ, {'GHOSTCORE_API_TOKEN': 'secret-secret-secret', 'GHOSTCORE_PORT': '3000', 'PATH': '/bin'}):
            env = stealth_engine.browser_environment('Asia/Calcutta')
        self.assertEqual([k for k in env if k.upper().startswith('GHOSTCORE')], [])
        self.assertEqual((env['TZ'], env['PATH']), ('Asia/Kolkata', '/bin'))


if __name__ == '__main__':
    unittest.main()

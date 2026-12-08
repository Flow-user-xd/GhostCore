"""Exit-IP geolocation: the time zone / language of a proxied profile must come from the address websites will see
(the proxy's exit), asked THROUGH the proxy, and never from a lookup of the proxy's own address.

Everything is local: a fake upstream proxy that really tunnels, and a fake lookup service on 127.0.0.1.  The server code
runs in a throw-away copy of the project with HOME pointed at a temp folder.  Run: python -m unittest discover -s tests -v"""
import base64
import http.server
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
COPY = ['server.py', 'secure_store.py', 'client_hints.py', 'gpu_strings.py', 'os_support.py', 'stealth_engine.py', 'cdp_supervisor.py', 'proxy_bridge.py', 'store.py',
        'cdp_client.py', 'cookie_ops.py', 'geo_lookup.py', 'host_info.py', 'profile_rules.py']
UP_USER, UP_PASS = 'geo-user', 'sup3r-secret-pw-4711'

DE_ANSWER = {'success': True, 'ip': '203.0.113.7', 'country_code': 'DE', 'country': 'Germany', 'city': 'Frankfurt',
             'timezone': {'id': 'Europe/Berlin'}, 'latitude': 50.11, 'longitude': 8.68, 'flag': {'emoji': '🇩🇪'}}


def pipe(a, b):
    try:
        while True:
            data = a.recv(8192)
            if not data:
                break
            b.sendall(data)
    except OSError:
        pass
    finally:
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def read_head(conn):
    data = b''
    conn.settimeout(4)
    while b'\r\n\r\n' not in data:
        chunk = conn.recv(4096)
        if not chunk:
            break
        data += chunk
    return data


class Listener:
    def __init__(self):
        self.srv = socket.socket()
        self.srv.bind(('127.0.0.1', 0))
        self.srv.listen(16)
        self.port = self.srv.getsockname()[1]
        self.connections = 0
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            self.connections += 1
            threading.Thread(target=self._safe, args=(conn,), daemon=True).start()

    def _safe(self, conn):
        try:
            self.serve(conn)
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def close(self):
        self.srv.close()


class TunnelingHttpUpstream(Listener):
    """HTTP proxy that really tunnels CONNECT and records the target and whether credentials were presented."""

    def __init__(self):
        self.targets, self.auth = [], []
        super().__init__()

    def serve(self, conn):
        conn.settimeout(4)
        head = conn.recv(4096)
        if not head.startswith(b'CONNECT'):
            conn.sendall(b'HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n')   # answers the bridge's protocol probe at once
            return
        while b'\r\n\r\n' not in head:
            more = conn.recv(4096)
            if not more:
                break
            head += more
        target = head.split(b' ')[1].decode()
        self.targets.append(target)
        for line in head.split(b'\r\n'):
            if line.lower().startswith(b'proxy-authorization:'):
                self.auth.append(line.split(b':', 1)[1].strip().decode())
        host, port = target.rsplit(':', 1)
        remote = socket.create_connection((host, int(port)), timeout=4)
        try:
            conn.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
            conn.settimeout(None)
            remote.settimeout(None)
            threading.Thread(target=pipe, args=(remote, conn), daemon=True).start()
            pipe(conn, remote)
        finally:
            remote.close()


class TunnelingSocks5Upstream(Listener):
    def __init__(self):
        self.targets = []
        super().__init__()

    @staticmethod
    def _exact(conn, n):
        buf = b''
        while len(buf) < n:
            chunk = conn.recv(n - len(buf))
            if not chunk:
                raise OSError('closed')
            buf += chunk
        return buf

    def serve(self, conn):
        conn.settimeout(4)
        ver, nmethods = self._exact(conn, 2)
        methods = self._exact(conn, nmethods)
        if 2 in methods:
            conn.sendall(b'\x05\x02')
            self._exact(conn, 1)
            self._exact(conn, self._exact(conn, 1)[0])
            self._exact(conn, self._exact(conn, 1)[0])
            conn.sendall(b'\x01\x00')
        else:
            conn.sendall(b'\x05\x00')
        _, _, _, atyp = self._exact(conn, 4)
        host = self._exact(conn, self._exact(conn, 1)[0]).decode() if atyp == 3 else socket.inet_ntoa(self._exact(conn, 4))
        port = struct.unpack('!H', self._exact(conn, 2))[0]
        self.targets.append(f'{host}:{port}')
        remote = socket.create_connection((host, port), timeout=4)
        try:
            conn.sendall(b'\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00')
            conn.settimeout(None)
            remote.settimeout(None)
            threading.Thread(target=pipe, args=(remote, conn), daemon=True).start()
            pipe(conn, remote)
        finally:
            remote.close()


class FakeGeoService:
    """Answers GET /json with whatever `answer` is."""

    def __init__(self, answer):
        outer = self
        self.hits = 0
        self.answer = answer

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                outer.hits += 1
                body = json.dumps(outer.answer).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


SCENARIO = r'''
import json, os, sys
sys.path.insert(0, os.getcwd())
import server, geo_lookup
from unittest import mock
proxy = json.loads(os.environ['SCN_PROXY'])
what = os.environ['SCN_WHAT']
out = {}
if what == 'exit':
    out['geo'] = server.resolve_exit_geo(proxy)
elif what == 'exit_twice':
    out['first'] = server.resolve_exit_geo(proxy)
    out['second'] = server.resolve_exit_geo(proxy)
elif what == 'launch':
    with mock.patch.object(server, 'resolve_ip_geolocation',
                           return_value={'timezone': 'Asia/Tokyo', 'locale': 'ja-JP', 'acceptLanguage': 'ja-JP,ja;q=0.9'}) as entry:
        out['launch'] = list(server.geo_for_launch(proxy, '', ''))
        out['entry_lookups'] = entry.call_count
print('RESULT=' + json.dumps(out))
'''


class ExitGeoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='gc_geo_')
        cls.app = os.path.join(cls.tmp, 'app')
        os.makedirs(cls.app)
        for name in COPY:
            shutil.copy(os.path.join(ROOT, name), cls.app)
        for folder in ('ghostcore_extension',):
            if os.path.isdir(os.path.join(ROOT, folder)):
                shutil.copytree(os.path.join(ROOT, folder), os.path.join(cls.app, folder))
        with open(os.path.join(cls.app, 'profiles.json'), 'w') as f:
            json.dump([], f)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.geo = FakeGeoService(DE_ANSWER)
        self.http_up = TunnelingHttpUpstream()
        self.socks_up = TunnelingSocks5Upstream()

    def tearDown(self):
        for x in (self.geo, self.http_up, self.socks_up):
            x.close()

    def run_scenario(self, what, proxy, lookups='1', url=None):
        env = dict(os.environ, HOME=self.tmp, USERPROFILE=self.tmp, PYTHONIOENCODING='utf-8', SCN_WHAT=what,
                   SCN_PROXY=json.dumps(proxy), GHOSTCORE_GEO_LOOKUP=lookups,
                   GHOSTCORE_GEO_URL=url or f'http://127.0.0.1:{self.geo.port}/json')
        res = subprocess.run([sys.executable, '-c', SCENARIO], cwd=self.app, env=env, capture_output=True, text=True,
                             timeout=60, encoding='utf-8', errors='replace')
        combined = res.stdout + res.stderr
        self.assertNotIn(UP_PASS, combined, 'the proxy password must never be printed')
        line = next((ln for ln in res.stdout.splitlines() if ln.startswith('RESULT=')), None)
        self.assertIsNotNone(line, 'scenario did not finish:\n' + combined[-800:])
        return json.loads(line[len('RESULT='):])

    def http_proxy(self, **extra):
        return dict({'type': 'http', 'ip': '127.0.0.1', 'port': str(self.http_up.port), 'username': UP_USER,
                     'password': UP_PASS}, **extra)

    def test_exit_geo_goes_through_the_http_proxy(self):
        geo = self.run_scenario('exit', self.http_proxy())['geo']
        self.assertEqual(geo['countryCode'], 'DE')
        self.assertEqual(geo['timezone'], 'Europe/Berlin')
        self.assertEqual(geo['locale'], 'de-DE')
        self.assertEqual(geo['exitIp'], '203.0.113.7')
        self.assertEqual(self.http_up.targets, [f'127.0.0.1:{self.geo.port}'], 'the lookup must reach the service via the proxy')
        self.assertEqual(self.geo.hits, 1)
        expected = 'Basic ' + base64.b64encode(f'{UP_USER}:{UP_PASS}'.encode()).decode()
        self.assertIn(expected, self.http_up.auth, 'the bridge must log in to the upstream proxy')

    def test_exit_geo_goes_through_the_socks5_proxy(self):
        proxy = {'type': 'socks5', 'ip': '127.0.0.1', 'port': str(self.socks_up.port), 'username': UP_USER, 'password': UP_PASS}
        geo = self.run_scenario('exit', proxy)['geo']
        self.assertEqual(geo['timezone'], 'Europe/Berlin')
        self.assertEqual(self.socks_up.targets, [f'127.0.0.1:{self.geo.port}'])

    def test_second_launch_uses_the_cache(self):
        out = self.run_scenario('exit_twice', self.http_proxy())
        self.assertEqual(out['first'], out['second'])
        self.assertEqual(self.geo.hits, 1)
        self.assertEqual(len(self.http_up.targets), 1)

    def test_lookup_switched_off_sends_nothing_anywhere(self):
        out = self.run_scenario('exit', self.http_proxy(), lookups='0')
        self.assertIsNone(out['geo'])
        self.assertEqual(self.http_up.connections, 0)
        self.assertEqual(self.geo.hits, 0)

    def test_unreachable_proxy_gives_none_quickly(self):
        dead = socket.socket()
        dead.bind(('127.0.0.1', 0))
        port = dead.getsockname()[1]
        dead.close()
        t0 = time.time()
        out = self.run_scenario('exit', {'type': 'http', 'ip': '127.0.0.1', 'port': str(port), 'username': '', 'password': ''})
        self.assertIsNone(out['geo'])
        self.assertLess(time.time() - t0, 20)

    def test_unusable_answers_are_rejected(self):
        for bad in ({'success': False, 'message': 'rate limited'}, {'hello': 'world'}, {'country': 'Germany'}):
            self.geo.answer = bad
            self.assertIsNone(self.run_scenario('exit', self.http_proxy())['geo'], bad)

    def test_hostile_answer_text_is_cleaned(self):
        evil = dict(DE_ANSWER, city='<img src=x onerror=alert(1)>', country='G"e"rmany', timezone={'id': 'not a zone!!'})
        self.geo.answer = evil
        geo = self.run_scenario('exit', self.http_proxy())['geo']
        for field in ('city', 'country', 'location'):
            self.assertNotRegex(geo[field], r'[<>"]')
        self.assertEqual(geo['timezone'], 'UTC', 'a malformed time zone must not reach the browser')

    def test_launch_prefers_exit_and_never_asks_about_the_entry_address(self):
        out = self.run_scenario('launch', self.http_proxy())
        self.assertEqual(out['launch'], ['Europe/Berlin', 'de-DE', 'de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7', 'exit'])
        self.assertEqual(out['entry_lookups'], 0, 'the proxy address must not be sent to a lookup service')

    def test_launch_falls_back_to_the_entry_lookup(self):
        self.geo.answer = {'success': False}
        out = self.run_scenario('launch', self.http_proxy())
        self.assertEqual(out['launch'][3], 'entry')
        self.assertEqual(out['launch'][0], 'Asia/Tokyo')
        self.assertEqual(out['entry_lookups'], 1)


if __name__ == '__main__':
    unittest.main()

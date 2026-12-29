"""HTTP-level security checks against a real server process (run: python -m unittest discover -s tests -v).

The server is started from a throw-away copy of the project with HOME pointed at a temp folder, on a random
port, so nothing in your real profiles.json / proxies.json / profile folders is touched."""
import errno
import http.client
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
COPY = sorted(n for n in os.listdir(ROOT) if n.endswith('.py')) + ['index.html', 'index.css', 'app.js', 'boot.js', 'matrix_bg.js', 'rabbit.js', 'favicon.ico']
TOKEN = 'unit-test-token-0123456789abcdef0123456789'


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class ServerSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='gc_srv_')
        cls.app = os.path.join(cls.tmp, 'app')
        os.makedirs(cls.app)
        for name in COPY:
            src = os.path.join(ROOT, name)
            if os.path.exists(src):
                shutil.copy(src, cls.app)
        for folder in ('assets', 'src', 'ghostcore_extension'):
            if os.path.isdir(os.path.join(ROOT, folder)):
                shutil.copytree(os.path.join(ROOT, folder), os.path.join(cls.app, folder))
        with open(os.path.join(cls.app, 'profiles.json'), 'w') as f:
            json.dump([], f)
        with open(os.path.join(cls.app, 'proxies.json'), 'w') as f:
            f.write('{"SECRET_MARKER": "must never be served"}')
        cls.port = free_port()
        env = dict(os.environ, HOME=cls.tmp, USERPROFILE=cls.tmp, GHOSTCORE_PORT=str(cls.port), GHOSTCORE_GEO_LOOKUP='0', GHOSTCORE_ENGINE_CHECK='0',
                   GHOSTCORE_API_TOKEN=TOKEN, PYTHONIOENCODING='utf-8')
        cls.proc = subprocess.Popen([sys.executable, 'server.py', '--no-browser'], cwd=cls.app, env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                socket.create_connection(('127.0.0.1', cls.port), timeout=0.3).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError('server did not start')

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(5)
        except Exception:
            cls.proc.kill()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def req(self, method, path, headers=None, body=None, host=None, token=True):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        h = {'Host': host or f'127.0.0.1:{self.port}'}
        if token:
            h['X-GhostCore-Token'] = TOKEN
        h.update(headers or {})
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read()
        out = (r.status, {k.lower(): v for k, v in r.getheaders()}, data)
        c.close()
        return out

    def test_diagnostics_endpoint_needs_the_token_and_exposes_no_secret(self):
        status, _, _ = self.req('GET', '/api/profiles/diagnostics', token=False)
        self.assertEqual(status, 401)
        status, _, body = self.req('GET', '/api/profiles/diagnostics')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"profiles": {}})

    # ---------------------------------------------------------------- headers
    def test_dashboard_has_strict_headers(self):
        status, h, body = self.req('GET', '/')
        self.assertEqual(status, 200)
        self.assertIn("default-src 'self'", h['content-security-policy'])
        self.assertIn("script-src 'self'", h['content-security-policy'])
        self.assertNotIn("script-src 'self' 'unsafe-inline'", h['content-security-policy'])
        self.assertEqual(h['x-frame-options'], 'DENY')
        self.assertEqual(h['x-content-type-options'], 'nosniff')
        self.assertEqual(h['referrer-policy'], 'same-origin')
        self.assertNotIn(b'<script>', body.replace(b'<script src', b''))        # no inline scripts

    def test_no_third_party_requests_in_dashboard(self):
        _, _, body = self.req('GET', '/')
        text = body.decode('utf-8', 'replace')
        for host in ('fonts.googleapis.com', 'fonts.gstatic.com', 'cdn.', 'unpkg.com', 'jsdelivr'):
            self.assertNotIn(host, text)

    # ---------------------------------------------------------------- files that must never be served
    def test_private_files_are_not_served(self):
        for path in ('/profiles.json', '/proxies.json', '/proxies.json.bak', '/server.py', '/secure_store.py', '/ghostcore.log',
                     '/.git/config', '/browser_core/chrome.exe', '/%2e%2e/server.py', '/..%2fserver.py', '/assets/../server.py',
                     '/assets/%2e%2e/proxies.json', '/start.bat', '/README.md'):
            status, _, body = self.req('GET', path)
            self.assertIn(status, (400, 403, 404), path)
            self.assertNotIn(b'SECRET_MARKER', body, path)

    def test_no_directory_listing(self):
        status, _, _ = self.req('GET', '/assets/')
        self.assertIn(status, (403, 404))

    # ---------------------------------------------------------------- DNS rebinding / cross-site
    def test_foreign_host_header_is_rejected(self):
        for host in ('evil.example', f'evil.example:{self.port}', f'127.0.0.1.evil.example:{self.port}'):
            status, _, _ = self.req('GET', '/api/profiles', host=host)
            self.assertEqual(status, 403, host)

    def test_foreign_origin_is_rejected(self):
        status, _, _ = self.req('POST', '/api/profiles/save', headers={'Origin': 'http://evil.example', 'Content-Type': 'application/json'},
                                body=json.dumps({'profiles': []}))
        self.assertEqual(status, 403)

    def test_fetch_metadata_cross_site_is_rejected(self):
        for site in ('cross-site', 'same-site'):
            status, _, _ = self.req('GET', '/api/profiles', headers={'Sec-Fetch-Site': site})
            self.assertEqual(status, 403, site)
        status, _, _ = self.req('GET', '/api/profiles', headers={'Sec-Fetch-Site': 'same-origin'})
        self.assertEqual(status, 200)
        status, _, _ = self.req('GET', '/api/profiles')              # scripts / curl send no metadata
        self.assertEqual(status, 200)

    def test_cors_preflight_is_not_granted(self):
        status, h, _ = self.req('OPTIONS', '/api/profiles/save', headers={'Origin': 'http://evil.example'})
        self.assertEqual(status, 403)
        self.assertNotIn('access-control-allow-origin', h)

    # ---------------------------------------------------------------- input validation
    def test_oversized_body_is_refused_before_reading(self):
        status, _, _ = self.req('POST', '/api/profiles/save', headers={'Content-Length': str(512 * 1024 * 1024), 'Content-Type': 'application/json'}, body=b'{}')
        self.assertIn(status, (400, 413))

    def test_invalid_profile_ids_are_refused(self):
        for bad in ('../evil', '..', 'a/b', 'a\\b', '', 'x' * 100, 'a b', None, 5):
            status, _, _ = self.req('POST', '/api/profiles/save', headers={'Content-Type': 'application/json'},
                                    body=json.dumps({'profiles': [{'id': bad, 'name': 'x'}]}))
            self.assertEqual(status, 400, repr(bad))
        status, _, _ = self.req('POST', '/api/profiles/save', headers={'Content-Type': 'application/json'},
                                body=json.dumps({'profiles': [{'id': 'prof-ok_1.2', 'name': 'fine'}]}))
        self.assertEqual(status, 200)

    def test_cookie_export_rejects_path_tricks(self):
        for bad in ('../../etc', '..%2f..%2fetc', 'a/../../b', '..'):
            status, _, body = self.req('GET', f'/api/profiles/cookies/export?id={bad}')
            self.assertEqual(status, 200, bad)
            self.assertEqual(json.loads(body).get('cookies'), [], bad)

    def test_cookie_import_clear_reject_unknown_and_unsafe_ids(self):
        for path in ('/api/profiles/cookies/import', '/api/profiles/cookies/clear'):
            for bad in ('../../etc', 'no-such-profile', ''):
                status, _, body = self.req('POST', path, headers={'Content-Type': 'application/json'},
                                           body=json.dumps({'id': bad, 'cookies': '[]'}))
                self.assertEqual(status, 200, (path, bad))
                self.assertFalse(json.loads(body).get('success'), (path, bad))

    # ---------------------------------------------------------------- access token
    def test_api_without_token_is_401(self):
        for method, path in (('GET', '/api/profiles'), ('GET', '/api/proxies'), ('POST', '/api/profiles/save'),
                             ('POST', '/api/profiles/launch'), ('POST', '/api/profiles/stop'),
                             ('GET', '/api/profiles/cookies/export?id=prof-1')):
            status, _, body = self.req(method, path, token=False, headers={'Content-Type': 'application/json'},
                                       body=b'{}' if method == 'POST' else None)
            self.assertEqual(status, 401, path)
            self.assertNotIn(b'SECRET_MARKER', body)

    def test_a_refused_request_is_answered_and_not_reset(self):
        """Windows resets a connection that is closed with something unread in it.  The visitor then never saw the 401, and the dashboard could not say that it is locked."""
        with socket.create_connection(('127.0.0.1', self.port), timeout=10) as c:
            c.sendall(b'POST /api/settings HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nContent-Length: 300000\r\n\r\n' % self.port + b'x' * 300000)
            answer = b''
            while True:
                part = c.recv(65536)                                    # (a reset is an error here)
                if not part:
                    break
                answer += part
        self.assertIn(b' 401 ', answer.split(b'\r\n')[0])

    def test_what_came_with_a_refused_request_is_read(self):
        """(the test above only fails on Windows: Linux shows the answer although the connection is reset)"""
        import server
        for length, sent, left in ((300000, 300000, 0), (5, 300, 295), (3 << 20, 3 << 20, 2 << 20), ('x', 10, 10), (None, 10, 10), (500, 20, 0)):
            handler = server.web.GhostCoreRequestHandler.__new__(server.web.GhostCoreRequestHandler)
            handler.headers, handler.connection, handler.rfile = {} if length is None else {'Content-Length': str(length)}, mock.Mock(), io.BufferedReader(io.BytesIO(b'x' * sent))
            handler._read_off()
            self.assertEqual(len(handler.rfile.read()), left, length)

    def test_wrong_token_is_401(self):
        for value in ('wrong', TOKEN[:-1], TOKEN + 'x', ''):
            status, _, _ = self.req('GET', '/api/profiles', token=False, headers={'X-GhostCore-Token': value})
            self.assertEqual(status, 401, repr(value))

    def test_static_files_need_the_token_but_favicon_does_not(self):
        for path in ('/app.js', '/index.css', '/boot.js'):
            self.assertEqual(self.req('GET', path, token=False)[0], 401, path)
            self.assertEqual(self.req('GET', path)[0], 200, path)
        self.assertNotEqual(self.req('GET', '/favicon.ico', token=False)[0], 401)       # exempt from the token (200, or 404 if the file is absent)

    def test_dashboard_without_token_shows_locked_page_only(self):
        status, h, body = self.req('GET', '/', token=False)
        self.assertEqual(status, 401)
        self.assertIn(b'start', body.lower())
        self.assertNotIn(b'app.js', body)
        self.assertIn("default-src 'self'", h['content-security-policy'])

    def test_link_with_token_sets_http_only_cookie_and_redirects(self):
        status, h, _ = self.req('GET', f'/?gc_token={TOKEN}', token=False)
        self.assertEqual(status, 302)
        self.assertEqual(h['location'], '/')
        cookie = h['set-cookie']
        self.assertIn('gc_session=', cookie)
        self.assertIn('HttpOnly', cookie)
        self.assertIn('SameSite=Strict', cookie)
        pair = cookie.split(';')[0]
        self.assertEqual(self.req('GET', '/', token=False, headers={'Cookie': pair})[0], 200)
        self.assertEqual(self.req('GET', '/api/profiles', token=False, headers={'Cookie': pair})[0], 200)

    def test_wrong_token_in_link_sets_no_cookie(self):
        status, h, _ = self.req('GET', '/?gc_token=nope', token=False)
        self.assertEqual(status, 401)
        self.assertNotIn('set-cookie', h)

    def test_token_never_reaches_the_log(self):
        self.req('GET', f'/?gc_token={TOKEN}', token=False)
        time.sleep(0.3)
        for name in os.listdir(self.app):
            if name.endswith('.log'):
                with open(os.path.join(self.app, name), 'r', encoding='utf-8', errors='replace') as f:
                    self.assertNotIn(TOKEN, f.read(), name)

    def test_foreign_host_is_refused_even_with_the_token(self):
        self.assertEqual(self.req('GET', '/api/profiles', host='evil.example')[0], 403)


class PortTests(unittest.TestCase):
    """The port of a GhostCore that has just ended can stay closed for some seconds on Windows."""
    def setUp(self):
        sys.path.insert(0, ROOT)
        import server
        self.server = server
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            self.port = s.getsockname()[1]

    def kind(self, refusals):
        self.tries = 0

        def make(address, handler):
            self.tries += 1
            if self.tries <= refusals:
                raise OSError(errno.EADDRINUSE, 'in use')
            return address
        return make

    def test_a_blocked_port_without_an_owner_is_tried_again(self):
        with mock.patch.object(self.server, 'PORT', self.port):
            self.assertEqual(self.server.web._listen(self.kind(2), '127.0.0.1', 10), ('127.0.0.1', self.port))
            self.assertEqual(self.tries, 3)
            with self.assertRaises(OSError):
                self.server.web._listen(self.kind(99), '127.0.0.1', 0.1)

    def test_a_port_with_an_owner_is_not_waited_for(self):
        with socket.socket() as other:
            other.bind(('127.0.0.1', self.port))
            other.listen()
            with mock.patch.object(self.server, 'PORT', self.port), self.assertRaises(OSError):
                self.server.web._listen(self.kind(99), '0.0.0.0', 30)
        self.assertEqual(self.tries, 1)


class TokenFileTests(unittest.TestCase):
    """Without GHOSTCORE_API_TOKEN the server creates ghostcore.token once and keeps using it."""

    def test_token_is_generated_persisted_and_stable(self):
        tmp = tempfile.mkdtemp(prefix='gc_tok_')
        try:
            app = os.path.join(tmp, 'app')
            os.makedirs(app)
            for name in COPY:
                src = os.path.join(ROOT, name)
                if os.path.exists(src):
                    shutil.copy(src, app)
            for folder in ('assets', 'src', 'ghostcore_extension'):
                if os.path.isdir(os.path.join(ROOT, folder)):
                    shutil.copytree(os.path.join(ROOT, folder), os.path.join(app, folder))
            tokens = []
            for _ in range(2):
                port = free_port()
                env = {k: v for k, v in os.environ.items() if k != 'GHOSTCORE_API_TOKEN'}
                env.update(HOME=tmp, USERPROFILE=tmp, GHOSTCORE_PORT=str(port), GHOSTCORE_GEO_LOOKUP='0', GHOSTCORE_ENGINE_CHECK='0', PYTHONIOENCODING='utf-8')
                proc = subprocess.Popen([sys.executable, 'server.py', '--no-browser'], cwd=app, env=env,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                try:
                    for _ in range(100):
                        try:
                            socket.create_connection(('127.0.0.1', port), timeout=0.3).close()
                            break
                        except OSError:
                            time.sleep(0.1)
                    path = os.path.join(app, 'ghostcore.token')
                    self.assertTrue(os.path.exists(path))
                    with open(path, 'r', encoding='utf-8') as f:
                        tokens.append(f.read().strip())
                    self.assertGreaterEqual(len(tokens[-1]), 32)
                    c = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
                    c.request('GET', '/api/profiles', headers={'Host': f'127.0.0.1:{port}', 'X-GhostCore-Token': tokens[-1]})
                    self.assertEqual(c.getresponse().status, 200)
                    c.close()
                finally:
                    proc.terminate()
                    try:
                        proc.wait(5)
                    except Exception:
                        proc.kill()
            self.assertEqual(tokens[0], tokens[1])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()

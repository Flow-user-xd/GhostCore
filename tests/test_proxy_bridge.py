"""Proxy bridge checks: the local access secret, header hygiene and the HTTP / SOCKS5 upstream paths.

Everything runs against throw-away local sockets (a fake upstream proxy and a fake destination), so no real proxy
account is needed and no credentials are involved.  Run: python -m unittest discover -s tests -v"""
import base64
import os
import socket
import struct
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import proxy_bridge  # noqa: E402

SECRET = 'unit-test-secret-0123456789'
UP_USER, UP_PASS = 'upstream-user', 'upstream-pass'


def basic(user, password):
    return 'Basic ' + base64.b64encode(f'{user}:{password}'.encode()).decode()


def read_head(conn):
    """Read one request head.  A first chunk that is not an HTTP request (the bridge's SOCKS5 probe) is returned at once,
    like a real proxy that rejects it, so tests do not sit through the probe timeout."""
    conn.settimeout(3)
    data = conn.recv(4096)
    if not data.startswith((b'CONNECT', b'GET', b'POST', b'HEAD')):
        return data
    while b'\r\n\r\n' not in data:
        chunk = conn.recv(4096)
        if not chunk:
            break
        data += chunk
    return data


class FakeHttpUpstream:
    """HTTP proxy that records each request head and tunnels CONNECT to an echo reply."""

    def __init__(self):
        self.heads = []
        self.srv = socket.socket()
        self.srv.bind(('127.0.0.1', 0))
        self.srv.listen(16)
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        try:
            head = read_head(conn)
            if not head.startswith((b'CONNECT', b'GET')):
                conn.sendall(b'HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n')   # answers the protocol probe
                return
            self.heads.append(head)
            if head.startswith(b'CONNECT'):
                conn.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
                conn.settimeout(3)
                data = conn.recv(4096)
                conn.sendall(b'echo:' + data)
            else:
                conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok')
        except OSError:
            pass
        finally:
            conn.close()

    def close(self):
        self.srv.close()


class FakeSocks5Upstream:
    """Minimal SOCKS5 server (username/password auth) that records the requested destination."""

    def __init__(self):
        self.requests = []
        self.atyps = []
        self.srv = socket.socket()
        self.srv.bind(('127.0.0.1', 0))
        self.srv.listen(16)
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    @staticmethod
    def _exact(conn, n):
        buf = b''
        while len(buf) < n:
            chunk = conn.recv(n - len(buf))
            if not chunk:
                raise OSError('closed')
            buf += chunk
        return buf

    def _serve(self, conn):
        try:
            conn.settimeout(3)
            ver, nmethods = self._exact(conn, 2)
            methods = self._exact(conn, nmethods)
            if ver != 5:
                return
            if 2 in methods:
                conn.sendall(b'\x05\x02')
                self._exact(conn, 1)
                ulen = self._exact(conn, 1)[0]
                self._exact(conn, ulen)
                plen = self._exact(conn, 1)[0]
                self._exact(conn, plen)
                conn.sendall(b'\x01\x00')
            else:
                conn.sendall(b'\x05\x00')
            _, cmd, _, atyp = self._exact(conn, 4)
            if atyp == 3:
                host = self._exact(conn, self._exact(conn, 1)[0]).decode()
            elif atyp == 1:
                host = socket.inet_ntoa(self._exact(conn, 4))
            else:
                host = socket.inet_ntop(socket.AF_INET6, self._exact(conn, 16))
            port = struct.unpack('!H', self._exact(conn, 2))[0]
            self.requests.append((host, port))
            self.atyps.append(atyp)
            conn.sendall(b'\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00')
            data = conn.recv(4096)
            conn.sendall(b'socks-echo:' + data)
        except OSError:
            pass
        finally:
            conn.close()

    def close(self):
        self.srv.close()


def talk(port, payload, read_all=True):
    s = socket.create_connection(('127.0.0.1', port), timeout=5)
    s.sendall(payload)
    s.settimeout(5)
    out = b''
    try:
        while True:
            chunk = s.recv(4096)
            if not chunk:
                break
            out += chunk
            if not read_all and b'\r\n\r\n' in out:
                break
    except (socket.timeout, OSError):
        pass
    s.close()
    return out


class BridgeAuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.up = FakeHttpUpstream()
        cls.bridge = proxy_bridge.ProxyBridge('HTTP', '127.0.0.1', cls.up.port, UP_USER, UP_PASS, auth_token=SECRET, ready_wait=0)
        cls.port = cls.bridge.start()

    @classmethod
    def tearDownClass(cls):
        cls.bridge.stop()
        cls.up.close()

    def setUp(self):
        self.up.heads.clear()

    def test_no_credentials_gets_407_and_never_reaches_upstream(self):
        resp = talk(self.port, b'CONNECT example.test:443 HTTP/1.1\r\nHost: example.test:443\r\n\r\n')
        self.assertTrue(resp.startswith(b'HTTP/1.1 407'), resp[:60])
        self.assertIn(b'Proxy-Authenticate: Basic', resp)
        self.assertEqual(self.up.heads, [])

    def test_wrong_secret_gets_407(self):
        req = f'CONNECT example.test:443 HTTP/1.1\r\nProxy-Authorization: {basic("ghostcore", "wrong")}\r\n\r\n'.encode()
        self.assertTrue(talk(self.port, req).startswith(b'HTTP/1.1 407'))
        self.assertEqual(self.up.heads, [])

    def test_wrong_username_gets_407(self):
        req = f'CONNECT example.test:443 HTTP/1.1\r\nProxy-Authorization: {basic("someone", SECRET)}\r\n\r\n'.encode()
        self.assertTrue(talk(self.port, req).startswith(b'HTTP/1.1 407'))

    def test_garbage_authorization_value_gets_407(self):
        for value in ('Basic !!!not-base64!!!', 'Bearer abc', 'Basic'):
            req = f'CONNECT example.test:443 HTTP/1.1\r\nProxy-Authorization: {value}\r\n\r\n'.encode()
            self.assertTrue(talk(self.port, req).startswith(b'HTTP/1.1 407'), value)

    def test_correct_secret_tunnels_and_upstream_sees_only_its_own_credentials(self):
        req = (f'CONNECT example.test:443 HTTP/1.1\r\nHost: example.test:443\r\n'
               f'Proxy-Authorization: {basic("ghostcore", SECRET)}\r\n\r\n').encode()
        s = socket.create_connection(('127.0.0.1', self.port), timeout=5)
        s.sendall(req)
        s.settimeout(5)
        reply = b''
        while b'\r\n\r\n' not in reply:
            reply += s.recv(4096)
        self.assertTrue(reply.startswith(b'HTTP/1.1 200'), reply)
        s.sendall(b'hello')
        got = b''
        while b'echo:hello' not in got:
            chunk = s.recv(4096)
            if not chunk:
                break
            got += chunk
        s.close()
        self.assertIn(b'echo:hello', got)
        self.assertEqual(len(self.up.heads), 1)
        head = self.up.heads[0].decode()
        self.assertIn(basic(UP_USER, UP_PASS), head)                    # the upstream login is added by the bridge
        self.assertNotIn(SECRET, head)                                  # the local secret never leaves the machine
        self.assertNotIn(base64.b64encode(f'ghostcore:{SECRET}'.encode()).decode(), head)
        self.assertEqual(head.lower().count('proxy-authorization'), 1)

    def test_plain_http_request_strips_local_secret(self):
        req = (f'GET http://example.test/ HTTP/1.1\r\nHost: example.test\r\n'
               f'Proxy-Authorization: {basic("ghostcore", SECRET)}\r\n\r\n').encode()
        resp = talk(self.port, req)
        self.assertIn(b'200 OK', resp)
        head = self.up.heads[-1].decode()
        self.assertNotIn(base64.b64encode(f'ghostcore:{SECRET}'.encode()).decode(), head)
        self.assertEqual(head.lower().count('proxy-authorization'), 1)
        self.assertIn(basic(UP_USER, UP_PASS), head)

    def test_header_name_is_case_insensitive(self):
        req = (f'CONNECT example.test:443 HTTP/1.1\r\nproxy-authorization: {basic("ghostcore", SECRET)}\r\n\r\n').encode()
        s = socket.create_connection(('127.0.0.1', self.port), timeout=5)
        s.sendall(req)
        s.settimeout(5)
        self.assertTrue(s.recv(4096).startswith(b'HTTP/1.1 200'))
        s.close()

    def test_oversized_header_is_dropped(self):
        s = socket.create_connection(('127.0.0.1', self.port), timeout=5)
        s.settimeout(5)
        try:
            s.sendall(b'CONNECT example.test:443 HTTP/1.1\r\nX-Pad: ' + b'a' * 70000)
            data = s.recv(4096)
        except (ConnectionResetError, BrokenPipeError, socket.timeout):
            data = b''
        s.close()
        self.assertFalse(data.startswith(b'HTTP/1.1 200'))
        self.assertEqual(self.up.heads, [])


class BridgeWithoutSecretTests(unittest.TestCase):
    """auth_token="" keeps the old behaviour (used when GHOSTCORE_BRIDGE_AUTH=0)."""

    def test_no_secret_means_no_challenge(self):
        up = FakeHttpUpstream()
        bridge = proxy_bridge.ProxyBridge('HTTP', '127.0.0.1', up.port, UP_USER, UP_PASS)
        port = bridge.start()
        try:
            s = socket.create_connection(('127.0.0.1', port), timeout=5)
            s.sendall(b'CONNECT example.test:443 HTTP/1.1\r\n\r\n')
            s.settimeout(5)
            self.assertTrue(s.recv(4096).startswith(b'HTTP/1.1 200'))
            s.close()
        finally:
            bridge.stop()
            up.close()


class BridgeSocksTests(unittest.TestCase):
    def test_socks5_upstream_still_works_behind_the_secret(self):
        up = FakeSocks5Upstream()
        bridge = proxy_bridge.ProxyBridge('SOCKS5', '127.0.0.1', up.port, UP_USER, UP_PASS, auth_token=SECRET, ready_wait=0)
        port = bridge.start()
        try:
            self.assertTrue(talk(port, b'CONNECT example.test:443 HTTP/1.1\r\n\r\n').startswith(b'HTTP/1.1 407'))
            self.assertEqual(up.requests, [])
            s = socket.create_connection(('127.0.0.1', port), timeout=5)
            s.sendall(f'CONNECT example.test:443 HTTP/1.1\r\nProxy-Authorization: {basic("ghostcore", SECRET)}\r\n\r\n'.encode())
            s.settimeout(5)
            reply = b''
            while b'\r\n\r\n' not in reply:
                reply += s.recv(4096)
            self.assertTrue(reply.startswith(b'HTTP/1.1 200'), reply)
            s.sendall(b'ping')
            got = b''
            while b'socks-echo:ping' not in got:
                chunk = s.recv(4096)
                if not chunk:
                    break
                got += chunk
            s.close()
            self.assertIn(b'socks-echo:ping', got)
            self.assertEqual(up.requests, [('example.test', 443)])
        finally:
            bridge.stop()
            up.close()


class BridgeReadyGateTests(unittest.TestCase):
    """The extension that answers the bridge's login can start a moment after the browser's first request.
    Until it reports in (GET /ghostcore-ready with the secret), a request without credentials waits instead of being refused."""

    def setUp(self):
        self.up = FakeHttpUpstream()

    def tearDown(self):
        self.up.close()

    def make(self, wait, secret=SECRET, grace=None):
        bridge = proxy_bridge.ProxyBridge('HTTP', '127.0.0.1', self.up.port, UP_USER, UP_PASS, auth_token=secret, ready_wait=wait,
                                          devtools_grace=grace)
        port = bridge.start()
        self.addCleanup(bridge.stop)
        return bridge, port

    @staticmethod
    def ping(port, token=SECRET):
        return talk(port, f'GET /ghostcore-ready HTTP/1.1\r\nHost: 127.0.0.1\r\nX-GhostCore-Token: {token}\r\n\r\n'.encode())

    def test_ping_with_the_secret_marks_ready(self):
        bridge, port = self.make(5)
        self.assertFalse(bridge.ready_event.is_set())
        self.assertTrue(self.ping(port).startswith(b'HTTP/1.1 204'))
        self.assertTrue(bridge.ready_event.is_set())
        self.assertTrue(bridge.diagnostics()['extensionReady'])
        self.assertIsNotNone(bridge.diagnostics()['extensionCheckedInAfterSeconds'])
        self.assertTrue(bridge.diagnostics()['loginHandlerReady'])
        self.assertEqual(bridge.diagnostics()['readyVia'], 'extension')

    def test_ping_with_a_wrong_or_missing_secret_is_refused(self):
        bridge, port = self.make(5)
        self.assertTrue(self.ping(port, 'nope').startswith(b'HTTP/1.1 403'))
        self.assertTrue(talk(port, b'GET /ghostcore-ready HTTP/1.1\r\nHost: x\r\n\r\n').startswith(b'HTTP/1.1 403'))
        self.assertFalse(bridge.ready_event.is_set())

    def test_the_bridge_serves_nothing_else_as_a_web_server(self):
        bridge, port = self.make(0)
        resp = talk(port, f'GET /anything HTTP/1.1\r\nX-GhostCore-Token: {SECRET}\r\n\r\n'.encode())
        self.assertTrue(resp.startswith(b'HTTP/1.1 403'))
        self.assertEqual(self.up.heads, [])

    def test_no_secret_means_no_ping_endpoint(self):
        bridge, port = self.make(0, secret='')
        self.assertTrue(self.ping(port, '').startswith(b'HTTP/1.1 403'))

    def test_request_without_credentials_waits_for_the_extension_then_gets_the_challenge(self):
        bridge, port = self.make(5)
        result = {}

        def ask():
            t0 = time.time()
            result['resp'] = talk(port, b'CONNECT example.test:443 HTTP/1.1\r\n\r\n')
            result['took'] = time.time() - t0
        th = threading.Thread(target=ask)
        th.start()
        time.sleep(0.5)
        self.assertNotIn('resp', result, 'the request must be held, not refused, while the extension is starting')
        self.ping(port)
        th.join(5)
        self.assertTrue(result['resp'].startswith(b'HTTP/1.1 407'))
        self.assertLess(result['took'], 3)
        self.assertEqual(bridge.diagnostics()['heldForExtension'], 1)
        self.assertEqual(self.up.heads, [])

    def test_if_the_extension_never_reports_the_challenge_still_comes_after_the_wait(self):
        bridge, port = self.make(0.8)
        t0 = time.time()
        resp = talk(port, b'CONNECT example.test:443 HTTP/1.1\r\n\r\n')
        self.assertTrue(resp.startswith(b'HTTP/1.1 407'))
        self.assertGreaterEqual(time.time() - t0, 0.7)

    def test_requests_with_the_right_credentials_never_wait(self):
        bridge, port = self.make(30)
        t0 = time.time()
        s = socket.create_connection(('127.0.0.1', port), timeout=5)
        s.sendall(f'CONNECT example.test:443 HTTP/1.1\r\nProxy-Authorization: {basic("ghostcore", SECRET)}\r\n\r\n'.encode())
        s.settimeout(5)
        self.assertTrue(s.recv(4096).startswith(b'HTTP/1.1 200'))
        s.close()
        self.assertLess(time.time() - t0, 2)
        self.assertEqual(bridge.diagnostics()['authenticated'], 1)

    def held_request(self, port):
        result = {}

        def ask():
            t0 = time.time()
            result['resp'] = talk(port, b'CONNECT example.test:443 HTTP/1.1\r\n\r\n')
            result['took'] = time.time() - t0
        th = threading.Thread(target=ask)
        th.start()
        return th, result

    def test_devtools_alone_releases_a_held_request_only_after_the_grace_period(self):
        bridge, port = self.make(8, grace=0.6)
        th, result = self.held_request(port)
        time.sleep(0.3)
        bridge.mark_ready('devtools')
        time.sleep(0.2)
        self.assertNotIn('resp', result, 'DevTools is up but the extension, which can answer every request, gets its grace period')
        th.join(5)
        self.assertTrue(result['resp'].startswith(b'HTTP/1.1 407'))
        self.assertGreaterEqual(result['took'], 0.8)
        self.assertLess(result['took'], 3)
        diag = bridge.diagnostics()
        self.assertTrue(diag['loginHandlerReady'])
        self.assertEqual(diag['readyVia'], 'devtools')
        self.assertFalse(diag['extensionReady'])

    def test_the_extension_checking_in_during_the_grace_period_releases_at_once(self):
        bridge, port = self.make(8, grace=5)
        th, result = self.held_request(port)
        time.sleep(0.2)
        bridge.mark_ready('devtools')
        time.sleep(0.3)
        self.ping(port)
        th.join(3)
        self.assertTrue(result['resp'].startswith(b'HTTP/1.1 407'))
        self.assertLess(result['took'], 2)
        diag = bridge.diagnostics()
        self.assertTrue(diag['extensionReady'])
        self.assertEqual(diag['readyVia'], 'devtools', 'the first one to arrive is remembered')
        self.assertIsNotNone(diag['extensionCheckedInAfterSeconds'])

    def test_the_whole_wait_is_still_capped_when_nobody_reports(self):
        bridge, port = self.make(0.6, grace=5)
        th, result = self.held_request(port)
        th.join(4)
        self.assertLess(result['took'], 2)

    def test_diagnostics_name_the_hosts_that_were_never_let_through(self):
        bridge, port = self.make(0)
        for target in ('refused.test:443', 'both.test:443'):
            talk(port, f'CONNECT {target} HTTP/1.1\r\n\r\n'.encode())
        talk(port, b'GET http://plain.test/x HTTP/1.1\r\nHost: plain.test\r\n\r\n')
        s = socket.create_connection(('127.0.0.1', port), timeout=5)
        s.sendall(f'CONNECT both.test:443 HTTP/1.1\r\nProxy-Authorization: {basic("ghostcore", SECRET)}\r\n\r\n'.encode())
        s.settimeout(5)
        self.assertTrue(s.recv(4096).startswith(b'HTTP/1.1 200'))
        s.close()
        diag = bridge.diagnostics()
        self.assertEqual(diag['hostsNeverAnswered'], ['plain.test', 'refused.test'])
        self.assertNotIn(SECRET, repr(diag))

    def test_wait_can_be_switched_off_by_environment(self):
        os.environ['GHOSTCORE_BRIDGE_READY_WAIT'] = '0'
        try:
            bridge = proxy_bridge.ProxyBridge('HTTP', '127.0.0.1', self.up.port, auth_token=SECRET)
        finally:
            del os.environ['GHOSTCORE_BRIDGE_READY_WAIT']
        self.assertEqual(bridge.ready_wait, 0)


class BridgeProtocolEdgeTests(unittest.TestCase):
    def test_plain_http_over_socks5_does_the_full_handshake_and_goes_path_only(self):
        up = FakeSocks5Upstream()
        bridge = proxy_bridge.ProxyBridge('SOCKS5', '127.0.0.1', up.port, UP_USER, UP_PASS)
        port = bridge.start()
        try:
            resp = talk(port, b'GET http://plain.test:8080/a?b=1 HTTP/1.1\r\nHost: plain.test:8080\r\nProxy-Connection: keep-alive\r\n\r\n', read_all=False)
            self.assertEqual(up.requests, [('plain.test', 8080)])
            self.assertEqual(resp, b'socks-echo:GET /a?b=1 HTTP/1.1\r\nHost: plain.test:8080\r\nConnection: keep-alive\r\n\r\n', 'as a Chrome that talks to the website itself')
        finally:
            bridge.stop()
            up.close()

    def test_ipv6_literals_reach_a_socks5_proxy_as_ipv6_addresses(self):
        up = FakeSocks5Upstream()
        bridge = proxy_bridge.ProxyBridge('SOCKS5', '127.0.0.1', up.port, UP_USER, UP_PASS)
        port = bridge.start()
        try:
            talk(port, b'CONNECT [2001:db8::1]:8443 HTTP/1.1\r\n\r\n', read_all=False)
            talk(port, b'GET http://[2001:db8::2]:8081/x HTTP/1.1\r\nHost: [2001:db8::2]:8081\r\n\r\n', read_all=False)
            self.assertEqual(up.requests, [('2001:db8::1', 8443), ('2001:db8::2', 8081)])
            self.assertEqual(up.atyps, [4, 4])
        finally:
            bridge.stop()
            up.close()

    def test_all_digit_host_name_is_sent_as_a_name_not_an_address(self):
        up = FakeSocks5Upstream()
        bridge = proxy_bridge.ProxyBridge('SOCKS5', '127.0.0.1', up.port, UP_USER, UP_PASS, private_network=True)
        port = bridge.start()
        try:
            talk(port, b'CONNECT 123:443 HTTP/1.1\r\n\r\n', read_all=False)
            self.assertEqual(up.requests, [('123', 443)])
            self.assertEqual(up.atyps, [3])
        finally:
            bridge.stop()
            up.close()

    def test_ipv6_literal_is_bracketed_towards_an_http_proxy(self):
        up = FakeHttpUpstream()
        bridge = proxy_bridge.ProxyBridge('HTTP', '127.0.0.1', up.port, UP_USER, UP_PASS)
        port = bridge.start()
        try:
            talk(port, b'CONNECT [2001:db8::1]:8443 HTTP/1.1\r\n\r\n', read_all=False)
            self.assertTrue(up.heads and up.heads[0].startswith(b'CONNECT [2001:db8::1]:8443 HTTP/1.1'))
        finally:
            bridge.stop()
            up.close()

    def test_an_http_proxy_gets_what_the_browser_wrote_and_its_login(self):
        up = FakeHttpUpstream()
        bridge = proxy_bridge.ProxyBridge('HTTP', '127.0.0.1', up.port, UP_USER, UP_PASS)
        port = bridge.start()
        try:
            talk(port, b'GET http://plain.test/ HTTP/1.1\r\nHost: plain.test\r\nProxy-Connection: keep-alive\r\nAccept: */*\r\n\r\n')
            self.assertEqual(up.heads[-1].decode(), f'GET http://plain.test/ HTTP/1.1\r\nHost: plain.test\r\nProxy-Connection: keep-alive\r\nProxy-Authorization: {basic(UP_USER, UP_PASS)}\r\nAccept: */*\r\n\r\n')
        finally:
            bridge.stop()
            up.close()

    def test_http_proxy_status_is_parsed_not_searched(self):
        # "200" appearing elsewhere in the status line must not count as success
        class Liar(FakeHttpUpstream):
            def _serve(self, conn):
                head = read_head(conn)
                if head.startswith(b'CONNECT'):
                    conn.sendall(b'HTTP/1.1 502 Bad Gateway (timeout after 2000ms)\r\n\r\n')
                else:
                    conn.sendall(b'HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n')
                conn.close()
        up = Liar()
        bridge = proxy_bridge.ProxyBridge('HTTP', '127.0.0.1', up.port, UP_USER, UP_PASS)
        port = bridge.start()
        try:
            self.assertTrue(talk(port, b'CONNECT x.test:443 HTTP/1.1\r\n\r\n').startswith(b'HTTP/1.1 502'))
        finally:
            bridge.stop()
            up.close()

    def test_parse_helpers(self):
        p = proxy_bridge.ProxyBridge._parse_host_port
        self.assertEqual(p('example.test:443'), ('example.test', 443))
        self.assertEqual(p('[2001:db8::1]:8443'), ('2001:db8::1', 8443))
        self.assertEqual(p('[2001:db8::1]'), ('2001:db8::1', 443))
        self.assertEqual(p('example.test'), ('example.test', 443))
        u = proxy_bridge.ProxyBridge._parse_url
        self.assertEqual(u('http://a.test/p?q=1'), ('a.test', 80, '/p?q=1'))
        self.assertEqual(u('http://a.test:81'), ('a.test', 81, '/'))
        self.assertEqual(u('http://[::1]/x'), ('::1', 80, '/x'))
        self.assertEqual(u('http://[2001:db8::1]:8081/v6'), ('2001:db8::1', 8081, '/v6'))


class Website:
    """A website without https that keeps its connections open, behind a SOCKS5 proxy (socks=True) or an HTTP proxy that is played by the website itself."""

    def __init__(self, socks=True, close_after=None):
        self.socks, self.close_after, self.seen, self.asked, self.numbers = socks, close_after, [], [], 0         # seen: (number of the connection, head, body)
        self.srv = socket.create_server(('127.0.0.1', 0))
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        exact = FakeSocks5Upstream._exact
        try:
            if self.socks:
                exact(conn, exact(conn, 2)[1])
                conn.sendall(b'\x05\x00')
                exact(conn, 4)
                host = exact(conn, exact(conn, 1)[0]).decode()
                self.asked.append((host, struct.unpack('!H', exact(conn, 2))[0]))
                conn.sendall(b'\x05\x00\x00\x01' + bytes(6))
            self.numbers += 1
            number, count, file = self.numbers, 0, conn.makefile('rb')
            while True:
                first = file.readline()
                if not first.startswith((b'G', b'P')):                    # the end, or the bridge that asks what is spoken here
                    return
                head = first + b''.join(iter(file.readline, b'\r\n'))
                body = file.read(int(head.lower().partition(b'content-length: ')[2].split(b'\r')[0] or 0))
                while b'chunked' in head:
                    size = file.readline()
                    body += size + file.read(int(size.split(b';')[0], 16) + 2)
                    if size == b'0\r\n':
                        break
                self.seen.append((number, head.decode('latin-1').strip(), body))
                count += 1
                answer = b'%d ' % len(self.seen) + b'x' * (700_000 if b'/big' in head.split(b'\r\n')[0] else 3)
                conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n' % len(answer) + answer)
                if count == self.close_after:
                    return
        except OSError:
            pass
        finally:
            conn.close()

    def close(self):
        self.srv.close()


class OnePageAfterTheOther(unittest.TestCase):
    """Pages without https: the browser sends many requests on one connection.  Until round 6 the bridge asked for a new one every time ("Connection: close", at the end of the
    lines, where no Chrome writes it); a website that did not close got the second request as it was, with the bridge's own login in it."""

    s = None

    def begin(self, socks=True, close_after=None, **more):
        self.site = Website(socks, close_after)
        self.addCleanup(lambda: (self.s.close(), self.bridge.stop(), self.site.close()))
        login = ('', '') if socks else (UP_USER, UP_PASS)
        self.bridge = proxy_bridge.ProxyBridge('SOCKS5' if socks else 'HTTP', '127.0.0.1', self.site.port, *login, auth_token=SECRET, ready_wait=0, **{'private_network': True, **more})
        self.port = self.bridge.start()
        self.site.seen.clear()
        self.connect()

    def connect(self):
        if self.s:
            self.s.close()
        self.s = socket.create_connection(('127.0.0.1', self.port), timeout=8)

    def ask(self, url, method='GET', body=b'', lines=(), pieces=0):
        host = url.split('/')[2]
        head = '\r\n'.join([f'{method} {url} HTTP/1.1', f'Host: {host}', 'Proxy-Connection: keep-alive', 'Proxy-Authorization: ' + basic('ghostcore', SECRET), *lines, 'Accept: */*', '', '']).encode()
        data = head + body
        for at in range(0, len(data), pieces or len(data)):
            self.s.sendall(data[at:at + (pieces or len(data))])
            if pieces:
                time.sleep(0.002)
        return self.answer()

    def answer(self):
        got = b''
        while b'\r\n\r\n' not in got:
            chunk = self.s.recv(65536)
            if not chunk:
                return None
            got += chunk
        head, _, body = got.partition(b'\r\n\r\n')
        want = int(head.lower().partition(b'content-length: ')[2].split(b'\r')[0] or 0)
        while len(body) < want:
            body += self.s.recv(65536)
        return head.split(b'\r\n')[0], body

    def test_a_website_sees_one_connection_and_the_lines_of_a_chrome_without_a_proxy(self):
        self.begin()
        for n, path in enumerate(('/', '/a?b=http://x/', '/c'), 1):
            self.assertEqual(self.ask('http://plain.test' + path), (b'HTTP/1.1 200 OK', b'%d xxx' % n))
            self.assertEqual(self.site.seen[-1], (1, f'GET {path} HTTP/1.1\r\nHost: plain.test\r\nConnection: keep-alive\r\nAccept: */*', b''))
        self.assertEqual(self.site.asked, [('plain.test', 80)])

    def test_the_bridges_login_never_leaves_this_pc(self):
        for socks in (True, False):
            self.begin(socks)
            for _ in range(3):
                self.ask('http://plain.test/')
            self.assertEqual(len(self.site.seen), 3)
            for _, head, _ in self.site.seen:
                self.assertEqual(head.count('Proxy-Authorization'), 0 if socks else 1)
                self.assertNotIn(basic('ghostcore', SECRET), head)
                if not socks:
                    self.assertIn(basic(UP_USER, UP_PASS), head, 'every request has the login of the proxy')
            self.assertEqual({n for n, _, _ in self.site.seen}, {1} if socks else {self.site.seen[0][0]})
            self.doCleanups()

    def test_every_request_needs_the_login(self):
        self.begin()
        self.ask('http://plain.test/')
        self.s.sendall(b'GET http://plain.test/two HTTP/1.1\r\nHost: plain.test\r\n\r\n')
        self.assertEqual(self.answer(), (b'HTTP/1.1 407 Proxy Authentication Required', b''))
        self.assertEqual(self.s.recv(10), b'')
        self.assertEqual(len(self.site.seen), 1)

    def test_another_website_gets_a_connection_of_its_own(self):
        self.begin()
        for host in ('one.test', 'two.test:8080', 'two.test:8080', 'one.test'):
            self.assertEqual(self.ask(f'http://{host}/')[0], b'HTTP/1.1 200 OK')
        self.assertEqual(self.site.asked, [('one.test', 80), ('two.test', 8080), ('one.test', 80)])
        self.assertEqual([n for n, _, _ in self.site.seen], [1, 2, 2, 3])

    def test_this_pcs_own_network_is_refused_at_every_request(self):
        self.begin(private_network=False)
        self.ask('http://plain.test/')
        self.s.sendall(('GET http://192.168.1.1/ HTTP/1.1\r\nHost: 192.168.1.1\r\nProxy-Authorization: ' + basic('ghostcore', SECRET) + '\r\n\r\n').encode())
        self.assertIsNone(self.answer())
        self.assertEqual((len(self.site.seen), self.site.asked), (1, [('plain.test', 80)]))

    def test_what_is_sent_along_arrives_exactly_and_ends_where_it_ends(self):
        self.begin()
        trap = b'GET http://evil.test/ HTTP/1.1\r\n\r\n'
        for pieces in (0, 7):
            self.assertEqual(self.ask('http://plain.test/post', 'POST', trap * 3, [f'Content-Length: {3 * len(trap)}'], pieces)[0], b'HTTP/1.1 200 OK')
            self.assertEqual(self.site.seen[-1][2], trap * 3)
            chunks = b''.join(b'%x;name=value\r\n' % len(c) + c + b'\r\n' for c in (trap, b'0\r\n\r\n', b'x' * 300)) + b'0\r\n\r\n'
            self.assertEqual(self.ask('http://plain.test/chunks', 'POST', chunks, ['Transfer-Encoding: chunked'], pieces)[0], b'HTTP/1.1 200 OK')
            self.assertEqual(self.site.seen[-1][2], chunks)
            self.assertEqual(self.ask('http://plain.test/after')[0], b'HTTP/1.1 200 OK')
        self.assertEqual([h.split()[1] for _, h, _ in self.site.seen], ['/post', '/chunks', '/after'] * 2)
        self.assertEqual({n for n, _, _ in self.site.seen}, {1})

    def test_big_answers_and_uploads(self):
        self.begin()
        for _ in range(3):
            self.assertEqual(len(self.ask('http://plain.test/big')[1]), 700_002)
            self.assertEqual(self.ask('http://plain.test/up', 'POST', b'y' * 900_000, ['Content-Length: 900000'])[0], b'HTTP/1.1 200 OK')
            self.assertEqual(len(self.site.seen[-1][2]), 900_000)
        end = time.time() + 12                                  # (what went over an open connection is counted within some seconds)
        while time.time() < end and self.bridge.traffic[1] < 2_700_000:
            time.sleep(0.1)
        self.assertGreater(self.bridge.traffic[0], 2_100_000)
        self.assertGreater(self.bridge.traffic[1], 2_700_000)

    def test_a_website_that_closes_closes_the_browsers_connection_too(self):
        """The browser then sends its next request on a new connection by itself."""
        self.begin(close_after=2)
        self.assertTrue(self.ask('http://plain.test/') and self.ask('http://plain.test/'))
        self.s.settimeout(5)
        self.assertEqual(self.s.recv(10), b'')
        self.connect()
        self.assertEqual(self.ask('http://plain.test/three')[0], b'HTTP/1.1 200 OK')
        self.assertEqual([n for n, _, _ in self.site.seen], [1, 1, 2])

    def test_several_requests_at_once_are_answered_in_order(self):
        """(No browser does that any more, but nothing may get lost.)"""
        self.begin()
        one = ('GET http://plain.test/%d HTTP/1.1\r\nHost: plain.test\r\nProxy-Authorization: ' + basic('ghostcore', SECRET) + '\r\n\r\n')
        self.s.sendall(''.join(one % n for n in range(5)).encode())
        got = b''
        while got.count(b'HTTP/1.1 200 OK') < 5 or not got.endswith(b'5 xxx'):
            got += self.s.recv(65536)
        self.assertEqual([h.split()[1] for _, h, _ in self.site.seen], ['/0', '/1', '/2', '/3', '/4'])

    def test_no_thread_or_connection_is_left(self):
        self.begin()
        before = threading.active_count()
        for _ in range(5):
            self.ask('http://plain.test/')
            self.connect()
        self.s.close()
        end = time.time() + 5
        while time.time() < end and threading.active_count() > before:
            time.sleep(0.05)
        self.assertLessEqual(threading.active_count(), before)


class WithARealBrowser(unittest.TestCase):
    """The same page in the engine itself, once without a proxy and once through the bridge: the website cannot tell which is which."""

    def visit(self, through_the_bridge):
        from tests.page_script import launch, need_browser
        site = Website(socks=through_the_bridge)
        self.addCleanup(site.close)
        args = ['--disable-features=HttpsUpgrades,HttpsFirstBalancedModeAutoEnable']
        if through_the_bridge:
            bridge = proxy_bridge.ProxyBridge('SOCKS5', '127.0.0.1', site.port, private_network=True)
            args.append(f'--proxy-server=http://127.0.0.1:{bridge.start()}')
            self.addCleanup(bridge.stop)
        else:
            args += [f'--host-resolver-rules=MAP plain.test 127.0.0.1:{site.port}', '--no-proxy-server']
        with need_browser()() as pw:
            browser = launch(pw, *args)
            page = browser.new_page()
            page.goto('http://plain.test/')
            page.evaluate("""async () => { for (let i = 0; i < 6; i++) await (await fetch('/n' + i, i % 2 ? { method: 'POST', body: 'x'.repeat(i * 1000) } : {})).text(); }""")
            browser.close()
        return [s for s in site.seen if 'plain.test' in s[1]]

    def test_the_website_sees_what_it_would_see_without_a_proxy(self):
        direct, bridge = self.visit(False), self.visit(True)
        asked = lambda seen: sorted((head, body) for _, head, body in seen if '/favicon' not in head)
        self.assertEqual(len(asked(direct)), 7)
        self.assertEqual(asked(bridge), asked(direct))
        for seen in (direct, bridge):
            self.assertLessEqual(len({n for n, _, _ in seen}), 4)                 # (one or two would do; the browser opens some ahead)


class TakeAuthorizationTests(unittest.TestCase):
    def test_header_removed_and_value_returned(self):
        raw = b'CONNECT a:1 HTTP/1.1\r\nHost: a:1\r\nProxy-Authorization: Basic abc\r\nUser-Agent: x\r\n\r\nBODY'
        cleaned, presented = proxy_bridge.ProxyBridge._take_proxy_authorization(raw)
        self.assertEqual(presented, b'Basic abc')
        self.assertNotIn(b'Proxy-Authorization', cleaned)
        self.assertTrue(cleaned.endswith(b'\r\n\r\nBODY'))
        self.assertIn(b'User-Agent: x', cleaned)

    def test_no_header(self):
        raw = b'GET / HTTP/1.1\r\nHost: a\r\n\r\n'
        cleaned, presented = proxy_bridge.ProxyBridge._take_proxy_authorization(raw)
        self.assertIsNone(presented)
        self.assertEqual(cleaned, raw)


if __name__ == '__main__':
    unittest.main()

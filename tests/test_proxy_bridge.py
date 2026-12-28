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
            self.assertIn(b'socks-echo:GET /a?b=1 HTTP/1.1', resp)
            self.assertIn(b'Connection: close', resp)
            self.assertNotIn(b'Proxy-Connection', resp)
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

    def test_keep_alive_is_replaced_by_close_towards_an_http_proxy(self):
        up = FakeHttpUpstream()
        bridge = proxy_bridge.ProxyBridge('HTTP', '127.0.0.1', up.port, UP_USER, UP_PASS)
        port = bridge.start()
        try:
            talk(port, b'GET http://plain.test/ HTTP/1.1\r\nHost: plain.test\r\nProxy-Connection: keep-alive\r\nConnection: keep-alive\r\n\r\n')
            head = up.heads[-1].decode().lower()
            self.assertIn('connection: close', head)
            self.assertNotIn('keep-alive', head)
        finally:
            bridge.stop()
            up.close()

    def test_upgrade_requests_keep_their_connection_header(self):
        raw = b'GET http://a.test/ HTTP/1.1\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n'
        self.assertEqual(proxy_bridge.ProxyBridge._force_close(raw), raw)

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

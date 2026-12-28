"""What the local bridge does with every kind of remote proxy, and what it says when one fails (wave 4).
Fake proxies on this PC only; no network.  Run: python -m unittest discover -s tests -v"""
import os
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
import proxy_bridge as pb  # noqa: E402


def rx(sock, n):
    data = b''
    while len(data) < n:
        part = sock.recv(n - len(data))
        if not part:
            raise EOFError
        data += part
    return data


class Proxy:
    """A fake remote proxy.  `serve(conn)` answers one connection after the protocol part; what was asked for is in .seen"""

    def __init__(self, speak, serve=None, wrap=None, port=0):
        self.speak, self.serve, self.wrap, self.seen = speak, serve or (lambda c: None), wrap, []
        self.sock = socket.socket()
        self.sock.bind(('127.0.0.1', port))
        self.sock.listen(20)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(conn,), daemon=True).start()

    def _one(self, conn):
        try:
            conn.settimeout(10)
            if self.wrap:
                conn = self.wrap(conn)
            if self.speak(self, conn):
                self.serve(conn)
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def close(self):
        self.sock.close()


def socks5(user=None, password=None, early=b''):
    def speak(self, c):
        ver, n = rx(c, 2)
        if ver != 5:
            return False                           # not SOCKS5: a real server hangs up
        methods = rx(c, n)
        if user is not None:
            if 2 not in methods:
                self.seen.append('no login offered')
                c.sendall(b'\x05\xff')
                return False
            c.sendall(b'\x05\x02')
            rx(c, 1)
            u = rx(c, rx(c, 1)[0]).decode()
            p = rx(c, rx(c, 1)[0]).decode()
            self.seen.append((u, p))
            good = (u, p) == (user, password)
            c.sendall(b'\x01\x00' if good else b'\x01\x01')
            if not good:
                return False
        else:
            c.sendall(b'\x05\x00')
        head = rx(c, 4)
        host = rx(c, rx(c, 1)[0]).decode() if head[3] == 3 else socket.inet_ntop(socket.AF_INET if head[3] == 1 else socket.AF_INET6, rx(c, 4 if head[3] == 1 else 16))
        self.seen.append((host, struct.unpack('!H', rx(c, 2))[0]))
        c.sendall(b'\x05\x00\x00\x01' + b'\x00' * 6 + early)
        return True
    return speak


def socks4(user=''):
    def cstr(c):
        out = b''
        while True:
            b = rx(c, 1)
            if b == b'\x00':
                return out.decode()
            out += b

    def speak(self, c):
        first = rx(c, 1)
        if first != b'\x04':
            return False
        rx(c, 1)
        port, addr = struct.unpack('!H', rx(c, 2))[0], rx(c, 4)
        who = cstr(c)
        host = cstr(c) if addr[:3] == b'\x00\x00\x00' and addr[3] else socket.inet_ntoa(addr)
        self.seen.append((who, host, port))
        ok = who == user
        c.sendall(b'\x00' + (b'\x5a' if ok else b'\x5d') + b'\x00' * 6)
        return ok
    return speak


def http(login=None, status=b'200 OK', early=b''):
    import base64

    def speak(self, c):
        data = b''
        while b'\r\n\r\n' not in data:
            part = c.recv(4096)
            if not part:
                return False
            data += part
            if not data[:1].isalpha():
                return False                       # a SOCKS greeting: this proxy just hangs up
        self.seen.append(data)
        if login is not None and base64.b64encode(login.encode()) not in data:
            c.sendall(b'HTTP/1.1 407 Proxy Authentication Required\r\n\r\n')
            return False
        c.sendall(b'HTTP/1.1 ' + status + b'\r\n\r\n' + early)
        return status.startswith(b'2')
    return speak


class Base(unittest.TestCase):
    def setUp(self):
        pb.ProxyBridge._SPOKEN.clear()

    def bridge(self, kind, proxy, user='', password=''):
        b = pb.ProxyBridge(kind, '127.0.0.1', proxy.port, user, password)
        b.start()
        self.addCleanup(b.stop)
        self.addCleanup(proxy.close)
        return b

    def ask(self, b, target=b'shop.example.test:443', send=b'', wait=12.0):
        c = socket.create_connection(('127.0.0.1', b.local_port), timeout=10)
        c.settimeout(wait)
        c.sendall(b'CONNECT ' + target + b' HTTP/1.1\r\nHost: x\r\n\r\n' + send)
        out = b''
        try:
            while True:
                part = c.recv(65536)
                if not part:
                    break
                out += part
        except socket.timeout:
            pass
        c.close()
        return out


class Logins(Base):
    def test_a_name_without_a_password_is_sent(self):
        for kind, speak in (('SOCKS5', socks5('token-abc', '')), ('HTTP', http('token-abc:'))):
            with self.subTest(kind):
                p = Proxy(speak, lambda c: c.sendall(b'hello'))
                self.assertIn(b'hello', self.ask(self.bridge(kind, p, 'token-abc', '')))

    def test_a_refused_login_is_named_as_the_reason_and_never_quotes_it(self):
        for kind, speak in (('SOCKS5', socks5('shop', 'right')), ('HTTP', http('shop:right'))):
            with self.subTest(kind):
                p = Proxy(speak)
                b = self.bridge(kind, p, 'shop', 'WRONG-SECRET')
                self.assertTrue(self.ask(b).startswith(b'HTTP/1.1 502'))
                err = b.diagnostics()['lastError']
                self.assertEqual(err['kind'], 'login')
                self.assertIn('user name or password', err['text'])
                self.assertNotIn('WRONG-SECRET', str(b.diagnostics()))

    def test_a_missing_login_is_named(self):
        b = self.bridge('SOCKS5', Proxy(socks5('shop', 'x')))
        self.ask(b)
        self.assertEqual(b.diagnostics()['lastError']['kind'], 'login')

    def test_a_blocked_or_expired_plan_is_named(self):
        b = self.bridge('HTTP', Proxy(http(status=b'403 Forbidden')))
        self.ask(b)
        self.assertIn('expired plan', b.diagnostics()['lastError']['text'])

    def test_a_dead_proxy_is_unreachable_and_the_message_goes_away_when_it_works_again(self):
        p = Proxy(socks5(), lambda c: c.sendall(b'hi'))
        b = self.bridge('SOCKS5', p)
        b.note_result(pb.UpstreamError('unreachable', 'x'))
        self.assertIn(b'hi', self.ask(b))
        self.assertIsNone(b.diagnostics()['lastError'])
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            b.remote_port = s.getsockname()[1]
        self.ask(b)
        self.assertEqual(b.diagnostics()['lastError']['kind'], 'unreachable')


class Protocols(Base):
    def test_socks4_gets_the_host_name_never_a_looked_up_address(self):
        p = Proxy(socks4('me'), lambda c: c.sendall(b'four'))
        self.assertIn(b'four', self.ask(self.bridge('SOCKS4', p, 'me')))
        self.assertEqual(p.seen[-1], ('me', 'shop.example.test', 443))

    def test_socks4_refuses_ipv6_instead_of_going_around_the_proxy(self):
        p = Proxy(socks4())
        b = self.bridge('SOCKS4', p)
        self.assertTrue(self.ask(b, b'[2001:db8::1]:443').startswith(b'HTTP/1.1 502'))
        self.assertEqual(p.seen, [])
        self.assertIn('IPv6', b.diagnostics()['lastError']['text'])

    def test_first_bytes_of_both_sides_survive(self):
        got = []
        for kind, speak in (('HTTP', http(early=b'220 ready\r\n')), ('SOCKS5', socks5(early=b'220 ready\r\n'))):
            with self.subTest(kind):
                p = Proxy(speak, lambda c: got.append(rx(c, 6)))
                self.assertIn(b'220 ready', self.ask(self.bridge(kind, p), send=b'EHLO x'))
                time.sleep(0.2)
                self.assertEqual(got[-1], b'EHLO x')

    def test_https_label_on_a_plain_http_proxy_works_and_says_so(self):
        p = Proxy(http('u:p'), lambda c: c.sendall(b'plain'))
        b = self.bridge('HTTPS', p, 'u', 'p')
        self.assertIn(b'plain', self.ask(b), b.diagnostics())
        self.assertIn('unencrypted', b.diagnostics()['notice'])

    def test_however_a_plain_proxy_hangs_up_on_tls_it_is_a_plain_proxy(self):
        """On Windows a connection that the other side has closed is "reset" one time and "aborted" (error 10053) another time; the second one was taken for an HTTPS proxy, and no page loaded."""
        for reason in (ConnectionResetError(10054, 'reset'), ConnectionAbortedError(10053, 'aborted'), BrokenPipeError(32, 'closed'), ssl.SSLEOFError(8, 'EOF'), socket.timeout('timed out'), EOFError()):
            with self.subTest(type(reason).__name__):
                pb.ProxyBridge._SPOKEN.clear()
                p = Proxy(http('u:p'), lambda c: c.sendall(b'plain'))

                def hang_up(bridge, sock):
                    sock.close()
                    raise reason
                with mock.patch.object(pb.ProxyBridge, '_tls_wrap', hang_up):
                    b = self.bridge('HTTPS', p, 'u', 'p')
                self.assertEqual((b.remote_type, b.tls), ('HTTP', False))
                self.assertIn(b'plain', self.ask(b))

    def test_a_proxy_that_was_away_at_the_start_is_asked_later(self):
        """it is taken for what the person called it, and the profile must not stay without a connection until its next start"""
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            nobody = mock.Mock(port=s.getsockname()[1])
        b = self.bridge('HTTPS', nobody, 'u', 'p')
        self.assertEqual((b.remote_type, b.tls, b.diagnostics()['notice']), ('HTTPS', True, ''))
        self.assertTrue(self.ask(b).startswith(b'HTTP/1.1 502'))
        self.assertEqual(b.diagnostics()['lastError']['kind'], 'unreachable')
        p = Proxy(http('u:p'), lambda c: c.sendall(b'plain'), port=nobody.port)
        self.addCleanup(p.close)
        self.assertIn(b'plain', self.ask(b))
        self.assertEqual((b.remote_type, b.tls, 'unencrypted' in b.diagnostics()['notice']), ('HTTP', False, True))

    @unittest.skipUnless(shutil.which('openssl'), 'needs the openssl command to make a certificate')
    def test_a_real_https_proxy_gets_tls_and_a_bad_certificate_gets_no_login(self):
        tmp = tempfile.mkdtemp(prefix='gc_tls_')
        self.addCleanup(shutil.rmtree, tmp, True)
        crt, key = os.path.join(tmp, 'c.pem'), os.path.join(tmp, 'k.pem')
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2', '-subj', '/CN=127.0.0.1', '-addext', 'subjectAltName=IP:127.0.0.1',
                        '-keyout', key, '-out', crt], check=True, capture_output=True)
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.load_cert_chain(crt, key)
        big = os.urandom(700000)
        p = Proxy(http('u:p'), lambda c: (c.sendall(big), c.recv(1)), wrap=lambda c: server.wrap_socket(c, server_side=True))
        real = ssl.create_default_context
        pb.ssl.create_default_context = lambda *a, **k: real(cafile=crt)
        try:
            b = self.bridge('HTTPS', p, 'u', 'p')
            self.assertTrue(b.tls)
            self.assertEqual(self.ask(b).partition(b'\r\n\r\n')[2], big)
        finally:
            pb.ssl.create_default_context = real
        pb.ProxyBridge._SPOKEN.clear()
        p.seen.clear()
        b = self.bridge('HTTPS', p, 'u', 'p')                            # the same proxy without a trusted certificate
        self.assertTrue(self.ask(b).startswith(b'HTTP/1.1 502'))
        self.assertEqual(p.seen, [])                                       # it never saw a request, so no login either
        self.assertIn('certificate', b.diagnostics()['lastError']['text'])

    def test_what_worked_is_remembered_and_checked_again_when_it_stops_working(self):
        p = Proxy(http(), lambda c: c.sendall(b'one'))
        self.assertIn(b'one', self.ask(self.bridge('HTTP', p)))
        n = len(p.seen)
        b = self.bridge('HTTP', p)
        self.assertTrue(b._unsure)
        p.speak = socks5()                                                 # the seller changed the port to SOCKS5
        p.serve = lambda c: c.sendall(b'two')
        self.assertIn(b'two', self.ask(b))
        self.assertEqual(b.remote_type, 'SOCKS5')
        self.assertGreaterEqual(n, 1)

    def test_split_host_port(self):
        self.assertEqual(pb.split_host_port('[2001:db8::1]:1080'), ('2001:db8::1', 1080))
        self.assertEqual(pb.split_host_port('2001:db8::1', 7), ('2001:db8::1', 7))
        self.assertEqual(pb.split_host_port('gate.example.test:7000'), ('gate.example.test', 7000))
        self.assertEqual(pb.split_host_port('1.2.3.4:x', 5), ('1.2.3.4', 5))


class Relay(Base):
    def test_a_stalled_upload_does_not_hold_up_the_download(self):
        release = threading.Event()

        def serve(c):                                       # reads nothing (the upload stalls) but keeps sending
            for _ in range(20):
                c.sendall(b'D' * 50000)
            release.wait(8)
        b = self.bridge('SOCKS5', Proxy(socks5(), serve))
        c = socket.create_connection(('127.0.0.1', b.local_port), timeout=10)
        c.sendall(b'CONNECT up.example.test:443 HTTP/1.1\r\n\r\n')
        stop = threading.Event()

        def upload():
            try:
                while not stop.is_set():
                    c.sendall(b'U' * 65536)
            except OSError:
                pass
        time.sleep(0.3)
        threading.Thread(target=upload, daemon=True).start()
        time.sleep(1.0)                                     # by now the upload direction is full
        got, end = 0, time.time() + 6
        c.settimeout(6)
        while got < 1000000 and time.time() < end:
            got += len(c.recv(65536))
        release.set()
        stop.set()
        c.close()
        self.assertGreaterEqual(got, 1000000)

    def test_the_answer_still_arrives_after_the_client_has_finished_sending(self):
        def serve(c):
            while c.recv(4096):
                pass
            time.sleep(0.3)
            c.sendall(b'the whole answer')
        b = self.bridge('SOCKS5', Proxy(socks5(), serve))
        c = socket.create_connection(('127.0.0.1', b.local_port), timeout=10)
        c.sendall(b'CONNECT a.example.test:80 HTTP/1.1\r\n\r\n')
        time.sleep(0.3)
        c.sendall(b'question')
        c.shutdown(socket.SHUT_WR)
        out = b''
        while True:
            part = c.recv(4096)
            if not part:
                break
            out += part
        self.assertTrue(out.endswith(b'the whole answer'))

    def test_stop_closes_the_port_at_once(self):
        b = self.bridge('SOCKS5', Proxy(socks5()))
        socket.create_connection(('127.0.0.1', b.local_port), timeout=2).close()
        b.stop()
        time.sleep(0.2)
        with self.assertRaises(OSError):
            socket.create_connection(('127.0.0.1', b.local_port), timeout=2).close()

    def test_a_port_that_is_given_up_in_a_moment_is_waited_for(self):
        """After a GhostCore restart an open browser needs its bridge on the same port, which Windows may keep closed for some seconds."""
        first = pb.exclusive_listener()
        self.addCleanup(first.close)
        port = first.getsockname()[1]
        with self.assertRaises(OSError):
            pb.exclusive_listener(port=port)
        threading.Timer(0.7, first.close).start()
        t0 = time.time()
        pb.exclusive_listener(port=port, patience=8.0).close()
        self.assertLess(time.time() - t0, 5.0)

    @unittest.skipUnless(hasattr(socket, 'SO_EXCLUSIVEADDRUSE'), 'Windows only')
    def test_no_other_program_can_share_the_port(self):
        s = pb.exclusive_listener()
        self.addCleanup(s.close)
        with socket.socket() as thief:
            thief.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            with self.assertRaises(OSError):
                thief.bind(('127.0.0.1', s.getsockname()[1]))


if __name__ == '__main__':
    unittest.main()

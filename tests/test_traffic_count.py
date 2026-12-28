"""The bridge's traffic counter against what a remote proxy really received and sent: every kind of proxy, tunnels and plain http, and while a connection is still open.
Fake proxies on this PC only; no network.  Run: python -m unittest tests.test_traffic_count -v"""
import os
import socket
import sys
import threading
import time
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
import geo_lookup  # noqa: E402
import proxy_bridge as pb  # noqa: E402
from tests.test_bridge_upstreams import Proxy, http, rx, socks4, socks5  # noqa: E402


class Counted:
    """A socket that counts what the remote proxy receives and sends."""

    def __init__(self, sock, totals):
        self._sock, self._totals = sock, totals

    def recv(self, n):
        data = self._sock.recv(n)
        self._totals[1] += len(data)
        return data

    def sendall(self, data):
        self._sock.sendall(data)
        self._totals[0] += len(data)

    def __getattr__(self, name):
        return getattr(self._sock, name)


def upload_then_answer(size_up, size_down):
    def serve(c):
        rx(c, size_up)
        for _ in range(size_down // 65536):
            c.sendall(b'x' * 65536)
        c.sendall(b'x' * (size_down % 65536))
    return serve


class TrafficCounter(unittest.TestCase):
    def bridge(self, kind, speak, serve, user='', password=''):
        self.totals = [0, 0]                                 # [sent by the proxy, received by it]
        proxy = Proxy(speak, serve, wrap=lambda c: Counted(c, self.totals))
        self.addCleanup(proxy.close)
        b = pb.ProxyBridge(kind, '127.0.0.1', proxy.port, user, password)
        pb.ProxyBridge._SPOKEN[b._spoken_key] = (kind, False, time.time())           # what it speaks is known: no question in front that would count as well
        b.start()
        self.addCleanup(b.stop)
        return b

    def through(self, b, first, up, down):
        """One request of the browser: `up` bytes there, `down` bytes back."""
        with socket.create_connection(('127.0.0.1', b.local_port), timeout=10) as c:
            c.sendall(first)
            if first.startswith(b'CONNECT'):
                self.assertTrue(rx(c, 39).startswith(b'HTTP/1.1 200'))
            c.sendall(b'u' * up)
            got = 0
            while got < down:
                part = c.recv(65536)
                if not part:
                    break
                got += len(part)
            self.assertEqual(got, down)

    def agree(self, b, at_least):
        for _ in range(100):                                 # the last piece is told when the connection ends (and right after the page neither of the two may have counted anything)
            if b.traffic == self.totals and self.totals[0] > at_least[0] and self.totals[1] > at_least[1]:
                break
            time.sleep(0.05)
        self.assertEqual(b.traffic, self.totals)
        self.assertGreater(self.totals[0], at_least[0])
        self.assertGreater(self.totals[1], at_least[1])

    def test_tunnels_through_every_kind_of_proxy(self):
        for kind, speak, user, password in (('SOCKS5', socks5('u', 'secret'), 'u', 'secret'), ('SOCKS5', socks5(), '', ''), ('SOCKS4', socks4(), '', ''), ('HTTP', http('u:p'), 'u', 'p')):
            with self.subTest(kind=kind, login=bool(user)):
                b = self.bridge(kind, speak, upload_then_answer(5000, 700001), user, password)
                self.through(b, b'CONNECT shop.test:443 HTTP/1.1\r\nHost: shop.test:443\r\n\r\n', 5000, 700001)
                self.agree(b, (700001, 5000))
                self.assertLess(self.totals[0] - 700001, 200)

    def test_what_comes_together_with_the_answer_of_the_proxy_counts_too(self):
        def speak(self, c):
            data = b''
            while b'\r\n\r\n' not in data:
                data += c.recv(4096)
            c.sendall(b'HTTP/1.1 200 OK\r\n\r\n' + b'early' * 100)
            return True
        b = self.bridge('HTTP', speak, lambda c: c.sendall(b'late'))
        self.through(b, b'CONNECT shop.test:443 HTTP/1.1\r\n\r\n', 0, 504)
        self.agree(b, (504, 30))

    def test_a_page_without_https(self):
        def serve(c):
            data = b''
            while b'\r\n\r\n' not in data:
                data += c.recv(4096)
            c.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 3000\r\n\r\n' + b'x' * 3000)
        for kind, speak in (('SOCKS5', socks5()), ('HTTP', lambda self, c: True)):
            with self.subTest(kind=kind):
                b = self.bridge(kind, speak, serve)
                self.through(b, b'GET http://shop.test/a HTTP/1.1\r\nHost: shop.test\r\nUser-Agent: x\r\n\r\n', 0, 3041)
                self.agree(b, (3000, 40))

    def test_a_connection_that_stays_open_is_counted_while_it_runs(self):
        go_on = threading.Event()
        self.addCleanup(go_on.set)

        def serve(c):
            c.sendall(b'x' * 50000)
            go_on.wait(20)
        b = self.bridge('SOCKS5', socks5(), serve)
        with socket.create_connection(('127.0.0.1', b.local_port), timeout=10) as c:
            c.sendall(b'CONNECT shop.test:443 HTTP/1.1\r\n\r\n')
            rx(c, 39 + 50000)
            deadline = time.time() + 9
            while time.time() < deadline and b.traffic[0] < 50000:
                time.sleep(0.1)
            self.assertGreaterEqual(b.traffic[0], 50000)
            self.assertTrue(b.running)

    def test_the_meter_hears_everything_exactly_once(self):
        b = self.bridge('SOCKS5', socks5(), upload_then_answer(100, 100000))
        heard, lock = [0, 0], threading.Lock()

        def meter(down, up):
            with lock:
                heard[0] += down
                heard[1] += up
        self.through(b, b'CONNECT shop.test:443 HTTP/1.1\r\n\r\n', 100, 100000)
        self.agree(b, (100000, 100))
        b.set_meter(meter)                                   # the counters of a profile are connected after its browser has started
        self.assertEqual(heard, b.traffic)
        for _ in range(3):
            self.through(b, b'CONNECT shop.test:443 HTTP/1.1\r\n\r\n', 100, 100000)
        self.agree(b, (400000, 400))
        self.assertEqual(heard, b.traffic)

    def test_a_meter_that_fails_does_not_touch_the_page(self):
        b = self.bridge('SOCKS5', socks5(), upload_then_answer(100, 300000))
        b.set_meter(lambda down, up: 1 / 0)
        self.through(b, b'CONNECT shop.test:443 HTTP/1.1\r\n\r\n', 100, 300000)

    def test_a_test_of_a_proxy_is_paid_for_too(self):
        self.totals, heard = [0, 0], []
        proxy = Proxy(socks5('u', 'p'), wrap=lambda c: Counted(c, self.totals))
        self.addCleanup(proxy.close)
        old, geo_lookup.on_traffic = geo_lookup.on_traffic, lambda px, down, up: heard.append((px['ip'], px['port'], px['username'], down, up))
        try:
            found = geo_lookup.check_proxy('SOCKS5', '127.0.0.1', proxy.port, 'u', 'p')
        finally:
            geo_lookup.on_traffic = old
        self.assertTrue(found['online'], found)
        self.assertEqual({h[:3] for h in heard}, {('127.0.0.1', proxy.port, 'u')})
        self.assertGreater(sum(h[4] for h in heard), 10)


if __name__ == '__main__':
    unittest.main()

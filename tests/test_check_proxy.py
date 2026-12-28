"""check_proxy.py: the stand-in for a proxy, the listener that plays a program of this PC, the browser's own log and the list of its connections.
What a real browser does with them is the job of tests/leak_audit/run.py and tests/test_profile_check.py."""
import http.client
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import check_proxy as cp  # noqa: E402


def until(true, seconds=5):
    end = time.time() + seconds
    while time.time() < end and not true():
        time.sleep(0.02)
    return true()


class TheStandIn(unittest.TestCase):
    def ask(self, proxy, method, url, body=None, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', proxy.port, timeout=5)
        try:
            c.request(method, url, body=body, headers=headers or {})
            answer = c.getresponse()
            return answer.status, answer.read().decode()
        finally:
            c.close()

    def test_as_an_http_proxy_it_is_every_website_at_once(self):
        proxy = cp.StandIn('http', 4711, 'calls.leak.test:3478')
        self.addCleanup(proxy.close)
        self.assertEqual(proxy.address, f'http://127.0.0.1:{proxy.port}')
        status, page = self.ask(proxy, 'GET', 'http://leak.test/page')
        self.assertEqual(status, 200)
        self.assertIn('127.0.0.1:4711', page)
        self.assertIn('stun:calls.leak.test:3478', page)
        self.assertNotIn('LOCAL_PORT', page)
        self.assertEqual(self.ask(proxy, 'GET', 'http://[2001:db8::1]:8081/v6'), (200, 'ok'))
        self.assertEqual(proxy.hosts(), ['leak.test', '2001:db8::1'])
        self.assertEqual([e['port'] for e in proxy.events], [80, 8081])
        self.assertTrue(all(abs(e['at'] - time.time()) < 60 for e in proxy.events))

    def test_it_keeps_what_the_page_reports(self):
        proxy = cp.StandIn('http')
        self.addCleanup(proxy.close)
        self.assertIsNone(proxy.results)
        said = {'fetch': 'ok', 'candidates': ['x' * 9000]}                 # (more than one packet)
        self.ask(proxy, 'POST', 'http://leak.test/results', json.dumps(said))
        self.assertTrue(proxy.reported.wait(3))
        self.assertEqual(proxy.results, said)

    def test_it_notices_a_login_that_is_not_its_own(self):
        import base64
        proxy = cp.StandIn('http')
        self.addCleanup(proxy.close)
        for user in (cp.USER, 'ghostcore'):
            self.ask(proxy, 'GET', 'http://a.test/', headers={'Proxy-Authorization': 'Basic ' + base64.b64encode(f'{user}:x'.encode()).decode()})
        self.assertEqual(proxy.strange_logins(), ['ghostcore'])

    def test_as_a_socks_proxy(self):
        proxy = cp.StandIn('socks5')
        self.addCleanup(proxy.close)
        self.assertTrue(proxy.address.startswith('socks5://'))
        with socket.create_connection(('127.0.0.1', proxy.port), 5) as c:
            c.sendall(b'\x05\x01\x02')
            self.assertEqual(c.recv(2), b'\x05\x02')
            c.sendall(b'\x01\x01u\x01p')
            self.assertEqual(c.recv(2), b'\x01\x00')
            c.sendall(b'\x05\x01\x00\x03\x09leak.test' + struct.pack('!H', 80))
            self.assertEqual(c.recv(10)[:2], b'\x05\x00')
            c.sendall(b'POST /results HTTP/1.1\r\nHost: leak.test\r\nContent-Length: 10\r\n\r\n{"ipv6":1')
            time.sleep(0.1)
            c.sendall(b'}')                                                # (the body in two parts)
            self.assertIn(b'200 OK', c.recv(200))
        self.assertEqual(proxy.results, {'ipv6': 1})
        self.assertEqual(proxy.events[0]['atyp'], 3)                       # a name, not an address
        self.assertEqual(proxy.hosts(), ['leak.test'])

    def test_a_broken_request_harms_nobody(self):
        proxy = cp.StandIn('socks5')
        self.addCleanup(proxy.close)
        for rubbish in (b'GET / HTTP/1.1\r\n\r\n', b'\x05', b''):
            with socket.create_connection(('127.0.0.1', proxy.port), 5) as c:
                c.sendall(rubbish)
        self.assertEqual(proxy.events, [])


class TheEar(unittest.TestCase):
    def test_only_a_connection_that_says_something_counts_on_this_pc(self):
        ear = cp.Ear(own=True)
        self.addCleanup(ear.close)
        with socket.create_connection((ear.ip, ear.port), 5):              # every Chromium does this much before it decides
            pass
        time.sleep(0.2)
        self.assertEqual(ear.hits, 0)
        with socket.create_connection((ear.ip, ear.port), 5) as c:
            c.sendall(b'GET /')
            self.assertTrue(until(lambda: ear.hits == 1))

    def test_one_that_is_not_used_listens_nowhere(self):
        ear = cp.Ear(used=False)
        self.assertEqual((ear.ip, ear.port, ear.hits), (None, 0, 0))
        ear.close()


class TheBrowsersOwnLog(unittest.TestCase):
    LOG = {'constants': {'logEventTypes': {'HOST_RESOLVER_MANAGER_JOB': 7, 'DNS_TRANSACTION': 8, 'OTHER': 9}},
           'events': [{'type': 7, 'params': {'host': 'http://turn.leak.test:3478'}}, {'type': 8, 'params': {'hostname': 'www.example.com.'}}, {'type': 9, 'params': {'host': 'no'}}, {'type': 7}]}

    def names(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'net.json')
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text)
            return cp.names_looked_up(path)

    def test_the_names_it_asked_this_pc_about(self):
        self.assertEqual(self.names(json.dumps(self.LOG)), ['turn.leak.test', 'www.example.com'])

    def test_a_log_that_was_cut_off_is_read_as_well(self):
        cut = json.dumps(self.LOG)[:-2] + ',\n'
        with self.assertRaises(ValueError):
            json.loads(cut)
        self.assertEqual(self.names(cut), ['turn.leak.test', 'www.example.com'])


class TheListOfConnections(unittest.TestCase):
    def test_a_program_and_everything_it_started(self):
        parents = {1: 0, 10: 1, 11: 10, 12: 11, 20: 1, 21: 20}
        self.assertEqual(cp.tree_pids(10, parents), {10, 11, 12})
        self.assertEqual(cp.tree_pids(99, parents), {99})
        self.assertEqual(cp.tree_pids(5, {5: 6, 6: 5}), {5, 6})            # (numbers are used again: a circle must not hang it)

    def watch(self, target):
        """What is seen of a program whose child connects to `target`."""
        code = f'import socket, time; s = socket.create_connection({target!r}); time.sleep(20)'
        child = subprocess.Popen([sys.executable, '-c', f'import subprocess, sys; p = subprocess.Popen([sys.executable, "-c", {code!r}]); print(p.pid, flush=True); p.wait()'], stdout=subprocess.PIPE)
        grandchild = int(child.stdout.readline())
        watch = cp.Connections(child.pid, every=0.05).start()
        try:
            until(lambda: watch.works and (watch.seen or target[0].startswith('127.')))
            return watch.works, list(watch.seen)
        finally:
            watch.stop()
            os.kill(grandchild, 9)
            child.wait(5)
            child.stdout.close()

    @unittest.skipUnless(sys.platform.startswith('linux'), 'reads /proc')
    def test_a_connection_of_a_child_to_another_address_is_seen(self):
        ear = cp.Ear()
        if not ear.ip:
            self.skipTest('this computer has only 127.0.0.1')
        self.addCleanup(ear.close)
        self.assertEqual(self.watch((ear.ip, ear.port)), (True, [f'tcp {ear.ip}:{ear.port}']))

    @unittest.skipUnless(sys.platform.startswith('linux'), 'reads /proc')
    def test_one_to_this_pc_shows_only_that_the_list_works(self):
        with socket.create_server(('127.0.0.1', 0)) as server:
            self.assertEqual(self.watch(server.getsockname()[:2]), (True, []))

    def test_the_list_of_windows_is_read_right(self):
        def row4(state, remote, port, pid):
            return struct.pack('<I4sI4sII', state, socket.inet_aton('192.168.1.5'), socket.htons(5000), socket.inet_aton(remote), socket.htons(port), pid)

        def row6(state, remote, port, pid):
            return struct.pack('<16sII16sIIII', b'\0' * 16, 0, socket.htons(5000), socket.inet_pton(socket.AF_INET6, remote), 0, socket.htons(port), state, pid)
        rows = {2: [row4(5, '203.0.113.7', 443, 42), row4(2, '0.0.0.0', 0, 42), row4(5, '203.0.113.8', 443, 7), row4(3, '127.0.0.1', 50221, 42)], 23: [row6(5, '2001:db8::9', 8443, 42)]}
        with mock.patch.object(cp._Windows, '_table', lambda family: struct.pack('<I', len(rows[family])) + b''.join(rows[family]) + b'\0' * 50):
            self.assertEqual(cp._Windows.connections({42}), [('tcp', '203.0.113.7', 443), ('tcp', '127.0.0.1', 50221), ('tcp6', '2001:db8::9', 8443)])

    @unittest.skipUnless(sys.platform == 'win32', 'asks Windows')
    def test_windows_gives_its_lists(self):
        self.assertIn(os.getpid(), cp._Windows.parents())
        with socket.create_server(('127.0.0.1', 0)) as server, socket.create_connection(server.getsockname()[:2]):
            port = server.getsockname()[1]
            self.assertIn(('tcp', '127.0.0.1', port), cp._Windows.connections(range(1 << 32)))

    def test_the_browser_can_be_named_later(self):
        started, looked = {}, []
        watch = cp.Connections(lambda: started.get('pid'), every=0.02)
        watch._system = type('S', (), {'parents': staticmethod(lambda: {}), 'connections': staticmethod(lambda pids: looked.append(pids) or [('tcp', '203.0.113.7', 443)])})
        watch.start()
        self.addCleanup(watch.stop)
        time.sleep(0.1)
        self.assertEqual((looked, watch.works), ([], False))
        started['pid'] = 77
        self.assertTrue(until(lambda: watch.seen == ['tcp 203.0.113.7:443']))
        self.assertEqual(looked[0], {77})

    def test_a_system_without_a_list_is_not_trusted(self):
        def none(*_):
            raise OSError('no list')
        with mock.patch.object(cp._Linux, 'parents', none), mock.patch.object(cp._Windows, 'parents', none):
            watch = cp.Connections(os.getpid(), every=0.02).start()
            time.sleep(0.1)
            watch.stop()
        self.assertEqual((watch.works, watch.seen), (False, []))

    def test_nor_one_whose_list_stops_making_sense(self):
        answers = iter([[('tcp', '127.0.0.1', 5000)]])
        watch = cp.Connections(1, every=0.02)
        watch._system = type('S', (), {'parents': staticmethod(lambda: {}), 'connections': staticmethod(lambda pids: next(answers))})
        watch.start()
        self.addCleanup(watch.stop)
        time.sleep(0.3)                                                    # (the second look fails)
        self.assertFalse(watch.works)


class Addresses(unittest.TestCase):
    def test_what_counts_as_an_address_in_the_offer_of_a_call(self):
        for text in ('candidate:1 1 udp 2 192.168.1.5 5000 typ host', 'a 203.0.113.7 b', 'c=IN IP6 2001:db8:1:2:3:4:5:6'):
            self.assertTrue(cp.has_address(text), text)
        for text in ('candidate:1 1 udp 2 9f1c2d3e-1234.local 5000 typ host', '', 'version 158.0.8127.88'):
            self.assertFalse(cp.has_address(text), text)


if __name__ == '__main__':
    unittest.main()

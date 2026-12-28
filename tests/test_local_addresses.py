"""Websites and this PC: which addresses the bridge refuses (proxy_bridge), which switches the browser gets for that (stealth_engine), and that the dashboard asks about the same ones.
What a real browser then does is the job of tests/leak_audit/run.py.
Run: python -m unittest tests.test_local_addresses -v"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))
import proxy_bridge  # noqa: E402
import server  # noqa: E402
import stealth_engine as se  # noqa: E402
from server_harness import UA, profile  # noqa: E402
from test_proxy_bridge import SECRET, UP_PASS, UP_USER, FakeHttpUpstream, FakeSocks5Upstream, basic, talk  # noqa: E402

LOCAL = ['localhost', 'LOCALHOST', 'localhost.', 'shop.localhost', '127.0.0.1', '127.255.0.3', '127.1', '0x7f.1', '0177.0.0.1', '2130706433', '0', '0.0.0.0', '::1', '[::1]', '::', '::ffff:127.0.0.1',
         '::ffff:192.168.0.7', '10.0.0.1', '10.1', '172.16.0.1', '172.31.255.255', '192.168.1.1', '192.168.257', '100.64.0.1', '169.254.1.1', '224.0.0.251', 'fe80::1', 'fe80::1%eth0', 'fd00::5', 'ff02::1',
         'router', 'my-server', 'nas.local', 'pc.lan', 'x.home.arpa', 'db.internal', 'wiki.corp', 'a.intranet', 'x.home', 'x.localdomain']
ELSEWHERE = ['example.com', 'gate.example.com', 'www.homepage.com', 'local.example.com', 'internal.example.org', 'localhost.example.com', '8.8.8.8', '172.15.0.1', '172.32.0.1', '192.169.0.1', '100.63.0.1', '100.128.0.1',
             '11.0.0.1', '126.255.255.255', '128.0.0.1', '1.2.3.4', '2001:db8::1', '[2001:db8::1]', '2606:4700::1111', '1.2.3.4.5', '999.1.1.1', '', None]


class WhichAddresses(unittest.TestCase):
    def test_the_bridge(self):
        for name in LOCAL:
            self.assertTrue(proxy_bridge.is_local_address(name), name)
        for name in ELSEWHERE:
            self.assertFalse(proxy_bridge.is_local_address(name), name)

    def test_the_dashboard_asks_about_the_same_ones(self):
        """(For the address of a proxy, where nobody writes 127.1 or 2130706433.)"""
        if not shutil.which('node'):
            self.skipTest('needs node')
        with open(os.path.join(ROOT, 'app.js'), encoding='utf-8') as f:
            code = re.search(r'function gcIsLocalAddress\(name\) \{.*?\n  \}\n', f.read(), re.S).group(0)
        names = [n for n in LOCAL if not re.match(r'^(127\.1|10\.1|192\.168\.257|0177.*|0x.*)$', n)] + ELSEWHERE
        out = subprocess.run(['node', '-e', code + '; console.log(JSON.stringify(%s.map(gcIsLocalAddress)))' % json.dumps(names)], stdout=subprocess.PIPE, check=True, timeout=60).stdout
        for name, told in zip(names, json.loads(out)):
            self.assertEqual(told, proxy_bridge.is_local_address(name), name)


class Refusing(unittest.TestCase):
    LOGIN = 'Proxy-Authorization: ' + basic('ghostcore', SECRET) + '\r\n'

    def bridge(self, kind, **more):
        up = FakeHttpUpstream() if kind == 'HTTP' else FakeSocks5Upstream()
        self.addCleanup(up.close)
        b = proxy_bridge.ProxyBridge(kind, '127.0.0.1', up.port, UP_USER, UP_PASS, auth_token=SECRET, **more)
        b.start()
        self.addCleanup(b.stop)
        self.addCleanup(proxy_bridge.ProxyBridge._SPOKEN.clear)
        return b, lambda: up.heads if kind == 'HTTP' else up.requests

    def get(self, b, host, extra=''):
        return talk(b.local_port, f'GET http://{host}/ HTTP/1.1\r\nHost: {host}\r\n{self.LOGIN}{extra}\r\n'.encode())

    def connect(self, b, address):
        return talk(b.local_port, f'CONNECT {address} HTTP/1.1\r\nHost: {address}\r\n{self.LOGIN}\r\nhello'.encode())

    def test_a_proxy_program_on_this_pc(self):
        for kind in ('HTTP', 'SOCKS5'):
            b, asked = self.bridge(kind)
            self.assertTrue(b.refuse_local)
            for host in ('192.168.1.1', '127.0.0.1:631', '[::1]:8080', 'router', 'nas.local:5000'):
                self.assertEqual(self.get(b, host), b'', 'a script gets what a closed port gives: nothing')
            for address in ('192.168.1.1:443', '10.0.0.1:3478', '[fd00::1]:443', 'localhost:443', '127.1:80'):
                self.assertTrue(self.connect(b, address).startswith(b'HTTP/1.1 502'), address)
            self.assertEqual(asked(), [], 'the proxy never heard of it')
            self.assertIn('did not get it', b.diagnostics()['notice'])
            page = self.get(b, '192.168.1.1', 'Upgrade-Insecure-Requests: 1\r\n')
            self.assertTrue(page.startswith(b'HTTP/1.1 403'))
            for text in (b'did not open 192.168.1.1', b'Pages may open private addresses', b'no-store'):
                self.assertIn(text, page)
            self.assertIn(b'echo:hello', self.connect(b, 'example.com:443'), 'everything else works')
            self.assertEqual(len(asked()), 1)

    def test_the_page_cannot_be_given_other_contents(self):
        b, _asked = self.bridge('HTTP')
        page = self.get(b, '<img/src=x>.local', 'Upgrade-Insecure-Requests: 1\r\n')
        self.assertNotIn(b'<img', page)

    def test_the_person_allowed_it(self):
        for kind in ('HTTP', 'SOCKS5'):
            b, asked = self.bridge(kind, private_network=True)
            self.assertIn(b'echo:hello', self.connect(b, '192.168.1.1:443'))
            self.get(b, '10.0.0.1')
            self.assertEqual((len(asked()), b.diagnostics()['notice']), (2, ''))

    def test_a_proxy_somewhere_else_has_its_own_private_network(self):
        for address, refuses in (('203.0.113.5', False), ('gate.example.com', False), ('127.0.0.1', True), ('localhost', True), ('192.168.1.20', True), ('my-server', True)):
            self.assertEqual(proxy_bridge.ProxyBridge('SOCKS5', address, 1080).refuse_local, refuses, address)

    def test_a_request_without_the_login_learns_nothing(self):
        b, _asked = self.bridge('HTTP', ready_wait=0)
        self.assertTrue(talk(b.local_port, b'GET http://192.168.1.1/ HTTP/1.1\r\nHost: 192.168.1.1\r\nUpgrade-Insecure-Requests: 1\r\n\r\n').startswith(b'HTTP/1.1 407'))
        self.assertEqual(b.diagnostics()['notice'], '')


class Switches(unittest.TestCase):
    """What the browser is started with."""

    def launch(self, proxy='', elevated=False, supervisor=True, **more):
        seen = {}

        def tunnel(*a, **k):
            seen['tunnel'] = k
            return mock.Mock(), 18080

        def start(args, **options):
            seen.update(args=list(args), line=True)
            return mock.Mock(pid=4321, poll=lambda: None), 'the line'

        def popen(args, **options):
            seen.update(args=list(args), line=False)
            return mock.Mock(pid=4321, poll=lambda: None)
        details = {}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(se, 'PROFILES_DIR', d), mock.patch.object(se, '_host', lambda limits=True, wait=15.0: None), \
                mock.patch.object(se, 'CHROME_EXEC', '/nowhere/chrome'), mock.patch.object(se.cdp_pipe, 'start', start), mock.patch.object(se.subprocess, 'Popen', popen), \
                mock.patch.object(se, 'starts_itself_again', lambda: elevated), mock.patch.object(se, '_supervisor_enabled', lambda port=None: supervisor), \
                mock.patch.object(se, '_supervise', lambda where, settings, *a: (seen.update(where=where, settings=settings), mock.Mock())[1]), mock.patch.object(se.cdp_client, 'open_window', lambda where, url: seen.update(window=url)), \
                mock.patch.object(proxy_bridge, 'start_local_proxy_tunnel', tunnel):
            _pid, seen['port'], _bridge = se.launch_stealth_profile('p1', 'p1', 1920, 1080, UA, proxy, url='https://start.example/', details=details, **more)
        seen['notes'] = details['notes']
        return seen

    def switch(self, seen, name):
        found = [a.split('=', 1)[-1] for a in seen['args'] if a == name or a.startswith(name + '=')]
        self.assertLessEqual(len(found), 1, name)
        return found[0] if found else None

    def test_behind_a_proxy(self):
        seen = self.launch('socks5://203.0.113.5:1080')
        self.assertEqual(self.switch(seen, '--proxy-server'), 'http://127.0.0.1:18080')
        self.assertEqual(self.switch(seen, '--ip-address-space-overrides'), '127.0.0.1:18080=public', 'pages from the bridge are pages from the internet')
        self.assertEqual(self.switch(seen, '--host-resolver-rules'), 'MAP * ^NOTFOUND , EXCLUDE localhost , EXCLUDE *.localhost , EXCLUDE 127.* , EXCLUDE ::1 , EXCLUDE [::1]')
        self.assertEqual(seen['tunnel']['private_network'], False)
        self.assertEqual(self.launch('socks5://127.0.0.1:1080', private_network=True)['tunnel']['private_network'], True)

    def test_without_a_proxy(self):
        seen = self.launch()
        self.assertEqual([self.switch(seen, n) for n in ('--no-proxy-server', '--proxy-server', '--ip-address-space-overrides', '--host-resolver-rules')], ['--no-proxy-server', None, None, None])

    def test_no_port_unless_it_is_asked_for(self):
        seen = self.launch()
        self.assertEqual((seen['line'], seen['port'], seen['where'], seen['notes']), (True, None, 'the line', []))
        self.assertFalse([a for a in seen['args'] if 'remote' in a])
        self.assertEqual(self.switch(seen, '--disable-blink-features'), 'AutomationControlled', 'the line alone would tell every page that a program drives the browser')
        port = se.cdp_client.reserve_port()
        try:
            seen = self.launch(port=port, port_reserved=True)
        finally:
            se.cdp_client.release_port(port)
        self.assertEqual((seen['line'], seen['port'], seen['where'], self.switch(seen, '--remote-debugging-port')), (False, port, port, str(port)))
        self.assertIsNone(self.switch(seen, '--disable-blink-features'))

    def test_as_administrator_it_needs_a_port_and_says_so(self):
        seen = self.launch(elevated=True)
        self.assertEqual((seen['line'], seen['where']), (False, seen['port']))
        self.assertIn(seen['port'], se.cdp_client.PORT_RANGE)
        self.assertIn('Run as administrator', ' '.join(seen['notes']))

    def test_the_first_window(self):
        seen = self.launch()
        self.assertEqual((self.switch(seen, '--silent-launch'), seen['settings']['open_window'], seen['settings']['start_url']), ('--silent-launch', True, 'https://start.example/'))
        self.assertNotIn('https://start.example/', seen['args'], 'the browser would open it before the time zone is set')
        seen = self.launch(supervisor=False)
        self.assertEqual((self.switch(seen, '--silent-launch'), seen['window']), ('--silent-launch', 'https://start.example/'), 'nobody looks after it, but it has a window')

    def test_another_engine(self):
        self.assertEqual(self.launch(engine='/elsewhere/chrome_direct')['args'][0], '/elsewhere/chrome_direct')
        self.assertEqual(self.launch()['args'][0], '/nowhere/chrome')

    def test_only_the_words_true_open_a_door(self):
        """A profile is data: from an import, or edited by hand."""
        proxy = {'enabled': True, 'type': 'SOCKS5', 'ip': '127.0.0.1', 'port': '1080', 'username': '', 'password': ''}
        for value, wanted in ((True, True), ('true', False), (1, False), (None, False), ('no', False)):
            self.assertEqual(server.launch_arguments(profile('p-1', proxy=dict(proxy, privateNetwork=value)))[0]['private_network'], wanted, value)


if __name__ == '__main__':
    unittest.main()

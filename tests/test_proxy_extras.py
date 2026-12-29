"""Proxies: logins sealed as a whole, "Encrypted only", the seller's link for a new address, labels and groups.

Run: python -m unittest tests.test_proxy_extras -v"""
import http.server
import json
import os
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import geo_lookup  # noqa: E402
import proxy_bridge as pb  # noqa: E402
import secure_store  # noqa: E402
import server  # noqa: E402
import server_harness as h  # noqa: E402
import test_bridge_upstreams as up  # noqa: E402

PX = {'id': 'px-1', 'type': 'SOCKS5', 'ip': '203.0.113.5', 'port': '1080', 'username': 'customer-4711', 'password': 'pw-secret'}


class Windows:
    """Seals like DPAPI: every time something else comes out, and only the same user can open it."""
    name = 'dpapi'

    def __init__(self, user=b'me'):
        self.user, self.calls = user, 0

    def protect(self, data):
        self.calls += 1
        return self.user + b'|' + str(self.calls).encode() + b'|' + data[::-1]

    def unprotect(self, data):
        self.calls += 1
        user, _n, rest = data.split(b'|', 2)
        if user != self.user:
            raise OSError('another user')
        return rest[::-1]


class Sealed(unittest.TestCase):
    def setUp(self):
        self.windows = Windows()
        secure_store._set_backend_for_tests(self.windows)
        self.addCleanup(secure_store._set_backend_for_tests, None)

    def test_the_whole_login_is_sealed(self):
        data = [dict(PX, rotateUrl='https://seller.example/?key=abc', label='Berlin')]
        sealed = secure_store.protect_all(data)
        self.assertEqual([secure_store.is_protected(sealed[0][k]) for k in ('username', 'password', 'rotateUrl', 'ip', 'label')], [True, True, True, False, False])
        self.assertNotIn('4711', json.dumps(sealed))
        self.assertEqual(secure_store.reveal_all(sealed), data)

    def test_a_save_that_changes_nothing_leaves_the_file_as_it_was(self):
        first = secure_store.protect_all([PX])
        calls = self.windows.calls
        self.assertEqual(secure_store.protect_all([PX]), first)
        self.assertEqual(secure_store.reveal_all(json.loads(json.dumps(first))), [PX])
        self.assertEqual(self.windows.calls, calls, 'and Windows is not asked again')
        secure_store._set_backend_for_tests(Windows())
        self.assertEqual(secure_store.reveal_all(json.loads(json.dumps(first))), [PX], 'a new start opens what the last one sealed')

    def test_what_is_kept_does_not_grow_for_ever(self):
        with mock.patch.object(secure_store, '_MOST_KEPT', 5):
            for n in range(12):
                self.assertEqual(secure_store.reveal_secret(secure_store.protect_secret(f'word {n}')), f'word {n}')
            self.assertLessEqual(len(secure_store._plain_of), 5)

    def test_a_login_from_another_windows_user(self):
        foreign = secure_store.protect_all([PX])[0]
        secure_store._set_backend_for_tests(Windows(b'somebody else'))
        px = secure_store.reveal_all([dict(foreign)])[0]
        self.assertTrue(server.has_foreign_login(px))
        self.assertEqual({k: server.without_foreign_login(px)[k] for k in ('username', 'password', 'ip')}, {'username': '', 'password': '', 'ip': '203.0.113.5'})
        self.assertFalse(server.has_foreign_login(PX))
        self.assertEqual(server.proxy_tests.test_single_proxy(px)['error'], server.FOREIGN_LOGIN)
        self.assertEqual(server.api._proxy_line(px), 'socks5://203.0.113.5:1080')
        arguments, notes = server.launch_arguments(h.profile('p-1', proxy=dict(px, enabled=True)))
        self.assertEqual((arguments['proxy_user'], arguments['proxy_pass'], arguments['proxy_str']), ('', '', 'socks5://203.0.113.5:1080'))
        self.assertIn('another Windows user', ' '.join(notes))
        with h.patched(load_profiles=lambda: [h.profile('p-1', proxy=dict(px, enabled=True))], load_proxies=lambda: [dict(px, rotateUrl=foreign['password'])], load_templates=lambda: []):
            text = json.dumps(server.api.backup_content(True))
        self.assertNotIn(secure_store.PREFIX, text)
        self.assertEqual(secure_store.protect_all([px]), [px], 'saving the list again keeps it for the one who can open it')


class EncryptedOnly(up.Base):
    def test_a_plain_proxy_gets_nothing(self):
        proxy = up.Proxy(up.http('bob:secret'))
        self.addCleanup(proxy.close)
        b = pb.ProxyBridge('HTTPS', '127.0.0.1', proxy.port, 'bob', 'secret')
        b._auto_detect_protocol()
        b.open_through('example.com', 443)[0].close()
        self.assertTrue(proxy.seen, 'without the switch it is used unencrypted, and the person is told')
        proxy.seen.clear()
        b = pb.ProxyBridge('HTTPS', '127.0.0.1', proxy.port, 'bob', 'secret', tls_only=True)
        b.running = True
        b._auto_detect_protocol()
        with self.assertRaises(pb.UpstreamError) as e:
            b.open_through('example.com', 443)
        self.assertIn('Encrypted only', str(e.exception))
        self.assertIsNone(b._connect_through_remote('example.com', 443))
        self.assertIsNone(b._connect_raw_remote())
        self.assertFalse([s for s in proxy.seen if b'Basic' in s], 'the login was never sent')
        found = geo_lookup.check_proxy('HTTPS', '127.0.0.1', proxy.port, 'bob', 'secret', timeout=3, tls_only=True)
        self.assertEqual((found['online'], found['type']), (False, 'HTTPS'))
        self.assertIn('Encrypted only', found['error'])
        self.assertFalse([s for s in proxy.seen if b'Basic' in s])

    def test_only_for_https(self):
        self.assertFalse(pb.ProxyBridge('SOCKS5', '127.0.0.1', 1, tls_only=True).tls_only)
        for px, left in (({'type': 'HTTPS', 'tlsOnly': True}, True), ({'type': 'HTTPS', 'tlsOnly': 'yes'}, None), ({'type': 'HTTP', 'tlsOnly': True}, None), ({'type': 'https', 'tlsOnly': True}, True)):
            server.api_input._only_real_https(px)
            self.assertEqual(px.get('tlsOnly'), left, px)


@unittest.skipUnless(up.shutil.which('openssl'), 'no openssl for a certificate')
class EncryptedForReal(up.Base):
    def test_a_real_one_works(self):
        folder = up.tempfile.mkdtemp(prefix='gc_tls_')
        self.addCleanup(up.shutil.rmtree, folder, True)
        key, crt = os.path.join(folder, 'k.pem'), os.path.join(folder, 'c.pem')
        up.subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', key, '-out', crt, '-days', '2', '-subj', '/CN=localhost', '-addext', 'subjectAltName=IP:127.0.0.1'], check=True, capture_output=True)
        ctx = up.ssl.SSLContext(up.ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(crt, key)
        proxy = up.Proxy(up.http('bob:secret'), wrap=lambda c: ctx.wrap_socket(c, server_side=True))
        self.addCleanup(proxy.close)
        trusting = up.ssl.create_default_context(cafile=crt)
        with mock.patch.object(pb.ssl, 'create_default_context', lambda *a, **k: trusting):
            b = pb.ProxyBridge('HTTPS', '127.0.0.1', proxy.port, 'bob', 'secret', tls_only=True)
            b.running = True
            b._auto_detect_protocol()
            sock, _early = b._connect_through_remote('example.com', 443)
            sock.close()
            found = geo_lookup.check_proxy('HTTPS', '127.0.0.1', proxy.port, 'bob', 'secret', tls_only=True)
        self.assertEqual((found['online'], found['type']), (True, 'HTTPS'))
        self.assertIn(b'Basic', proxy.seen[-1])


class Seller(http.server.BaseHTTPRequestHandler):
    """The page behind a rotation link."""
    asked = []

    def do_GET(self):
        Seller.asked.append((self.path, self.headers.get('User-Agent')))
        kind = self.path.split('?')[0]
        if kind == '/there':
            self.send_response(302)
            self.send_header('Location', '/ok?again')
            self.send_header('Content-Length', '0')
            self.end_headers()
        elif kind == '/file':
            self.send_response(302)
            self.send_header('Location', 'file:///etc/passwd')
            self.send_header('Content-Length', '0')
            self.end_headers()
        else:
            status, text = {'/ok': (200, '{"status": "ok"}'), '/html': (200, '<html><script>var x = 1;</script><h1>New IP</h1>\n<p>in 10 s</p></html>'), '/soon': (429, 'Please wait 120 seconds')}[kind]
            self.send_response(status)
            self.send_header('Content-Length', str(len(text)))
            self.end_headers()
            self.wfile.write(text.encode())

    def log_message(self, *a):
        pass


class NewAddress(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.web = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Seller)
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.web.server_close)
        cls.addClassCleanup(cls.web.shutdown)
        cls.base = f'http://127.0.0.1:{cls.web.server_address[1]}'

    def setUp(self):
        Seller.asked.clear()
        patch = mock.patch.dict(os.environ, {'no_proxy': '127.0.0.1', 'NO_PROXY': '127.0.0.1'})
        patch.start()
        self.addCleanup(patch.stop)

    def test_opening_the_link(self):
        self.assertEqual(server.proxy_tests._open_link(self.base + '/ok?key=1'), '{"status": "ok"}')
        self.assertEqual(server.proxy_tests._open_link(self.base + '/html'), 'New IP in 10 s')
        self.assertEqual(server.proxy_tests._open_link(self.base + '/there'), '{"status": "ok"}')
        self.assertEqual([p for p, _agent in Seller.asked], ['/ok?key=1', '/html', '/there', '/ok?again'])
        self.assertNotIn('Python', Seller.asked[0][1])
        for path, words in (('/soon', 'HTTP 429): Please wait 120 seconds'), ('/file', 'HTTP 302')):
            with self.assertRaises(server.api.ApiError) as e:
                server.proxy_tests._open_link(self.base + path)
            self.assertIn(words, str(e.exception))
        with self.assertRaises(server.api.ApiError) as e:
            server.proxy_tests._open_link('http://127.0.0.1:1/')
        self.assertIn('could not be opened', str(e.exception))

    def rotate(self, addresses, link='/ok', lookups=True):
        """What the dashboard gets when the proxy comes out at these addresses, one look after the other."""
        looks, now = list(addresses), [1000.0]
        look = lambda px, fresh=False: (lambda ip: {'exitIp': ip} if ip else None)(looks.pop(0) if len(looks) > 1 else looks[0])
        found = {'ip': PX['ip'], 'port': PX['port'], 'status': 'online', 'error': None, 'location': 'Berlin, Germany', 'network': 'x', 'networkKind': 'isp', 'latency': 5, 'detectedType': 'SOCKS5'}
        clock = mock.Mock(time=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))
        with h.patched(resolve_exit_geo=look, test_single_proxy=lambda px: found, _remember_test_results=lambda r: None, _health_of=lambda px, r: None, GEO_LOOKUP_ENABLED=lookups), \
                mock.patch.object(server.proxy_tests, 'time', clock):
            return server.proxy_tests.new_address(dict(PX, rotateUrl=self.base + link)), now[0] - 1000

    def test_it_waits_until_the_address_is_another_one(self):
        got, took = self.rotate(['198.51.100.1', '198.51.100.1', None, None, '198.51.100.9'])
        self.assertEqual((got['before'], got['after'], got['changed'], got['location'], got['said']), ('198.51.100.1', '198.51.100.9', True, 'Berlin, Germany', '{"status": "ok"}'))
        self.assertEqual(took, 3 * server.proxy_tests.ROTATE_PAUSE)

    def test_nothing_changes(self):
        got, took = self.rotate(['198.51.100.1'])
        self.assertEqual((got['after'], got['changed']), ('198.51.100.1', False))
        self.assertGreaterEqual(took, server.proxy_tests.ROTATE_WAIT)
        got, _took = self.rotate(['198.51.100.1', None])
        self.assertEqual((got['after'], got['changed']), ('', False), 'it has not come back')

    def test_without_lookups_nobody_can_say(self):
        got, took = self.rotate(['198.51.100.1'], lookups=False)
        self.assertEqual((got['changed'], took), (None, 0))

    def test_in_the_server(self):
        with h.Server(proxies=[PX, dict(PX, id='px-2', port='1081', rotateUrl=self.base + '/soon?key=very-secret')], env={'NO_PROXY': '127.0.0.1'}) as s:
            ask = lambda pid: s.call('POST', '/api/proxy/new-address', {'id': pid})
            self.assertEqual((ask('px-1')[0], ask('nobody')[0]), (409, 404))
            status, answer = ask('px-2')
            self.assertEqual((status, 'Please wait 120 seconds' in answer['error']), (502, True), answer)
            cookie = {'Cookie': s.raw('GET', '/?gc_token=' + h.TOKEN, token=None)[1]['set-cookie'].split(';')[0]}
            shown = s.raw('GET', '/api/proxies', token=None, headers=cookie)[2]
            self.assertNotIn(b'very-secret', shown)
            two = json.loads(shown)['proxies'][1]
            self.assertTrue(two['rotateUrl'].startswith('gckept:'))
            self.assertEqual(s.raw('POST', '/api/proxies/update', {'upsert': [dict(two, label='  Mobile \n one ', group='Phones')]}, token=None, headers=cookie)[0], 200)
            stored = s.call('GET', '/api/proxies')[1]['proxies'][1]
            self.assertEqual((stored['label'], stored['group'], stored['rotateUrl']), ('Mobile one', 'Phones', self.base + '/soon?key=very-secret'))
            for wrong in ('file:///etc/passwd', 'javascript:alert(1)', 'seller.example/x', 'http://', 'https://a b/', 'http://x:99999999/', 'https://x/' + 'y' * 2000):
                status, answer = s.call('POST', '/api/proxies/update', {'upsert': [dict(stored, rotateUrl=wrong)]})
                self.assertEqual((status, 'Nothing was saved' in answer['error']), (400, True), wrong)
            self.assertNotIn('very-secret', s.file('ghostcore.log'))

    def test_a_profile_gets_the_proxy_and_not_the_notes_about_it(self):
        p = h.profile('p-1', proxy=dict(PX, enabled=True, label='x', group='y', rotateUrl='https://z.example/', tlsOnly=True))
        server.api_input._checked_profiles([p])
        self.assertEqual({k for k in p['proxy'] if k in ('label', 'group', 'rotateUrl', 'tlsOnly')}, set())


class AddingWithNotes(unittest.TestCase):
    def test_a_restored_list_brings_them_along_and_overwrites_nothing(self):
        with h.Server(proxies=[dict(PX, label='mine')]) as s:
            found = [dict(PX, label='from the backup', group='Shops', rotateUrl='https://seller.example/r'), dict(PX, port='1081', type='HTTPS', label='new', tlsOnly=True)]
            status, answer = s.call('POST', '/api/proxies/add', {'proxies': found})
            self.assertEqual((status, answer['fresh'], answer['updated']), (200, 1, 1))
            one, two = answer['proxies']
            self.assertEqual((one['label'], one['group'], one['rotateUrl']), ('mine', 'Shops', 'https://seller.example/r'))
            self.assertEqual((two['label'], two['tlsOnly'], 'group' in two), ('new', True, False))


if __name__ == '__main__':
    unittest.main()

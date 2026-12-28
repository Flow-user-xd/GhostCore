"""The API of the real server (no browser needed): nothing is lost by a broken or outdated request, sessions, the one-time link, network mode, a second
start, the launcher file, deleting and erasing.
Run: python -m unittest tests.test_server_api -v"""
import http.server
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))
from server_harness import TOKEN, Server, profile  # noqa: E402

PROXY = {'id': 'px-1', 'type': 'SOCKS5', 'ip': '203.0.113.5', 'port': '1080', 'username': 'u', 'password': 'p'}


def _any_file_name():
    try:
        return bool(os.fsencode('\u0939'))
    except UnicodeEncodeError:
        return False


ANY_FILE_NAME = _any_file_name()               # always on Windows; not on a Linux set to an old character set


class Shared(unittest.TestCase):
    """One server for tests that only need fresh data."""
    @classmethod
    def setUpClass(cls):
        cls.s = Server([profile('p-1', 'One'), profile('p-2', 'Two')], [dict(PROXY)])

    @classmethod
    def tearDownClass(cls):
        cls.s.close()

    def setUp(self):
        self.assertEqual(self.s.call('POST', '/api/profiles/save', {'profiles': [profile('p-1', 'One'), profile('p-2', 'Two')]})[0], 200)
        self.assertEqual(self.s.call('POST', '/api/proxies/save', {'proxies': [dict(PROXY)]})[0], 200)

    def names(self):
        return [p['name'] for p in self.s.call('GET', '/api/profiles')[1]['profiles']]


class NothingIsLost(Shared):
    def test_a_broken_request_changes_nothing(self):
        json_type = {'Content-Type': 'application/json'}
        for path in ('/api/profiles/save', '/api/proxies/save', '/api/profiles/update', '/api/proxies/update', '/api/profiles/delete'):
            for body in (b'', b'{}', b'{"profiles": [{"id": "p-1"', b'[]', b'null', b'"x"', b'{"profiles": null, "proxies": null, "upsert": null}',
                         b'{"profiles": {"id": "p-1"}, "proxies": "x", "upsert": 5}', b'{"profiles": [1], "proxies": [null], "upsert": ["p-1"]}', b'\xff\xfe'):
                status, answer = self.s.call('POST', path, body, headers=json_type)
                self.assertEqual(status, 400, (path, body))
                self.assertFalse(answer['success'])
        self.assertEqual(self.names(), ['One', 'Two'])
        self.assertEqual(len(self.s.call('GET', '/api/proxies')[1]['proxies']), 1)

    def test_a_request_that_was_cut_off_is_not_used(self):
        body = json.dumps({'profiles': [profile('p-9')]}).encode()
        with socket.create_connection(('127.0.0.1', self.s.port), timeout=10) as c:
            c.sendall(f'POST /api/profiles/save HTTP/1.1\r\nHost: 127.0.0.1:{self.s.port}\r\nX-GhostCore-Token: {TOKEN}\r\nContent-Type: application/json\r\n'
                      f'Content-Length: {len(body) + 50}\r\n\r\n'.encode() + body)
            c.shutdown(socket.SHUT_WR)
            self.assertIn(b' 400 ', c.recv(200).split(b'\r\n')[0])
        self.assertEqual(self.names(), ['One', 'Two'])

    def test_an_empty_list_that_was_really_sent_is_kept(self):
        self.assertEqual(self.s.call('POST', '/api/profiles/save', {'profiles': []})[0], 200)
        self.assertEqual(self.names(), [])

    def test_changing_one_profile_leaves_the_others_as_they_are_now(self):
        """Two tabs: the first one still shows the list from before the second one added a profile."""
        self.s.call('POST', '/api/profiles/update', {'upsert': [profile('p-3', 'Three')]})
        status, answer = self.s.call('POST', '/api/profiles/update', {'upsert': [profile('p-1', 'One renamed')]})
        self.assertEqual(status, 200)
        self.assertEqual([p['name'] for p in answer['profiles']], ['Three', 'One renamed', 'Two'])
        self.assertEqual(self.names(), ['Three', 'One renamed', 'Two'])
        self.s.call('POST', '/api/profiles/update', {'upsert': [profile('p-4', 'Four')], 'position': 'end'})
        self.s.call('POST', '/api/profiles/update', {'remove': ['p-1', 'not-there']})
        self.assertEqual(self.names(), ['Three', 'Two', 'Four'])

    def test_many_changes_at_the_same_time_all_arrive(self):
        threads = [threading.Thread(target=self.s.call, args=('POST', '/api/profiles/update', {'upsert': [profile(f'x-{i}', f'X{i}')]})) for i in range(12)]
        threads += [threading.Thread(target=self.s.call, args=('POST', '/api/proxies/update', {'upsert': [dict(PROXY, id=f'px-x{i}', port=str(2000 + i))]})) for i in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(set(self.names()), {'One', 'Two'} | {f'X{i}' for i in range(12)})
        self.assertEqual(len(self.s.call('GET', '/api/proxies')[1]['proxies']), 13)

    def test_an_outdated_list_is_refused_when_the_sender_says_what_it_is_based_on(self):
        revision = self.s.call('GET', '/api/profiles')[1]['revision']
        self.assertEqual(self.s.call('GET', '/api/profiles/active')[1]['revision'], revision)
        self.s.call('POST', '/api/profiles/update', {'upsert': [profile('p-3', 'Three')]})
        self.assertNotEqual(self.s.call('GET', '/api/profiles/active')[1]['revision'], revision)
        status, answer = self.s.call('POST', '/api/profiles/save', {'profiles': [profile('p-1')], 'baseRevision': revision})
        self.assertEqual(status, 409)
        self.assertIn('changed somewhere else', answer['error'])
        self.assertEqual(len(self.names()), 3)

    def test_two_profiles_with_one_id_or_a_damaged_profile_are_refused(self):
        for bad in ([profile('p-1'), profile('p-1')], [dict(profile('p-1'), proxy='x')], [dict(profile('p-1'), resolution=[1])]):
            self.assertEqual(self.s.call('POST', '/api/profiles/save', {'profiles': bad})[0], 400)
        self.assertEqual(self.names(), ['One', 'Two'])

    def test_a_user_agent_that_hides_a_command_is_replaced(self):
        bad = dict(profile('p-1'), useragent='Mozilla/5.0 (Windows NT 10.0) Chrome/153.0.0.0" & calc.exe & "')
        stored = self.s.call('POST', '/api/profiles/update', {'upsert': [bad]})[1]['profiles'][0]['useragent']
        self.assertRegex(stored, r'^Mozilla/5\.0 \(Windows NT 10\.0; Win64; x64\) AppleWebKit/537\.36 \(KHTML, like Gecko\) Chrome/\d+\.0\.0\.0 Safari/537\.36$')

    def test_only_usable_proxies_are_stored(self):
        for bad, why in ((dict(PROXY, id='n', ip=''), 'missing'), (dict(PROXY, id='n', port='abc'), 'not valid'), (dict(PROXY, id='n', port=99999), 'not valid'),
                         (dict(PROXY, id='n', ip='a b'), 'is not a proxy address'), (dict(PROXY, id='n', ip='http://x'), 'is not a proxy address')):
            status, answer = self.s.call('POST', '/api/proxies/update', {'upsert': [bad]})
            self.assertEqual(status, 400, bad)
            self.assertIn(why, answer['error'])
        good = [dict(PROXY, id='v6', ip='[2001:db8::1]', port=1080), dict(PROXY, id='name', ip='gate.example.com')]
        status, answer = self.s.call('POST', '/api/proxies/update', {'upsert': good})
        self.assertEqual((status, [p['port'] for p in answer['proxies'][:2]]), (200, ['1080', '1080']))

    def test_unknown_api_paths_answer_404_as_json(self):
        self.assertEqual(self.s.call('POST', '/api/nothing', {})[0], 404)
        self.assertEqual(self.s.raw('GET', '/api/nothing')[0], 404)


class Deleting(unittest.TestCase):
    def setUp(self):
        self.s = Server([profile('p-1', 'One'), profile('p-2', 'Two')], [])
        self.addCleanup(self.s.close)
        self.home = os.path.join(self.s.tmp, 'GhostCoreProfiles')

    def folder(self, name, files=('Default/Cookies',)):
        for f in files:
            path = os.path.join(self.home, name, *f.split('/'))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'wb') as out:
                out.write(b'x' * 3 * 1024 * 1024)
        return os.path.join(self.home, name)

    def test_deleting_keeps_the_browser_data_unless_it_is_asked_for(self):
        one, two = self.folder('p-1_one'), self.folder('p-2_two')
        status, answer = self.s.call('POST', '/api/profiles/delete', {'ids': ['p-1']})
        self.assertEqual((status, [p['id'] for p in answer['profiles']], os.path.isdir(one)), (200, ['p-2'], True))
        status, answer = self.s.call('POST', '/api/profiles/delete', {'ids': ['p-2'], 'erase': True})
        self.assertEqual((status, answer['profiles'], answer['notErased'], os.path.isdir(two)), (200, [], [], False))

    def test_left_over_folders_are_listed_and_erased_only_when_they_belong_to_nobody(self):
        mine, old, foreign = self.folder('p-1_one'), self.folder('p-77_gone'), self.folder('my-photos', ('a.jpg',))
        found = self.s.call('GET', '/api/profiles/leftovers')[1]['folders']
        self.assertEqual([(f['folder'], f['megabytes']) for f in found], [('p-77_gone', 3.0)])
        wanted = ['p-77_gone', 'p-1_one', 'my-photos', '..', '../app', '', None]
        answer = self.s.call('POST', '/api/profiles/leftovers/erase', {'folders': wanted})[1]
        self.assertEqual((answer['erased'], len(answer['notErased'])), (['p-77_gone'], 6))
        self.assertEqual([os.path.isdir(p) for p in (mine, old, foreign, self.s.app)], [True, False, True, True])

    def test_a_folder_of_a_profile_with_a_similar_id_is_not_taken(self):
        """'p-1_x' starts with 'p-1_' as well: the file inside the folder says whose it is."""
        self.s.call('POST', '/api/profiles/save', {'profiles': [profile('p-1', 'New'), profile('p-1_x', 'Other')]})
        other = self.folder('p-1_x_other')
        with open(os.path.join(other, 'ghostcore_profile.json'), 'w') as f:
            json.dump({'id': 'p-1_x'}, f)
        status, answer = self.s.call('GET', '/api/profile/prepare-cli?id=p-1')
        self.assertEqual((status, os.path.basename(answer['userDataDir'])), (200, 'p-1_new'))
        self.assertEqual(os.path.basename(self.s.call('GET', '/api/profile/prepare-cli?id=p-1_x')[1]['userDataDir']), 'p-1_x_other')

    def test_a_deleted_or_unknown_id_is_harmless(self):
        self.assertEqual(self.s.call('POST', '/api/profiles/delete', {'ids': ['nobody'], 'erase': True})[0], 200)
        for bad in (['../x'], 'p-1', [5], []):
            self.assertEqual(self.s.call('POST', '/api/profiles/delete', {'ids': bad})[0], 400, bad)
        self.assertEqual(len(self.s.call('GET', '/api/profiles')[1]['profiles']), 2)


class Sessions(Shared):
    def cookie(self, answer):
        return answer[1]['set-cookie'].split(';')[0]

    def login_code(self):
        return self.s.call('POST', '/api/session/login-code', {})[1]['code']

    def test_the_cookie_is_not_the_token_and_runs_out(self):
        answer = self.s.raw('GET', f'/?gc_token={TOKEN}', token=False)
        header = answer[1]['set-cookie']
        self.assertNotIn(TOKEN, header)
        self.assertIn('Max-Age=604800', header)
        self.assertEqual(self.s.raw('GET', '/api/profiles', token=False, headers={'Cookie': self.cookie(answer)})[0], 200)
        self.assertEqual(self.s.raw('GET', '/api/profiles', token=False, headers={'Cookie': f'gc_session={TOKEN}'})[0], 401, 'the token itself is no session')
        name, _, value = self.cookie(answer).partition('=')
        until, rest = value.split('.', 1)
        for forged in (f'{int(until) + 9999}.{rest}', f'{int(until) - 700000}.{rest}', value[:-1] + ('0' if value[-1] != '0' else '1'), rest, '', '..'):
            self.assertEqual(self.s.raw('GET', '/api/profiles', token=False, headers={'Cookie': f'{name}={forged}'})[0], 401, forged)

    def test_a_session_that_is_used_is_renewed(self):
        import hashlib
        import hmac
        key = hmac.new(TOKEN.encode(), b'ghostcore session 1', hashlib.sha256).digest()
        def session(seconds):
            body = f'{int(time.time()) + seconds}.abc'
            return f'gc_session={body}.{hmac.new(key, body.encode(), hashlib.sha256).hexdigest()}'
        self.assertIn('set-cookie', self.s.raw('GET', '/', token=False, headers={'Cookie': session(3 * 24 * 3600)})[1])
        self.assertNotIn('set-cookie', self.s.raw('GET', '/', token=False, headers={'Cookie': session(7 * 24 * 3600 - 60)})[1])
        self.assertEqual(self.s.raw('GET', '/', token=False, headers={'Cookie': session(-5)})[0], 401)

    def test_the_link_works_once(self):
        code = self.login_code()
        status, headers, _ = self.s.raw('GET', f'/?gc_login={code}', token=False)
        self.assertEqual((status, headers['location']), (302, '/'))
        self.assertEqual(self.s.raw('GET', f'/?gc_login={code}', token=False)[0], 302, 'a browser that loads the page twice is not locked out')
        time.sleep(15.5)
        status, _h, page = self.s.raw('GET', f'/?gc_login={code}', token=False)
        self.assertEqual(status, 401)
        self.assertIn(b'used already', page)
        self.assertEqual(self.s.raw('GET', '/?gc_login=wrong', token=False)[0], 401)

    def test_codes_are_only_given_to_ghostcore_itself(self):
        cookie = self.cookie(self.s.raw('GET', f'/?gc_token={TOKEN}', token=False))
        for path in ('/api/session/login-code', '/api/system/quit'):
            self.assertEqual(self.s.raw('POST', path, {}, token=False, headers={'Cookie': cookie})[0], 403)
            self.assertEqual(self.s.raw('POST', path, {}, token=False)[0], 401)

    def test_the_lock_page_takes_the_token(self):
        form = {'Content-Type': 'application/x-www-form-urlencoded', 'Origin': f'http://127.0.0.1:{self.s.port}'}
        status, headers, _ = self.s.raw('POST', '/login', f'token={TOKEN}', token=False, headers=form)
        self.assertEqual((status, headers['location']), (302, '/'))
        self.assertIn('gc_session=', headers['set-cookie'])
        status, headers, page = self.s.raw('POST', '/login', 'token=nope', token=False, headers=form)
        self.assertEqual((status, 'set-cookie' in headers), (401, False))
        self.assertIn(b'not the text', page)
        self.assertEqual(self.s.raw('POST', '/login', f'token={TOKEN}', token=False, headers=dict(form, Origin='http://evil.example'))[0], 403)

    def test_logging_out_ends_the_session_of_this_browser(self):
        self.assertIn('Max-Age=0', self.s.raw('POST', '/api/session/logout', {})[1]['set-cookie'])

    def test_no_code_reaches_the_log(self):
        code = self.login_code()
        for path in (f'/?gc_login={code}', f'/?gc_token={TOKEN}', f'/x?gc_token={TOKEN}'):
            self.s.raw('GET', path, token=False)
            self.s.raw('GET', path, token=False, host='evil.example')
            self.s.raw('GET', path, token=False, headers={'Origin': 'http://evil.example'})
        text = self.s.file('ghostcore.log') + self.s.output()
        self.assertIn('Blocked', text)
        self.assertNotIn(code, text)
        self.assertNotIn(TOKEN, text)

    def test_other_sites_cannot_load_anything_but_may_link_here(self):
        for path in ('/favicon.ico', '/app.js', '/api/version', '/login'):
            self.assertEqual(self.s.raw('GET', path, headers={'Sec-Fetch-Site': 'cross-site', 'Sec-Fetch-Mode': 'no-cors'})[0], 403, path)
        self.assertEqual(self.s.raw('GET', '/', token=False, headers={'Sec-Fetch-Site': 'cross-site', 'Sec-Fetch-Mode': 'navigate'})[0], 401)
        self.assertEqual(self.s.raw('GET', '/', token=False, headers={'Sec-Fetch-Site': 'cross-site', 'Sec-Fetch-Mode': 'cors'})[0], 403)

    def test_headers_say_nothing_about_python_and_scripts_have_the_right_type(self):
        for path, kind in (('/app.js', 'text/javascript'), ('/index.css', 'text/css'), ('/', 'text/html')):
            _status, headers, _ = self.s.raw('GET', path)
            self.assertEqual((headers['server'], headers['content-type'].split(';')[0]), ('GhostCore', kind))

    def test_a_request_that_stops_half_way_is_ended(self):
        with socket.create_connection(('127.0.0.1', self.s.port), timeout=25) as c:
            c.sendall(b'GET / HTTP/1.1\r\nHost: 127')
            t0 = time.time()
            self.assertEqual(c.recv(100), b'')
            self.assertLess(time.time() - t0, 20)


class NetworkMode(unittest.TestCase):
    def test_on_the_network_the_address_must_still_be_this_pcs(self):
        with Server([profile('p-1')], [], env={'GHOSTCORE_ALLOW_LAN': '1', 'GHOSTCORE_ALLOWED_HOSTS': 'studio.example'}) as s:
            here = f'127.0.0.1:{s.port}'
            for host, origin, want in ((here, None, 200), (here, f'http://{here}', 200), (here, 'http://evil.example', 403), ('evil.example', None, 403),
                                       (f'evil.example:{s.port}', f'http://evil.example:{s.port}', 403), ('studio.example', 'https://studio.example', 200),
                                       (f'192.0.2.7:{s.port}', None, 403)):
                self.assertEqual(s.raw('GET', '/api/version', host=host, headers={'Origin': origin} if origin else {})[0], want, (host, origin))
            self.assertIn('UNENCRYPTED', s.file('ghostcore.log'))


class TheLog(unittest.TestCase):
    def test_only_a_ghostcore_that_runs_writes_it(self):
        """The tests and tools import the server's code as well.  What they do must not stand in the person's log (and so in a copied report)."""
        s = Server([profile('p-1')], [], start=False)
        self.addCleanup(s.close)
        r = subprocess.run([sys.executable, '-c', 'import server; server.logger.warning("from a test"); server.activity.opened("p-1"); server.activity.save()'], cwd=s.app, env=s.env, capture_output=True, text=True,
                           timeout=60, encoding='utf-8', errors='replace')
        self.assertIn('from a test', r.stdout + r.stderr)
        self.assertEqual([n for n in ('ghostcore.log', 'activity.json') if os.path.exists(os.path.join(s.app, n))], [], 'nor in the record of what was used')
        s.start()
        end = time.time() + 10
        while time.time() < end and 'Server on http://' not in s.output():          # (the port is open a moment before that line)
            time.sleep(0.1)
        self.assertIn('Server on http://', s.file('ghostcore.log'))


class SecondStart(unittest.TestCase):
    def again(self, s):
        return subprocess.run([sys.executable, 'server.py', '--no-browser'], cwd=s.app, env=s.env, capture_output=True, text=True, timeout=60, encoding='utf-8', errors='replace')

    def test_starting_twice_leaves_the_running_one_alone(self):
        with Server([profile('p-1')], [], token=None) as s:
            s.token = s.file('ghostcore.token').strip()
            r = self.again(s)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn('already running', r.stdout)
            self.assertIsNone(s.proc.poll())
            self.assertEqual(s.call('GET', '/api/profiles')[0], 200)

    def test_an_older_version_without_open_profiles_is_replaced(self):
        with Server([profile('p-1')], [], token=None) as s:
            with open(os.path.join(s.app, 'os_support.py'), 'a', encoding='utf-8') as f:
                f.write('\n# an update\n')
            out = open(os.path.join(s.tmp, 'second.txt'), 'w', encoding='utf-8')
            second = subprocess.Popen([sys.executable, 'server.py', '--no-browser'], cwd=s.app, env=s.env, stdout=out, stderr=subprocess.STDOUT)
            try:
                s.proc.wait(20)
                s.token = s.file('ghostcore.token').strip()
                for _ in range(50):
                    try:
                        status = s.call('GET', '/api/profiles')[0]
                        break
                    except OSError:
                        time.sleep(0.2)
                self.assertEqual((status, second.poll()), (200, None))
            finally:
                second.terminate()
                second.wait(10)
                out.close()

    def test_another_program_on_the_port_is_never_ended(self):
        class Other(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
            do_POST = do_GET

            def log_message(self, *a):
                pass
        with Server([profile('p-1')], [], start=False) as s:
            web = http.server.ThreadingHTTPServer(('127.0.0.1', s.port), Other)
            threading.Thread(target=web.serve_forever, daemon=True).start()
            try:
                r = self.again(s)
                self.assertIn('is used by', r.stdout)
                self.assertIn('GHOSTCORE_PORT', r.stdout)
                socket.create_connection(('127.0.0.1', s.port), timeout=2).close()
            finally:
                web.shutdown()
                web.server_close()

    def test_an_old_token_is_replaced_once(self):
        with Server([profile('p-1')], [], token=None, start=False) as s:
            path = os.path.join(s.app, 'ghostcore.token')
            with open(path, 'w') as f:
                f.write('A' * 43)
            s.start()
            first = s.file('ghostcore.token')
            self.assertTrue(first.startswith('gc2_') and 'AAAA' not in first)
            s.token = first
            self.assertEqual(s.call('GET', '/api/profiles')[0], 200)
            self.assertEqual(s.raw('GET', '/api/profiles', token='A' * 43)[0], 401)
            s.stop()
            s.start()
            self.assertEqual(s.file('ghostcore.token'), first)


class Launcher(unittest.TestCase):
    """The .bat file and the command text come from the server: real folder, cleaned values, and an honest word about what is missing."""
    @classmethod
    def setUpClass(cls):
        cls.s = Server([], [])

    @classmethod
    def tearDownClass(cls):
        cls.s.close()

    def make(self, p):
        self.assertEqual(self.s.call('POST', '/api/profiles/update', {'upsert': [p]})[0], 200)
        status, answer = self.s.call('GET', f"/api/profile/prepare-cli?id={p['id']}")
        self.assertEqual(status, 200, answer)
        with open(answer['launcherPath'], 'rb') as f:
            return answer, f.read()

    def test_a_renamed_profile_opens_its_own_folder(self):
        first, _ = self.make(profile('p-r', 'Alpha'))
        second, bat = self.make(profile('p-r', 'Beta'))
        self.assertEqual(first['userDataDir'], second['userDataDir'])
        for text in (second['cmd'], second['powershell'], bat.decode()):
            self.assertIn(first['userDataDir'], text)

    @unittest.skipUnless(ANY_FILE_NAME, 'this system cannot store such a folder name')
    def test_the_file_is_right_for_windows(self):
        _, bat = self.make(profile('p-w', 'हिन्दी & calc "x" %PATH%', startUrl='https://example.com/?a=1&b=%20c'))
        self.assertTrue(bat.startswith(b'@echo off\r\nchcp 65001 >nul\r\n'))
        self.assertEqual(bat.count(b'\n'), bat.count(b'\r\n'))
        self.assertNotIn(b'\r\r', bat)
        text = bat.decode('utf-8')
        title = text.split('\r\n')[2]
        self.assertFalse(set(title) & set('&|<>^%"'), title)
        self.assertIn('"https://example.com/?a=1&b=%%20c"', text)

    def test_the_command_has_no_way_to_smuggle_another_one(self):
        answer, bat = self.make(profile('p-x', 'x', startUrl='https://e.example/" & calc.exe & "', proxy={'enabled': True, 'type': 'http" & calc & "', 'ip': '1.2.3.4', 'port': '80', 'locale': 'en" & calc'}))
        for text in (answer['cmd'], bat.decode()):
            outside = re.sub(r'"[^"]*"', '', text.replace('chcp 65001 >nul', ''))
            self.assertNotIn('calc', outside)
            self.assertFalse(set(outside) & set('&|<>'), outside)
        self.assertNotIn('--remote-allow-origins=*', answer['cmd'] + answer['powershell'] + bat.decode())

    def test_what_does_not_work_this_way_is_said(self):
        with_login = {'enabled': True, 'type': 'SOCKS5', 'ip': '1.2.3.4', 'port': '1080', 'username': 'u', 'password': 'S3CRET-pw'}
        answer, bat = self.make(profile('p-l', 'x', with_login))
        self.assertIn('cannot log in to a SOCKS proxy', ' '.join(answer['notes']))
        self.assertIn('time zone', ' '.join(answer['notes']))
        self.assertNotIn('S3CRET-pw', json.dumps(answer) + bat.decode())
        self.assertNotIn('needs a login', ' '.join(self.make(profile('p-n', 'x'))[0]['notes']))

    @unittest.skipUnless(ANY_FILE_NAME, 'this system cannot store such a folder name')
    def test_the_download_works_for_every_name(self):
        for pid, name, plain in (('p-a', 'Shop 1', 'launch_Shop_1.bat'), ('p-h', 'हिन्दी', 'launch_profile.bat'), ('p-q', 'a"b\r\nX: y', 'launch_a_b_X_y.bat')):
            self.make(profile(pid, name))
            status, headers, body = self.s.raw('GET', f'/api/profile/download-launcher?id={pid}')
            self.assertEqual(status, 200, name)
            self.assertIn(f'filename="{plain}"', headers['content-disposition'])
            self.assertNotIn('x', headers)
            self.assertIn(b'chcp 65001', body)


class Engine(Shared):
    def test_only_version_numbers_are_accepted_for_an_install(self):
        for bad in ({'version': 'https://evil.example/x.zip'}, {'version': '158.0/../../x'}, {'version': '158.0.8127.88-1.1/../..'}, {'version': '$(calc)'}):
            status, answer = self.s.call('POST', '/api/system/install-chromium', bad)
            self.assertEqual(status, 400, bad)
            self.assertIn('not a version number', answer['error'])
        self.assertEqual(self.s.call('GET', '/api/system/chromium-status')[1]['installState']['status'], 'idle')

    def test_there_is_nothing_to_go_back_to_at_first(self):
        status, answer = self.s.call('POST', '/api/system/engine-rollback', {})
        self.assertEqual(status, 409)
        self.assertIn('no earlier engine', answer['error'])


if __name__ == '__main__':
    unittest.main()

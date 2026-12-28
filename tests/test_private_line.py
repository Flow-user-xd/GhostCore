"""The private line to the browser (cdp_pipe): DevTools without an open port.

The first part talks to a make-believe browser, a few lines of Python, so it runs everywhere, Windows included.  The second part uses a real Chromium behind the real server; nobody
can look into that browser from outside (that is the point), so the web page itself reports what it sees.
Run: python -m unittest tests.test_private_line -v"""
import http.server
import json
import os
import queue
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))
import cdp_client  # noqa: E402
import cdp_pipe  # noqa: E402
from server_harness import Server, need_browser, profile  # noqa: E402
from test_launch_and_restart import SocksProxy  # noqa: E402

# What a browser does on its side of the line: read commands, answer them, end when the other side is gone.
MAKE_BELIEVE = r'''
import json, os, sys, time
if sys.platform == 'win32':
    import msvcrt
    numbers = next(a for a in sys.argv if a.startswith('--remote-debugging-io-pipes=')).split('=')[1].split(',')
    into, out = open(msvcrt.open_osfhandle(int(numbers[0]), os.O_RDONLY), 'rb', buffering=0), open(msvcrt.open_osfhandle(int(numbers[1]), 0), 'wb', buffering=0)
else:
    into, out = open(3, 'rb', buffering=0), open(4, 'wb', buffering=0)
def say(message):
    data = memoryview(json.dumps(message).encode() + b'\0')
    while data:
        data = data[out.write(data):]
kept, closed = b'', None
while closed is None:
    piece = into.read(65536)
    if not piece:
        closed = 7                                    # (nobody is there any more)
        break
    kept += piece
    while b'\0' in kept:
        raw, kept = kept.split(b'\0', 1)
        try:
            m = json.loads(raw)
        except ValueError:
            say({'error': {'message': 'not JSON: %r' % raw[:20].decode('latin1')}})
            continue
        what, params = m['method'], m.get('params', {})
        if what == 'Browser.close':
            say({'id': m['id'], 'result': {}})
            closed = 0
        elif what == 'events':
            time.sleep(params.get('after', 0))
            for n in range(params['n']):
                say({'method': 'tick', 'params': {'n': n}})
            say({'id': m['id'], 'result': {}})
        elif what == 'die':
            os._exit(3)
        elif what == 'wrong':
            say({'id': m['id'], 'error': {'message': 'no such command'}})
        elif what != 'silence':
            say({'id': m['id'], 'result': {'echo': params, 'session': m.get('sessionId')}})
sys.exit(closed)
'''
QUIET = {'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL}


def gone(pid, seconds=10):
    deadline = time.time() + seconds
    while time.time() < deadline and cdp_client.pid_alive(pid):
        time.sleep(0.1)
    return not cdp_client.pid_alive(pid)


class TheLine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.script = os.path.join(cls.tmp.name, 'make_believe.py')
        with open(cls.script, 'w', encoding='utf-8') as f:
            f.write(MAKE_BELIEVE)

    def start(self, **more):
        proc, line = cdp_pipe.start([sys.executable, self.script], **QUIET, **more)
        self.addCleanup(lambda: (proc.poll() is None and proc.kill(), proc.wait(10)))
        return proc, line

    def test_everybody_gets_the_answers_to_their_own_questions(self):
        proc, line = self.start()
        wrong = []

        def ask(who):
            with cdp_client.CdpConnection(line, timeout=20) as c:
                for i in range(150):
                    if c.call('echo', {'who': who, 'i': i})['echo'] != {'who': who, 'i': i}:
                        wrong.append((who, i))
        threads = [threading.Thread(target=ask, args=(n,)) for n in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        self.assertEqual((wrong, [t for t in threads if t.is_alive()]), ([], []))
        with cdp_client.CdpConnection(line) as c:
            self.assertEqual(c.send_many([('echo', {'a': 1}), ('wrong', {}), ('echo', {'b': 2})]),
                             [('ok', {'echo': {'a': 1}, 'session': None}), ('err', 'no such command'), ('ok', {'echo': {'b': 2}, 'session': None})])
            self.assertEqual(c.call('echo', session='S1')['session'], 'S1')
            with self.assertRaisesRegex(cdp_client.CdpError, 'wrong: no such command'):
                c.call('wrong')
            with self.assertRaisesRegex(cdp_client.CdpError, 'Timed out'):
                c.call('silence', timeout=0.3)
            self.assertEqual(c.call('echo', {'still': 'fine'})['echo'], {'still': 'fine'})
        self.assertTrue(cdp_client.close_browser(line, proc.pid))
        self.assertEqual(proc.wait(10), 0)

    def test_large_messages_in_both_directions(self):
        proc, line = self.start()
        with cdp_client.CdpConnection(line, timeout=30) as c:
            text = 'ü"\\' * 1200000
            self.assertEqual(c.call('echo', {'text': text})['echo']['text'], text)

    def test_what_the_browser_says_by_itself_waits_for_a_listener_and_keeps_its_order(self):
        proc, line = self.start()
        with cdp_client.CdpConnection(line, timeout=20) as c:
            c.call('events', {'n': 50})
            heard = queue.Queue()
            line.listen(heard.put)
            c.call('events', {'n': 50})
        self.assertEqual([heard.get(timeout=5)['params']['n'] for _ in range(100)], [*range(50), *range(50)])
        line.listen(None)
        with cdp_client.CdpConnection(line, timeout=20) as c:
            c.call('events', {'n': 3})
        self.assertTrue(heard.empty())

    def test_a_listener_that_breaks_does_not_stop_the_others(self):
        proc, line = self.start()
        line.listen(lambda message: 1 / 0)
        with cdp_client.CdpConnection(line, timeout=20) as c:
            c.call('events', {'n': 5})
            self.assertEqual(c.call('echo', {'a': 1})['echo'], {'a': 1})

    def test_the_end_of_the_browser_is_noticed_at_once(self):
        proc, line = self.start()
        heard = queue.Queue()
        line.listen(heard.put)
        t0 = time.time()
        with cdp_client.CdpConnection(line, timeout=30) as c:
            with self.assertRaisesRegex(cdp_client.CdpError, 'closed'):
                c.call('die')
            self.assertLess(time.time() - t0, 10)
            with self.assertRaisesRegex(cdp_client.CdpError, 'closed'):
                c.call('echo')
        self.assertIsNone(heard.get(timeout=5))
        self.assertTrue(line.closed.is_set())
        self.assertFalse(cdp_client.is_there(line))
        with self.assertRaises(cdp_client.CdpError):
            cdp_client.CdpConnection(line)

    def test_a_line_that_is_not_to_be_kept_ends_the_browser_with_us_even_when_we_started_other_programs(self):
        proc, line = self.start(keep=False)
        self.assertIsNone(line.record)
        other = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], **QUIET)         # it must not have got an end of the line
        try:
            with cdp_client.CdpConnection(line) as c:
                c.call('echo')
            line.close()
            self.assertEqual(proc.wait(10), 7)
        finally:
            other.kill()
            other.wait()

    def leave_behind(self, before_the_end='', keep=True):
        """Another program starts the browser and ends; returns (process number, how to get the line back)."""
        code = f'''import sys, os, json, time; sys.path.insert(0, {ROOT!r})
import cdp_pipe, cdp_client, subprocess
proc, line = cdp_pipe.start([sys.executable, {self.script!r}], keep={keep}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
with cdp_client.CdpConnection(line) as c:
    c.call('echo')
{before_the_end}
sys.stdout.write(json.dumps([proc.pid, line.record])); sys.stdout.flush(); os._exit(0)
'''
        out = subprocess.run([sys.executable, '-c', code], stdout=subprocess.PIPE, timeout=60).stdout
        return json.loads(out)

    def test_the_browser_outlives_us_and_the_next_one_takes_the_line_over(self):
        # the last one was in the middle of a command, and the browser says something while nobody is there
        pid, record = self.leave_behind("line._out.put(json.dumps({'id': 9000, 'method': 'events', 'params': {'n': 4, 'after': 1}}).encode() + b'\\0' + b'{\"id\": 9001, \"meth')\ntime.sleep(0.3)")
        try:
            time.sleep(1.5)
            self.assertTrue(cdp_client.pid_alive(pid), 'the browser ended together with the program that started it')
            line = cdp_pipe.take_back(pid, record)
            with cdp_client.CdpConnection(line, timeout=20) as c:
                self.assertEqual(c.call('echo', {'new': 'owner'})['echo'], {'new': 'owner'})
            heard = queue.Queue()
            line.listen(heard.put)
            self.assertEqual([heard.get(timeout=5)['params']['n'] for _ in range(4)], [0, 1, 2, 3])
            self.assertIs(cdp_pipe.take_back(pid, record), line, 'two readers would take each other\'s messages')
            self.assertTrue(cdp_client.close_browser(line, pid))
        finally:
            cdp_client.kill_process_tree(pid)

    def test_a_browser_that_was_not_to_be_kept_ends_with_the_program_that_started_it(self):
        pid, record = self.leave_behind(keep=False)
        self.assertIsNone(record)
        self.assertTrue(gone(pid))

    def test_a_line_that_is_not_there_says_so(self):
        for pid, record in ((os.getpid(), {'read': 987654, 'write': 987655}), (2 ** 30, {'read': 5, 'write': 6}), (os.getpid(), {}), (os.getpid(), {'read': 'x', 'write': None})):
            with self.assertRaisesRegex(cdp_client.CdpError, 'could not be taken over'):
                cdp_pipe.take_back(pid, record)
        with tempfile.TemporaryFile() as f:                                                                # a number that belongs to something else
            number = f.fileno()
            if sys.platform == 'win32':
                import msvcrt
                number = msvcrt.get_osfhandle(number)
            with self.assertRaisesRegex(cdp_client.CdpError, 'could not be taken over'):
                cdp_pipe.take_back(os.getpid(), {'read': number, 'write': number})

    def test_a_program_that_cannot_be_started_leaves_nothing_open(self):
        for _ in range(3):
            with self.assertRaises(OSError):
                cdp_pipe.start([os.path.join(self.tmp.name, 'no such browser')])


class TheRecord(unittest.TestCase):
    """What is written down for the next GhostCore, and what the next one makes of it."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        script = os.path.join(self.folder.name, 'make_believe.py')
        with open(script, 'w', encoding='utf-8') as f:
            f.write(MAKE_BELIEVE)
        self.proc, self.line = cdp_pipe.start([sys.executable, script], **QUIET)
        self.addCleanup(lambda: (self.proc.poll() is None and self.proc.kill(), self.proc.wait(10)))
        cdp_client.write_runtime_marker(self.folder.name, self.line, self.proc.pid, extra={'settings': {'timezone': 'Asia/Tokyo'}})

    def test_it_leads_back_to_the_browser(self):
        marker = cdp_client.read_runtime_marker(self.folder.name)
        self.assertEqual((marker['pid'], marker['port'], marker['line'], marker['settings']), (self.proc.pid, None, self.line.record, {'timezone': 'Asia/Tokyo'}))
        found = cdp_client.find_running_browser(self.folder.name)
        self.assertEqual((found['where'], found['port'], found['pid'], found['lost']), (self.line, None, self.proc.pid, ''))

    def edit(self, **changes):
        marker = dict(cdp_client.read_runtime_marker(self.folder.name), **changes)
        with open(os.path.join(self.folder.name, cdp_client.RUNTIME_MARKER), 'w', encoding='utf-8') as f:
            json.dump(marker, f)

    def test_a_process_number_that_was_handed_out_again_is_not_taken_for_the_browser(self):
        self.edit(started=12345)
        self.assertIsNone(cdp_client.find_running_browser(self.folder.name))

    def test_a_window_another_ghostcore_looks_after_is_left_to_it(self):
        other = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], **QUIET)
        try:
            self.edit(owner={'pid': other.pid, 'started': cdp_client.process_started(other.pid)})
            found = cdp_client.find_running_browser(self.folder.name)
            self.assertIsNone(found['where'])
            self.assertIn('another GhostCore', found['lost'])
        finally:
            other.kill()
            other.wait()

    def test_a_window_whose_line_is_lost_is_still_known_to_be_open(self):
        cdp_pipe._open_lines.clear()
        self.edit(line={'read': 999999, 'write': 999998})
        found = cdp_client.find_running_browser(self.folder.name)
        self.assertEqual((found['where'], found['pid']), (None, self.proc.pid))
        self.assertIn('could not be taken over', found['lost'])

    def test_a_closed_browser_is_not_found(self):
        self.assertTrue(cdp_client.close_browser(self.line, self.proc.pid))
        self.assertIsNone(cdp_client.find_running_browser(self.folder.name))


PAGE = '''<!doctype html><title>shop</title><body><script>
const say = what => fetch('/say?' + new URLSearchParams({what, at: location.host + location.pathname, tz: Intl.DateTimeFormat().resolvedOptions().timeZone, driven: navigator.webdriver}));
say('loaded');
if (top === self) setInterval(async () => {
  const [verb, address] = (await (await fetch('/order')).text()).split(' ');
  if (verb === 'go') location.href = address;
  if (verb === 'frame') { const f = document.createElement('iframe'); f.src = address; document.body.append(f); }
}, 250);
</script>'''


class Shop(http.server.BaseHTTPRequestHandler):
    said, orders = [], []

    def do_GET(self):
        path, _, query = self.path.partition('?')
        body = PAGE
        if path == '/say':
            self.said.append(dict(urllib.parse.parse_qsl(query)))
            body = ''
        elif path == '/order':
            body = self.orders.pop(0) if self.orders else ''
        data = body.encode()
        self.send_response(200)
        for name, value in (('Content-Type', 'text/html'), ('Content-Length', str(len(data))), ('Cache-Control', 'no-store'), ('Connection', 'close')):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def listening_ports(pids):
    """Linux: the TCP ports these processes listen on."""
    inodes, ports = set(), set()
    for pid in pids:
        try:
            for fd in os.listdir(f'/proc/{pid}/fd'):
                m = re.match(r'socket:\[(\d+)\]', os.readlink(f'/proc/{pid}/fd/{fd}'))
                if m:
                    inodes.add(m.group(1))
        except OSError:
            continue
    for name in ('tcp', 'tcp6'):
        try:
            with open(f'/proc/net/{name}') as f:
                for row in [r.split() for r in f.read().splitlines()[1:]]:
                    if row[3] == '0A' and row[9] in inodes:
                        ports.add(int(row[1].rsplit(':', 1)[1], 16))
        except OSError:
            pass
    return ports


def processes_with(text):
    out = subprocess.run(['pgrep', '-f', text], stdout=subprocess.PIPE, text=True).stdout
    return [int(p) for p in out.split() if int(p) != os.getpid()]


class OnThePrivateLine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        need_browser()
        cls.web = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Shop)
        cls.web.handle_error = lambda *a: None                       # (the browser tries https first, which this server cannot read)
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.web.shutdown)
        cls.upstream = SocksProxy(cls.web.server_address[1])

    def setUp(self):
        Shop.said.clear()
        Shop.orders.clear()

    def server(self, **more):
        proxy = {'enabled': True, 'type': 'SOCKS5', 'ip': '127.0.0.1', 'port': str(self.upstream.port), 'username': 'shop', 'password': 'right', 'timezone': 'Asia/Tokyo', 'locale': 'ja-JP'}
        s = Server([profile('p-1', 'Shop', proxy, startUrl='http://shop.test/start', **more)], [], browser=True)
        self.addCleanup(s.close)
        return s

    def heard(self, at, seconds=15):
        deadline = time.time() + seconds
        while time.time() < deadline:
            hit = next((m for m in Shop.said if m['at'] == at), None)
            if hit:
                return hit
            time.sleep(0.1)
        return None

    def open(self, s):
        answer = s.call('POST', '/api/profiles/launch', {'id': 'p-1'})[1]
        active = s.wait_active(['p-1'])
        self.assertEqual((active['activePids'], active['errors']), ({'p-1': 'Active'}, {}), s.output()[-2500:])
        return answer

    def test_an_open_profile_has_no_port_and_its_first_page_has_everything(self):
        s = self.server()
        answer = self.open(s)
        self.assertEqual((answer['success'], answer['port'], answer['wsEndpoint'], answer['pid']), (True, None, None, 'Active'))
        page = self.heard('shop.test/start')
        self.assertEqual((page['tz'], page['driven']), ('Asia/Tokyo', 'false'), 'the very first page: time zone, not driven by a program')
        browser = processes_with(answer['userDataDir'])
        self.assertGreater(len(browser), 3)
        self.assertEqual(listening_ports(browser), set(), 'the browser listens on a port')
        self.assertFalse([p for p in range(9222, 9232) if cdp_client.browser_version_info(p, 0.3)])
        # what GhostCore itself needs works over the line
        done = s.call('POST', '/api/profiles/cookies/import', {'id': 'p-1', 'cookies': [{'name': 'a', 'value': '1', 'domain': 'shop.test', 'path': '/'}]})[1]
        self.assertEqual((done['success'], done['count']), (True, 1))
        self.assertIn('a', [c['name'] for c in s.call('GET', '/api/profiles/cookies/export?id=p-1')[1]['cookies']])
        self.assertEqual(s.call('GET', '/api/profiles/diagnostics')[1]['profiles']['p-1']['supervisor'], 'active')
        # a script that wants to connect is told how
        again = s.call('POST', '/api/profiles/launch', {'id': 'p-1', 'automation': True})[1]
        self.assertEqual((again['alreadyRunning'], again['port']), (True, None))
        self.assertIn('automation', again['hint'])
        self.assertEqual(s.call('POST', '/api/profiles/stop', {'id': 'p-1'})[1]['outcome'], 'graceful')
        self.assertEqual([c['name'] for c in s.call('GET', '/api/profiles/cookies/export?id=p-1')[1]['cookies']], ['a'], 'the closed profile, read by a browser without a window')
        port = s.call('POST', '/api/profiles/launch', {'id': 'p-1', 'automation': True})[1]['port']
        self.assertIn(port, cdp_client.PORT_RANGE)
        s.wait_active(['p-1'])
        self.assertIsNotNone(cdp_client.browser_version_info(port), 'asked for, the port is there')

    def test_the_window_stays_open_without_ghostcore_and_the_next_one_looks_after_it(self):
        s = self.server()
        browser = cdp_client.read_runtime_marker(self.open(s)['userDataDir'])['pid']
        self.assertEqual(self.heard('shop.test/start')['tz'], 'Asia/Tokyo')
        s.stop(kill=True)
        time.sleep(1.5)
        self.assertTrue(cdp_client.pid_alive(browser), 'the window was closed together with GhostCore')
        Shop.said.clear()
        s.start()
        active = s.wait_active(['p-1'])
        self.assertEqual((active['activePids'], active['notes']), ({'p-1': 'Active'}, {}), s.output()[-2500:])
        self.assertIn('taken over', s.output())
        Shop.orders.append('frame http://other.test/frame')          # a page of another website gets a process of its own, which has to be looked after too
        self.assertEqual(self.heard('other.test/frame')['tz'], 'Asia/Tokyo', s.output()[-2500:])
        Shop.orders.append('go http://shop.test/next')
        page = self.heard('shop.test/next')
        self.assertEqual((page['tz'], page['driven']), ('Asia/Tokyo', 'false'), s.output()[-2500:])
        self.assertTrue(s.call('GET', '/api/profiles/cookies/export?id=p-1')[1]['success'])
        # and once more, politely this time
        s.stop()
        Shop.said.clear()
        s.start()
        self.assertEqual(s.wait_active(['p-1'])['notes'], {}, s.output()[-2500:])
        Shop.orders.append('go http://shop.test/last')
        self.assertEqual(self.heard('shop.test/last')['tz'], 'Asia/Tokyo', s.output()[-2500:])
        self.assertEqual(s.call('POST', '/api/profiles/stop', {'id': 'p-1'})[1]['outcome'], 'graceful')

    def test_a_window_that_cannot_be_taken_over_is_shown_and_can_be_closed(self):
        s = self.server()
        folder = self.open(s)['userDataDir']
        s.stop(kill=True)
        marker = cdp_client.read_runtime_marker(folder)
        marker['line'] = {'read': 999999, 'write': 999998}
        with open(os.path.join(folder, cdp_client.RUNTIME_MARKER), 'w', encoding='utf-8') as f:
            json.dump(marker, f)
        s.start()
        active = s.wait_active(['p-1'])
        self.assertEqual(list(active['activePids']), ['p-1'])
        self.assertIn('could not be taken over', ' '.join(active['notes']['p-1']))
        self.assertIn('Stop the profile first', s.call('GET', '/api/profiles/cookies/export?id=p-1')[1]['error'])
        self.assertEqual(s.call('POST', '/api/profiles/stop', {'id': 'p-1'})[1]['outcome'], 'graceful')
        self.assertEqual(processes_with(folder), [])

    def test_a_window_closed_by_the_person_is_noticed(self):
        s = self.server()
        folder = self.open(s)['userDataDir']
        bridge = int(re.search(r'Proxy Bridge active: 127\.0\.0\.1:(\d+)', s.output()).group(1))
        socket.create_connection(('127.0.0.1', bridge), timeout=2).close()
        os.kill(cdp_client.read_runtime_marker(folder)['pid'], signal.SIGTERM)
        for _ in range(60):
            active = s.call('GET', '/api/profiles/active')[1]['activePids']
            if not active:
                break
            time.sleep(0.2)
        self.assertEqual(active, {})
        with self.assertRaises(OSError):
            socket.create_connection(('127.0.0.1', bridge), timeout=1).close()
        self.assertFalse(os.path.exists(os.path.join(folder, cdp_client.RUNTIME_MARKER)))


if __name__ == '__main__':
    unittest.main()

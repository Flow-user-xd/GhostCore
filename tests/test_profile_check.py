"""The button "Check this profile" (profile_check.py, check_rules.py, the server's part).

The last class opens real browsers: a profile without and one with a proxy have to pass, nothing may be left behind, and the profile's own folder must not be touched."""
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
import check_proxy  # noqa: E402
import check_rules  # noqa: E402
import profile_check as pc  # noqa: E402
import server_harness as harness  # noqa: E402

GPU = dict(webgl_vendor='Google Inc. (NVIDIA)', webgl_renderer='ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)')
ARGUMENTS = dict(profile_id='p1', name='One', width=1920, height=1080, useragent='', proxy_str='', cpu_cores=8, memory_gb=16, fingerprint_seed='p1', webrtc='Engine', beyond_pc=False, custom_extensions=[], **GPU)
PLACE = dict(timezone_id='', locale='', accept_language='', geolocation=None)
EXPECTED = dict(chrome_major=158, webrtc='Engine', beyond=False, proxied=False, tz='UTC', langs=['en-US', 'en'], position=None, cores=4, mem=8, vendor=GPU['webgl_vendor'], renderer=GPU['webgl_renderer'],
                webgpu_vendor='nvidia', webgpu_arch='lovelace', host={}, css_screen=(1920, 1080))


def finding(status, name, detail='', group='browser'):
    return check_rules.Finding(status, name, detail, group)


def left_behind():
    return {n for n in os.listdir(tempfile.gettempdir()) if n.startswith(pc.FOLDER)}


class TheTestPage(unittest.TestCase):
    def setUp(self):
        self.site = pc.Site()
        self.addCleanup(self.site.close)
        self.port = urllib.parse.urlsplit(self.site.address()).port

    def ask(self, method, path, body=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        try:
            c.request(method, path, body=body)
            answer = c.getresponse()
            return answer.status, dict((k.lower(), v) for k, v in answer.getheaders()), answer.read()
        finally:
            c.close()

    def test_it_serves_its_own_files_and_nothing_else(self):
        for path, ctype in (('/', 'text/html'), ('/?tz=UTC', 'text/html'), ('/probe.js', 'text/javascript'), ('/sw.js', 'text/javascript'), ('/tab.html', 'text/html')):
            status, headers, body = self.ask('GET', path)
            self.assertEqual((status, headers['content-type']), (200, ctype), path)
            self.assertTrue(body)
        self.assertIn('accept-ch', self.ask('GET', '/')[1])
        self.assertEqual(self.ask('GET', '/sw.js')[1]['service-worker-allowed'], '/')
        for path in ('/server.py', '/../server.py', '/outside.html', '/profiles.json', '/check_page/probe.js'):
            self.assertEqual(self.ask('GET', path)[0], 404, path)

    def test_a_report_counts_only_with_the_key_of_this_check(self):
        good = json.dumps({'main': {'cores': 4}})
        self.assertEqual(self.ask('POST', '/report', good)[0], 404)
        self.assertEqual(self.ask('POST', '/report?key=guess', good)[0], 404)
        self.assertEqual(self.ask('POST', '/report?key=guess', 'x' * 600000)[0], 404)          # (read to its end, or Windows takes the answer away)
        self.assertFalse(self.site.arrived.is_set())
        self.assertEqual(self.ask('POST', f'/report?key={self.site.key}', good)[0], 200)
        self.assertTrue(self.site.arrived.wait(2))
        self.assertEqual(self.site.report, {'main': {'cores': 4}})

    def test_it_says_where_it_is(self):
        self.assertEqual(self.ask('GET', '/at?key=guess&part=canvas&seen=visible')[0], 204)
        self.assertIsNone(self.site.at)
        self.ask('GET', f'/at?key={self.site.key}&part=canvas%2C+pixel+by+pixel&seen=hidden')
        self.assertEqual(self.site.at, ('canvas, pixel by pixel', 'hidden'))
        self.ask('GET', f'/at?key={self.site.key}&part={"x" * 900}&seen=visible')
        self.assertEqual(len(self.site.at[0]), 60)

    def test_the_address_carries_the_key_and_the_questions(self):
        asked = urllib.parse.parse_qs(urllib.parse.urlsplit(self.site.address(tz='Asia/Kolkata', place=1)).query)
        self.assertEqual(asked, {'key': [self.site.key], 'tz': ['Asia/Kolkata'], 'place': ['1']})


class Waiting(unittest.TestCase):
    def test_what_ends_it(self):
        ready, stop, never = threading.Event(), threading.Event(), threading.Event()
        ready.set()
        self.assertTrue(pc._wait(ready, 5, stop))
        self.assertFalse(pc._wait(never, 0.1, stop))
        self.assertFalse(pc._wait(never, 30, stop, gone=lambda: True))
        stop.set()
        with self.assertRaises(pc.Stopped):
            pc._wait(never, 30, stop)


class ACoveredWindow(unittest.TestCase):
    """Windows opens the windows of a check where it likes, often behind the dashboard.  Chromium stops drawing in a window that is completely covered, and tells its page that it is hidden."""

    def test_both_browsers_are_told_to_go_on(self):
        with mock.patch.object(pc.subprocess, 'Popen', side_effect=OSError(2, 'gone')) as start, self.assertRaises(pc.CheckError):
            pc.open_untouched(sys.executable)
        self.assertIn(pc.IN_VIEW, start.call_args.args[0])
        for proxy in ('', 'socks5://203.0.113.9:1080'):
            with mock.patch.object(pc.stealth_engine, 'launch_stealth_profile', side_effect=pc.stealth_engine.LaunchError('no')) as launch, self.assertRaises(pc.CheckError):
                pc.open_profile(dict(ARGUMENTS, proxy_str=proxy), PLACE, sys.executable)
            self.assertIn(pc.IN_VIEW, launch.call_args.kwargs['more_switches'], proxy)

    def test_the_pages_wait_for_nothing_that_only_a_visible_window_gets(self):
        for name in ('probe.js', 'tab.html', 'outside.html', 'sw.js'):
            with open(os.path.join(pc.PAGES, name), encoding='utf-8') as f:
                code = re.sub(r'^\s*//.*$', '', f.read(), flags=re.M)
            for word in ('.decode(', 'requestAnimationFrame', 'requestVideoFrameCallback', 'requestIdleCallback', 'IntersectionObserver', 'ResizeObserver', 'startViewTransition'):
                self.assertNotIn(word, code, name)

    def test_an_end_that_does_not_come_is_explained(self):
        for at, part in ((None, 'did not open the test page'), (('canvas', 'hidden'), 'minimised or covered (it stopped at "canvas")'), (('sound', 'visible'), f'within {pc.PAGE_SECONDS} seconds (it was at "sound")')):
            self.assertIn(part, pc._unfinished('The browser', mock.Mock(at=at)))

    def test_a_page_nobody_sees_comes_to_its_end(self):
        harness.need_browser()
        folder, start = tempfile.mkdtemp(prefix='gc_test_'), subprocess.Popen
        self.addCleanup(shutil.rmtree, folder, True)
        engine = os.path.join(folder, 'chrome.sh')
        with open(engine, 'w', encoding='utf-8') as f:
            f.write(f'#!/bin/sh\nexec "{harness.CHROMIUM}" --no-sandbox --headless=new --use-gl=angle --use-angle=swiftshader --enable-unsafe-swiftshader --remote-debugging-port=0 "$@"\n')
        os.chmod(engine, 0o755)
        seen = []

        def cover(data):
            """Another tab in front of the test page, as soon as that is there."""
            end = time.time() + 30
            while time.time() < end:
                try:
                    with open(os.path.join(data, 'DevToolsActivePort'), encoding='utf-8') as f:
                        port = f.readline().strip()
                    ask = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
                    if '127.0.0.1' in ask(f'http://127.0.0.1:{port}/json/list', timeout=5).read().decode():
                        return seen.append(ask(urllib.request.Request(f'http://127.0.0.1:{port}/json/new?about:blank', method='PUT'), timeout=5).status)
                except (OSError, ValueError):
                    pass
                time.sleep(0.05)

        def opened(arguments, **more):
            data = next(a for a in arguments if a.startswith('--user-data-dir=')).partition('=')[2]
            threading.Thread(target=cover, args=(data,), daemon=True).start()
            return start(arguments, **more)
        with mock.patch.object(pc.subprocess, 'Popen', opened), mock.patch.object(pc.Site, 'close', autospec=True, side_effect=pc.Site.close) as closed:
            report = pc.open_untouched(engine)
        self.assertEqual(seen, [200])
        self.assertEqual(closed.call_args.args[0].at[1], 'hidden', 'the page was visible, so this test says nothing')
        self.assertIn('coherence', report)


class ThePcsOwnBrowser(unittest.TestCase):
    """Its answers are kept for ten minutes."""

    def setUp(self):
        self.opened = []
        for p in (mock.patch.dict(pc._kept, clear=True), mock.patch.object(pc, 'open_untouched', lambda engine, stopped=None: self.opened.append(engine) or {'n': len(self.opened)}),
                  mock.patch.object(pc.host_info, 'desktop_key', lambda: self.screen)):
            p.start()
            self.addCleanup(p.stop)
        self.screen = '1920x1080 at 96'

    def test_it_is_opened_once(self):
        self.assertEqual(pc.untouched(sys.executable), ({'n': 1}, True))
        self.assertEqual(pc.untouched(sys.executable), ({'n': 1}, False))
        self.assertEqual(pc.untouched(sys.executable, again=True), ({'n': 2}, True))
        self.assertEqual(pc.untouched(sys.executable), ({'n': 2}, False))

    def test_another_engine_another_screen_and_time_make_it_open_again(self):
        pc.untouched(sys.executable)
        self.assertTrue(pc.untouched(os.__file__)[1])
        self.screen = '2560x1440 at 120'
        self.assertTrue(pc.untouched(os.__file__)[1])
        self.assertFalse(pc.untouched(os.__file__)[1])
        with mock.patch.object(pc.time, 'time', lambda now=time.time(): now + pc.KEEP_SECONDS + 1):
            self.assertTrue(pc.untouched(os.__file__)[1])


class WhatIsExpected(unittest.TestCase):
    NATIVE = {'main': {'cores': 4, 'mem': 8, 'tz': 'Asia/Calcutta'}}

    def test_a_profile_is_held_to_this_pc(self):
        e = pc.expected(ARGUMENTS, PLACE, {}, self.NATIVE)
        self.assertEqual((e['cores'], e['mem'], e['tz'], e['langs'], e['proxied']), (4, 8, 'Asia/Calcutta', ['en-US', 'en'], False))
        self.assertEqual((e['webgpu_vendor'], e['css_screen']), ('nvidia', (1920, 1080)))

    def test_unless_the_person_allowed_more(self):
        e = pc.expected(dict(ARGUMENTS, beyond_pc=True, memory_gb=64), PLACE, {}, self.NATIVE)
        self.assertEqual((e['cores'], e['mem']), (8, 32))

    def test_with_a_proxy(self):
        e = pc.expected(dict(ARGUMENTS, proxy_str='socks5://proxy.example:1'), dict(PLACE, timezone_id='Europe/Berlin', accept_language='de-DE,de;q=0.9', locale='de-DE'), {}, self.NATIVE)
        self.assertEqual((e['proxied'], e['tz'], e['langs']), (True, 'Europe/Berlin', ['de-DE', 'de']))


class TwoLooks(unittest.TestCase):
    def test_only_what_was_wrong_twice_is_wrong(self):
        first = [finding('FAIL', 'a', 'x1'), finding('FAIL', 'b', 'x2'), finding('PASS', 'c'), finding('INFO', 'd', 'm1')]
        second = [finding('FAIL', 'a', 'y1'), finding('PASS', 'b'), finding('FAIL', 'c', 'y3'), finding('INFO', 'd', 'm2')]
        got = {f.name: (f.status, f.detail) for f in pc._twice(first, second)}
        self.assertEqual(got, {'a': ('FAIL', 'y1'), 'b (not so in one of two looks)': ('INFO', 'x2'), 'c (not so in one of two looks)': ('INFO', 'y3'), 'd': ('INFO', 'm2')})

    def test_a_leak_counts_when_it_was_seen_once(self):
        for name in ('the browser has no connection that goes around the proxy', 'this PC is not asked for the address of any website', 'a call (WebRTC) shows no address of this PC', 'a website gets no contact with a program on this PC'):
            for looks in ((['FAIL'], ['PASS']), (['PASS'], ['FAIL'])):
                first, second = ([finding(s, name, 'tcp 203.0.113.7:443' if s == 'FAIL' else '', 'proxy') for s in look] for look in looks)
                self.assertEqual([(f.status, f.name, f.detail) for f in pc._twice(first, second)], [('FAIL', name, 'tcp 203.0.113.7:443')])
        # the names are those the check really uses
        used = {r['check'] for r in AroundTheProxy().rows()}
        self.assertEqual(len([n for n in used if check_rules.once_is_enough(finding('FAIL', n))]), 5)

    def run_check(self, *looks):
        """check() with browsers that are not opened; `looks`: what the comparison finds each time."""
        did, looks = [], list(looks)
        with mock.patch.multiple(pc, untouched=lambda engine, stopped, again=False: (did.append('native again' if again else 'native'), ({'main': {}}, True))[1],
                                 open_profile=lambda *a: did.append('profile') or {'webrtc': {}}, expected=lambda *a: {}), \
                mock.patch.multiple(pc.host_info, current=lambda *a, **k: {'source': 'system'}, refresh=lambda engine: did.append('host') or {}), \
                mock.patch.object(pc.check_rules, 'judge', lambda *a: looks.pop(0)):
            said = []
            found, _report = pc.check(ARGUMENTS, PLACE, 'engine', said.append)
        return [f.status for f in found], did, len(said)

    def test_a_second_look_is_taken_only_when_something_is_wrong(self):
        self.assertEqual(self.run_check([finding('PASS', 'a')]), (['PASS'], ['native', 'profile'], 2))
        self.assertEqual(self.run_check([finding('FAIL', 'a')], [finding('PASS', 'a')]), (['INFO'], ['native', 'profile', 'native again', 'host', 'profile'], 3))
        self.assertEqual(self.run_check([finding('FAIL', 'a')], [finding('FAIL', 'a')])[0], ['FAIL'])

    def test_it_can_be_stopped_between_two_browsers(self):
        stop = threading.Event()
        stop.set()
        with mock.patch.object(pc, 'untouched', lambda *a, **k: ({}, True)), mock.patch.object(pc.host_info, 'current', lambda *a, **k: {}), \
                mock.patch.object(pc, 'open_profile', lambda *a: self.fail('the profile was opened')), self.assertRaises(pc.Stopped):
            pc.check(ARGUMENTS, PLACE, 'engine', stopped=stop)


class TheJudge(unittest.TestCase):
    """What the check of a profile asks beyond the probe."""

    def judge(self, ghost, native=None, **expected):
        return check_rules.judge(dict({'main': {}}, **(native or {})), dict({'main': {}}, **ghost), dict(EXPECTED, **expected))

    def status(self, part, *args, **kw):
        return [f.status for f in self.judge(*args, **kw) if part in f.name]

    def test_every_check_belongs_to_a_group_the_person_sees(self):
        found = self.judge({'leaks': [{'check': 'x', 'ok': True}], 'starts': []})
        self.assertEqual({f.group for f in found} - set(check_rules.GROUPS), set())
        self.assertEqual([f.group for f in found if f.name == 'x'], ['proxy'])
        self.assertEqual([tuple(f[:3]) for f in found], check_rules.evaluate({'main': {}}, {'main': {}, 'leaks': [{'check': 'x', 'ok': True}], 'starts': []}, EXPECTED))

    def test_a_zone_with_two_names(self):
        self.assertEqual(self.status('time zone is', {'main': {'tz': 'Asia/Calcutta'}, 'zoneAsPrinted': 'Asia/Calcutta'}, tz='Asia/Kolkata'), ['PASS'])
        self.assertEqual(self.status('time zone is', {'main': {'tz': 'Asia/Calcutta'}}, tz='Asia/Kolkata'), ['FAIL'])
        self.assertEqual(self.status('time zone is', {'main': {'tz': 'Asia/Calcutta'}}, {'main': {'tz': 'Asia/Calcutta'}}, tz=''), ['PASS'])          # no proxy: this PC's own

    def test_dates_in_another_language_than_the_page(self):
        self.assertEqual(self.status('dates and numbers', {'main': {'locale': 'de', 'lang': 'de-DE'}}), ['PASS'])
        self.assertEqual(self.status('dates and numbers', {'main': {'locale': 'de-DE', 'lang': 'en-US'}}), ['FAIL'])

    def test_the_position(self):
        here = {'lat': 52.52, 'lng': 13.4, 'source': 'manual'}
        self.assertEqual(self.status('position', {'position': {'lat': 52.52, 'lng': 13.4, 'accuracy': 30}}, position=here), ['PASS'])
        self.assertEqual(self.status('position', {'position': {'lat': 28.6, 'lng': 77.2, 'accuracy': 30}}, position=here), ['FAIL'])
        self.assertEqual(self.status('position', {'position': {'error': 'refused'}}, position=here), ['INFO'])
        self.assertEqual(self.status('position', {'position': {'error': 'not available'}}, position={'unavailable': True}), ['PASS'])
        self.assertEqual(self.status('position', {'position': {'lat': 28.6, 'lng': 77.2, 'accuracy': 30}}, position={'unavailable': True}), ['FAIL'])
        self.assertEqual(self.status('position', {}), [])

    def test_calls_of_a_profile_with_a_proxy(self):
        rtc = lambda *kinds: {'webrtc': {'constructs': True, 'ctorNative': True, 'candidates': len(kinds), 'kinds': {k: 1 for k in kinds}}}
        for mode in ('Engine', 'Chrome'):
            self.assertEqual(self.status('shows no address of this PC', rtc(), rtc('host/ipv4-private'), webrtc=mode, proxied=True), ['PASS'])
            self.assertEqual(self.status('shows no address of this PC', rtc('host/ipv4-private'), webrtc=mode, proxied=True), ['FAIL'])
            self.assertEqual(self.status('shows no address of this PC', {'webrtc': {'constructs': False}}, webrtc=mode, proxied=True), ['FAIL'])

    def test_a_touch_screen_is_this_pcs_own(self):
        touch, mouse = ({'geom': {'mqHoverNone': t, 'mqPointerCoarse': False, 'mqAnyPointerFine': True, 'touchEvt': t}} for t in (True, False))
        self.assertEqual(self.status('mouse and touch', mouse, mouse), ['PASS'])
        self.assertEqual(self.status('mouse and touch', touch, touch), ['PASS'])
        self.assertEqual(self.status('mouse and touch', touch, mouse), ['FAIL'])
        self.assertEqual(self.status('touch screen, and websites', touch, touch), ['INFO'])

    def test_a_part_the_page_could_not_finish(self):
        """It is a text then ("ERR: no answer within 12 s"), in the profile, in the untouched browser or in both."""
        import re
        with open(os.path.join(ROOT, 'check_page', 'probe.js'), encoding='utf-8') as f:
            parts = set(re.findall(r'\bout\.(\w+)', f.read()))
        self.assertGreater(len(parts), 20)
        whole = {'audio': {'stableReads': True}, 'battery': {'present': True, 'vals': [1, True, 0, 'Infinity']}, 'gpu': {'vendor': 'nvidia'}, 'exact': {'known_page': 0}, 'windowNames': ['a']}
        for part in sorted(parts):
            for ghost, native in ((True, False), (False, True), (True, True)):
                texts = [dict({p: whole.get(p, {}) for p in parts}, **({part: 'ERR:no answer within 12 s'} if bad else {})) for bad in (native, ghost)]
                self.assertTrue(check_rules.judge(*texts, EXPECTED), part)

    def test_what_could_not_be_looked_at_is_neither_right_nor_wrong(self):
        self.assertEqual(self.status('connections', {'leaks': [{'check': 'the connections were not compared', 'ok': None, 'detail': 'no list'}]}), ['INFO'])


class AroundTheProxy(unittest.TestCase):
    """What the stand-in, the listener, the browser's log and the list of connections say together."""

    class Said:
        def __init__(self, **values):
            self.__dict__.update(values)

        def hosts(self):
            return self.names

        def strange_logins(self):
            return self.logins

    ALL = ['leak.test', 'img.leak.test', 'pixel.leak.test', 'worker.leak.test', 'ws.leak.test', '2001:db8::1', 'turn.leak.test']
    LINE = {'authEnabled': True, 'extensionReady': True, 'loginHandlerReady': True}

    def rows(self, names=ALL, results=None, logins=(), hits=0, seen=(), works=True, looked_up=(), line=LINE, no_calls=False, listens='127.0.0.1'):
        results = {'candidates': [], 'sdp': ['c=IN IP4 0.0.0.0'], 'ipv6': 'ok'} if results is None else results or None
        with mock.patch.object(check_proxy, 'names_looked_up', lambda path: list(looked_up)):
            return pc._around_the_proxy(self.Said(names=list(names), results=results, logins=list(logins)), self.Said(ip=listens, hits=hits), self.Said(works=works, seen=list(seen)), line, 'log', no_calls)

    def look(self, **what):
        return {r['check']: r['ok'] for r in self.rows(**what)}

    def wrong(self, **what):
        return [name for name, ok in self.look(**what).items() if ok is False]

    def test_a_good_one(self):
        self.assertEqual(set(self.look().values()), {True})
        self.assertGreaterEqual(len(self.look()), 10)

    def test_each_way_around_it_is_noticed(self):
        for what, part in ((dict(names=self.ALL[1:]), 'first page'), (dict(names=[n for n in self.ALL if n != 'worker.leak.test']), 'names of websites'), (dict(names=[n for n in self.ALL if ':' not in n]), 'IPv6'),
                           (dict(looked_up=['turn.leak.test']), 'this PC is not asked'), (dict(hits=2), 'program on this PC'), (dict(seen=['tcp 203.0.113.7:443']), 'goes around the proxy'),
                           (dict(results={'candidates': ['candidate:1 1 udp 1 192.168.1.5 5000 typ host'], 'sdp': []}), 'no address of this PC'), (dict(results={'rtcError': 'x'}), 'no address of this PC'),
                           (dict(names=self.ALL[:-1]), 'call server'), (dict(logins=['ghostcore']), 'never reaches the proxy'), (dict(line=dict(self.LINE, extensionReady=False)), 'log in')):
            self.assertEqual([part in w for w in self.wrong(**what)], [True], (what, self.wrong(**what)))

    def test_a_page_that_never_came_back_says_nothing_about_the_rest(self):
        self.assertEqual(self.wrong(results={}), ['the page behind the proxy ran to its end'])

    def test_what_does_not_apply_is_left_out(self):
        self.assertFalse([n for n in self.look(no_calls=True, names=self.ALL[:-1], results={'rtcError': 'gone'}) if 'call' in n])
        self.assertIsNone(self.look(works=False)['the connections of the browser were not compared'])
        self.assertIsNone(self.look(listens=None)['whether a website gets contact with programs on this PC was not checked'])
        self.assertFalse([n for n in self.look(line={'authEnabled': False}) if 'log in' in n])


class ChosenByThePerson(unittest.TestCase):
    HOST = {'source': 'browser', 'threads': 4, 'deviceMemory': 8, 'screen': [1920, 1080], 'dpr': 1.0, 'os': 'Windows 11'}
    MUMBAI = {'country': 'India', 'acceptLanguage': 'en-IN,en;q=0.9', 'locale': 'en-IN', 'lat': 19.07, 'lng': 72.87, 'exitIp': '203.0.113.5'}

    def said(self, profile, report=None, seen=None, **place):
        return ' '.join(pc.choices(profile, self.HOST, report or {}, dict(PLACE, **place), seen))

    def test_a_profile_without_a_proxy(self):
        p = harness.profile('p1')
        self.assertIn('real address of this PC', self.said(p))
        self.assertNotIn('home network', self.said(p))
        self.assertIn('home network', self.said(p, {'webrtc': {'kinds': {'host/ipv4-private': 1}}}))
        self.assertNotIn('home network', self.said(p, {'webrtc': {'kinds': {'host/mdns': 1}}}))

    def test_a_quiet_one_with_a_proxy(self):
        self.assertEqual(self.said(harness.profile('p1', proxy={'enabled': True}), seen=self.MUMBAI, accept_language='en-IN,en;q=0.9', locale='en-IN'), '')

    def test_switches(self):
        p = harness.profile('p1', proxy={'enabled': True, 'webrtc': 'Disabled', 'privateNetwork': True}, automationPort=True)
        said = self.said(p)
        for part in ('WebRTC is switched off', 'automation port is open', 'private addresses'):
            self.assertIn(part, said)

    def test_more_than_this_pc_has(self):
        p = harness.profile('p1', proxy={'enabled': True}, hardware={'cpuCores': 16, 'memoryGb': 32, 'beyondPc': True})
        said = self.said(p)
        self.assertIn('You allowed more than this PC has. Claims 16 threads, this PC has 4', said)
        self.assertIn('You allowed more than this PC has: navigator.deviceMemory says 32 GB', said)

    def test_a_typed_language_and_place_that_do_not_fit_the_proxy(self):
        p = harness.profile('p1', proxy={'enabled': True})
        said = self.said(p, seen=self.MUMBAI, accept_language='fr-FR,fr;q=0.9', locale='fr-FR', geolocation={'lat': 48.85, 'lng': 2.35, 'source': 'manual'})
        self.assertIn('unusual one for India', said)
        self.assertRegex(said, r'about 7000 km away')
        self.assertEqual(self.said(p, seen=self.MUMBAI, accept_language='en-GB', geolocation={'lat': 18.5, 'lng': 73.8, 'source': 'manual'}), '')          # (Pune)
        self.assertEqual(self.said(p, seen=None, accept_language='fr-FR'), '')


class TheSummary(unittest.TestCase):
    def test_groups_and_advice(self):
        r = pc.summary([finding('PASS', 'a'), finding('FAIL', "media device list is the untouched browser's", 'd', 'hardware'), finding('INFO', 'm', 'x', 'hardware'), finding('FAIL', 'odd', '', 'traces'), finding('INFO', 'only', '', 'calls')])
        self.assertEqual((r['ok'], r['passed'], r['failed'], [g['key'] for g in r['groups']]), (False, 1, 2, ['browser', 'hardware', 'traces']))
        hardware, traces = r['groups'][1:]
        self.assertIn('headset', hardware['bad'][0]['advice'])
        self.assertEqual(hardware['notes'], [{'text': 'm', 'detail': 'x'}])
        self.assertIn('not one of your settings', traces['bad'][0]['advice'])
        self.assertTrue(pc.summary([finding('PASS', 'a')])['ok'])
        json.dumps(r)

    def test_something_around_the_proxy_is_called_what_it_is(self):
        self.assertIn('Do not use this profile', check_rules.advice(finding('FAIL', 'the browser has no connection that goes around the proxy', '', 'proxy')))
        self.assertIn('Proxies page', check_rules.advice(finding('FAIL', 'your proxy answers and opens websites', '', 'proxy')))
        self.assertIn('Settings page', check_rules.advice(finding('FAIL', 'the kill switch is in place', '', 'proxy')))


class LeftOvers(unittest.TestCase):
    def test_only_old_folders_of_checks_are_removed(self):
        base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, base, True)
        for name, age in (('gc_check_old', 7200), ('gc_check_new', 10), ('something', 7200)):
            path = os.path.join(base, name)
            os.mkdir(path)
            os.utime(path, (time.time() - age,) * 2)
        with mock.patch.object(pc.tempfile, 'gettempdir', lambda: base):
            pc.sweep()
        self.assertEqual(sorted(os.listdir(base)), ['gc_check_new', 'something'])


class TheServersPart(unittest.TestCase):
    """The API, without a browser that could answer (the engine of these profiles is a program that ends at once)."""

    @unittest.skipIf(sys.platform == 'win32', 'needs a shell script as the engine')
    def test_one_check_at_a_time_and_it_can_be_stopped(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        engine = os.path.join(folder, 'chrome')
        with open(engine, 'w', encoding='utf-8') as f:
            f.write('#!/bin/sh\nexec sleep 30\n')
        os.chmod(engine, 0o755)
        before = left_behind()
        with harness.Server(profiles=[harness.profile('prof-1', 'Shop'), harness.profile('prof-2')], env={'GHOSTCORE_CHROMIUM_PATH': engine}) as s:
            self.assertEqual(s.call('GET', '/api/profiles/check'), (200, {'state': 'none'}))
            self.assertEqual(s.call('POST', '/api/profiles/check', {'id': 'nobody'})[0], 404)
            self.assertEqual(s.raw('POST', '/api/profiles/check', {'id': 'prof-1'}, token=False)[0], 401)
            status, answer = s.call('POST', '/api/profiles/check', {'id': 'prof-1'})
            self.assertEqual((status, answer['state'], answer['id'], answer['name']), (200, 'running', 'prof-1', 'Shop'))
            status, answer = s.call('POST', '/api/profiles/check', {'id': 'prof-2'})
            self.assertEqual(status, 409)
            self.assertIn('One check at a time', answer['error'])
            self.assertEqual(s.call('POST', '/api/system/install-chromium', {'version': '158.0.8127.88'})[0], 409)      # the engine is in use
            self.assertEqual(s.call('POST', '/api/profiles/check/stop', {})[0], 200)
            end = time.time() + 20
            while time.time() < end and s.call('GET', '/api/profiles/check')[1]['state'] == 'running':
                time.sleep(0.2)
            answer = s.call('GET', '/api/profiles/check')[1]
            self.assertEqual((answer['state'], 'claims' in answer), ('stopped', False))
            self.assertEqual(left_behind() - before, set())
            # nothing of it is in the list of open profiles
            self.assertEqual(s.call('GET', '/api/profiles/active')[1]['activePids'], {})

    def test_an_engine_that_does_not_start(self):
        with harness.Server(profiles=[harness.profile('prof-1')], env={'GHOSTCORE_CHROMIUM_PATH': os.path.join(ROOT, 'README.md')}) as s:
            self.assertEqual(s.call('POST', '/api/profiles/check', {'id': 'prof-1'})[0], 200)
            end = time.time() + 20
            while time.time() < end and s.call('GET', '/api/profiles/check')[1]['state'] == 'running':
                time.sleep(0.2)
            answer = s.call('GET', '/api/profiles/check')[1]
            self.assertEqual(answer['state'], 'failed')
            self.assertIn('could not be started', answer['error'])


class RealBrowsers(unittest.TestCase):
    """A whole check, with a Chromium that has WebGL (in software)."""

    @classmethod
    def setUpClass(cls):
        harness.need_browser()
        cls.folder = tempfile.mkdtemp(prefix='gc_test_')
        cls.addClassCleanup(shutil.rmtree, cls.folder, True)
        cls.engine = os.path.join(cls.folder, 'chrome.sh')
        with open(cls.engine, 'w', encoding='utf-8') as f:
            f.write(f'#!/bin/sh\nexec "{harness.CHROMIUM}" --no-sandbox --headless=new --use-gl=angle --use-angle=swiftshader --enable-unsafe-swiftshader "$@"\n')
        os.chmod(cls.engine, 0o755)
        cls.own = check_proxy.StandIn('http')                                # plays the person's own proxy: it must not see any test page
        cls.addClassCleanup(cls.own.close)
        own = {'enabled': True, 'type': 'HTTP', 'ip': '127.0.0.1', 'port': str(cls.own.port), 'username': 'person', 'password': 'their-secret'}
        cls.server = harness.Server(profiles=[harness.profile('prof-1', 'Shop Berlin'), harness.profile('prof-2', 'Kunde Meier', own)], env={'GHOSTCORE_CHROMIUM_PATH': cls.engine, 'GHOSTCORE_HOST_SNAPSHOT': '1'})
        cls.addClassCleanup(cls.server.close)

    def check(self, profile_id):
        status, answer = self.server.call('POST', '/api/profiles/check', {'id': profile_id})
        self.assertEqual(status, 200, answer)
        end = time.time() + 120
        while time.time() < end and answer['state'] == 'running':
            time.sleep(0.3)
            answer = self.server.call('GET', '/api/profiles/check')[1]
        self.assertEqual(answer['state'], 'done', (answer.get('error'), self.server.output()[-1500:]))
        return answer

    def wrong(self, answer):
        return [(b['text'], b['detail']) for g in answer['result']['groups'] for b in g['bad']]

    def test_a_profile_without_a_proxy_passes_and_leaves_nothing_behind(self):
        before = left_behind()
        answer = self.check('prof-1')
        self.assertEqual(self.wrong(answer), [])
        self.assertTrue(answer['result']['ok'])
        self.assertGreater(answer['result']['passed'], 120)
        self.assertEqual(left_behind() - before, set())
        profiles = os.path.join(self.server.tmp, 'GhostCoreProfiles')
        self.assertEqual([n for n in (os.listdir(profiles) if os.path.isdir(profiles) else [])], [])        # its own folder was not even made

    def test_a_profile_with_a_proxy_passes_and_its_own_proxy_sees_no_page(self):
        self.own.events.clear()
        answer = self.check('prof-2')
        self.assertEqual([t for t, _d in self.wrong(answer)], ['the time zone belongs to the place where your proxy comes out'])       # (lookups are switched off in this test)
        proxy = next(g for g in answer['result']['groups'] if g['key'] == 'proxy')
        for part in ('has no connection that goes around the proxy', 'is not asked for the address', 'no contact with a program', 'shows no address of this PC', 'your proxy answers'):
            self.assertTrue([t for t in proxy['good'] if part in t], part)
        self.assertFalse([h for h in self.own.hosts() if h.endswith('.test')])
        text = self.server.call('GET', '/api/system/report')[1]['text']
        self.assertIn('Check of [profile 2]', text)
        for secret in ('Kunde Meier', 'Shop Berlin', 'their-secret', 'person', harness.TOKEN, self.server.tmp):
            self.assertNotIn(secret, text)


if __name__ == '__main__':
    unittest.main()

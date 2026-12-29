"""The kill switch (firewall.py and what the server makes of it).  The Windows Firewall itself is played by the test: the rules are the texts Windows keeps in its registry, and
netsh is a function that changes them, or does not.  What the real one does is seen on Windows only (Settings page, "Test it now").
Run: python -m unittest tests.test_kill_switch -v      (one test needs Chromium: GHOSTCORE_TEST_CHROMIUM)"""
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))
import cdp_client  # noqa: E402
import firewall  # noqa: E402
import server  # noqa: E402
import stealth_engine  # noqa: E402
from server_harness import CHROMIUM, Server, need_browser, profile  # noqa: E402
from test_round_one import BERLIN, PARIS, OwnFiles  # noqa: E402

ENGINE = os.path.join(os.sep, 'Users', 'me', 'GhostCore', 'browser_core', 'chrome.exe')
V4, V6 = ('RA4=0.0.0.1-126.255.255.255', 'RA4=128.0.0.0-255.255.255.255'), ('RA6=::2-ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff',)


def rule(*fields, app=ENGINE, action='Block', active='TRUE', way='Out', name=None):
    """One rule the way Windows writes it down."""
    return '|'.join(['v2.33', f'Action={action}', f'Active={active}', f'Dir={way}', *fields, f'App={app}', f'Name={name or firewall.rule_name(ENGINE)}', 'Desc=x']) + '|'


class Windows:
    """The Windows Firewall as far as firewall.py can see it."""

    def __init__(self, case, *rules, says='yes'):
        self.rules, self.says, self.asked, self.numbers = list(rules), says, [], {}
        for name, value in (('WINDOWS', True), ('_stored_rules', lambda: list(self.rules)), ('_read_number', lambda path, name: self.numbers.get(path.rsplit('\\', 2)[-2:][0] + '/' + path.rsplit('\\', 1)[-1])),
                            ('_system_program', lambda name: 'C:\\Windows\\system32\\' + name), ('run_as_administrator', self.run)):
            patch = mock.patch.object(firewall, name, value)
            patch.start()
            case.addCleanup(patch.stop)

    def run(self, program, arguments):
        self.asked.append((program, arguments))
        if self.says == 'no':
            raise firewall.FirewallError('You said no to the question of Windows, so nothing was changed.', refused=True)
        if self.says == 'nothing happens':
            return 1
        name = arguments.split('name="')[1].split('"')[0]
        self.rules = [r for r in self.rules if f'|Name={name}|' not in r]
        if ' delete ' not in arguments:
            addresses = arguments.split('remoteip=')[1].split()[0].split(',')[:1 if self.says == 'only a part' else None]
            self.rules.append(rule(*(f'RA{6 if ":" in a else 4}={a}' for a in addresses), app=arguments.split('program="')[1].split('"')[0], name=name))
        return 0


class Rules(unittest.TestCase):
    def holds(self, text, engine=ENGINE):
        return firewall.is_block(firewall.parse_rule(text), engine)

    def test_what_is_a_block(self):
        for text in (rule(*V4, *V6), rule(), rule('Protocol=256', *V4, *V6), rule('Profile=Domain', 'Profile=Private', 'Profile=Public', *V4, *V6),
                     rule('RA4=0.0.0.0-255.255.255.255', 'RA6=::-ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff'),
                     rule('RA4=64.0.0.0/192.0.0.0', 'RA4=0.0.0.0/192.0.0.0', 'RA4=128.0.0.0-255.255.255.255', *V6),                      # in pieces, in any order, with a mask
                     rule(*V4, *V6, app=os.path.join(os.path.dirname(ENGINE), '.', 'chrome.exe'))):
            self.assertTrue(self.holds(text), text)

    def test_what_is_none(self):
        for why, text in (('it allows', rule(*V4, *V6, action='Allow')), ('it is switched off', rule(*V4, *V6, active='FALSE')), ('it is about incoming connections', rule(*V4, *V6, way='In')),
                          ('another program', rule(*V4, *V6, app=ENGINE.replace('chrome.exe', 'chrome_direct.exe'))), ('TCP only', rule('Protocol=6', *V4, *V6)),
                          ('some ports only', rule('RPort=80', *V4, *V6)), ('some ports only', rule('RPort2_10=80-443', *V4, *V6)), ('public networks only', rule('Profile=Public', *V4, *V6)),
                          ('one interface only', rule('IFType=Wireless', *V4, *V6)), ('one user only', rule('LUAuth=O:LSD:(A;;CC;;;S-1-5-21)', *V4, *V6)),
                          ('no IPv6', rule(*V4)), ('no IPv4', rule(*V6)), ('a hole in the addresses', rule(V4[0], 'RA4=128.0.0.1-255.255.255.255', *V6)),
                          ('only this network', rule('RA4=LocalSubnet', 'RA6=LocalSubnet')), ('nothing at all', ''), ('damaged', '|||=|=|Action|')):
            self.assertFalse(self.holds(text), why)

    def test_the_folder_may_be_written_with_a_variable(self):
        with mock.patch.dict(os.environ, {'GC_HOME': os.path.dirname(ENGINE)}):
            self.assertTrue(self.holds(rule(*V4, *V6, app='$GC_HOME/chrome.exe' if os.name != 'nt' else '%GC_HOME%\\chrome.exe')))

    def test_only_this_pc_is_left_out(self):
        for address, inside in (('127.0.0.1', False), ('127.255.255.255', False), ('::1', False), ('126.255.255.255', True), ('128.0.0.0', True), ('192.168.1.1', True), ('8.8.8.8', True),
                                ('255.255.255.255', True), ('::2', True), ('2001:db8::1', True), ('fe80::1', True), ('::ffff:127.0.0.1', True)):
            version = 6 if ':' in address else 4
            number = firewall._range(address, version)[0]
            ranges = [r for r in (firewall._range(e, version) for e in firewall.ELSEWHERE) if r]
            self.assertEqual(any(a <= number <= b for a, b in ranges), inside, address)

    def test_the_command(self):
        name = firewall.rule_name(ENGINE)
        add, change, away = firewall.rule_command(ENGINE, True, False), firewall.rule_command(ENGINE, True, True), firewall.rule_command(ENGINE, False, True)
        self.assertTrue(add.startswith(f'advfirewall firewall add rule name="{name}" dir=out action=block '), add)
        self.assertTrue(change.startswith(f'advfirewall firewall set rule name="{name}" new action=block '), change)
        self.assertEqual(away, f'advfirewall firewall delete rule name="{name}"')
        for command in (add, change):
            self.assertIn(f'program="{ENGINE}"', command)
            self.assertIn('remoteip=' + ','.join(firewall.ELSEWHERE), command)
            self.assertEqual(command.count('"') % 2, 0)
        self.assertNotEqual(firewall.rule_name(ENGINE), firewall.rule_name(ENGINE.replace('GhostCore', 'GhostCore-public')), 'two copies of GhostCore do not take away each other\'s rule')


class Switching(unittest.TestCase):
    def test_on_and_off_ask_once_each(self):
        w = Windows(self, rule(name='something else', app='C:\\x.exe'))
        self.assertFalse(firewall.blocks(ENGINE))
        firewall.switch_rule(ENGINE, True)
        self.assertTrue(firewall.blocks(ENGINE))
        firewall.switch_rule(ENGINE, True)
        self.assertEqual(len(w.asked), 1, 'it is on already: nobody is asked')
        self.assertEqual(w.asked[0][0], 'C:\\Windows\\system32\\netsh.exe')
        firewall.switch_rule(ENGINE, False)
        self.assertEqual((firewall.blocks(ENGINE), len(w.asked), len(w.rules)), (False, 2, 1), 'the rule of the other program is still there')
        firewall.switch_rule(ENGINE, False)
        self.assertEqual(len(w.asked), 2, 'it is off already')

    def test_a_rule_somebody_changed_is_put_right(self):
        w = Windows(self, rule(*V4, *V6, active='FALSE'))
        firewall.switch_rule(ENGINE, True)
        self.assertIn(' set rule ', w.asked[0][1])
        self.assertTrue(firewall.blocks(ENGINE))

    def test_the_person_says_no(self):
        Windows(self, says='no')
        with self.assertRaises(firewall.FirewallError) as e:
            firewall.switch_rule(ENGINE, True)
        self.assertTrue(e.exception.refused)

    def test_what_windows_did_is_looked_at_not_believed(self):
        Windows(self, says='nothing happens')
        with self.assertRaisesRegex(firewall.FirewallError, 'did not accept'):
            firewall.switch_rule(ENGINE, True)

    def test_a_rule_windows_wrote_differently_can_be_taken_away_again(self):
        w = Windows(self, says='only a part')
        with self.assertRaisesRegex(firewall.FirewallError, 'Turn it off again') as e:
            firewall.switch_rule(ENGINE, True)
        self.assertIn('RA4=0.0.0.1-126.255.255.255|App=', e.exception.detail, 'the log gets the rule as it is')
        self.assertEqual((firewall.blocks(ENGINE), firewall.in_the_way(ENGINE)), (False, True))
        firewall.switch_rule(ENGINE, False)
        self.assertEqual((w.rules, firewall.in_the_way(ENGINE)), ([], False))

    def test_a_rule_that_does_not_go_away(self):
        w = Windows(self, rule(*V4, *V6), says='nothing happens')
        with self.assertRaisesRegex(firewall.FirewallError, 'did not accept') as e:
            firewall.switch_rule(ENGINE, False)
        self.assertIn('delete rule', e.exception.detail)
        self.assertEqual(len(w.asked), 1)

    def test_which_rules_are_in_the_way_of_a_direct_connection(self):
        for text, blocks, in_the_way in ((rule(*V4, *V6), True, True), (rule(*V4), False, True), (rule('RA4=something new', *V6), False, True), (rule(*V4, *V6, active='FALSE'), False, False),
                                         (rule(*V4, *V6, name='made by hand'), True, True), (rule('RPort=25', name='made by hand'), False, False), (None, False, False)):
            Windows(self, *([text] if text else []))
            self.assertEqual((firewall.blocks(ENGINE), firewall.in_the_way(ENGINE)), (blocks, in_the_way), text)

    def test_folders_it_cannot_be_used_in(self):
        w = Windows(self)
        for folder in ('100% mine', 'a"b'):
            engine = os.path.join(os.sep, folder, 'chrome.exe')
            self.assertIn('folder', firewall.problem_with(engine))
            with self.assertRaises(firewall.FirewallError):
                firewall.switch_rule(engine, True)
        self.assertEqual(w.asked, [])

    def test_a_firewall_that_is_switched_off(self):
        w = Windows(self)
        self.assertEqual(firewall.switched_off_for(), [])
        w.numbers = {'FirewallPolicy/PublicProfile': 0, 'FirewallPolicy/StandardProfile': 1}
        self.assertEqual(firewall.switched_off_for(), ['public'])
        w.numbers['WindowsFirewall/PublicProfile'], w.numbers['WindowsFirewall/StandardProfile'] = 1, 0
        self.assertEqual(firewall.switched_off_for(), ['private'], 'what an organisation prescribes counts')

    def test_elsewhere_there_is_none(self):
        if sys.platform == 'win32':
            self.skipTest('this is Windows')
        self.assertIn('only on Windows', firewall.problem_with(ENGINE))
        self.assertEqual((firewall.blocks(ENGINE), firewall.switched_off_for()), (False, []))


class TheDirectCopy(unittest.TestCase):
    def test_made_once_and_again_after_an_update(self):
        with tempfile.TemporaryDirectory() as folder:
            engine = os.path.join(folder, 'chrome.exe')
            with open(engine, 'wb') as f:
                f.write(b'one')
            copy = firewall.direct_engine(engine)
            self.assertEqual((os.path.dirname(copy), os.path.basename(copy)), (folder, 'chrome_direct.exe'))
            made = os.stat(copy).st_ino, os.stat(copy).st_mtime_ns
            firewall.direct_engine(engine)
            self.assertEqual((os.stat(copy).st_ino, os.stat(copy).st_mtime_ns), made)
            before = os.stat(engine)
            with open(engine, 'wb') as f:
                f.write(b'two')                                                     # a newer engine of the same size, and of the very same date
            os.utime(engine, ns=(before.st_atime_ns, before.st_mtime_ns))
            with open(firewall.direct_engine(engine), 'rb') as f:
                self.assertEqual(f.read(), b'two')
            self.assertEqual(sorted(os.listdir(folder)), ['chrome.exe', 'chrome_direct.exe'])


class Trying(unittest.TestCase):
    def test_what_the_browser_says(self):
        line = mock.Mock(closed=threading.Event())
        for said, result in (('net::ERR_NETWORK_ACCESS_DENIED', 'refused'), ('net::ERR_CONNECTION_TIMED_OUT', 'open'), ('net::ERR_CONNECTION_REFUSED', 'open'), ('', 'open'),
                             (cdp_client.CdpError('no answer'), 'open'), ('net::ERR_INTERNET_DISCONNECTED', 'offline'), ('net::ERR_ADDRESS_UNREACHABLE', 'offline')):
            def call(method, params=None, timeout=None, session=None, said=said):
                if method != 'Page.navigate':
                    return {'targetId': 't', 'sessionId': 's'}
                if isinstance(said, Exception):
                    raise said
                return {'errorText': said}
            connection = mock.MagicMock()
            connection.__enter__.return_value.call = call
            with mock.patch.object(firewall.cdp_pipe, 'start', return_value=(mock.Mock(pid=1, poll=lambda: 0), line)), mock.patch.object(cdp_client, 'wait_for_browser'), \
                    mock.patch.object(cdp_client, 'CdpConnection', return_value=connection), mock.patch.object(cdp_client, 'close_browser'):
                self.assertEqual(firewall.try_direct(ENGINE), result, said)
                if isinstance(said, Exception):
                    line.closed.set()
                    with self.assertRaisesRegex(firewall.FirewallError, 'could not be made'):
                        firewall.try_direct(ENGINE)
                    line.closed.clear()

    def test_with_a_real_browser(self):
        need_browser()
        with tempfile.TemporaryDirectory() as folder:
            engine = os.path.join(folder, 'chrome.sh')
            with open(engine, 'w', encoding='utf-8') as f:
                f.write(f'#!/bin/sh\nexec "{CHROMIUM}" --no-sandbox --disable-gpu "$@"\n')
            os.chmod(engine, os.stat(engine).st_mode | stat.S_IXUSR)
            self.assertIn(firewall.try_direct(engine), ('open', 'offline'), 'nothing here refuses it')

    def test_a_browser_that_does_not_start(self):
        with self.assertRaisesRegex(firewall.FirewallError, 'could not be made'):
            firewall.try_direct(os.path.join(os.sep, 'nowhere', 'chrome.exe'))


class InTheServer(OwnFiles):
    """Which program a profile gets, what the person is told, and what is asked."""

    def setUp(self):
        super().setUp()
        self.engine = os.path.join(self.folder, 'browser_core', 'chrome.exe')
        os.makedirs(os.path.dirname(self.engine))
        with open(self.engine, 'wb') as f:
            f.write(b'engine')
        self.direct = os.path.join(os.path.dirname(self.engine), 'chrome_direct.exe')
        self.windows, self.result = Windows(self), 'refused'
        for target, name, value in ((server, 'CHROME_EXEC', self.engine), (server, 'get_chrome_executable', lambda: self.engine), (server.shield.setup, 'ENGINE_DIR', os.path.dirname(self.engine)),
                                    (server.shield, '_shield', {'busy': '', 'error': '', 'tested': None}), (server.firewall, 'try_direct', lambda engine: self.result), (server, 'sweep_closed_browsers', lambda: None)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def done(self):
        for _ in range(200):
            if not server.shield._shield['busy']:
                return server.shield.kill_switch()
            time.sleep(0.02)
        self.fail('it never ended')

    def switch(self, on):
        server.api.api_kill_switch_change(None, {'on': on})
        return self.done()

    def test_the_whole_way(self):
        self.assertEqual({k: server.shield.kill_switch()[k] for k in ('available', 'on', 'wanted', 'busy', 'error', 'tested')},
                         {'available': True, 'on': False, 'wanted': False, 'busy': '', 'error': '', 'tested': None})
        self.assertEqual(self.open(2, BERLIN)['engine'], self.engine)
        now = self.switch(True)
        self.assertEqual((now['on'], now['wanted'], now['tested']['result'], now['error']), (True, True, 'refused', ''))
        server.running_processes.clear()
        with_proxy, without = self.open(0, BERLIN), self.open(2, BERLIN)
        self.assertEqual((with_proxy['engine'], without['engine']), (self.engine, self.direct), 'only a profile without a proxy may go out by itself')
        self.assertEqual([kw['engine'] for kw in self.started[-2:]], [self.engine, self.direct])
        now = self.switch(False)
        self.assertEqual((now['on'], now['wanted'], now['tested']), (False, False, None))
        self.assertEqual(self.open(2, BERLIN)['engine'], self.engine)

    def test_a_no_changes_nothing(self):
        self.windows.says = 'no'
        now = self.switch(True)
        self.assertEqual((now['on'], now['wanted'], 'You said no' in now['error']), (False, False, True))
        self.windows.says = 'yes'
        self.assertEqual(self.switch(True)['error'], '')
        self.windows.says = 'no'
        now = self.switch(False)
        self.assertEqual((now['on'], now['wanted']), (True, True), 'it stays on')

    def test_a_rule_that_is_not_right_does_not_cut_off_a_profile_without_a_proxy(self):
        self.windows.says = 'only a part'
        now = self.switch(True)
        self.assertEqual((now['on'], now['there'], now['wanted'], 'Turn it off again' in now['error']), (False, True, False, True))
        self.assertEqual((self.open(0, BERLIN)['engine'], self.open(2, BERLIN)['engine']), (self.engine, self.direct))
        server.running_processes.clear()
        now = self.switch(False)
        self.assertEqual((now['on'], now['there'], now['error']), (False, False, ''))
        self.assertEqual(self.open(2, BERLIN)['engine'], self.engine)

    def test_one_question_at_a_time(self):
        answer = threading.Event()
        yes = self.windows.run
        with mock.patch.object(firewall, 'run_as_administrator', lambda *a: (answer.wait(10), yes(*a))[1]):
            self.assertEqual(server.api.api_kill_switch_change(None, {'on': True})['busy'], 'asking')
            for again in (lambda: server.api.api_kill_switch_change(None, {'on': True}), lambda: server.api.api_kill_switch_change(None, {'on': False})):
                with self.assertRaises(server.api.ApiError) as e:
                    again()
                self.assertEqual(e.exception.status, 409)
            answer.set()
            self.assertTrue(self.done()['on'])
        self.assertEqual(len(self.windows.asked), 1)

    def test_open_profiles_without_a_proxy_are_not_cut_off(self):
        self.open(2, BERLIN)
        server.running_processes['p-3']['bridge'] = None
        with self.assertRaisesRegex(server.api.ApiError, r'Close the open profiles without a proxy first \(Direct\)'):
            self.switch(True)
        self.assertEqual(self.windows.asked, [])
        server.running_processes.clear()
        self.open(0, BERLIN)
        self.assertTrue(self.switch(True)['on'], 'one with a proxy does not notice')

    def test_a_rule_that_is_gone_is_missed_before_a_profile_starts(self):
        self.switch(True)
        for spoil, says in ((lambda: self.windows.rules.clear(), 'not in the Windows Firewall any more'),
                            (lambda: self.windows.numbers.update({'FirewallPolicy/PublicProfile': 0}), 'switched off for public networks'),
                            (lambda: server.shield._shield.update(tested={'at': 1, 'result': 'open'}), 'does not apply it')):
            self.windows.numbers.clear()
            self.switch(True)
            spoil()
            started = len(self.started)
            with self.assertRaisesRegex(server.AskFirst, says) as stopped:
                self.open(0, BERLIN)
            self.assertEqual((stopped.exception.ask, len(self.started)), ('killswitch', started))
            self.assertEqual(self.open(0, BERLIN, accept=frozenset({'killswitch'}))['engine'], self.engine, 'the person said "start anyway"')
            self.open(2, BERLIN)
            server.running_processes.clear()

    def test_two_questions_one_after_the_other(self):
        """The yes to the first one is not forgotten when the second one comes up."""
        self.settings.change({'askCountryChange': True, 'killSwitch': True})
        self.open(0, BERLIN, accept=frozenset({'killswitch'}))
        server.running_processes.clear()
        with mock.patch.object(server.places, 'resolve_exit_geo', lambda proxy: PARIS), mock.patch.object(server, 'launch_errors', {}):
            accept, asked = frozenset(), []
            for _ in range(3):
                server.launch_errors.clear()
                server._launch_in_background(self.profiles[0], None, accept)
                error = server.launch_errors.get('p-1')
                if not error:
                    break
                asked.append(error['ask'])
                accept = server.accepted(error['accept'])
        self.assertEqual((asked, 'p-1' in server.running_processes), (['killswitch', 'country'], True))

    def test_what_a_yes_may_look_like(self):
        self.assertEqual([server.accepted(v) for v in (None, 'country', ['country', 'killswitch', 'country'], ['x', 7, None, {}], 'x', 7, {'country': 1})],
                         [frozenset(), {'country'}, {'country', 'killswitch'}, frozenset(), frozenset(), frozenset(), frozenset()])

    def test_only_the_engine_of_ghostcore(self):
        with mock.patch.object(server, 'get_chrome_executable', lambda: os.path.join(self.folder, 'Google', 'chrome.exe')):
            now = server.shield.kill_switch()
            self.assertEqual((now['available'], now['on']), (False, False))
            self.assertIn('own browser engine', now['why'])
            with self.assertRaises(server.api.ApiError):
                server.api.api_kill_switch_change(None, {'on': True})
        self.assertEqual(self.windows.asked, [])

    def test_requests_that_make_no_sense(self):
        for body in ({}, {'on': 'yes'}, {'on': 1}, {'on': None}):
            with self.assertRaises(server.api.ApiError) as e:
                server.api.api_kill_switch_change(None, body)
            self.assertEqual(e.exception.status, 400)
        with self.assertRaisesRegex(server.api.ApiError, 'nothing to test'):
            server.api.api_kill_switch_test(None, {})

    def test_the_copy_cannot_be_made(self):
        self.switch(True)
        with mock.patch.object(firewall, 'direct_engine', side_effect=OSError(28, 'No space left on device')):
            with self.assertRaisesRegex(stealth_engine.LaunchError, 'could not be made .No space left'):
                self.open(2, BERLIN)
            with self.assertRaisesRegex(server.api.ApiError, 'could not be made'):
                self.launcher(self.profiles[2])

    def launcher(self, p):
        with mock.patch.object(server.stealth_engine, 'PROFILES_DIR', self.folder), mock.patch.object(server, 'PROFILES_BASE_DIR', self.folder), \
                mock.patch.object(server.stealth_engine, 'prepare_profile_extension', lambda **k: self.folder):
            return server.launcher_bat.build_launcher(p)

    def test_the_file_that_starts_a_profile_without_ghostcore(self):
        for number in (0, 2):
            self.assertIn(self.engine, self.launcher(self.profiles[number])['bat'])
        self.switch(True)
        for number, noted in ((0, True), (2, False)):                                # both connect by themselves: there is no bridge
            made = self.launcher(self.profiles[number])
            self.assertEqual((made['chromePath'], any('kill switch' in n for n in made['notes'])), (self.direct, noted))
        local = dict(self.profiles[0], proxy=dict(self.profiles[0]['proxy'], ip='127.0.0.1'))
        self.assertEqual(self.launcher(local)['chromePath'], self.engine, 'a proxy on this PC can be reached with the rule')

    def test_it_is_tried_once_after_the_start(self):
        for wanted, there, tried in ((False, True, False), (True, True, True), (True, False, False)):
            self.settings.change({'killSwitch': wanted})
            self.windows.rules[:] = [rule(*V4, *V6, app=self.engine)] if there else []
            server.shield._shield.update(busy='', tested=None)
            rounds = [0]

            def tired(seconds):
                rounds[0] += 1
                if rounds[0] > 3:
                    raise SystemExit
            work = mock.Mock(side_effect=lambda what, job: job())
            with mock.patch.object(server.time, 'sleep', tired), mock.patch.object(server.shield, '_in_the_background', work), mock.patch.object(server.host_info, 'pending', lambda: False), \
                    self.assertRaises(SystemExit):
                server.housekeeping_loop()
            self.assertEqual(work.call_count, 1 if tried else 0, (wanted, there))


class Api(unittest.TestCase):
    @unittest.skipIf(sys.platform == 'win32', 'the answers of another system')
    def test_over_http(self):
        with Server([profile('p-1')], []) as s:
            now = s.call('GET', '/api/system/kill-switch')[1]
            self.assertEqual((now['available'], now['on'], now['wanted']), (False, False, False))
            self.assertIn('only on Windows', now['why'])
            self.assertEqual(s.call('POST', '/api/system/kill-switch', {'on': True})[0], 409)
            self.assertEqual(s.call('POST', '/api/system/kill-switch', {'on': 'yes'})[0], 400)
            self.assertEqual(s.call('POST', '/api/system/kill-switch/test', {})[0], 409)
            self.assertEqual(s.call('POST', '/api/settings', {'killSwitch': True})[0], 400, 'it takes the yes of a person in Windows, not a request')
            for method in ('GET', 'POST'):
                self.assertEqual(s.raw(method, '/api/system/kill-switch', None if method == 'GET' else {'on': False}, token=False)[0], 401)


if __name__ == '__main__':
    unittest.main()

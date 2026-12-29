"""Traffic counters, the warning about a new or shared address, the browser cache and the notice about a newer engine, from the server's side.
The second half starts real browsers.  Run: python -m unittest tests.test_round_one -v      (needs Chromium on Linux: GHOSTCORE_TEST_CHROMIUM)"""
import http.server
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))
import activity  # noqa: E402
import app_settings  # noqa: E402
import server  # noqa: E402
import setup_portable_chromium as setup  # noqa: E402
import stealth_engine  # noqa: E402
from server_harness import Server, need_browser, profile  # noqa: E402
from test_launch_and_restart import SocksProxy, in_new_tab  # noqa: E402

PROXY = {'enabled': True, 'type': 'SOCKS5', 'ip': '203.0.113.5', 'port': '1080', 'username': 'u', 'password': 'p'}


def place(ip, code, country, city):
    return {'exitIp': ip, 'countryCode': code, 'country': country, 'city': city, 'timezone': 'Europe/Berlin', 'locale': 'de-DE', 'acceptLanguage': 'de-DE,de;q=0.9', 'lat': 1.0, 'lng': 2.0}


BERLIN, PARIS = place('203.0.113.7', 'DE', 'Germany', 'Berlin'), place('198.51.100.9', 'FR', 'France', 'Paris')


class OwnFiles(unittest.TestCase):
    """The server's functions in this process, with counters, settings and a profile list of their own."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.activity = activity.Activity(os.path.join(self.folder, 'activity.json'))
        self.settings = app_settings.Settings(os.path.join(self.folder, 'settings.json'))
        self.profiles = [profile('p-1', 'Shop', dict(PROXY)), profile('p-2', 'Second', dict(PROXY, username='v')), profile('p-3', 'Direct')]
        self.started = []
        for target, name, value in ((server, 'activity', self.activity), (server, 'settings', self.settings), (server, 'running_processes', {}),
                                    (server, '_profile_names', lambda: {p['id']: p['name'] for p in self.profiles}), (server, 'load_profiles', lambda: self.profiles),
                                    (server.stealth_engine, 'launch_stealth_profile', self.launch), (server.cdp_client, 'write_runtime_marker', lambda *a, **k: None)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def launch(self, **kw):
        self.started.append(kw)
        kw['details']['user_data_dir'] = self.folder
        self.bridge = mock.Mock(spec=['set_meter', 'diagnostics'])
        self.bridge.diagnostics.return_value = {}
        return 4711, kw['port'], self.bridge

    def open(self, number, where, **more):
        with mock.patch.object(server.places, 'resolve_exit_geo', lambda proxy: where), mock.patch.object(server.places, 'resolve_ip_geolocation', lambda ip: {'known': False}):
            info = server.open_profile(self.profiles[number], 9000 + number, **more)
        server.running_processes[info['id']] = info
        return info


class Addresses(OwnFiles):
    def test_the_country_changes(self):
        self.assertEqual(self.open(0, BERLIN)['warnings'], [])
        info = self.open(0, PARIS)
        self.assertEqual(len(info['warnings']), 1)
        self.assertIn('Paris, France (198.51.100.9)', server.api.notes_for(info)[0])
        self.assertEqual(self.open(0, PARIS)['warnings'], [], 'said once, not at every start')
        self.settings.change({'warnExitChange': False})
        self.assertEqual(self.open(0, BERLIN)['warnings'], [])

    def test_the_start_waits_for_a_yes_when_the_person_wants_that(self):
        self.settings.change({'askCountryChange': True})
        self.open(0, BERLIN)
        with self.assertRaises(server.AskFirst) as stopped:
            self.open(0, PARIS)
        self.assertEqual((stopped.exception.ask, len(self.started)), ('country', 1), 'no browser was opened')
        self.assertIn('Berlin, Germany', str(stopped.exception))
        self.assertEqual(self.activity.last_exit('p-1')['countryCode'], 'DE', 'a start that did not happen is not remembered')
        with self.assertRaises(server.AskFirst):
            self.open(0, PARIS)
        self.assertEqual(len(self.open(0, PARIS, accept='country')['warnings']), 1)
        self.open(0, PARIS)
        self.assertEqual(len(self.started), 3)

    def test_the_question_reaches_the_dashboard(self):
        self.settings.change({'askCountryChange': True})
        self.open(0, BERLIN)
        server.running_processes.clear()
        with mock.patch.object(server.places, 'resolve_exit_geo', lambda proxy: PARIS), mock.patch.object(server.cdp_client, 'release_port'), mock.patch.object(server, 'launch_errors', {}):
            server._launch_in_background(self.profiles[0], 9000)
            self.assertEqual((server.launch_errors['p-1']['ask'], 'p-1' in server.running_processes), ('country', False))
            server._launch_in_background(self.profiles[0], 9000, 'country')
        self.assertIn('p-1', server.running_processes)

    def test_two_profiles_at_one_address_both_say_so(self):
        first = self.open(0, BERLIN)
        self.assertEqual(server.api.notes_for(first), [])
        second = self.open(1, BERLIN)
        self.assertIn('"Shop" (open now)', server.api.notes_for(second)[0])
        self.assertIn('"Second" (open now)', server.api.notes_for(first)[0])
        server.running_processes.pop('p-2')
        self.assertIn('"Second" (last start today at', server.api.notes_for(first)[0])
        self.profiles.pop(1)
        self.assertEqual(server.api.notes_for(first), [], 'a deleted profile is no other profile')

    def test_the_shared_address_can_be_switched_off(self):
        first, _second = self.open(0, BERLIN), self.open(1, BERLIN)
        self.settings.change({'warnSharedExit': False})
        self.assertEqual(server.api.notes_for(first), [])

    def test_a_profile_without_a_proxy_has_nothing_to_compare(self):
        info = self.open(2, BERLIN)
        self.assertEqual((info['exit'], info['warnings'], self.activity.all_exits()), ('', [], {}))

    def test_nobody_could_say_where_the_proxy_is(self):
        self.open(0, BERLIN)
        info = self.open(0, None)
        self.assertEqual((info['exit'], info['warnings']), ('', []))
        self.assertEqual(self.activity.last_exit('p-1')['ip'], BERLIN['exitIp'], 'the last known address stays')

    VISITOR = mock.Mock(headers={}, is_script=lambda: False)

    def test_what_the_dashboard_gets(self):
        self.open(0, BERLIN)
        self.open(0, PARIS)
        with mock.patch.object(server, 'sweep_closed_browsers'):
            answer = server.api.api_profiles_active(self.VISITOR, {})
        self.assertIn('Paris', answer['warnings']['p-1']['text'])
        self.assertIn('Paris', ' '.join(answer['notes']['p-1']))
        server.running_processes['p-1']['started_at'] -= 3600
        with mock.patch.object(server, 'sweep_closed_browsers'):
            self.assertEqual(server.api.api_profiles_active(self.VISITOR, {})['warnings'], {}, 'an old warning is not announced again to a page that is opened later')


class Counting(OwnFiles):
    def test_the_traffic_of_a_browser_belongs_to_its_profile_and_its_proxy(self):
        self.open(0, BERLIN)
        meter = self.bridge.set_meter.call_args.args[0]
        self.profiles[0]['proxy'] = {'enabled': False}               # changed while the browser is open: it still uses the old one
        meter(1000, 50)
        server.geo_lookup.on_traffic(dict(PROXY), 7, 3)
        key = activity.proxy_key(PROXY)
        self.assertEqual((self.activity.traffic('profiles', 'p-1')['total'], self.activity.traffic('proxies', key)['total']), ([1000, 50], [1007, 53]))
        pool = [dict(PROXY, id='px-1'), dict(PROXY, id='px-2', username='other')]
        with mock.patch.object(server._proxies_store, 'read', lambda default=None: pool):
            answer = server.api.api_activity(None, {})
            self.assertEqual((answer['traffic']['proxies'].keys(), answer['traffic']['proxies']['px-1']['total'], answer['traffic']['all']['month']), ({'px-1'}, [1007, 53], [1007, 53]))
            self.assertEqual(answer['exits']['p-1']['country'], 'Germany')
            with self.assertRaises(server.api.ApiError):
                server.api.api_activity_reset(None, {})
            self.assertEqual(server.api.api_activity_reset(None, {'proxies': ['px-1']})['traffic']['proxies'], {})
        self.assertEqual(self.activity.traffic('profiles', 'p-1')['total'], [1000, 50])

    def test_the_cache_is_kept_unless_the_profile_says_no(self):
        for value, kept in ((None, True), (True, True), (False, False), ('no', True)):
            p = dict(self.profiles[2], keepCache=value)
            self.assertEqual(server.launch_arguments(p)[0]['keep_cache'], kept, value)

    def test_emptying_the_cache_leaves_the_rest_alone(self):
        for name in ('Default/Cache/x', 'Default/Code Cache/js/y', 'Default/Network/Cookies', 'Default/Service Worker/CacheStorage/z', 'Default/Local Storage/l'):
            path = os.path.join(self.folder, 'data', *name.split('/'))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                f.write('x')
        stealth_engine.empty_cache(os.path.join(self.folder, 'data'))
        self.assertEqual(sorted(os.listdir(os.path.join(self.folder, 'data', 'Default'))), ['Local Storage', 'Network', 'Service Worker'])


class NewerEngine(OwnFiles):
    def news(self, installed, tags, ours=True):
        folder = setup.ENGINE_DIR if ours else self.folder
        with mock.patch.object(server, 'get_chrome_executable', lambda: os.path.join(folder, 'chrome.exe')), mock.patch.object(setup, 'fetch_all_releases', lambda force_refresh=False: [setup._release(t) for t in tags]), \
                mock.patch.object(server.stealth_engine, 'get_installed_chromium_version', lambda: (installed.split('.')[0], installed)), mock.patch.dict(server.engine_updates._engine_news):
            server.engine_updates.look_for_engine()
            return server.engine_updates.engine_news()

    def test_versions_are_compared_as_numbers(self):
        for installed, newest, newer in (('158.0.8127.88', '158.0.8127.107-1.1', True), ('158.0.8127.107', '158.0.8127.107-1.2', False), ('158.0.8127.107', '158.0.8127.88-1.1', False),
                                         ('99.0.1.1', '158.0.8127.88-1.1', True), ('159.0.1.1', '158.0.8127.107-1.1', False)):
            self.assertEqual(self.news(installed, [newest])['newer'], newer, (installed, newest))

    def test_the_highest_version_counts_not_the_latest_date(self):
        n = self.news('157.0.8103.78', ['157.0.8103.99-1.1', '158.0.8127.107-1.1', '158.0.8127.88-1.1'])
        self.assertEqual((n['newest']['version'], n['newest']['tag'], n['tested']), ('158.0.8127.107', '158.0.8127.107-1.1', True))

    def test_a_series_ghostcore_was_not_tested_with_is_named(self):
        n = self.news('158.0.8127.107', ['%d.0.1.1-1.1' % (setup.TESTED_MAJOR + 1)])
        self.assertEqual((n['newer'], n['tested'], n['testedMajor'], n['safe']), (True, False, setup.TESTED_MAJOR, None), 'the engine in use is the newest tested one')

    def test_beside_an_untested_series_the_newest_tested_one_is_offered(self):
        newest, tested = '%d.0.1.1-1.1' % (setup.TESTED_MAJOR + 1), '%d.0.9999.107-1.1' % setup.TESTED_MAJOR
        n = self.news('%d.0.9999.88' % setup.TESTED_MAJOR, [newest, tested, '%d.0.9999.99-1.1' % setup.TESTED_MAJOR])
        self.assertEqual((n['newest']['tag'], n['safe']['tag'], n['tested']), (newest, tested, False))
        self.assertIsNone(self.news('%d.0.9999.88' % setup.TESTED_MAJOR, [tested])['safe'], 'the newest one is a tested one: one button is enough')

    def test_an_installed_browser_looks_after_itself(self):
        self.assertFalse(self.news('150.0.1.1', ['158.0.8127.107-1.1'], ours=False)['newer'])

    def test_later_holds_for_this_version_and_three_days(self):
        self.settings.change({'engineLater': '158.0.8127.107', 'engineLaterUntil': int(time.time()) + 60})
        self.assertTrue(self.news('158.0.8127.88', ['158.0.8127.107-1.1'])['later'])
        self.assertFalse(self.news('158.0.8127.88', ['158.0.8127.120-1.1'])['later'], 'there is an even newer one')
        self.settings.change({'engineLaterUntil': int(time.time()) - 1})
        self.assertFalse(self.news('158.0.8127.88', ['158.0.8127.107-1.1'])['later'])

    def test_no_list_no_engine(self):
        self.assertEqual((self.news('158.0.8127.88', [])['newer'], self.news('', ['158.0.8127.107-1.1'])['newer']), (False, False))

    def test_nobody_is_asked_while_no_dashboard_is_open_or_the_switch_is_off(self):
        for seen, wanted, allowed, asked in ((0, True, True, False), (1, True, True, True), (1, False, True, False), (1, True, False, False)):
            calls, rounds = [], [0]
            self.settings.change({'engineCheck': wanted})

            def tired(seconds):
                rounds[0] += 1
                if rounds[0] > 2:
                    raise SystemExit
            with mock.patch.object(server.time, 'sleep', tired), mock.patch.object(server.engine_updates, 'look_for_engine', lambda: calls.append(1)), mock.patch.object(server.proxy_tests, 'PROXY_CHECK_SECONDS', 0), \
                    mock.patch.object(server.engine_updates, 'ENGINE_CHECK_ENABLED', allowed), mock.patch.dict(server.proxy_tests._dashboard, last_seen=time.time() if seen else 0.0), self.assertRaises(SystemExit):
                server.housekeeping_loop()
            for _ in range(20):
                if calls or not asked:
                    break
                threading.Event().wait(0.05)
            self.assertEqual(len(calls), 1 if asked else 0, (seen, wanted, allowed))


class Api(unittest.TestCase):
    def test_settings_and_counters_over_http(self):
        with Server([profile('p-1')], [dict(PROXY, id='px-1')], env={'GHOSTCORE_ENGINE_CHECK': '0'}) as s:
            status, answer = s.call('GET', '/api/settings')
            self.assertEqual((status, set(answer['settings'])), (200, set(app_settings.CHANGEABLE)))
            status, answer = s.call('POST', '/api/settings', {'askCountryChange': True})
            self.assertEqual((status, answer['settings']['askCountryChange']), (200, True))
            for bad in ({'askCountryChange': 'yes'}, {'nope': True}, {'engineLater': '1'}, {}):
                status, answer = s.call('POST', '/api/settings', bad)
                self.assertEqual((status, 'nothing was changed' in answer['error']), (400, True), bad)
            self.assertEqual(s.call('GET', '/api/activity')[1], {'traffic': {'profiles': {}, 'proxies': {}, 'all': {'month': [0, 0], 'total': [0, 0], 'since': 0}}, 'exits': {}, 'used': {}})
            self.assertEqual(s.call('POST', '/api/activity/reset', {})[0], 400)
            self.assertEqual(s.call('POST', '/api/activity/reset', {'all': True})[0], 200)
            news = s.call('GET', '/api/system/engine-news')[1]
            self.assertEqual((news['newer'], news['allowed'], news['lookedAt']), (False, False, 0))
            for path in ('/api/settings', '/api/activity', '/api/system/engine-news'):
                self.assertEqual(s.raw('GET', path, token=False)[0], 401, path)
            for name in ('activity.json', 'settings.json'):
                self.assertNotEqual(s.raw('GET', '/' + name)[0], 200, name + ' is never served')
            s.stop()
            s.start()
            self.assertTrue(s.call('GET', '/api/settings')[1]['settings']['askCountryChange'])


class Shop(http.server.BaseHTTPRequestHandler):
    """The website, and the lookup service that says where a visitor comes from."""
    where, hits = {}, []

    def do_GET(self):
        self.hits.append(self.path)
        if self.path.startswith('/where'):
            body, kind = json.dumps(self.where).encode(), 'application/json'
        elif self.path.startswith('/big'):
            body, kind = b'/*' + b'x' * 400000 + b'*/', 'text/javascript'
        else:
            body, kind = b'<!doctype html><title>shop</title><script src="/big.js"></script><script>document.title = Intl.DateTimeFormat().resolvedOptions().timeZone</script>', 'text/html'
        self.send_response(200)
        for name, value in (('Content-Type', kind), ('Content-Length', str(len(body))), ('Cache-Control', 'max-age=86400' if 'big' in self.path else 'no-store')):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class WithBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        need_browser()
        cls.web = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Shop)
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.upstream = SocksProxy(cls.web.server_address[1])

    @classmethod
    def tearDownClass(cls):
        cls.web.shutdown()

    def server(self, profiles):
        proxy = {'enabled': True, 'type': 'SOCKS5', 'ip': '127.0.0.1', 'port': str(self.upstream.port), 'username': 'shop', 'password': 'right'}
        for p in profiles:
            p['proxy'] = dict(proxy)
        s = Server(profiles, [dict(proxy, id='px-1')], browser=True, env={'GHOSTCORE_GEO_LOOKUP': '1', 'GHOSTCORE_GEO_URL': 'http://geo.test/where', 'GHOSTCORE_ENGINE_CHECK': '0'})
        self.addCleanup(s.close)
        return s

    @staticmethod
    def comes_from(ip, code, country, city, zone):
        Shop.where = {'success': True, 'ip': ip, 'country_code': code, 'country': country, 'city': city, 'timezone': {'id': zone}, 'latitude': 1.5, 'longitude': 2.5}

    def start(self, s, pid, **more):
        s.call('POST', '/api/profiles/launch', dict(id=pid, **more))
        for _ in range(200):
            a = s.call('GET', '/api/profiles/active')[1]
            if (pid in a['activePids'] or pid in a['errors']) and pid not in a['launching']:
                return a
            time.sleep(0.2)
        self.fail(s.output()[-2000:])

    def test_a_week_in_the_life_of_a_profile(self):
        """Started in Germany, traffic counted, the cache kept; then the proxy jumps to France."""
        self.comes_from('203.0.113.7', 'DE', 'Germany', 'Berlin', 'Europe/Berlin')
        s = self.server([profile('p-1', 'Shop', automationPort=True), profile('p-2', 'Second')])
        a = self.start(s, 'p-1')
        self.assertEqual((a['notes'], a['warnings']), ({}, {}), s.output()[-1500:])
        port = int(a['activePids']['p-1'].split()[1])
        before = s.call('GET', '/api/activity')[1]
        self.assertEqual(before['exits']['p-1']['ip'], '203.0.113.7')
        self.assertEqual(in_new_tab(port, 'http://shop.test/one'), 'Europe/Berlin')
        for _ in range(60):
            now = s.call('GET', '/api/activity')[1]['traffic']
            if now['profiles'].get('p-1', {'total': [0]})['total'][0] > 400000:
                break
            time.sleep(0.2)
        self.assertGreater(now['profiles']['p-1']['total'][0], 400000)
        self.assertGreaterEqual(now['proxies']['px-1']['total'][0], now['profiles']['p-1']['total'][0])
        # the second profile comes out at the same address: both rows say so
        a = self.start(s, 'p-2')
        self.assertIn('"Shop" (open now)', ' '.join(a['notes']['p-2']))
        self.assertIn('"Second" (open now)', ' '.join(a['notes']['p-1']))
        self.assertIn('same address', a['warnings']['p-2']['text'])
        for pid in ('p-1', 'p-2'):
            self.assertEqual(s.call('POST', '/api/profiles/stop', {'id': pid})[1]['outcome'], 'graceful')

        # a new day: GhostCore is started again, the proxy comes out in France, and the person wants to be asked
        s.stop()
        self.assertEqual(json.loads(s.file('activity.json'))['profiles']['p-1']['total'][0] >= now['profiles']['p-1']['total'][0], True, 'counted traffic survives the end')
        s.start()
        s.call('POST', '/api/settings', {'askCountryChange': True})
        self.comes_from('198.51.100.9', 'FR', 'France', 'Paris', 'Europe/Paris')
        a = self.start(s, 'p-1')
        self.assertEqual((a['activePids'], a['errors']['p-1']['ask']), ({}, 'country'))
        self.assertIn('Paris, France', a['errors']['p-1']['text'])
        loaded = Shop.hits.count('/big.js')
        a = self.start(s, 'p-1', accept='country')
        self.assertIn('France', a['warnings']['p-1']['text'])
        port = int(a['activePids']['p-1'].split()[1])
        self.assertEqual(in_new_tab(port, 'http://shop.test/two'), 'Europe/Paris')
        time.sleep(1.0)
        self.assertEqual(Shop.hits.count('/big.js'), loaded, 'the large file came from the kept cache, not through the paid proxy')
        s.call('POST', '/api/profiles/stop', {'id': 'p-1'})

        # without the cache it is loaded again
        stored = next(p for p in s.call('GET', '/api/profiles')[1]['profiles'] if p['id'] == 'p-1')
        s.call('POST', '/api/profiles/update', {'upsert': [dict(stored, keepCache=False)]})
        port = int(self.start(s, 'p-1')['activePids']['p-1'].split()[1])
        in_new_tab(port, 'http://shop.test/three')
        for _ in range(20):
            if Shop.hits.count('/big.js') > loaded:
                break
            time.sleep(0.2)
        self.assertEqual(Shop.hits.count('/big.js'), loaded + 1)
        s.call('POST', '/api/profiles/delete', {'ids': ['p-1'], 'erase': True})
        self.assertNotIn('p-1', s.call('GET', '/api/activity')[1]['exits'])

    def test_the_counters_go_on_after_a_restart_with_the_browser_open(self):
        self.comes_from('203.0.113.7', 'DE', 'Germany', 'Berlin', 'Europe/Berlin')
        s = self.server([profile('p-1', 'Shop', automationPort=True)])
        port = int(self.start(s, 'p-1')['activePids']['p-1'].split()[1])
        in_new_tab(port, 'http://shop.test/one')
        time.sleep(3)
        s.stop()
        s.start()
        s.wait_active(['p-1'])
        first = s.call('GET', '/api/activity')[1]['traffic']['profiles'].get('p-1', {'total': [0, 0]})['total'][0]
        in_new_tab(port, 'http://shop.test/two')
        for _ in range(60):
            now = s.call('GET', '/api/activity')[1]['traffic']['profiles'].get('p-1', {'total': [0, 0]})['total'][0]
            if now > first:
                break
            time.sleep(0.2)
        self.assertGreater(now, first)


if __name__ == '__main__':
    unittest.main()

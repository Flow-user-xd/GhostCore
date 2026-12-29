"""Whose address a proxy comes out at (a hosting company, an internet provider ...): what the lookup service says, what is kept of it, and when the person hears about it.
Run: python -m unittest tests.test_whose_address -v"""
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
import activity  # noqa: E402
import profile_check  # noqa: E402
import server  # noqa: E402
from server_harness import profile  # noqa: E402
from test_round_one import BERLIN, PARIS, PROXY, OwnFiles  # noqa: E402

ANSWER = {'success': True, 'ip': '203.0.113.7', 'country_code': 'DE', 'country': 'Germany', 'city': 'Frankfurt', 'timezone': {'id': 'Europe/Berlin'}, 'latitude': 50.11, 'longitude': 8.68}
HOSTING = {'network': 'Example Hosting GmbH', 'networkKind': 'hosting'}
HOME = {'network': 'Deutsche Telekom AG', 'networkKind': 'isp'}


def read(connection):
    return server.places._sanitize_geo(server.places._geo_from_ipwho(dict(ANSWER, connection=connection)))


class TheAnswer(unittest.TestCase):
    def test_the_kind_and_the_name(self):
        geo = read({'asn': 64500, 'org': 'Example Org', 'isp': 'Example Hosting GmbH', 'domain': 'example.com', 'type': 'hosting'})
        self.assertEqual((geo['network'], geo['networkKind']), ('Example Hosting GmbH', 'hosting'))
        self.assertEqual(read({'org': 'Example Org', 'type': 'isp'})['network'], 'Example Org')

    def test_a_kind_nobody_knows_is_no_kind(self):
        for kind in ('inactive', 'moon base', '', None, 5, ['hosting'], {'a': 1}):
            self.assertEqual(read({'isp': 'X', 'type': kind})['networkKind'], '', kind)

    def test_an_answer_without_it_or_with_nonsense(self):
        for connection in (None, [], 'x', {}, {'isp': None, 'org': None}):
            geo = read(connection)
            self.assertEqual((geo['network'], geo['networkKind'], geo['timezone']), ('', '', 'Europe/Berlin'), connection)
        self.assertNotRegex(read({'isp': '<img src=x onerror=alert(1)>"\'', 'type': 'isp'})['network'], r'[<>"\']')
        self.assertEqual(len(read({'isp': 'x' * 500})['network']), 80)

    def test_the_second_service_only_knows_the_name(self):
        geo = server.places._sanitize_geo(server.places._geo_from_ipinfo({'country': 'DE', 'city': 'Berlin', 'loc': '52.5,13.4', 'timezone': 'Europe/Berlin', 'org': 'AS3320 Deutsche Telekom AG'}))
        self.assertEqual((geo['network'], geo['networkKind']), ('Deutsche Telekom AG', ''))

    def test_in_words(self):
        self.assertEqual(activity.whose(HOSTING), 'a hosting company (Example Hosting GmbH)')
        self.assertEqual(activity.whose({'networkKind': 'isp'}), 'an internet provider')
        self.assertEqual((activity.whose({'network': 'X'}), activity.whose({}), activity.whose({'networkKind': 'moon'})), ('', '', ''))


class ATest(unittest.TestCase):
    """What "Test" on the Proxies page finds out and keeps."""

    def result(self, exit_geo, entry=None):
        with mock.patch.object(server.geo_lookup, 'check_proxy', lambda *a, **more: {'online': True, 'type': 'SOCKS5', 'latency': 90, 'notice': ''}), \
                mock.patch.object(server.places, 'resolve_exit_geo', lambda px: exit_geo), mock.patch.object(server.places, 'resolve_ip_geolocation', lambda ip: dict(entry or {'known': False})):
            return server.proxy_tests.test_single_proxy(dict(PROXY, id='px-1'))

    def test_the_exit_counts_not_the_entry(self):
        r = self.result(dict(BERLIN, **HOME), HOSTING)
        self.assertEqual((r['network'], r['networkKind'], r['placeOf']), ('Deutsche Telekom AG', 'isp', 'exit'))
        r = self.result(None, dict(HOSTING, known=True, location='x'))
        self.assertEqual((r['network'], r['networkKind'], r['placeOf']), ('', '', 'entry'), "the door of a home proxy stands in a hosting company's building")

    def test_it_is_kept_with_the_proxy(self):
        saved = [dict(PROXY, id='px-1', location='old')]
        written = []
        with mock.patch.object(server, 'load_proxies', lambda: [dict(p) for p in saved]), mock.patch.object(server, 'save_proxies', written.append):
            server.proxy_tests._remember_test_results([self.result(dict(BERLIN, **HOSTING))])
            self.assertEqual((written[0][0]['network'], written[0][0]['networkKind'], written[0][0]['exitIp']), ('Example Hosting GmbH', 'hosting', BERLIN['exitIp']))
            saved[0] = written[0][0]
            server.proxy_tests._remember_test_results([self.result(None)])
        self.assertEqual(len(written), 1, 'a lookup that failed changes nothing')


class AStart(OwnFiles):
    def test_from_a_home_connection_to_a_hosting_company(self):
        self.assertEqual(self.open(0, dict(BERLIN, **HOME))['warnings'], [])
        info = self.open(0, dict(BERLIN, exitIp='203.0.113.99', **HOSTING))
        self.assertEqual(len(info['warnings']), 1)
        for part in ('a hosting company (Example Hosting GmbH)', 'an internet provider (Deutsche Telekom AG)', 'today at'):
            self.assertIn(part, info['warnings'][0])
        seen = self.activity.all_exits()['p-1']
        self.assertEqual((seen['network'], seen['networkKind']), ('Example Hosting GmbH', 'hosting'))

    def test_the_other_way_round_nobody_minds(self):
        self.open(0, dict(BERLIN, **HOSTING))
        self.profiles[0]['proxy']['ip'] = '203.0.113.6'
        self.assertEqual(self.open(0, dict(BERLIN, exitIp='203.0.113.99', **HOME))['warnings'], [])

    def test_another_country_is_the_bigger_news(self):
        self.open(0, dict(BERLIN, **HOME))
        warnings = self.open(0, dict(PARIS, **HOSTING))['warnings']
        self.assertEqual(len(warnings), 1)
        self.assertIn('Paris, France', warnings[0])

    def test_a_proxy_that_does_that_all_the_time_is_mentioned_once(self):
        said = []
        for n, net in enumerate((HOME, HOSTING, HOME, HOSTING, HOME, HOSTING)):
            said.append(sum('hosting company (' in w for w in self.open(0, dict(BERLIN, exitIp=f'203.0.113.{n + 10}', **net))['warnings']))
        self.assertEqual(said, [0, 1, 0, 0, 0, 0])

    def test_a_record_from_before_and_one_changed_by_hand(self):
        path = os.path.join(self.folder, 'activity.json')
        with open(path, 'w', encoding='utf-8') as f:
            json.dump({'version': 1, 'since': 1, 'exits': {'p-1': {'ip': '203.0.113.7', 'countryCode': 'DE'}, 'p-2': {'ip': '203.0.113.8', 'networkKind': ['hosting'], 'network': {'a': 1}, 'turns': 'x'}}}, f)
        activity.store._REGISTRY.pop(os.path.abspath(path), None)
        fresh = activity.Activity(path)
        self.assertEqual((fresh.all_exits()['p-1']['network'], fresh.all_exits()['p-1']['networkKind'], fresh.all_exits()['p-2']['networkKind']), ('', '', ''))
        self.assertEqual(activity.exit_change(fresh.last_exit('p-1'), dict(ip='203.0.113.7', countryCode='DE', **HOSTING)), ('', ''))


class ACheck(unittest.TestCase):
    HOST = {'source': 'browser', 'threads': 4, 'deviceMemory': 8, 'screen': [1920, 1080], 'dpr': 1.0, 'os': 'Windows 11'}

    def said(self, seen, enabled=True):
        return ' '.join(profile_check.choices(profile('p1', proxy={'enabled': enabled}), self.HOST, {}, {'accept_language': 'de-DE', 'locale': 'de-DE'}, seen))

    def test_it_names_a_hosting_company_and_nothing_else(self):
        self.assertIn('an address of a hosting company (Example Hosting GmbH)', self.said(dict(BERLIN, **HOSTING)))
        self.assertEqual(self.said(dict(BERLIN, **HOME)), '')
        self.assertEqual(self.said(BERLIN), '')

    def test_the_line_about_the_real_proxy(self):
        def lines(seen):
            with mock.patch.object(server.proxy_tests, 'test_single_proxy', lambda px: {'status': 'online', 'latency': 90}), mock.patch.object(server, 'settings', {'killSwitch': False}):
                return {f.name: f.detail for f in server.check_run._real_proxy(profile('p1', proxy=dict(PROXY)), seen, [])}
        self.assertEqual(lines(dict(BERLIN, **HOSTING))['its address belongs to'], 'a hosting company (Example Hosting GmbH)')
        self.assertEqual(lines(dict(BERLIN, network='Only A Name', networkKind=''))['its address belongs to'], 'Only A Name')
        self.assertNotIn('its address belongs to', lines(BERLIN))


if __name__ == '__main__':
    unittest.main()

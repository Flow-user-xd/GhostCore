"""Cookie parsing / conversion and the import-retry logic (no browser needed: a fake DevTools connection is used).
Run: python -m unittest discover -s tests -v"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import cookie_ops  # noqa: E402

NOW = 1_700_000_000.0


class ParseTests(unittest.TestCase):
    def test_list_of_dicts(self):
        self.assertEqual(len(cookie_ops.parse_cookie_input([{'name': 'a'}, 'junk', {'name': 'b'}])), 2)

    def test_json_string_array_object_and_wrapper(self):
        self.assertEqual(len(cookie_ops.parse_cookie_input('[{"name":"a","domain":"x.com"}]')), 1)
        self.assertEqual(len(cookie_ops.parse_cookie_input('{"name":"a","domain":"x.com"}')), 1)
        self.assertEqual(len(cookie_ops.parse_cookie_input('{"cookies":[{"name":"a"},{"name":"b"}]}')), 2)

    def test_netscape_text_including_httponly_prefix(self):
        text = ('# Netscape HTTP Cookie File\n'
                '.example.com\tTRUE\t/\tTRUE\t1893456000\tsid\tabc123\n'
                '#HttpOnly_.example.com\tTRUE\t/\tTRUE\t0\ttok\tzzz\n'
                'bad line\n')
        out = cookie_ops.parse_cookie_input(text)
        self.assertEqual([c['name'] for c in out], ['sid', 'tok'])
        self.assertFalse(out[0]['httpOnly'])
        self.assertTrue(out[1]['httpOnly'])
        self.assertTrue(out[0]['secure'])
        self.assertEqual(out[0]['expires'], 1893456000.0)

    def test_garbage_gives_empty_list(self):
        for value in (None, 5, '', 'just words', '[not json'):
            self.assertEqual(cookie_ops.parse_cookie_input(value), [], repr(value))


class ConvertTests(unittest.TestCase):
    def conv(self, **kw):
        base = {'name': 'n', 'value': 'v', 'domain': 'example.com'}
        base.update(kw)
        return cookie_ops.to_cdp_cookie(base, now=NOW)

    def test_host_only_cookie_uses_url(self):
        p, note = self.conv(domain='example.com', secure=True, expirationDate=NOW + 100)
        self.assertEqual(p['url'], 'https://example.com/')
        self.assertNotIn('domain', p)
        self.assertEqual(p['expires'], NOW + 100)
        self.assertIsNone(note)

    def test_domain_cookie_uses_dot_domain(self):
        p, _ = self.conv(domain='.example.com', expirationDate=NOW + 100)
        self.assertEqual(p['domain'], '.example.com')
        self.assertNotIn('url', p)

    def test_explicit_host_only_flag_wins(self):
        p, _ = self.conv(domain='.example.com', hostOnly=True, expirationDate=NOW + 1)
        self.assertEqual(p['url'], 'http://example.com/')

    def test_insecure_host_only_cookie_uses_http_url(self):
        p, _ = self.conv(domain='example.com', secure=False, expirationDate=NOW + 1)
        self.assertTrue(p['url'].startswith('http://'))

    def test_samesite_mapping(self):
        for raw, want in (('lax', 'Lax'), ('Strict', 'Strict'), ('no_restriction', 'None'), ('NONE', 'None')):
            p, _ = self.conv(sameSite=raw, secure=True, expirationDate=NOW + 1)
            self.assertEqual(p['sameSite'], want, raw)

    def test_samesite_none_without_secure_is_dropped(self):
        p, _ = self.conv(sameSite='no_restriction', secure=False, expirationDate=NOW + 1)
        self.assertNotIn('sameSite', p)

    def test_unspecified_samesite_is_omitted(self):
        p, _ = self.conv(sameSite='unspecified', expirationDate=NOW + 1)
        self.assertNotIn('sameSite', p)

    def test_session_cookie_gets_a_year_and_is_flagged(self):
        for extra in ({}, {'expirationDate': 0}, {'expires': -1}, {'session': True, 'expirationDate': NOW + 9}):
            p, note = self.conv(**extra)
            self.assertEqual(note, 'persisted-session', extra)
            self.assertAlmostEqual(p['expires'], NOW + cookie_ops.SESSION_COOKIE_LIFETIME, delta=1)

    def test_missing_name_or_domain_is_an_error(self):
        self.assertIsNone(cookie_ops.to_cdp_cookie({'name': 'a'}, NOW)[0])
        self.assertIsNone(cookie_ops.to_cdp_cookie({'domain': 'a.com'}, NOW)[0])

    def test_alternate_key_names(self):
        p, _ = cookie_ops.to_cdp_cookie({'Name': 'n', 'Value': 'v', 'Domain': 'a.com', 'Path': '/x', 'is_secure': 1, 'is_httponly': 1,
                                         'expirationDate': NOW + 5}, NOW)
        self.assertEqual((p['name'], p['value'], p['path'], p['secure'], p['httpOnly']), ('n', 'v', '/x', True, True))

    def test_non_string_values_are_stringified(self):
        p, _ = self.conv(value=12345, name='n', expirationDate=NOW + 1)
        self.assertEqual(p['value'], '12345')


class FakeConn:
    """Pretends to be a CdpConnection. `bad_names` makes any batch that contains such a cookie fail, like Chromium does."""

    def __init__(self, bad_names=()):
        self.bad = set(bad_names)
        self.jar = []
        self.batches = []

    def send_many(self, calls):
        out = []
        for method, params in calls:
            assert method == 'Storage.setCookies'
            cookies = params['cookies']
            self.batches.append(len(cookies))
            if any(c['name'] in self.bad for c in cookies):
                out.append(('err', 'Invalid cookie fields'))
            else:
                self.jar.extend(cookies)
                out.append(('ok', {}))
        return out

    def call(self, method, params=None):
        assert method == 'Storage.getCookies'
        return {'cookies': list(self.jar)}


class ImportTests(unittest.TestCase):
    def cookies(self, n, bad=()):
        return [{'name': (f'bad{i}' if i in bad else f'c{i}'), 'value': 'v', 'domain': 'example.com',
                 'expirationDate': NOW + 100000 + i} for i in range(n)]

    def test_all_good_goes_in_chunks(self):
        conn = FakeConn()
        result = cookie_ops.import_cookies(conn, self.cookies(250))
        self.assertEqual(result['count'], 250)
        self.assertEqual(result['failed'], 0)
        self.assertEqual(result['total'], 250)
        self.assertEqual(conn.batches, [100, 100, 50])

    def test_one_bad_cookie_does_not_sink_its_batch(self):
        conn = FakeConn(bad_names={'bad3'})
        result = cookie_ops.import_cookies(conn, self.cookies(10, bad={3}))
        self.assertEqual(result['count'], 9)
        self.assertEqual(result['failed'], 1)
        self.assertIn('bad3', result['errors'][0])
        self.assertEqual(result['total'], 9)

    def test_unusable_cookies_are_counted_as_failed(self):
        conn = FakeConn()
        result = cookie_ops.import_cookies(conn, [{'name': 'x'}, {'name': 'y', 'domain': 'a.com', 'expirationDate': NOW + 1}])
        self.assertEqual((result['count'], result['failed']), (1, 1))

    def test_session_cookies_are_reported(self):
        conn = FakeConn()
        result = cookie_ops.import_cookies(conn, [{'name': 'a', 'domain': 'a.com'}, {'name': 'b', 'domain': 'a.com', 'expirationDate': 0}])
        self.assertEqual(result['persistedSession'], 2)

    def test_error_list_is_capped(self):
        conn = FakeConn()
        result = cookie_ops.import_cookies(conn, [{'name': f'n{i}'} for i in range(30)])
        self.assertEqual(result['failed'], 30)
        self.assertLessEqual(len(result['errors']), 5)

    def test_result_is_json_serialisable(self):
        json.dumps(cookie_ops.import_cookies(FakeConn(), self.cookies(3)))


class ExportTests(unittest.TestCase):
    def test_shape(self):
        conn = FakeConn()
        conn.jar = [{'domain': '.a.com', 'name': 'n', 'value': 'v', 'path': '/', 'secure': True, 'httpOnly': False,
                     'session': False, 'expires': 1893456000.7, 'sameSite': 'Lax'},
                    {'domain': 'b.com', 'name': 's', 'value': 'x', 'path': '/', 'secure': False, 'httpOnly': True,
                     'session': True, 'expires': -1}]
        out = cookie_ops.export_cookies(conn)
        self.assertEqual(out[0]['expirationDate'], 1893456000)
        self.assertFalse(out[0]['hostOnly'])
        self.assertEqual(out[0]['sameSite'], 'Lax')
        self.assertTrue(out[1]['hostOnly'])
        self.assertTrue(out[1]['session'])
        self.assertNotIn('expirationDate', out[1])

    def test_export_can_be_imported_again(self):
        conn = FakeConn()
        conn.jar = [{'domain': '.a.com', 'name': 'n', 'value': 'v', 'path': '/', 'secure': True, 'httpOnly': True,
                     'session': False, 'expires': NOW + 5000, 'sameSite': 'Strict'}]
        exported = cookie_ops.export_cookies(conn)
        fresh = FakeConn()
        result = cookie_ops.import_cookies(fresh, exported)
        self.assertEqual((result['count'], result['failed']), (1, 0))
        self.assertEqual(fresh.jar[0]['domain'], '.a.com')
        self.assertEqual(fresh.jar[0]['sameSite'], 'Strict')

    def test_a_partitioned_cookie_stays_in_its_partition(self):
        key = {'topLevelSite': 'https://shop.example', 'hasCrossSiteAncestor': True}
        conn = FakeConn()
        conn.jar = [{'domain': '.a.com', 'name': 'n', 'value': 'v', 'path': '/', 'secure': True, 'httpOnly': True, 'session': False, 'expires': NOW + 5000, 'sameSite': 'None', 'partitionKey': key}]
        exported = cookie_ops.export_cookies(conn)
        self.assertEqual(exported[0]['partitionKey'], key)
        self.assertEqual(cookie_ops.to_cdp_cookie(exported[0])[0]['partitionKey'], key)
        # the way browser extensions write it, and values that mean "not partitioned"
        self.assertEqual(cookie_ops.to_cdp_cookie(dict(exported[0], partitionKey={'topLevelSite': 'https://shop.example'}))[0]['partitionKey'], key)
        for nothing in (None, '', {}, {'topLevelSite': ''}, 'https://shop.example'):
            self.assertNotIn('partitionKey', cookie_ops.to_cdp_cookie(dict(exported[0], partitionKey=nothing))[0])
        self.assertEqual(cookie_ops.to_cdp_cookie(dict(exported[0], secure=False)), (None, 'a partitioned cookie must be secure'))


if __name__ == '__main__':
    unittest.main()

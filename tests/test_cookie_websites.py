"""Cookies per website: which ones there are, deleting some, and the three ways of importing.  In a real browser, over the dashboard's calls.

Run: python -m unittest tests.test_cookie_websites -v"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cookie_ops  # noqa: E402
import server_harness as h  # noqa: E402


class Names(unittest.TestCase):
    def test_the_website_of_a_cookie(self):
        for domain, site in (('.example.com', 'example.com'), ('www.shop.example.com', 'example.com'), ('example.com', 'example.com'), ('.shop.example.co.uk', 'example.co.uk'), ('example.co.uk', 'example.co.uk'), ('a.b.co.in', 'b.co.in'),
                             ('a.co', 'a.co'), ('www.a.co', 'a.co'), ('x.y.de', 'y.de'), ('192.168.1.20', '192.168.1.20'), ('localhost', 'localhost'), ('[::1]', '[::1]'), ('WWW.Example.COM.', 'example.com'), ('com.example.org', 'example.org'),
                             ('', ''), (None, ''), ('.www.gov.uk', 'www.gov.uk')):
            self.assertEqual(cookie_ops.site_of(domain), site, domain)

    def test_counting(self):
        self.assertEqual(cookie_ops.websites([{'domain': '.b.example'}, {'domain': 'www.a.example', 'session': True}, {'domain': 'a.example', 'session': False}]),
                         [{'site': 'a.example', 'count': 2, 'session': 1}, {'site': 'b.example', 'count': 1, 'session': 0}])


def cookie(name, domain, value='1', **more):
    return dict({'name': name, 'domain': domain, 'value': value, 'path': '/', 'secure': True, 'expirationDate': 1900000000}, **more)


START = [cookie('sid', '.shop.example', httpOnly=True), cookie('cart', 'www.shop.example'), cookie('cart', 'www.shop.example', path='/de'), cookie('sid', '.mail.example'),
         cookie('ad', '.ads.example', sameSite='no_restriction', partitionKey={'topLevelSite': 'https://shop.example', 'hasCrossSiteAncestor': True}), cookie('plain', 'old.example', secure=False)]


class InTheBrowser(unittest.TestCase):
    def setUp(self):
        h.need_browser()
        self.s = h.Server([h.profile('p-1'), h.profile('p-2')], browser=True)
        self.addCleanup(self.s.close)

    def have(self, pid='p-1'):
        status, answer = self.s.call('GET', f'/api/profiles/cookies/export?id={pid}')
        self.assertTrue(status == 200 and answer['success'], answer)
        return sorted((c['domain'], c['name'], c['path'], c['value']) for c in answer['cookies'])

    def put(self, cookies, mode=None, pid='p-1'):
        status, answer = self.s.call('POST', '/api/profiles/cookies/import', {'id': pid, 'cookies': cookies, 'mode': mode})
        self.assertTrue(status == 200 and answer['success'], answer)
        return answer

    def test_everything(self):
        sites = lambda pid='p-1': self.s.call('GET', f'/api/profiles/cookies/sites?id={pid}')
        self.assertEqual(sites()[1], {'success': True, 'sites': [], 'total': 0}, 'a profile that was never opened needs no browser')
        self.assertEqual((sites('p-9')[0], sites('../x')[0]), (404, 404))
        self.assertEqual(self.put(START)['total'], 6)
        status, answer = sites()
        self.assertEqual((status, answer['total'], [(s['site'], s['count']) for s in answer['sites']]), (200, 6, [('ads.example', 1), ('mail.example', 1), ('old.example', 1), ('shop.example', 3)]))
        self.assertNotIn('sid', json.dumps(answer), 'no names of cookies')
        some = self.s.call('GET', '/api/profiles/cookies/export?id=p-1&sites=mail.example,OLD.example')[1]['cookies']
        self.assertEqual(sorted(c['domain'] for c in some), ['.mail.example', 'old.example'])

        # three ways to import: the same new cookies each time
        new = [cookie('sid', '.shop.example', 'new', httpOnly=True), cookie('extra', '.shop.example', 'new')]
        self.assertEqual(self.put(new)['removed'], 0)
        self.assertEqual([c for c in self.have() if 'shop' in c[0]], [('.shop.example', 'extra', '/', 'new'), ('.shop.example', 'sid', '/', 'new'), ('www.shop.example', 'cart', '/', '1'), ('www.shop.example', 'cart', '/de', '1')], 'merge: the same name is replaced')
        self.assertEqual(self.put([{'name': '', 'domain': '.shop.example'}], 'all')['count'], 0)
        self.assertEqual(len(self.have()), 7, 'when nothing new can be taken in, nothing old goes')
        answer = self.put(new, 'sites')
        self.assertEqual((answer['removed'], answer['total']), (2, 5))
        self.assertEqual([c[:2] for c in self.have()], [('.ads.example', 'ad'), ('.mail.example', 'sid'), ('.shop.example', 'extra'), ('.shop.example', 'sid'), ('old.example', 'plain')], 'sites: only that website')
        answer = self.put(new, 'all')
        self.assertEqual((answer['removed'], self.have()), (3, [('.shop.example', 'extra', '/', 'new'), ('.shop.example', 'sid', '/', 'new')]))

        # deleting
        self.put(START)
        for wrong, status in (([], 400), ('shop.example', 400), ([5], 400), (['x' * 300], 400)):
            self.assertEqual(self.s.call('POST', '/api/profiles/cookies/delete', {'id': 'p-1', 'sites': wrong})[0], status, wrong)
        status, answer = self.s.call('POST', '/api/profiles/cookies/delete', {'id': 'p-1', 'sites': ['ads.example', 'shop.example', 'nothing.example']})
        self.assertEqual((status, answer['deleted'], [s['site'] for s in answer['sites']]), (200, 5, ['mail.example', 'old.example']), 'also those of a partition, a path and a subdomain')
        self.assertEqual(next(p for p in self.s.call('GET', '/api/profiles')[1]['profiles'] if p['id'] == 'p-1')['storage']['cookiesCount'], 2, 'the list knows')
        self.assertEqual(self.s.call('POST', '/api/profiles/cookies/delete', {'id': 'p-2', 'sites': ['a.example']})[1]['deleted'], 0)

        # the same while the browser is open
        self.s.call('POST', '/api/profiles/launch', {'id': 'p-1'})
        self.s.wait_active({'p-1'})
        self.assertEqual([s['site'] for s in sites()[1]['sites']], ['mail.example', 'old.example'])
        self.assertEqual(self.s.call('POST', '/api/profiles/cookies/delete', {'id': 'p-1', 'sites': ['old.example']})[1]['total'], 1)
        self.assertEqual(self.have(), [('.mail.example', 'sid', '/', '1')])
        self.s.call('POST', '/api/profiles/stop', {'id': 'p-1'})


if __name__ == '__main__':
    unittest.main()

"""src/data/importRow.js: what a profile needs out of one row of another program's list.  Needs `node`; skipped without it.

Run: python -m unittest tests.test_import_row -v"""
import json
import os
import shutil
import subprocess
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
NODE = shutil.which('node')
JS = "const G = require(process.argv[1]); process.stdout.write(JSON.stringify(JSON.parse(process.argv[2]).map(G.rowOf)));"


def proxy(kind, ip='203.0.113.5', port='1080', user='', password='', link=None):
    return dict({'type': kind, 'ip': ip, 'port': port, 'username': user, 'password': password}, **({'rotateUrl': link} if link else {}))


@unittest.skipUnless(NODE, 'needs node')
class Rows(unittest.TestCase):
    def rows(self, *rows):
        res = subprocess.run([NODE, '-e', JS, os.path.join(ROOT, 'src', 'data', 'importRow.js'), json.dumps(rows)], capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout)

    def test_proxies(self):
        cases = (
            ({}, None), ({'proxyType': 'noproxy', 'proxy': ''}, None), ({'proxyType': 'None'}, None), ({'proxyType': 'direct', 'proxy': '203.0.113.5:1080'}, None), ({'proxy': 'none'}, None),
            ({'proxyType': 'socks5', 'proxy': '203.0.113.5:1080:u:p:w'}, proxy('SOCKS5', user='u', password='p:w')), ({'proxyType': 'http', 'proxy': 'p.example:8000:u:p'}, proxy('HTTP', 'p.example', '8000', 'u', 'p')),
            ({'proxyType': 'brightdatasocks5', 'proxy': 'p.example:8000'}, proxy('SOCKS5', 'p.example', '8000')), ({'proxy': 'https://u:p@p.example:443'}, proxy('HTTPS', 'p.example', '443', 'u', 'p')),
            ({'proxyType': 'SOCKS5', 'proxyHost': '203.0.113.5', 'proxyPort': '1080', 'proxyUser': 'u:1', 'proxyPassword': 'p@w:'}, proxy('SOCKS5', user='u:1', password='p@w:')), ({'proxyHost': '203.0.113.5', 'proxyPort': '8080'}, proxy('HTTP', port='8080')),
            ({'proxyType': 'socks5', 'proxyHost': '2001:db8::1', 'proxyPort': '1080'}, proxy('SOCKS5', '2001:db8::1')), ({'proxyType': 'socks5', 'proxyHost': '[2001:db8::1]', 'proxyPort': '1080'}, proxy('SOCKS5', '2001:db8::1')), ({'proxyType': 'http', 'proxyHost': 'p.example:3128'}, proxy('HTTP', 'p.example', '3128')),
            ({'proxyType': 'socks5', 'proxy': '203.0.113.5:1080:u:p[http://refresh.example/x?a=1]{Phone 3}'}, proxy('SOCKS5', user='u', password='p', link='http://refresh.example/x?a=1')),
            ({'proxyType': 'socks5', 'proxy': '203.0.113.5:1080:u:p', 'rotateUrl': 'https://r.example/k'}, proxy('SOCKS5', user='u', password='p', link='https://r.example/k')),
            ({'proxyType': 'socks5', 'proxy': '[2001:db8::1]:1080:u:p'}, proxy('SOCKS5', '2001:db8::1', user='u', password='p')),
            ({'proxy': json.dumps({'mode': 'http', 'host': 'p.example', 'port': 80, 'username': 'u', 'password': 'p', 'changeIpUrl': 'https://r.example'})}, proxy('HTTP', 'p.example', '80', 'u', 'p', 'https://r.example')),
            ({'proxy': '{"mode": "none", "host": "", "port": 80}'}, None))
        for (row, wanted), got in zip(cases, self.rows(*[c[0] for c in cases])):
            self.assertEqual((got['proxy'], got['problem']), (wanted, ''), row)

    def test_a_profile_that_would_go_without_its_proxy_is_not_made(self):
        cases = (({'proxyType': 'ssh', 'proxy': 'p.example:22:u:p'}, 'type "ssh"'), ({'proxyType': 'socks5'}, 'no address'), ({'proxyType': 'http', 'proxy': 'random'}, 'is no proxy'), ({'proxy': '{"mode": '}, 'cannot be read'),
                 ({'proxyHost': '203.0.113.5', 'proxyPort': '99999'}, 'is no proxy'), ({'proxyType': 'gologin'}, 'type "gologin"'))
        for (row, words), got in zip(cases, self.rows(*[c[0] for c in cases])):
            self.assertIsNone(got['proxy'], row)
            self.assertIn(words, got['problem'], row)
            self.assertNotIn(':p', got['problem'].replace('p.example:22:u:p', ''))

    def test_pages_and_texts(self):
        cases = (({'startUrl': 'https://a.example/x,https://b.example'}, 'https://a.example/x'), ({'startUrl': 'mail.example/in', 'site': 'shop.example'}, 'https://mail.example/in'), ({'site': 'facebook.com'}, 'https://facebook.com'),
                 ({'startUrl': 'chrome://newtab'}, ''), ({'startUrl': 'javascript:alert(1)'}, ''), ({'startUrl': 'chrome://newtab', 'site': 'shop.example'}, 'https://shop.example'), ({'site': 'Facebook'}, ''))
        for (row, wanted), got in zip(cases, self.rows(*[c[0] for c in cases])):
            self.assertEqual(got['url'], wanted, row)
        one, = self.rows({'name': ' Shop \n 1 ' + 'x' * 200, 'group': ' A  B ', 'notes': ' one\ntwo '})
        self.assertEqual((one['name'][:8], len(one['name']), one['group'], one['notes']), ('Shop 1 x', 120, 'A B', 'one\ntwo'))

    def test_cookies(self):
        json_text, lines = '[{"domain":".a.example","name":"x","value":"1"}]', '.a.example\tTRUE\t/\tTRUE\t0\tx\t1'
        got = self.rows({'cookies': json_text}, {'cookies': lines}, {'cookies': '[]'}, {'cookies': 'a=1; b=x=y', 'site': 'www.shop.example'}, {'cookies': 'a=1', 'startUrl': 'https://m.example/x'}, {'cookies': 'a=1'})
        self.assertEqual([g['cookies'] for g in got[:3]], [json_text, lines, ''])
        self.assertEqual([(c['name'], c['value'], c['domain']) for c in json.loads(got[3]['cookies'])], [('a', '1', '.shop.example'), ('b', 'x=y', '.shop.example')], 'the short form of AdsPower says nothing about the website')
        self.assertEqual(json.loads(got[4]['cookies'])[0]['domain'], '.m.example')
        self.assertEqual(got[5]['cookies'], 'a=1')


if __name__ == '__main__':
    unittest.main()

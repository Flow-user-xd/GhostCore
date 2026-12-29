"""src/data/proxyLine.js: one line with a proxy in it is read however its seller writes it.  The export (api.py) writes lines from which nothing is lost.
Needs `node`; skipped without it.
Run: python -m unittest tests.test_proxy_line -v"""
import json
import os
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
NODE = shutil.which('node')
JS = """const G = require(process.argv[1]);
const lines = JSON.parse(process.argv[2]);
process.stdout.write(JSON.stringify(lines.map(l => { const p = G.parse(l); return p && [p.type, p.ip, p.port, p.username, p.password, p.guessed, G.key(p)]; })));"""

READ = {
    # what is written: (type, address, port, user, password)
    '198.51.100.7:1080': ('SOCKS5', '198.51.100.7', '1080', '', ''),
    '198.51.100.7:8080': ('HTTP', '198.51.100.7', '8080', '', ''),
    '198.51.100.7:1080:bob:secret': ('SOCKS5', '198.51.100.7', '1080', 'bob', 'secret'),
    '198.51.100.7:1080:bob:pa:s:s': ('SOCKS5', '198.51.100.7', '1080', 'bob', 'pa:s:s'),
    '198.51.100.7:1080:token-only': ('SOCKS5', '198.51.100.7', '1080', 'token-only', ''),
    '198.51.100.7:1080:bob:p@ss': ('SOCKS5', '198.51.100.7', '1080', 'bob', 'p@ss'),
    'bob:secret@198.51.100.7:1080': ('SOCKS5', '198.51.100.7', '1080', 'bob', 'secret'),
    'bob:p@ss@198.51.100.7:1080': ('SOCKS5', '198.51.100.7', '1080', 'bob', 'p@ss'),
    'bob:p%40ss@198.51.100.7:1080': ('SOCKS5', '198.51.100.7', '1080', 'bob', 'p%40ss'),
    'bob:secret:198.51.100.7:1080': ('SOCKS5', '198.51.100.7', '1080', 'bob', 'secret'),
    'bob:1234:198.51.100.7:1080': ('SOCKS5', '198.51.100.7', '1080', 'bob', '1234'),
    '198.51.100.7:1080@bob:secret': ('SOCKS5', '198.51.100.7', '1080', 'bob', 'secret'),
    'gate.example.com:7000:customer-cc-de:pw': ('SOCKS5', 'gate.example.com', '7000', 'customer-cc-de', 'pw'),
    'socks5://bob:p%40s%3As@198.51.100.7:1080': ('SOCKS5', '198.51.100.7', '1080', 'bob', 'p@s:s'),
    'socks5h://198.51.100.7:1080': ('SOCKS5', '198.51.100.7', '1080', '', ''),
    'SOCKS4A://198.51.100.7:1080': ('SOCKS4', '198.51.100.7', '1080', '', ''),
    'http://198.51.100.7:1080/': ('HTTP', '198.51.100.7', '1080', '', ''),
    'https://bob@proxy.example:443': ('HTTPS', 'proxy.example', '443', 'bob', ''),
    'socks5://198.51.100.7:1080:bob:old-export': ('SOCKS5', '198.51.100.7', '1080', 'bob', 'old-export'),
    '[2001:db8::1]:1080': ('SOCKS5', '2001:db8::1', '1080', '', ''),
    '[2001:db8::1]:1080:bob:pw': ('SOCKS5', '2001:db8::1', '1080', 'bob', 'pw'),
    'bob:pw@[2001:db8::1]:1080': ('SOCKS5', '2001:db8::1', '1080', 'bob', 'pw'),
    '198.51.100.7\t1080\tbob\tpw': ('SOCKS5', '198.51.100.7', '1080', 'bob', 'pw'),
    '198.51.100.7 | 1080 | bob | pw': ('SOCKS5', '198.51.100.7', '1080', 'bob', 'pw'),
    '198.51.100.7;1080;bob;pw': ('SOCKS5', '198.51.100.7', '1080', 'bob', 'pw'),
    '198.51.100.7:1080 bob pw': ('SOCKS5', '198.51.100.7', '1080', 'bob', 'pw'),
    '  "198.51.100.7:01080",  ': ('SOCKS5', '198.51.100.7', '1080', '', ''),
    '\ufeff198.51.100.7:1080': ('SOCKS5', '198.51.100.7', '1080', '', ''),
    '127.0.0.1:9050': ('SOCKS5', '127.0.0.1', '9050', '', ''),
    'localhost:1080:bob:pw': ('SOCKS5', 'localhost', '1080', 'bob', 'pw'),
}
NOT_A_PROXY = ['', '   ', '# list of May', 'not a proxy', '198.51.100.7', '198.51.100.7:', '198.51.100.7:0', '198.51.100.7:70000', '198.51.100.7:abc', '198.51.100.7:abc:bob:pw',
               'ftp://198.51.100.7:21', 'vmess://abcdef', '<script>:80', '198.51.100.7/24', ':1080', '-:1080']


@unittest.skipUnless(NODE, 'node is not installed')
class ProxyLines(unittest.TestCase):
    @classmethod
    def ask(cls, lines):
        res = subprocess.run([NODE, '-e', JS, os.path.join(ROOT, 'src', 'data', 'proxyLine.js'), json.dumps(lines)], capture_output=True, text=True, encoding='utf-8', timeout=60)
        if res.returncode:
            raise AssertionError(res.stderr)
        return json.loads(res.stdout)

    def test_every_way_to_write_a_proxy_is_read(self):
        for line, got in zip(READ, self.ask(list(READ))):
            self.assertIsNotNone(got, line)
            self.assertEqual(tuple(got[:5]), READ[line], line)

    def test_what_is_exported_is_read_back_unchanged(self):
        proxies = [dict(zip(('type', 'ip', 'port', 'username', 'password'), found)) for found in READ.values()]
        proxies += [{'type': kind, 'ip': '198.51.100.9', 'port': '1080', 'username': 'b:o@b/ü', 'password': word} for kind, word in (('SOCKS4', "!*'()-_.~"), ('HTTP', 'a b\tc%41#?&=+'), ('SOCKS5', '✓😀:@'))]
        lines = [server.api._proxy_line(px) for px in proxies]
        for px, line, got in zip(proxies, lines, self.ask(lines)):
            self.assertEqual(got and got[:6], [*px.values(), False], line)

    def test_other_lines_are_refused(self):
        for line, got in zip(NOT_A_PROXY, self.ask(NOT_A_PROXY)):
            self.assertIsNone(got, line)

    def test_a_guessed_type_is_marked_as_a_guess(self):
        plain, given = self.ask(['198.51.100.7:1080', 'socks5://198.51.100.7:1080'])
        self.assertEqual((plain[5], given[5]), (True, False))

    def test_the_same_proxy_has_the_same_key_and_another_login_another_one(self):
        a, b, c = self.ask(['Gate.Example.com:1080:bob:one', 'http://bob:two@gate.example.com:1080', 'gate.example.com:1080:eve:one'])
        self.assertEqual(a[6], b[6])
        self.assertNotEqual(a[6], c[6])


if __name__ == '__main__':
    unittest.main()

"""Lists of profiles from other programs (import_table.py).

Run: python -m unittest tests.test_import_table -v"""
import io
import json
import os
import sys
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import import_table as it  # noqa: E402

COOKIES = json.dumps([{'domain': '.shop.example', 'name': 'sid', 'value': 'a,b;"c"'}])


def one(data, n=0):
    """The first (or n-th) row as {field: text}."""
    t = it.read(data if isinstance(data, bytes) else data.encode('utf-8'))
    return {f: cell for f, cell in zip(t['fields'], t['rows'][n]) if f}


def xlsx(rows, shared=True):
    letters = lambda i: ('' if i < 26 else chr(64 + i // 26)) + chr(65 + i % 26)
    words, sheet = [], []
    for y, row in enumerate(rows, 1):
        cells = ''
        for x, v in enumerate(row):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                cells += f'<c r="{letters(x)}{y}"><v>{v}</v></c>'
            elif shared:
                words.append(v.replace('&', '&amp;').replace('<', '&lt;'))
                cells += f'<c r="{letters(x)}{y}" t="s"><v>{len(words) - 1}</v></c>'
            else:
                cells += f'<c r="{letters(x)}{y}" t="inlineStr"><is><t>{v}</t></is></c>'
        sheet.append(f'<row r="{y}">{cells}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr('xl/worksheets/sheet1.xml', f'<worksheet {ns}><sheetData/></worksheet>')
        z.writestr('xl/worksheets/sheet2.xml', f'<worksheet {ns}><sheetData>{"".join(sheet)}</sheetData></worksheet>')
        z.writestr('xl/sharedStrings.xml', f'<sst {ns}>{"".join(f"<si><r><t>{w[:2]}</t></r><r><t>{w[2:]}</t></r></si>" for w in words)}</sst>')
    return out.getvalue()


class Read(unittest.TestCase):
    def test_a_plain_table(self):
        for glue in ',;\t|':
            text = glue.join(['Profile name', 'Folder', 'Proxy Type', 'Proxy host', 'port', 'login', 'password', 'Start URL']) + '\r\n' + glue.join(['Shop 1', 'Shops', 'socks5', '203.0.113.5', '1080', 'bob', 'p:w', 'https://a.example/']) + '\r\n'
            self.assertEqual(one(text), {'name': 'Shop 1', 'group': 'Shops', 'proxyType': 'socks5', 'proxyHost': '203.0.113.5', 'proxyPort': '1080', 'proxyUser': 'bob', 'proxyPassword': 'p:w', 'startUrl': 'https://a.example/'}, glue)
        self.assertEqual(one('name,cookies\n"Two\nlines","%s"' % COOKIES.replace('"', '""')), {'name': 'Two\nlines', 'cookies': COOKIES}, 'a field with commas, quotes and line breaks')

    def test_the_login_of_a_website_is_not_the_one_of_the_proxy(self):
        self.assertEqual(one('name,username,password,proxy\nA,alice,geheim,203.0.113.5:1080:u:p'), {'name': 'A', 'proxy': '203.0.113.5:1080:u:p'})
        self.assertEqual(one('name,ip,port,username,password\nA,203.0.113.5,1080,u,p'), {'name': 'A', 'proxyHost': '203.0.113.5', 'proxyPort': '1080', 'proxyUser': 'u', 'proxyPassword': 'p'})
        self.assertEqual(one('name,group,domain,port,username,password,proxy_type,remark\nP1,Default,p.example,1000,u,p,socks5,US')['proxyHost'], 'p.example')

    def test_adspower_text(self):
        text = f'name=First\nremark=Note = one\ntab=https://mail.example/mail,https://b.example/\nplatform=shop.example\nusername=alice\npassword=geheim\nfakey=ABC\ncookie={COOKIES}\nproxytype=socks5\nproxy=203.0.113.5:8000:u:p\nproxyurl=http://refresh.example/x\n' \
               '************************************\nname=Second\nproxytype=noproxy\ncookie=.shop.example\tTRUE\t/\tTRUE\t0\tsid\t1\n.shop.example\tTRUE\t/\tTRUE\t0\ttwo\t2\n*******\n\n'
        t = it.read(text.encode())
        self.assertEqual((t['kind'], len(t['rows']), t['cut']), ('AdsPower', 2, 0))
        self.assertEqual(one(text), {'name': 'First', 'notes': 'Note = one', 'startUrl': 'https://mail.example/mail,https://b.example/', 'site': 'shop.example', 'cookies': COOKIES, 'proxyType': 'socks5', 'proxy': '203.0.113.5:8000:u:p',
                                     'rotateUrl': 'http://refresh.example/x'}, 'the login of the website and its second factor are left out')
        self.assertEqual((one(text, 1)['proxyType'], one(text, 1)['cookies'].count('\n')), ('noproxy', 1))

    def test_adspower_excel(self):
        head = ['acc_id', 'id', 'group', 'name', 'remark', 'tab', 'platform', 'username', 'password', 'fakey', 'cookie', 'proxytype', 'ipchecker', 'proxy', 'proxyurl', 'proxyid', 'ip', 'countrycode', 'regioncode', 'citycode', 'ua', 'resolution']
        row = [12, 'jx1', 'Shops', 'Erste & Söhne', None, 'https://a.example', None, 'alice', 'geheim', None, COOKIES, 'http', None, '203.0.113.5:8000:u:p', None, None, None, 'de', None, None, 'Mozilla/5.0', '1920_1080']
        for shared in (True, False):
            data = xlsx([head, row] if shared else [head, [v.replace('&', 'und') if isinstance(v, str) else v for v in row]], shared)
            t = it.read(data, 'export.xlsx')
            self.assertEqual((t['kind'], len(t['rows'])), ('AdsPower', 1))
            got = one(data)
            self.assertEqual((got['group'], got['name'], got['cookies'], got['proxy'], got['startUrl'], 'proxyHost' in got), ('Shops', 'Erste & Söhne' if shared else 'Erste und Söhne', COOKIES, '203.0.113.5:8000:u:p', 'https://a.example', False))
        self.assertEqual(one(xlsx([['name', 'host', 'port'], ['A', 'p.example', 8000.0]]))['proxyPort'], '8000')

    def test_json(self):
        data = json.dumps({'profiles': [{'name': 'G1', 'notes': None, 'startUrl': 'https://a.example', 'proxyEnabled': True, 'proxy': {'mode': 'http', 'host': 'p.example', 'port': 80, 'username': 'u', 'password': 'p', 'changeIpUrl': 'https://r.example'},
                                         'cookies': json.loads(COOKIES), 'navigator': {'userAgent': 'x'}}]})
        got = one(data)
        self.assertEqual((got['name'], got['proxyType'], got['proxyHost'], got['proxyPort'], got['proxyUser'], got['proxyPassword'], got['rotateUrl'], json.loads(got['cookies'])), ('G1', 'http', 'p.example', '80', 'u', 'p', 'https://r.example', json.loads(COOKIES)))
        self.assertEqual(one('[{"name": "A"}, 5, {"name": "B", "x": [1]}]', 1), {'name': 'B'})

    def test_lists_without_names(self):
        self.assertEqual(one('203.0.113.5:1080:u:p\n203.0.113.6:1080:u:p'), {'proxy': '203.0.113.5:1080:u:p'})
        self.assertEqual(one('Shop 1;socks5://u:p@203.0.113.5:1080;https://a.example/x\nShop 2;socks5://u:p@203.0.113.6:1080;https://a.example/x', 1),
                         {'name': 'Shop 2', 'proxy': 'socks5://u:p@203.0.113.6:1080', 'startUrl': 'https://a.example/x'})
        self.assertEqual(one('Only\nnames\n'), {'name': 'Only'})

    def test_letters_of_other_programs(self):
        for data in ('name;notes\nMüller;süß\n'.encode('cp1252'), '\ufeffname;notes\nMüller;süß\n'.encode('utf-8'), 'name;notes\nMüller;süß\n'.encode('utf-16')):
            self.assertEqual(one(data), {'name': 'Müller', 'notes': 'süß'})

    def test_what_cannot_be_read(self):
        for data, words in ((b'', 'empty'), (b' \r\n ', 'empty'), (b'name,proxy\n', 'only column names'), (b'PK\x03\x04garbage', 'could not be read'), (b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest', 'old Excel'), (b'{"a": 1', 'damaged'), (b'[]', 'no profiles'),
                            (b'[' * 100000, 'damaged'), (xlsx([[None]]), 'nothing in this Excel')):
            with self.assertRaises(it.TableError) as problem:
                it.read(data)
            self.assertIn(words, str(problem.exception))

    def test_very_many(self):
        t = it.read(('name\n' + '\n'.join(f'P{n}' for n in range(1500))).encode())
        self.assertEqual((len(t['rows']), t['cut']), (it.MOST_ROWS, 500))
        t = it.read((','.join(f'c{n}' for n in range(500)) + ',name\n' + ','.join('x' * 501)).encode())
        self.assertLessEqual(len(t['columns']), it.MOST_COLUMNS)

    def test_whatever_is_in_it_there_is_an_answer(self):
        import random
        r = random.Random(7)
        for n in range(400):
            data = bytes(r.choice(b'\0",;\n\r\t|[{}]=*abPK\x03\x04\xff\xe4name') for _ in range(r.randrange(1, 60)))
            try:
                t = it.read(data)
                self.assertTrue(all(len(row) == len(t['columns']) == len(t['fields']) for row in t['rows']), data)
            except it.TableError:
                pass


if __name__ == '__main__':
    unittest.main()

"""Proxy passwords stay in the server: the dashboard gets stand-ins (stand_in.py) and still can save, test, export and back up.

Run: python -m unittest tests.test_stand_in -v"""
import copy
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sealed_file  # noqa: E402
import server  # noqa: E402
import server_harness as h  # noqa: E402
import stand_in  # noqa: E402

WORDS = ('first-secret-1', 'zweites:Geheimnis@ü✓', 'pool only secret')


def proxied(n, word, user='bob', **more):
    return {'enabled': True, 'type': 'SOCKS5', 'ip': f'203.0.113.{n}', 'port': '1080', 'username': user, 'password': word, **more}


def pooled(n, word, user='bob', **more):
    px = proxied(n, word, user, id=f'px-{n}', **more)
    del px['enabled']
    return px


class TheStandIns(unittest.TestCase):
    def setUp(self):
        self.stored = []
        self.s = stand_in.StandIns(b'key', lambda: self.stored)

    def test_there_and_back(self):
        data = {'profiles': [{'id': 'a', 'proxy': {'password': WORDS[0]}, 'n': 1.5, 'x': None}, {'id': 'b', 'proxy': {'password': ''}}], 'deep': [[{'password': WORDS[1]}]], 'text': WORDS[0]}
        before = copy.deepcopy(data)
        shown = self.s.hide(data)
        self.assertEqual(data, before, 'the original is not touched')
        self.assertTrue(shown['profiles'][0]['proxy']['password'].startswith(stand_in.PREFIX))
        self.assertEqual((shown['profiles'][1]['proxy']['password'], shown['text'], shown['profiles'][0]['n']), ('', WORDS[0], 1.5))
        self.assertNotIn(WORDS[1], json.dumps(shown, ensure_ascii=False))
        self.assertEqual(self.s.open(shown), data)
        self.assertEqual(self.s.hide(shown), shown, 'a stand-in gets none of its own')

    def test_the_same_password_has_the_same_one_and_another_key_another_one(self):
        self.assertEqual(self.s.of('a'), self.s.of('a'))
        self.assertNotEqual(self.s.of('a'), self.s.of('b'))
        self.assertNotEqual(self.s.of('a'), stand_in.StandIns(b'other key', list).of('a'))
        self.assertEqual(self.s.of('a'), stand_in.StandIns(b'key', list).of('a'))

    def test_after_a_restart_it_is_found_in_what_is_stored(self):
        old = stand_in.StandIns(b'key', list).of(WORDS[0])
        with self.assertRaises(stand_in.Unknown):
            self.s.open({'password': old})
        self.stored = [[{'proxy': {'password': WORDS[0]}}]]
        self.assertEqual(self.s.open({'password': old}), {'password': WORDS[0]})

    def test_what_was_typed_passes_through(self):
        self.assertEqual(self.s.open({'password': 'typed', 'x': [1, 'gckept:is only a word here']}), {'password': 'typed', 'x': [1, 'gckept:is only a word here']})
        self.assertEqual(self.s.open(b'a stream'), b'a stream')

    def test_strange_values(self):
        for value in ({'password': 5}, {'password': None}, {'password': ['a']}, {'password': {'password': 'a'}}, {}, [], 'x', None):
            self.assertEqual(self.s.open(self.s.hide(value)), value)
        self.assertEqual(self.s.open(self.s.hide({'password': '\ud800'})), {'password': '\ud800'})


class InTheServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = h.Server(profiles=[h.profile('p-1', proxy=proxied(1, WORDS[0])), h.profile('p-2', proxy=proxied(2, WORDS[1])), h.profile('p-3')],
                         proxies=[pooled(1, WORDS[0]), pooled(9, WORDS[2]), pooled(10, '', user='')])
        cls.addClassCleanup(cls.s.close)
        cls.cookie = {'Cookie': cls.s.raw('GET', '/?gc_token=' + h.TOKEN, token=None)[1]['set-cookie'].split(';')[0]}

    def page(self, method, path, body=None):
        """As the dashboard asks: with its session, without the token.  No answer to it ever holds a password."""
        status, _headers, data = self.s.raw(method, path, body, token=None, headers=self.cookie)
        for word in self.words():
            self.assertNotIn(json.dumps(word)[1:-1].encode(), data, path)
            self.assertNotIn(word.encode('utf-8'), data, path)
        return status, json.loads(data)

    def words(self):
        return WORDS

    def profile(self, pid):
        """As it is stored: scripts with the token get what is there."""
        return next(p for p in self.s.call('GET', '/api/profiles')[1]['profiles'] if p['id'] == pid)

    def pool(self):
        return {px['ip'].rsplit('.', 1)[1]: px for px in self.s.call('GET', '/api/proxies')[1]['proxies']}

    def seen(self, pid):
        return next(p for p in self.page('GET', '/api/profiles')[1]['profiles'] if p['id'] == pid)

    def test_no_answer_to_the_dashboard_holds_a_password(self):
        one, two = self.seen('p-1'), self.seen('p-2')
        self.assertTrue(one['proxy']['password'].startswith('gckept:') and two['proxy']['password'].startswith('gckept:'))
        pool = self.page('GET', '/api/proxies')[1]['proxies']
        self.assertEqual([px['password'][:7] for px in pool][-1:], [''])
        self.assertEqual(next(px for px in pool if px['id'] == 'px-1')['password'], one['proxy']['password'], 'the same password: the dashboard can see that')
        for path in ('/api/profiles/active', '/api/system/report', '/api/activity', '/api/profiles/leftovers', '/api/profile/prepare-cli?id=p-1'):
            self.assertEqual(self.page('GET', path)[0], 200, path)
        self.assertEqual(self.page('POST', '/api/profiles/update', {'upsert': [dict(self.seen('p-3'), notes='x')]})[0], 200)

    def test_saving_what_was_shown_keeps_the_password(self):
        one = self.seen('p-2')
        self.assertEqual(self.page('POST', '/api/profiles/update', {'upsert': [dict(one, name='Another name')]})[0], 200)
        self.assertEqual((self.profile('p-2')['name'], self.profile('p-2')['proxy']['password']), ('Another name', WORDS[1]))
        everything = self.page('GET', '/api/profiles')[1]
        self.assertEqual(self.page('POST', '/api/profiles/save', {'profiles': everything['profiles']})[0], 200)
        self.assertEqual(self.profile('p-2')['proxy']['password'], WORDS[1])
        self.assertNotIn('gckept', self.s.file('profiles.json'))

    def test_the_stand_in_of_a_saved_proxy_goes_into_a_profile(self):
        px = next(px for px in self.page('GET', '/api/proxies')[1]['proxies'] if px['id'] == 'px-9')
        self.assertEqual(self.page('POST', '/api/profiles/update', {'upsert': [dict(self.seen('p-3'), proxy=dict(px, enabled=True))]})[0], 200)
        self.assertEqual(self.profile('p-3')['proxy']['password'], WORDS[2])
        self.assertEqual(self.page('POST', '/api/proxies/update', {'upsert': [dict(px, type='HTTP')]})[0], 200)
        self.assertEqual((self.pool()['9']['type'], self.pool()['9']['password']), ('HTTP', WORDS[2]))
        self.assertNotIn('gckept', self.s.file('proxies.json'))

    def test_one_that_is_not_known_changes_nothing(self):
        before = self.s.file('profiles.json')
        wrong = dict(self.seen('p-1'), proxy=proxied(1, 'gckept:' + '0' * 32))
        status, answer = self.page('POST', '/api/profiles/update', {'upsert': [wrong]})
        self.assertEqual(status, 409)
        self.assertIn('Type it in again', answer['error'])
        self.assertEqual(self.s.file('profiles.json'), before)

    def test_an_open_page_goes_on_after_a_restart(self):
        with h.Server(profiles=[h.profile('p-1', proxy=proxied(1, WORDS[0]))]) as s:
            cookie = {'Cookie': s.raw('GET', '/?gc_token=' + h.TOKEN, token=None)[1]['set-cookie'].split(';')[0]}
            shown = json.loads(s.raw('GET', '/api/profiles', token=None, headers=cookie)[2])['profiles'][0]
            s.stop()
            s.start()
            self.assertEqual(s.raw('POST', '/api/profiles/update', {'upsert': [dict(shown, name='Later')]}, token=None, headers=cookie)[0], 200)
            stored = s.call('GET', '/api/profiles')[1]['profiles'][0]
            self.assertEqual((stored['name'], stored['proxy']['password']), ('Later', WORDS[0]))

    def test_the_password_itself_only_when_somebody_wants_to_see_it(self):
        kept = self.seen('p-1')['proxy']['password']
        self.assertEqual(json.loads(self.s.raw('POST', '/api/proxy/password', {'password': kept}, token=None, headers=self.cookie)[2]), {'plain': WORDS[0]})
        self.assertEqual(self.page('POST', '/api/proxy/password', {'password': 'gckept:nothing'})[0], 409)
        self.assertEqual(self.page('POST', '/api/proxy/password', {})[0], 400)
        self.assertEqual(self.s.raw('POST', '/api/proxy/password', {'password': kept}, token=None)[0], 401)
        with mock.patch.object(server.secure_store, 'is_protected', lambda v: True):
            with self.assertRaises(server.api.ApiError) as refused:
                server.api.api_proxy_password(None, {'password': 'sealed'})
        self.assertIn('another Windows user', str(refused.exception))

    def test_deep_and_broken_requests(self):
        deep = '{"upsert": ' + '[' * 700 + ']' * 700 + '}'
        status, _h, data = self.s.raw('POST', '/api/profiles/update', deep, token=None, headers=dict(self.cookie, **{'Content-Type': 'application/json'}))
        self.assertEqual(status, 400, data)


class AddingProxies(unittest.TestCase):
    def test_new_ones_known_ones_and_changed_ones(self):
        with h.Server(proxies=[pooled(1, 'old', location='Berlin, Germany', latency=80), pooled(2, 'two')]) as s:
            new = lambda n, word='', user='bob', kind='SOCKS5', guessed=True: {'type': kind, 'ip': f'203.0.113.{n}', 'port': '1080', 'username': user, 'password': word, 'guessed': guessed}
            add = lambda *found: (lambda a: (a[0], tuple(a[1].get(k) for k in ('fresh', 'same', 'updated')), a[1].get('proxies')))(s.call('POST', '/api/proxies/add', {'proxies': list(found)}))
            status, count, pool = add(new(3, 'three'), new(4, user=''))
            self.assertEqual((status, count, [px['ip'][-1] for px in pool]), (200, (2, 0, 0), ['1', '2', '3', '4']))
            self.assertEqual({k: pool[2][k] for k in ('type', 'username', 'password')}, {'type': 'SOCKS5', 'username': 'bob', 'password': 'three'})
            self.assertNotIn('guessed', pool[2])
            self.assertEqual(len({px['id'] for px in pool}), 4)
            self.assertEqual(add(new(1, 'old'), new(2))[1], (0, 2, 0), 'nothing new: a missing password takes none away')
            status, count, pool = add(new(1, 'new'), new(1, 'newer'), new(2, kind='HTTP'), new(2, kind='HTTP', guessed=False))
            self.assertEqual(count, (0, 4, 2))
            self.assertEqual((pool[0]['password'], pool[0]['location'], pool[0]['id'], pool[1]['type'], pool[1]['password']), ('newer', 'Berlin, Germany', 'px-1', 'HTTP', 'two'))
            self.assertEqual(add(new(1, 'x', user='eve'))[1], (1, 0, 0), 'another customer of the same proxy')
            self.assertEqual(add(new(7), new(7, 'later'))[1], (1, 1, 0), 'twice in one list')
            before = s.file('proxies.json')
            self.assertEqual(s.call('POST', '/api/proxies/add', {'proxies': [new(8), dict(new(9), port='99999')]})[0], 400)
            self.assertEqual(s.call('POST', '/api/proxies/add', {'proxies': 'x'})[0], 400)
            self.assertEqual(s.file('proxies.json'), before)

    def test_export(self):
        with h.Server(proxies=[pooled(1, 'p@ss:word'), pooled(2, '', user=''), pooled(3, 'x', type='HTTP')]) as s:
            status, answer = s.call('POST', '/api/proxies/export', {'ids': ['px-1', 'px-2']})
            self.assertEqual((status, answer), (200, {'count': 2, 'text': 'socks5://bob:p%40ss%3Aword@203.0.113.1:1080\r\nsocks5://203.0.113.2:1080\r\n'}))
            self.assertEqual(s.call('POST', '/api/proxies/export', {'ids': []})[0], 400)
        with mock.patch.object(server.secure_store, 'is_protected', lambda v: v == 'sealed'):
            self.assertEqual(server.api._proxy_line(pooled(1, 'sealed')), 'socks5://203.0.113.1:1080', 'half a login is of no use to anybody')


class BackupFiles(unittest.TestCase):
    def test_a_backup_without_and_with_passwords(self):
        with h.Server(profiles=[h.profile('p-1', proxy=proxied(1, WORDS[0]), notes='mine'), h.profile('p-2', throwAway=True)], proxies=[pooled(9, WORDS[2])]) as s:
            s.call('POST', '/api/templates/save', {'template': {'name': 'Shops', 'group': 'g'}})
            plain = json.loads(s.call('POST', '/api/backup', {})[1]['file'])
            self.assertEqual((plain['ghostcoreBackup'], plain['passwords'], [p['id'] for p in plain['profiles']], [t['name'] for t in plain['templates']]), (2, False, ['p-1'], ['Shops']))
            self.assertRegex(plain['created'], r'^20\d\d-\d\d-\d\dT[\d:.]{12}Z$')
            self.assertEqual((plain['profiles'][0]['proxy']['password'], plain['proxies'][0]['password'], plain['profiles'][0]['notes']), ('', '', 'mine'))
            self.assertNotIn('status', plain['profiles'][0])
            self.assertEqual(s.call('POST', '/api/backup', {'filePassword': 'short'})[0], 400)
            sealed = json.loads(s.call('POST', '/api/backup', {'filePassword': 'correct horse'})[1]['file'])
            self.assertEqual(set(sealed), {'ghostcoreBackup', 'encrypted', 'rounds', 'salt', 'iv', 'data'})
            status, answer = s.call('POST', '/api/backup/open', {'file': sealed, 'filePassword': 'correct horse'})
            inside = answer['content']
            self.assertEqual((status, inside['passwords'], inside['profiles'][0]['proxy']['password'], inside['proxies'][0]['password']), (200, True, WORDS[0], WORDS[2]))
            status, answer = s.call('POST', '/api/backup/open', {'file': sealed, 'filePassword': 'wrong horse'})
            self.assertEqual((status, answer['error']), (400, 'The password is wrong, or the file is damaged.'))
            self.assertEqual(s.call('POST', '/api/backup/open', {'file': {}, 'filePassword': 'x'})[0], 400)
            # what the dashboard gets from an opened backup has stand-ins, and they are good for saving
            cookie = {'Cookie': s.raw('GET', '/?gc_token=' + h.TOKEN, token=None)[1]['set-cookie'].split(';')[0]}
            s.call('POST', '/api/profiles/delete', {'ids': ['p-1'], 'erase': False})
            _status, _headers, data = s.raw('POST', '/api/backup/open', {'file': sealed, 'filePassword': 'correct horse'}, token=None, headers=cookie)
            self.assertNotIn(WORDS[0].encode(), data)
            again = json.loads(data)['content']['profiles']
            self.assertEqual(s.raw('POST', '/api/profiles/update', {'upsert': again}, token=None, headers=cookie)[0], 200)
            self.assertEqual(next(p for p in s.call('GET', '/api/profiles')[1]['profiles'] if p['id'] == 'p-1')['proxy']['password'], WORDS[0])


class SealedFiles(unittest.TestCase):
    """sealed_file.py: the format, and that nothing passes that was changed."""
    CONTENT = {'profiles': [{'name': 'Grüße ✓ 😀', 'n': [1, 2.5, None, True]}], 'text': 'x' * 5000}

    def test_there_and_back(self):
        salt = sealed_file.new_salt()
        key = sealed_file.key_of('correct horse', salt, 1000)
        file = json.loads(json.dumps(sealed_file.seal(self.CONTENT, key, salt, 1000)))
        self.assertEqual(sealed_file.unseal(file, 'correct horse'), self.CONTENT)
        self.assertEqual(sealed_file.unseal(file, key=key), self.CONTENT)
        self.assertNotEqual(file['data'], sealed_file.seal(self.CONTENT, key, salt, 1000)['data'], 'a new nonce every time')
        self.assertNotIn('x' * 50, json.dumps(file))

    def test_a_file_the_dashboard_made_before_is_opened(self):
        """Made by the page itself (WebCrypto) until this version."""
        old = {'ghostcoreBackup': 2, 'encrypted': True, 'rounds': 1000, 'salt': 'AAECAwQFBgcICQoLDA0ODw==', 'iv': 'AAECAwQFBgcICQoL', 'data': 'TDTqQqj5W5tORpQJ5UuooLvWYXKNaTB384k/ccHRXPjXhpe0gQH7GRs20j/uSpfU6IFoEY3koo16Kz0ya/wYgGKENx+Gy0zlF8GgAR0='}
        self.assertEqual(sealed_file.unseal(old, 'pässword ✓'), {'profiles': [{'id': 'p-1', 'name': 'Größe ✓'}], 'proxies': []})

    def test_whatever_is_changed_is_noticed(self):
        salt = sealed_file.new_salt()
        good = sealed_file.seal(self.CONTENT, sealed_file.key_of('w', salt, 10), salt, 10)
        other = lambda text: ('B' if text[5] == 'A' else 'A').join((text[:5], text[6:]))
        for change in ({'data': other(good['data'])}, {'iv': other(good['iv'])}, {'salt': other(good['salt'])}, {'rounds': 11}, {'data': good['data'][:-24]}, {'data': ''}, {'data': 'AAAA'}):
            with self.assertRaises(sealed_file.SealError, msg=change) as e:
                sealed_file.unseal({**good, **change}, 'w')
            self.assertIn('password is wrong', str(e.exception))
        for broken in (None, [], 'x', {}, {**good, 'rounds': 0}, {**good, 'rounds': 10 ** 9}, {**good, 'rounds': 'many'}, {**good, 'iv': 'AAAA'}, {**good, 'salt': ''}, {**good, 'data': '%%%'}, {**good, 'encrypted': False}):
            with self.assertRaises(sealed_file.SealError, msg=broken) as e:
                sealed_file.unseal(broken, 'w')
            self.assertIn('not an encrypted', str(e.exception))

    def test_a_pc_that_cannot_encrypt_says_so(self):
        with mock.patch.multiple(sealed_file, _way=None, _works=lambda way: False):
            self.assertEqual(sealed_file.available(), '')
            with self.assertRaises(sealed_file.SealError) as e:
                sealed_file.seal({}, bytes(32), bytes(16))
            self.assertIn('no encryption', str(e.exception))
        self.assertIn(sealed_file.available(), ('Windows', 'OpenSSL'))

    def test_a_file_that_cannot_be_opened_again_is_not_given_out(self):
        with mock.patch.object(sealed_file, 'decrypt', lambda *a: b'something else'):
            with self.assertRaises(sealed_file.SealError):
                sealed_file.seal({}, bytes(32), bytes(16))


if __name__ == '__main__':
    unittest.main()

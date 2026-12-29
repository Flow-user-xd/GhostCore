"""Tokens with limited rights for scripts (script_access.py).

Run: python -m unittest tests.test_script_access -v"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import script_access  # noqa: E402
import server  # noqa: E402
import server_harness as h  # noqa: E402
import store  # noqa: E402

PROXY = {'enabled': True, 'type': 'SOCKS5', 'ip': '203.0.113.5', 'port': '1080', 'username': 'bob', 'password': 'pw-secret'}


class Tokens(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix='gc_tokens_')
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.path = os.path.join(self.folder, 'script_tokens.json')
        self.a = script_access.ScriptAccess(self.path)

    def test_made_used_and_taken_back(self):
        run, drive = self.a.add('Morning start', 'run'), self.a.add('Tests', 'drive')
        self.assertTrue(run.startswith('gcs_') and len(run) > 40 and run != drive)
        self.assertEqual((self.a.right_of(run), self.a.right_of(drive)), ('run', 'drive'))
        for wrong in ('', None, 'gcs_', 'gcs_x', run + 'x', run[:-1], run.upper(), 'gc2_' + run[4:], 'ü'):
            self.assertEqual(self.a.right_of(wrong), '', wrong)
        with open(self.path, encoding='utf-8') as f:
            text = f.read()
        self.assertNotIn(run, text)
        self.assertNotIn(run[4:20], text)
        self.assertNotIn('hash', self.a.all()[0])
        store._REGISTRY.clear()
        new = script_access.ScriptAccess(self.path)
        self.assertEqual(new.right_of(run), 'run', 'also after a new start')
        self.assertTrue(new.remove(new.all()[0]['id']))
        self.assertEqual((new.right_of(run), new.right_of(drive), [t['name'] for t in new.all()]), ('', 'drive', ['Tests']))
        self.assertFalse(new.remove('tok-nothing'))

    def test_what_is_refused(self):
        self.a.add('One', 'run')
        for name, right, why in (('', 'run', 'a name'), ('one', 'run', 'already'), ('Two', 'all', 'what the script may do'), ('Two', None, 'what the script may do')):
            with self.assertRaises(ValueError) as e:
                self.a.add(name, right)
            self.assertIn(why, str(e.exception))
        with mock.patch.object(script_access, 'MOST', 1), self.assertRaises(ValueError):
            self.a.add('Two', 'run')

    def test_last_use_is_noted_once_an_hour(self):
        token, now = self.a.add('One', 'run'), [2_000_000_000]
        with mock.patch.object(script_access.time, 'time', lambda: now[0]):
            self.a.right_of(token)
            self.assertEqual(self.a.all()[0]['used'], now[0])
            now[0] += 600
            self.a.right_of(token)
            self.assertEqual(self.a.all()[0]['used'], now[0] - 600)
            now[0] += 3600
            self.a.right_of(token)
            self.assertEqual(self.a.all()[0]['used'], now[0])

    def test_a_broken_file_opens_nothing(self):
        for text in ('{', '{"a": 1}', '[1, {}, {"id": "x", "hash": "", "right": "run"}, {"id": "x", "hash": "%s", "right": "all"}]' % ('0' * 64)):
            with open(self.path, 'w', encoding='utf-8') as f:
                f.write(text)
            store._REGISTRY.clear()
            a = script_access.ScriptAccess(self.path)
            self.assertEqual((a.all(), a.right_of('gcs_x')), ([], ''), text)


class InTheServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = h.Server(profiles=[h.profile('p-1', 'One', PROXY, group='Shops', notes='private'), h.profile('p-2', 'Two', automationPort=True)], proxies=[dict(PROXY, id='px-1')])
        cls.addClassCleanup(cls.s.close)
        cls.tokens = {right: cls.s.call('POST', '/api/scripts/add', {'name': right, 'right': right})[1]['token'] for right in ('run', 'drive')}

    def ask(self, right, method, path, body=None):
        return self.s.call(method, path, body, token=self.tokens[right])

    def test_it_sees_names_and_what_is_open(self):
        for right in ('run', 'drive'):
            status, answer = self.ask(right, 'GET', '/api/profiles')
            self.assertEqual((status, answer['profiles'][0]), (200, {'id': 'p-1', 'name': 'One', 'group': 'Shops', 'status': 'stopped'}))
            status, answer = self.ask(right, 'GET', '/api/profiles/active')
            self.assertEqual((status, set(answer)), (200, {'activePids', 'launching', 'errors', 'revision'}))
            self.assertEqual(self.ask(right, 'GET', '/api/version')[0], 200)

    def test_everything_else_is_closed(self):
        """Every address there is, also one that is added later."""
        allowed = {('GET', p) for p in server.api.LIMITED_ROUTES['GET']} | {('POST', p) for p in server.api.LIMITED_ROUTES['POST']}
        self.assertEqual(allowed, {('GET', '/api/version'), ('GET', '/api/profiles'), ('GET', '/api/profiles/active'), ('POST', '/api/profiles/launch'), ('POST', '/api/profiles/stop')})
        for method, routes in (('GET', server.api.GET_ROUTES), ('POST', server.api.POST_ROUTES), ('POST', server.api.RAW_ROUTES)):
            for path in routes:
                if (method, path) not in allowed:
                    status, answer = self.ask('drive', method, path, None if method == 'GET' else {})
                    self.assertEqual((status, 'may only see, start and stop' in answer['error']), (403, True), path)
        for path in ('/app.js', '/profiles.json', '/ghostcore.token', '/nothing'):
            self.assertEqual(self.ask('run', 'GET', path)[0], 403, path)
        self.assertEqual(self.s.raw('GET', '/', token=self.tokens['run'])[0], 401)
        self.assertEqual(self.s.raw('HEAD', '/api/profiles', token=self.tokens['run'])[0], 403)

    def test_an_automation_port_only_for_the_one_that_may(self):
        status, answer = self.ask('run', 'POST', '/api/profiles/launch', {'id': 'p-1', 'automation': True})
        self.assertEqual((status, 'automation port' in answer['error']), (403, True))
        opened = []

        def launch(req, data):
            opened.append(data)
            return {'success': True, 'pid': 'Port 9222', 'port': 9222, 'wsEndpoint': 'http://127.0.0.1:9222', 'userDataDir': 'C:/Users/me'}
        with mock.patch.object(server.api, 'api_launch', launch):
            got = {right: server.api.limited_launch(mock.Mock(limited=right), {'id': 'p-2', 'automation': right == 'drive', 'accept': ['killswitch'], 'front': True}) for right in ('run', 'drive')}
        self.assertEqual(got, {'run': {'success': True}, 'drive': {'success': True, 'port': 9222, 'wsEndpoint': 'http://127.0.0.1:9222'}})
        self.assertEqual(opened, [{'id': 'p-2', 'automation': False, 'password': None}, {'id': 'p-2', 'automation': True, 'password': None}], 'a yes comes from the person, never from such a script')

    def test_making_and_taking_back(self):
        status, answer = self.s.call('POST', '/api/scripts/add', {'name': '  a\nb ', 'right': 'run'})
        self.assertEqual((status, answer['tokens'][-1]['name']), (200, 'a b'))
        self.assertEqual(self.s.call('GET', '/api/profiles', token=answer['token'])[0], 200)
        shown = json.dumps(self.s.call('GET', '/api/scripts')[1])
        self.assertNotIn(answer['token'][4:], shown)
        self.assertEqual(self.s.call('POST', '/api/scripts/remove', {'id': answer['tokens'][-1]['id']})[0], 200)
        self.assertEqual(self.s.call('GET', '/api/profiles', token=answer['token'])[0], 401)
        self.assertEqual(self.s.call('POST', '/api/scripts/remove', {'id': 'x'})[0], 404)
        self.assertEqual(self.s.call('POST', '/api/scripts/add', {'name': 'x', 'right': 'everything'})[0], 400)
        self.assertNotIn(answer['token'][4:], self.s.file('ghostcore.log'))


if __name__ == '__main__':
    unittest.main()

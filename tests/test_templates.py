"""Templates for new profiles (templates.json): what gets in, what does not, and that they survive.  Run: python -m unittest tests.test_templates -v"""
import json
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
import profile_rules  # noqa: E402
import server  # noqa: E402
from server_harness import Server, profile  # noqa: E402

FULL = {'name': 'Shops Germany', 'machine': profile_rules.CATEGORIES[0], 'proxy': 'free', 'country': 'DE', 'languages': 'de-DE,de', 'webrtc': 'Chrome', 'startUrl': 'https://example.com/shop',
        'extensions': ['C:\\Tools\\one', 'D:\\two.crx'], 'group': 'Shops', 'keepCache': False, 'throwAway': True, 'saver': {'video': True}}
PLAIN = {'machine': '', 'proxy': 'none', 'country': '', 'languages': '', 'webrtc': 'Engine', 'startUrl': '', 'extensions': [], 'group': '', 'keepCache': True, 'throwAway': False, 'saver': {}}


class WhatGetsIn(unittest.TestCase):
    def test_everything_that_is_known(self):
        t = server.api_input._checked_template(FULL)
        self.assertRegex(t.pop('id'), r'^tpl-[0-9a-f]{12}$')
        self.assertEqual(t, dict(FULL, languages='de-DE,de;q=0.9'))

    def test_only_a_name_is_needed(self):
        t = server.api_input._checked_template({'name': '  Every \t day\x00 '})
        self.assertEqual({k: v for k, v in t.items() if k != 'id'}, dict(PLAIN, name='Every day'))

    def test_nothing_else_gets_in(self):
        t = server.api_input._checked_template({'name': 'x', 'proxy': 'socks5://a:b@c', 'country': 'DE', 'machine': 'Mac', 'webrtc': 5, 'throwAway': 'yes', 'keepCache': None, 'password': 'p', 'id': '../../x', 'automationPort': True})
        self.assertRegex(t.pop('id'), r'^tpl-')
        self.assertEqual(t, dict(PLAIN, name='x'), 'a country belongs to a proxy, an open door to nothing here')

    def test_what_cannot_be_used_is_said(self):
        for more, part in (({'name': ' '}, 'needs a name'), ({'startUrl': 'example.com'}, 'full address'), ({'startUrl': 'javascript:alert(1)'}, 'full address'), ({'startUrl': 'file:///C:/'}, 'full address'),
                           ({'languages': 'German'}, 'list of languages'), ({'languages': 'de,,en'}, 'list of languages'), ({'extensions': 'C:\\x'}, 'damaged'), ({'extensions': [1]}, 'damaged'),
                           ({'extensions': ['C:\\a,b']}, 'comma'), ({'extensions': [f'C:\\{n}' for n in range(51)]}, '50 extensions')):
            with self.assertRaises(server.api.ApiError) as wrong:
                server.api_input._checked_template(dict({'name': 'x'}, **more))
            self.assertIn(part, str(wrong.exception), more)


class Stored(unittest.TestCase):
    def save(self, s, **t):
        return s.call('POST', '/api/templates/save', {'template': t})

    def test_new_changed_deleted_and_after_a_restart(self):
        with Server(profiles=[profile('p-1')]) as s:
            self.assertEqual(s.call('GET', '/api/templates')[1], {'templates': []})
            before = s.call('GET', '/api/profiles/active')[1]['revision']
            status, answer = self.save(s, **FULL)
            self.assertEqual((status, len(answer['templates']), answer['templates'][0]['id']), (200, 1, answer['id']))
            self.assertGreater(s.call('GET', '/api/profiles/active')[1]['revision'], before, 'another window looks again')
            self.save(s, name='Second')
            status, changed = self.save(s, **dict(FULL, id=answer['id'], name='Shops Austria', country='AT'))
            self.assertEqual([(t['name'], t['country']) for t in changed['templates']], [('Shops Austria', 'AT'), ('Second', '')], 'changed where it stands, not added')
            s.stop()
            s.start()
            self.assertEqual(s.call('GET', '/api/templates')[1]['templates'], changed['templates'])
            left = s.call('POST', '/api/templates/delete', {'id': answer['id']})[1]['templates']
            self.assertEqual([t['name'] for t in left], ['Second'])
            self.assertEqual([p['id'] for p in s.call('GET', '/api/profiles')[1]['profiles']], ['p-1'])

    def test_two_with_one_name_and_requests_without_sense(self):
        with Server(profiles=[]) as s:
            first = self.save(s, name='Shops')[1]
            status, answer = self.save(s, name='SHOPS')
            self.assertEqual(status, 409)
            self.assertIn('already a template called "SHOPS"', answer['error'])
            self.assertEqual(self.save(s, id=first['id'], name='SHOPS')[0], 200, 'its own name may be written differently')
            for body in ({}, {'template': None}, {'template': []}, {'template': 'x'}):
                self.assertEqual(s.call('POST', '/api/templates/save', body)[0], 400, body)
            self.assertEqual(len(s.call('GET', '/api/templates')[1]['templates']), 1)

    def test_a_file_changed_by_hand(self):
        with Server(profiles=[], start=False) as s:
            with open(os.path.join(s.app, 'templates.json'), 'w', encoding='utf-8') as f:
                json.dump([dict(FULL, id='tpl-1', evil=1), {'name': ''}, 'x', None, 7, {'name': 'ok', 'id': 'tpl-2'}], f)
            s.start()
            found = s.call('GET', '/api/templates')[1]['templates']
            self.assertEqual([(t['id'], t['name']) for t in found], [('tpl-1', 'Shops Germany'), ('tpl-2', 'ok')])
            self.assertNotIn('evil', found[0])

    def test_nobody_gets_them_without_a_login_and_never_as_a_file(self):
        with Server(profiles=[]) as s:
            self.save(s, **FULL)
            for path in ('/templates.json', '/backups/x', '/./templates.json'):
                self.assertIn(s.raw('GET', path)[0], (403, 404), path)
            self.assertEqual(s.call('GET', '/api/templates', token=False)[0], 401)
            self.assertEqual(s.call('POST', '/api/templates/save', {'template': {'name': 'x'}}, token=False)[0], 401)


if __name__ == '__main__':
    unittest.main()

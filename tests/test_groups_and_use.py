"""Groups, notes and "last used": what the server stores of them, and when a profile counts as used.
Run: python -m unittest discover -s tests -v"""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
import activity  # noqa: E402
import report  # noqa: E402
import server_harness as h  # noqa: E402


class LastUse(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.folder.name, 'activity.json')
        self.addCleanup(self.folder.cleanup)

    def at(self, seconds):
        return mock.patch('activity.time.time', lambda: seconds)

    def test_opened_closed_and_opened_again(self):
        a = activity.Activity(self.path)
        with self.at(1_800_000_000):
            a.opened('p-1')
        self.assertEqual(a.all_used(), {'p-1': 1_800_000_000})
        with self.at(1_800_000_500):
            a.closed('p-1')
        self.assertEqual(a.all_used(), {'p-1': 1_800_000_500}, 'the end counts, not the start')
        a.save()
        b = activity.Activity(self.path)
        self.assertEqual(b.all_used(), {'p-1': 1_800_000_500}, 'it survives a restart')
        with self.at(1_800_000_900):
            b.opened('p-1')
        self.assertEqual(b.all_used(), {'p-1': 1_800_000_900})
        with open(self.path, encoding='utf-8') as f:
            self.assertEqual(json.load(f)['used'], {'p-1': {'opened': 1_800_000_900, 'closed': 0, 'times': 2}})

    def test_a_browser_that_was_never_opened_here_is_not_noted_when_it_closes(self):
        a = activity.Activity(self.path)
        a.closed('p-9')
        self.assertEqual(a.all_used(), {})

    def test_deleted_profiles_are_forgotten(self):
        a = activity.Activity(self.path)
        for name in ('p-1', 'p-2', 'p-3'):
            a.opened(name)
        a.forget(['p-1'])
        self.assertEqual(set(a.all_used()), {'p-2', 'p-3'})
        a.keep_only(['p-3'])
        self.assertEqual(set(activity.Activity(self.path).all_used()), {'p-3'})

    def test_a_file_without_it_and_one_with_nonsense(self):
        for used in (None, [], 'x', {'p-1': 5, 'p-2': {'opened': 'today'}, 'p-3': {'opened': -4}, 'p-4': {'opened': 1_800_000_000, 'closed': 'x'}}):
            with open(self.path, 'w', encoding='utf-8') as f:
                json.dump({'profiles': {}, **({} if used is None else {'used': used})}, f)
            self.assertEqual(activity.Activity(self.path).all_used(), {'p-4': 1_800_000_000} if isinstance(used, dict) else {}, used)


class OnTheServer(unittest.TestCase):
    def test_groups_and_notes_are_cleaned_and_kept(self):
        family = '\U0001F468\u200d\U0001F469\u200d\U0001F467'
        with h.Server(profiles=[h.profile('p-1'), h.profile('p-2', group='Old', notes='kept')]) as s:
            def store(**more):
                status, answer = s.call('POST', '/api/profiles/update', {'upsert': [h.profile('p-1', **more)]})
                self.assertEqual(status, 200, answer)
                return next(p for p in answer['profiles'] if p['id'] == 'p-1')
            p = store(group='  Shops \t of\nBerlin ', notes='first line  \r\n\r\n  second,  with   spaces\x00\x07\r\n')
            self.assertEqual((p['group'], p['notes']), ('Shops of Berlin', 'first line\n\n  second,  with   spaces'))
            p = store(group='x' * 90, notes='y' * 9000)
            self.assertEqual((len(p['group']), len(p['notes'])), (60, 4000))
            p = store(group='Äpfel ' + family, notes='<img src=x onerror=alert(1)> “ ” ' + family)
            self.assertEqual((p['group'], p['notes']), ('Äpfel ' + family, '<img src=x onerror=alert(1)> “ ” ' + family), 'text is text: every language, and signs made of several')
            for nothing in ('', '   ', None, 5, ['a'], {'a': 1}):
                p = store(group=nothing, notes=nothing)
                self.assertFalse('group' in p or 'notes' in p, nothing)
            other = next(p for p in s.call('GET', '/api/profiles')[1]['profiles'] if p['id'] == 'p-2')
            self.assertEqual((other['group'], other['notes']), ('Old', 'kept'), 'the other profile was not touched')

    def test_half_a_character_does_not_break_the_file(self):
        with h.Server(profiles=[h.profile('p-1')]) as s:
            status, answer = s.call('POST', '/api/profiles/update', {'upsert': [h.profile('p-1', group='a\ud83d', notes='b\udc00c')]})
            self.assertEqual(status, 200)
            self.assertEqual((answer['profiles'][0]['group'], answer['profiles'][0]['notes']), ('a', 'b c'))

    def test_last_use_of_profiles_from_before_the_record(self):
        with h.Server(profiles=[h.profile('p-1'), h.profile('p-2'), h.profile('p-3')], start=False) as s:
            then = int(time.time()) - 5 * 86400
            for pid in ('p-1', 'p-3'):
                folder = os.path.join(s.tmp, 'GhostCoreProfiles', f'{pid}_{pid}')
                os.makedirs(folder)
                if pid == 'p-1':
                    with open(os.path.join(folder, 'Local State'), 'w', encoding='utf-8') as f:
                        f.write('{}')
                    os.utime(os.path.join(folder, 'Local State'), (then, then))
            s.start()
            used = s.call('GET', '/api/activity')[1]['used']
            self.assertEqual(used, {'p-1': then}, 'the browser\'s own file tells it; a folder without that file was never opened')
            folder = os.path.join(s.tmp, 'GhostCoreProfiles', 'p-2_p-2')
            os.makedirs(folder)
            with open(os.path.join(folder, 'Local State'), 'w', encoding='utf-8') as f:
                f.write('{}')
            for _ in range(100):                                       # (the record is written within the first seconds; on Windows a server that is stopped has no time for it)
                if os.path.exists(os.path.join(s.app, 'activity.json')):
                    break
                time.sleep(0.2)
            s.stop()
            s.start()
            self.assertEqual(s.call('GET', '/api/activity')[1]['used'], {'p-1': then}, 'a file from after the record began says nothing: the hidden browser for cookies writes it too')

    def test_a_start_and_a_stop_are_noted(self):
        h.need_browser()
        with h.Server(profiles=[h.profile('p-1'), h.profile('p-2')], browser=True) as s:
            before = int(time.time())
            self.assertEqual(s.call('GET', '/api/activity')[1]['used'], {})
            s.call('POST', '/api/profiles/launch', {'id': 'p-1'})
            s.wait_active(['p-1'])
            self.assertGreaterEqual(s.call('GET', '/api/activity')[1]['used']['p-1'], before)
            time.sleep(1.1)
            opened = s.call('GET', '/api/activity')[1]['used']['p-1']
            self.assertGreater(opened, before, 'as long as it is open it is used now')
            s.call('POST', '/api/profiles/stop', {'id': 'p-1'})
            closed = s.call('GET', '/api/activity')[1]['used']
            self.assertEqual(list(closed), ['p-1'])
            time.sleep(1.1)
            self.assertEqual(s.call('GET', '/api/activity')[1]['used'], closed, 'the time stands still afterwards')
            self.assertGreaterEqual(closed['p-1'], opened)
            s.call('POST', '/api/profiles/delete', {'ids': ['p-1'], 'erase': True})
            self.assertEqual(s.call('GET', '/api/activity')[1]['used'], {})


class InTheReport(unittest.TestCase):
    def test_the_report_masks_groups_and_notes(self):
        mask = report.Mask(report.known_secrets([h.profile('p-1', name='Shop Berlin', group='Customer Miller', notes='call Mrs Example\n\nroom 7b')], []))
        self.assertEqual(mask('"Shop Berlin" of Customer Miller failed; call Mrs Example in room 7b'), '"[profile 1]" of [group] failed; [notes] in [notes]')


if __name__ == '__main__':
    unittest.main()

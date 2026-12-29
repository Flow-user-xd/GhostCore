"""Opening and closing profiles by the clock (timetable.py), and over the dashboard's calls.

Run: python -m unittest tests.test_timetable -v"""
import datetime
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server  # noqa: E402
import server_harness as h  # noqa: E402
import timetable as tt  # noqa: E402

MONDAY = datetime.date(2026, 12, 28)


def at(clock, day=0):
    hour, minute = map(int, clock.split(':'))
    return datetime.datetime.combine(MONDAY + datetime.timedelta(days=day), datetime.time(hour, minute))


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='gc_time_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.t = tt.Timetable(os.path.join(self.dir, 'timetable.json'), server.api_input.is_valid_profile_id)
        self.profiles, self.open, self.did = [('a', 'Shops'), ('b', 'shops'), ('c', '')], set(), []

    def entry(self, now=None, **more):
        return self.t.save({'profiles': ['a'], 'days': [0, 1, 2, 3, 4], 'start': '09:00', 'stop': '17:00', **more}, now or at('06:00'))

    def tick(self, clock, day=0, t=None):
        """What happens at this moment."""
        self.did = []

        def start(pid, entry):
            self.did.append('+' + pid)
            self.open.add(pid)
            return True

        def stop(pid):
            self.did.append('-' + pid)
            self.open.discard(pid)
        (t or self.t).look(lambda: self.profiles, lambda pid: pid in self.open, start, stop, at(clock, day))
        return self.did


class Clock(Case):
    def test_a_day(self):
        self.entry()
        self.assertEqual([self.tick(c) for c in ('08:59', '09:00', '09:01', '16:59', '17:00', '17:01')], [[], ['+a'], [], [], ['-a'], []])
        self.assertEqual([self.tick('09:00', d) for d in (1, 5, 6)], [['+a'], ['-a'], []], 'at the weekend nothing opens, and what is still open from Friday is closed')

    def test_a_turn_that_was_missed(self):
        self.entry()
        self.assertEqual(self.tick('12:30'), ['+a'], 'the PC was off at nine')
        self.assertEqual(self.tick('17:30', 1), ['-a'], 'and off again when it should have closed it')
        self.t.save({'profiles': ['c'], 'days': [2], 'start': '09:00', 'stop': ''}, at('06:00'))
        self.assertEqual((self.tick('09:20', 2), self.tick('09:21', 2)), (['+a'], []), 'without an end it is not made up for hours later')
        self.assertEqual(self.tick('09:10', 9), ['+c'], 'a week later: what is open since then and wanted again just stays open')
        self.assertEqual(self.tick('17:00', 9), ['-a'])

    def test_what_the_person_does_counts(self):
        self.entry()
        self.tick('09:00')
        self.open.discard('a')                                    # closed by hand
        self.assertEqual((self.tick('09:01'), self.tick('17:00')), ([], []), 'it is not opened again, and nothing has to be closed')
        self.open.add('a')                                        # opened by hand the next day, before nine
        self.assertEqual((self.tick('09:00', 1), self.tick('17:00', 1)), ([], []), 'what somebody else opened is not closed')

    def test_after_a_new_start_of_ghostcore(self):
        self.entry()
        self.tick('09:00')
        again = tt.Timetable(os.path.join(self.dir, 'timetable.json'), server.api_input.is_valid_profile_id)
        self.assertEqual((self.tick('10:00', t=again), self.tick('17:00', t=again)), ([], ['-a']), 'it knows what it has opened')

    def test_past_midnight(self):
        self.entry(days=[0], start='22:00', stop='02:00')
        self.assertEqual((self.tick('22:00'), self.tick('01:59', 1), self.tick('02:00', 1), self.tick('22:00', 1)), (['+a'], [], ['-a'], []))

    def test_a_group(self):
        self.entry(profiles=['c'], group='SHOPS')
        self.assertEqual(self.tick('09:00'), ['+a', '+b'], 'who is in the group then; the ticks do not count')

    def test_two_entries_for_one_profile(self):
        self.entry(stop='12:00')
        self.entry(start='11:00', stop='15:00')
        self.assertEqual([self.tick(c) for c in ('09:00', '11:00', '12:00', '15:00')], [['+a'], [], [], ['-a']], 'it stays open as long as one of them wants it')

    def test_switched_off_or_changed_in_the_middle(self):
        one = self.entry()
        self.tick('09:00')
        self.t.save(dict(self.t.all()[0], on=False), at('10:00'))
        self.assertEqual((self.tick('10:01'), self.tick('17:00'), self.tick('09:00', 1)), ([], [], []), 'switched off: the open window is left alone')
        self.t.save(dict(self.t.all()[0], on=True), at('10:00', 1))
        self.assertEqual(self.tick('10:01', 1), [], 'switched on at ten, it begins the next morning')
        self.open.clear()
        self.assertEqual(self.tick('09:00', 2), ['+a'])
        self.t.save(dict(self.t.all()[0], stop='11:00'), at('10:00', 2))
        self.assertEqual((self.tick('10:59', 2), self.tick('11:00', 2)), ([], ['-a']), 'another end counts at once')
        self.t.remove(one)
        self.assertEqual((self.t.all(), self.tick('09:00', 3)), ([], []))

    def test_a_few_minutes_later(self):
        self.entry(spread=30)
        e = self.t._known()[0]
        begins = [tt.turn(e, MONDAY + datetime.timedelta(days=d))[0] for d in range(20)]
        late = [(b - datetime.datetime.combine(b.date(), datetime.time(9, 0))).total_seconds() for b in begins]
        self.assertTrue(all(0 <= x <= 1800 for x in late) and len(set(late)) > 15, late)
        self.assertEqual(tt.turn(e, MONDAY), tt.turn(e, MONDAY), 'the same all day long')
        begin, end = tt.turn(e, MONDAY)
        self.assertEqual(end - begin, datetime.timedelta(hours=8))

    def test_when_it_is_next(self):
        self.entry()
        when = lambda clock, day: datetime.datetime.fromtimestamp(self.t.all(at(clock, day))[0]['next'])
        self.assertEqual((when('08:00', 0), when('10:00', 0), when('10:00', 4)), (at('09:00'), at('09:00', 1), at('09:00', 7)))
        self.t.save(dict(self.t.all()[0], on=False), at('08:00'))
        self.assertIsNone(self.t.all(at('08:00'))[0]['next'])


class WhatGetsIn(Case):
    def test_what_is_refused(self):
        for words, more in (('time for the start', {'start': '25:00'}), ('time for the start', {'start': ''}), ('time for the end', {'stop': 'late'}), ('same time', {'stop': '9:00'}), ('one day', {'days': []}), ('one day', {'days': [9, '1']}),
                            ('one profile', {'profiles': []}), ('one profile', {'profiles': ['../x']}), ('one day', {'days': 'all'})):
            with self.assertRaises(tt.TimetableError) as problem:
                self.entry(**more)
            self.assertIn(words, str(problem.exception), more)
        self.assertEqual(self.t.all(), [])

    def test_the_stored_form(self):
        self.entry(name='  Morning \n check ', start='9:05', spread='999', days=[4, 0, 0], profiles=['a', 'a', 'b'], junk=1)
        e = self.t.all()[0]
        self.assertEqual({k: e[k] for k in e if k not in ('id', 'next')}, {'name': 'Morning check', 'profiles': ['a', 'b'], 'group': '', 'days': [0, 4], 'start': '09:05', 'stop': '17:00', 'spread': 120, 'on': True})
        self.t._store.write([{'id': 'x'}, 5, dict(e, start='x'), e], backups=False)
        self.assertEqual(len(self.t.all()), 1, 'what somebody broke in the file is left out')

    def test_an_erased_profile(self):
        self.entry()
        self.entry(profiles=['a', 'b'])
        self.entry(group='Shops')
        self.t.forget_profiles(['a'])
        self.assertEqual([(e['profiles'], e['group']) for e in self.t.all()], [(['b'], ''), ([], 'Shops')])


class InTheServer(unittest.TestCase):
    def test_over_the_api_and_with_a_real_browser(self):
        h.need_browser()
        with h.Server([h.profile('p-1', group='Shops'), h.profile('p-2')], browser=True) as s:
            status, answer = s.call('POST', '/api/timetable/save', {'entry': {'start': 'x'}})
            self.assertEqual((status, 'time for the start' in answer['error']), (400, True))
            now = datetime.datetime.now()
            if now.hour == 23 and now.minute > 50 or now.minute == 59:
                time.sleep(61)
                now = datetime.datetime.now()
            entry = {'group': 'shops', 'days': list(range(7)), 'start': (now - datetime.timedelta(hours=1)).strftime('%H:%M'), 'stop': (now + datetime.timedelta(hours=2)).strftime('%H:%M')}
            answer = s.call('POST', '/api/timetable/save', {'entry': entry})[1]
            self.assertEqual((len(answer['entries']), answer['entries'][0]['id']), (1, answer['id']))
            path = os.path.join(s.app, 'timetable.json')
            with open(path, encoding='utf-8') as f:
                text = f.read()
            self.assertRegex(text, r'"ran": "\d{4}')                       # (typed in the middle of its time: it begins the next day)
            with open(path, 'w', encoding='utf-8') as f:
                f.write(re.sub(r'"ran": "[^"]*"', '"ran": "2020-01-01"', text))
            s.wait_active({'p-1'})
            self.assertEqual(set(s.call('GET', '/api/profiles/active')[1]['activePids']), {'p-1'}, s.output()[-2000:])
            self.assertIn('[Timetable]', s.output())
            self.assertEqual([(e['group'], 'ran' in e) for e in json.loads(s.call('POST', '/api/backup', {})[1]['file'])['timetable']], [('shops', False)], 'it is part of a backup')
            def stored():
                with open(path, encoding='utf-8') as f:
                    return f.read()
            until = time.time() + 10
            while '"p-1"' not in stored() and time.time() < until:
                time.sleep(0.2)
            text = stored()
            self.assertIn('"p-1"', text, 'it remembers what it has opened')
            with open(path, 'w', encoding='utf-8') as f:                    # its time is over
                f.write(re.sub(r'"stop": "[^"]*"', '"stop": "%s"' % (now - datetime.timedelta(minutes=30)).strftime('%H:%M'), text))
            s.wait_active(set())
            self.assertEqual(s.call('GET', '/api/profiles/active')[1]['activePids'], {})
            self.assertEqual(s.call('POST', '/api/timetable/delete', {'id': answer['id']})[1]['entries'], [])


if __name__ == '__main__':
    unittest.main()

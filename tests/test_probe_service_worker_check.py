"""The probe's service-worker timing checks (added 2026-12-07 with fix 19).

Found by comparing the official CreepJS in an ordinary Chrome with a profile: a profile's service worker answered after about 8 s (CreepJS gives up after
4 s), an ordinary Chrome after 0.2 - 1.4 s.  The probe used to wait for `serviceWorker.ready` without a limit before its own 4 s timer started, so it
passed.  Measured with the real probe.js in Chrome for Testing 158 (fresh profile each time): untouched 15 ms, supervisor with fix 19 18 ms,
supervisor before fix 19 8031 ms.  These tests check the judging code with made-up reports (the browser side runs on the user's PC).
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import check_rules as check  # noqa: E402


class _Exp(dict):
    def __missing__(self, key):
        return 158 if key == 'chrome_major' else ['en-US', 'en']


SCOPE = '[object ServiceWorkerGlobalScope]'


def start(reply, cold=True, scope=SCOPE):
    return {'cold': cold, 'registerMs': 10, 'readyMs': max(11, reply - 1), 'replyMs': reply, 'scope': scope}


def judge(ghost_start, native_start=None):
    g = {'main': {}, 'ctx': {}}
    n = {'main': {}, 'ctx': {}}
    if ghost_start is not None:
        g['serviceStart'] = ghost_start
    if native_start is not None:
        n['serviceStart'] = native_start
    rows = check.evaluate(n, g, _Exp())
    return [(s, name, d) for s, name, d in rows if 'service worker' in name]


def statuses(rows):
    return {name: s for s, name, _ in rows if s in ('PASS', 'FAIL')}


class ServiceWorkerTiming(unittest.TestCase):
    def test_a_quick_first_start_passes_both(self):
        r = statuses(judge(start(18), start(15)))
        self.assertEqual(sorted(r.values()), ['PASS', 'PASS'])

    def test_the_late_start_of_the_old_supervisor_fails(self):
        rows = judge(start(8031), start(15))
        r = statuses(rows)
        late = [s for name, s in r.items() if 'about as soon as' in name]
        self.assertEqual(late, ['FAIL'])
        detail = [d for s, name, d in rows if s == 'FAIL'][0]
        self.assertIn('8031', detail)                      # the number is in the report, next to the untouched browser's
        self.assertIn('untouched browser: 15 ms', detail)

    def test_a_wait_of_two_seconds_fails(self):
        """The numbers of a real report: every other check passed that day, and this was one line of information among many."""
        self.assertIn('FAIL', statuses(judge(start(2051), start(20))).values())
        self.assertNotIn('FAIL', statuses(judge(start(2051), start(1400))).values())      # (a PC that is this slow by itself)
        self.assertNotIn('FAIL', statuses(judge(start(900), start(20))).values())

    def test_a_slow_but_normal_start_passes(self):
        """an untouched Chrome on a busy PC was seen at 1.0 - 1.4 s"""
        self.assertNotIn('FAIL', statuses(judge(start(1400), start(1000))).values())

    def test_exactly_the_limit_fails_and_just_below_passes(self):
        lim = check.SERVICE_START_LIMIT_MS
        self.assertEqual(lim, 3000)
        self.assertIn('FAIL', statuses(judge(start(lim))).values())
        self.assertNotIn('FAIL', statuses(judge(start(lim - 1))).values())

    def test_a_worker_that_already_existed_is_only_reported(self):
        rows = judge(start(8000, cold=False), start(15))
        self.assertNotIn('FAIL', [s for s, _, _ in rows])
        self.assertTrue(any(s == 'INFO' and 'not a first start' in name for s, name, _ in rows))

    def test_a_shared_worker_fallback_scope_fails(self):
        r = statuses(judge(start(20, scope='[object SharedWorkerGlobalScope]'), start(15)))
        self.assertEqual([s for name, s in r.items() if 'ServiceWorkerGlobalScope' in name], ['FAIL'])

    def test_a_report_without_timing_is_info_not_a_failure(self):
        rows = judge(None, None)
        self.assertEqual([s for s, _, _ in rows], ['INFO'])

    def test_the_untouched_browser_is_named_even_when_it_was_not_a_first_start(self):
        rows = judge(start(8031), start(30, cold=False))
        detail = [d for s, name, d in rows if s == 'FAIL'][0]
        self.assertIn('not a first start', detail)


if __name__ == '__main__':
    unittest.main()

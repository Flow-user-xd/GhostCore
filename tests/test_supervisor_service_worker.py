"""A held service worker gets its settings and its go-ahead in one burst, and nobody waits for an answer before that (cdp_supervisor.CdpSupervisor._on_attached).

What was found (2026-12-07, official CreepJS in an ordinary Chrome vs a GhostCore profile on the same PC; reproduced in the cloud with the real CreepJS
files served locally and Chrome for Testing 158.0.8127.88 with the supervisor attached):
  * CreepJS asks a service worker first and gives up after 4 s.  Ordinary Chrome answered in 0.2 - 1.4 s (ServiceWorkerGlobalScope); a profile did not
    answer in time on two loads (4.1 s, SharedWorkerGlobalScope).  A site doing the same sees a Chrome whose service workers do not answer.
  * Chromium 158 reports a service worker as "waiting for the debugger" (held), like dedicated and shared workers, but a held service worker answers NO command
    before it is resumed (no JavaScript context yet).  The supervisor configured first and resumed afterwards: the first session's commands hung, the second
    session on the same target waited for them (8 s limit), and the worker started about 8 s late.
  * Fix 19 let it go at once and configured it right after (shim first): 0.18 - 0.20 s, ServiceWorkerGlobalScope (plain Chrome 0.21 - 0.25 s); before 4.04 s, SharedWorkerGlobalScope.
  * Round 6 (29 Dec 2026): the script of an INSTALLED service worker comes from the disk and was quicker than its settings: in a browser that was started again its first lines read this
    PC's own core count in most starts.  Measured: a held service worker does carry out what it is sent, only the answers wait until it runs.  So the go-ahead is now the last command of the burst.
Dedicated and shared workers keep the order they had (configured while held, resumed last): they do answer while held.  Pages and iframes get everything in one
burst that ends with the go-ahead, because the page behind a target="_blank" link answers nothing while held either (test_supervisor_new_tabs.py).
The DevTools socket is replaced by a recorder that behaves like the real browser: a held service worker answers nothing until a resume reached its target.
Run: python -m unittest discover -s tests -v"""
import asyncio
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import cdp_supervisor  # noqa: E402
from cdp_supervisor import CdpSupervisor  # noqa: E402

SETTINGS = {"ua_override": {"userAgent": "Mozilla/5.0 test", "platform": "Win32"}, "cores": 8, "timezone": "Asia/Kolkata", "locale": "en-US",
            "worker_shim": "/* shim */", "screen": {"width": 1920, "height": 1080}, "start_url": None}
RESUME = 'Runtime.runIfWaitingForDebugger'


class Browser(CdpSupervisor):
    """records every command; a session on a target of a held type (default: service workers) is silent until a resume reached that target: from every session in `needs[target]`, as in the real browser"""
    def __init__(self, settings=SETTINGS, silent_until_resumed=('service_worker',)):
        super().__init__(9222, settings, log=lambda m: None)
        self.calls = []
        self.silent = set(silent_until_resumed)
        self.resumed, self.needs, self.gone_ahead = {}, {}, {}

    def _event(self, tid):
        if tid not in self.resumed:
            self.resumed[tid] = asyncio.Event()
        return self.resumed[tid]

    async def _try(self, sid, method, params=None, written=None):
        self.calls.append((sid, method))
        if written is not None:
            written.set()
        tid, ttype = self._sessions.get(sid, (None, None))
        if method == RESUME:
            self.gone_ahead.setdefault(tid, set()).add(sid)
            if self.needs.get(tid, set()) <= self.gone_ahead[tid]:
                self._event(tid).set()
            elif ttype in self.silent:
                await self._event(tid).wait()
            return {}
        if ttype in self.silent and not self._event(tid).is_set():
            await self._event(tid).wait()
        if method == 'Runtime.evaluate':
            return {"result": {"value": "Win32"}}
        return {}

    def methods(self, sid=None):
        return [m for s, m in self.calls if sid is None or s == sid]


def attached(sid, ttype, tid, waiting=True):
    return {"sessionId": sid, "waitingForDebugger": waiting, "targetInfo": {"type": ttype, "targetId": tid, "url": "http://127.0.0.1/creep.js"}}


def run(coro, limit=3):
    async def guarded():
        return await asyncio.wait_for(coro, limit)
    return asyncio.run(guarded())


class HeldServiceWorker(unittest.TestCase):
    def test_it_gets_its_settings_and_then_its_go_ahead_without_waiting_for_an_answer(self):
        sup = Browser()                                           # (it answers nothing before the go-ahead: waiting for an answer would hang here)
        run(sup._on_attached(attached('s1', 'service_worker', 'T1')))
        m = sup.methods('s1')
        self.assertEqual(m.count(RESUME), 1)
        before = m[:m.index(RESUME)]
        self.assertEqual(before[0], 'Runtime.evaluate')           # the shim first
        for name in ('Emulation.setUserAgentOverride', 'Emulation.setHardwareConcurrencyOverride', 'Emulation.setTimezoneOverride', 'Emulation.setLocaleOverride'):
            self.assertIn(name, before)

    def test_the_shim_is_checked_once_it_runs(self):
        sup = Browser()
        run(sup._on_attached(attached('s1', 'service_worker', 'T1')))
        evaluates = [m for m in sup.methods('s1') if m == 'Runtime.evaluate']
        self.assertGreaterEqual(len(evaluates), 2)                # the shim, and the check that its platform value stuck

    def test_two_sessions_on_one_held_service_worker_do_not_wait_for_each_other(self):
        """The real browser attaches the same service worker twice (browser-level and page-level auto-attach) and starts it when BOTH said go; only then it answers the first.
        Waiting for an answer took 8 s once (fix 19), and 2 s from part 4 of round 6 until the evening of the same day: this test's browser was content with one go-ahead."""
        for first, second in (('s1', 's2'), ('s2', 's1')):
            sup = Browser()
            sup.needs['T1'] = {'s1', 's2'}

            async def both():
                await asyncio.gather(sup._on_attached(attached(first, 'service_worker', 'T1')), sup._on_attached(attached(second, 'service_worker', 'T1')))
                return True
            begin = time.monotonic()
            self.assertTrue(run(both(), limit=1.5))
            self.assertLess(time.monotonic() - begin, 1)
            sent = [c for c in sup.calls if c[1] != 'Runtime.evaluate']
            go = [sent.index((s, RESUME)) for s in (first, second)]
            self.assertLess(go[0], go[1], 'the one with the settings first')
            self.assertEqual({m for s, m in sent[:go[1]] if s == first} - {RESUME}, {'Emulation.setUserAgentOverride', 'Network.setUserAgentOverride', 'Emulation.setHardwareConcurrencyOverride', 'Emulation.setTimezoneOverride', 'Emulation.setLocaleOverride'},
                             'all settings are on their way before the last go-ahead')

    def test_a_second_session_lets_it_go_after_the_first_and_does_not_wait_for_ever(self):
        sup = Browser()
        sup._live['T1'] = 's1'
        sup._on_its_way['T1'] = asyncio.Event()                   # the first session has not sent its settings, and never does in this test

        async def second():
            task = asyncio.ensure_future(sup._on_attached(attached('s2', 'service_worker', 'T1')))
            await asyncio.sleep(0.3)
            early = list(sup.calls)                               # letting it go now would start it without its settings
            await asyncio.sleep(2)
            late = list(sup.calls)
            task.cancel()
            return early, late
        early, late = run(second(), limit=5)
        self.assertEqual((early, late[:1]), ([], [('s2', RESUME)]))

    def test_one_that_is_started_again_gets_everything_again(self):
        """It keeps its session when it was stopped or its process is gone, is held at its next start, and is not reported as new."""
        sup = Browser()

        async def twice():
            await sup._on_attached(attached('s1', 'service_worker', 'T1'))
            first, sup.calls = sup.calls, []
            sup.resumed.clear()                                   # held again: silent until the go-ahead
            await sup._on_started_again('s1')
            await sup._on_started_again('s2')                     # (another session on it, or one that is none of ours: nothing)
            return first
        first = run(twice())
        again = sup.calls
        burst = [m for _, m in first][:[m for _, m in first].index(RESUME) + 1]
        self.assertEqual([m for _, m in again][:len(burst)], burst)
        self.assertEqual({s for s, _ in again}, {'s1'})

    def test_when_the_session_that_looked_after_it_goes_another_takes_over(self):
        sup = Browser()

        async def closed():
            await sup._on_attached(attached('s1', 'service_worker', 'T1'))
            await sup._on_attached(attached('s2', 'service_worker', 'T1'))
            await sup._on_attached(attached('p2', 'page', 'P2'))
            sup.calls = []
            await sup._on_detached({'sessionId': 's1', 'targetId': 'T1'})
        run(closed())
        self.assertEqual(sup._live['T1'], 's2')
        self.assertIn('Emulation.setHardwareConcurrencyOverride', sup.methods('s2'))      # what the other one had set went with it
        self.assertIn('Emulation.setTimezoneOverride', sup.methods('p2'))                 # (the time zone belongs to a whole process: set again everywhere)

    def test_a_closed_tab_does_not_take_the_time_zone_of_a_worker_with_it(self):
        sup = Browser()

        async def closed():
            await sup._on_attached(attached('s1', 'service_worker', 'T1'))
            await sup._on_attached(attached('p1', 'page', 'P1'))
            sup.calls = []
            await sup._on_detached({'sessionId': 'p1', 'targetId': 'P1'})
        run(closed())
        self.assertEqual(sup.methods('s1').count('Emulation.setTimezoneOverride'), 2)     # at once, and again when it is quiet

    def test_a_service_worker_that_is_not_held_is_not_resumed(self):
        """older Chromium did not hold service workers back"""
        sup = Browser(silent_until_resumed=())                    # not held = already running = it answers
        run(sup._on_attached(attached('s1', 'service_worker', 'T1', waiting=False)))
        self.assertNotIn(RESUME, sup.methods('s1'))
        self.assertIn('Runtime.evaluate', sup.methods('s1'))


class OtherTargetsKeepTheirOrder(unittest.TestCase):
    def assert_configured_while_held(self, ttype):
        sup = Browser(silent_until_resumed=())
        run(sup._on_attached(attached('s1', ttype, 'T1')))
        m = sup.methods('s1')
        self.assertEqual(m.count(RESUME), 1)
        first_resume = m.index(RESUME)
        configure = [i for i, name in enumerate(m) if name.startswith('Emulation.') or name == 'Network.setUserAgentOverride']
        self.assertTrue(configure, ttype)
        self.assertTrue(all(i < first_resume for i in configure), (ttype, m))

    def test_a_shared_worker_is_configured_while_held_and_resumed_after(self):
        self.assert_configured_while_held('shared_worker')

    def test_a_dedicated_worker_is_configured_while_held_and_resumed_after(self):
        self.assert_configured_while_held('worker')

    def test_a_page_is_configured_while_held_and_resumed_after(self):
        self.assert_configured_while_held('page')

    def test_the_shim_of_a_shared_worker_goes_in_before_the_resume(self):
        sup = Browser(silent_until_resumed=())
        run(sup._on_attached(attached('s1', 'shared_worker', 'T1')))
        m = sup.methods('s1')
        self.assertLess(m.index('Runtime.evaluate'), m.index(RESUME))


class TheFixIsInTheSource(unittest.TestCase):
    def test_the_comment_that_said_service_workers_are_not_held_is_gone(self):
        with open(os.path.join(os.path.dirname(__file__), '..', 'cdp_supervisor.py'), encoding='utf-8') as f:
            src = f.read()
        self.assertNotIn('Chromium does NOT hold service workers back', src)
        self.assertIn('held_service_worker', src)


class SleepingWorkers(unittest.TestCase):
    """The browser never stops a service worker a debugger is attached to: the ones of closed websites are let go."""

    def look(self, pages, worker='https://shop.example.com/sw.js', rounds=6):
        sup = Browser(silent_until_resumed=())
        for i, url in enumerate(pages):
            sup._sessions[f'p{i}'], sup._urls[f'P{i}'] = (f'P{i}', 'page'), url
        for sid, parent in (('s1', None), ('s2', 'p0')):
            sup._sessions[sid], sup._parents[sid], sup._urls['T1'] = ('T1', 'service_worker'), parent, worker
        detached = []

        async def _try(sid, method, params=None):
            detached.append((sid, method, params['sessionId']))
            sup._sessions.pop(params['sessionId'])
        sup._try = _try

        async def some_time():
            task = asyncio.ensure_future(sup._let_workers_sleep())
            await asyncio.sleep(0.02 * rounds)
            early = list(detached)
            await asyncio.sleep(0.3)
            task.cancel()
            return early
        with mock.patch.multiple(cdp_supervisor, LOOK_SECONDS=0.02, ALONE_SECONDS=0.2):
            return run(some_time()), detached

    def test_the_worker_of_a_closed_website_is_let_go_after_a_while(self):
        early, late = self.look(['https://other.example.org/'])
        self.assertEqual(early, [])
        self.assertEqual(late, [(None, 'Target.detachFromTarget', 's1'), ('p0', 'Target.detachFromTarget', 's2')])     # each by the session it came from

    def test_not_while_a_page_of_the_website_is_open(self):
        for page in ('https://shop.example.com/cart', 'https://www.example.com/', 'https://example.com:8443/'):            # (frames of another part of a website are not reported)
            self.assertEqual(self.look([page])[1], [], page)

    def test_and_never_the_one_of_an_extension(self):
        self.assertEqual(self.look([], 'chrome-extension://abc/background.js')[1], [])

    def test_what_counts_as_one_website(self):
        site = cdp_supervisor._site
        self.assertEqual([site(u) for u in ('https://a.b.example.com/x', 'http://localhost:3000/', 'http://192.0.2.7:80/', 'http://[::1]:5/', 'about:blank', 'blob:x', None, 'http://[bad')],
                         ['example.com', 'localhost', '192.0.2.7', '::1', '', '', '', ''])


if __name__ == '__main__':
    unittest.main()

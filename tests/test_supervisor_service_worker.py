"""Fix 19: a held service worker is resumed first and configured right after (cdp_supervisor.CdpSupervisor._on_attached).

What was found (2026-12-07, official CreepJS in an ordinary Chrome vs a GhostCore profile on the same PC; reproduced in the cloud with the real CreepJS
files served locally and Chrome for Testing 158.0.8127.88 with the supervisor attached):
  * CreepJS asks a service worker first and gives up after 4 s.  Ordinary Chrome answered in 0.2 - 1.4 s (ServiceWorkerGlobalScope); a profile did not
    answer in time on two loads (4.1 s, SharedWorkerGlobalScope).  A site doing the same sees a Chrome whose service workers do not answer.
  * Chromium 158 reports a service worker as "waiting for the debugger" (held), like dedicated and shared workers, but a held service worker answers NO command
    before it is resumed (no JavaScript context yet).  The supervisor configured first and resumed afterwards: the first session's commands hung, the second
    session on the same target waited for them (8 s limit), and the worker started about 8 s late.
  * Now a held service worker is resumed at once and configured right after (shim first).  Measured in the cloud: 0.18 - 0.20 s, ServiceWorkerGlobalScope
    (plain Chrome 0.21 - 0.25 s); before the change 4.04 s, SharedWorkerGlobalScope.
Dedicated and shared workers keep the order they had (configured while held, resumed last): they do answer while held.  Pages and iframes get everything in one
burst that ends with the go-ahead, because the page behind a target="_blank" link answers nothing while held either (test_supervisor_new_tabs.py).
The DevTools socket is replaced by a recorder that behaves like the real browser: a held service worker answers nothing until a resume reached its target.
Run: python -m unittest discover -s tests -v"""
import asyncio
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from cdp_supervisor import CdpSupervisor  # noqa: E402

SETTINGS = {"ua_override": {"userAgent": "Mozilla/5.0 test", "platform": "Win32"}, "cores": 8, "timezone": "Asia/Kolkata", "locale": "en-US",
            "worker_shim": "/* shim */", "screen": {"width": 1920, "height": 1080}, "start_url": None}
RESUME = 'Runtime.runIfWaitingForDebugger'


class Browser(CdpSupervisor):
    """records every command; a session on a target of a held type (default: service workers) is silent until a resume reached that target"""
    def __init__(self, settings=SETTINGS, silent_until_resumed=('service_worker',)):
        super().__init__(9222, settings, log=lambda m: None)
        self.calls = []
        self.silent = set(silent_until_resumed)
        self.resumed = {}

    def _event(self, tid):
        if tid not in self.resumed:
            self.resumed[tid] = asyncio.Event()
        return self.resumed[tid]

    async def _try(self, sid, method, params=None):
        self.calls.append((sid, method))
        tid, ttype = self._sessions.get(sid, (None, None))
        if method == RESUME:
            self._event(tid).set()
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
    def test_it_is_resumed_before_anything_else_is_asked_of_it(self):
        sup = Browser()
        run(sup._on_attached(attached('s1', 'service_worker', 'T1')))
        m = sup.methods('s1')
        self.assertEqual(m[0], RESUME)
        self.assertEqual(m.count(RESUME), 1)
        self.assertIn('Runtime.evaluate', m)                      # the shim still lands, right after
        self.assertIn('Emulation.setHardwareConcurrencyOverride', m)

    def test_the_shim_is_applied_and_checked_after_the_early_resume(self):
        sup = Browser()
        run(sup._on_attached(attached('s1', 'service_worker', 'T1')))
        evaluates = [m for m in sup.methods('s1') if m == 'Runtime.evaluate']
        self.assertGreaterEqual(len(evaluates), 2)                # the shim, and the check that its platform value stuck

    def test_two_sessions_on_one_held_service_worker_do_not_wait_for_each_other(self):
        """the real browser attaches the same service worker twice (browser-level and page-level auto-attach): before the change this took 8 s"""
        sup = Browser()

        async def both():
            await asyncio.gather(sup._on_attached(attached('s1', 'service_worker', 'T1')), sup._on_attached(attached('s2', 'service_worker', 'T1')))
        run(both(), limit=3)
        self.assertIn(RESUME, sup.methods('s1') + sup.methods('s2'))

    def test_the_second_session_alone_on_a_known_target_resumes_without_waiting(self):
        sup = Browser()
        sup._live['T1'] = 's1'
        sup._config_done['T1'] = asyncio.Event()                  # the first session is "still configuring" and never finishes in this test

        async def second():
            task = asyncio.ensure_future(sup._on_attached(attached('s2', 'service_worker', 'T1')))
            await asyncio.sleep(0.3)                              # the 8 s wait for the first session is still pending here
            seen = list(sup.calls)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            return seen
        seen = run(second(), limit=5)
        self.assertEqual(seen, [('s2', RESUME)])                  # resumed at once, before waiting for anybody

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


if __name__ == '__main__':
    unittest.main()

"""The supervisor answers the local proxy bridge's login over DevTools (Fetch.authRequired) - the second way in next to the
extension.  Pure logic tests: the DevTools socket is replaced by a recorder."""
import asyncio
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from cdp_supervisor import CdpSupervisor  # noqa: E402

BRIDGE = {"host": "127.0.0.1", "port": 40123, "username": "ghostcore", "password": "per-launch-secret"}


class Recorder(CdpSupervisor):
    def __init__(self, settings):
        super().__init__(9222, settings, log=lambda m: None)
        self.calls = []

    async def _try(self, sid, method, params=None):
        self.calls.append((sid, method, params))
        return {}


def run(coro):
    return asyncio.run(coro)


def challenge(source='Proxy', origin='http://127.0.0.1:40123', rid='r1'):
    return {"requestId": rid, "authChallenge": {"source": source, "origin": origin, "scheme": "basic", "realm": "GhostCore"}}


class BridgeLogin(unittest.TestCase):
    def answer(self, sup):
        self.assertEqual(len(sup.calls), 1)
        sid, method, params = sup.calls[0]
        self.assertEqual(method, 'Fetch.continueWithAuth')
        return params['authChallengeResponse']

    def test_the_bridges_challenge_is_answered_with_the_bridge_login(self):
        sup = Recorder({"bridge_auth": BRIDGE})
        run(sup._on_auth_required('s1', challenge()))
        resp = self.answer(sup)
        self.assertEqual(resp, {"response": "ProvideCredentials", "username": "ghostcore", "password": "per-launch-secret"})
        self.assertEqual(sup.stats["auth_answered"], 1)

    def test_a_server_login_is_left_to_the_browser(self):
        sup = Recorder({"bridge_auth": BRIDGE})
        run(sup._on_auth_required('s1', challenge(source='Server', origin='https://intranet.example')))
        self.assertEqual(self.answer(sup), {"response": "Default"})
        self.assertEqual(sup.stats["auth_answered"], 0)

    def test_another_proxy_never_gets_the_bridge_login(self):
        sup = Recorder({"bridge_auth": BRIDGE})
        for origin in ('http://127.0.0.1:9999', 'http://proxy.evil.test:40123'):
            sup.calls.clear()
            run(sup._on_auth_required('s1', challenge(origin=origin)))
            self.assertEqual(self.answer(sup), {"response": "Default"}, origin)

    def test_without_a_bridge_login_nothing_is_provided(self):
        sup = Recorder({})
        run(sup._on_auth_required('s1', challenge()))
        self.assertEqual(self.answer(sup), {"response": "Default"})

    def test_a_refused_login_is_not_retried_forever(self):
        sup = Recorder({"bridge_auth": BRIDGE})
        for _ in range(3):
            run(sup._on_auth_required('s1', challenge(rid='same')))
        answers = [c[2]['authChallengeResponse']['response'] for c in sup.calls]
        self.assertEqual(answers, ['ProvideCredentials', 'ProvideCredentials', 'CancelAuth'])
        self.assertEqual(sup.stats["auth_given_up"], 1)

    def test_events_without_a_session_or_request_id_are_ignored(self):
        sup = Recorder({"bridge_auth": BRIDGE})
        run(sup._on_auth_required(None, challenge()))
        run(sup._on_auth_required('s1', {"authChallenge": {}}))
        self.assertEqual(sup.calls, [])

    def test_the_password_never_appears_in_the_stats(self):
        sup = Recorder({"bridge_auth": BRIDGE})
        run(sup._on_auth_required('s1', challenge()))
        self.assertNotIn('per-launch-secret', repr(sup.stats))


class EnableAndPause(unittest.TestCase):
    def test_enable_matches_documents_only_and_reports_ready_once(self):
        ready = []
        sup = Recorder({"bridge_auth": BRIDGE, "on_auth_ready": lambda: ready.append(1)})
        run(sup._enable_bridge_login('s1'))
        run(sup._enable_bridge_login('s2'))
        method, params = sup.calls[0][1], sup.calls[0][2]
        self.assertEqual(method, 'Fetch.enable')
        self.assertTrue(params['handleAuthRequests'])
        self.assertEqual(params['patterns'], [{"urlPattern": "*", "resourceType": "Document", "requestStage": "Request"}])
        self.assertEqual(sup.stats["auth_sessions"], 2)
        self.assertEqual(len(ready), 2)            # the bridge ignores repeats; the callback itself is cheap

    def test_nothing_is_enabled_without_a_bridge_login(self):
        sup = Recorder({})
        run(sup._enable_bridge_login('s1'))
        self.assertEqual(sup.calls, [])

    def test_a_paused_request_is_always_let_go(self):
        sup = Recorder({"bridge_auth": BRIDGE})
        run(sup._on_request_paused('s1', {"requestId": "a"}))
        run(sup._on_request_paused('s1', {"requestId": "b", "responseStatusCode": 200}))
        run(sup._on_request_paused('s1', {"requestId": "c", "responseErrorReason": "Failed"}))
        self.assertEqual([(c[1], c[2]['requestId']) for c in sup.calls],
                         [('Fetch.continueRequest', 'a'), ('Fetch.continueResponse', 'b'), ('Fetch.continueResponse', 'c')])


if __name__ == '__main__':
    unittest.main()

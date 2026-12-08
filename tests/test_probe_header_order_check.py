"""The probe's header-order and Accept-Language checks (fix 22).

Found 2026-12-08 by comparing tls.peet.ws from a profile and from an untouched browser of the same engine: everything matched except that `accept-language`
stood right after `user-agent` in the profile and last in the untouched browser.  The probe's echo already lists the request headers in the order the server
received them (a JSON object keeps its key order), so the judge compares the names, in order, for every request the page can make or have made for it.
The browser side runs on the user's PC; these tests check the judging code with made-up reports, and that the order of the real echo survives JSON.
"""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests', 'mismatch_probe'))
import check  # noqa: E402

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36'
ORDER = ['host', 'connection', 'sec-ch-ua', 'sec-ch-ua-mobile', 'sec-ch-ua-platform', 'user-agent', 'accept', 'sec-fetch-site', 'sec-fetch-mode', 'sec-fetch-dest',
         'referer', 'accept-encoding', 'accept-language']


class _Exp(dict):
    def __missing__(self, key):
        return 158 if key == 'chrome_major' else ['de-DE', 'de']


def echo(order=ORDER, al='de-DE,de;q=0.9'):
    d = {}
    for k in order:
        d[k] = {'user-agent': UA, 'accept-language': al}.get(k, 'x')
    return d


def report(e, **more):
    net = {'echo': e, 'echoWorkerFetch': dict(e), 'echoAfter': dict(e), 'sw': dict(e)}
    net.update(more)
    return {'main': {'ua': UA}, 'ctx': {}, 'net': net}


def judge(ghost, native):
    return check.evaluate(native, ghost, _Exp())


def one(rows, text):
    return [(s, n, d) for s, n, d in rows if text in n]


class HeaderOrder(unittest.TestCase):
    def test_the_same_order_passes_everywhere(self):
        rows = one(judge(report(echo()), report(echo(al='en-US,en;q=0.9'))), 'come in the untouched browser')
        self.assertEqual([s for s, _, _ in rows], ['PASS'] * 4)

    def test_accept_language_right_after_the_user_agent_fails(self):
        moved = [k for k in ORDER if k != 'accept-language']
        moved.insert(moved.index('user-agent') + 1, 'accept-language')
        rows = one(judge(report(echo(moved)), report(echo(al='en-US,en;q=0.9'))), 'come in the untouched browser')
        self.assertEqual([s for s, _, _ in rows], ['FAIL'] * 4)
        self.assertIn('accept-language', rows[0][2])               # the report shows both orders

    def test_one_request_with_a_different_order_fails_only_that_one(self):
        moved = [k for k in ORDER if k != 'accept-language']
        moved.insert(3, 'accept-language')
        g = report(echo())
        g['net']['echoWorkerFetch'] = echo(moved)
        rows = one(judge(g, report(echo(al='en-US,en;q=0.9'))), 'come in the untouched browser')
        by = {n: s for s, n, _ in rows}
        self.assertEqual(by['the request headers of a request from a worker come in the untouched browser\'s order'], 'FAIL')
        self.assertEqual(sorted(by.values()), ['FAIL', 'PASS', 'PASS', 'PASS'])

    def test_a_header_only_one_side_sends_does_not_count_as_an_order_difference(self):
        """the set of client hints is judged by its own check; here only the order of the names both sides have"""
        g = echo(ORDER + ['sec-ch-device-memory'])
        rows = one(judge(report(g), report(echo(al='en-US,en;q=0.9'))), 'come in the untouched browser')
        self.assertEqual([s for s, _, _ in rows], ['PASS'] * 4)

    def test_a_missing_echo_is_information_not_a_failure(self):
        g = report(echo())
        del g['net']['sw']
        rows = judge(g, report(echo(al='en-US,en;q=0.9')))
        info = one(rows, 'header order of a request from the service worker was not compared')
        self.assertEqual([s for s, _, _ in info], ['INFO'])
        self.assertNotIn('FAIL', [s for s, n, _ in one(rows, 'come in the untouched browser')])
        self.assertEqual(len(one(rows, 'come in the untouched browser')), 3)


class AcceptLanguageValue(unittest.TestCase):
    def test_chromes_own_format_passes(self):
        rows = one(judge(report(echo()), report(echo(al='en-US,en;q=0.9'))), 'in Chrome\'s own format')
        self.assertEqual([s for s, _, _ in rows], ['PASS'])

    def test_the_wrong_weights_or_list_fail(self):
        for al in ('de-DE,de;q=0.8', 'de-DE', 'de-DE,de;q=0.9,en;q=0.8', 'de-DE, de;q=0.9'):
            rows = one(judge(report(echo(al=al)), report(echo(al='en-US,en;q=0.9'))), 'in Chrome\'s own format')
            self.assertEqual([s for s, _, _ in rows], ['FAIL'], al)

    def test_a_worker_or_service_worker_that_sends_another_language_fails(self):
        g = report(echo())
        g['net']['sw'] = echo(al='en-US,en;q=0.9')
        rows = one(judge(g, report(echo(al='en-US,en;q=0.9'))), 'carry the same Accept-Language')
        by = {n: s for s, n, _ in rows}
        self.assertEqual(by['request headers from "sw" carry the same Accept-Language'], 'FAIL')
        self.assertEqual(by['request headers from "echoWorkerFetch" carry the same Accept-Language'], 'PASS')


class EchoKeepsTheOrder(unittest.TestCase):
    def test_a_json_round_trip_keeps_the_order_of_the_headers(self):
        """the probe's server answers with a dict in the order it received the headers; probe.js reads it and posts it back as JSON"""
        e = echo()
        self.assertEqual(list(json.loads(json.dumps(e))), ORDER)

    def test_the_server_side_keeps_the_order_of_the_request(self):
        import http.client
        import threading
        from http.server import ThreadingHTTPServer
        import run_probe
        srv = ThreadingHTTPServer(('127.0.0.1', 0), run_probe.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            c = http.client.HTTPConnection('127.0.0.1', srv.server_address[1])
            c.putrequest('GET', '/echo', skip_host=True, skip_accept_encoding=True)
            sent = ['Host', 'X-Zeta', 'User-Agent', 'X-Alpha', 'Accept-Language', 'Accept']
            for h in sent:
                c.putheader(h, 'v')
            c.endheaders()
            got = json.loads(c.getresponse().read())
            c.close()
            self.assertEqual(list(got), [h.lower() for h in sent])
        finally:
            srv.shutdown()


if __name__ == '__main__':
    unittest.main()

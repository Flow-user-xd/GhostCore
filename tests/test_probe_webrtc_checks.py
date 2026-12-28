"""The probe's WebRTC and window-name checks (added 2026-12-06 after comparing a profile with an ordinary Chrome on a scanner).

The scanner (a "Browser Fingerprint Checker") showed, in the same Chrome version, that
  * an ordinary Chrome gathers ICE candidates (STUN supported, a public address) and a profile gathered none, and
  * the profile's `window` held 4 more names (1240 against 1236).
Neither could be told apart from "the engine is built that way" without comparing against the untouched engine on the same PC, which is
what the probe does.  These tests check the judging code with made-up reports (the browser side runs on the user's PC).
"""
import contextlib
import io
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests', 'mismatch_probe')]
import check_rules as check  # noqa: E402


def run_the_probe(*switches):
    """run_probe.py with these switches and browsers that are not opened: (what the profile is started with, what the page is asked, what the judge expects)."""
    import host_info
    import profile_check
    import run_probe
    seen, page = {}, {'main': {'cores': 8, 'mem': 16}}

    def profile(arguments, place, engine, **asked):
        seen.update(arguments=arguments, asked=asked)
        return dict(page)

    def judge(native, ghost, expected):
        seen['expected'] = expected
        return []
    with mock.patch.object(sys, 'argv', ['run_probe.py', '--chromium', sys.executable, *switches]), mock.patch.dict(os.environ), mock.patch.object(check, 'evaluate', judge), \
            mock.patch.multiple(profile_check, open_untouched=lambda engine, **asked: dict(page), open_profile=profile), mock.patch.object(host_info, 'refresh', lambda engine: {'source': 'system'}), \
            mock.patch.multiple(run_probe, run_starts=lambda c: [], run_leaks=lambda c: []), contextlib.redirect_stdout(io.StringIO()):
        try:
            run_probe.main()
        except SystemExit:
            pass
    return seen['arguments'], seen['asked'], seen['expected']


class _Exp(dict):
    def __missing__(self, key):
        return 158 if key == 'chrome_major' else ['en-US', 'en']


GOOD = {'webrtc': {'constructs': True, 'ctorNative': True, 'candidates': 1, 'types': 'host'}, 'windowNames': ['a', 'b']}


class _ModeExp(_Exp):
    def __init__(self, mode):
        super().__init__()
        self['webrtc'] = mode


def _judge(ghost, native, mode=None):
    rows = check.evaluate({'main': {}, **native}, {'main': {}, **ghost}, _ModeExp(mode) if mode else _Exp())
    return {name: status for status, name, _ in rows if status in ('PASS', 'FAIL') and
            ('RTCPeerConnection' in name or 'ICE candidates' in name or 'window holds' in name or 'local address' in name or 'public address' in name)}


def _status(result, fragment):
    for name, status in result.items():
        if fragment in name:
            return status
    raise AssertionError('no check contains %r' % fragment)


class ProbeWebRtcChecks(unittest.TestCase):
    def test_identical_reports_pass_all_three(self):
        r = _judge(GOOD, GOOD)
        self.assertEqual(sorted(r.values()), ['PASS', 'PASS', 'PASS'])

    def test_a_profile_without_candidates_fails_when_the_untouched_engine_has_them(self):
        g = {**GOOD, 'webrtc': {**GOOD['webrtc'], 'candidates': 0, 'types': ''}}
        self.assertEqual(_status(_judge(g, GOOD), 'ICE candidates'), 'FAIL')

    def test_no_candidates_in_either_browser_is_the_engine_not_the_profile(self):
        none = {**GOOD, 'webrtc': {**GOOD['webrtc'], 'candidates': 0, 'types': ''}}
        self.assertEqual(_status(_judge(none, none), 'ICE candidates'), 'PASS')

    def test_a_constructor_that_throws_fails(self):
        g = {**GOOD, 'webrtc': {'constructs': False, 'ctorNative': True, 'error': 'TypeError: x is not a constructor'}}
        r = _judge(g, GOOD)
        self.assertEqual(_status(r, 'can be constructed'), 'FAIL')
        self.assertEqual(_status(r, 'ICE candidates'), 'FAIL')

    def test_a_constructor_that_no_longer_prints_native_fails(self):
        g = {**GOOD, 'webrtc': {**GOOD['webrtc'], 'ctorNative': False}}
        self.assertEqual(_status(_judge(g, GOOD), 'can be constructed'), 'FAIL')

    def test_an_added_or_missing_window_name_fails(self):
        self.assertEqual(_status(_judge({**GOOD, 'windowNames': ['a', 'b', 'extra']}, GOOD), 'window holds'), 'FAIL')
        self.assertEqual(_status(_judge({**GOOD, 'windowNames': ['a']}, GOOD), 'window holds'), 'FAIL')

    def test_a_report_without_the_new_sections_fails_instead_of_passing_silently(self):
        r = _judge({}, {})
        self.assertEqual(sorted(r.values()), ['FAIL', 'FAIL', 'FAIL'])


class ProbeFollowsTheProfilesMode(unittest.TestCase):
    """Fix 14: the profile's WebRTC mode decides what the probe expects (a profile made "like an ordinary Chrome" must differ from the untouched engine)."""
    ENGINE_NONE = {**GOOD, 'webrtc': {**GOOD['webrtc'], 'candidates': 0, 'types': ''}}
    DISABLED = {**GOOD, 'webrtc': {'type': 'undefined', 'webkitType': 'undefined', 'inWin': False, 'webkitIn': False}}

    def test_engine_mode_still_wants_the_same_as_the_untouched_engine(self):
        self.assertEqual(_status(_judge(self.ENGINE_NONE, self.ENGINE_NONE, 'Engine'), 'ICE candidates'), 'PASS')
        self.assertEqual(_status(_judge(GOOD, self.ENGINE_NONE, 'Engine'), 'ICE candidates'), 'FAIL')

    def test_disabled_mode_wants_both_constructors_gone_and_does_not_ask_to_construct(self):
        r = _judge(self.DISABLED, GOOD, 'Disabled')
        self.assertEqual(_status(r, 'switched off'), 'PASS')
        self.assertNotIn('can be constructed', ' '.join(r))
        self.assertNotIn('ICE candidates', ' '.join(r))
        half = {**GOOD, 'webrtc': {'type': 'undefined', 'webkitType': 'function'}}
        self.assertEqual(_status(_judge(half, GOOD, 'Disabled'), 'switched off'), 'FAIL')
        self.assertEqual(_status(_judge(GOOD, GOOD, 'Disabled'), 'switched off'), 'FAIL')    # a profile that is NOT switched off must not pass

    def test_a_profile_with_webrtc_removed_fails_in_the_other_modes(self):
        self.assertEqual(_status(_judge(self.DISABLED, GOOD, 'Engine'), 'can be constructed'), 'FAIL')
        self.assertEqual(_status(_judge(self.DISABLED, GOOD, 'Chrome'), 'can be constructed'), 'FAIL')

    def test_the_launcher_of_the_probe_passes_the_mode_to_the_profile_and_to_the_judge(self):
        for mode in ('Engine', 'Chrome', 'Disabled'):
            arguments, _asked, expected = run_the_probe('--webrtc', mode)
            self.assertEqual((arguments['webrtc'], expected['webrtc']), (mode, mode))
        self.assertEqual(run_the_probe()[0]['webrtc'], 'Engine')


def _rows(ghost_webrtc, mode='Chrome', fragment='no raw local address'):
    ghost = {**GOOD, 'webrtc': {**GOOD['webrtc'], **ghost_webrtc}}
    rows = check.evaluate({'main': {}, **GOOD}, {'main': {}, **ghost}, _ModeExp(mode))
    return [(st, d) for st, n, d in rows if fragment in n]


class ProbeChecksThePublicIpOnlyMode(unittest.TestCase):
    """Fix 16: the mode stored as "Chrome" (label "Public IP only") must show no local address; with --stun the public address must arrive.
    (An ordinary Chrome shows an mDNS name instead of the LAN address; this engine is built without mDNS.)"""

    def test_no_host_candidate_and_an_mdns_name_both_pass(self):
        self.assertEqual([st for st, _ in _rows({'candidates': 0, 'kinds': {}})], ['PASS'])
        self.assertEqual([st for st, _ in _rows({'kinds': {'host/mdns': 1}})], ['PASS'])

    def test_a_raw_private_address_fails_and_the_message_names_the_policy(self):
        rows = _rows({'kinds': {'host/ipv4-private': 1}})
        self.assertEqual([st for st, _ in rows], ['FAIL'])
        self.assertIn('default_public_interface_only', str(rows[0][1]))
        self.assertIn('webrtc_flags.py', str(rows[0][1]))
        self.assertEqual([st for st, _ in _rows({'candidates': 2, 'kinds': {'host/mdns': 1, 'host/ipv4-private': 1}})], ['FAIL'])

    def test_a_report_without_kinds_cannot_pass(self):
        ghost = {'webrtc': {k: v for k, v in GOOD['webrtc'].items() if k != 'kinds'}}
        self.assertEqual([st for st, _ in _rows(ghost['webrtc'])], ['FAIL'])

    def test_with_stun_the_public_address_must_arrive(self):
        ok = _rows({'kinds': {}, 'stunKinds': {'srflx/ipv4-public': 1}, 'stunCandidates': 1}, fragment='public address')
        self.assertEqual([st for st, _ in ok], ['PASS'])
        bad = _rows({'kinds': {}, 'stunKinds': {}, 'stunCandidates': 0}, fragment='public address')
        self.assertEqual([st for st, _ in bad], ['FAIL'])
        self.assertEqual([st for st, _ in _rows({'kinds': {}}, fragment='public address')], ['INFO'])      # STUN not asked: no verdict, an INFO line says so

    def test_the_other_modes_have_neither_check(self):
        for mode in ('Engine', 'Disabled'):
            self.assertEqual(_rows({'kinds': {'host/ipv4-private': 1}, 'stunKinds': {}}, mode), [])
            self.assertEqual([st for st, _ in _rows({'kinds': {'host/ipv4-private': 1}, 'stunKinds': {}}, mode, 'public address')], [])

    def test_the_probe_page_records_kinds_and_never_the_address(self):
        with open(os.path.join(ROOT, 'check_page', 'probe.js'), encoding='utf-8') as f:
            src = f.read()
        self.assertIn('const kinds = {}; for (const x of c)', src)
        self.assertIn('kinds[k] = (kinds[k] || 0) + 1', src)
        self.assertNotIn('r.addresses', src)
        self.assertNotIn('candidateText', src)

    def test_stun_is_only_contacted_when_the_launcher_asks_for_it(self):
        with open(os.path.join(ROOT, 'check_page', 'probe.js'), encoding='utf-8') as f:
            src = f.read()
        self.assertEqual(src.count('stun:'), 1)
        self.assertLess(src.index("asked.get('stun') === '1'"), src.index('stun:'))
        self.assertEqual(run_the_probe()[1], {})
        self.assertEqual(run_the_probe('--stun')[1], {'stun': 1})


class ProbePageCollectsThem(unittest.TestCase):
    def test_probe_js_reports_both_sections_without_contacting_a_stun_server(self):
        with open(os.path.join(ROOT, 'check_page', 'probe.js'), encoding='utf-8') as f:
            src = f.read()
        self.assertIn('out.webrtc = await TA(', src)
        self.assertIn('out.windowNames = T(', src)
        self.assertIn('gather([], 1500)', src)
        self.assertIn("typeof RTCPeerConnection !== 'function'", src)            # a profile with WebRTC switched off must not make the page throw


FAMILY = ['RTCDataChannel', 'RTCIceCandidate', 'RTCPeerConnection', 'RTCSessionDescription', 'webkitRTCPeerConnection']
NATIVE_NAMES = ['Array', 'Window'] + FAMILY


def _report(mode_off, ctx_counts, names=None, webrtc=None):
    """A probe report: `ctx_counts` = {'main': n, 'iframe_sync': n, 'worker': n ...} (rtcNames per context)."""
    rep = {'main': {'rtcNames': ctx_counts.get('main')}, 'ctx': {k: {'rtcNames': v} for k, v in ctx_counts.items() if k != 'main'},
           'windowNames': names if names is not None else (['Array', 'Window'] if mode_off else NATIVE_NAMES),
           'webrtc': webrtc if webrtc is not None else ({'type': 'undefined', 'webkitType': 'undefined', 'inWin': False, 'webkitIn': False} if mode_off else GOOD['webrtc'])}
    return rep


def _rows17(ghost, native, mode, fragment):
    rows = check.evaluate(native, ghost, _ModeExp(mode))
    return [(st, d) for st, n, d in rows if fragment in n]


NATIVE_COUNTS = {'main': 24, 'iframe_sync': 24, 'iframe_srcdoc_sandbox': 24, 'iframe_sandbox_opaque': 24, 'iframe_blank_written': 24, 'iframe_blob': 24,
                 'worker': 5, 'worker_dataurl_module': 5, 'shared': 5, 'service': 5}
OFF_COUNTS = {k: 0 for k in NATIVE_COUNTS}


class ProbeJudgesTheRemovedWebRtcFamily(unittest.TestCase):
    """Fix 17: "Disable WebRTC" removes the whole RTC* / webkitRTC* family of global names in the page, its frames and its workers (fix 16 only set
    two constructors to undefined: 'RTCPeerConnection' in window stayed true and RTCDataChannel, RTCSessionDescription ... stayed functions)."""
    NATIVE = _report(False, NATIVE_COUNTS)

    def test_everything_removed_passes_in_every_context(self):
        ghost = _report(True, OFF_COUNTS)
        self.assertEqual([st for st, _ in _rows17(ghost, self.NATIVE, 'Disabled', 'switched off everywhere')], ['PASS'])
        self.assertEqual([st for st, _ in _rows17(ghost, self.NATIVE, 'Disabled', 'minus its WebRTC family')], ['PASS'])
        self.assertEqual([st for st, _ in _rows17(ghost, self.NATIVE, 'Disabled', 'not even as a name')], ['PASS'])

    def test_a_name_left_in_one_context_fails_and_names_that_context(self):
        for where in ('main', 'iframe_sandbox_opaque', 'worker', 'service'):
            counts = {**OFF_COUNTS, where: 5}
            rows = _rows17(_report(True, counts), self.NATIVE, 'Disabled', 'switched off everywhere')
            self.assertEqual([st for st, _ in rows], ['FAIL'], where)
            self.assertIn(where, str(rows[0][1]))

    def test_the_name_must_be_gone_not_only_the_value(self):
        """fix 16's state: typeof is 'undefined' but the name is still in window"""
        ghost = _report(True, OFF_COUNTS, webrtc={'type': 'undefined', 'webkitType': 'undefined', 'inWin': True, 'webkitIn': True})
        self.assertEqual([st for st, _ in _rows17(ghost, self.NATIVE, 'Disabled', 'not even as a name')], ['FAIL'])
        old_report = _report(True, OFF_COUNTS, webrtc={'type': 'undefined', 'webkitType': 'undefined'})
        self.assertEqual([st for st, _ in _rows17(old_report, self.NATIVE, 'Disabled', 'not even as a name')], ['FAIL'])

    def test_the_window_may_miss_exactly_the_untouched_browsers_family(self):
        part = _report(True, OFF_COUNTS, names=['Array', 'Window', 'RTCDataChannel'])                  # four of the five family names still there
        self.assertEqual([st for st, _ in _rows17(part, self.NATIVE, 'Disabled', 'minus its WebRTC family')], ['FAIL'])
        more = _report(True, OFF_COUNTS, names=['Array'])                                               # something else went missing too
        self.assertEqual([st for st, _ in _rows17(more, self.NATIVE, 'Disabled', 'minus its WebRTC family')], ['FAIL'])
        extra = _report(True, OFF_COUNTS, names=['Array', 'Window', 'Extra'])                           # something was added
        self.assertEqual([st for st, _ in _rows17(extra, self.NATIVE, 'Disabled', 'minus its WebRTC family')], ['FAIL'])

    def test_a_report_without_name_counts_cannot_pass(self):
        ghost = _report(True, {})
        ghost['main'] = {}
        self.assertEqual([st for st, _ in _rows17(ghost, self.NATIVE, 'Disabled', 'switched off everywhere')], ['FAIL'])

    def test_a_working_profile_must_hold_the_same_names_in_every_context_as_the_untouched_browser(self):
        same = _report(False, NATIVE_COUNTS)
        self.assertEqual([st for st, _ in _rows17(same, self.NATIVE, 'Engine', 'hold the same WebRTC names')], ['PASS'])
        self.assertEqual([st for st, _ in _rows17(same, self.NATIVE, 'Chrome', 'hold the same WebRTC names')], ['PASS'])
        frame_off = _report(False, {**NATIVE_COUNTS, 'iframe_blank_written': 0})                      # a frame the shield missed has its own WebRTC again
        rows = _rows17(frame_off, self.NATIVE, 'Engine', 'hold the same WebRTC names')
        self.assertEqual([st for st, _ in rows], ['FAIL'])
        self.assertIn('iframe_blank_written', str(rows[0][1]))
        worker_off = _report(False, {**NATIVE_COUNTS, 'worker': 0})
        self.assertEqual([st for st, _ in _rows17(worker_off, self.NATIVE, 'Engine', 'hold the same WebRTC names')], ['FAIL'])

    def test_a_worker_is_compared_with_the_untouched_workers_not_with_the_page(self):
        """a worker holds 5 of these names where the page holds 24, in every Chrome"""
        self.assertEqual(NATIVE_COUNTS['worker'], 5)
        self.assertEqual([st for st, _ in _rows17(_report(False, NATIVE_COUNTS), self.NATIVE, 'Engine', 'hold the same WebRTC names')], ['PASS'])

    def test_the_disabled_mode_does_not_ask_for_the_same_names_check(self):
        self.assertEqual(_rows17(_report(True, OFF_COUNTS), self.NATIVE, 'Disabled', 'hold the same WebRTC names'), [])

    def test_the_probe_page_counts_the_names_in_every_kind_of_context(self):
        with open(os.path.join(ROOT, 'check_page', 'probe.js'), encoding='utf-8') as f:
            src = f.read()
        # ident() (page, same-origin iframes, popup), the two script frames that post their own answer, and the worker id()
        self.assertEqual(src.count('rtcNames'), 4)
        self.assertIn("inWin: 'RTCPeerConnection' in window", src)
        self.assertIn("webkitIn: 'webkitRTCPeerConnection' in window", src)


if __name__ == '__main__':
    unittest.main()

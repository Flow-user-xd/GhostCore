"""tests/mismatch_probe/webrtc_flags.py: the script that tells, on the user's PC, which WebRTC policy switch the engine honours.
Its reading of the measurements is a pure function; the browser part is exercised by running the script against a Chromium (not here)."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'tests', 'mismatch_probe'))
import webrtc_flags as wf  # noqa: E402


def rep(plain, stun=None, kinds=None, skinds=None, typ='function'):
    r = {'type': typ, 'plain': {'candidates': plain, 'kinds': kinds or ({'host/mdns': plain} if plain else {})}}
    if stun is not None:
        r['stun'] = {'candidates': stun, 'kinds': skinds or ({'host/mdns': 1, 'srflx/ipv4-public': stun - 1} if stun > 1 else ({'host/mdns': 1} if stun else {}))}
    return r


BLOCKED = rep(0, 0)


def text(reports, stun=True):
    return ' '.join(wf.verdict(reports, stun))


class Verdict(unittest.TestCase):
    def test_the_engine_blocks_everything_and_the_new_switch_opens_it_like_chrome(self):
        t = text({wf.BASE: BLOCKED, wf.DEFAULT: rep(2, 2), wf.OLD_DEFAULT: BLOCKED})
        self.assertIn('gathers no candidates (not even with a STUN server)', t)
        self.assertIn('gathers host and public-address candidates', t)
        self.assertIn('older switch --force-webrtc-ip-handling-policy changes nothing', t)

    def test_the_switch_opens_host_candidates_but_the_stun_server_gives_no_public_address(self):
        t = text({wf.BASE: BLOCKED, wf.DEFAULT: rep(1, 1)})
        self.assertIn('STUN server gave no public address', t)
        self.assertIn('firewall', t)

    def test_without_stun_the_verdict_says_the_public_address_was_not_looked_at(self):
        t = text({wf.BASE: rep(0), wf.DEFAULT: rep(1)}, stun=False)
        self.assertIn('it gathers host candidates (run without --no-stun', t)

    def test_the_switch_changes_nothing(self):
        t = text({wf.BASE: BLOCKED, wf.DEFAULT: BLOCKED, wf.PREF_DEFAULT: rep(1, 1)})
        self.assertIn('changes nothing', t)
        self.assertIn('stored preference does work', t)         # GhostCore could write the preference instead
        t = text({wf.BASE: BLOCKED, wf.DEFAULT: BLOCKED})
        self.assertIn('changes nothing', t)
        self.assertNotIn('stored preference does work', t)

    def test_an_engine_that_already_gathers_candidates_needs_no_switch(self):
        t = text({wf.BASE: rep(1, 2), wf.DEFAULT: rep(1, 2)})
        self.assertIn('already gathers candidates', t)
        self.assertIn('will not differ', t)

    def test_the_old_switch_is_reported_when_this_engine_does_honour_it(self):
        self.assertIn('is honoured by this engine as well', text({wf.BASE: BLOCKED, wf.DEFAULT: rep(2, 2), wf.OLD_DEFAULT: rep(2, 2)}))

    def test_missing_reports_and_a_browser_without_webrtc(self):
        self.assertIn('nothing to conclude', text({wf.BASE: BLOCKED, wf.DEFAULT: None}))
        self.assertIn('nothing to conclude', text({}))
        self.assertIn('no RTCPeerConnection', text({wf.BASE: rep(0, typ='undefined'), wf.DEFAULT: rep(0)}))


def rep_kinds(kind, n=1):
    return {'type': 'function', 'plain': {'candidates': n, 'kinds': {kind: n}}}


class LocalAddress(unittest.TestCase):
    """Fix 16: what does the engine show of this PC's LAN address, and does the mode "Public IP only" hide it?"""
    RAW, MDNS = rep_kinds('host/ipv4-private'), rep_kinds('host/mdns')
    PUBLIC_OK = {'type': 'function', 'plain': {'candidates': 0, 'kinds': {}}, 'stun': {'candidates': 1, 'kinds': {'srflx/ipv4-public': 1}}}

    def lines(self, default, public, stun=True):
        return ' '.join(wf.local_lines({wf.DEFAULT: default, wf.PUBLIC_ONLY: public}, stun))

    def test_the_windows_result_a_raw_address_with_default_and_the_public_policy_that_hides_it(self):
        t = self.lines({**self.RAW, 'stun': {'candidates': 2, 'kinds': {'host/ipv4-private': 1, 'srflx/ipv4-public': 1}}}, self.PUBLIC_OK)
        self.assertIn('a page sees a raw local address', t)
        self.assertIn('built without mDNS', t)
        self.assertIn('the profile mode "Public IP only" works on this engine and keeps this PC\'s LAN address private', t)

    def test_a_policy_that_still_shows_a_local_address_is_reported(self):
        t = self.lines(self.RAW, {'type': 'function', 'plain': {'candidates': 1, 'kinds': {'host/ipv4-private': 1}}})
        self.assertIn('does not hide it on this engine', t)

    def test_no_public_address_from_stun(self):
        t = self.lines(self.RAW, {'type': 'function', 'plain': {'candidates': 0, 'kinds': {}}, 'stun': {'candidates': 0, 'kinds': {}}})
        self.assertIn('STUN server gave no public address', t)
        self.assertIn('firewall', t)

    def test_without_stun_only_the_hidden_local_address_is_known(self):
        t = self.lines(self.RAW, {'type': 'function', 'plain': {'candidates': 0, 'kinds': {}}}, stun=False)
        self.assertIn('no local address is shown (run without --no-stun', t)

    def test_an_engine_that_already_shows_the_mdns_name(self):
        self.assertIn('holds an mDNS name, as in an ordinary Chrome', self.lines(self.MDNS, self.PUBLIC_OK))

    def test_a_public_host_address_counts_as_raw_too(self):
        self.assertEqual(wf._local({'host/ipv4-public': 1}), 'raw')
        self.assertEqual(wf._local({'host/mdns': 1, 'host/ipv6': 1}), 'raw')
        self.assertEqual(wf._local({'srflx/ipv4-public': 1}), 'none')

    def test_missing_runs_say_nothing_and_the_main_verdict_includes_the_lines(self):
        self.assertEqual(wf.local_lines({}, True), [])
        reports = {wf.BASE: BLOCKED, wf.DEFAULT: rep(1, 2, kinds={'host/ipv4-private': 1}), wf.PUBLIC_ONLY: self.PUBLIC_OK}
        self.assertIn('Public IP only', text(reports))

    def test_the_variants_hold_the_public_policy_and_no_mdns_runs(self):
        names = [n for n, _, _ in wf.VARIANTS]
        self.assertIn('--webrtc-ip-handling-policy=default_public_interface_only', names)
        self.assertFalse([f for _, fl, _ in wf.VARIANTS for f in fl if 'features' in f])      # fix 15's two mDNS runs were dropped: they showed no effect


class Output(unittest.TestCase):
    def test_describe_lists_kinds_and_never_an_address(self):
        self.assertEqual(wf.describe(rep(0)['plain']), '0 [-]')
        self.assertEqual(wf.describe({'candidates': 2, 'kinds': {'srflx/ipv4-public': 1, 'host/mdns': 1}}), '2 [host/mdns:1, srflx/ipv4-public:1]')
        self.assertEqual(wf.describe({'error': 'boom'}), 'error: boom')
        self.assertEqual(wf.describe(None), 'not run')

    def test_the_variants_cover_the_new_switch_the_old_switch_and_the_stored_preference(self):
        flags = [f for _, fl, _ in wf.VARIANTS for f in fl]
        for p in wf.POLICIES:
            self.assertIn('--webrtc-ip-handling-policy=' + p, flags)
        self.assertIn('--force-webrtc-ip-handling-policy=default', flags)
        self.assertEqual([pref for _, _, pref in wf.VARIANTS if pref], ['default'])
        self.assertEqual(wf.VARIANTS[0], (wf.BASE, [], None))

    def test_the_page_keeps_no_address(self):
        # the candidate text is only ever passed to kind(), which returns a label; nothing but labels and counts is posted
        self.assertEqual(wf.PAGE.count('e.candidate.candidate'), 1)
        self.assertIn('kind(e.candidate.candidate)', wf.PAGE)
        self.assertNotIn('c.push', wf.PAGE)
        self.assertNotIn('stun:', wf.PAGE.split('location.search')[0])      # no STUN server unless asked for


if __name__ == '__main__':
    unittest.main()

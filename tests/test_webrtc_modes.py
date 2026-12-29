"""Fix 14: the three WebRTC modes of a profile (Engine default / Public IP only / Disable WebRTC; the stored value of the middle one stays "Chrome").

What was found (2026-12-07)
  * The portable engine (ungoogled-chromium) ships with the WebRTC IP handling policy "Disable Non-Proxied UDP" as its default (documented in
    ungoogled-chromium's default_settings.md, switch --webrtc-ip-handling-policy).  That is why a profile gathers no ICE candidates at all,
    not even with a STUN server, and why web calls cannot connect.
  * GhostCore passed --force-webrtc-ip-handling-policy=disable_non_proxied_udp to proxied profiles.  Chrome 158 ignores that switch (measured:
    tests/mismatch_probe/webrtc_flags.py); the working one is --webrtc-ip-handling-policy.  The proxied profiles were safe only because the
    engine's own default is the same policy.
  * The dashboard's "Proxy IP (Spoofed)" mode never ran (inject.js reassigned a const and swallowed the error).

These tests pin: which value means which mode, which switch each mode / proxy combination produces (Python, JavaScript and the real launch
arguments agree), that the per-profile config tells the page the right mode, that the launcher file written by the server matches, and that
inject.js only acts for "Disabled" (browser test, runs when Playwright and a Chromium are available).
Run: python -m unittest discover -s tests -v"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))
import profile_rules as pr  # noqa: E402
import stealth_engine as eng  # noqa: E402
from page_script import config_of_file, page_script, profile  # noqa: E402

NODE = shutil.which('node')


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


OLD_SWITCH = '--force-webrtc-ip-handling-policy'
SWITCH = '--webrtc-ip-handling-policy'
INPUTS = ['Engine', 'Chrome', 'Disabled', 'Proxy IP', '', None, 'chrome', 'DISABLED', 'Whatever', 7, ['Disabled']]
EXPECTED_FLAG = {
    # (mode, has_proxy): switch
    ('Engine', False): '', ('Engine', True): SWITCH + '=disable_non_proxied_udp',
    ('Chrome', False): SWITCH + '=default_public_interface_only', ('Chrome', True): SWITCH + '=disable_non_proxied_udp',
    ('Disabled', False): SWITCH + '=disable_non_proxied_udp', ('Disabled', True): SWITCH + '=disable_non_proxied_udp',
}


class ModeRules(unittest.TestCase):
    def test_the_three_modes_are_kept_and_everything_else_is_the_engine_default(self):
        for m in ('Engine', 'Chrome', 'Disabled'):
            self.assertEqual(pr.webrtc_mode(m), m)
        for v in ('Proxy IP', '', None, 'chrome', 'DISABLED', 'Whatever', 7, ['Disabled'], {}, 0, False):
            self.assertEqual(pr.webrtc_mode(v), 'Engine', repr(v))

    def test_old_profiles_keep_the_behaviour_they_had(self):
        # "Proxy IP" was the default and did nothing but the launch switch: that is "Engine" now.  "Disabled" was and is a real mode.
        self.assertEqual(pr.webrtc_mode('Proxy IP'), 'Engine')
        self.assertEqual(pr.webrtc_mode('Disabled'), 'Disabled')
        self.assertEqual(pr.WEBRTC_DEFAULT, 'Engine')

    def test_the_switch_for_every_mode_and_proxy_state(self):
        for (mode, proxy), want in EXPECTED_FLAG.items():
            self.assertEqual(pr.webrtc_flag(mode, proxy), want, (mode, proxy))

    def test_a_proxied_profile_never_lets_udp_skip_the_proxy(self):
        for v in INPUTS:
            self.assertEqual(pr.webrtc_policy(v, True), 'disable_non_proxied_udp', repr(v))

    def test_the_switch_is_the_one_chrome_honours_not_the_old_one(self):
        for mode in pr.WEBRTC_MODES:
            for proxy in (False, True):
                flag = pr.webrtc_flag(mode, proxy)
                self.assertNotIn(OLD_SWITCH, flag)
                self.assertTrue(flag == '' or flag.startswith(SWITCH + '='))

    def test_the_public_ip_only_mode_asks_for_the_public_interface_policy_and_nothing_else(self):
        # fix 16: the Windows engine cannot hide the LAN address behind an mDNS name (built with enable_mdns=false), so a direct "Chrome" profile
        # asks for the policy that shows no local address at all.  Fix 15's --enable-features switch is gone again (it had no effect there).
        self.assertEqual(pr.webrtc_policy('Chrome', False), 'default_public_interface_only')
        for (mode, proxy), want in EXPECTED_FLAG.items():
            self.assertEqual(pr.webrtc_args(mode, proxy), [want] if want else [], (mode, proxy))
        for v in INPUTS:
            for proxy in (False, True):
                self.assertFalse([a for a in pr.webrtc_args(v, proxy) if 'enable-features' in a or 'disable-features' in a], (v, proxy))


@unittest.skipUnless(NODE, 'node is not installed')
class JavaScriptAgrees(unittest.TestCase):
    def test_dashboard_rules_give_the_servers_answers(self):
        js = ("const R = require(process.argv[1]); const inp = JSON.parse(process.argv[2]); const out = [];"
              "for (const v of inp) for (const p of [false, true]) out.push([R.webrtcMode(v), R.webrtcPolicy(v, p), R.webrtcFlag(v, p), R.webrtcArgs(v, p)]);"
              "process.stdout.write(JSON.stringify(out));")
        got = json.loads(subprocess.run([NODE, '-e', js, os.path.join(ROOT, 'src', 'data', 'profileRules.js'), json.dumps(INPUTS)],
                                        capture_output=True, text=True, encoding='utf-8', check=True, timeout=60).stdout)
        want = [[pr.webrtc_mode(v), pr.webrtc_policy(v, p), pr.webrtc_flag(v, p), pr.webrtc_args(v, p)] for v in INPUTS for p in (False, True)]
        self.assertEqual(got, want)


class LaunchArguments(unittest.TestCase):
    """launch_stealth_profile with the browser start stubbed out: the arguments it would have started the browser with."""

    @staticmethod
    def _launch(webrtc, proxy_str=''):
        seen = {}

        class FakeProc:
            pid = 4242

        def fake_popen(args, **kw):
            seen['args'] = list(args)
            return FakeProc()

        def fake_tunnel(*a, **kw):
            class Bridge:
                def mark_ready(self, *x):
                    pass
            return Bridge(), 18080

        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(eng, 'PROFILES_DIR', d), \
                mock.patch.object(eng, '_host', lambda limits=True, wait=15.0: None), \
                mock.patch.object(eng, '_supervisor_enabled', lambda port=None: False), \
                mock.patch.object(eng, 'CHROME_EXEC', '/nonexistent/chrome'), \
                mock.patch.object(eng.subprocess, 'Popen', fake_popen), \
                mock.patch.dict(sys.modules, {'proxy_bridge': mock.Mock(start_local_proxy_tunnel=fake_tunnel)}):
            kw = {} if webrtc is None else {'webrtc': webrtc}
            eng.launch_stealth_profile('wr1', 'wr1', 1920, 1080, 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36',
                                       proxy_str, 9222, 'about:blank', cpu_cores=8, memory_gb=16, timezone_id='Asia/Kolkata', **kw)
        return seen['args']

    @staticmethod
    def _policy_args(args):
        return [a for a in args if 'webrtc-ip-handling-policy' in a]

    def test_every_mode_and_proxy_state_gets_the_expected_switch(self):
        for (mode, proxy), want in EXPECTED_FLAG.items():
            args = self._launch(mode, 'socks5://1.2.3.4:1080' if proxy else '')
            self.assertEqual(self._policy_args(args), [want] if want else [], (mode, proxy))

    def test_no_launch_passes_an_enable_features_switch_for_webrtc(self):
        for (mode, proxy) in EXPECTED_FLAG:
            args = self._launch(mode, 'socks5://1.2.3.4:1080' if proxy else '')
            # one switch, and not for WebRTC (it turns on navigator.globalPrivacyControl, which an ordinary Chrome has; fix 23)
            self.assertEqual([a for a in args if a.startswith('--enable-features=')], [eng.ENGINE_FEATURES_ARG], (mode, proxy))
            self.assertNotIn('WebRtc', eng.ENGINE_FEATURES_ARG)

    def test_a_profile_saved_before_fix_14_behaves_as_before_for_a_direct_launch(self):
        self.assertEqual(self._policy_args(self._launch('Proxy IP')), [])
        self.assertEqual(self._policy_args(self._launch(None)), [])

    def test_a_proxied_profile_with_the_old_value_is_still_protected_and_with_the_working_switch(self):
        self.assertEqual(self._policy_args(self._launch('Proxy IP', 'http://1.2.3.4:8080')), [SWITCH + '=disable_non_proxied_udp'])

    def test_the_old_switch_is_gone(self):
        for proxy in ('', 'socks5://1.2.3.4:1080'):
            self.assertFalse([a for a in self._launch('Chrome', proxy) if OLD_SWITCH in a])


class ConfigAndLauncherFile(unittest.TestCase):
    @staticmethod
    def _config_webrtc(webrtc):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(eng, '_host', lambda limits=True, wait=15.0: None):
            ext = eng.prepare_profile_extension('p1', d, 'Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)',
                                                8, 16, useragent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36',
                                                webrtc=webrtc, cdp_workers=True)
            return config_of_file(ext)['webrtc']

    def test_the_page_is_told_the_canonical_mode(self):
        self.assertEqual(self._config_webrtc('Disabled'), 'Disabled')
        self.assertEqual(self._config_webrtc('Chrome'), 'Chrome')
        self.assertEqual(self._config_webrtc('Engine'), 'Engine')
        self.assertEqual(self._config_webrtc('Proxy IP'), 'Engine')          # an old profile
        self.assertEqual(self._config_webrtc('nonsense'), 'Engine')

    def test_the_server_writes_the_same_switch_into_the_launcher_file(self):
        src = _read('launcher_bat.py')
        self.assertIn('profile_rules.webrtc_args(px_webrtc, bool(has_proxy))', src)
        self.assertIn("px_webrtc = profile_rules.webrtc_mode(px_cfg.get('webrtc'))", src)
        self.assertIn("webrtc_mode = profile_rules.webrtc_mode(proxy.get('webrtc'))", _read('server.py'))
        for name in ('server.py', 'launcher_bat.py', 'api.py', 'api_input.py'):
            self.assertNotIn(OLD_SWITCH, _read(name))
            self.assertNotIn("'Proxy IP'", _read(name))

    def test_the_dashboard_builds_no_command_of_its_own_and_has_no_old_switch_or_label(self):
        """The text in the command line window comes from the server, the same place that makes the .bat file (tests below)."""
        src = _read('app.js')
        for switch in ('--proxy-server', '--user-data-dir', '--remote-debugging-port', '--load-extension'):
            self.assertNotIn(switch, src)
        self.assertNotIn(OLD_SWITCH, src)
        self.assertNotIn('Proxy IP (Spoofed)', src)
        for label in ('Engine default', 'Public IP only', 'Disable WebRTC'):
            self.assertIn(label, src)
        for value in ('value="Engine"', 'value="Chrome"', 'value="Disabled"'):
            self.assertIn(value, src)

    def test_no_file_still_passes_the_old_switch(self):
        for name in ('stealth_engine.py', 'server.py', 'launcher_bat.py', 'api.py', 'app.js', 'profile_rules.py', os.path.join('src', 'data', 'profileRules.js')):
            for line in _read(name).splitlines():
                if OLD_SWITCH in line:
                    self.assertTrue(line.lstrip().startswith(('#', '//', '"""')) or 'until fix 14' in line or 'old switch' in line, '%s: %s' % (name, line.strip()[:120]))


import test_server_profiles as _tsp  # noqa: E402  (the module, not its test class: importing the class would run its tests twice)
_ServerHarness, _profile = _tsp.ServerProfileRuleTests, _tsp.profile


class LauncherFileThroughTheRealServer(unittest.TestCase):
    """The .bat file the dashboard offers is written by the real server from the stored profile: its switch must follow the profile's mode."""
    setUpClass = classmethod(_ServerHarness.setUpClass.__func__)
    tearDownClass = classmethod(_ServerHarness.tearDownClass.__func__)
    call = _ServerHarness.call

    def _bat(self, stored_mode, proxy):
        pid = 'wr-%s-%s' % (str(stored_mode).replace(' ', '_'), 'p' if proxy else 'd')
        p = _profile(pid, 'Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 (0x00002503) Direct3D11 vs_5_0 ps_5_0, D3D11)', 8, 16, 1920, 1080, 'Windows 11')
        p['proxy'] = {'enabled': bool(proxy), 'type': 'SOCKS5', 'ip': '1.2.3.4' if proxy else '', 'port': '1080' if proxy else '', 'webrtc': stored_mode}
        if stored_mode is None:
            del p['proxy']['webrtc']
        self.assertEqual(self.call('POST', '/api/profiles/save', {'profiles': [p]})[0], 200)
        status, data = self.call('GET', '/api/profile/prepare-cli?id=' + pid)
        self.assertEqual(status, 200, data)
        self.shown = data
        with open(data['launcherPath'], encoding='utf-8') as f:
            return f.read()

    def test_the_launcher_file_follows_the_profiles_mode(self):
        for stored in ('Engine', 'Chrome', 'Disabled', 'Proxy IP', None):
            for proxy in (False, True):
                bat = self._bat(stored, proxy)
                want = EXPECTED_FLAG[(pr.webrtc_mode(stored), proxy)]
                found = [w for w in bat.split() if 'webrtc-ip-handling-policy' in w]
                self.assertEqual(found, [want] if want else [], (stored, proxy, bat))
                self.assertNotIn(OLD_SWITCH, bat)
                self.assertEqual([w for w in bat.split() if w.startswith('--enable-features=')], ['--enable-features=GlobalPrivacyControlApi'], (stored, proxy, bat))
                for kind in ('cmd', 'powershell'):              # what the dashboard shows for the Command Prompt and PowerShell
                    text = self.shown[kind]
                    self.assertEqual([w.strip("'") for w in text.split() if 'webrtc-ip-handling-policy' in w], [want] if want else [], (stored, proxy, text))


class InjectOnlyActsForDisabled(unittest.TestCase):
    """The real inject.js in a real browser (same harness as the other browser tests)."""

    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise unittest.SkipTest('Playwright is not installed')
        chromium = os.environ.get('GHOSTCORE_TEST_CHROMIUM', '/opt/pw-browsers/chromium-1243/chrome-linux64/chrome')
        if not os.path.exists(chromium):
            raise unittest.SkipTest('no Chromium at %s (set GHOSTCORE_TEST_CHROMIUM)' % chromium)
        script = """async () => {
          const t = (f) => { try { return f(); } catch (e) { return 'ERR:' + e.message; } };
          const family = (g) => Object.getOwnPropertyNames(g).filter(x => /^(webkitRTC|RTC)/.test(x)).sort();
          const fr = document.createElement('iframe'); document.body.appendChild(fr);
          const w = new Worker(URL.createObjectURL(new Blob([window.__shim + ';self.onmessage = () => postMessage(Object.getOwnPropertyNames(self).filter(x => /^(webkitRTC|RTC)/.test(x)).sort());'])));
          const inWorker = await new Promise(res => { w.onmessage = e => res(e.data); w.postMessage(1); });
          return { type: typeof RTCPeerConnection, webkit: typeof webkitRTCPeerConnection,
                   inWin: 'RTCPeerConnection' in window, webkitIn: 'webkitRTCPeerConnection' in window,
                   family: family(window), inFrame: family(fr.contentWindow), inWorker: inWorker,
                   sessionDescription: typeof RTCSessionDescription, dataChannel: typeof RTCDataChannel,
                   native: t(() => /\\[native code\\]/.test(Function.prototype.toString.call(RTCPeerConnection))),
                   same: t(() => RTCPeerConnection === window.webkitRTCPeerConnection),
                   ctorOfProto: t(() => RTCPeerConnection.prototype.constructor === RTCPeerConnection),
                   sdpTouched: t(() => RTCPeerConnection.prototype.createOffer.toString().indexOf('filterSdp') >= 0),
                   hasOwn: t(() => Object.prototype.hasOwnProperty.call(window, 'RTCPeerConnection')) };
        }"""
        cls.out = {}
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=chromium, headless=True, args=['--no-sandbox'])
            try:
                for mode in (None, 'Engine', 'Chrome', 'Proxy IP', 'Disabled'):
                    ctx = browser.new_context()
                    if mode is not None:
                        ctx.add_init_script(page_script(profile('wr', webrtc=mode, cpuCores=8, memoryGb=16)))
                    page = ctx.new_page()
                    page.goto('about:blank')
                    shim = eng.build_worker_shim(16, 'Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4060 Ti (0x00002803) Direct3D11 vs_5_0 ps_5_0, D3D11)',
                                                 'Win32', rtc_off=(mode == 'Disabled'))
                    page.evaluate('window.__shim = ' + json.dumps(shim))
                    cls.out[mode] = page.evaluate(script)
                    ctx.close()
            finally:
                browser.close()

    def test_engine_chrome_and_old_modes_leave_the_browsers_own_function_alone(self):
        plain = self.out[None]
        self.assertEqual(plain['type'], 'function')
        for mode in ('Engine', 'Chrome', 'Proxy IP'):
            self.assertEqual(self.out[mode], plain, mode)           # exactly what the untouched browser shows
            self.assertTrue(self.out[mode]['native'] is True and self.out[mode]['ctorOfProto'] is True, mode)

    def test_disabled_removes_both_constructors(self):
        d = self.out['Disabled']
        self.assertEqual((d['type'], d['webkit']), ('undefined', 'undefined'))

    def test_disabled_removes_the_names_too_in_the_page_in_frames_and_in_workers(self):
        """Fix 17.  Fix 16 left 'RTCPeerConnection' in window (value undefined) and RTCSessionDescription / RTCIceCandidate / RTCDataChannel
        / RTCRtpSender as working functions: a page could tell that WebRTC had been switched off.  A browser without WebRTC has none of the names."""
        d, plain = self.out['Disabled'], self.out[None]
        self.assertFalse(d['hasOwn'])
        self.assertEqual((d['inWin'], d['webkitIn']), (False, False))
        self.assertEqual((d['sessionDescription'], d['dataChannel']), ('undefined', 'undefined'))
        self.assertEqual((d['family'], d['inFrame'], d['inWorker']), ([], [], []))
        # and the untouched browser has them all (24 in a page, 5 in a worker in Chrome 158; the exact number follows the browser)
        self.assertTrue(plain['inWin'] and len(plain['family']) >= 10)
        self.assertEqual(plain['family'], plain['inFrame'])
        self.assertTrue(len(plain['inWorker']) >= 1)

    def test_the_other_modes_keep_every_name_in_the_page_frames_and_workers(self):
        plain = self.out[None]
        for mode in ('Engine', 'Chrome', 'Proxy IP'):
            for key in ('inWin', 'webkitIn', 'family', 'inFrame', 'inWorker'):
                self.assertEqual(self.out[mode][key], plain[key], (mode, key))

    def test_the_worker_shim_removes_the_worker_names_only_when_asked(self):
        off = eng.build_worker_shim(16, 'v', 'r', 'Win32', rtc_off=True)
        on = eng.build_worker_shim(16, 'v', 'r', 'Win32')
        self.assertIn('if (true) for (const name of', off)
        self.assertIn('if (false) for (const name of', on)

    def test_the_engine_passes_the_mode_to_both_worker_paths(self):
        """with the DevTools supervisor (build_cdp_settings) and without it (the extension's copy in config.js)"""
        self.assertIn("'Disabled'", _read('stealth_engine.py'))
        with_off = eng.build_cdp_settings('ua', 1920, 1080, 'v', 'r', 8, 16, webrtc_off=True)
        without = eng.build_cdp_settings('ua', 1920, 1080, 'v', 'r', 8, 16)
        self.assertIn('if (true) for (const name of', with_off['worker_shim'])
        self.assertIn('if (false) for (const name of', without['worker_shim'])
        src = _read('stealth_engine.py')
        self.assertIn("webrtc_off=(webrtc_mode == 'Disabled')", src)
        self.assertIn("rtc_off=mode == 'Disabled'", src)

    def test_the_dead_block_is_gone(self):
        src = _read('ghostcore_extension', 'inject.js')
        self.assertNotIn('WebRTCProxy', src)
        self.assertNotIn('filterSdp', src)
        self.assertNotIn("'Proxy IP'", src)


if __name__ == '__main__':
    unittest.main()

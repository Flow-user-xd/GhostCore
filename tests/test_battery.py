"""The battery (fix 21).

Found 2026-12-08 on BrowserLeaks, comparing a profile's `navigator.getBattery()` with an untouched Chrome:
  * the profile's object was a plain object, not the browser's BatteryManager: `b instanceof BatteryManager` false, eleven own keys (a real one
    has none), constructor `Object`;
  * every discharging profile said dischargingTime 14400 (4 h) whatever the level, and a charging one said chargingTime 1200 (Windows has no
    charging time: Chrome prints Infinity, or 0 when the battery is full);
  * 2 of 3 random profiles claim a desktop GPU, and a desktop reports no battery (level 1, charging, 0, Infinity), yet the profile discharged.
Now the browser's own BatteryManager stays and only its four state getters report the profile's state.

The browser tests drive Chromium through Playwright (skipped without it) and compare with the same page in an untouched Chromium.
"""
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
import profile_rules  # noqa: E402
import stealth_engine as se  # noqa: E402

CHROMIUM = os.environ.get('GHOSTCORE_TEST_CHROMIUM', '/opt/pw-browsers/chromium-1243/chrome-linux64/chrome')
PROPS = ('level', 'charging', 'chargingTime', 'dischargingTime')
PAGE = '<!doctype html><title>battery</title><body></body>'


def _inject():
    with open(os.path.join(ROOT, 'ghostcore_extension', 'inject.js'), encoding='utf-8') as f:
        return f.read()


def _cfg(profile_id, machine_class):
    s = se.compute_profile_fingerprint_seeds(profile_id)
    return {'profileId': profile_id, 'machineClass': machine_class, 'canvasR': s['canvasR'], 'canvasG': s['canvasG'], 'canvasB': s['canvasB'],
            'canvasStride': s['canvasStride'], 'canvasSalt': s['canvasSalt'], 'canvasPhase': s['canvasPhase'], 'audioNoise': s['audioNoise']}


READ = """async () => {
  const num = v => (v === Infinity ? 'Infinity' : v);
  const vals = b => [b.level, b.charging, b.chargingTime, b.dischargingTime].map(num);
  const out = {};
  const b = await navigator.getBattery();
  out.vals = vals(b);
  out.inst = b instanceof BatteryManager;
  out.own = Object.getOwnPropertyNames(b);
  out.tag = Object.prototype.toString.call(b);
  out.ctor = Object.getPrototypeOf(b).constructor.name;
  out.same = (await navigator.getBattery()) === b;
  out.getBattery = navigator.getBattery.toString();
  out.getters = {};
  for (const p of ['level', 'charging', 'chargingTime', 'dischargingTime']) {
    const d = Object.getOwnPropertyDescriptor(BatteryManager.prototype, p);
    out.getters[p] = { name: d.get.name, len: d.get.length, str: d.get.toString(), enumerable: d.enumerable, configurable: d.configurable, set: typeof d.set };
  }
  const f = document.createElement('iframe'); document.body.appendChild(f);
  const pristine = f.contentWindow.Function.prototype.toString;
  out.pristine = pristine.call(Object.getOwnPropertyDescriptor(BatteryManager.prototype, 'level').get);
  try { Object.getOwnPropertyDescriptor(BatteryManager.prototype, 'level').get.call({}); out.foreign = 'no error'; }
  catch (e) { out.foreign = e.name + ': ' + e.message; }
  try { void BatteryManager.prototype.charging; out.protoRead = 'no error'; } catch (e) { out.protoRead = e.name + ': ' + e.message; }
  const fb = await f.contentWindow.navigator.getBattery();
  out.frameVals = vals(fb);
  out.frameInst = fb instanceof f.contentWindow.BatteryManager;
  out.handlers = ['onchargingchange', 'onchargingtimechange', 'ondischargingtimechange', 'onlevelchange'].map(k => k in b && b[k] === null);
  return out;
}"""


def _browser(pw):
    return pw.chromium.launch(executable_path=CHROMIUM, headless=True, args=['--no-sandbox'])


def _read(browser, cfg, script=READ):
    ctx = browser.new_context()
    try:
        if cfg is not None:
            ctx.add_init_script('window.__ghost_tmp_cfg__ = ' + json.dumps(cfg) + ';\n' + _inject() + '\n//# sourceURL=chrome-extension://ghostcore/inject.js')
        # http://localhost is a secure context, so navigator.getBattery exists; the page is answered here, no server is needed
        ctx.route('**/*', lambda route: route.fulfill(status=200, content_type='text/html', body=PAGE))
        page = ctx.new_page()
        page.goto('http://localhost/')
        return page.evaluate(script)
    finally:
        ctx.close()


def _valid_windows_state(v):
    """A state that Chrome on Windows can print: [level, charging, chargingTime, dischargingTime] ('Infinity' for Infinity)."""
    level, charging, ct, dt = v
    if not (isinstance(level, (int, float)) and 0 <= level <= 1 and abs(level * 100 - round(level * 100)) < 1e-9):
        return False
    if charging:
        return dt == 'Infinity' and ct == (0 if level == 1 else 'Infinity')
    return ct == 'Infinity' and isinstance(dt, int) and dt > 0


class SourceGuards(unittest.TestCase):
    def test_the_stand_in_object_is_gone(self):
        js = _inject()
        i = js.index('// 10. BATTERY STATUS API')
        block = js[i:js.index('// 11. NAVIGATOR PLUGINS', i)]
        for gone in ('mockBattery', 'Promise.resolve', '14400', 'batcharge'):
            self.assertFalse(gone in block, 'the battery block still has %r' % gone)
        self.assertFalse('mockBattery' in js)

    def test_the_getters_are_wrapped_like_the_navigator_ones(self):
        js = _inject()
        self.assertIn('BRAND.add(BatteryManager.prototype)', js, 'a getter on BatteryManager.prototype must refuse foreign receivers like the native one')

    def test_getBattery_itself_is_not_replaced(self):
        js = _inject()
        i = js.index('// 10. BATTERY STATUS API')
        block = js[i:js.index('// 11. NAVIGATOR PLUGINS', i)]
        self.assertNotIn("'getBattery'", block.replace("`getBattery()`", ''))


class MachineClassTests(unittest.TestCase):
    def test_every_catalog_gpu_has_the_class_of_its_kind(self):
        for g in profile_rules.GPUS:
            want = 'laptop' if g['kind'].startswith('laptop') else 'desktop'
            self.assertEqual(se.machine_class(g['vendor'], g['renderer']), want, g['name'])

    def test_both_classes_exist(self):
        classes = {se.machine_class(g['vendor'], g['renderer']) for g in profile_rules.GPUS}
        self.assertEqual(classes, {'laptop', 'desktop'})

    def test_a_card_the_catalog_does_not_know_is_a_desktop(self):
        self.assertEqual(se.machine_class('Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA Quadro FX 1 (0x00000001) Direct3D11 vs_5_0 ps_5_0, D3D11)'), 'desktop')
        self.assertEqual(se.machine_class('', ''), 'desktop')
        self.assertEqual(se.machine_class(None, None), 'desktop')

    def test_a_failure_in_the_lookup_is_a_desktop(self):
        with mock.patch.object(profile_rules, 'gpu_spec', side_effect=RuntimeError('boom')):
            self.assertEqual(se.machine_class('x', 'y'), 'desktop')

    def test_config_js_carries_the_class_of_the_claimed_gpu(self):
        import re
        import tempfile
        host = dict(source='browser', threads=12, deviceMemory=16, screen=[1920, 1080], avail=[1920, 1032], dpr=1.0, os='Windows 11', platformVersion='19.0.0')
        ua = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36'
        for kind_prefix, want in (('laptop', 'laptop'), ('desktop', 'desktop')):
            g = next(x for x in profile_rules.GPUS if x['kind'].startswith(kind_prefix))
            with tempfile.TemporaryDirectory() as d, mock.patch.object(se, '_host', lambda limits=True, wait=15.0: host):
                ext = se.prepare_profile_extension('p-%s' % want, d, g['vendor'], g['renderer'], 8, 16, width=1920, height=1080, useragent=ua,
                                                   os_name='Windows 11', cdp_workers=True)
                with open(os.path.join(ext, 'config.js'), encoding='utf-8') as f:
                    text = f.read()
            self.assertEqual(re.search(r"machineClass: \"(\w+)\"", text).group(1), want, g['name'])


class BatteryInTheBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise unittest.SkipTest('Playwright is not installed')
        if not os.path.exists(CHROMIUM):
            raise unittest.SkipTest('no Chromium at %s (set GHOSTCORE_TEST_CHROMIUM)' % CHROMIUM)
        cls.pw = sync_playwright().start()
        cls.browser = _browser(cls.pw)
        cls.native = _read(cls.browser, None)
        cls.desktop = _read(cls.browser, _cfg('desktop-profile', 'desktop'))
        cls.laptops = {}
        for i in range(160):
            pid = 'laptop-profile-%d' % i
            cls.laptops[pid] = _read(cls.browser, _cfg(pid, 'laptop'), 'async () => { const b = await navigator.getBattery(); return [b.level, b.charging, b.chargingTime, b.dischargingTime].map(v => v === Infinity ? "Infinity" : v); }')
        cls.laptop_full = _read(cls.browser, _cfg('laptop-profile-0', 'laptop'))
        cls.laptop_again = _read(cls.browser, _cfg('laptop-profile-0', 'laptop'))

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
        finally:
            cls.pw.stop()

    # ---- the object is the browser's
    def test_it_is_still_a_BatteryManager(self):
        for run in (self.native, self.desktop, self.laptop_full):
            self.assertTrue(run['inst'])
            self.assertEqual(run['ctor'], 'BatteryManager')
            self.assertEqual(run['tag'], '[object BatteryManager]')

    def test_it_has_no_own_keys_like_the_browsers(self):
        self.assertEqual(self.native['own'], [])
        self.assertEqual(self.desktop['own'], [])
        self.assertEqual(self.laptop_full['own'], [])

    def test_getBattery_is_the_browsers_own_function_and_answers_one_object(self):
        self.assertEqual(self.desktop['getBattery'], self.native['getBattery'])
        self.assertTrue(self.desktop['same'])
        self.assertTrue(self.native['same'])

    def test_the_four_getters_look_like_the_browsers(self):
        for p in PROPS:
            n, g = self.native['getters'][p], self.desktop['getters'][p]
            self.assertEqual(g, n, p)
            self.assertEqual(g['name'], 'get ' + p)
            self.assertEqual(g['str'], 'function get %s() { [native code] }' % p)

    def test_a_fresh_frame_prints_the_getters_as_native_too(self):
        for p in ('level',):
            self.assertEqual(self.desktop['pristine'], self.native['pristine'])
        self.assertEqual(self.desktop['pristine'], 'function get level() { [native code] }')

    def test_a_foreign_receiver_gets_the_browsers_error(self):
        self.assertEqual(self.desktop['foreign'], self.native['foreign'])
        self.assertIn('Illegal invocation', self.desktop['foreign'])
        self.assertEqual(self.desktop['protoRead'], self.native['protoRead'])

    def test_the_event_handler_properties_are_the_browsers(self):
        self.assertEqual(self.desktop['handlers'], self.native['handlers'])
        self.assertEqual(self.desktop['handlers'], [True] * 4)

    def test_a_frame_has_the_same_state_and_its_own_BatteryManager(self):
        self.assertEqual(self.desktop['frameVals'], self.desktop['vals'])
        self.assertEqual(self.laptop_full['frameVals'], self.laptop_full['vals'])
        self.assertTrue(self.desktop['frameInst'])
        self.assertTrue(self.laptop_full['frameInst'])

    # ---- the state
    def test_a_desktop_reports_what_chrome_prints_without_a_battery(self):
        self.assertEqual(self.desktop['vals'], [1, True, 0, 'Infinity'])
        # this Chromium runs on a machine without a battery, so the untouched browser shows the same four values
        self.assertEqual(self.native['vals'], [1, True, 0, 'Infinity'])

    def test_every_laptop_state_is_one_windows_can_print(self):
        bad = {k: v for k, v in self.laptops.items() if not _valid_windows_state(v)}
        self.assertEqual(bad, {})

    def test_laptops_have_all_three_states_in_believable_shares(self):
        full = sum(1 for v in self.laptops.values() if v[1] and v[0] == 1)
        charging = sum(1 for v in self.laptops.values() if v[1] and v[0] != 1)
        battery = sum(1 for v in self.laptops.values() if not v[1])
        n = len(self.laptops)
        self.assertEqual(full + charging + battery, n)
        self.assertGreater(full / n, 0.20)
        self.assertGreater(charging / n, 0.08)
        self.assertGreater(battery / n, 0.30)
        self.assertGreater(battery, charging)

    def test_the_time_left_fits_the_level_and_is_not_one_number(self):
        rows = [v for v in self.laptops.values() if not v[1]]
        hours = [v[3] / (v[0] * 3600.0) for v in rows]
        self.assertTrue(all(3.2 <= h <= 9.8 for h in hours), (min(hours), max(hours)))
        self.assertGreater(len({v[3] for v in rows}), len(rows) * 0.9, 'dischargingTime must not repeat from profile to profile (it was always 14400)')
        self.assertNotIn(14400, {v[3] for v in rows})

    def test_levels_are_whole_percents_and_vary(self):
        levels = [v[0] for v in self.laptops.values() if v[0] != 1]
        self.assertTrue(all(0.12 <= l <= 0.96 for l in levels))
        self.assertGreater(len(set(levels)), 30)

    def test_a_profile_keeps_its_state(self):
        self.assertEqual(self.laptop_full['vals'], self.laptop_again['vals'])
        self.assertEqual(self.laptop_full['vals'], self.laptops['laptop-profile-0'])

    def test_a_missing_class_means_no_battery(self):
        run = _read(self.browser, {k: v for k, v in _cfg('x', 'laptop').items() if k != 'machineClass'})
        self.assertEqual(run['vals'], [1, True, 0, 'Infinity'])


class _Exp(dict):
    def __missing__(self, key):
        return 158 if key == 'chrome_major' else ['en-US', 'en']


NATIVE_BATTERY = {'present': True, 'inst': True, 'own': 0, 'ctor': 'BatteryManager', 'getter': 'function get level() { [native code] }', 'vals': [0.64, False, 'Infinity', 9120]}
DESKTOP_GPU = next(g for g in profile_rules.GPUS if g['kind'].startswith('desktop'))
LAPTOP_GPU = next(g for g in profile_rules.GPUS if g['kind'].startswith('laptop'))


def _judge(ghost_battery, gpu, native_battery=NATIVE_BATTERY):
    sys.path.insert(0, os.path.join(ROOT, 'tests', 'mismatch_probe'))
    import check
    exp = _Exp(vendor=gpu['vendor'], renderer=gpu['renderer'])
    rows = check.evaluate({'main': {}, 'battery': native_battery}, {'main': {}, 'battery': ghost_battery}, exp)
    return [(status, name) for status, name, _ in rows if 'attery' in name]


def _good(vals, **kw):
    return dict(NATIVE_BATTERY, vals=vals, **kw)


def _status(rows, fragment):
    found = [st for st, name in rows if fragment in name]
    assert len(found) == 1, (fragment, rows)
    return found[0]


class ProbeChecks(unittest.TestCase):
    """The probe judges the battery on the user's PC: the same page in an untouched browser and in a profile."""

    def test_a_desktop_without_a_battery_passes_all_three(self):
        rows = _judge(_good([1, True, 0, 'Infinity']), DESKTOP_GPU)
        self.assertEqual([st for st, _ in rows if st != 'INFO'], ['PASS', 'PASS', 'PASS'])

    def test_the_plain_object_of_fix_20_and_before_fails_the_shape(self):
        rows = _judge(_good([0.92, False, 'Infinity', 14400], inst=False, own=11, ctor='Object'), LAPTOP_GPU)
        self.assertEqual(_status(rows, 'own BatteryManager'), 'FAIL')

    def test_a_desktop_claim_that_discharges_fails(self):
        rows = _judge(_good([0.92, False, 'Infinity', 11000]), DESKTOP_GPU)
        self.assertEqual(_status(rows, 'desktop-class GPU claim'), 'FAIL')
        self.assertEqual(_status(rows, 'can print'), 'PASS')

    def test_a_laptop_claim_may_be_on_battery_or_on_ac(self):
        for vals in ([0.64, False, 'Infinity', 9120], [0.5, True, 'Infinity', 'Infinity'], [1, True, 0, 'Infinity']):
            rows = _judge(_good(vals), LAPTOP_GPU)
            self.assertEqual([st for st, _ in rows if st != 'INFO'], ['PASS', 'PASS', 'PASS'], vals)

    def test_states_windows_cannot_print_fail(self):
        for vals in ([0.5, True, 1200, 'Infinity'],              # a charging time (Windows has none)
                     [0.5, True, 0, 'Infinity'],                 # 0 charging time while not full
                     [0.92, False, 'Infinity', 14400.5],         # a fraction of a second
                     [0.923, False, 'Infinity', 9000],           # not a whole percent
                     [0.5, False, 1200, 9000],                   # charging time while discharging
                     [0.5, True, 'Infinity', 9000],              # time left while charging
                     [1, False, 'Infinity', 'Infinity'],         # discharging without a time left
                     [1.5, True, 0, 'Infinity']):
            rows = _judge(_good(vals), LAPTOP_GPU)
            self.assertEqual(_status(rows, 'can print'), 'FAIL', vals)

    def test_nothing_is_judged_when_a_browser_has_no_getBattery(self):
        rows = _judge({'present': False}, DESKTOP_GPU)
        self.assertEqual([st for st, _ in rows], ['INFO'])
        rows = _judge(_good([1, True, 0, 'Infinity']), DESKTOP_GPU, native_battery={'present': False})
        self.assertEqual([st for st, _ in rows], ['INFO'])

    def test_the_probe_page_reads_the_battery(self):
        with open(os.path.join(ROOT, 'tests', 'mismatch_probe', 'probe.js'), encoding='utf-8') as f:
            js = f.read()
        self.assertIn('out.battery = await TA(', js)
        self.assertIn('b instanceof BatteryManager', js)


if __name__ == '__main__':
    unittest.main()

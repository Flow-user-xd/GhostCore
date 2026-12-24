"""Fix 23: the notification permission is the browser's own again, a profile's location is set in the browser itself, and the editor's
"Match to the proxy" box, coordinates and languages decide what a launch really uses (before, they were saved and never read).

The rules are tested without a browser.  The last two classes drive a real Chromium (GHOSTCORE_TEST_CHROMIUM, skipped without one) with
GhostCore's own supervisor and page script.  Run: python -m unittest tests.test_native_permissions_and_location -v"""
import asyncio
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
import cdp_supervisor  # noqa: E402
import stealth_engine as se  # noqa: E402

COPY = ['server.py', 'secure_store.py', 'client_hints.py', 'gpu_strings.py', 'os_support.py', 'stealth_engine.py', 'cdp_supervisor.py', 'proxy_bridge.py', 'store.py',
        'cdp_client.py', 'cookie_ops.py', 'geo_lookup.py', 'host_info.py', 'profile_rules.py']
CHROMIUM = os.environ.get('GHOSTCORE_TEST_CHROMIUM', '/opt/pw-browsers/chromium-1243/chrome-linux64/chrome')
REAL = CHROMIUM.replace('/chrome-linux64/', '/real/chrome-linux64/')
BINARY = REAL if os.path.exists(REAL) else CHROMIUM

PROXY = {'enabled': True, 'type': 'SOCKS5', 'ip': '192.0.2.10', 'port': '1080'}
EXIT = {'timezone': 'Europe/Berlin', 'locale': 'de-DE', 'acceptLanguage': 'de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7', 'lat': 50.11, 'lng': 8.68, 'countryCode': 'DE', 'location': 'Frankfurt'}
ENTRY = dict(EXIT, timezone='Asia/Tokyo', locale='ja-JP', acceptLanguage='ja-JP,ja;q=0.9', lat=35.7, lng=139.7, countryCode='JP', location='Tokyo')
OFF = dict(PROXY, autoGeo=False, acceptLanguage='fr-FR, fr', lat=48.85, lng=2.35)

SCENARIO = r'''
import json, os, sys
sys.path.insert(0, os.getcwd())
import server
from unittest import mock
out = []
for case in json.loads(sys.stdin.read()):
    with mock.patch.object(server, 'resolve_exit_geo', return_value=case.get('exit')), mock.patch.object(server, 'resolve_ip_geolocation', return_value=case.get('entry')), \
            mock.patch.object(server, '_repair_profiles', lambda *a, **k: None), mock.patch.object(server, '_host', lambda *a, **k: None):
        if case['what'] == 'geo':
            r = server.geolocation_for_launch(case['proxy'], **case.get('more', {}))
        elif case['what'] == 'launch':
            r = list(server.geo_for_launch(case['proxy'], '', case['proxy'].get('acceptLanguage', '')))
        elif case['what'] == 'clean':
            r = server.clean_accept_language(case['text'])
        elif case['what'] == 'save':
            server.save_profiles([{'id': 'p1', 'name': 'p1', 'os': 'Windows 11', 'proxy': case['proxy']}])
            r = server._profiles_store.read()[0]['proxy']
        out.append(r)
print('RESULT=' + json.dumps(out))
'''


class WhatALaunchUses(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='gc_loc_')
        cls.app = os.path.join(cls.tmp, 'app')
        os.makedirs(cls.app)
        for name in COPY:
            shutil.copy(os.path.join(ROOT, name), cls.app)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def ask(self, *cases):
        env = dict(os.environ, HOME=self.tmp, USERPROFILE=self.tmp, PYTHONIOENCODING='utf-8', GHOSTCORE_GEO_LOOKUP='0', GHOSTCORE_HOST_SNAPSHOT='0')
        res = subprocess.run([sys.executable, '-c', SCENARIO], cwd=self.app, env=env, input=json.dumps(cases), capture_output=True, text=True, timeout=60, encoding='utf-8', errors='replace')
        line = next((ln for ln in res.stdout.splitlines() if ln.startswith('RESULT=')), None)
        self.assertIsNotNone(line, (res.stdout + res.stderr)[-1500:])
        return json.loads(line[7:])

    def test_the_box_on_takes_the_position_of_the_exit_address(self):
        a, b, c = self.ask({'what': 'geo', 'proxy': PROXY, 'exit': EXIT, 'entry': ENTRY}, {'what': 'geo', 'proxy': PROXY, 'exit': None, 'entry': ENTRY},
                           {'what': 'geo', 'proxy': dict(PROXY, autoGeo=True, lat=1, lng=2), 'exit': EXIT})
        self.assertEqual(a, {'lat': 50.11, 'lng': 8.68, 'source': 'exit'})
        self.assertEqual(b, {'lat': 35.7, 'lng': 139.7, 'source': 'entry'})
        self.assertEqual(self.ask({'what': 'geo', 'proxy': PROXY, 'exit': EXIT, 'entry': ENTRY, 'more': {'exit_known': False}})[0]['source'], 'entry', 'a failed lookup is not repeated')
        self.assertEqual(c['source'], 'exit', 'coordinates left over in the profile do not win while the box is on')

    def test_a_proxied_profile_without_a_known_position_never_shows_this_pcs(self):
        got = self.ask({'what': 'geo', 'proxy': PROXY}, {'what': 'geo', 'proxy': PROXY, 'exit': dict(EXIT, lat=0.0, lng=0.0)},
                       {'what': 'geo', 'proxy': dict(PROXY, autoGeo=False), 'exit': EXIT}, {'what': 'geo', 'proxy': dict(PROXY, autoGeo=False, lat=95, lng=2), 'exit': EXIT})
        self.assertEqual(got, [{'unavailable': True}] * 4)

    def test_the_box_off_uses_what_was_typed(self):
        direct = {'enabled': False, 'ip': '', 'port': ''}
        got = self.ask({'what': 'geo', 'proxy': OFF, 'exit': EXIT}, {'what': 'geo', 'proxy': dict(direct, autoGeo=False, lat=0, lng=0)},
                       {'what': 'geo', 'proxy': dict(direct, autoGeo=False)}, {'what': 'geo', 'proxy': dict(direct, lat=48.0, lng=2.0)}, {'what': 'geo', 'proxy': direct})
        self.assertEqual(got[0], {'lat': 48.85, 'lng': 2.35, 'source': 'manual'})
        self.assertEqual(got[1], {'lat': 0.0, 'lng': 0.0, 'source': 'manual'}, '0 is a real coordinate')
        self.assertEqual(got[2:], [None, None, None], 'a direct profile that sets nothing is left alone')

    def test_typed_languages_win_only_with_the_box_off_and_the_time_zone_follows_the_proxy(self):
        off, on, junk = self.ask({'what': 'launch', 'proxy': OFF, 'exit': EXIT}, {'what': 'launch', 'proxy': dict(OFF, autoGeo=True), 'exit': EXIT},
                                 {'what': 'launch', 'proxy': dict(OFF, acceptLanguage='<b>, hindi language'), 'exit': EXIT})
        self.assertEqual(off, ['Europe/Berlin', 'fr-FR', 'fr-FR,fr;q=0.9', 'exit'])
        self.assertEqual(on, ['Europe/Berlin', 'de-DE', EXIT['acceptLanguage'], 'exit'])
        self.assertEqual(junk, on, 'an unusable list falls back to the proxy\'s language')

    def test_a_typed_list_is_put_into_chromes_format(self):
        got = self.ask(*[{'what': 'clean', 'text': t} for t in ('de-DE,de;q=0.9,en;q=0.8', ' hi-IN , hi ', 'en-US,en-us,en', '', 'x', 'en-US;q=0.5<script>')])
        self.assertEqual(got, ['de-DE,de;q=0.9,en;q=0.8', 'hi-IN,hi;q=0.9', 'en-US,en;q=0.9', '', '', 'en-US'])

    def test_saving_keeps_what_was_typed_and_drops_old_looked_up_coordinates(self):
        off, on, unknown = self.ask({'what': 'save', 'proxy': OFF, 'entry': ENTRY}, {'what': 'save', 'proxy': dict(PROXY, lat=1.0, lng=2.0), 'entry': ENTRY},
                                    {'what': 'save', 'proxy': dict(PROXY, lat=1.0, lng=2.0), 'entry': dict(ENTRY, lat=0.0, lng=0.0)})
        self.assertEqual((off['lat'], off['lng'], off['acceptLanguage'], off['locale'], off['timezone']), (48.85, 2.35, 'fr-FR,fr;q=0.9', 'fr-FR', 'Asia/Tokyo'))
        self.assertEqual((on['lat'], on['lng'], on['acceptLanguage']), (35.7, 139.7, 'ja-JP,ja;q=0.9'))
        self.assertNotIn('lat', unknown, 'coordinates of an earlier proxy must not stay')


class WhatTheBrowserIsTold(unittest.TestCase):
    def test_override_values(self):
        f = se.geolocation_override
        self.assertIsNone(f(None))
        for bad in ({'unavailable': True}, {'lat': 1}, {'lat': 'x', 'lng': 2}, {'lat': 91, 'lng': 0}, {'lat': 0, 'lng': 181}):
            self.assertEqual(f(bad), {}, bad)
        typed, looked = f({'lat': 48.85, 'lng': 2.35, 'source': 'manual'}, 'p1'), f({'lat': 48.85, 'lng': 2.35, 'source': 'exit'}, 'p1')
        self.assertEqual((typed['latitude'], typed['longitude']), (48.85, 2.35))
        self.assertTrue(18 <= typed['accuracy'] < 66 and 1200 <= looked['accuracy'] < 4800, (typed, looked))
        self.assertEqual(typed, f({'lat': 48.85, 'lng': 2.35, 'source': 'manual'}, 'p1'), 'steady for one profile')
        self.assertGreater(len({f({'lat': 1, 'lng': 1, 'source': 'exit'}, 'p%d' % i)['accuracy'] for i in range(30)}), 20, 'not one value shared by every profile')

    def test_only_tabs_get_it_and_only_when_it_is_set(self):
        for settings, want in (({}, []), ({'geolocation': {}}, [{}]), ({'geolocation': {'latitude': 1.0}}, [{'latitude': 1.0}])):
            for kind in ('page', 'iframe'):
                sent = []
                sup = cdp_supervisor.CdpSupervisor.__new__(cdp_supervisor.CdpSupervisor)
                sup.s, sup._types = settings, {'s': kind}

                async def fake(sid, method, params=None, sent=sent):
                    sent.append((method, params))
                sup._try = fake
                asyncio.run(sup._page_overrides('s'))
                self.assertEqual([p for m, p in sent if m == 'Emulation.setGeolocationOverride'], want if kind == 'page' else [], (settings, kind))

    def test_the_page_script_no_longer_touches_permissions_notifications_or_location(self):
        with open(os.path.join(ROOT, 'ghostcore_extension', 'inject.js'), encoding='utf-8') as f:
            code = '\n'.join(ln for ln in f.read().splitlines() if not ln.lstrip().startswith('//'))
        for word in ('Permissions.prototype', 'PermissionStatus', 'Notification', 'Geolocation', 'getCurrentPosition'):
            self.assertNotIn(word, code)

    def test_no_file_names_a_windows_account(self):
        for name in ('app.js', 'server.py', 'stealth_engine.py', os.path.join('tests', 'chromium_modal_check.py')):
            with open(os.path.join(ROOT, name), encoding='utf-8') as f:
                found = set(re.findall(r'[Cc]:\\+Users\\+([A-Za-z0-9._-]+)', f.read())) - {'Username', 'Public'}
            self.assertEqual(found, set(), name)


class _Site(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.end_headers()
        self.wfile.write(b'<!doctype html><title>t</title><body>x</body>')


ASK = r'''(async () => { const T = (f, d) => { try { return f(); } catch (e) { return 'ERR:' + e.message; } }; const TA = async f => { try { return await f(); } catch (e) { return 'ERR:' + e.message; } }; const out = { seams: {} };
%s
out.seams.http = isSecureContext ? 'secure' : 'plain';
out.geo = await new Promise(r => { navigator.geolocation.getCurrentPosition(p => r([p.coords.latitude, p.coords.longitude, p.coords.accuracy, p instanceof GeolocationPosition]), e => r('code ' + e.code), { timeout: 3000 }); });
return out; })()'''


def _probe_snippet():
    with open(os.path.join(ROOT, 'tests', 'mismatch_probe', 'probe.js'), encoding='utf-8') as f:
        return f.read().split('/*notif:start*/')[1].split('/*notif:end*/')[0]


@unittest.skipUnless(os.path.exists(BINARY), 'no Chromium (set GHOSTCORE_TEST_CHROMIUM)')
class InARealBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import websockets  # noqa: F401
        except ImportError:
            raise unittest.SkipTest('the websockets package is not installed')
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), _Site)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def visit(self, host='127.0.0.1', settings=None, script=False):
        """Open the test page (with the supervisor and / or GhostCore's page script) and read what a website reads there."""
        import websockets
        ud = tempfile.mkdtemp(prefix='gc_loc_ud_')
        s = socket.socket()
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
        s.close()
        proc = subprocess.Popen([BINARY, '--headless=new', '--no-sandbox', '--no-first-run', '--user-data-dir=' + ud, '--remote-debugging-port=%d' % port,
                                 '--host-resolver-rules=MAP *.test 127.0.0.1', 'about:blank'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        sup = None
        try:
            for _ in range(80):
                try:
                    ws_url = json.load(urllib.request.urlopen('http://127.0.0.1:%d/json/version' % port, timeout=1))['webSocketDebuggerUrl']
                    break
                except OSError:
                    time.sleep(0.2)
            if settings is not None:
                sup = cdp_supervisor.CdpSupervisor(port, settings, log=lambda m: None).start()
                sup.ready.wait(15)
                time.sleep(0.7)

            async def drive():
                async with websockets.connect(ws_url, max_size=None) as ws:
                    n = [0]

                    async def call(method, params=None, sid=None):
                        n[0] += 1
                        mine = n[0]
                        await ws.send(json.dumps(dict({'id': mine, 'method': method, 'params': params or {}}, **({'sessionId': sid} if sid else {}))))
                        while True:
                            m = json.loads(await asyncio.wait_for(ws.recv(), 20))
                            if m.get('id') == mine:
                                return m.get('result') or m.get('error')
                    target = next(t for t in (await call('Target.getTargets'))['targetInfos'] if t['type'] == 'page')
                    sid = (await call('Target.attachToTarget', {'targetId': target['targetId'], 'flatten': True}))['sessionId']
                    await call('Browser.setPermission', {'permission': {'name': 'geolocation'}, 'setting': 'granted'})
                    if script:
                        cfg = {'profileId': 'p1', 'userAgent': '', 'chromeMajorVersion': '158', 'cpuCores': 2, 'memoryGb': 8, 'canvasStride': 8, 'cdpWorkers': True}
                        with open(os.path.join(ROOT, 'ghostcore_extension', 'inject.js'), encoding='utf-8') as f:
                            await call('Page.addScriptToEvaluateOnNewDocument', {'source': 'window.__ghost_tmp_cfg__ = %s;\n%s' % (json.dumps(cfg), f.read())}, sid)
                        await call('Page.enable', None, sid)
                    await call('Page.navigate', {'url': 'http://%s:%d/' % (host, self.port)}, sid)
                    await asyncio.sleep(1)
                    r = await call('Runtime.evaluate', {'expression': ASK % _probe_snippet(), 'awaitPromise': True, 'returnByValue': True}, sid)
                    return r['result'].get('value') or r
            return asyncio.run(drive())
        finally:
            if sup:
                sup.stop()
            proc.kill()
            proc.wait(10)
            shutil.rmtree(ud, ignore_errors=True)

    def test_the_notification_permission_is_native_on_secure_and_plain_pages(self):
        for host, permission, state in (('127.0.0.1', 'default', 'prompt'), ('site.test', 'denied', 'denied')):
            plain, ghost = self.visit(host), self.visit(host, script=True)
            self.assertEqual(ghost['seams'], plain['seams'], host)
            n = ghost['seams']['notif']
            self.assertEqual((n['permission'], n['state'], n['own'], n['real'], n['getter']), (permission, state, '', True, state), host)

    def test_a_website_gets_the_profiles_position_from_the_browser_itself(self):
        got = self.visit(settings={'geolocation': se.geolocation_override({'lat': 19.076, 'lng': 72.8777, 'source': 'manual'}, 'p1')}, script=True)['geo']
        self.assertEqual(got[:2] + got[3:], [19.076, 72.8777, True])
        self.assertTrue(18 <= got[2] < 66)

    def test_an_unknown_position_is_unavailable(self):
        self.assertEqual(self.visit(settings={'geolocation': {}})['geo'], 'code 2')


if __name__ == '__main__':
    unittest.main()

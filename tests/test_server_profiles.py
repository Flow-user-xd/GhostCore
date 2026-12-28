"""The server applies the hardware rules on its own: /api/host reports this PC, a saved profile that claims more than this PC has
(or a GPU / vendor / screen / system that do not belong together) comes back repaired, and a fresh install starts with profiles
this PC can honestly claim.  Runs the real server from a throw-away copy with a fake host snapshot.
Run: python -m unittest discover -s tests -v"""
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
import host_info  # noqa: E402
import profile_rules as pr  # noqa: E402

COPY = sorted(n for n in os.listdir(ROOT) if n.endswith('.py')) + ['index.html', 'index.css', 'app.js', 'boot.js', 'matrix_bg.js', 'rabbit.js', 'favicon.ico']
TOKEN = 'unit-test-token-0123456789abcdef0123456789'
HOST_RAW = {'threads': 12, 'deviceMemory': 16, 'screen': [1920, 1080], 'avail': [1920, 1032], 'dpr': 1,
            'uad': {'platformVersion': '19.0.0'}, 'uadPlatform': 'Windows',
            'gl': {'vendor': 'Google Inc. (AMD)', 'renderer': 'ANGLE (AMD, AMD Radeon(TM) Graphics (0x00001681) Direct3D11 vs_5_0 ps_5_0, D3D11)'},
            'webgpu': {'vendor': 'amd', 'architecture': 'rdna-2'}}


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def profile(pid, vendor, renderer, cores, ram, w, h, os_name):
    return {'id': pid, 'name': pid, 'os': os_name, 'browser': 'Chrome 153', 'useragent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/153.0.0.0',
            'resolution': {'width': w, 'height': h, 'dpr': 1}, 'hardware': {'cpuCores': cores, 'memoryGb': ram, 'webGlVendor': vendor, 'webGlRenderer': renderer, 'canvasNoise': 'Noise'},
            'proxy': {'enabled': False}, 'tags': []}


class ServerProfileRuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='gc_prof_')
        cls.app = os.path.join(cls.tmp, 'app')
        os.makedirs(cls.app)
        for name in COPY:
            if os.path.exists(os.path.join(ROOT, name)):
                shutil.copy(os.path.join(ROOT, name), cls.app)
        for folder in ('assets', 'src', 'ghostcore_extension'):
            if os.path.isdir(os.path.join(ROOT, folder)):
                shutil.copytree(os.path.join(ROOT, folder), os.path.join(cls.app, folder))
        # no profiles.json at all = a fresh install (the starter profiles); an empty saved list = "deleted on purpose" (tested below)
        # a snapshot of "this PC" the server will find: same browser key and Windows build as the server process computes
        snap = os.path.join(cls.tmp, 'host_snapshot.json')
        import stealth_engine
        key = str(stealth_engine.get_installed_chromium_version()[1] or '')
        old = host_info.SNAPSHOT_FILE
        host_info.SNAPSHOT_FILE = snap
        host_info._write_file(host_info._from_browser(HOST_RAW, key), key)
        host_info.SNAPSHOT_FILE = old
        cls.port = free_port()
        env = dict(os.environ, HOME=cls.tmp, USERPROFILE=cls.tmp, GHOSTCORE_PORT=str(cls.port), GHOSTCORE_GEO_LOOKUP='0', GHOSTCORE_ENGINE_CHECK='0', GHOSTCORE_API_TOKEN=TOKEN,
                   GHOSTCORE_HOST_SNAPSHOT_FILE=snap, GHOSTCORE_HOST_SNAPSHOT='0', PYTHONIOENCODING='utf-8')
        env.pop('GHOSTCORE_HOST_LIMITS', None)
        cls.proc = subprocess.Popen([sys.executable, 'server.py', '--no-browser'], cwd=cls.app, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                socket.create_connection(('127.0.0.1', cls.port), timeout=0.3).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError('server did not start')

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(5)
        except Exception:
            cls.proc.kill()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def call(self, method, path, body=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=15)
        c.request(method, path, body=json.dumps(body) if body is not None else None,
                  headers={'Host': f'127.0.0.1:{self.port}', 'X-GhostCore-Token': TOKEN, 'Content-Type': 'application/json'})
        r = c.getresponse()
        data = json.loads(r.read() or b'{}')
        c.close()
        return r.status, data

    def host(self):
        return self.call('GET', '/api/host')[1]['host']

    def test_api_host_reports_this_pc(self):
        status, data = self.call('GET', '/api/host')
        self.assertEqual(status, 200)
        h = data['host']
        self.assertEqual((h['threads'], h['deviceMemory'], h['screen'], h['dpr'], h['os'], h['platformVersion']),
                         (12, 16, [1920, 1080], 1.0, 'Windows 11', '19.0.0'))
        self.assertFalse(data['pending'])

    def test_a_fresh_install_starts_with_profiles_this_pc_can_claim(self):
        status, data = self.call('GET', '/api/profiles')
        self.assertEqual(status, 200)
        profs = data['profiles'] if isinstance(data, dict) else data
        self.assertGreaterEqual(len(profs), 1)
        host = self.host()
        self.assertEqual(host['family'], ['amd', 'rdna-2'], 'the dashboard is told which family the card of this PC belongs to')
        for p in profs:
            self.assertEqual(pr.issues(p, host), [], p['name'])
            self.assertEqual(pr.kinship(pr.gpu_spec(p['hardware']['webGlVendor'], p['hardware']['webGlRenderer']), host), 'same', p['name'])
            self.assertNotIn('group', p, 'groups are made by the person')

    def test_b_deleting_every_profile_keeps_the_list_empty(self):
        # Regression: after "delete all" and a restart the two starter profiles came back, because an empty saved list was treated like
        # "no file".  The list is read from the file on every request, so reading it again is what a restart does.
        status, data = self.call('POST', '/api/profiles/save', {'profiles': []})
        self.assertEqual(status, 200)
        with open(os.path.join(self.app, 'profiles.json')) as f:
            self.assertEqual(json.load(f), [])
        for _ in range(2):
            status, data = self.call('GET', '/api/profiles')
            profs = data['profiles'] if isinstance(data, dict) else data
            self.assertEqual(profs, [])

    def test_saved_profile_that_claims_more_than_this_pc_is_repaired(self):
        rtx = pr.GPU_BY_KEY['rtx4090']
        bad = [
            profile('too-big', rtx.vendor, rtx.renderer, 32, 64, 3840, 2160, 'Windows 10'),
            profile('wrong-vendor', 'Google Inc. (AMD)', pr.GPU_BY_KEY['rtx3060'].renderer, 12, 16, 1920, 1080, 'Windows 11'),
            profile('mac', 'Apple', 'Apple M2', 8, 8, 1440, 900, 'macOS'),
            profile('too-small-screen', pr.GPU_BY_KEY['rtx3060'].vendor, pr.GPU_BY_KEY['rtx3060'].renderer, 8, 16, 1366, 768, 'Windows 11'),
            profile('old-780m', 'Google Inc. (AMD)', 'ANGLE (AMD, AMD Radeon 780M Graphics (0x000015BF) Direct3D11 vs_5_0 ps_5_0, D3D11)', 16, 16, 1920, 1200, 'Windows 11'),
        ]
        status, data = self.call('POST', '/api/profiles/save', {'profiles': bad})
        self.assertEqual(status, 200)
        host = self.host()
        by_id = {p['id']: p for p in data['profiles']}
        big = by_id['too-big']
        self.assertEqual((big['hardware']['cpuCores'], big['hardware']['memoryGb'], big['os']), (12, 16, 'Windows 11'))
        self.assertEqual(by_id['wrong-vendor']['hardware']['webGlVendor'], 'Google Inc. (NVIDIA)')
        self.assertEqual(by_id['mac']['os'], 'Windows 11')
        self.assertIsNotNone(pr.gpu_spec(by_id['mac']['hardware']['webGlVendor'], by_id['mac']['hardware']['webGlRenderer']))
        self.assertGreaterEqual(by_id['too-small-screen']['resolution']['width'], 1920)
        self.assertIn('Radeon(TM) 780M', by_id['old-780m']['hardware']['webGlRenderer'])
        for p in data['profiles']:
            self.assertEqual(pr.hard_issues(p, host), [], p['id'])
        # and what is read back is the repaired version
        status, back = self.call('GET', '/api/profiles')
        back = back['profiles'] if isinstance(back, dict) else back
        self.assertEqual({p['id']: p['hardware'] for p in back}, {p['id']: p['hardware'] for p in data['profiles']})


if __name__ == '__main__':
    unittest.main()

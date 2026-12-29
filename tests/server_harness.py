"""A throw-away GhostCore server for tests: its own copy of the program, its own home folder, never the person's files.

    with Server(profiles=[...], proxies=[...]) as s:
        status, answer = s.call('POST', '/api/profiles/launch', {'id': 'prof-1'})

`browser=True` gives it a real Chromium (headless, Linux only); tests that need one call need_browser() first."""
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
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TOKEN = 'unit-test-token-0123456789abcdef0123456789'
CHROMIUM = os.environ.get('GHOSTCORE_TEST_CHROMIUM', '/opt/pw-browsers/chromium-1243/chrome-linux64/chrome')
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36'
SKIP = shutil.ignore_patterns('.git', '__pycache__', 'browser_core*', 'tests', '*.log', 'ghostcore.token', 'profiles.json*', 'proxies.json*', 'activity.json*', 'settings.json*', 'templates.json*', 'extension_library', 'timetable.json*', 'recycle_bin.json*', 'auto_backup.json*', 'password.json*', 'script_tokens.json*', 'host_snapshot.json', 'backups', '_pre_fix_backup', '_retired')


def need_browser():
    if sys.platform == 'win32' or not os.path.exists(CHROMIUM):
        raise unittest.SkipTest('no Chromium for this test')


class patched:
    """Like mock.patch.multiple, for names of server.py and its parts (server.PARTS): each is replaced in the file that defines it.
        with patched(running_processes={}, icon_menu=lambda: []): ..."""
    def __init__(self, **values):
        import server
        self.patches = []
        for name, value in values.items():
            homes = [m for m in (server, *server.PARTS) if name in vars(m)]
            assert len(homes) == 1, f'{name} is in {[m.__name__ for m in homes]}'
            self.patches.append(mock.patch.object(homes[0], name, value))

    def start(self):
        for p in self.patches:
            p.start()

    def stop(self):
        for p in reversed(self.patches):
            p.stop()

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_):
        self.stop()


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def profile(pid, name=None, proxy=None, **more):
    p = {'id': pid, 'name': name or pid, 'os': 'Windows 11', 'browser': 'Chrome 158', 'useragent': UA, 'tags': [],
         'resolution': {'width': 1920, 'height': 1080, 'dpr': 1},
         'hardware': {'cpuCores': 4, 'memoryGb': 8, 'webGlVendor': 'Google Inc. (NVIDIA)',
                      'webGlRenderer': 'ANGLE (NVIDIA, NVIDIA GeForce GTX 1650 (0x00001F82) Direct3D11 vs_5_0 ps_5_0, D3D11)', 'canvasNoise': 'Noise'},
         'proxy': proxy or {'enabled': False}}
    p.update(more)
    return p


class Server:
    def __init__(self, profiles=None, proxies=None, env=None, token=TOKEN, browser=False, start=True):
        self.tmp = tempfile.mkdtemp(prefix='gc_test_')
        self.app = os.path.join(self.tmp, 'app')
        shutil.copytree(ROOT, self.app, ignore=SKIP)
        for name, value in (('profiles.json', profiles), ('proxies.json', proxies)):
            if value is not None:
                with open(os.path.join(self.app, name), 'w', encoding='utf-8') as f:
                    json.dump(value, f)
        self.port, self.token = free_port(), token
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('GHOSTCORE_')}
        self.env.update(HOME=self.tmp, USERPROFILE=self.tmp, GHOSTCORE_PORT=str(self.port), GHOSTCORE_GEO_LOOKUP='0', GHOSTCORE_ENGINE_CHECK='0', GHOSTCORE_HOST_SNAPSHOT='0',
                        GHOSTCORE_PROXY_CHECK_SECONDS='0', PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1')
        if token:
            self.env['GHOSTCORE_API_TOKEN'] = token
        if browser:
            wrapper = os.path.join(self.tmp, 'chrome.sh')
            with open(wrapper, 'w', encoding='utf-8') as f:
                f.write(f'#!/bin/sh\nexec "{CHROMIUM}" --no-sandbox --headless=new --disable-gpu "$@"\n')
            os.chmod(wrapper, 0o755)
            self.env['GHOSTCORE_CHROMIUM_PATH'] = wrapper
        self.env.update(env or {})
        self.proc = None
        if start:
            self.start()

    def start(self, *arguments):
        self.out = open(os.path.join(self.tmp, 'out.txt'), 'a', encoding='utf-8')
        self.proc = subprocess.Popen([sys.executable, 'server.py', '--no-browser', *arguments], cwd=self.app, env=self.env, stdout=self.out, stderr=subprocess.STDOUT)
        for _ in range(200):
            if self.proc.poll() is not None:
                break
            try:
                socket.create_connection(('127.0.0.1', self.port), timeout=0.3).close()
                return self
            except OSError:
                time.sleep(0.1)
        raise RuntimeError('the server did not start: ' + self.output()[-2000:])

    def stop(self, kill=False):
        if self.proc is not None:
            (self.proc.kill if kill else self.proc.terminate)()
            try:
                self.proc.wait(8)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(8)
            self.proc = None
            self.out.close()

    def close(self):
        if self.proc is not None and self.proc.poll() is None:
            for p in (self.call('GET', '/api/profiles/active')[1] or {}).get('activePids', {}):
                self.call('POST', '/api/profiles/stop', {'id': p})
        self.stop()
        if sys.platform != 'win32':                    # a browser that is still there although it should not be
            subprocess.run(['pkill', '-9', '-f', self.tmp], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def raw(self, method, path, body=None, headers=None, token=True, host=None, timeout=60):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=timeout)
        h = {'Host': host or f'127.0.0.1:{self.port}'}
        if token:
            h['X-GhostCore-Token'] = self.token if token is True else token
        h.update(headers or {})
        if body is not None and not isinstance(body, (bytes, str)):
            body, h['Content-Type'] = json.dumps(body), 'application/json'
        try:
            c.request(method, path, body=body, headers=h)
            r = c.getresponse()
            return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
        finally:
            c.close()

    def call(self, method, path, body=None, **more):
        status, _headers, data = self.raw(method, path, body, **more)
        try:
            return status, json.loads(data)
        except ValueError:
            return status, data

    def wait_active(self, wanted, seconds=60):
        """Wait until exactly these profiles are open and none is starting; returns the last answer."""
        deadline, answer = time.time() + seconds, {}
        while time.time() < deadline:
            answer = self.call('GET', '/api/profiles/active')[1]
            if set(answer.get('activePids', {})) == set(wanted) and not answer.get('launching'):
                break
            time.sleep(0.3)
        return answer

    def file(self, name):
        with open(os.path.join(self.app, name), encoding='utf-8') as f:
            return f.read()

    def output(self):
        try:
            with open(os.path.join(self.tmp, 'out.txt'), encoding='utf-8', errors='replace') as f:
                return f.read()
        except OSError:
            return ''

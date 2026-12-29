"""Installing the browser engine: the right package or none, a broken download never installed, the old engine kept until the new one is complete and
brought back on request.  A small web server plays GitHub.
Run: python -m unittest tests.test_engine_install -v"""
import contextlib
import hashlib
import http.server
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import zipfile
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
import setup_portable_chromium as setup  # noqa: E402


def package(version, exe=True, extra=()):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_STORED) as z:
        home = f'ungoogled-chromium_{version}_windows_x64/'
        if exe:
            z.writestr(home + 'chrome.exe', (version * 40000).encode()[:300000])
        z.writestr(home + f'{version}.manifest', version)
        for name, data in extra:
            z.writestr(name, data)
    return buffer.getvalue()


class GitHub(http.server.BaseHTTPRequestHandler):
    """files: path -> bytes; `cut`: end the first answers early; `no_range`: send everything again when only the rest was asked for."""
    files, cut, no_range, asked = {}, 0, False, []

    def do_GET(self):
        data = self.files.get(self.path)
        GitHub.asked.append((self.path, self.headers.get('Range')))
        if data is None:
            self.send_error(404)
            return
        start = 0
        if self.headers.get('Range') and not self.no_range:
            start = int(self.headers['Range'].split('=')[1].rstrip('-'))
        self.send_response(206 if start else 200)
        body = data[start:]
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if GitHub.cut:
            GitHub.cut -= 1
            body = body[:len(body) // 2]
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class Install(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.web = http.server.ThreadingHTTPServer(('127.0.0.1', 0), GitHub)
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.web.shutdown()
        cls.web.server_close()

    def setUp(self):
        GitHub.files, GitHub.cut, GitHub.no_range, GitHub.asked = {}, 0, False, []
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        base = f'http://127.0.0.1:{self.web.server_address[1]}/'
        real = setup.asset_url
        self.real_url = real
        for p in (mock.patch.multiple(setup, HERE=self.home, ENGINE_DIR=os.path.join(self.home, 'browser_core'), NEW_DIR=os.path.join(self.home, 'browser_core_new'),
                                      PREVIOUS_DIR=os.path.join(self.home, 'browser_core_previous'), ZIP_PATH=os.path.join(self.home, 'chromium_portable.zip'),
                                      asset_url=lambda tag: base + real(tag).rsplit('/', 1)[1]),
                  mock.patch.object(setup.time, 'sleep', lambda s: None),
                  mock.patch.object(setup, 'print', lambda *a, **k: None, create=True),
                  mock.patch.dict(os.environ, {'GHOSTCORE_CHROMIUM_SHA256': ''})):
            p.start()
            self.addCleanup(p.stop)
        self.releases = []
        p = mock.patch.object(setup, 'fetch_all_releases', lambda force_refresh=False: list(self.releases))
        p.start()
        self.addCleanup(p.stop)
        self.seen = {}

    def publish(self, version, data=None, listed=True, checksum=True):
        data = package(version) if data is None else data
        tag = version + '-1.1'
        GitHub.files[f'/ungoogled-chromium_{tag}_windows_x64.zip'] = data
        if listed:
            self.releases.insert(0, {'label': f'Chromium {version} ({tag})', 'version': version, 'tag': tag, 'major': version.split('.')[0],
                                     'sha256': hashlib.sha256(data).hexdigest() if checksum else ''})

    def install(self, version, **kw):
        self.seen = {}
        return setup.download_and_setup_portable_chromium(chosen_version=version, progress_callback=self.seen.update, **kw)

    def engine(self, folder='browser_core'):
        path = os.path.join(self.home, folder)
        return sorted(n for n in os.listdir(path)) if os.path.isdir(path) else None

    def test_a_new_engine_replaces_the_old_one_completely_and_can_be_taken_back(self):
        self.publish('157.0.8103.78')
        self.publish('158.0.8127.107')
        self.assertTrue(self.install('157'))
        self.assertEqual(self.engine(), ['157.0.8103.78.manifest', 'chrome.exe'])
        self.assertTrue(self.install('158.0.8127.107'))
        self.assertEqual(self.engine(), ['158.0.8127.107.manifest', 'chrome.exe'], 'no file of the old version stays behind')
        self.assertEqual(self.engine('browser_core_previous'), ['157.0.8103.78.manifest', 'chrome.exe'])
        self.assertEqual((self.seen['status'], self.seen['checksum']), ('ready', True))
        setup.rollback_engine()
        self.assertEqual((self.engine()[0], self.engine('browser_core_previous')[0]), ('157.0.8103.78.manifest', '158.0.8127.107.manifest'))
        self.assertEqual(sorted(os.listdir(self.home)), ['browser_core', 'browser_core_previous'], 'nothing else is left over')

    def test_the_release_list_moves_along(self):
        self.publish('158.0.8127.107')
        os.makedirs(os.path.join(self.home, 'browser_core'))
        with open(os.path.join(self.home, 'browser_core', 'releases_cache.json'), 'w') as f:
            f.write('{}')
        self.assertTrue(self.install('158'))
        self.assertEqual(self.engine(), ['158.0.8127.107.manifest', 'chrome.exe', 'releases_cache.json'])
        self.assertIsNone(self.engine('browser_core_previous'), 'a folder without a browser is no earlier engine')

    def test_a_version_that_does_not_exist_is_not_replaced_by_another_one(self):
        self.publish('158.0.8127.107')
        self.assertIsNone(self.install('99.0.1.2'))
        self.assertIn('no Windows package for version "99.0.1.2"', self.seen['error'])
        self.assertIsNone(self.engine())

    def test_a_wrong_checksum_is_deleted_and_the_old_engine_stays(self):
        self.publish('157.0.8103.78')
        self.assertTrue(self.install('157'))
        self.publish('158.0.8127.107')
        self.releases[0]['sha256'] = 'ab' * 32
        self.assertIsNone(self.install('158'))
        self.assertIn('checksum does not match', self.seen['error'])
        self.assertEqual(self.engine(), ['157.0.8103.78.manifest', 'chrome.exe'])
        self.assertEqual(sorted(os.listdir(self.home)), ['browser_core'])

    def test_a_connection_that_breaks_is_continued(self):
        self.publish('158.0.8127.107')
        GitHub.cut = 2
        self.assertTrue(self.install('158'), self.seen)
        self.assertEqual([bool(r) for _p, r in GitHub.asked], [False, True, True])

    def test_a_server_that_cannot_continue_sends_everything_again(self):
        """It used to be glued to the first half: a package of one and a half times the size."""
        self.publish('158.0.8127.107', checksum=False)
        GitHub.cut, GitHub.no_range = 1, True
        self.assertTrue(self.install('158'), self.seen)
        self.assertEqual(self.engine(), ['158.0.8127.107.manifest', 'chrome.exe'])

    def test_packages_that_are_no_browser_are_refused(self):
        for data, why in ((package('158.0.8127.107', exe=False), 'no chrome.exe'), (package('158.0.8127.107', extra=[('../evil.exe', b'x')]), 'unsafe path'),
                          (b'not a zip at all', 'zip')):
            self.releases.clear()
            self.publish('158.0.8127.107', data)
            self.assertIsNone(self.install('158'))
            self.assertIn(why, self.seen['error'].lower() if why == 'zip' else self.seen['error'])
            self.assertIsNone(self.engine())
            self.assertFalse(os.path.exists(os.path.join(self.home, 'evil.exe')))

    def test_a_browser_that_was_started_meanwhile_keeps_its_engine(self):
        self.publish('157.0.8103.78')
        self.install('157')
        self.publish('158.0.8127.107')
        self.assertIsNone(self.install('158', may_replace=lambda: False))
        self.assertIn('still in use', self.seen['error'])
        self.assertEqual(self.engine()[0], '157.0.8103.78.manifest')

    def test_when_windows_refuses_to_move_the_old_engine_nothing_is_changed(self):
        self.publish('156.0.8078.79')
        self.publish('157.0.8103.78')
        self.publish('158.0.8127.107')
        self.install('156')
        self.install('157')
        real = os.rename

        def locked(src, dst):
            if os.path.basename(src) == 'browser_core':
                raise PermissionError(13, 'in use')
            return real(src, dst)
        with mock.patch.object(setup.os, 'rename', locked):
            self.assertIsNone(self.install('158'))
            self.assertIn('still in use', self.seen['error'])
            with self.assertRaises(RuntimeError):
                setup.rollback_engine()
        self.assertEqual((self.engine()[0], self.engine('browser_core_previous')[0]), ('157.0.8103.78.manifest', '156.0.8078.79.manifest'))

        def new_one_locked(src, dst):
            if 'browser_core_new' in src:
                raise PermissionError(13, 'scanned')
            return real(src, dst)
        with mock.patch.object(setup.os, 'rename', new_one_locked):
            self.assertIsNone(self.install('158'))
            self.assertIn('the old one is still there', self.seen['error'])
        self.assertEqual((self.engine()[0], self.engine('browser_core_previous')[0]), ('157.0.8103.78.manifest', '156.0.8078.79.manifest'))

    def test_going_back_is_all_or_nothing_too(self):
        self.publish('156.0.8078.79')
        self.publish('157.0.8103.78')
        self.install('156')
        self.install('157')
        real = os.rename

        def earlier_one_locked(src, dst):
            if os.path.basename(src) == 'browser_core_previous':
                raise PermissionError(13, 'scanned')
            return real(src, dst)
        with mock.patch.object(setup.os, 'rename', earlier_one_locked), self.assertRaisesRegex(RuntimeError, 'nothing was changed'):
            setup.rollback_engine()
        self.assertEqual((self.engine()[0], self.engine('browser_core_previous')[0]), ('157.0.8103.78.manifest', '156.0.8078.79.manifest'))
        # an installation that was cut off between its two renames: no engine, but the earlier one is there
        os.rename(os.path.join(self.home, 'browser_core'), os.path.join(self.home, 'gone'))
        setup.rollback_engine()
        self.assertEqual((self.engine()[0], self.engine('browser_core_previous')), ('156.0.8078.79.manifest', None))

    def test_not_enough_space_is_said_before_the_download(self):
        self.publish('158.0.8127.107')
        with mock.patch.object(setup.shutil, 'disk_usage', lambda p: mock.Mock(free=10 ** 8)):
            self.assertIsNone(self.install('158'))
        self.assertIn('not enough free space', self.seen['error'])
        self.assertEqual(GitHub.asked, [])


class TheCommandLine(unittest.TestCase):
    """Found 2026-12-29: there was no --help, and whoever asked for it got 200 MB downloaded and installed."""
    def run_with(self, *argv, releases=(), folder=None):
        seen, said = [], io.StringIO()
        def install(**k):
            seen.append(k)
            return 'chrome.exe'
        with mock.patch.multiple(setup, download_and_setup_portable_chromium=install, fetch_all_releases=lambda force_refresh=False: [setup._release(t) for t in releases], ENGINE_DIR=folder or '/nowhere'), \
             contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            try:
                code = setup.main(list(argv))
            except SystemExit as e:
                code = e.code
        return code, seen, said.getvalue()

    def test_what_it_does(self):
        self.assertEqual(self.run_with()[:2], (0, [{'force_interactive': False, 'chosen_version': None}]))
        self.assertEqual(self.run_with('--interactive')[:2], (0, [{'force_interactive': True, 'chosen_version': None}]))
        for name in ('--version', '--series', '-c', '-v', '-s'):
            self.assertEqual(self.run_with(name, '158')[:2], (0, [{'force_interactive': False, 'chosen_version': '158'}]), name)

    def test_asking_for_help_or_a_typing_mistake_installs_nothing(self):
        code, seen, said = self.run_with('--help')
        self.assertEqual((code, seen), (0, []))
        for word in ('--interactive', '--version', '--rollback', '--status', 'newest'):
            self.assertIn(word, said)
        for wrong in (['--verson', '158'], ['158'], ['--rollback', '--interactive'], ['--version']):
            code, seen, _ = self.run_with(*wrong)
            self.assertEqual((code, seen), (2, []), wrong)

    def test_the_newest_one_and_the_status(self):
        tags = ('157.0.1.200-1.1', '159.0.9000.10-1.1', '158.0.8127.107-1.1')
        with mock.patch.object(setup, 'fetch_all_releases', lambda force_refresh=False: [setup._release(t) for t in tags]):
            self.assertEqual(setup.choose_release('newest')['tag'], '159.0.9000.10-1.1')
        with tempfile.TemporaryDirectory() as folder:
            self.assertIn('Installed: none. Newest: 159.0.9000.10.', self.run_with('--status', releases=tags, folder=folder)[2])
            open(os.path.join(folder, 'chrome.exe'), 'w').close()
            with mock.patch('stealth_engine._detect_installed_chromium_version', lambda path: ('158', '158.0.8127.107')):
                code, seen, said = self.run_with('--status', releases=tags, folder=folder)
        self.assertEqual((code, seen), (0, []))
        self.assertIn('Installed: 158.0.8127.107.', said)
        self.assertIn('Series 159 is newer', said)
        self.assertNotIn('is newer', self.run_with('--status', releases=tags[2:])[2])


class Addresses(unittest.TestCase):
    def test_the_address_is_built_from_a_checked_tag_only(self):
        self.assertEqual(setup.asset_url('158.0.8127.107-1.1'),
                         'https://github.com/ungoogled-software/ungoogled-chromium-windows/releases/download/158.0.8127.107-1.1/ungoogled-chromium_158.0.8127.107-1.1_windows_x64.zip')
        for bad in ('', None, '158', '158.0.8127.107', '../../other/repo/1.0.0.0-1', '158.0.8127.107-1.1/../x', '158.0.8127.107-1.1?x', {'url': 'https://evil.example/'}):
            with self.assertRaises(ValueError):
                setup.asset_url(bad)

    def test_what_counts_as_a_version(self):
        for good in ('158', '158.0', '158.0.8127.88', '158.0.8127.88-1.1', 'v158', '2'):
            self.assertTrue(setup.VERSION_RE.match(good), good)
        for bad in ('', 'latest', '158/..', '158;calc', '158.0.8127.88-1.1-x', 'https://x/158', '1' * 9):
            self.assertFalse(setup.VERSION_RE.match(bad), bad)

    def test_a_stored_list_cannot_name_another_address(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(setup, 'ENGINE_DIR', d):
            with open(os.path.join(d, 'releases_cache.json'), 'w') as f:
                json.dump({'timestamp': 1, 'releases': [{'tag': '158.0.8127.107-1.1', 'url': 'https://evil.example/x.zip', 'sha256': 'AB'}, {'tag': 'x', 'url': 'y'}, 5]}, f)
            _when, rows = setup._read_cache()
        self.assertEqual([(r['url'].split('/')[2], r['sha256']) for r in rows], [('github.com', 'ab')])

    def test_the_built_in_list_is_complete(self):
        self.assertGreaterEqual(len(setup.CURATED_VERSIONS), 3)
        for r in setup.CURATED_VERSIONS:
            self.assertRegex(r['sha256'], r'^[0-9a-f]{64}$')
            self.assertEqual(r['url'], setup.asset_url(r['tag']))


if __name__ == '__main__':
    unittest.main()

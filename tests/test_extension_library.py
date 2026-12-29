"""The extension library (extension_library.py): files of the Web Store and their signatures, what an extension may do, versions, and what a real browser loads.

Run: python -m unittest tests.test_extension_library -v"""
import io
import json
import os
import shutil
import struct
import sys
import tempfile
import time
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crx  # noqa: E402
import extension_library as el  # noqa: E402
import profile_move  # noqa: E402
import server_harness as h  # noqa: E402
import stealth_engine as se  # noqa: E402
from tests.page_script import ARGS, CHROMIUM, need_browser  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='gc_ext_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.library = el.Library(os.path.join(self.dir, 'extension_library'), lambda: '158.0.8127.88')
        self.shop = crx.Store()
        self.addCleanup(self.shop.close)
        self.addCleanup(setattr, el, 'STORE_URL', el.STORE_URL)
        el.STORE_URL = self.shop.url

    def refused(self, words, call, *args):
        with self.assertRaises(el.LibraryError) as problem:
            call(*args)
        self.assertIn(words, str(problem.exception))
        left = os.listdir(self.library.folder) if os.path.isdir(self.library.folder) else []
        self.assertEqual([n for n in left if n.startswith(('_new_', '_old_'))], [], 'nothing is left behind')

    def file(self, name, content):
        path = os.path.join(self.dir, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(content if isinstance(content, bytes) else content.encode())
        return path

    def folder(self, name, manifest, files=()):
        for rel, content in dict(files).items():
            self.file(f'{name}/{rel}', content)
        self.file(f'{name}/manifest.json', json.dumps({'manifest_version': 3, 'version': '1.0', 'name': name, **manifest}))
        return os.path.join(self.dir, name)

    def add(self, where):
        return self.library.add(self.library.look(where)['ticket'])


class Files(Case):
    def test_the_signature_of_a_file(self):
        data = crx.archive({'name': 'Shop helper'})
        good = crx.signed(data)
        self.assertEqual(el.read_crx(good, crx.ID), (data, crx.KEY))
        self.assertEqual(el.id_of_key(crx.KEY), crx.ID)
        for n, (bad, wanted) in enumerate(((good[:-1], crx.ID), (good[:-9] + b'x' + good[-8:], crx.ID), (good + b'x', crx.ID), (good[:60] + bytes([good[60] ^ 1]) + good[61:], crx.ID), (crx.signed(data, own=b'0' * 16), crx.ID),
                                           (good, 'a' * 32), (b'Cr24' + struct.pack('<II', 3, 0) + data, crx.ID), (b'Cr24' + struct.pack('<II', 3, 1 << 30) + data, ''), (b'Cr24' + struct.pack('<II', 4, 0) + data, ''),
                                           (b'Cr24' + struct.pack('<III', 2, 4, 4) + b'keyysign' + data, crx.ID), (b'<!doctype html>', crx.ID), (b'', ''))):
            with self.assertRaises(el.LibraryError, msg=str(n)):
                el.read_crx(bad, wanted)
        self.assertEqual(el.read_crx(data), (data, None))
        self.assertEqual(el.read_crx(b'Cr24' + struct.pack('<III', 2, 4, 4) + b'keyysign' + data), (data, b'keyy'))
        for noise in range(0, len(good), 7):                         # whatever arrives: a sentence or the very same extension, never another error
            try:
                self.assertEqual(el.read_crx(good[:noise] + b'\xff\x00\x80' + good[noise + 3:], crx.ID), (data, crx.KEY), noise)
            except el.LibraryError:
                pass

    def test_links_to_the_store(self):
        for text in (crx.ID, f'https://chromewebstore.google.com/detail/shop-helper/{crx.ID}', f'https://chromewebstore.google.com/detail/shop-helper/{crx.ID}?hl=de&utm_source=x', f'https://chrome.google.com/webstore/detail/{crx.ID}/',
                     f' https://chromewebstore.google.com/detail/{crx.ID}/reviews#top '):
            self.assertEqual(el.store_id(text), crx.ID, text)
        for text in ('', None, 'https://example.com/detail/' + crx.ID, crx.ID[:-1], crx.ID + 'a', 'C:\\Tools\\' + crx.ID, 'https://chromewebstore.google.com/category/extensions', 'https://chromewebstore.google.com.evil.example/detail/x/' + crx.ID):
            self.assertEqual(el.store_id(text), '', text)

    def test_from_the_store(self):
        self.shop.has[crx.ID] = crx.signed(crx.archive({'name': '__MSG_title__', 'default_locale': 'en', 'permissions': ['cookies', 'proxy'], 'host_permissions': ['<all_urls>'], 'icons': {'16': 'i16.png', '48': '/i48.png'}},
                                                       {'_locales/en/messages.json': '{"Title": {"message": "Shop  helper"}}', 'i16.png': b'16', 'i48.png': b'48', '_metadata/verified_contents.json': '[]'}))
        found = self.library.look(f'https://chromewebstore.google.com/detail/shop-helper/{crx.ID}')
        self.assertEqual((found['name'], found['version'], found['storeId'], found['icon']), ('Shop helper', '1.0', crx.ID, 'data:image/png;base64,NDg='))
        self.assertIn('v=158.0.8127.88', self.shop.asked[0][0])
        self.assertIn('Chrome/158.0.0.0', self.shop.asked[0][1])
        self.assertEqual(self.library.all(), [], 'nothing is added before the yes')
        self.assertEqual(self.library.add(found['ticket']), crx.ID)
        one, = self.library.all()
        self.assertEqual((one['id'], one['name'], one['storeId']), (crx.ID, 'Shop helper', crx.ID))
        self.assertEqual(profile_move.extension_ids(self.library.place_of(crx.ID)), [crx.ID], 'the same id as in the store')
        self.assertFalse(os.path.exists(os.path.join(self.library.place_of(crx.ID), '_metadata')))
        self.refused('took too long', self.library.add, found['ticket'])

    def test_what_the_store_may_answer(self):
        other = 'b' * 32
        for has, words in ((None, 'does not have'), (404, 'does not have'), (500, 'HTTP 500'), (crx.signed(crx.archive({'name': 'x'})), 'another extension'), (b'<html>', 'not an extension file'),
                           (b'Cr24' + struct.pack('<III', 2, 4, 4) + b'keyysign' + crx.archive({'name': 'x'}), 'old form')):
            self.shop.has = {} if has is None else {other: has}
            self.refused(words, self.library.look, other)
        self.shop.close()
        self.refused('could not be reached', self.library.look, other)

    def test_from_this_pc(self):
        plain = self.folder('My tool', {}, {'a.js': '1', 'node_modules/x/y.js': '2', '.git/config': 'x'})
        found = self.library.look(f'"{plain}"')
        self.assertEqual((found['name'], found['storeId'], found.get('have')), ('My tool', '', None))
        self.assertEqual(self.library.add(found['ticket']), 'my-tool')
        self.assertEqual(sorted(os.listdir(self.library.place_of('my-tool'))), ['a.js', 'manifest.json'])
        inside = io.BytesIO()
        with zipfile.ZipFile(inside, 'w') as z:
            z.writestr('repo-main/README.md', 'x')
            z.writestr('repo-main/dist/x.js', 'x')
            z.writestr('repo-main/manifest.json', json.dumps({'manifest_version': 3, 'name': 'In a folder', 'version': '2'}))
        self.assertEqual(self.add(self.file('repo.zip', inside.getvalue())), 'in-a-folder')
        self.assertEqual(self.add(self.file('x.crx', crx.signed(crx.archive({'name': 'Signed'})))), crx.ID, 'a file of the store keeps its id')
        self.assertEqual(self.add(self.folder('jp', {'name': '日本語'})), 'extension')

    def test_what_cannot_be_used(self):
        for words, where in (('Paste a link', ''), ('not a link to an extension', 'https://example.com/x.crx'), ('another computer', '\\\\server\\share\\x'), ('another computer', '//server/share/x'), ('nothing at this place', os.path.join(self.dir, 'none')),
                             ('manifest.json is missing', os.path.dirname(self.file('empty/x.txt', 'x'))), ('Manifest V2', self.folder('old', {'manifest_version': 2})), ('theme', self.folder('theme', {'theme': {}})),
                             ('not an extension file', self.file('x.crx', b'MZ' + b'0' * 99)), ('damaged', self.file('y.zip', b'PK' + b'0' * 99)),
                             ('no usable extension', os.path.dirname(self.file('broken/manifest.json', '{'))), ('no usable extension', os.path.dirname(self.file('list/manifest.json', '[]')))):
            self.refused(words, self.library.look, where)

    def test_a_bomb_is_not_unpacked(self):
        self.addCleanup(setattr, el, 'MOST_BYTES', el.MOST_BYTES)
        el.MOST_BYTES = 1000
        self.refused('far more', self.library.look, self.file('big.zip', crx.archive({'name': 'x'}, {'a': b'0' * 2000})))
        self.refused('far more', self.library.look, self.folder('big', {}, {'a': b'0' * 2000}))

    def test_nothing_is_written_outside(self):
        name = self.add(self.file('evil.zip', crx.archive({'name': 'Evil', 'default_locale': '../../..', 'icons': {'48': '../../secret.png'}}, {'../../../out.txt': 'x', '/abs.txt': 'x'})))
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'out.txt')))
        self.assertEqual(self.library.all()[0]['icon'], '')
        self.assertEqual(sorted(os.listdir(self.library.place_of(name))), ['abs.txt', 'manifest.json', 'out.txt'])


class Rights(unittest.TestCase):
    def test_in_plain_words(self):
        def said(**manifest):
            return [(r['text'], r['serious']) for r in el.rights(manifest)]
        self.assertEqual(said(), [])
        self.assertEqual(said(permissions=['storage', 'alarms', 'activeTab', 'contextMenus']), [], 'nothing worth a word')
        self.assertEqual(said(host_permissions=['https://*.example.com/*', 'https://shop.example.net/a/*']), [('Read and change everything on example.com, shop.example.net', False)])
        for manifest in ({'host_permissions': ['<all_urls>']}, {'content_scripts': [{'matches': ['*://*/*'], 'js': ['a.js']}]}, {'permissions': ['https://*/*']}, {'host_permissions': ['*://*.com/*']}):
            self.assertEqual(said(**manifest), [('Read and change everything on all websites, what you type included', True)], manifest)
        texts = said(permissions=['tabs', 'cookies', 'proxy', 'management'], host_permissions=['<all_urls>'], optional_permissions=['history', 'bookmarks'])
        self.assertEqual([serious for _t, serious in texts], [True] * 4 + [False] * 2, 'the serious ones first')
        self.assertTrue(any('Read the cookies of all websites' in t for t, _s in texts) and any('kill switch' in t for t, _s in texts) and any('Ask you later for more: history, bookmarks' in t for t, _s in texts))
        self.assertEqual(said(permissions=['cookies']), [], 'without a website there are no cookies to read')
        self.assertEqual([r['what'] for r in el.rights({'permissions': ['proxy']})], ['proxy'])
        self.assertIn('and 3 more', said(host_permissions=[f'https://a{n}.example/*' for n in range(9)])[0][0])

    def test_a_strange_manifest(self):
        for manifest in ({'permissions': 'proxy'}, {'permissions': [1, None, {'x': 1}], 'host_permissions': {}}, {'content_scripts': [None, {'matches': [5]}]}, {'content_scripts': 'x', 'optional_permissions': [[]]}):
            self.assertIsInstance(el.rights(manifest), list, manifest)


class Versions(Case):
    def test_a_newer_one(self):
        self.shop.has[crx.ID] = crx.signed(crx.archive({'name': 'Shop helper', 'version': '1.9'}, {'a.js': 'old'}))
        self.add(crx.ID)
        self.assertIsNone(self.library.look_for_newer(crx.ID), 'the same version')
        self.shop.has[crx.ID] = crx.signed(crx.archive({'name': 'Shop helper', 'version': '1.10', 'permissions': ['history']}, {'a.js': 'new'}))
        found = self.library.look_for_newer(crx.ID)
        self.assertEqual((found['id'], found['have'], found['version'], found['newRights']), (crx.ID, '1.9', '1.10', ['Read and change the browsing history']))
        profile = os.path.join(self.dir, 'profile')
        place = self.library.put_into(crx.ID, profile)
        with open(os.path.join(place, 'a.js')) as f:
            self.assertEqual(f.read(), 'old', 'nothing changes before the yes')
        self.library.add(found['ticket'])
        self.assertEqual([(e['id'], e['version']) for e in self.library.all()], [(crx.ID, '1.10')])
        self.assertEqual(self.library.put_into(crx.ID, profile, renew=False), place)
        with open(os.path.join(place, 'a.js')) as f:
            self.assertEqual(f.read(), 'old', 'an open browser keeps its files')
        self.assertEqual(self.library.put_into(crx.ID, profile), place, 'the folder stays: the id of an extension without a key hangs on it')
        with open(os.path.join(place, 'a.js')) as f:
            self.assertEqual(f.read(), 'new')
        self.shop.has[crx.ID] = crx.signed(crx.archive({'name': 'Shop helper', 'version': '1.2'}))
        self.assertIsNone(self.library.look_for_newer(crx.ID), 'an older one is not newer')
        self.assertEqual([n for n in os.listdir(self.library.folder) if n.startswith('_')], [])

    def test_a_new_file_of_the_same_extension(self):
        first = self.add(self.folder('tool', {'version': '1'}))
        found = self.library.look(self.folder('tool', {'version': '2'}))
        self.assertEqual((found['id'], found['have']), (first, '1'))
        self.library.add(found['ticket'])
        self.assertEqual([(e['id'], e['version']) for e in self.library.all()], [(first, '2')])
        self.refused('nobody can be asked', self.library.look_for_newer, first)
        self.refused('not in the library', self.library.look_for_newer, 'x')

    def test_a_no_leaves_nothing(self):
        found = self.library.look(self.folder('tool', {}))
        self.library.forget(found['ticket'])
        self.assertEqual((os.listdir(self.library.folder), self.library.all()), ([], []))
        found = self.library.look(self.folder('tool', {}))
        self.library._waiting[found['ticket']]['at'] = 0           # an hour later, or a day
        os.mkdir(os.path.join(self.library.folder, '_old_1'))
        os.mkdir(os.path.join(self.library.folder, '_new_1'))
        os.utime(os.path.join(self.library.folder, '_new_1'), (1, 1))
        self.library.tidy()
        self.assertEqual(os.listdir(self.library.folder), [])

    def test_what_is_damaged_is_said(self):
        name = self.add(self.folder('tool', {}))
        self.file(f'extension_library/{name}/manifest.json', '{')
        self.assertIn('no usable extension', self.library.all()[0]['problem'])
        self.library.remove(name)
        self.assertEqual((self.library.all(), os.path.exists(self.library.place_of(name))), ([], False))
        self.refused('not in the library', self.library.remove, name)
        self.library._store.write([{'id': '../../x', 'name': 'x'}, {'id': 'gone', 'name': 'Gone'}, 5], backups=False)
        self.assertEqual([(e['id'], e['name']) for e in self.library.all()], [('gone', 'Gone')], 'a changed list leads nowhere else')


class AtTheStart(Case):
    def test_a_profile_gets_what_it_names(self):
        self.addCleanup(setattr, se, 'library', se.library)
        se.library = self.library
        name, plain = self.add(self.folder('tool', {}, {'a.js': 'x'})), self.folder('mine', {})
        good, notes = se.usable_extensions([f'lib:{name}', plain, 'lib:gone', 'lib:../../x', f'lib:{name}'], os.path.join(self.dir, 'p'))
        self.assertEqual(good, [os.path.join(self.dir, 'p', 'unpacked_extensions', f'lib_{name}'), plain])
        self.assertEqual((len(notes), 'not in the library of this PC' in notes[0]), (2, True), notes)
        if os.name != 'nt':
            self.assertGreater(os.stat(os.path.join(good[0], 'a.js')).st_nlink, 1, 'no second copy on the disk')
        se.library = None
        self.assertEqual(se.usable_extensions(['lib:x'], self.dir)[0], [])

    def test_a_full_disk_is_said(self):
        self.addCleanup(setattr, se, 'library', se.library)
        se.library = self.library
        name = self.add(self.folder('tool', {}))
        self.file('p/unpacked_extensions', 'a file where the folder should be')
        good, notes = se.usable_extensions([f'lib:{name}'], os.path.join(self.dir, 'p'))
        self.assertEqual((good, 'could not be copied' in notes[0]), ([], True), notes)


class OverTheApi(Case):
    def test_look_add_and_remove(self):
        self.shop.has[crx.ID] = crx.signed(crx.archive({'name': 'Shop helper'}))
        with h.Server([h.profile('p-1', customExtensions=[f'lib:{crx.ID}', 'C:\\x']), h.profile('p-2')], env={'GHOSTCORE_EXTENSION_STORE_URL': self.shop.url}) as g:
            self.assertEqual(g.call('GET', '/api/extensions')[1]['extensions'], [])
            status, answer = g.call('POST', '/api/extensions/look', {'where': 'https://example.com/'})
            self.assertEqual((status, 'not a link' in answer['error']), (400, True))
            status, found = g.call('POST', '/api/extensions/look', {'where': crx.ID})
            self.assertEqual((status, found['name'], g.call('GET', '/api/extensions')[1]['extensions']), (200, 'Shop helper', []))
            self.assertEqual(g.call('POST', '/api/extensions/add', {'ticket': 'x'})[0], 400)
            status, answer = g.call('POST', '/api/extensions/add', {'ticket': found['ticket']})
            self.assertEqual((status, answer['id'], len(answer['extensions'])), (200, crx.ID, 1))
            self.assertIsNone(g.call('POST', '/api/extensions/newer', {'id': crx.ID})[1]['found'])
            template = g.call('POST', '/api/templates/save', {'template': {'name': 'T', 'extensions': [f'lib:{crx.ID}', 'D:\\y']}})[1]['templates'][0]
            self.assertEqual(template['extensions'], [f'lib:{crx.ID}', 'D:\\y'])
            status, answer = g.call('POST', '/api/extensions/remove', {'id': crx.ID})
            self.assertEqual((status, answer['extensions'], [p['customExtensions'] for p in answer['profiles'] if p['id'] == 'p-1'], answer['templates'][0]['extensions']), (200, [], [['C:\\x']], ['D:\\y']))
            self.assertEqual(g.call('POST', '/api/extensions/remove', {'id': '../../x'})[0], 400)


class InTheBrowser(Case):
    def test_the_same_extension_in_two_profiles(self):
        """Loaded with the id of the store, from files that are the same on the disk; a newer version keeps what the older one stored."""
        play = need_browser()
        worker = "chrome.storage.local.get('n').then(s => chrome.storage.local.set({ n: (s.n || 0) + 1 })).then(() => { self.done = true; });"
        files = {'w.js': worker, 'r.json': json.dumps([{'id': 1, 'action': {'type': 'block'}, 'condition': {'urlFilter': '||blocked.example^'}}]), 'x.html': 'hello'}
        manifest = {'name': 'Shop helper', 'permissions': ['storage', 'declarativeNetRequest'], 'background': {'service_worker': 'w.js'}, 'update_url': 'https://clients2.google.com/service/update2/crx',
                    'declarative_net_request': {'rule_resources': [{'id': 'r', 'enabled': True, 'path': 'r.json'}]}}
        self.shop.has[crx.ID] = crx.signed(crx.archive(manifest, files))
        self.add(crx.ID)
        self.addCleanup(setattr, se, 'library', se.library)
        se.library = self.library

        def start(profile, wanted):
            folder = os.path.join(self.dir, profile)
            place, = se.usable_extensions([f'lib:{crx.ID}'], folder)[0]
            with play() as p:
                ctx = p.chromium.launch_persistent_context(folder, executable_path=CHROMIUM, headless=True, ignore_default_args=['--disable-extensions'],
                                                           args=[*ARGS, '--headless=new', '--load-extension=' + place, '--disable-extensions-except=' + place])
                try:
                    until = time.time() + 20
                    while time.time() < until and not ctx.service_workers:
                        time.sleep(0.1)
                    w = ctx.service_workers[0]
                    self.assertEqual(w.url, f'chrome-extension://{crx.ID}/w.js')
                    while time.time() < until and not w.evaluate('self.done === true'):
                        time.sleep(0.1)
                    self.assertEqual(w.evaluate("chrome.storage.local.get('n').then(s => [s.n, chrome.runtime.getManifest().version])"), wanted, profile)
                finally:
                    ctx.close()
        start('one', [1, '1.0'])
        start('one', [2, '1.0'])
        start('two', [1, '1.0'])
        self.assertEqual(sorted(os.listdir(self.library.place_of(crx.ID))), ['manifest.json', 'r.json', 'w.js', 'x.html'], 'the browser wrote nothing into the library')
        self.shop.has[crx.ID] = crx.signed(crx.archive({**manifest, 'version': '1.1'}, files))
        self.library.add(self.library.look_for_newer(crx.ID)['ticket'])
        start('one', [3, '1.1'])


if __name__ == '__main__':
    unittest.main()

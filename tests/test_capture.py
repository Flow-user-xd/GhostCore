"""tools/capture.html and tools/capture_to_preset.py: a real PC becomes a machine of the list.
Run: python -m unittest tests.test_capture -v"""
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tools')]
import capture_to_preset  # noqa: E402
import machines  # noqa: E402
import profile_rules as pr  # noqa: E402

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36'


def capture(key='rtx4060l', threads=20, memory=16, width=1536, height=960, scale=1.25, **more):
    g = pr.GPU_BY_KEY[key]
    return {'userAgent': UA, 'hardwareConcurrency': threads, 'deviceMemory': memory, 'webgl': {'unmaskedVendor': g.vendor, 'unmaskedRenderer': g.renderer},
            'screen': {'width': width, 'height': height, 'devicePixelRatio': scale}, **more}


class Capture(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.file = os.path.join(self.dir.name, 'machines.py')
        with open(os.path.join(ROOT, 'machines.py'), encoding='utf-8') as a, open(self.file, 'w', encoding='utf-8') as b:
            b.write(a.read())
        patch = mock.patch.object(capture_to_preset, 'FILE', self.file)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.dir.cleanup)

    def run_with(self, data, *argv):
        path, said, built = os.path.join(self.dir.name, 'capture.json'), io.StringIO(), []
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        with contextlib.redirect_stdout(said):
            code = capture_to_preset.main([path, *argv], build=lambda: built.append(1) or 0)
        return code, said.getvalue(), bool(built)

    def rows(self):
        spec = importlib.util.spec_from_file_location('machines_of_the_test', self.file)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.ROWS

    def test_a_laptop_is_added(self):
        code, said, built = self.run_with(capture(), '--cpu', '13th Gen Intel(R) Core(TM) i7-13700H', '--add')
        self.assertEqual((code, built), (0, True), said)
        row = self.rows()[-1]
        self.assertEqual(row[1:], ('Gaming & creator laptops', '13th Gen Core i7-13700H', 20, 16, 'rtx4060l', (1920, 1200)), 'the physical screen, not the one Windows\' scale leaves')
        self.assertRegex(row[0], r'^pc-13th-gen-core-i7-13700h-rtx4060l$')
        self.assertEqual(pr.machine_problem(row), '')
        self.assertEqual(self.rows()[:-1], machines.ROWS, 'what was there stays')

    def test_without_add_nothing_is_written(self):
        before = self.rows()
        code, said, built = self.run_with(capture(), '--cpu', 'Core i7-13700H')
        self.assertEqual((code, built, self.rows()), (0, False, before))
        self.assertIn('Add it with --add', said)

    def test_what_cannot_be_is_refused_with_the_reason(self):
        for data, argv, word in ((capture(), [], '--cpu'), (capture(threads=4), ['--cpu', 'X'], '4 threads'), (capture(width=800, height=600), ['--cpu', 'X'], '1000 x 750'),
                                 (capture(key='iris_xe', threads=16), ['--cpu', 'X', '--ram', '128'], '128 GB')):
            code, said, built = self.run_with(data, *argv, '--add')
            self.assertEqual((code, built, self.rows()), (1, False, machines.ROWS), said)
            self.assertIn(word, said)

    def test_a_machine_that_is_there_already(self):
        p = next(p for p in pr.PRESETS if p.category.startswith('Laptops') and p.panel[0] == 1920)
        code, said, built = self.run_with(capture(p.gpu, p.threads, min(p.ram, 32), *p.panel, 1), '--cpu', p.cpu, '--ram', str(p.ram), '--add')
        self.assertEqual((code, built), (1, False))
        self.assertIn('already', said)

    def test_an_unknown_card_and_a_mac(self):
        data = capture()
        data['webgl']['unmaskedRenderer'] = 'ANGLE (NVIDIA, NVIDIA GeForce RTX 9999 (0x0000ABCD) Direct3D11 vs_5_0 ps_5_0, D3D11)'
        for wrong in (data, capture(userAgent='Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)'), capture(webgl=None)):
            with self.assertRaises(SystemExit):
                self.run_with(wrong, '--cpu', 'X', '--add')

    def test_every_captured_machine_in_the_list_fits(self):
        for row in machines.ROWS:
            self.assertEqual(pr.machine_problem(row), '', row)

    def test_the_built_in_ones_fit_the_same_rule(self):
        for p in pr.PRESETS:
            self.assertEqual(pr.machine_problem((p.id.replace('_', '-').lower(), p.category, p.cpu, p.threads, p.ram, p.gpu, p.panel)), '', p.id)

    def test_the_page_reads_what_the_tool_needs(self):
        with open(os.path.join(ROOT, 'tools', 'capture.html'), encoding='utf-8') as f:
            page = f.read()
        for word in ('hardwareConcurrency', 'deviceMemory', 'unmaskedRenderer', 'devicePixelRatio', 'userAgent'):
            self.assertIn(word, page)


if __name__ == '__main__':
    unittest.main()

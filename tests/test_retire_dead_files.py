"""tools/retire_dead_files.py moves helper scripts aside and never deletes anything."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


class RetireTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='gc_retire_')
        os.makedirs(os.path.join(self.tmp, 'tools'))
        shutil.copy(os.path.join(ROOT, 'tools', 'retire_dead_files.py'), os.path.join(self.tmp, 'tools'))
        for name in ('patch_app.py', 'ultimate_weapon.py', 'emoji_log.txt', 'server.py', 'app.js'):
            with open(os.path.join(self.tmp, name), 'w') as f:
                f.write('content of ' + name)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_tool(self, *args):
        return subprocess.run([sys.executable, os.path.join(self.tmp, 'tools', 'retire_dead_files.py'), *args],
                              capture_output=True, text=True, timeout=30)

    def test_dry_run_changes_nothing(self):
        out = self.run_tool()
        self.assertEqual(out.returncode, 0)
        self.assertIn('would move patch_app.py', out.stdout)
        self.assertTrue(os.path.exists(os.path.join(self.tmp, 'patch_app.py')))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, '_retired')))

    def test_apply_moves_only_the_listed_files_and_keeps_their_content(self):
        out = self.run_tool('--apply')
        self.assertEqual(out.returncode, 0, out.stderr)
        for name in ('patch_app.py', 'ultimate_weapon.py', 'emoji_log.txt'):
            self.assertFalse(os.path.exists(os.path.join(self.tmp, name)), name)
        for name in ('server.py', 'app.js'):
            self.assertTrue(os.path.exists(os.path.join(self.tmp, name)), name + ' must stay')
        dest = os.path.join(self.tmp, '_retired')
        day = os.listdir(dest)[0]
        with open(os.path.join(dest, day, 'patch_app.py')) as f:
            self.assertEqual(f.read(), 'content of patch_app.py')
        self.assertTrue(os.path.exists(os.path.join(dest, day, 'WHY.txt')))

    def test_second_run_is_a_no_op(self):
        self.run_tool('--apply')
        out = self.run_tool('--apply')
        self.assertIn('already tidy', out.stdout)


if __name__ == '__main__':
    unittest.main()

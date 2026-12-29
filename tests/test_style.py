"""Slips that no other test sees: names nobody knows, values nobody uses, a language newer than the oldest Python GhostCore runs on.
ruff (pip install ruff) and Node are used when they are there; on GitHub both are, and eslint too (tools/eslint.config.mjs).
Run: python -m unittest tests.test_style -v"""
import ast
import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
os.environ.setdefault('GHOSTCORE_API_TOKEN', 'unit-test-token-0123456789abcdef0123456789')
import server  # noqa: E402

OLDEST = (3, 10)
LEAVE = {'.git', '__pycache__', 'browser_core', 'browser_core_new', 'browser_core_previous', '_pre_fix_backup', '_retired', 'extension_library', 'backups', 'node_modules', 'assets'}


def ours(*endings):
    for folder, folders, files in os.walk(ROOT):
        folders[:] = [f for f in folders if f not in LEAVE]
        yield from (os.path.join(folder, name) for name in files if name.endswith(endings))


class Style(unittest.TestCase):
    def test_every_program_is_written_for_the_oldest_python(self):
        found = list(ours('.py'))
        self.assertGreater(len(found), 80)
        for path in found:
            with open(path, encoding='utf-8') as f:
                try:
                    ast.parse(f.read(), path, feature_version=OLDEST)
                except SyntaxError as e:
                    self.fail(f'{os.path.relpath(path, ROOT)}, line {e.lineno}: {e.msg}')

    def test_no_slips_in_python(self):
        ruff = shutil.which('ruff')
        command = [ruff] if ruff else [sys.executable, '-m', 'ruff']
        if subprocess.run([*command, '--version'], capture_output=True).returncode:
            self.skipTest('ruff is not installed')
        done = subprocess.run([*command, 'check', '--no-cache', '--output-format', 'concise', '.'], cwd=ROOT, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-1000:])

    def test_every_script_can_be_read(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('Node is not installed')
        for path in ours('.js'):
            done = subprocess.run([node, '--check', path], capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(done.returncode, 0, done.stderr[-800:])

    def test_text_files_are_utf_8_without_a_mark(self):
        for path in ours('.py', '.js', '.mjs', '.css', '.html', '.md', '.json', '.yml', '.toml', '.txt'):
            if os.path.basename(path) in ('profiles.json', 'proxies.json'):
                continue
            with open(path, 'rb') as f:
                data = f.read()
            self.assertFalse(data.startswith(b'\xef\xbb\xbf'), path)
            data.decode('utf-8')


class TheParts(unittest.TestCase):
    """server.py and its parts (server.PARTS) take names from one another while they run: a wrong one would only be noticed by the person who clicks there."""
    def files(self):
        for module in (server, *server.PARTS):
            with open(module.__file__, encoding='utf-8') as f:
                yield module, ast.parse(f.read())

    def test_what_one_takes_from_another_exists(self):
        parts, seen = {m.__name__: m for m in server.PARTS}, 0
        for module, tree in self.files():
            for n in ast.walk(tree):
                if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name):
                    home = server if n.value.id == 'app' and module is not server else parts.get(n.value.id)
                    if home is not None:
                        seen += 1
                        self.assertTrue(hasattr(home, n.attr), f'{module.__name__}.py, line {n.lineno}: {ast.unparse(n)}')
        self.assertGreater(seen, 500)

    def test_no_name_inside_a_function_hides_a_part(self):
        parts = {m.__name__ for m in server.PARTS} | {'app'}
        for module, tree in self.files():
            for f in ast.walk(tree):
                if isinstance(f, (ast.FunctionDef, ast.Lambda)):
                    names = {a.arg for a in ast.walk(f.args) if isinstance(a, ast.arg)} | {n.id for n in ast.walk(f) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
                    self.assertFalse(names & parts, f'{module.__name__}.py, line {f.lineno}')

    def test_every_part_knows_the_same_program(self):
        self.assertEqual({m.app for m in server.PARTS}, {server})


if __name__ == '__main__':
    unittest.main()

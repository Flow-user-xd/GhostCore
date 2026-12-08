#!/usr/bin/env python3
"""Refuse to commit private GhostCore data.

Used as a git pre-commit hook (see install_git_hooks.py) and by make_clean_repo.py.
  python tools/secret_scan.py            scan the files staged for commit
  python tools/secret_scan.py --all      scan every tracked + untracked (not ignored) file
  python tools/secret_scan.py PATH ...   scan the given paths / folders
Exit code 0 = clean, 1 = something private was found."""
import json
import os
import re
import subprocess
import sys

FORBIDDEN_NAMES = re.compile(r'(^|/)(profiles|proxies)\.json(\.[^/]*)?$|\.bak$|(^|/)ghostcore\.(log|token)|(^|/)cookies?[_-].*\.(json|txt)$', re.I)
SKIP_DIRS = {'.git', 'node_modules', '__pycache__', 'browser_core', '_pre_fix_backup'}
TEXT_EXT = {'.py', '.js', '.json', '.md', '.txt', '.html', '.css', '.bat', '.ps1', '.sh', '.yml', '.yaml', '.cfg', '.ini', '.toml', '.env'}
URL_CRED = re.compile(r'\b(?:https?|socks[45h]?)://([^\s:/@"\']{1,64}):([^\s@"\']{3,128})@[\w.\-]+', re.I)
DPAPI_BLOB = re.compile(r'ghostcore-dpapi:v1:[A-Za-z0-9+/=]{20,}')
PLACEHOLDERS = {'password', 'pass', 'user', 'username', 'x', 'xxx', 'xxxx', '****', '<password>', '<pass>', 'secret', 'changeme', 'example', 'yourpassword', 'user:pass'}


def run(args):
    return subprocess.run(args, capture_output=True, text=True).stdout


def candidate_files(mode, paths):
    if paths:
        out = []
        for p in paths:
            if os.path.isdir(p):
                for root, dirs, files in os.walk(p):
                    dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
                    out += [os.path.join(root, f) for f in files]
            else:
                out.append(p)
        return out
    if mode == 'all':
        names = run(['git', 'ls-files', '--cached', '--others', '--exclude-standard']).splitlines()
    else:
        names = run(['git', 'diff', '--cached', '--name-only', '--diff-filter=ACMR']).splitlines()
    return [n for n in names if n]


def json_password_values(node):
    if isinstance(node, dict):
        for k, v in node.items():
            if k.lower() in ('password', 'pass', 'pwd') and isinstance(v, str) and v.strip():
                yield v
            else:
                yield from json_password_values(v)
    elif isinstance(node, list):
        for v in node:
            yield from json_password_values(v)


def scan_file(path):
    problems = []
    norm = path.replace('\\', '/')
    if FORBIDDEN_NAMES.search(norm):
        problems.append('private file name (profiles/proxies data, backups, logs or cookie exports must not be committed)')
        return problems
    ext = os.path.splitext(path)[1].lower()
    if ext not in TEXT_EXT or not os.path.isfile(path):
        return problems
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            text = f.read()
    except OSError:
        return problems
    if DPAPI_BLOB.search(text):
        problems.append('contains a sealed (DPAPI) password blob')
    for m in URL_CRED.finditer(text):
        if m.group(1).lower() not in PLACEHOLDERS and m.group(2).lower() not in PLACEHOLDERS:
            problems.append('contains a proxy/URL login (user:password@host)')
            break
    if ext == '.json':
        try:
            for value in json_password_values(json.loads(text)):
                if value.lower() not in PLACEHOLDERS:
                    problems.append('JSON has a non-empty "password" value')
                    break
        except ValueError:
            pass
    return problems


def main(argv):
    mode = 'all' if '--all' in argv else 'staged'
    paths = [a for a in argv if not a.startswith('--')]
    bad = 0
    for path in candidate_files(mode, paths):
        for problem in scan_file(path):
            print(f'  BLOCKED {path}: {problem}')
            bad += 1
    if bad:
        print(f'\nSecret scan found {bad} problem(s). Nothing private should be committed or published.')
        print('Unstage with `git rm --cached <file>` and make sure the file is listed in .gitignore.')
        return 1
    print('Secret scan: clean.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

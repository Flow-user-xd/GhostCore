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

# Files that hold private data whatever is in them: the two data files, their copies (also the daily ones in backups/), whole profiles, traffic and addresses of the profiles, the
# settings, templates, deleted profiles, password and backup note (of GhostCore itself, not those of an editor in a folder of its own), backup files, the logs, the access token, what this PC's real browser reports, exported cookies.
FORBIDDEN_NAMES = re.compile(r'(^|/)(profiles|proxies)\.json(\.[^/]*)?$|(^|/)(backups|extension_library)/|(^|/)(profiles|proxies)-\d[^/]*\.json$|\.bak$|\.(gcprofile|vault|key)$|(^|/)ghostcore(_start)?\.(log|token)|(^|/)(host_snapshot|activity)\.json|^(settings|templates|timetable|recycle_bin|auto_backup|password|script_tokens)\.json|(^|/)ghostcore_backup[^/]*\.json$|(^|/)cookies?[_-].*\.(json|txt)$', re.I)
SKIP_DIRS = {'.git', 'node_modules', '__pycache__', 'browser_core', 'browser_core_new', 'browser_core_previous', 'browser_core_previous_old', 'browser_core_swap', '_pre_fix_backup'}
BIGGEST = 5 * 1024 * 1024      # a text file of this project is far smaller; nobody writes a login into a larger one by hand
URL_CRED = re.compile(r'\b(?:https?|socks[45h]?)://([^\s:/@"\']{1,64}):([^\s@"\']{3,128})@(\[[0-9a-f:]+\]|[\w.\-]+)', re.I)
DPAPI_BLOB = re.compile(r'ghostcore-dpapi:v1:[A-Za-z0-9+/=]{20,}')
# "host:port:user:password", the way proxy sellers write it.  After a name (not an IP address) at least one letter has to follow: "server.py:12:5:300" is a place in a file.
PROXY_LINE = re.compile(r'(?<![\w.:/-])((?:\d{1,3}\.){3}\d{1,3}|(?:[a-z0-9-]+\.)+[a-z]{2,}(?=:\d+:[^\s]*[a-z])):\d{2,5}:([^\s:/"\'`<>{}()|,]{2,64}):([^\s:/"\'`<>{}()|,]{3,128})', re.I)
# Addresses that are reserved for examples (RFC 5737, 3849, 2606) or mean this PC: no proxy can be rented there, so a login next to one is an example
EXAMPLE_HOST = re.compile(r'^(127\.\d|192\.0\.2\.|198\.51\.100\.|203\.0\.113\.|\[?2001:db8:|1\.2\.3\.4$|5\.6\.7\.8$)|(^|\.)(example(\.(com|net|org))?|test|invalid|localhost)$', re.I)
KEYS = (('a GhostCore access token', re.compile(r'\bgc[2s]?_[A-Za-z0-9_-]{30,}')),
        ('a GitHub token', re.compile(r'\bgh[pousr]_[A-Za-z0-9]{36,}|\bgithub_pat_[A-Za-z0-9_]{40,}')),
        ('an AWS key', re.compile(r'\bAKIA[0-9A-Z]{16}\b')), ('a Google key', re.compile(r'\bAIza[0-9A-Za-z_-]{35}\b')), ('a Slack token', re.compile(r'\bxox[abprs]-[0-9A-Za-z-]{10,}')),
        ('an API key (sk-...)', re.compile(r'\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{32,}')), ('a private key', re.compile('-----BEGIN ' + r'(?:[A-Z]+ )*PRIVATE KEY-----')))
PLACEHOLDERS = {'password', 'pass', 'user', 'username', 'x', 'xxx', 'xxxx', '****', '<password>', '<pass>', 'secret', 'changeme', 'example', 'yourpassword', 'user:pass'}


def git(*args):
    return subprocess.run(['git', *args], capture_output=True).stdout


def git_names(*args):
    """File names from git.  -z, because git otherwise writes a name with an accent as "caf\\303\\251.json", which no program finds."""
    return [os.fsdecode(n) for n in git(*args, '-z').split(b'\0') if n]


def candidates(mode, paths):
    """(name inside the project, function that gives the content) for every file to look at.  The name is judged from the scanned folder on: a project that lies in a folder
    called "backups" is not a backup."""
    def reader(path):
        def read():
            with open(path, 'rb') as f:
                return f.read(BIGGEST)
        return read
    if paths:
        for p in paths:
            if not os.path.isdir(p):
                yield os.path.basename(p), reader(p)
                continue
            for root, dirs, files in os.walk(p):
                dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
                for f in files:
                    path = os.path.join(root, f)
                    yield os.path.relpath(path, p), reader(path)
    elif mode == 'all':
        for name in git_names('ls-files', '--cached', '--others', '--exclude-standard'):
            if os.path.isfile(name):
                yield name, reader(name)
    else:
        # What will be committed is what was staged, not what the file holds by now
        for name in git_names('diff', '--cached', '--name-only', '--diff-filter=ACMR'):
            yield name, lambda name=name: git('cat-file', 'blob', ':' + name)[:BIGGEST]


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


def login(m, host, user, password):
    return not EXAMPLE_HOST.search(m.group(host)) and m.group(user).lower() not in PLACEHOLDERS and m.group(password).lower() not in PLACEHOLDERS


def scan(name, content):
    """All problems of one file, given its name inside the project and its bytes."""
    if FORBIDDEN_NAMES.search(name.replace('\\', '/')):
        return ['private file name (profiles/proxies data, backups, logs or cookie exports must not be committed)']
    if b'\0' in content[:8192] and not content.startswith((b'\xff\xfe', b'\xfe\xff')):
        return []                                                                     # a picture or another binary file; text is known by its content, not by its ending
    text = content.decode('utf-16' if content.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8', errors='replace')
    problems = []
    if DPAPI_BLOB.search(text):
        problems.append('contains a sealed (DPAPI) password blob')
    if any(login(m, 3, 1, 2) for m in URL_CRED.finditer(text)):
        problems.append('contains a proxy/URL login (user:password@host)')
    if any(login(m, 1, 2, 3) for m in PROXY_LINE.finditer(text)):
        problems.append('contains a proxy login (host:port:user:password)')
    problems += ['contains ' + what for what, pattern in KEYS if pattern.search(text)]
    if name.lower().endswith('.json'):
        try:
            if any(value.lower() not in PLACEHOLDERS for value in json_password_values(json.loads(text))):
                problems.append('JSON has a non-empty "password" value')
        except ValueError:
            pass
    return problems


def scan_file(path):
    with open(path, 'rb') as f:
        return scan(os.path.basename(path), f.read(BIGGEST))


def main(argv):
    mode = 'all' if '--all' in argv else 'staged'
    paths = [a for a in argv if not a.startswith('--')]
    bad = 0
    for name, read in candidates(mode, paths):
        try:
            problems = scan(name, read())
        except OSError as e:
            problems = [f'could not be read ({e.strerror})']                          # an unread file is not a clean file
        for problem in problems:
            print(f'  BLOCKED {name}: {problem}'.encode('ascii', 'backslashreplace').decode())
            bad += 1
    if bad:
        print(f'\nSecret scan found {bad} problem(s). Nothing private should be committed or published.')
        print('Unstage with `git rm --cached <file>` and make sure the file is listed in .gitignore.')
        return 1
    print('Secret scan: clean.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

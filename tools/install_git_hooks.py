#!/usr/bin/env python3
"""Install the pre-commit hook that runs tools/secret_scan.py (run once from the repository root)."""
import os
import stat
import subprocess
import sys

root = subprocess.run(['git', 'rev-parse', '--show-toplevel'], capture_output=True, text=True).stdout.strip()
if not root:
    sys.exit('Not inside a git repository.')
hook = os.path.join(root, '.git', 'hooks', 'pre-commit')
os.makedirs(os.path.dirname(hook), exist_ok=True)
with open(hook, 'w', newline='\n') as f:
    f.write('#!/bin/sh\n# installed by tools/install_git_hooks.py\nexec python "$(git rev-parse --show-toplevel)/tools/secret_scan.py"\n')
os.chmod(hook, os.stat(hook).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
print('Installed pre-commit hook:', hook)

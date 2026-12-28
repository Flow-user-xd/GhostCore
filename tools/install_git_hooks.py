#!/usr/bin/env python3
"""Install the pre-commit hook that runs tools/secret_scan.py (run once from the repository root)."""
import os
import stat
import subprocess
import sys

# Windows brings a "python" of its own that only opens the Microsoft Store, so every candidate has to prove that it is Python.  Without one the commit is refused.
HOOK = '''#!/bin/sh
# installed by tools/install_git_hooks.py
scan="$(git rev-parse --show-toplevel)/tools/secret_scan.py"
for py in "python" "python3" "py -3"; do
  if $py -c "" >/dev/null 2>&1; then exec $py "$scan"; fi
done
echo "No Python found for the secret scan (tools/secret_scan.py), so nothing was committed." >&2
exit 1
'''

root = subprocess.run(['git', 'rev-parse', '--show-toplevel'], capture_output=True, text=True).stdout.strip()
if not root:
    sys.exit('Not inside a git repository.')
hook = os.path.join(root, '.git', 'hooks', 'pre-commit')
os.makedirs(os.path.dirname(hook), exist_ok=True)
with open(hook, 'w', newline='\n') as f:
    f.write(HOOK)
os.chmod(hook, os.stat(hook).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
print('Installed pre-commit hook:', hook)

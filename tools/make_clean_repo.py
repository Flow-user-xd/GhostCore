#!/usr/bin/env python3
"""Create a brand-new git repository with a single clean commit, ready to publish.

Why: the old history of a private project may contain things that must not become public (for example proxy
logins that were committed once). Deleting a file in a later commit does not remove it from history, so the safe
way to open-source is to publish a fresh history and rotate anything that ever leaked.

Usage (from the repository root):
    python tools/make_clean_repo.py                    # writes ../GhostCore-public
    python tools/make_clean_repo.py --out D:\\path\\to\\folder
Then follow the printed push instructions. Nothing is pushed automatically."""
import argparse
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import secret_scan  # noqa: E402

NEVER_COPY_DIRS = {'.git', 'browser_core', 'browser_core_new', 'browser_core_previous', 'browser_core_previous_old', 'browser_core_swap', 'extract_tmp', '_pre_fix_backup', '__pycache__', 'node_modules',
                   'profiles', 'profiles_data', 'backups', 'scratch'}


def tracked_or_new_files():
    # -z: without it git writes a name with an accent in quotes and with numbers, and the file would be left out
    out = subprocess.run(['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z'], cwd=ROOT, capture_output=True)
    if out.returncode == 0 and out.stdout:
        return [os.fsdecode(n) for n in out.stdout.split(b'\0') if n]
    files = []
    for root, dirs, names in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in NEVER_COPY_DIRS]
        files += [os.path.relpath(os.path.join(root, n), ROOT) for n in names]
    return files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=os.path.join(os.path.dirname(ROOT), os.path.basename(ROOT) + '-public'))
    args = ap.parse_args()
    out = os.path.abspath(args.out)
    if os.path.exists(out) and os.listdir(out):
        sys.exit(f'{out} already exists and is not empty. Choose another --out or remove it.')
    os.makedirs(out, exist_ok=True)

    copied = skipped = 0
    for rel in tracked_or_new_files():
        norm = rel.replace('\\', '/')
        parts = set(norm.split('/'))
        if parts & NEVER_COPY_DIRS or secret_scan.FORBIDDEN_NAMES.search(norm) or not os.path.isfile(os.path.join(ROOT, rel)):
            skipped += 1
            continue
        dst = os.path.join(out, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(ROOT, rel), dst)
        copied += 1
    print(f'Copied {copied} files, left out {skipped} private/ignored files.')

    print('Scanning the copy for secrets ...')
    if secret_scan.main([out]) != 0:
        shutil.rmtree(out, ignore_errors=True)
        sys.exit('Aborted: the copy still contained private data (removed). Fix the files above and run again.')

    def git(*a):
        return subprocess.run(['git', *a], cwd=out, capture_output=True, text=True)

    git('init', '-b', 'main')
    git('add', '-A')
    r = git('commit', '-m', 'Initial public release')
    if r.returncode != 0:
        print(r.stderr.strip() or r.stdout.strip())
        sys.exit('git commit failed (is user.name / user.email configured?).')
    print(f'\nClean repository created: {out}\n')
    print('Next steps (nothing was pushed):')
    print('  1. ROTATE every proxy login that was ever in profiles.json / proxies.json (they exist in the old git history).')
    print('  2. Create an EMPTY repository on GitHub (no README / licence), then:')
    print(f'       cd "{out}"')
    print('       git remote add origin https://github.com/<you>/GhostCore.git')
    print('       git push -u origin main')
    print('  3. Enable Settings -> Code security -> "Private vulnerability reporting" (SECURITY.md points to it).')
    print('  4. Keep the old private repository private, or delete it once you no longer need its history.')


if __name__ == '__main__':
    main()

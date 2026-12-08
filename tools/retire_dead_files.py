"""Move one-off helper scripts that nothing imports out of the project folder (never deletes anything).

    python tools/retire_dead_files.py            # show what would be moved
    python tools/retire_dead_files.py --apply    # move them into ./_retired/<date>/ and write a note

Each file here was a throw-away helper from earlier work: patch scripts that were meant to run once, a demo launcher that
still uses outdated GPU strings, and the old one-shot CDP injector that the persistent supervisor replaced.  Moving them
aside keeps the folder easy to read; moving a file back restores it.
"""
import datetime
import os
import shutil
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
DEAD = {
    'patch_app.py': 'one-time patch script for app.js (already applied)',
    'patch_deviceCatalog.py': 'one-time patch script for the device catalog (already applied)',
    'fix_emojis.py': 'one-time repair script for broken emoji bytes (already applied)',
    'emoji_log.txt': 'output of fix_emojis.py',
    'ultimate_weapon.py': 'demo launcher with outdated GPU strings; tools/capture.html and the dashboard replace it',
    'cdp_injector.py': 'old one-shot CDP injector; cdp_supervisor.py replaced it',
}


def main():
    apply = '--apply' in sys.argv
    present = [name for name in DEAD if os.path.exists(os.path.join(ROOT, name))]
    if not present:
        print('Nothing to move: the project folder is already tidy.')
        return 0
    dest = os.path.join(ROOT, '_retired', datetime.date.today().isoformat())
    for name in present:
        print(f'{"moving " if apply else "would move "}{name}: {DEAD[name]}')
    if not apply:
        print('\nRun again with --apply to move them (nothing is deleted).')
        return 0
    os.makedirs(dest, exist_ok=True)
    for name in present:
        target = os.path.join(dest, name)
        if os.path.exists(target):
            target = os.path.join(dest, name + '.' + datetime.datetime.now().strftime('%H%M%S'))
        shutil.move(os.path.join(ROOT, name), target)
    with open(os.path.join(dest, 'WHY.txt'), 'w', encoding='utf-8') as f:
        f.write('Files moved here by tools/retire_dead_files.py. Nothing imports them. Move a file back to restore it.\n\n')
        for name in present:
            f.write(f'{name}: {DEAD[name]}\n')
    print(f'\nMoved {len(present)} file(s) to {os.path.relpath(dest, ROOT)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())

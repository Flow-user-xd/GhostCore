"""Writes requirements.txt: exact versions, and the sha256 of every file pip may install, as PyPI lists them.  pip refuses a file with any other content.

    python tools/pin_requirements.py 17.4            the newest one for Python 3.11 and up
    python tools/pin_requirements.py 17.4 16.1       ... and the one for Python 3.10, for which newer versions no longer exist

Look at what is new in the version first, and run the tests afterwards."""
import json
import os
import re
import sys
import urllib.request

FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'requirements.txt')
PACKAGE, ACCEPTED, FOR_310 = 'websockets', '>=12.0,<18', '16.1'
HEAD = f'''# GhostCore needs one package from outside Python itself.  pip installs exactly the files listed here by their sha256 and refuses every other one.
# What may be installed already, for example by another program (tools/check_requirements.py; start.bat runs pip only when nothing fits):
#   accepted: {PACKAGE} {ACCEPTED}
# Written by tools/pin_requirements.py
'''


def wanted(name, python_310):
    """The files a PC with GhostCore can need: Windows, Linux for the tests, and the one that runs everywhere."""
    if name.endswith('-py3-none-any.whl'):
        return True
    m = re.match(r'[^-]+-[^-]+-cp3(\d+)-cp3\d+t?-(.+)\.whl$', name)
    return bool(m) and (int(m.group(1)) == 10) == python_310 and (m.group(2).startswith('win') or ('manylinux' in m.group(2) and m.group(2).endswith('x86_64')))


def lines(version, marker, python_310, files):
    chosen = sorted((f['filename'], f['digests']['sha256']) for f in files if wanted(f['filename'], python_310) and not f.get('yanked'))
    if not any('win_amd64' in name for name, _ in chosen):
        raise SystemExit(f'{PACKAGE} {version} has no file for Windows with this Python.')
    return ' \\\n'.join([f'{PACKAGE}=={version} ; python_version {marker} "3.11"', *(f'    --hash=sha256:{digest}' for _, digest in chosen)]) + '\n'


def on_pypi(version):
    with urllib.request.urlopen(f'https://pypi.org/pypi/{PACKAGE}/{version}/json', timeout=30) as answer:
        return json.load(answer)['urls']


def main(argv, look=on_pypi):
    if not argv or not all(re.fullmatch(r'\d+(\.\d+)+', v) for v in argv) or len(argv) > 2:
        raise SystemExit(__doc__)
    newest, older = argv[0], (argv + [FOR_310])[1]
    text = HEAD + lines(newest, '>=', False, look(newest)) + lines(older, '<', True, look(older))
    with open(FILE, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    print(f'requirements.txt: {PACKAGE} {newest}, and {older} for Python 3.10; {text.count("--hash")} files')


if __name__ == '__main__':
    main(sys.argv[1:])

"""Starts GhostCore without a window (start.bat does it) and waits until it answers.  Its icon is then beside the clock.
Exit code 0: it runs, or it ran already.  1: it did not start; what it said is shown."""
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAID = os.path.join(ROOT, 'ghostcore_start.log')              # what the program without a window prints until it runs
READY = b'GhostCore dashboard:'
PATIENCE = 120                                                # seconds
# A console of its own that nobody sees (a Python without any console would let a black window flash up for every helper program), and no tie to the window we are in
FLAGS = 0x08000000 | 0x00000200                               # CREATE_NO_WINDOW, CREATE_NEW_PROCESS_GROUP
LEAVE_JOB = 0x01000000                                        # CREATE_BREAKAWAY_FROM_JOB: some terminals end everything they started; not every one allows this


def start(command, out):
    more = dict(cwd=ROOT, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, close_fds=True, env=dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1'))
    if sys.platform != 'win32':
        return subprocess.Popen(command, start_new_session=True, **more)
    try:
        return subprocess.Popen(command, creationflags=FLAGS | LEAVE_JOB, **more)
    except OSError:
        return subprocess.Popen(command, creationflags=FLAGS, **more)


def said():
    try:
        with open(SAID, 'rb') as f:
            return f.read()
    except OSError:
        return b''


def main(arguments, command=None):
    try:
        out = open(SAID, 'wb')
    except OSError as e:                                      # the folder is read-only: GhostCore will say so in its own words
        print(f'  {SAID} cannot be written ({e.strerror}).')
        return 1
    with out:
        program = start((command or [sys.executable, os.path.join(ROOT, 'server.py'), '--tray']) + list(arguments), out)
    deadline = time.time() + PATIENCE
    while time.time() < deadline:
        ended = program.poll() is not None                    # (asked first: what it said last must not be missed)
        if READY in said():
            print('  GhostCore runs. Its icon is beside the clock (look behind the small arrow there).\n  To end it: right-click the icon, then Exit.')
            return 0
        if ended:
            text = said().decode('utf-8', 'replace').strip()
            print('\n'.join('  ' + line.strip() for line in text.splitlines()[-15:]) or f'  It ended at once (code {program.returncode}) and said nothing.')
            return 0 if program.returncode == 0 else 1
        time.sleep(0.2)
    print(f'  GhostCore did not answer within {PATIENCE} seconds. It may still come; ghostcore.log says what it does.')
    return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

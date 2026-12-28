"""The private line to a browser: DevTools over two pipes instead of a network port.

Through a DevTools port every program on this PC can read the cookies of an open profile and drive its window.  A pipe has no address and no name: only the browser and
GhostCore hold its ends, so there is nothing to connect to.

The line outlives GhostCore.  The browser inherits OUR two ends as well (it does not know about them), so nothing is cut when GhostCore ends: the window stays open and waits.
A GhostCore that is started again gets the ends back out of the browser's own process (take_back), which Windows allows only to the same user.

Messages are JSON, each one ended by a zero byte (what Chromium calls --remote-debugging-pipe).  Nothing here knows what the messages mean; see cdp_client and cdp_supervisor.
"""
import collections
import itertools
import json
import os
import queue
import stat
import subprocess
import sys
import threading

WINDOWS = sys.platform == 'win32'
PIPE_BYTES = 1024 * 1024               # room for what the browser says while no GhostCore runs: with a full pipe it would wait for us, even when it wants to close
KEEP_EVENTS = 5000                     # what is kept for a listener that is not there yet


class CdpError(Exception):
    """The browser cannot be talked to.  The text is meant for the person."""


# ---------------------------------------------------------------------------------------------- the two pipes
if WINDOWS:
    import msvcrt
    import _winapi

    def _pipe():
        """(end to read from, end to write to), as Windows handles that no other program inherits."""
        return _winapi.CreatePipe(None, PIPE_BYTES)

    def _close(end):
        _winapi.CloseHandle(end)

    def _file(end, mode):
        return open(msvcrt.open_osfhandle(end, os.O_RDONLY if mode == 'rb' else 0), mode, buffering=0)

    def _spawn(args, theirs, ours, options):
        """Start the browser with its two ends (and, when `ours` is given, with ours too).  Only the handles in this list are inherited, nothing else of ours."""
        give = [*theirs, *ours]
        start = subprocess.STARTUPINFO(lpAttributeList={'handle_list': give})
        for end in give:
            os.set_handle_inheritable(end, True)
        try:
            return subprocess.Popen([*args, '--remote-debugging-pipe', f'--remote-debugging-io-pipes={theirs[0]},{theirs[1]}'], startupinfo=start, close_fds=True, **options)
        finally:
            for end in give:
                os.set_handle_inheritable(end, False)

    def _out_of(pid, number, mode):
        """A copy of one end that the process `pid` holds under this number."""
        process = _winapi.OpenProcess(_winapi.PROCESS_DUP_HANDLE, False, pid)
        try:
            end = _winapi.DuplicateHandle(process, number, _winapi.GetCurrentProcess(), 0, False, _winapi.DUPLICATE_SAME_ACCESS)
        finally:
            _winapi.CloseHandle(process)
        if _winapi.GetFileType(end) != _winapi.FILE_TYPE_PIPE:
            _winapi.CloseHandle(end)
            raise OSError('this is not the end of a pipe')
        return end
else:
    import fcntl

    # Chromium wants its ends as number 3 and 4 here.  A tiny program puts them there and then becomes the browser (the process number stays the same).
    _AS_3_AND_4 = ('import os, sys; a, b = int(sys.argv[1]), int(sys.argv[2]); os.dup2(a, 3); os.dup2(b, 4); os.close(a); os.close(b); '
                   'os.execv(sys.argv[3], sys.argv[3:])')

    def _pipe():
        ends = []
        for low in os.pipe():
            ends.append(fcntl.fcntl(low, fcntl.F_DUPFD_CLOEXEC, 20))           # out of the way of 3 and 4
            os.close(low)
        try:
            fcntl.fcntl(ends[1], getattr(fcntl, 'F_SETPIPE_SZ', 1031), PIPE_BYTES)
        except OSError:
            pass
        return tuple(ends)

    def _close(end):
        os.close(end)

    def _file(end, mode):
        return open(end, mode, buffering=0)

    def _spawn(args, theirs, ours, options):
        if not os.access(args[0], os.X_OK):
            raise FileNotFoundError(2, os.strerror(2), args[0])
        return subprocess.Popen([sys.executable, '-ISc', _AS_3_AND_4, str(theirs[0]), str(theirs[1]), *args, '--remote-debugging-pipe'], pass_fds=(*theirs, *ours), **options)

    def _out_of(pid, number, mode):
        end = os.open(f'/proc/{pid}/fd/{number}', (os.O_RDONLY if mode == 'rb' else os.O_WRONLY) | os.O_CLOEXEC)
        if not stat.S_ISFIFO(os.fstat(end).st_mode):
            os.close(end)
            raise OSError('this is not the end of a pipe')
        return end


_open_lines = {}                        # process number of a browser -> the line this GhostCore has to it


def _ours(pid, line):
    for old in [p for p, known in _open_lines.items() if known.closed.is_set()]:
        del _open_lines[old]
    _open_lines[pid] = line
    return line


def start(args, keep=True, **options):
    """Start a browser on a private line; returns (process, line).  `args`: the browser and its switches; `options`: for subprocess.Popen.
    `keep`: the window may outlive GhostCore (line.record says how to get the line back).  Without it the browser closes itself as soon as GhostCore is gone."""
    their_in, our_out = _pipe()
    our_in, their_out = _pipe()
    try:
        process = _spawn(args, (their_in, their_out), (our_in, our_out) if keep else (), options)
    except BaseException:
        for end in (their_in, their_out, our_in, our_out):
            _close(end)
        raise
    _close(their_in)                                    # the browser has its own copies now; with ours open we would never notice its end
    _close(their_out)
    return process, _ours(process.pid, PipeLine(_file(our_in, 'rb'), _file(our_out, 'wb'), {'read': int(our_in), 'write': int(our_out)} if keep else None))


def take_back(pid, record):
    """The line of a browser that was started by a GhostCore which is gone.  Raises CdpError when it cannot be had."""
    known = _open_lines.get(pid)
    if known is not None and not known.closed.is_set():
        return known                                    # two readers on one line would take each other's messages
    try:
        reader = _file(_out_of(int(pid), int(record['read']), 'rb'), 'rb')
        writer = _file(_out_of(int(pid), int(record['write']), 'wb'), 'wb')
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise CdpError(f'the private line to this window could not be taken over ({getattr(e, "strerror", None) or e})') from e
    line = _ours(pid, PipeLine(reader, writer, dict(record)))
    line.end_half_message()
    return line


# ---------------------------------------------------------------------------------------------- the line
class PipeLine:
    """One browser's private line.  Several parts of GhostCore use it at the same time (supervisor, cookies, stop): every command gets a number of its own (number), and its
    answer goes to whoever sent it.  What the browser says by itself goes to the one listener; until there is one it is kept."""

    port = None                                         # (a line is what other browsers have a port for)

    def __init__(self, reader, writer, record=None):
        self._reader, self._writer = reader, writer
        self.record = record
        self.number = itertools.count(1).__next__       # the number for the next command, never twice
        self.closed = threading.Event()                 # the browser is gone
        self._lock = threading.RLock()
        self._waiting = {}                              # number -> who gets the answer
        self._listener, self._early = None, collections.deque(maxlen=KEEP_EVENTS)
        self._out = queue.SimpleQueue()                 # writing waits for the browser, so it has a thread of its own
        threading.Thread(target=self._read_loop, name='browser-line-in', daemon=True).start()
        threading.Thread(target=self._write_loop, name='browser-line-out', daemon=True).start()

    def __repr__(self):
        return f'<PipeLine {"closed" if self.closed.is_set() else "open"}>'

    # ------------------------------------------------------------ for the users of the line
    def post(self, message, answer=None):
        """Send one command (a dict; its 'id' comes from number()).  `answer` is called with the browser's answer, or with None when the line ends first.
        It is called from the line's own thread and must not wait for anything."""
        with self._lock:
            if self.closed.is_set():
                raise CdpError('The browser is closed.')
            if answer is not None:
                self._waiting[message['id']] = answer
        self._out.put(json.dumps(message).encode('utf-8') + b'\0')

    def listen(self, heard):
        """`heard` gets every event from now on, first of all those that came before it asked; None at the end of the line.  (Same rule: never wait in there.)"""
        with self._lock:
            self._listener = heard
            while self._listener is not None and self._early:
                self._tell_listener(self._early.popleft())
            if self.closed.is_set():
                self._tell_listener(None)

    def end_half_message(self):
        """After a change of owner: whatever the last one had not finished writing ends here, so that it cannot spoil our first command."""
        self._out.put(b'\0')

    def close(self):
        """We have no more use for the line.  A browser that does not hold our ends closes itself now."""
        self._out.put(None)

    # ------------------------------------------------------------ the two threads
    def _read_loop(self):
        begun = []                                      # the pieces of a message that is not complete yet
        try:
            while True:
                piece = self._reader.read(65536)
                if not piece:
                    break
                *whole, rest = piece.split(b'\0')
                for end in whole:
                    begun.append(end)
                    self._take(b''.join(begun))
                    begun = []
                if rest:
                    begun.append(rest)
        except (OSError, ValueError):
            pass
        self._end()
        self._out.put(None)
        self._shut(self._reader)

    def _take(self, raw):
        try:
            message = json.loads(raw)
        except ValueError:                              # the second half of something the GhostCore before us began to read
            return
        if not isinstance(message, dict):
            return
        with self._lock:
            if 'id' in message:
                self._tell(self._waiting.pop(message['id'], None), message)
            elif 'method' in message:
                if self._listener is not None:
                    self._tell_listener(message)
                else:
                    self._early.append(message)

    @staticmethod
    def _tell(who, message):
        """False when `who` cannot take it (a listener whose event loop has ended): the line itself must go on for the others."""
        try:
            if who is not None:
                who(message)
            return True
        except Exception:
            return False

    def _tell_listener(self, message):
        if not self._tell(self._listener, message):
            self._listener = None

    def _write_loop(self):
        while True:
            data = self._out.get()
            if data is None:
                break
            try:
                left = memoryview(data)
                while left:
                    left = left[self._writer.write(left) or 0:]
            except (OSError, ValueError):               # nobody reads any more; the other thread sees the end by itself
                break
        self._shut(self._writer)

    def _end(self):
        with self._lock:
            self.closed.set()
            waiting, self._waiting = list(self._waiting.values()), {}
            for answer in waiting:
                self._tell(answer, None)
            self._tell_listener(None)

    @staticmethod
    def _shut(end):
        try:
            end.close()
        except OSError:
            pass

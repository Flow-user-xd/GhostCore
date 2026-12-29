"""The icon beside the clock (Windows).  GhostCore runs without a window of its own; this icon is how the person sees that it runs, and where it ends.

No extra package: the few Windows functions are called through ctypes.  The part that decides what stands in the menu is in server.py ("the icon beside the clock").

    icon = Tray('GhostCore', 'favicon.ico', menu=lambda: [Item('Open', do=...), LINE, Item('More', sub=[...])], main=open_dashboard)
    icon.run()                      # shows the icon; returns after stop()
"""
import ctypes
import queue
import sys
import threading

AVAILABLE = sys.platform == 'win32'
LINE = None                         # a line between two parts of the menu
LONGEST = 60                        # characters of one line in the menu


class Item:
    """One line of the menu: `do` is called when it is chosen, `sub` opens another menu, with neither of them it is grey."""

    def __init__(self, text, do=None, sub=None, main=False):
        self.text, self.do, self.sub, self.main = text, do, sub, main


def shown(text):
    """A name as a menu can show it: one line, not too long, and "&" stays "&" (Windows takes it for the mark of a shortcut key)."""
    text = ' '.join(str(text).split())
    return (text if len(text) <= LONGEST else text[:LONGEST - 1].rstrip() + '…').replace('&', '&&')


if AVAILABLE:
    from ctypes import wintypes as w

    _Answer = ctypes.c_ssize_t
    _Procedure = ctypes.WINFUNCTYPE(_Answer, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

    class _Class(ctypes.Structure):
        _fields_ = [('style', w.UINT), ('procedure', _Procedure), ('class_extra', ctypes.c_int), ('window_extra', ctypes.c_int), ('instance', w.HINSTANCE), ('icon', w.HANDLE),
                    ('cursor', w.HANDLE), ('background', w.HANDLE), ('menu', w.LPCWSTR), ('name', w.LPCWSTR)]

    class _Icon(ctypes.Structure):                                      # NOTIFYICONDATAW
        _fields_ = [('size', w.DWORD), ('window', w.HWND), ('id', w.UINT), ('flags', w.UINT), ('message', w.UINT), ('icon', w.HANDLE), ('tip', w.WCHAR * 128), ('state', w.DWORD),
                    ('state_mask', w.DWORD), ('info', w.WCHAR * 256), ('version', w.UINT), ('info_title', w.WCHAR * 64), ('info_flags', w.DWORD), ('guid', ctypes.c_byte * 16),
                    ('info_icon', w.HANDLE)]

    def _functions():
        """user32, kernel32 and shell32 with the types of everything used here (without them a handle loses its upper half on 64-bit Windows)."""
        user, kernel, shell = (ctypes.WinDLL(n, use_last_error=True) for n in ('user32', 'kernel32', 'shell32'))
        for library, name, answer, arguments in (
                (kernel, 'GetModuleHandleW', w.HMODULE, [w.LPCWSTR]), (user, 'RegisterClassW', w.ATOM, [ctypes.POINTER(_Class)]), (user, 'UnregisterClassW', w.BOOL, [w.LPCWSTR, w.HINSTANCE]),
                (user, 'CreateWindowExW', w.HWND, [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[ctypes.c_int] * 4, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]),
                (user, 'DefWindowProcW', _Answer, [w.HWND, w.UINT, w.WPARAM, w.LPARAM]), (user, 'DestroyWindow', w.BOOL, [w.HWND]), (user, 'PostQuitMessage', None, [ctypes.c_int]),
                (user, 'PostMessageW', w.BOOL, [w.HWND, w.UINT, w.WPARAM, w.LPARAM]), (user, 'RegisterWindowMessageW', w.UINT, [w.LPCWSTR]),
                (user, 'GetMessageW', w.BOOL, [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT]), (user, 'TranslateMessage', w.BOOL, [ctypes.POINTER(w.MSG)]),
                (user, 'DispatchMessageW', _Answer, [ctypes.POINTER(w.MSG)]), (user, 'SetTimer', ctypes.c_size_t, [w.HWND, ctypes.c_size_t, w.UINT, w.LPVOID]),
                (user, 'LoadImageW', w.HANDLE, [w.HINSTANCE, w.LPCWSTR, w.UINT, ctypes.c_int, ctypes.c_int, w.UINT]), (user, 'LoadIconW', w.HANDLE, [w.HINSTANCE, w.LPVOID]),
                (user, 'GetSystemMetrics', ctypes.c_int, [ctypes.c_int]), (user, 'CreatePopupMenu', w.HMENU, []), (user, 'DestroyMenu', w.BOOL, [w.HMENU]),
                (user, 'AppendMenuW', w.BOOL, [w.HMENU, w.UINT, ctypes.c_size_t, w.LPCWSTR]), (user, 'SetMenuDefaultItem', w.BOOL, [w.HMENU, w.UINT, w.UINT]),
                (user, 'TrackPopupMenuEx', w.BOOL, [w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int, w.HWND, w.LPVOID]), (user, 'SetForegroundWindow', w.BOOL, [w.HWND]),
                (user, 'GetCursorPos', w.BOOL, [ctypes.POINTER(w.POINT)]), (user, 'MessageBoxW', ctypes.c_int, [w.HWND, w.LPCWSTR, w.LPCWSTR, w.UINT]),
                (user, 'GetWindowThreadProcessId', w.DWORD, [w.HWND, ctypes.POINTER(w.DWORD)]), (user, 'IsWindowVisible', w.BOOL, [w.HWND]), (user, 'IsIconic', w.BOOL, [w.HWND]),
                (user, 'GetWindow', w.HWND, [w.HWND, w.UINT]), (user, 'GetWindowTextLengthW', ctypes.c_int, [w.HWND]), (user, 'ShowWindow', w.BOOL, [w.HWND, ctypes.c_int]),
                (user, 'SetWindowPos', w.BOOL, [w.HWND, w.HWND, *[ctypes.c_int] * 4, w.UINT]),
                (shell, 'Shell_NotifyIconW', w.BOOL, [w.DWORD, ctypes.POINTER(_Icon)])):
            f = getattr(library, name)
            f.restype, f.argtypes = answer, arguments
        return user, kernel, shell

_CLOSE, _DESTROY, _TIMER, _END, _MENU_KEY = 0x0010, 0x0002, 0x0113, 0x0016, 0x007B           # WM_CLOSE, WM_DESTROY, WM_TIMER, WM_ENDSESSION, WM_CONTEXTMENU
_LEFT_UP, _RIGHT_UP, _SELECT, _SELECT_KEY = 0x0202, 0x0205, 0x0400, 0x0401                    # WM_LBUTTONUP, WM_RBUTTONUP, NIN_SELECT, NIN_KEYSELECT
_FROM_ICON, _WORK = 0x8001, 0x8002                                                            # our own messages: from the icon; there is something in the queue
_ADD, _CHANGE, _REMOVE, _VERSION = 0, 1, 2, 4                                                 # NIM_...


class Tray:
    """`menu`: called every time the menu opens, returns a list of Item and LINE.  `main`: a click on the icon.  `tip`: the text when the mouse rests on it, asked every two seconds.
    `ended`: Windows is shutting down.  What is chosen runs in a thread of its own, so the icon always answers."""

    def __init__(self, title, icon, menu, main, tip=None, ended=None, problem=None):
        self.title, self.icon_path, self.menu, self.main = title, icon, menu, main
        self.tip, self.ended, self.problem = tip or (lambda: title), ended or (lambda: None), problem or (lambda text: None)
        self.window, self.there, self.new_style, self._said = None, False, False, ''
        self._queue, self.ready = queue.SimpleQueue(), threading.Event()

    # ------------------------------------------------------------ from any thread
    def say(self, title, text):
        """A message that slides in beside the clock."""
        self._later(lambda: self._change(info=text, title=title))

    def stop(self):
        if self.window:
            self._user.PostMessageW(self.window, _CLOSE, 0, 0)

    def _later(self, what):
        self._queue.put(what)
        if self.window:
            self._user.PostMessageW(self.window, _WORK, 0, 0)

    def run_aside(self, do):
        def work():
            try:
                do()
            except Exception as e:
                self.problem(f'{type(e).__name__}: {e}')
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ the thread of the icon
    def run(self):
        self._user, self._kernel, self._shell = _functions()
        try:
            self._user.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))            # sharp letters in the menu on a screen with 125 % and more
        except (AttributeError, OSError):
            pass
        instance, name = self._kernel.GetModuleHandleW(None), f'{self.title} icon {id(self)}'
        self._procedure = _Procedure(self._message)                                 # (kept: Windows only has its address)
        shape = _Class(procedure=self._procedure, instance=instance, name=name)
        if not self._user.RegisterClassW(ctypes.byref(shape)):
            raise ctypes.WinError(ctypes.get_last_error())
        self._new_taskbar = self._user.RegisterWindowMessageW('TaskbarCreated')     # the taskbar was started again: it has forgotten all icons
        self.window = self._user.CreateWindowExW(0, name, self.title, 0, 0, 0, 0, 0, None, None, instance, None)
        if not self.window:
            raise ctypes.WinError(ctypes.get_last_error())
        width, height = (self._user.GetSystemMetrics(n) or 16 for n in (49, 50))
        self._picture = self._user.LoadImageW(None, self.icon_path, 1, width, height, 0x10) or self._user.LoadIconW(None, 32512)
        self._large = self._user.LoadImageW(None, self.icon_path, 1, *(self._user.GetSystemMetrics(n) or 32 for n in (11, 12)), 0x10) or self._picture
        try:
            self._user.ChangeWindowMessageFilterEx(w.HWND(self.window), self._new_taskbar, 1, None)               # (GhostCore "as administrator" would not hear of it)
        except (AttributeError, OSError):
            pass
        self._add()
        self._user.SetTimer(self.window, 1, 2000, None)
        self.ready.set()
        self._user.PostMessageW(self.window, _WORK, 0, 0)
        message = w.MSG()
        while self._user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            self._user.TranslateMessage(ctypes.byref(message))
            self._user.DispatchMessageW(ctypes.byref(message))
        self.window = None
        self._user.UnregisterClassW(name, instance)

    def _data(self, flags=0):
        return _Icon(size=ctypes.sizeof(_Icon), window=self.window, id=1, flags=flags, message=_FROM_ICON, icon=self._picture)

    def _add(self):
        """Right after the start of Windows the taskbar may not be there yet: then again with the next beat of the clock."""
        self._said = self.tip()[:127]
        data = self._data(0x1 | 0x2 | 0x4 | 0x80)                                   # message, picture, text (also shown in the new style)
        data.tip = self._said
        self.there = bool(self._shell.Shell_NotifyIconW(_ADD, ctypes.byref(data)) or self._shell.Shell_NotifyIconW(_CHANGE, ctypes.byref(data)))          # (or it is still there)
        if self.there:
            data.version = 4
            self.new_style = bool(self._shell.Shell_NotifyIconW(_VERSION, ctypes.byref(data)))

    def _change(self, tip=None, info=None, title=''):
        data = self._data((0x4 | 0x80 if tip is not None else 0) | (0x10 if info is not None else 0))
        if tip is not None:
            data.tip = self._said = tip[:127]
        if info is not None:
            data.info, data.info_title, data.info_flags = info[:255], title[:63], 0x4 | 0x20                  # with our own picture, the large one
            data.info_icon = self._large
        self._shell.Shell_NotifyIconW(_CHANGE, ctypes.byref(data))

    def _message(self, window, message, wide, long):
        try:
            if message == _FROM_ICON:
                event = long & 0xFFFF
                if event in (_SELECT, _SELECT_KEY) or (event == _LEFT_UP and not self.new_style):
                    self.run_aside(self.main)
                elif event == _MENU_KEY or (event == _RIGHT_UP and not self.new_style):
                    self._show_menu()
                return 0
            if message == _WORK:
                while not self._queue.empty():
                    self._queue.get()()
                return 0
            if message == _TIMER:
                if not self.there:
                    self._add()
                elif self.tip()[:127] != self._said:
                    self._change(tip=self.tip())
                return 0
            if message == self._new_taskbar:
                self._add()
                return 0
            if message == _END and wide:
                self.ended()
                return 0
            if message == _CLOSE:
                self._shell.Shell_NotifyIconW(_REMOVE, ctypes.byref(self._data()))
                self._user.DestroyWindow(window)
                return 0
            if message == _DESTROY:
                self._user.PostQuitMessage(0)
                return 0
        except Exception as e:
            self.problem(f'{type(e).__name__}: {e}')
            return 0
        return self._user.DefWindowProcW(window, message, wide, long)

    # ------------------------------------------------------------ the menu
    def build(self, items, actions):
        """The Windows menu for `items`; what is to be done for number n is added to `actions` at n - 1."""
        menu = self._user.CreatePopupMenu()
        for item in items:
            if item is LINE:
                self._user.AppendMenuW(menu, 0x800, 0, None)
            elif item.sub is not None:
                self._user.AppendMenuW(menu, 0x10, self.build(item.sub, actions), shown(item.text))
            elif item.do is None:
                self._user.AppendMenuW(menu, 0x1, 0, shown(item.text))
            else:
                actions.append(item.do)
                self._user.AppendMenuW(menu, 0, len(actions), shown(item.text))
                if item.main:
                    self._user.SetMenuDefaultItem(menu, len(actions), 0)
        return menu

    def _show_menu(self):
        place, actions = w.POINT(), []
        self._user.GetCursorPos(ctypes.byref(place))
        menu = self.build(self.menu(), actions)
        self._user.SetForegroundWindow(self.window)                                 # (or the menu would stay open when the person clicks somewhere else)
        chosen = self._user.TrackPopupMenuEx(menu, 0x2 | 0x80 | 0x100, place.x, place.y, self.window, None)
        self._user.PostMessageW(self.window, 0, 0, 0)
        self._user.DestroyMenu(menu)
        if chosen:
            self.run_aside(actions[chosen - 1])

    # ------------------------------------------------------------ more
    def ask(self, title, text, buttons=3, picture=0x20):
        """A question in a window of its own, in front of everything: 'yes', 'no' or 'cancel'.  buttons: 3 yes/no/cancel, 4 yes/no, 1 ok/cancel, 0 ok."""
        answer = ctypes.WinDLL('user32').MessageBoxW(None, text, title, buttons | picture | 0x40000 | 0x10000)          # topmost, to the front
        return {1: 'yes', 6: 'yes', 7: 'no'}.get(answer, 'cancel')


def _windows(user, pid):
    """The windows of this program that a person can see, the one on top first."""
    found = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def look(window, _more):
        owner = w.DWORD()
        user.GetWindowThreadProcessId(window, ctypes.byref(owner))
        if owner.value == pid and user.IsWindowVisible(window) and not user.GetWindow(window, 4) and user.GetWindowTextLengthW(window):       # no window that belongs to another one
            found.append(window)
        return True
    user.EnumWindows(look, 0)
    return found


def bring_to_front(pid):
    """Show the windows of this program (the person has just clicked on our icon, so Windows allows it); True when it has one."""
    user = _functions()[0]
    found = _windows(user, pid)
    for window in reversed(found):                                                  # the one that was on top of the others comes last, and so is on top again
        if user.IsIconic(window):
            user.ShowWindow(window, 9)
        user.SetForegroundWindow(window)
    return bool(found)


def lay_on_top(pid):
    """Lay the windows of this program over all others; True when it has one.  The keyboard stays where it is: only the program somebody works with may call another window to the
    front, for everybody else Windows opens it behind and lets its button in the taskbar blink.  Being "always on top" for a moment is open to all, and leaves the window above the others."""
    user = _functions()[0]
    found = _windows(user, pid)
    for window in reversed(found):
        if not user.IsIconic(window):
            for place in (-1, -2):                                                  # HWND_TOPMOST, HWND_NOTOPMOST
                user.SetWindowPos(window, place, 0, 0, 0, 0, 0x4013)                # neither moved nor resized nor activated, and without waiting for that program
    return bool(found)

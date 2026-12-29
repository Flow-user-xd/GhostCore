"""The windows of the open profiles on the screen: brought forward, side by side, one behind the other, or out of the way into the taskbar.

Only the place of the windows changes; what a website sees of that is what it sees when somebody moves a window with the mouse.  The keyboard stays where it is (see tray.lay_on_top)."""
import ctypes
import math

import tray

AVAILABLE = tray.AVAILABLE
HOW = ('front', 'tile', 'cascade', 'minimize')
LEAST_WIDTH, LEAST_HEIGHT = 500, 320                  # Chromium makes no window narrower than that
STEP, MOST = 34, 40


def places(n, area, how):
    """Where n windows go in `area` (x, y, width, height): [(x, y, width, height)]."""
    left, top, width, height = area
    if how == 'cascade':
        w, h = min(width, max(LEAST_WIDTH, width * 2 // 3)), min(height, max(LEAST_HEIGHT, height * 3 // 4))
        round_ = max(1, min((width - w) // STEP, (height - h) // STEP) + 1)
        return [(left + (i % round_) * STEP, top + (i % round_) * STEP, w, h) for i in range(n)]
    columns, rows = max(1, width // LEAST_WIDTH), max(1, height // LEAST_HEIGHT)
    cells = [(c, math.ceil(n / c)) for c in range(1, columns + 1) if math.ceil(n / c) <= rows] or [(columns, rows)]
    c, r = max(cells, key=lambda x: (min(width / x[0] / 1.3, height / x[1]), -x[0] * x[1]))        # the shape that leaves a window of an ordinary shape the most room
    out = []
    for i in range(n):
        place, layer = i % (c * r), i // (c * r)
        row, column = divmod(place, c)
        across = min(c, n - row * c) if not layer and n <= c * r else c                             # a last row that is not full uses the whole width
        shift = min(layer * STEP, width // c // 3, height // r // 3)
        x, y = left + width * column // across, top + height * row // r
        out.append((x + shift, y + shift, left + width * (column + 1) // across - x - shift, top + height * (row + 1) // r - y - shift))
    return out


if AVAILABLE:
    from ctypes import wintypes as w

    class _Monitor(ctypes.Structure):
        _fields_ = [('size', w.DWORD), ('whole', w.RECT), ('work', w.RECT), ('flags', w.DWORD)]

    _Each = ctypes.WINFUNCTYPE(w.BOOL, w.HANDLE, w.HDC, ctypes.POINTER(w.RECT), w.LPARAM)

    def _user():
        user = tray._functions()[0]
        for name, answer, arguments in (('EnumDisplayMonitors', w.BOOL, [w.HDC, w.LPVOID, _Each, w.LPARAM]), ('GetMonitorInfoW', w.BOOL, [w.HANDLE, ctypes.POINTER(_Monitor)]),
                                        ('IsZoomed', w.BOOL, [w.HWND]), ('ShowWindowAsync', w.BOOL, [w.HWND, ctypes.c_int])):
            f = getattr(user, name)
            f.restype, f.argtypes = answer, arguments
        return user


def screens():
    """[{'x', 'y', 'width', 'height', 'main'}]: the room for windows on every screen (without the taskbar), the main one first."""
    if not AVAILABLE:
        return []
    user, found = _user(), []

    def look(monitor, _dc, _rect, _more):
        info = _Monitor(size=ctypes.sizeof(_Monitor))
        if user.GetMonitorInfoW(monitor, ctypes.byref(info)):
            r = info.work
            found.append({'x': r.left, 'y': r.top, 'width': r.right - r.left, 'height': r.bottom - r.top, 'main': bool(info.flags & 1)})
        return True
    user.EnumDisplayMonitors(None, None, _Each(look), 0)
    return sorted(found, key=lambda s: (not s['main'], s['x'], s['y']))


def arrange(pids, how, screen=0):
    """Do it with every window of these programs.  Returns how many windows there are."""
    user = _user()
    windows = [window for pid in pids for window in tray._windows(user, pid)][:MOST]
    if not windows:
        return 0
    if how == 'minimize':
        for window in windows:
            user.ShowWindowAsync(window, 7)                                         # into the taskbar, without waking up another one
        return len(windows)
    there = screens()
    if how in ('tile', 'cascade') and there:
        one = there[screen if 0 <= screen < len(there) else 0]
        spots = places(len(windows), (one['x'], one['y'], one['width'], one['height']), how)
    else:
        spots = [None] * len(windows)
    for window, spot in zip(windows, spots):
        if spot is None:
            if user.IsIconic(window):
                user.ShowWindowAsync(window, 9)
        elif user.IsIconic(window) or user.IsZoomed(window):
            user.ShowWindowAsync(window, 4)                                         # out of the taskbar and out of full size, in its ordinary size
        x, y, width, height = spot or (0, 0, 0, 0)
        for place in (-1, -2):                                                      # on top of all others for a moment, which leaves it above them
            user.SetWindowPos(window, place, x, y, width, height, 0x4010 | (0 if spot else 0x3))
    return len(windows)

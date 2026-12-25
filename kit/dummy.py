"""Plain windows that act out a fixed timeline, as a program of their own: `python -m kit.dummy windows|fullscreen`.

It prints `ready`, waits for a line on its standard input and starts then. At the end it prints how many times
Windows refused to bring one of its windows to the front.
"""
import ctypes
import ctypes.wintypes as w
import sys
import time

from kit import win
from kit.win import kernel32, user32

CLASS_NAME = "LucentPerfWindow"
WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_POPUP = 0x80000000
SW_SHOWNORMAL, SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE = 1, 3, 6, 9
WM_CLOSE = 0x0010
QS_ALLINPUT = 0x04FF
PM_REMOVE = 1
COLOR_WINDOW = 5

SIZE = (420, 300)
START = [(40, 40), (240, 140), (440, 240)]
MOVED = [(480, 60), (60, 220), (280, 100)]

# (seconds, action, window)
WINDOWS = [
    (0.5, "open", 0), (1.5, "open", 1), (2.5, "open", 2),
    (4.0, "focus", 0), (5.0, "focus", 1), (6.0, "focus", 2),
    (8.0, "maximize", 0), (9.5, "restore", 0), (11.0, "minimize", 0), (12.5, "restore", 0),
    (14.0, "maximize", 1), (15.5, "restore", 1), (17.0, "minimize", 1), (18.5, "restore", 1),
    (20.0, "maximize", 2), (21.5, "restore", 2), (23.0, "minimize", 2), (24.5, "restore", 2),
    (25.5, "move", 0), (26.0, "move", 1), (26.5, "move", 2),
    (27.5, "close", 0), (28.0, "close", 1), (28.5, "close", 2),
]
# The window closes only after the 30 measured seconds.
FULLSCREEN = [(0.0, "cover", 0), (31.0, "close", 0)]

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", w.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", w.HINSTANCE), ("hIcon", w.HANDLE), ("hCursor", w.HANDLE),
                ("hbrBackground", w.HANDLE), ("lpszMenuName", w.LPCWSTR), ("lpszClassName", w.LPCWSTR)]


win.declare(user32.DefWindowProcW, ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
win.declare(user32.RegisterClassW, w.ATOM, ctypes.POINTER(WNDCLASS))
win.declare(user32.CreateWindowExW, w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, ctypes.c_void_p)
win.declare(user32.ShowWindow, w.BOOL, w.HWND, ctypes.c_int)
win.declare(user32.SetForegroundWindow, w.BOOL, w.HWND)
win.declare(user32.MoveWindow, w.BOOL, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.BOOL)
win.declare(user32.PostMessageW, w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
win.declare(user32.PeekMessageW, w.BOOL, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT)
win.declare(user32.TranslateMessage, w.BOOL, ctypes.POINTER(w.MSG))
win.declare(user32.DispatchMessageW, ctypes.c_ssize_t, ctypes.POINTER(w.MSG))
win.declare(user32.MsgWaitForMultipleObjectsEx, w.DWORD, w.DWORD, ctypes.c_void_p, w.DWORD, w.DWORD, w.DWORD)
win.declare(kernel32.GetModuleHandleW, w.HMODULE, w.LPCWSTR)

_window_procedure = WNDPROC(user32.DefWindowProcW)  # Windows keeps calling it, so it must stay referenced


def answer_messages_until(deadline):
    message = w.MSG()
    while (left := deadline - time.perf_counter()) > 0:
        user32.MsgWaitForMultipleObjectsEx(0, None, max(1, int(left * 1000)), QS_ALLINPUT, 0)
        while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, PM_REMOVE):
            user32.TranslateMessage(ctypes.byref(message))
            user32.DispatchMessageW(ctypes.byref(message))


def create(title, style, x, y, width, height):
    window = user32.CreateWindowExW(0, CLASS_NAME, title, style, x, y, width, height, None, None,
                                    kernel32.GetModuleHandleW(None), None)
    if not window:
        raise ctypes.WinError(ctypes.get_last_error())
    return window


def play(timeline):
    windows, refused = {}, 0
    start = time.perf_counter()
    for at, action, n in timeline:
        answer_messages_until(start + at)
        if action == "open":
            windows[n] = create(f"Window {n + 1}", WS_OVERLAPPEDWINDOW, *START[n], *SIZE)
        elif action == "cover":
            windows[n] = create("Full screen", WS_POPUP, 0, 0, *win.screen_size())
        if action in ("open", "cover"):
            user32.ShowWindow(windows[n], SW_SHOWNORMAL)
        if action in ("open", "cover", "focus"):
            refused += not user32.SetForegroundWindow(windows[n])
        elif action == "maximize":
            user32.ShowWindow(windows[n], SW_MAXIMIZE)
        elif action == "minimize":
            user32.ShowWindow(windows[n], SW_MINIMIZE)
        elif action == "restore":
            user32.ShowWindow(windows[n], SW_RESTORE)
        elif action == "move":
            user32.MoveWindow(windows[n], *MOVED[n], *SIZE, True)
        elif action == "close":
            user32.PostMessageW(windows[n], WM_CLOSE, 0, 0)
    answer_messages_until(time.perf_counter() + 0.5)
    return refused


if __name__ == "__main__":
    win.use_real_pixels()
    window_class = WNDCLASS(lpfnWndProc=_window_procedure, hInstance=kernel32.GetModuleHandleW(None),
                            hbrBackground=COLOR_WINDOW + 1, lpszClassName=CLASS_NAME)
    if not user32.RegisterClassW(ctypes.byref(window_class)):
        raise ctypes.WinError(ctypes.get_last_error())
    print("ready", flush=True)
    sys.stdin.readline()
    print(play({"windows": WINDOWS, "fullscreen": FULLSCREEN}[sys.argv[1]]), flush=True)

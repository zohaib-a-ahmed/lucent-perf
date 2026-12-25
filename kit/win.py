"""The Windows calls the measurement needs: windows, the pointer, processes, facts about the machine."""
import ctypes
import ctypes.wintypes as w
import os
import platform
import winreg

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x20
SM_CXSCREEN, SM_CYSCREEN = 0, 1
MOUSEEVENTF_MOVE = 0x0001
PER_MONITOR_AWARE_V2 = -4
PROCESS_TERMINATE = 0x0001
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
BELOW_NORMAL_PRIORITY_CLASS = 0x4000


class DISPLAY_DEVICE(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("DeviceName", w.WCHAR * 32), ("DeviceString", w.WCHAR * 128),
                ("StateFlags", w.DWORD), ("DeviceID", w.WCHAR * 128), ("DeviceKey", w.WCHAR * 128)]


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", w.DWORD), ("dwMemoryLoad", w.DWORD), ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def declare(function, restype, *argtypes):
    function.restype, function.argtypes = restype, argtypes


declare(user32.FindWindowExW, w.HWND, w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR)
declare(user32.IsWindowVisible, w.BOOL, w.HWND)
declare(user32.GetWindowRect, w.BOOL, w.HWND, ctypes.POINTER(w.RECT))
declare(user32.GetWindowLongPtrW, ctypes.c_ssize_t, w.HWND, ctypes.c_int)
declare(user32.GetDpiForWindow, w.UINT, w.HWND)
declare(user32.GetWindowThreadProcessId, w.DWORD, w.HWND, ctypes.POINTER(w.DWORD))
declare(user32.SetCursorPos, w.BOOL, ctypes.c_int, ctypes.c_int)
declare(user32.GetCursorPos, w.BOOL, ctypes.POINTER(w.POINT))
declare(user32.mouse_event, None, w.DWORD, ctypes.c_int, ctypes.c_int, w.DWORD, ctypes.c_size_t)
declare(user32.GetSystemMetrics, ctypes.c_int, ctypes.c_int)
declare(user32.SetProcessDpiAwarenessContext, w.BOOL, ctypes.c_void_p)
declare(user32.EnumDisplayDevicesW, w.BOOL, w.LPCWSTR, w.DWORD, ctypes.POINTER(DISPLAY_DEVICE), w.DWORD)
declare(kernel32.OpenProcess, w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
declare(kernel32.CloseHandle, w.BOOL, w.HANDLE)
declare(kernel32.GetPriorityClass, w.DWORD, w.HANDLE)
declare(kernel32.TerminateProcess, w.BOOL, w.HANDLE, w.UINT)
declare(kernel32.QueryFullProcessImageNameW, w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD))
declare(kernel32.K32EnumProcesses, w.BOOL, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD))
declare(kernel32.GlobalMemoryStatusEx, w.BOOL, ctypes.POINTER(MEMORYSTATUSEX))


def use_real_pixels():
    """All positions in physical pixels, whatever the display scaling is."""
    user32.SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)


def visible_window(class_name):
    """The first visible top-level window of that class, or None."""
    window = None
    while window := user32.FindWindowExW(None, window, class_name, None):
        if user32.IsWindowVisible(window):
            return window
    return None


def window_rect(window):
    rect = w.RECT()
    if not user32.GetWindowRect(window, ctypes.byref(rect)):
        raise ctypes.WinError(ctypes.get_last_error())
    return rect


def window_scale(window):
    return user32.GetDpiForWindow(window) / 96


def takes_the_pointer(window):
    """Lucent's bar lets clicks through except while the pointer is over the bar itself."""
    return not user32.GetWindowLongPtrW(window, GWL_EXSTYLE) & WS_EX_TRANSPARENT


def in_game_mode(dock):
    """While a game is in front, Lucent runs its own process at below-normal priority."""
    pid = w.DWORD()
    user32.GetWindowThreadProcessId(dock, ctypes.byref(pid))
    process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not process:
        return False
    priority = kernel32.GetPriorityClass(process)
    kernel32.CloseHandle(process)
    return priority == BELOW_NORMAL_PRIORITY_CLASS


def screen_size():
    return user32.GetSystemMetrics(SM_CXSCREEN), user32.GetSystemMetrics(SM_CYSCREEN)


def move_pointer(x, y):
    if not user32.SetCursorPos(x, y):
        raise ctypes.WinError(ctypes.get_last_error())


def pointer():
    point = w.POINT()
    if not user32.GetCursorPos(ctypes.byref(point)):
        raise ctypes.WinError(ctypes.get_last_error())
    return point.x, point.y


def nudge_mouse(dx, dy):
    """A movement as a real mouse makes it. Programs that listen to the mouse hear it, unlike `move_pointer`."""
    user32.mouse_event(MOUSEEVENTF_MOVE, dx, dy, 0, 0)


def park_pointer():
    """The top centre of the screen, as far from the bar as it gets."""
    move_pointer(screen_size()[0] // 2, 0)


def _image_path(process):
    size = w.DWORD(32768)
    path = ctypes.create_unicode_buffer(size.value)
    return path.value if kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)) else ""


def processes_in(folder):
    """The numbers of all processes whose program file lies in that folder."""
    pids, used = (w.DWORD * 8192)(), w.DWORD()
    kernel32.K32EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(used))
    prefix = os.path.normcase(os.path.realpath(folder)) + os.sep
    found = []
    for pid in pids[:used.value // ctypes.sizeof(w.DWORD)]:
        process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if process:
            if os.path.normcase(_image_path(process)).startswith(prefix):
                found.append(pid)
            kernel32.CloseHandle(process)
    return found


def end_process(pid):
    process = kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
    if process:
        kernel32.TerminateProcess(process, 1)
        kernel32.CloseHandle(process)


def _display_adapters():
    names, index = [], 0
    device = DISPLAY_DEVICE(cb=ctypes.sizeof(DISPLAY_DEVICE))
    while user32.EnumDisplayDevicesW(None, index, ctypes.byref(device), 0):
        if device.DeviceString not in names:
            names.append(device.DeviceString)
        index += 1
    return names


def machine():
    """The `machine` block of a result file."""
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        cpu = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    memory = MEMORYSTATUSEX(dwLength=ctypes.sizeof(MEMORYSTATUSEX))
    kernel32.GlobalMemoryStatusEx(ctypes.byref(memory))
    width, height = screen_size()
    return {
        "os": platform.platform(),
        "cpu": cpu,
        "logical_cpus": os.cpu_count(),
        "ram_gb": round(memory.ullTotalPhys / 2**30, 1),
        "gpu": _display_adapters(),
        "screen": f"{width}x{height}",
        "where": "github" if os.environ.get("GITHUB_ACTIONS") else "local",
    }

"""Reads what a program costs from Windows' own counters. Read-only, no administrator rights.

Take a `snapshot`, wait, take another, and give both to `cost`.
"""
import ctypes
import ctypes.wintypes as w
import re
import time
import winreg
from collections import defaultdict

IMAGE = "lucent-obsidian.exe"
UNNAMED = "(unnamed)"
MB = 2**20
TICKS_PER_MS = 10_000  # Windows counts time in units of 100 ns

# The app's helper processes run the same program and differ in their command line.
HELPERS = {"--lucent-guardian": "guardian", "--lucent-winkey": "key helper"}
ROLES = ("dock", *HELPERS.values(), "other")

SYSTEM_PROCESS_INFORMATION = 5
PROCESS_COMMAND_LINE_INFORMATION = 60
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STATUS_INFO_LENGTH_MISMATCH = 0xC0000004
THREAD_QUERY_LIMITED_INFORMATION = 0x0800
PDH_MORE_DATA = 0x800007D2

GPU_TIME = r"\GPU Engine(*)\Running Time"
GPU_MEMORY = (r"\GPU Process Memory(*)\Dedicated Usage", r"\GPU Process Memory(*)\Shared Usage")

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")
pdh = ctypes.WinDLL("pdh")


class UNICODE_STRING(ctypes.Structure):
    _fields_ = [("Length", w.USHORT), ("MaximumLength", w.USHORT), ("Buffer", ctypes.c_void_p)]


class THREAD(ctypes.Structure):
    _fields_ = [
        ("KernelTime", ctypes.c_longlong), ("UserTime", ctypes.c_longlong), ("CreateTime", ctypes.c_longlong),
        ("WaitTime", w.ULONG), ("StartAddress", ctypes.c_void_p),
        ("UniqueProcess", ctypes.c_void_p), ("UniqueThread", ctypes.c_void_p),
        ("Priority", w.LONG), ("BasePriority", w.LONG), ("ContextSwitches", w.ULONG),
        ("ThreadState", w.ULONG), ("WaitReason", w.ULONG),
    ]


class PROCESS(ctypes.Structure):
    _fields_ = [
        ("NextEntryOffset", w.ULONG), ("NumberOfThreads", w.ULONG), ("WorkingSetPrivateSize", ctypes.c_longlong),
        ("HardFaultCount", w.ULONG), ("NumberOfThreadsHighWatermark", w.ULONG), ("CycleTime", ctypes.c_ulonglong),
        ("CreateTime", ctypes.c_longlong), ("UserTime", ctypes.c_longlong), ("KernelTime", ctypes.c_longlong),
        ("ImageName", UNICODE_STRING), ("BasePriority", w.LONG), ("UniqueProcessId", ctypes.c_void_p),
        ("InheritedFromUniqueProcessId", ctypes.c_void_p), ("HandleCount", w.ULONG), ("SessionId", w.ULONG),
        ("UniqueProcessKey", ctypes.c_void_p), ("PeakVirtualSize", ctypes.c_size_t), ("VirtualSize", ctypes.c_size_t),
        ("PageFaultCount", w.ULONG), ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivatePageCount", ctypes.c_size_t),
        ("ReadOperationCount", ctypes.c_longlong), ("WriteOperationCount", ctypes.c_longlong),
        ("OtherOperationCount", ctypes.c_longlong), ("ReadTransferCount", ctypes.c_longlong),
        ("WriteTransferCount", ctypes.c_longlong), ("OtherTransferCount", ctypes.c_longlong),
    ]


class PDH_RAW_COUNTER(ctypes.Structure):
    _fields_ = [("CStatus", w.DWORD), ("TimeStamp", w.FILETIME), ("FirstValue", ctypes.c_longlong),
                ("SecondValue", ctypes.c_longlong), ("MultiCount", w.DWORD)]


class PDH_RAW_COUNTER_ITEM(ctypes.Structure):
    _fields_ = [("Name", w.LPWSTR), ("RawValue", PDH_RAW_COUNTER)]


def _declare(function, restype, *argtypes):
    function.restype, function.argtypes = restype, argtypes


_declare(ntdll.NtQuerySystemInformation, w.ULONG, w.ULONG, ctypes.c_void_p, w.ULONG, ctypes.POINTER(w.ULONG))
_declare(ntdll.NtQueryInformationProcess, w.ULONG, w.HANDLE, w.ULONG, ctypes.c_void_p, w.ULONG, ctypes.POINTER(w.ULONG))
_declare(kernel32.OpenProcess, w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
_declare(kernel32.OpenThread, w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
_declare(kernel32.CloseHandle, w.BOOL, w.HANDLE)
_declare(kernel32.LocalFree, ctypes.c_void_p, ctypes.c_void_p)
_declare(kernel32.GetThreadDescription, ctypes.c_long, w.HANDLE, ctypes.POINTER(ctypes.c_void_p))
_declare(kernel32.QueryThreadCycleTime, w.BOOL, w.HANDLE, ctypes.POINTER(ctypes.c_ulonglong))
_declare(pdh.PdhOpenQueryW, w.DWORD, w.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(w.HANDLE))
_declare(pdh.PdhAddEnglishCounterW, w.DWORD, w.HANDLE, w.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(w.HANDLE))
_declare(pdh.PdhCollectQueryData, w.DWORD, w.HANDLE)
_declare(pdh.PdhGetRawCounterArrayW, w.DWORD, w.HANDLE, ctypes.POINTER(w.DWORD), ctypes.POINTER(w.DWORD), ctypes.c_void_p)
_declare(pdh.PdhCloseQuery, w.DWORD, w.HANDLE)


def _cycles_per_ms():
    """The processor's nominal rate, which is also the rate of the cycle counters; None when it cannot be read."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            return winreg.QueryValueEx(key, "~MHz")[0] * 1000 or None
    except OSError:
        return None


CYCLES_PER_MS = _cycles_per_ms()


def _thread_details(tid):
    """(name, cycles) of a thread; cycles is None when the thread is gone or cannot be read."""
    handle = kernel32.OpenThread(THREAD_QUERY_LIMITED_INFORMATION, False, tid)
    if not handle:
        return "", None
    try:
        name, text, cycles = "", ctypes.c_void_p(), ctypes.c_ulonglong()
        if kernel32.GetThreadDescription(handle, ctypes.byref(text)) >= 0 and text.value:
            name = ctypes.wstring_at(text.value)
            kernel32.LocalFree(text)
        return name, cycles.value if kernel32.QueryThreadCycleTime(handle, ctypes.byref(cycles)) else None
    finally:
        kernel32.CloseHandle(handle)


def _command_line(pid):
    """The command line of a process; None when it is gone or cannot be read."""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        # The text follows the structure in the same buffer. A command line has at most 32,767 characters.
        buffer = ctypes.create_string_buffer(ctypes.sizeof(UNICODE_STRING) + (1 << 16))
        if ntdll.NtQueryInformationProcess(handle, PROCESS_COMMAND_LINE_INFORMATION, buffer, len(buffer),
                                           ctypes.byref(w.ULONG())):
            return None
        text = UNICODE_STRING.from_buffer(buffer)
        return ctypes.wstring_at(text.Buffer, text.Length // 2) if text.Buffer else None
    finally:
        kernel32.CloseHandle(handle)


def role(command_line):
    """Which of the app's processes this is, one of ROLES."""
    if command_line is None:
        return "other"
    return next((name for flag, name in HELPERS.items() if flag in command_line), "dock")


def _processes(image):
    size = w.ULONG(1 << 21)
    while True:
        buffer = ctypes.create_string_buffer(size.value)
        at = time.perf_counter()
        status = ntdll.NtQuerySystemInformation(SYSTEM_PROCESS_INFORMATION, buffer, size, ctypes.byref(size))
        if status == 0:
            break
        if status != STATUS_INFO_LENGTH_MISMATCH:
            raise OSError(f"NtQuerySystemInformation failed with status {status:#010x}")
        size = w.ULONG(size.value + (1 << 18))  # room for processes that start in the meantime

    image, found, offset = image.lower(), {}, 0
    while True:
        p = PROCESS.from_buffer(buffer, offset)
        name = ctypes.wstring_at(p.ImageName.Buffer, p.ImageName.Length // 2) if p.ImageName.Buffer else ""
        if name.lower() == image:
            threads = {}
            for t in (THREAD * p.NumberOfThreads).from_buffer(buffer, offset + ctypes.sizeof(PROCESS)):
                thread_name, cycles = _thread_details(t.UniqueThread)
                threads[t.UniqueThread, t.CreateTime] = {
                    "name": thread_name, "cycles": cycles, "ticks": t.KernelTime + t.UserTime,
                    "switches": t.ContextSwitches}
            # Process and thread numbers are reused, so the start time is part of the key.
            found[p.UniqueProcessId, p.CreateTime] = {
                "role": role(_command_line(p.UniqueProcessId)),
                "cycles": p.CycleTime, "ticks": p.KernelTime + p.UserTime, "private": p.PrivatePageCount,
                "working_set": p.WorkingSetSize, "handles": p.HandleCount, "threads": threads}
        if not p.NextEntryOffset:
            return at, found
        offset += p.NextEntryOffset


def _raw_values(counter):
    """{instance: value} of a wildcard counter; None when it has no instances at all."""
    size, count = w.DWORD(0), w.DWORD(0)
    buffer = None
    while True:
        status = pdh.PdhGetRawCounterArrayW(counter, ctypes.byref(size), ctypes.byref(count), buffer)
        if status != PDH_MORE_DATA:
            break
        buffer = ctypes.create_string_buffer(size.value)
    if status or buffer is None or not count.value:
        return None
    items = (PDH_RAW_COUNTER_ITEM * count.value).from_buffer(buffer)
    return {item.Name: item.RawValue.FirstValue for item in items if item.RawValue.CStatus in (0, 1)}


def _gpu(pids):
    """Graphics time per engine and graphics memory of these processes; None where Windows has no such counters."""
    query = w.HANDLE()
    if pdh.PdhOpenQueryW(None, 0, ctypes.byref(query)):
        return None
    try:
        counters = []
        for path in (GPU_TIME, *GPU_MEMORY):
            counter = w.HANDLE()
            if pdh.PdhAddEnglishCounterW(query, path, 0, ctypes.byref(counter)):
                return None
            counters.append(counter)
        if pdh.PdhCollectQueryData(query):
            return None
        at = time.perf_counter()
        values = [_raw_values(counter) for counter in counters]
    finally:
        pdh.PdhCloseQuery(query)
    if None in values:
        return None

    def ours(instances):
        return {name: value for name, value in instances.items()
                if (match := re.match(r"pid_(\d+)_", name)) and int(match[1]) in pids}

    engines, *memory = map(ours, values)
    return {"at": at, "engines": engines, "bytes": sum(sum(m.values()) for m in memory)}


def snapshot(image: str = IMAGE) -> dict:
    """Every running process with that image name, right now. Opaque to callers; pass two of them to `cost`."""
    at, processes = _processes(image)
    return {"at": at, "processes": processes, "gpu": _gpu({pid for pid, _ in processes})}


def _cpu_ms(new, old):
    """CPU time between two readings of one process or thread. `old` is None when it started in between."""
    if CYCLES_PER_MS and new["cycles"] is not None and (old is None or old["cycles"] is not None):
        return (new["cycles"] - (old["cycles"] if old else 0)) / CYCLES_PER_MS
    return (new["ticks"] - (old["ticks"] if old else 0)) / TICKS_PER_MS


def _switches(new, old):
    return (new["switches"] - (old["switches"] if old else 0)) & 0xFFFFFFFF  # the counter has 32 bits


def _gpu_ms_per_min(before, after):
    if not before or not after:
        return None
    ticks = sum(max(0, value - before["engines"].get(name, 0)) for name, value in after["engines"].items())
    return ticks / TICKS_PER_MS * 60 / (after["at"] - before["at"])


def cost(before: dict, after: dict) -> dict:
    """What those processes cost between two snapshots.

    `metrics` sums all processes; `by_process` has each of them by its role; `by_thread` is the process with the most
    threads. A process or thread that started in between counts in full, one that ended in between is left out.
    """
    seconds = after["at"] - before["at"]
    per_min = 60 / seconds
    old, new = before["processes"], after["processes"]

    roles = {}
    for key, process in new.items():
        earlier = old.get(key)
        earlier_threads = earlier["threads"] if earlier else {}
        switches = sum(_switches(t, earlier_threads.get(tid)) for tid, t in process["threads"].items())
        row = roles.setdefault(process["role"], {"cpu_ms_per_min": 0.0, "wakeups_per_min": 0.0, "private_mb": 0.0, "threads": 0})
        row["cpu_ms_per_min"] += _cpu_ms(process, earlier) * per_min
        row["wakeups_per_min"] += switches * per_min
        row["private_mb"] += process["private"] / MB
        row["threads"] += len(process["threads"])

    by_thread = defaultdict(lambda: {"cpu_ms_per_min": 0.0, "wakeups_per_min": 0.0})
    if new:
        key = max(new, key=lambda k: len(new[k]["threads"]))
        earlier_threads = old[key]["threads"] if key in old else {}
        for tid, thread in new[key]["threads"].items():
            row = by_thread[thread["name"] or UNNAMED]
            row["cpu_ms_per_min"] += _cpu_ms(thread, earlier_threads.get(tid)) * per_min
            row["wakeups_per_min"] += _switches(thread, earlier_threads.get(tid)) * per_min

    def total(field):
        return sum(process[field] for process in new.values())

    def all_roles(field):
        return sum(row[field] for row in roles.values())

    return {
        "seconds": seconds,
        "metrics": {
            "cpu_ms_per_min": all_roles("cpu_ms_per_min"),
            "wakeups_per_min": all_roles("wakeups_per_min"),
            "private_mb": all_roles("private_mb"),
            "working_set_mb": total("working_set") / MB,
            "handles": total("handles"),
            "threads": all_roles("threads"),
            "processes": len(new),
            "gpu_ms_per_min": _gpu_ms_per_min(before["gpu"], after["gpu"]),
            "gpu_mb": after["gpu"]["bytes"] / MB if after["gpu"] else None,
        },
        "by_process": {name: roles[name] for name in ROLES if name in roles},
        "by_thread": dict(by_thread),
    }

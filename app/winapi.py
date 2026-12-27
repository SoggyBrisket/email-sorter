"""The few Windows functions the app calls (window finding, hiding Betterbird, the frameless window), with their exact types.

Without declared types ctypes passes every number as a 32-bit int and reads every result as one, which cuts window and monitor
handles in half on 64-bit Windows. Here each function says what it takes and returns. A private copy of user32 is used, so
nothing else in the process (pywebview, for one) can change these declarations or be changed by them. Windows only.
"""
import ctypes
import os
import time
from ctypes import wintypes
from pathlib import Path

_U = None
ENUM_PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def user32():
    global _U
    if _U is not None:
        return _U
    u = ctypes.WinDLL("user32", use_last_error=True)
    H, B, I, U, P = wintypes.HWND, wintypes.BOOL, ctypes.c_int, wintypes.UINT, ctypes.c_void_p
    sigs = {
        "EnumWindows": ([ENUM_PROC, wintypes.LPARAM], B),
        "GetWindowThreadProcessId": ([H, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD),
        "GetClassNameW": ([H, wintypes.LPWSTR, I], I),
        "GetWindowTextLengthW": ([H], I),
        "GetWindowTextW": ([H, wintypes.LPWSTR, I], I),
        "IsWindowVisible": ([H], B),
        "IsIconic": ([H], B),
        "IsZoomed": ([H], B),
        "ShowWindow": ([H, I], B),
        "SetForegroundWindow": ([H], B),
        "ShowWindowAsync": ([H, I], B),
        "AllowSetForegroundWindow": ([wintypes.DWORD], B),
        "GetWindowRect": ([H, ctypes.POINTER(wintypes.RECT)], B),
        "GetCursorPos": ([ctypes.POINTER(wintypes.POINT)], B),
        "GetAsyncKeyState": ([I], wintypes.SHORT),
        "MonitorFromWindow": ([H, wintypes.DWORD], wintypes.HMONITOR),
        "GetMonitorInfoW": ([wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)], B),
        "SetWindowPos": ([H, H, I, I, I, I, U], B),
        "SystemParametersInfoW": ([U, U, P, U], B),
        "LoadImageW": ([wintypes.HINSTANCE, wintypes.LPCWSTR, U, I, I, U], wintypes.HANDLE),
        "SendMessageW": ([H, U, wintypes.WPARAM, wintypes.LPARAM], wintypes.LPARAM),
        "PostMessageW": ([H, U, wintypes.WPARAM, wintypes.LPARAM], B),
        "GetSystemMetrics": ([I], I),
        "GetWindowLongW": ([H, I], wintypes.LONG),
        "SetWindowLongW": ([H, I, wintypes.LONG], wintypes.LONG),
        "OpenClipboard": ([H], B),
        "EmptyClipboard": ([], B),
        "SetClipboardData": ([U, wintypes.HANDLE], wintypes.HANDLE),
        "CloseClipboard": ([], B),
    }
    for name, (args, res) in sigs.items():
        f = getattr(u, name)
        f.argtypes, f.restype = args, res
    try:
        u.GetDpiForWindow.argtypes, u.GetDpiForWindow.restype = [H], U   # Windows 10 1607 and newer
    except AttributeError:
        pass
    _U = u
    return u


def hold_for_reading(path):
    """Open a file so that nobody can change, replace or delete it until the returned handle is closed. Raises OSError."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k.CreateFileW.restype = wintypes.HANDLE
    GENERIC_READ, FILE_SHARE_READ, OPEN_EXISTING = 0x80000000, 1, 3
    h = k.CreateFileW(str(path), GENERIC_READ, FILE_SHARE_READ, None, OPEN_EXISTING, 0, None)
    if h is None or h == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    return h


def windows_of(want):
    """Top-level windows for which want(hwnd, pid) is true. The callback never lets an error escape into Windows."""
    u = user32()
    found = []

    def cb(hwnd, _):
        try:
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if want(hwnd, pid.value):
                found.append(hwnd)
        except Exception:
            pass
        return True
    proc = ENUM_PROC(cb)   # kept in a name until EnumWindows returns, so it is not freed while Windows still calls it
    u.EnumWindows(proc, 0)
    return found


def program_of(pid):
    """Full path of the program a process runs, or ""."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes, k.OpenProcess.restype = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE
    k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    h = k.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        size = wintypes.DWORD(1024)   # in: characters the buffer holds; out: characters written
        buf = ctypes.create_unicode_buffer(size.value)
        return buf.value if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) else ""
    finally:
        k.CloseHandle(h)


def close_app_windows(program):
    """Ask every window of this app to close (the ones run by `program`, the app's own python.exe), as if you had pressed its X."""
    u = user32()

    def ours(hwnd, pid):
        if not u.IsWindowVisible(hwnd) or title(hwnd) != "Email Sorter":
            return False
        runs = program_of(pid)
        return bool(runs) and os.path.samefile(runs, program)
    for hwnd in windows_of(ours):
        u.PostMessageW(hwnd, 0x0010, 0, 0)   # WM_CLOSE


def copy_text(text, hwnd):
    """Put text on the clipboard. True if it is there."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GlobalAlloc.argtypes, k.GlobalAlloc.restype = [wintypes.UINT, ctypes.c_size_t], wintypes.HGLOBAL
    k.GlobalLock.argtypes, k.GlobalLock.restype = [wintypes.HGLOBAL], ctypes.c_void_p
    k.GlobalUnlock.argtypes = k.GlobalFree.argtypes = [wintypes.HGLOBAL]
    k.GlobalFree.restype = wintypes.HGLOBAL
    u, data = user32(), (text + "\0").encode("utf-16-le")
    for _ in range(10):   # another program may be using it at this moment
        if u.OpenClipboard(hwnd):
            break
        time.sleep(0.05)
    else:
        return False
    try:
        mem = k.GlobalAlloc(0x0002, len(data))   # GMEM_MOVEABLE
        at = k.GlobalLock(mem) if mem else None
        if not at:
            return False
        ctypes.memmove(at, data, len(data))
        k.GlobalUnlock(mem)
        u.EmptyClipboard()
        if u.SetClipboardData(13, mem):   # CF_UNICODETEXT; the memory now belongs to Windows
            return True
        k.GlobalFree(mem)
        return False
    finally:
        u.CloseClipboard()


def no_taskbar_button(hwnd):
    u = user32()
    style = u.GetWindowLongW(hwnd, -20)
    u.SetWindowLongW(hwnd, -20, (style & ~0x40000) | 0x80 | 0x08000000)   # not WS_EX_APPWINDOW; WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE


_hooks = []


def never_activate():
    """From now on no window of the calling thread becomes the active one, so it cannot take the keyboard from another program. (The "no activate"
    window style alone only covers mouse clicks: opening the window would still activate it.)"""
    u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    PROC = ctypes.WINFUNCTYPE(wintypes.LPARAM, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
    u.SetWindowsHookExW.argtypes, u.SetWindowsHookExW.restype = [ctypes.c_int, PROC, wintypes.HINSTANCE, wintypes.DWORD], wintypes.HANDLE
    u.CallNextHookEx.argtypes, u.CallNextHookEx.restype = [wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM], wintypes.LPARAM

    def hook(code, wparam, lparam):
        print("DBG cbt", code, wparam, flush=True) if code in (5, 9) else None
        return 1 if code == 5 else u.CallNextHookEx(None, code, wparam, lparam)   # HCBT_ACTIVATE: 1 = do not
    proc = PROC(hook)
    _hooks.append((proc, u.SetWindowsHookExW(5, proc, None, k.GetCurrentThreadId())))   # WH_CBT; kept, because Windows goes on calling it


def allow_foreground():
    """Let the running copy bring its window to the front. Windows only lets the program you just started (this one) pass that on."""
    user32().AllowSetForegroundWindow(0xFFFFFFFF)   # ASFW_ANY


def to_front(hwnd):
    u = user32()
    if u.IsIconic(hwnd):
        u.ShowWindowAsync(hwnd, 9)   # SW_RESTORE; async: a window that is busy must not hold the app up
    u.SetForegroundWindow(hwnd)


def class_name(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32().GetClassNameW(hwnd, buf, 256)
    return buf.value


def title(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32().GetWindowTextW(hwnd, buf, 256)
    return buf.value


# The same id is on the Start menu and desktop shortcuts the installer makes; the test edition has its own, so the two never share a taskbar button.
APP_ID = "SoggyBrisket.EmailSorter" + (".Test" if (Path(__file__).resolve().parent / "testlab.py").exists() else "")


def set_app_id():
    """Group this process's windows under Email Sorter in the taskbar (with its icon), not under Python."""
    try:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [wintypes.LPCWSTR]
        shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long
        shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except (AttributeError, OSError):
        pass


def set_icon(hwnd, ico_path):
    """Put the app's icon on a window (title bar, taskbar, Alt+Tab) instead of the icon of python.exe."""
    u = user32()
    LR_LOADFROMFILE, IMAGE_ICON, WM_SETICON = 0x10, 1, 0x80
    for which, metric in ((1, 11), (0, 49)):   # ICON_BIG uses SM_CXICON, ICON_SMALL uses SM_CXSMICON
        size = u.GetSystemMetrics(metric) or (32 if which else 16)
        h = u.LoadImageW(None, str(ico_path), IMAGE_ICON, size, size, LR_LOADFROMFILE)
        if h:
            u.SendMessageW(hwnd, WM_SETICON, which, h)

"""The small window with a sign-in code or link (Windows, WebView2 through pywebview, like appwindow.py).

Started by the app: python signwindow.py <url>. It comes up at the bottom right, over other windows, and never takes the keyboard away from what
you are typing in. It waits outside the screen until the page has something to show (web/signin.js calls fit): a window that is really hidden
does not draw its page. Links open in your normal browser.
"""
import os
import sys
import threading
import time
from pathlib import Path

import webview

import winapi

ROOT = Path(__file__).resolve().parent
TITLE = "Sign-in code"
WIDTH, GAP = 400, 14
NOACTIVATE, TOPMOST = 0x0010, -1


def find_hwnd():
    me = os.getpid()
    found = winapi.windows_of(lambda hwnd, pid: pid == me and winapi.title(hwnd) == TITLE)
    return found[0] if found else None


def work_area():
    import ctypes
    from ctypes import wintypes
    r = wintypes.RECT()
    winapi.user32().SystemParametersInfoW(48, 0, ctypes.byref(r), 0)   # SPI_GETWORKAREA: the main screen without the taskbar
    return r.left, r.top, r.right, r.bottom


class Api:
    def __init__(self):
        self._w, self._closing, self._shown = None, False, False

    def fit(self, height):
        """The page is drawn and this high: size the window to it and show it."""
        hwnd = find_hwnd()
        if not hwnd or self._closing:
            return False
        dbg('fit')
        u = winapi.user32()
        try:
            scale = max(1.0, u.GetDpiForWindow(hwnd) / 96.0)
        except AttributeError:
            scale = 1.0
        l, t, r, b = work_area()
        w, gap = int(WIDTH * scale), int(GAP * scale)
        h = min(max(int(float(height) * scale), int(120 * scale)), b - t - 2 * gap)
        u.SetWindowPos(hwnd, TOPMOST, r - w - gap, b - h - gap, w, h, NOACTIVATE)
        self._shown = True
        return True

    def copy(self, text):
        return winapi.copy_text(str(text)[:100], find_hwnd())

    def close(self):
        if not self._closing:
            self._closing = True
            self._w.destroy()


T0 = time.time()


def dbg(*a):
    print(f"DBG {time.time() - T0:.3f}", *a, flush=True)


def watch_front():
    u = winapi.user32()
    import ctypes
    from ctypes import wintypes
    g = ctypes.WinDLL("user32").GetForegroundWindow
    g.restype = wintypes.HWND
    last = None
    while True:
        h = g()
        if h != last:
            dbg("front", h, winapi.title(h) if h else None)
            last = h
        time.sleep(0.002)


def quiet():
    """pywebview gives the page the keyboard as soon as its window is there. Not in this one."""
    from webview.platforms import winforms

    def on_shown(form, *_):
        dbg('on_shown')
        form.shown.set()
    winforms.BrowserView.BrowserForm.on_shown = on_shown


def before_show():
    """In the window's own thread, just before it appears for the first time."""
    dbg('before_show', threading.get_ident())
    hwnd = find_hwnd()
    if hwnd:
        import ctypes
        v = ctypes.c_uint()
        winapi.user32().SystemParametersInfoW(0x2000, 0, ctypes.byref(v), 0)
        dbg('locktimeout', v.value, 'ours', winapi.user32().GetForegroundWindow() == hwnd)
        winapi.no_taskbar_button(hwnd)
        dbg('after style', winapi.user32().GetForegroundWindow() == hwnd)
        winapi.show_quietly(hwnd)   # first, so that pywebview's own way, which activates it, finds it shown already
        dbg('shown quietly')


def main(url):
    winapi.set_app_id()
    threading.Thread(target=watch_front, daemon=True).start()
    api = Api()
    win = webview.create_window(TITLE, url, width=WIDTH, height=300, x=-20000, y=-20000, min_size=(200, 100), focus=False, on_top=True, frameless=True, easy_drag=False,
                                resizable=False, js_api=api, background_color="#ffffff")
    api._w = win
    win.events.before_show += before_show

    def give_up():
        time.sleep(40)
        if not api._shown:
            print("the sign-in window did not load", flush=True)
            os._exit(1)   # the app then uses a browser window
    threading.Thread(target=give_up, daemon=True).start()
    store = ROOT / "data" / "webview-signin"
    store.mkdir(parents=True, exist_ok=True)
    code = 1
    try:
        quiet()
        webview.start(private_mode=False, storage_path=str(store))
        code = 0
    except Exception:
        import traceback
        traceback.print_exc()
    finally:
        try:
            sys.stdout.flush()
        except (AttributeError, OSError, ValueError):
            pass
        os._exit(code)   # at once, for the reason given in appwindow.py


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: signwindow.py <url>")
    main(sys.argv[1])

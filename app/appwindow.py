"""The app's own frameless window (Windows, needs the optional pywebview package; uses the WebView2 that comes with Windows 10/11).

Started by the app itself: python appwindow.py <url>. The page draws its own title bar and the minimize / maximize / close
buttons (see web/app.js). When this process ends, the window is gone; the app then stops if "Stop the app when its window is
closed" is on. If this fails to start, the app falls back to a browser app window by itself.
"""
import json
import os
import sys
import threading
import time
from pathlib import Path

import webview

try:
    import faulthandler
    faulthandler.enable(all_threads=True)   # written to data/window.log
except Exception:
    pass

ROOT = Path(__file__).resolve().parent
PREFS = ROOT / "data" / "window.json"
PID = ROOT / "data" / "window.pid"


def resized_rect(edge, rect, dx, dy, min_w, min_h):
    """New (left, top, right, bottom) when the given edge/corner of the window is dragged by (dx, dy)."""
    l, t, r, b = rect
    if "w" in edge:
        l = min(l + dx, r - min_w)
    if "e" in edge:
        r = max(r + dx, l + min_w)
    if "n" in edge:
        t = min(t + dy, b - min_h)
    if "s" in edge:
        b = max(b + dy, t + min_h)
    return l, t, r, b


def _user32():
    import winapi
    return winapi.user32()


def find_hwnd():
    """This process's own main window (the frameless window)."""
    import winapi
    u, me = _user32(), os.getpid()
    found = winapi.windows_of(lambda hwnd, pid: pid == me and u.IsWindowVisible(hwnd) and winapi.title(hwnd).startswith("Email Sorter"))
    return found[0] if found else None


def _rect(hwnd):
    import ctypes
    from ctypes import wintypes
    r = wintypes.RECT()
    _user32().GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def _cursor():
    import ctypes
    from ctypes import wintypes
    p = wintypes.POINT()
    _user32().GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def _scale(hwnd):
    try:
        return max(1.0, _user32().GetDpiForWindow(hwnd) / 96.0)
    except Exception:
        return 1.0


def fit_to_screen():
    """Keep the whole window on the screen it is on (its title bar buttons are at the top right), whatever the size units were."""
    import ctypes
    import winapi
    for _ in range(25):
        hwnd = find_hwnd()
        if hwnd:
            break
        time.sleep(0.2)
    else:
        return
    time.sleep(0.4)

    u = _user32()
    mon = u.MonitorFromWindow(hwnd, 2)   # nearest monitor
    if not mon:
        return
    mi = winapi.MONITORINFO()
    mi.cbSize = ctypes.sizeof(mi)
    if not u.GetMonitorInfoW(mon, ctypes.byref(mi)):
        return
    wl, wt, wr, wb = mi.rcWork.left, mi.rcWork.top, mi.rcWork.right, mi.rcWork.bottom
    l, t, r, b = _rect(hwnd)
    w, h = min(r - l, wr - wl), min(b - t, wb - wt)
    x, y = min(max(l, wl), wr - w), min(max(t, wt), wb - h)
    if (x, y, w, h) != (l, t, r - l, b - t):
        u.SetWindowPos(hwnd, 0, x, y, w, h, 0x0004 | 0x0010)   # SWP_NOZORDER | SWP_NOACTIVATE


class Api:
    def __init__(self):
        self._w = None
        self._max = False
        self._closing = False

    def minimize(self):
        self._w.minimize()

    def toggle_maximize(self):
        (self._w.restore if self._max else self._w.maximize)()
        self._max = not self._max
        return self._max

    def close(self):
        if not self._closing:   # a second press while it is closing does nothing
            self._closing = True
            self._w.destroy()

    def start_resize(self, edge):
        """The page draws thin handles along the window edges; pressing one calls this. The window follows the mouse until it is released."""
        if edge not in ("n", "s", "e", "w", "ne", "nw", "se", "sw"):
            return
        threading.Thread(target=self._resize_loop, args=(edge,), daemon=True).start()

    def _resize_loop(self, edge):
        try:
            u = _user32()
            hwnd = find_hwnd()
            if not hwnd or u.IsZoomed(hwnd):
                return
            rect = _rect(hwnd)
            x0, y0 = _cursor()
            sc = _scale(hwnd)
            while u.GetAsyncKeyState(0x01) & 0x8000:   # left button still down
                x, y = _cursor()
                l, t, r, b = resized_rect(edge, rect, x - x0, y - y0, int(860 * sc), int(560 * sc))
                u.SetWindowPos(hwnd, 0, l, t, r - l, b - t, 0x0004 | 0x0010)
                time.sleep(0.012)
        except Exception:
            pass


def load_prefs():
    try:
        return json.loads(PREFS.read_text())
    except (OSError, ValueError):
        return {}


def after_shown():
    fit_to_screen()
    try:
        import winapi
        hwnd = find_hwnd()
        if hwnd:
            winapi.set_icon(hwnd, ROOT / "web" / "icon.ico")
    except Exception:
        pass


def main(url):
    if os.name == "nt":
        try:
            import winapi
            winapi.set_app_id()   # before any window exists, so the taskbar shows Email Sorter and its icon, not Python
        except Exception:
            pass
    prefs = load_prefs()
    try:
        scr = webview.screens[0]
        sw, sh = scr.width, scr.height
    except Exception:
        sw, sh = 1600, 900
    w = int(prefs.get("w") or min(max(sw * 0.7, 1000), 1500))
    h = int(prefs.get("h") or min(max(sh * 0.75, 680), 950))
    w, h = max(860, min(w, 1900)), max(560, min(h, 1200))   # fit_to_screen() then pulls it inside the real screen
    api = Api()
    win = webview.create_window("Email Sorter", url, width=w, height=h, min_size=(860, 560), frameless=True, easy_drag=False,
                                js_api=api, background_color="#eceff3")
    api._w = win

    def remember():
        try:
            if not api._max:
                PREFS.parent.mkdir(parents=True, exist_ok=True)
                PREFS.write_text(json.dumps({"w": int(win.width), "h": int(win.height)}))
        except Exception:
            pass
    win.events.closing += remember
    win.events.shown += lambda: threading.Thread(target=after_shown, daemon=True).start()
    try:   # downloads (attachments, reports, backups) are off by default in this window; they go to your Downloads folder
        webview.settings["ALLOW_DOWNLOADS"] = True
    except (AttributeError, TypeError):
        pass
    store = ROOT / "data" / "webview"
    store.mkdir(parents=True, exist_ok=True)
    try:
        PID.write_text(str(os.getpid()))   # so that starting the app again finds this window and brings it to the front (see window.focus_own)
    except OSError:
        pass
    code = 1
    try:
        webview.start(private_mode=False, storage_path=str(store))
        code = 0
    except Exception:
        import traceback
        traceback.print_exc()
    finally:
        # The window is closed. End here, at once: a normal exit takes the .NET bridge down while a call from the page may still be inside it,
        # and then Windows stops the process with an error box ("...overrun of a stack-based buffer..." or an unhandled .NET exception).
        for f in (sys.stdout, sys.stderr):
            try:
                f.flush()
            except (AttributeError, OSError, ValueError):
                pass
        os._exit(code)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: appwindow.py <url>")
    main(sys.argv[1])

"""Who may talk to the app: browser sessions, the PIN prompt, throttling and the idle auto-lock.

- Without a PIN the app still needs the one-time link printed at start (http://127.0.0.1:PORT/?k=...).
  Another program on this computer cannot guess it, so it cannot read your mail through the local web server.
- With a PIN, the PIN is the credential: after a correct PIN the browser gets a random session cookie
  (HttpOnly, SameSite=Strict, never readable by page scripts).
"""
import hmac
import secrets
import threading
import time

import common
import security
import signin
import vault

LAUNCH = secrets.token_urlsafe(24)
SESSIONS = {}          # session id -> {"t0": created, "seen": last used}
LOCK = threading.Lock()
FAIL = {"n": 0, "until": 0.0}
PIN_LOCK = threading.Lock()   # one PIN is checked at a time (see try_pin)
ACTIVITY = {"t": time.time()}
SESSION_MAX = 12 * 3600
NO_ACTIVITY = {"app/alive", "state", "auth/status", "events", "ingest/ping", "ingest/hello", "signin/cards"}   # background polling must not keep the app unlocked
SIGNIN_ONLY = {"signin/cards", "signin/dismiss"}   # all that the small window with a sign-in code (signin.py) may ask for
PUBLIC = {"app/alive", "auth/status", "auth/unlock", "auth/launch", "auth/show-window", "ingest/hello", "ingest/challenge", "ingest/session",
          "ingest/link-ask", "ingest/link-show", "ingest/link-done", "ingest/link-cancel"}


def cookie_name(port, purpose="app"):
    # A name of its own for the sign-in window: as a tab in your normal browser it must not take the place of the app's own session there.
    return f"sorter_{'signin' if purpose == 'signin' else 'sid'}_{port}"


def cookie(port, sid):
    s = SESSIONS.get(sid) or {}
    purpose = s.get("purpose", "app")
    return f"{cookie_name(port, purpose)}={sid}; Path={'/api/signin' if purpose == 'signin' else '/'}; HttpOnly; SameSite=Strict; Max-Age={SESSION_MAX}"


def _session(purpose="app", key=None):   # call it with LOCK held
    sid = secrets.token_urlsafe(32)
    SESSIONS[sid] = {"t0": time.time(), "seen": time.time(), "purpose": purpose, "key": key}
    return sid


def new_session():
    with LOCK:
        return _session()


def valid(sid, purpose="app"):
    if not sid:
        return False
    with LOCK:
        s = SESSIONS.get(sid)
        if not s or s["purpose"] != purpose:
            return False
        if time.time() - s["t0"] > SESSION_MAX:
            SESSIONS.pop(sid, None)
            return False
        s["seen"] = time.time()
        return True


def drop_all():
    with LOCK:
        SESSIONS.clear()
        EXTRA.clear()   # a link that nobody has used yet would otherwise still let somebody in after the next unlock


def touch():
    ACTIVITY["t"] = time.time()


# key -> (expiry, purpose). One-time links for extra windows, made by the app itself or by a signed-in session. "app" opens everything (the app's
# own window, the test lab's fake Betterbird); "signin" opens only what is in SIGNIN_ONLY.
EXTRA = {}
SIGNIN_KEY_LIFE = 30   # seconds. The key is in the window's command line, which other people on this computer may be able to read


def new_extra_key(ttl=120, purpose="app"):
    k = secrets.token_urlsafe(24)
    with LOCK:
        for old in [x for x, (t, _) in EXTRA.items() if t < time.time()]:
            EXTRA.pop(old, None)
        EXTRA[k] = (time.time() + ttl, purpose)
    return k


def new_signin_key():
    return new_extra_key(SIGNIN_KEY_LIFE, "signin")


def check_extra(key):
    """A new session, once, for a key made by new_extra_key (it works even when a PIN is set, because a signed-in session made it), else "".
    In one step with taking the key, so that locking the app always finds one of the two to drop."""
    if not key:
        return ""
    with LOCK:
        for k, (t, purpose) in list(EXTRA.items()):
            if hmac.compare_digest(str(key).encode(), k.encode()):
                EXTRA.pop(k, None)
                return _session(purpose, k) if t >= time.time() else ""
    return ""


def cancel_extra(key):
    """The window this key was made for is gone: neither the key nor the session it opened works any more."""
    with LOCK:
        EXTRA.pop(key, None)
        for sid in [x for x, s in SESSIONS.items() if key and s["key"] == key]:
            SESSIONS.pop(sid, None)


def check_launch(key):
    return bool(key) and hmac.compare_digest(str(key), LAUNCH)


# ---- throttling: every wrong PIN makes the next try wait longer ----

def throttled():
    return max(0, int(FAIL["until"] - time.time() + 0.99))


def failed():
    FAIL["n"] += 1
    wait = 0 if FAIL["n"] < 4 else min(300, 2 ** (FAIL["n"] - 3))
    FAIL["until"] = time.time() + wait


def succeeded():
    FAIL["n"] = 0
    FAIL["until"] = 0


def try_pin(pin):
    """Raises PermissionError on a wrong PIN or when throttled. One at a time: guesses sent in parallel would all pass the waiting
    time before the first one failed, and each check needs 128 MB of memory."""
    with PIN_LOCK:
        _try_pin(pin)


def _try_pin(pin):
    wait = throttled()
    if wait:
        raise PermissionError(f"Too many wrong PINs. Wait {wait} s.")
    try:
        if vault.unlocked():
            vault.verify_pin(pin)
        else:
            security.unlock(pin)
    except vault.BadPin:
        failed()
        raise PermissionError("Wrong PIN." + (f" Next try possible in {throttled()} s." if throttled() else ""))
    succeeded()


# ---- idle auto-lock ----

def _sign_out():
    drop_all()
    try:
        import ingest
        ingest.drop_sessions()
    except Exception:
        pass


def lock_now():
    """False when the last save failed (security.lost() has the words for the PIN screen). It is locked and everybody is signed out either way."""
    _sign_out()   # first, so that the add-on hands over nothing more while the last save runs
    try:
        return security.lock()
    finally:
        _sign_out()   # and whoever came in meanwhile
        signin.close()


def _watchdog():
    import jobs
    while True:
        time.sleep(15)
        try:
            if not (vault.enabled() and vault.unlocked()):
                continue
            minutes = common.load_settings().get("security", {}).get("auto_lock_minutes", 15)
            if minutes and time.time() - ACTIVITY["t"] > minutes * 60 and not jobs.running():
                lock_now()
        except Exception:
            pass


def start_watchdog():
    threading.Thread(target=_watchdog, daemon=True, name="autolock").start()

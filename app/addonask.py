"""Linking the Betterbird add-on with one click instead of copying the pairing code.

You press "Link with Email Sorter" in the add-on, both sides show the same six digits, and you say yes in the app. Only then is the pairing code handed
over, once, on that HTTPS connection. From there on everything works as in ingest.py: the code proves both sides and signs every request.

Why the digits: a program in between, or one that asks in the add-on's place, gets other digits than the add-on shows.
  1. add-on: ask  {commit: SHA256("link|a")}, with a secret random number a   -> {id, sn}, a random number of the app's
  2. add-on: show {id, a}      the app checks that this is the a that was promised
     both now have  digits = SHA256("num|a|sn|fp"), where fp is the certificate each side sees on its own end of the connection
  3. add-on: done {id, a}      "wait" until you answered in the app, then the code, or "no"
Because a is promised before sn is known, and shown only after it, nobody in between can try numbers until the digits match: there is one chance in a million.
"""
import hashlib
import hmac
import re
import secrets
import threading
import time

import common

LIFE = 120       # seconds a question stays open
QUIET = 20       # seconds without new questions after a no, so a program cannot keep asking
ASK = {}         # the one open question: {id, commit, sn, fp, t0, a, digits, answer}
_quiet = {"until": 0.0}
_lock = threading.Lock()


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def digits(a, sn, fp):
    return f"{int(_sha(f'num|{a}|{sn}|{fp}')[:12], 16) % 1000000:06d}"


def _fresh():
    if ASK and time.time() - ASK["t0"] > LIFE:
        ASK.clear()
    return ASK


def ask(commit, fp):
    if not fp:
        raise PermissionError("no HTTPS")
    if not re.fullmatch(r"[0-9a-f]{64}", str(commit)):
        raise ValueError("bad request")
    common.betterbird_token()   # raises Locked when the app is locked
    with _lock:
        now = time.time()
        # An open question is never replaced: the digits on the screen must not change just before you click.
        if now < _quiet["until"] or (_fresh() and not ASK["answer"]):
            raise PermissionError("Too many questions at once. Answer the one in Email Sorter, or wait a moment.")
        ASK.clear()
        ASK.update(id=secrets.token_hex(16), commit=commit, sn=secrets.token_hex(16), fp=fp, t0=now, a="", digits="", answer="")
        return {"id": ASK["id"], "sn": ASK["sn"]}


def _mine(ask_id, a, fp):
    """Is this the add-on that asked? It is the only one that knows a, and it has to be on the same certificate."""
    return bool(_fresh()) and ASK["id"] == ask_id and ASK["fp"] == fp and hmac.compare_digest(_sha(f"link|{a}"), ASK["commit"])


def show(ask_id, a, fp):
    with _lock:
        if not _mine(ask_id, a, fp):
            return {"ok": False}
        if not ASK["a"]:
            ASK.update(a=a, digits=digits(a, ASK["sn"], fp))
    common.notify()   # the app's window asks at once
    return {"ok": True}


def done(ask_id, a, fp):
    with _lock:
        if not _mine(ask_id, a, fp) or not ASK["a"]:
            return {"state": "gone"}
        if ASK["answer"] != "yes":
            return {"state": ASK["answer"] or "wait"}
    return {"state": "yes", "code": common.betterbird_token()}


def cancel(ask_id, a, fp):
    """The add-on's page was closed or asks anew."""
    with _lock:
        if _mine(ask_id, a, fp) and not ASK["answer"]:
            ASK.clear()
    common.notify()
    return {"ok": True}


def answer(ask_id, yes):
    """Your click in the app."""
    with _lock:
        if not _fresh() or ASK["id"] != ask_id or not ASK["digits"] or ASK["answer"]:
            raise RuntimeError("That question has ended. Press Link with Email Sorter in Betterbird again.")
        ASK["answer"] = "yes" if yes else "no"
        if not yes:
            _quiet["until"] = time.time() + QUIET
    common.notify()
    return {"ok": True}


def pending():
    with _lock:
        return {"id": ASK["id"], "digits": ASK["digits"]} if _fresh() and ASK["digits"] and not ASK["answer"] else None


def drop():
    with _lock:
        ASK.clear()

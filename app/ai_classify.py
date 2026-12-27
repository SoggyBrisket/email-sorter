"""Step 3 (uses AI): classify the emails the rules could not place.

Emails are grouped by sender (domain, or full address for free-mail providers).
Each group is classified once from a few sample subjects and the label is applied to
every pending email in that group. Your own rules and anything you sorted by hand are never touched.

Two providers (Settings > AI):
  anthropic  uses the Claude API (needs ANTHROPIC_API_KEY in the environment that started the app)
  ollama     runs offline against a local Ollama server, nothing leaves your machine. An address on another
             computer is refused, unless reply.allow_remote_model is on (Settings > Writing mail)

What is sent to the provider: sender address/name, a few subjects, an optional ~150 character
body preview (Settings > AI > send_snippets), and for Gmail the labels you already have on the mail.
Progress is saved after every batch, so you can stop and resume.
"""
import json
import os
import re
import urllib.request

from common import connect, is_local, kind_of, load_settings, open_ollama, profile_ids, set_job, should_stop
from report import one_line

PENDING = ("ai_checked=0 AND account=? AND source IS NOT 'manual' AND source IS NOT 'user' "
           "AND folder NOT IN ('sent','drafts','spam','trash','removed') AND (category IS NULL OR confidence < 0.6)")

SYSTEM = "You sort a person's email into a two-level category tree. Reply with a JSON array only, no prose and no code fences."

INSTRUCTIONS = """For each sender group below, choose a category and subcategory.

Rules:
- Reuse a category/subcategory from the existing list when it fits. Only invent a new one when nothing fits.
- Keep names short (1-3 words, Title Case). Aim for roughly 10-15 top-level categories overall.
- Personal one-to-one correspondence goes in Personal / People.
- If a group has a current_guess with low confidence, confirm or correct it.
- If you really cannot tell, use Needs Review / Unclear with confidence under 0.5.
- confidence is 0.0-1.0.

Return: [{"id": <group id>, "category": "...", "subcategory": "...", "confidence": 0.9}, ...]"""


def clean(text, fallback):
    text = re.sub(r"[/\\\"]", " ", one_line(text or "")).strip()
    return text[:40] or fallback


def parse_json_array(text):
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end == -1:
        raise ValueError("no JSON array in response")
    return json.loads(text[start:end + 1])


def existing_taxonomy(conn, account):
    rows = conn.execute("SELECT category || ' / ' || subcategory FROM emails WHERE account=? AND category IS NOT NULL "
                        "AND category NOT IN ('Sent','Junk') GROUP BY category, subcategory ORDER BY COUNT(*) DESC LIMIT 80",
                        (account,)).fetchall()
    return [one_line(r[0]) for r in rows]


def build_payload(conn, account, batch, cfg):
    payload = []
    for idx, g in enumerate(batch):
        rows = conn.execute(f"SELECT from_name, subject, snippet, has_unsub, labels, category, subcategory, confidence FROM emails "
                            f"WHERE group_key=? AND {PENDING} ORDER BY ts DESC LIMIT 60", (g["group_key"], account)).fetchall()
        subjects = []
        for r in rows:
            s = (r["subject"] or "")[:120]
            if s and s not in subjects:
                subjects.append(s)
            if len(subjects) >= cfg["samples_per_group"]:
                break
        item = {"id": idx, "sender": g["group_key"], "name": rows[0]["from_name"] if rows else "", "email_count": g["n"],
                "has_unsubscribe_header": any(r["has_unsub"] for r in rows), "sample_subjects": subjects}
        if rows and rows[0]["category"]:
            item["current_guess"] = f"{rows[0]['category']} / {rows[0]['subcategory']} ({rows[0]['confidence']:.2f})"
        if kind_of(account) == "gmail":
            labels = {l for r in rows for l in json.loads(r["labels"] or "[]") if not l.startswith(("CATEGORY_", "Category "))}
            if labels:
                item["your_gmail_labels"] = sorted(labels)[:6]
        if cfg["send_snippets"] and rows and rows[0]["snippet"]:
            item["preview"] = rows[0]["snippet"][:150]
        payload.append(item)
    return payload


def build_prompt(taxonomy, payload):
    return (INSTRUCTIONS + "\n\nExisting categories:\n" + ("\n".join(taxonomy) if taxonomy else "(none yet)")
            + "\n\nSender groups:\n" + json.dumps(payload, ensure_ascii=False))


class RemoteOllama(RuntimeError):
    """The Ollama address is on another computer, and that is not allowed."""


def check_ollama_address(cfg):
    """The same switch as for replies (replies.ollama_chat). It is read each time, so switching it off also stops a running job."""
    if not is_local(cfg["ollama_url"]) and not load_settings()["reply"].get("allow_remote_model"):
        raise RemoteOllama("Sorting with Ollama only uses an AI on this computer. The Ollama address is not local, so nothing was sent to it. "
                           "Change it in Settings > AI, or allow it in Settings > Writing mail.")


def ask_ollama(cfg, prompt):
    check_ollama_address(cfg)
    body = json.dumps({"model": cfg["ollama_model"], "system": SYSTEM, "prompt": prompt, "stream": False, "format": "json",
                       "options": {"temperature": 0}}).encode()
    req = urllib.request.Request(cfg["ollama_url"].rstrip("/") + "/api/generate", body, {"Content-Type": "application/json"})   # noqa: S310 (open_ollama checks it)
    with open_ollama(req, 600) as resp:
        text = json.loads(resp.read())["response"]
    try:
        data = json.loads(text)
        if isinstance(data, dict):  # some models wrap the array in an object
            data = next((v for v in data.values() if isinstance(v, list)), [])
        return data
    except ValueError:
        return parse_json_array(text)


def make_asker(cfg, log):
    """-> function(prompt) -> list of dicts"""
    if cfg["provider"] == "ollama":
        check_ollama_address(cfg)   # before the job starts, not after a few failed groups
        return lambda prompt: ask_ollama(cfg, prompt)
    import deps
    deps.ensure_requirements(log)
    import anthropic
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError("ANTHROPIC_API_KEY is not set. Set it in the terminal that starts the app, "
                           "or switch Settings > AI to the offline Ollama provider.")
    client = anthropic.Anthropic()

    def ask(prompt):
        resp = client.messages.create(model=cfg["model"], max_tokens=4000, system=SYSTEM,
                                      messages=[{"role": "user", "content": prompt}])
        return parse_json_array("".join(b.text for b in resp.content if b.type == "text"))
    return ask


def test_connection():
    cfg = load_settings()["ai"]
    try:
        ask = make_asker(cfg, lambda m: None)
        out = ask('Return exactly this JSON array: [{"id": 0, "category": "Test", "subcategory": "Ok", "confidence": 1}]')
        return {"ok": bool(out), "provider": cfg["provider"], "message": "Connected." if out else "Empty reply."}
    except Exception as exc:
        return {"ok": False, "provider": cfg["provider"], "message": str(exc)[:300]}


def pending_counts():
    conn = connect(check=False)
    try:
        return {a: conn.execute(f"SELECT COUNT(*) FROM emails WHERE {PENDING}", (a,)).fetchone()[0] for a in profile_ids()}
    finally:
        conn.close()


def run(account, job_key=None):
    job_key = job_key or f"{account}:ai"
    cfg = load_settings()["ai"]
    ask = make_asker(cfg, lambda msg: set_job(job_key, message=msg))
    conn = connect()
    groups = conn.execute(f"SELECT group_key, COUNT(*) AS n FROM emails WHERE {PENDING} GROUP BY group_key ORDER BY n DESC", (account,)).fetchall()
    total_emails = sum(g["n"] for g in groups)
    set_job(job_key, total=len(groups), done=0, message=f"{len(groups):,} sender groups covering {total_emails:,} emails ({cfg['provider']})")
    per_call = max(1, int(cfg["groups_per_call"]))
    groups_done = emails_done = failed = 0
    last_error = ""
    for i in range(0, len(groups), per_call):
        if should_stop(job_key):
            break
        batch = groups[i:i + per_call]
        results = None
        for _ in range(2):
            try:
                results = {int(d["id"]): d for d in ask(build_prompt(existing_taxonomy(conn, account), build_payload(conn, account, batch, cfg)))}
                break
            except RemoteOllama:
                raise
            except Exception as exc:
                last_error = str(exc)[:80]
        if results is None:
            failed += len(batch)
            groups_done += len(batch)
            set_job(job_key, done=groups_done, message=f"{emails_done:,}/{total_emails:,} emails sorted, {failed} groups failed ({last_error})")
            if failed >= 3 * per_call and emails_done == 0:
                raise RuntimeError(f"AI step keeps failing: {last_error}")
            continue
        for idx, g in enumerate(batch):
            d = results.get(idx)
            if not d:
                failed += 1
                continue
            try:
                conf = max(0.0, min(1.0, float(d.get("confidence", 0.7))))
            except (TypeError, ValueError):
                conf = 0.7
            cur = conn.execute(f"UPDATE emails SET category=?, subcategory=?, confidence=?, source='ai', ai_checked=1 "
                               f"WHERE group_key=? AND {PENDING}",
                               (clean(d.get("category"), "Needs Review"), clean(d.get("subcategory"), "General"), conf,
                                g["group_key"], account))
            emails_done += cur.rowcount
        conn.commit()
        groups_done += len(batch)
        set_job(job_key, done=groups_done, message=f"{emails_done:,}/{total_emails:,} emails sorted" + (f", {failed} groups failed" if failed else ""))
    conn.close()
    set_job(job_key, message=f"{emails_done:,}/{total_emails:,} emails sorted" + (f", {failed} groups failed" if failed else ""))

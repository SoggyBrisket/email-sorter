"""Runs background jobs, one per profile at a time (different profiles run side by side), and records their state in the database.

Job keys look like "proton:import", "gmail:rules", "proton:ai", "all:report".
"quick" imports, applies the rules and writes the reports in one go (no AI, no network).
"""
import threading
import traceback

from common import connect, get_job, kind_of, profile_ids, set_job

_lock = threading.Lock()
_current = {}   # profile id -> job key

STEPS = ("import", "rules", "ai", "report", "quick")


def _steps(account, step):
    import ai_classify, parse_folder, parse_gmail, parse_proton, report, sorting
    importer = {"proton": parse_proton, "gmail": parse_gmail}.get(kind_of(account), parse_folder)
    def imp(key): importer.run(key, account)
    def rules(key):
        sorting.apply_rules([account], key)
        import aliases
        aliases.compute(account, key)
        import services
        services.compute(account)
    def ai(key): ai_classify.run(account, key)
    def rep(key): report.run([account], key)
    return {"import": imp, "rules": rules, "ai": ai, "report": rep}[step]


def _run(key, account, step):
    try:
        if step == "quick":
            for i, s in enumerate(("import", "rules", "report"), 1):
                sub = f"{account}:{s}"
                set_job(key, message=f"Step {i} of 3: {s}")
                set_job(sub, status="running", done=0, total=0, message="Starting")
                _steps(account, s)(sub)
                state = get_job(sub)
                set_job(sub, status="stopped" if state and state["status"] == "stopping" else "finished")
                if state and state["status"] == "stopping":
                    set_job(key, status="stopped", message=f"Stopped during {s}")
                    return
            set_job(key, status="finished", message="Imported, sorted and reports written.")
        else:
            _steps(account, step)(key)
            state = get_job(key)
            stopped = state and state["status"] == "stopping"
            set_job(key, status="stopped" if stopped else "finished")
            if step in ("import", "ai") and not stopped:
                # keep the markdown files in step with the data
                import report
                report.run([account])
    except Exception as exc:
        traceback.print_exc()
        set_job(key, status="error", message=f"{type(exc).__name__}: {exc}"[:400])
    finally:
        with _lock:
            _current.pop(account, None)


def start(account, step):
    if account not in profile_ids() or step not in STEPS:
        raise ValueError("unknown job")
    key = f"{account}:{step}"
    with _lock:
        if account in _current:
            raise RuntimeError(f"{_current[account]} is already running for this profile. Wait for it or stop it first.")
        _current[account] = key
    set_job(key, status="running", total=0, done=0, message="Starting")
    t = threading.Thread(target=_run, args=(key, account, step), daemon=True)
    t.start()
    return key


def stop(account=None):
    """Ask running jobs to stop (all of them, or one profile's). Returns the keys asked."""
    keys = [k for a, k in list(_current.items()) if account in (None, a)]
    for key in keys:
        set_job(key, status="stopping", message="Stopping after the current batch")
        # a quick job is made of sub-jobs: signal the running one too
        for s in ("import", "rules", "report"):
            sub = f"{key.split(':')[0]}:{s}"
            j = get_job(sub)
            if key.endswith(":quick") and j and j["status"] == "running":
                set_job(sub, status="stopping")
    return ", ".join(keys) or None


def running():
    """A running job key, or None. (With several, the first.)"""
    return next(iter(_current.values()), None)


def running_all():
    return list(_current.values())

"""App state in SQLite (app/app.db): approvals (with a hash of the approved file), jobs, audit log.

The pipeline's own files (work/*.json, output/) stay the source of truth. This database only remembers what the
app needs on top: who approved which exact version of a file, which jobs ran, and what was changed when.
"""
import datetime
import hashlib
import json
import sqlite3
import threading
from pathlib import Path

DB = Path(__file__).resolve().parent.parent / "app.db"
_lock = threading.Lock()


def now():
    """Current local time as text, e.g. '2026-12-04T18:30:00'."""
    return datetime.datetime.now().isoformat(timespec="seconds")


def _conn():
    """Open a connection to app/app.db (rows behave like dicts)."""
    c = sqlite3.connect(DB, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


def init():
    """Create the database tables if they don't exist yet."""
    with _lock, _conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS approvals (
            project TEXT, item TEXT, file_hash TEXT, approved_at TEXT, note TEXT,
            PRIMARY KEY (project, item));
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, project TEXT, action TEXT, status TEXT, progress REAL,
            started_at TEXT, ended_at TEXT, log TEXT);
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT, at TEXT, type TEXT, detail TEXT);
        """)
        # jobs that were running when the server stopped can't still be running
        c.execute("UPDATE jobs SET status='failed', ended_at=? WHERE status IN ('queued','running')", (now(),))


def file_hash(path):
    """Short sha256 of a file's contents (None if missing). A changed file = a different hash."""
    p = Path(path)
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16] if p.exists() else None


# ---------------------------------------------------------------- approvals

def approve(project, item, path, note=""):
    """Approve a file: store its current hash, so any later edit makes the approval invalid."""
    h = file_hash(path)
    if h is None:
        raise ValueError(f"nothing to approve: {Path(path).name} does not exist")
    with _lock, _conn() as c:
        c.execute("INSERT OR REPLACE INTO approvals VALUES (?,?,?,?,?)", (project, item, h, now(), note))
    log_event(project, "approve", {"item": item, "hash": h, "note": note})
    return h


def unapprove(project, item, reason="undo"):
    """Remove an approval (or a flag) and log why."""
    with _lock, _conn() as c:
        n = c.execute("DELETE FROM approvals WHERE project=? AND item=?", (project, item)).rowcount
    if n:
        log_event(project, "unapprove", {"item": item, "reason": reason})


def approval(project, item, path):
    """{'approved_at', 'valid'} — valid only if the file still has the exact hash that was approved."""
    with _lock, _conn() as c:
        r = c.execute("SELECT * FROM approvals WHERE project=? AND item=?", (project, item)).fetchone()
    if not r:
        return None
    return {"approved_at": r["approved_at"], "note": r["note"], "valid": r["file_hash"] == file_hash(path)}


# ---------------------------------------------------------------- flags (no file behind them, e.g. "uploaded")

def set_flag(project, item, note=""):
    """A yes/no state the user confirmed (e.g. 'uploaded'). Kept in the approvals table with hash 'flag', so it
    survives cleanup (work/ is gone afterwards)."""
    with _lock, _conn() as c:
        c.execute("INSERT OR REPLACE INTO approvals VALUES (?,?,?,?,?)", (project, item, "flag", now(), note))
    log_event(project, "flag", {"item": item, "note": note})


def clear_flag(project, item):
    """Remove a yes/no flag such as 'uploaded'."""
    unapprove(project, item, "flag cleared")


def flag(project, item):
    """Read a yes/no flag: {at, note} if set, else None."""
    with _lock, _conn() as c:
        r = c.execute("SELECT approved_at, note FROM approvals WHERE project=? AND item=? AND file_hash='flag'",
                      (project, item)).fetchone()
    return {"at": r["approved_at"], "note": r["note"]} if r else None


# ---------------------------------------------------------------- jobs

def save_job(j):
    """Save a job's status, progress and log (last 20,000 chars) to the database."""
    with _lock, _conn() as c:
        c.execute("INSERT OR REPLACE INTO jobs VALUES (?,?,?,?,?,?,?,?)",
                  (j["id"], j["project"], j["action"], j["status"], j.get("progress"), j.get("started_at"),
                   j.get("ended_at"), j.get("log", "")[-20000:]))


def recent_jobs(limit=30):
    """Latest jobs from the database, newest first."""
    with _lock, _conn() as c:
        rows = c.execute("SELECT * FROM jobs ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- audit log

def log_event(project, type_, detail):
    """Add an entry to the audit log (who did what, when)."""
    with _lock, _conn() as c:
        c.execute("INSERT INTO events (project, at, type, detail) VALUES (?,?,?,?)",
                  (project, now(), type_, json.dumps(detail, ensure_ascii=False)))


def events(project, limit=50):
    """Latest audit-log entries for a part."""
    with _lock, _conn() as c:
        rows = c.execute("SELECT at, type, detail FROM events WHERE project=? ORDER BY id DESC LIMIT ?",
                         (project, limit)).fetchall()
    return [{"at": r["at"], "type": r["type"], "detail": json.loads(r["detail"])} for r in rows]

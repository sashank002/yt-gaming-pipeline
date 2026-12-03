"""Job queue: runs ./vp steps one at a time (they all need the GPU/disk), parses progress, enforces the approval gate.

Guards live HERE (server side), not only as greyed-out buttons:
  final_hi  (paid Gemini voice)  -> refused unless the script approval matches the current voiceover_hi.json
  finish_hi (final 4K render)    -> refused unless cut list + script are approved AND the Hindi voice was built with Gemini
"""
import os
import queue
import re
import subprocess
import threading
import time
import uuid

from . import projects, store

ROOT = projects.ROOT
ACTIONS = {
    "draft_hi": (["voiceover", "{p}", "--lang", "hi"], "Build free draft voice (Hindi)"),
    "draft_en": (["voiceover", "{p}", "--lang", "en"], "Build English voice (free)"),
    "final_hi": (["voiceover", "{p}", "--lang", "hi", "--final"], "Build final Gemini voice (Hindi, paid)"),
    "finish_hi": (["finish", "{p}", "--lang", "hi"], "Render final 4K Hindi video"),
    "finish_en": (["finish", "{p}", "--lang", "en"], "Render English audio track"),
}
JOBS = {}            # id -> job dict (live); finished jobs are also saved in SQLite
_q = queue.Queue()
_proc = {}           # id -> Popen (for cancel)
_version = [0]       # bumped on every change, the SSE stream sends when it changes


def _bump():
    _version[0] += 1


def guard(name, action):
    w = projects.long_dir(name) / "work"
    script = store.approval(name, "script", w / "voiceover_hi.json")
    cut = store.approval(name, "cutlist", w / "cutlist.json")
    if action == "final_hi":
        if not script:
            raise PermissionError("The Gemini voice is locked until you approve the script.")
        if not script["valid"]:
            raise PermissionError("The script changed after it was approved. Review and approve it again.")
    if action == "finish_hi":
        if not (cut and cut["valid"]):
            raise PermissionError("Approve the cut list before the final render.")
        if not (script and script["valid"]):
            raise PermissionError("Approve the script before the final render.")
        eng = w / "vo_hi" / "engine.txt"
        if not (eng.exists() and eng.read_text().strip() == "gemini"):
            raise PermissionError("Build the final Gemini voice first (the current Hindi voice is the free draft).")
    if action == "finish_en" and not (script and script["valid"]):
        raise PermissionError("Approve the script before rendering the English track.")


def submit(name, action):
    if action not in ACTIONS:
        raise ValueError("unknown action")
    projects.long_dir(name)
    if any(j["project"] == name and j["status"] in ("queued", "running") for j in JOBS.values()):
        raise ValueError("a job for this part is already queued or running")
    guard(name, action)
    jid = uuid.uuid4().hex[:8]
    JOBS[jid] = {"id": jid, "project": name, "action": action, "label": ACTIONS[action][1], "status": "queued",
                 "progress": None, "started_at": store.now(), "ended_at": None, "log": "", "step": "waiting"}
    store.save_job(JOBS[jid])
    store.log_event(name, "job_queued", {"action": action})
    _q.put(jid)
    _bump()
    return jid


def cancel(jid):
    j = JOBS.get(jid)
    if not j:
        raise ValueError("unknown job")
    if j["status"] == "queued":
        j["status"] = "cancelled"
    elif j["status"] == "running" and jid in _proc:
        _proc[jid].terminate()
        j["status"] = "cancelled"
    _bump()


TIME_RE = re.compile(r"time=(\d+):(\d+):([\d.]+)")
PROG_RE = re.compile(r"PROGRESS line (\d+)/(\d+)")


def _run(jid):
    j = JOBS[jid]
    if j["status"] == "cancelled":
        return
    name, action = j["project"], j["action"]
    try:
        guard(name, action)          # re-check: the script may have changed while the job was queued
    except PermissionError as e:
        j.update(status="failed", log=str(e), ended_at=store.now())
        store.save_job(j)
        _bump()
        return
    j.update(status="running", step="starting", started_at=store.now())
    _bump()
    duration = (projects.detail(name) or {}).get("duration") or 0
    args = [a.replace("{p}", str(projects.long_dir(name).relative_to(ROOT))) for a in ACTIONS[action][0]]
    p = subprocess.Popen([str(ROOT / "vp"), *args], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, bufsize=1, env={**os.environ, "HF_HUB_OFFLINE": "1"})
    _proc[jid] = p
    last = 0.0
    for line in iter(p.stdout.readline, ""):  # read the subprocess output line by line as it arrives
        m = PROG_RE.search(line)
        if m:
            j["progress"] = int(m[1]) / int(m[2])
            j["step"] = f"line {m[1]} of {m[2]}"
        m = TIME_RE.search(line)
        if m and duration:
            j["progress"] = min(1.0, (int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])) / duration)
            j["step"] = "rendering"
        if "frame=" not in line and "PROGRESS" not in line:
            j["log"] = (j["log"] + line)[-20000:]
        if time.time() - last > 0.5:  # notify the SSE stream at most twice a second
            last = time.time()
            _bump()
    code = p.wait()
    _proc.pop(jid, None)
    if j["status"] != "cancelled":
        j["status"] = "done" if code == 0 else "failed"
        if code == 0:
            j["progress"] = 1.0
            if action in ("draft_hi", "final_hi"):
                (projects.long_dir(name) / "work" / "vo_hi" / "engine.txt").write_text(
                    "gemini" if action == "final_hi" else "draft")
    j["ended_at"] = store.now()
    store.save_job(j)
    store.log_event(name, "job_" + j["status"], {"action": action})
    _bump()


def _worker():
    while True:
        jid = _q.get()
        try:
            _run(jid)
        except Exception as e:  # never let the worker die
            JOBS[jid].update(status="failed", log=JOBS[jid]["log"] + f"\n[studio] {e}", ended_at=store.now())
            store.save_job(JOBS[jid])
            _bump()


def start():
    threading.Thread(target=_worker, daemon=True).start()


def snapshot():
    live = sorted(JOBS.values(), key=lambda j: j["started_at"], reverse=True)
    return [{k: v for k, v in j.items() if k != "log"} | {"log_tail": j["log"][-1500:]} for j in live[:20]]

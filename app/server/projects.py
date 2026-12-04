"""Project data for the app: list with stages, full detail for the commentary editor, safe script saving."""
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "shared" / "scripts"))

from common import Project, cfg  # noqa: E402

from . import store  # noqa: E402

LONG = ROOT / "1-long-form" / "projects"
SHORTS = ROOT / "2-shorts" / "jobs"
MOODS = ["warm", "funny", "excited", "action", "tense", "serious", "emotional", "mystery", "scary", "calm", "curious",
         "victory", "sarcastic"]
CHARS_PER_SEC = 14.0       # rough speaking rate of the Hindi voice (Roman caption chars per second), for instant checks
EVENT_DELAY = lambda: cfg()["voice"].get("max_event_delay", 3.0)  # noqa: E731


def jload(path, default=None):
    """Read a JSON file; return default if it's missing or broken."""
    try:
        return json.loads(Path(path).read_text())
    except Exception:
        return default


def secs(t):
    """Time text like '12:34.5' (or a number) -> seconds."""
    if t is None:
        return None
    if isinstance(t, (int, float)):
        return float(t)
    v = 0.0
    for x in str(t).split(":"):
        v = v * 60 + float(x)
    return v


def long_dir(name):
    """Folder of a long-form part; refuses names outside 1-long-form/projects (path-traversal guard)."""
    d = (LONG / name).resolve()
    if LONG.resolve() not in d.parents or not d.is_dir():  # path-traversal guard: must stay inside 1-long-form/projects
        raise ValueError(f"unknown project: {name}")
    return d


# ---------------------------------------------------------------- list + stage

def stage_of(name):
    """Where a part is in the workflow: new, cut list, script draft, rendered, uploaded, cleaned..."""
    d = long_dir(name)
    w, o = d / "work", d / "output"
    outs = [f.name for f in o.glob("*.mp4")] if o.exists() else []
    if not w.exists():
        return "cleaned" if outs else "new"
    if any("_final_hi" in f for f in outs):
        return "uploaded" if store.flag(name, "uploaded") else "rendered"
    sa = store.approval(name, "script", w / "voiceover_hi.json")
    if sa and sa["valid"]:
        return "voiced" if (w / "vo_hi" / "narration.wav").exists() and _final_built(w) else "approved"
    if (w / "voiceover_hi.json").exists():
        return "script draft"
    if (w / "cutlist.json").exists():
        return "cut list"
    if (w / "proxy.mp4").exists():
        return "prepped"
    return "new"


def _final_built(w):
    """The Hindi narration was last built with Gemini (not the free draft voice)."""
    f = w / "vo_hi" / "engine.txt"   # written by the app's job runner after each Hindi voice build
    return f.exists() and f.read_text().strip() == "gemini"


def waiting_for(name, stage):
    """What the user needs to do next for a stage (None if nothing)."""
    return {"script draft": "Review and approve the commentary script",
            "cut list": "Review the cut list",
            "rendered": "Upload to YouTube, then confirm the upload",
            "uploaded": "Clean up (files to the Trash)"}.get(stage)


def list_projects():
    """All long-form parts with their stage, for the sidebar."""
    out = []
    for game in sorted(p for p in LONG.iterdir() if p.is_dir()):
        nums = sorted((p for p in game.iterdir() if p.is_dir()), key=lambda p: (not p.name.isdigit(), p.name.zfill(4)))
        for v in nums:
            name = f"{game.name}/{v.name}"
            st = stage_of(name)
            out.append({"name": name, "game": game.name, "number": v.name, "kind": "long", "stage": st,
                        "waiting": waiting_for(name, st), "shorts": (SHORTS / name).is_dir()})
    return out


# ---------------------------------------------------------------- report + checks

REPORT_RE = re.compile(r"#(\d+) (\d+):([\d.]+)–(\d+):([\d.]+) \(([\d.]+)s, x([\d.]+)\)(.*)")


def read_report(path):
    """Parse work/vo*/report.txt -> exact start/end and notes per line number."""
    out = {}
    if Path(path).exists():
        for line in Path(path).read_text().splitlines():
            m = REPORT_RE.match(line)
            if m:
                out[int(m[1])] = {"start": int(m[2]) * 60 + float(m[3]), "end": int(m[4]) * 60 + float(m[5]),
                                  "speed": float(m[7]), "note": m[8].strip()}
    return out


def report_flags(note):
    """Turn a report note (LATE, MOVED, OVERFLOWS...) into warnings for the editor."""
    flags = []
    if "LATE" in note:
        flags.append(("error", "LATE", re.search(r"LATE \+[\d.]+s", note)[0] + " after its event"))
    if "MOVED" in note:
        flags.append(("error", "MOVED", re.search(r"MOVED \+[\d.]+s", note)[0] + " to avoid game dialogue: check the picture"))
    if "OVERFLOWS" in note:
        flags.append(("error", "OVERFLOWS", re.search(r"OVERFLOWS slot by [\d.]+s", note)[0] + ": shorten the line"))
    if "RUNS PAST" in note:
        flags.append(("error", "RUNS_PAST", "runs past the end of the video"))
    if "pushed" in note:
        flags.append(("warn", "PUSHED", re.search(r"pushed \+[\d.]+s", note)[0] + " because the previous line ran long"))
    return flags


def dialogue(name):
    """In-game dialogue stretches on the assembled timeline ([] if not available)."""
    try:
        from render import dialogue_intervals
        return [list(x) for x in dialogue_intervals(Project(str(long_dir(name))))]
    except Exception:
        return []


def check_lines(lines, dlg, duration, kind="long"):
    """Instant checks on the script as written (no TTS needed). Exact checks come from the draft report."""
    out = []
    for i, ln in enumerate(lines):
        w = []
        at, until = secs(ln.get("at")), secs(ln.get("until"))
        est = max(0.8, len(ln.get("caption_hi") or ln.get("text_en") or "") / CHARS_PER_SEC)  # rough spoken length from text length (no TTS yet)
        end = at + est
        if not ln.get("mood"):
            w.append(("error", "NO_MOOD", "every line needs a mood"))
        elif ln["mood"] not in MOODS:
            w.append(("warn", "MOOD", f"unknown mood '{ln['mood']}'"))
        if i == 0 and kind == "long":
            cap = (ln.get("caption_hi") or "").lower()
            if "swagat" not in cap:
                w.append(("error", "WELCOME", "line 1 must be the welcome line (\"GTA 6 ke Part n mein aapka swagat hai\")"))
            if "pichhle" not in cap and "pichle" not in cap:
                w.append(("warn", "RECAP", "line 1 should recap the previous part (past only)"))
        if kind == "shorts" and (ln.get("text_en") or "").strip().lower().startswith("lucia"):
            w.append(("error", "LUCIA_START", "don't start a Shorts line with \"Lucia\" (heard as \"Usha\")"))
        if ln.get("event_end") is not None and at - secs(ln["event_end"]) > EVENT_DELAY():
            w.append(("error", "LATE", f"starts {at - secs(ln['event_end']):.1f}s after its event: move it right after"))
        if not ln.get("over_dialogue"):
            hit = next((d for d in dlg if d[0] < end and d[1] > at), None)  # first game-speech interval overlapping the estimated span
            if hit:
                w.append(("warn", "DIALOGUE", f"likely overlaps game dialogue at {fmt(hit[0])} (mark over-dialogue or move)"))
        if until is not None and end > until + 0.3:
            w.append(("warn", "LONG", f"probably longer than its slot (~{est:.1f}s for {until - at:.1f}s)"))
        if i + 1 < len(lines) and secs(lines[i + 1]["at"]) < end:
            w.append(("warn", "CROWDED", "next line starts before this one is likely finished"))
        if duration and end > duration:
            w.append(("error", "RUNS_PAST", "runs past the end of the video"))
        out.append(w)
    return out


def fmt(t):
    """Seconds -> 'm:ss.s'."""
    return f"{int(t // 60)}:{t % 60:04.1f}"


# ---------------------------------------------------------------- detail

def duration_of(w):
    """Assembled length (sum of kept pieces) once cut, else the joined source length."""
    cutmap = jload(w / "cutmap.json", [])
    if cutmap:
        return sum(c["src_end"] - c["src_start"] for c in cutmap)
    return (jload(w / "media.json", {}) or {}).get("duration")


def duration(name):
    """Video length for a part (assembled if cut, else source)."""
    return duration_of(long_dir(name) / "work")


def detail(name):
    """Everything the Commentary editor needs: lines with timings and warnings, approvals, voices, recordings, dialogue."""
    d = long_dir(name)
    w = d / "work"
    hi, en = jload(w / "voiceover_hi.json", {"lines": []}), jload(w / "voiceover.json", {"lines": []})
    rep_hi, rep_en = read_report(w / "vo_hi" / "report.txt"), read_report(w / "vo" / "report.txt")
    stale = {}
    for lang, script, vo in (("hi", "voiceover_hi.json", "vo_hi"), ("en", "voiceover.json", "vo")):
        s, r = w / script, w / vo / "report.txt"
        stale[lang] = s.exists() and (not r.exists() or r.stat().st_mtime < s.stat().st_mtime)  # script edited after the last voice build -> report no longer matches
    mv = w / "myvoice"
    lines = []
    for n, h in enumerate(hi.get("lines", []), 1):
        e = en["lines"][n - 1] if n - 1 < len(en.get("lines", [])) else {}
        rec = next((x.name for x in sorted(mv.glob(f"line_{n:02d}.*")) if x.suffix.lower() != ".md"), None) \
            if mv.is_dir() else None
        lines.append({"n": n, "at": secs(h["at"]), "until": secs(h.get("until")), "mood": h.get("mood"),
                      "over_dialogue": bool(h.get("over_dialogue")), "event_end": secs(h.get("event_end")),
                      "tts_hi": h.get("tts", ""), "caption_hi": h.get("caption", ""),
                      "text_en": e.get("tts") or e.get("caption") or "", "recording": rec,
                      "placed_hi": rep_hi.get(n), "placed_en": rep_en.get(n)})
    duration = duration_of(w)
    dlg = dialogue(name)
    instant = check_lines(lines, dlg, duration)
    estimated = {"DIALOGUE", "LONG", "CROWDED", "RUNS_PAST"}   # rough guesses, replaced by the exact draft report
    for ln, inst in zip(lines, instant):
        warn = list(inst)
        if not stale["hi"] and ln["placed_hi"]:
            warn = [x for x in warn if x[1] not in estimated] + report_flags(ln["placed_hi"]["note"])
            ln["timing"] = "exact"
        else:
            ln["timing"] = "estimate"
        ln["warnings"] = [{"level": a, "code": b, "text": c} for a, b, c in warn]
    chapters = []
    ch = d / "output" / "chapters.txt"
    if ch.exists():
        for row in ch.read_text().splitlines():
            if row.strip():
                t, _, title = row.partition(" ")
                chapters.append({"at": secs(t), "title": title})
    return {
        "name": name, "stage": stage_of(name), "duration": duration, "chapters": chapters,
        "has_proxy": (w / "proxy.mp4").exists(),
        "narration": {"hi": (w / "vo_hi" / "narration.wav").exists(), "en": (w / "vo" / "narration.wav").exists()},
        "stale": stale, "voice_hi": hi.get("voice", "hindi"), "lines": lines, "dialogue": dlg,
        "density": round(len(lines) / (duration / 60), 2) if duration else None,
        "approvals": {"cutlist": store.approval(name, "cutlist", w / "cutlist.json"),
                      "script": store.approval(name, "script", w / "voiceover_hi.json")},
        "takes": jload(mv / "takes.json", []), "voice_settings": jload(mv / "settings.json", {"ai_lines": True}),
        "outputs": [{"name": f.name, "size": f.stat().st_size} for f in sorted((d / "output").iterdir())
                    if f.is_file() and f.name != ".DS_Store"] if (d / "output").exists() else [],
        "gemini_today": _gemini_today(), "events": store.events(name, 20),
    }


def _gemini_today():
    """Gemini TTS calls made today and the daily limit."""
    import datetime
    u = jload(ROOT / "shared" / "brand" / ".gemini_usage.json", {}) or {}
    return {"calls": u.get(datetime.date.today().isoformat(), 0),
            "limit": cfg()["voice"].get("gemini", {}).get("daily_limit")}


# ---------------------------------------------------------------- save script

def save_script(name, lines):
    """Write voiceover_hi.json + voiceover.json from the editor. Keeps unknown keys of existing lines, renames the
    user's own recordings when lines move or are deleted (removed ones go to myvoice/removed/, never deleted),
    and clears the script approval (the edited script must be reviewed again)."""
    d = long_dir(name)
    w = d / "work"
    old_hi = jload(w / "voiceover_hi.json", {"voice": "hindi", "lines": []})
    old_en = jload(w / "voiceover.json", {"voice": "channel", "lines": []})
    for ln in lines:
        if ln.get("mood") and ln["mood"] not in MOODS:
            raise ValueError(f"unknown mood {ln['mood']}")
        if secs(ln.get("at")) is None:
            raise ValueError("every line needs a time")
    lines = sorted(lines, key=lambda x: secs(x["at"]))
    hi_out, en_out = [], []
    for ln in lines:
        o = ln.get("orig_n")
        base_hi = dict(old_hi["lines"][o - 1]) if o and o - 1 < len(old_hi["lines"]) else {}  # start from the old line so unknown keys survive the edit
        base_en = dict(old_en["lines"][o - 1]) if o and o - 1 < len(old_en["lines"]) else {}
        common = {"at": round(secs(ln["at"]), 2), "mood": ln.get("mood") or "calm"}
        if ln.get("until") not in (None, ""):
            common["until"] = round(secs(ln["until"]), 2)
        else:
            base_hi.pop("until", None), base_en.pop("until", None)
        for b in (base_hi, base_en):
            b.update(common)
            for k in ("over_dialogue", "event_end"):
                b.pop(k, None)
            if ln.get("over_dialogue"):
                b["over_dialogue"] = True
            if ln.get("event_end") not in (None, ""):
                b["event_end"] = round(secs(ln["event_end"]), 2)
        base_hi["tts"], base_hi["caption"] = ln.get("tts_hi", ""), ln.get("caption_hi", "")
        base_en["tts"] = base_en["caption"] = ln.get("text_en", "")
        hi_out.append(base_hi)
        en_out.append(base_en)
    _move_recordings(w / "myvoice", [ln.get("orig_n") for ln in lines], len(old_hi["lines"]))
    (w / "voiceover_hi.json").write_text(json.dumps({**old_hi, "lines": hi_out}, ensure_ascii=False, indent=1))
    (w / "voiceover.json").write_text(json.dumps({**old_en, "lines": en_out}, ensure_ascii=False, indent=1))
    _write_script_md(w, hi_out)
    store.unapprove(name, "script", "script edited")
    store.log_event(name, "edit_script", {"lines": len(hi_out)})


def _move_recordings(mv, orig_order, old_count):
    """After lines are added/removed/reordered, rename myvoice/line_NN files so each recording stays with its line."""
    if not mv.is_dir():
        return
    files = {n: [f for f in mv.glob(f"line_{n:02d}.*") if f.suffix.lower() != ".md"] for n in range(1, old_count + 1)}
    if not any(files.values()):
        return
    tmp = mv / "_moving"
    tmp.mkdir(exist_ok=True)
    for n, fs in files.items():
        for f in fs:
            f.rename(tmp / f.name)  # phase 1: park every recording so renames can't collide
    keep = set()
    for new_n, o in enumerate(orig_order, 1):
        for f in (tmp.glob(f"line_{o:02d}.*") if o else []):
            f.rename(mv / f"line_{new_n:02d}{f.suffix}")  # phase 2: give it the line's new number
            keep.add(o)
    rest = list(tmp.iterdir())
    if rest:
        (mv / "removed").mkdir(exist_ok=True)
        for f in rest:
            f.rename(mv / "removed" / f"{store.now().replace(':', '')}_{f.name}")
    tmp.rmdir()


def _write_script_md(w, hi_lines):
    """Write work/voiceover_script.md: the readable commentary table."""
    rows = "\n".join(f"| {i} | {fmt(secs(l['at']))} | {l.get('mood', '')} | {l.get('caption', '')}"
                     f"{' *(over dialogue)*' if l.get('over_dialogue') else ''} |" for i, l in enumerate(hi_lines, 1))
    (w / "voiceover_script.md").write_text("# Commentary\n\n| # | At | Mood | Hinglish |\n|---|---|---|---|\n" + rows)


def resolve_media(name, rel):
    """Path of a file inside the part folder; refuses anything outside it."""
    base = long_dir(name)
    f = (base / rel).resolve()
    if base.resolve() not in f.parents or not f.is_file():
        raise ValueError("bad path")
    return f


def frames(name, start, end, every=1.5):
    """Frame strip from the proxy (cached JPEGs), for the strict sync check."""
    import subprocess
    from concurrent.futures import ThreadPoolExecutor
    d = long_dir(name)
    proxy = d / "work" / "proxy.mp4"
    if not proxy.exists():
        raise ValueError("no proxy yet (run prep)")
    cache = d / "work" / "ui_frames"
    cache.mkdir(parents=True, exist_ok=True)
    times, t = [], max(0.0, start)
    while t <= end + 1e-6 and len(times) < 40:  # cap the strip at 40 frames
        times.append(round(t, 1))
        t += every

    def grab(tt):
        """Save (or reuse) one small proxy frame at time t."""
        f = cache / f"{tt:.1f}.jpg"
        if not f.exists():
            subprocess.run([cfg()["ffmpeg"], "-nostdin", "-loglevel", "error", "-y", "-ss", f"{tt:.2f}", "-i", str(proxy),
                            "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "5", str(f)], check=False)
        return {"t": tt, "file": f"work/ui_frames/{f.name}"}

    with ThreadPoolExecutor(6) as ex:
        return list(ex.map(grab, times))

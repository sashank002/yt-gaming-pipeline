"""Phase 2 screens: dashboard, new part, cut list, render + export check, thumbnails, metadata/upload, cleanup.

The pipeline (./vp) does the work; this module only reads its files, makes small safe edits (cut list stretches),
and starts jobs. Rules enforced here and in jobs.guard:
  - recordings are HARD-LINKED into raw/ (never copied or moved); folder names are series numbers only
  - cut-list stretches shorter than studio.min_cut (30 s) only get cut after the user confirms an override
  - "uploaded" is a flag the user sets; cleanup needs it plus the typed part name; the final video is never trashed
"""
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import jobs, projects, store
from .projects import LONG, ROOT, SHORTS, cfg, jload, secs

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm"}
_du_cache = {}


# ---------------------------------------------------------------- helpers

def _du(path):
    """Size on disk in bytes (du counts hard links once per call). Cached for 2 minutes."""
    key = str(path)
    hit = _du_cache.get(key)
    if hit and time.time() - hit[0] < 120:
        return hit[1]
    try:
        out = subprocess.run(["du", "-sk", str(path)], capture_output=True, text=True, timeout=60).stdout
        n = int(out.split()[0]) * 1024
    except Exception:
        n = None
    _du_cache[key] = (time.time(), n)
    return n


def recording_dirs():
    """Where the user drops recordings: config studio.recordings (default ~/temp gta 6) + each game folder."""
    dirs = [Path(os.path.expanduser(d)) for d in (cfg().get("studio", {}) or {}).get("recordings", ["~/temp gta 6"])]
    dirs += [g for g in LONG.iterdir() if g.is_dir()]
    return [d for d in dirs if d.is_dir()]


def _raw_inodes():
    """inode -> part name, for every file already linked into some part's raw/."""
    out = {}
    for game in (g for g in LONG.iterdir() if g.is_dir()):
        for part in (p for p in game.iterdir() if p.is_dir()):
            raw = part / "raw"
            if raw.is_dir():
                for f in raw.iterdir():
                    if f.is_file():
                        out[f.stat().st_ino] = f"{game.name}/{part.name}"
    return out


def next_number(game):
    """Next number in the SERIES = highest numbered folder + 1 (deleted early parts don't free their numbers)."""
    g = LONG / game
    nums = [int(p.name) for p in g.iterdir() if p.is_dir() and p.name.isdigit()] if g.is_dir() else []
    return max(nums, default=0) + 1


def _w(name):
    """The part's work/ folder."""
    return projects.long_dir(name) / "work"


# ---------------------------------------------------------------- dashboard

def dashboard():
    """Data for the Dashboard: parts, Shorts jobs, disk space, Trash size, Gemini usage, waiting list."""
    parts = projects.list_projects()
    for p in parts:
        p["size"] = _du(LONG / p["name"])
        p["uploaded"] = store.flag(p["name"], "uploaded")
    shorts = []
    if SHORTS.is_dir():
        for game in (g for g in SHORTS.iterdir() if g.is_dir()):
            for job in sorted((j for j in game.iterdir() if j.is_dir()), key=lambda j: j.name.zfill(4)):
                outs = sorted((job / "output").glob("short_*.mp4")) if (job / "output").is_dir() else []
                shorts.append({"name": f"{game.name}/{job.name}", "rendered": len(outs),
                               "has_work": (job / "work").is_dir(), "size": _du(job)})
    du = shutil.disk_usage(ROOT)
    trash = Path.home() / ".Trash"
    return {"parts": parts, "shorts": shorts,
            "disk": {"free": du.free, "total": du.total, "trash": _du(trash) if trash.exists() else None},
            "gemini_today": projects._gemini_today(),
            "waiting": [{"name": p["name"], "number": p["number"], "text": p["waiting"]} for p in parts if p["waiting"]]}


# ---------------------------------------------------------------- new part

def recordings():
    """Recordings available for a new part, which part already uses each, and the next number per game."""
    linked = _raw_inodes()
    files = []
    for d in recording_dirs():
        for f in sorted(d.iterdir()):
            if f.is_file() and f.suffix.lower() in VIDEO_EXT and not f.name.startswith("."):
                st = f.stat()
                files.append({"path": str(f), "name": f.name, "folder": str(d).replace(str(Path.home()), "~"),
                              "size": st.st_size, "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
                              "linked_to": linked.get(st.st_ino)})
    games = sorted(g.name for g in LONG.iterdir() if g.is_dir())
    return {"files": files, "games": games, "next": {g: next_number(g) for g in games}}


def new_part(game, number, path, nudity=False):
    """Create the next part: check the rules, hard-link the recording into raw/, queue prep (and nudity if asked)."""
    if not re.fullmatch(r"\d{1,4}", str(number)):
        raise ValueError("the folder name must be the series number (e.g. 14), never a description")
    if not re.fullmatch(r"[\w .-]{1,40}", game) or game.startswith("."):
        raise ValueError("bad game name")
    src = Path(path).resolve()
    if not any(d.resolve() in src.parents for d in recording_dirs()) or not src.is_file() \
            or src.suffix.lower() not in VIDEO_EXT:
        raise ValueError("pick a recording from the recordings list")
    if src.stat().st_ino in _raw_inodes():
        raise ValueError(f"this recording is already in {_raw_inodes()[src.stat().st_ino]}")
    part = LONG / game / str(int(number))
    if part.exists():
        raise ValueError(f"{game}/{int(number)} already exists")
    if int(number) != next_number(game):
        raise ValueError(f"the next number in the series is {next_number(game)}")
    (part / "raw").mkdir(parents=True)
    try:
        os.link(src, part / "raw" / src.name)   # hard link: no copy, the original stays untouched
    except OSError as e:
        shutil.rmtree(part)
        raise ValueError(f"could not hard-link the recording (it must be on the same disk): {e}")
    name = f"{game}/{int(number)}"
    store.log_event(name, "new_part", {"recording": src.name, "nudity": bool(nudity)})
    jid = jobs.submit(name, "prep")
    if nudity:   # off by default; only when the user says the part has nudity
        jobs.JOBS[jid]["then"] = "nudity"
    return {"name": name, "job": jid}


# ---------------------------------------------------------------- cut list

def _merge(iv, gap=1.0):
    """Join time ranges that overlap or are less than gap seconds apart."""
    out = []
    for a, b in sorted(iv):
        if out and a <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def min_cut():
    """Editing preference (config studio.min_cut, default 30 s): shorter cuts need the user's explicit override."""
    return float((cfg().get("studio") or {}).get("min_cut", 30))


def cutlist_view(name):
    """Data for the Cut list tab: keeps, cuts, chapters, censors, detected static/black stretches, approval."""
    w = _w(name)
    cl = jload(w / "cutlist.json", None)
    an = jload(w / "analysis.json", {}) or {}
    media = jload(w / "media.json", {}) or {}
    keep = [{"start": secs(k["start"]), "end": secs(k["end"]), "label": k.get("label", ""),
             "chapter": k.get("chapter")} for k in (cl or {}).get("keep", [])]
    cuts = [{"start": secs(c["start"]), "end": secs(c["end"]), "reason": c.get("reason", "")}
            for c in (cl or {}).get("cuts", [])]
    # static / black stretches from prep: candidates for menu, map, phone or loading screens
    raw = [list(x) for k in ("black", "freeze", "dead") for x in an.get(k, [])]
    stretches, mc = [], min_cut()
    for a, b in _merge(raw):
        is_cut = any(c["start"] <= a + 0.5 and c["end"] >= b - 0.5 for c in cuts)
        stretches.append({"start": a, "end": b, "length": round(b - a, 1), "cuttable": b - a > mc, "cut": is_cut})
    return {"exists": cl is not None, "keep": keep, "cuts": cuts, "min_cut": mc,
            "chapters": [{"at": secs(c["at"]), "title": c["title"]} for c in (cl or {}).get("chapters", [])],
            "censor": (cl or {}).get("censor", []), "stretches": stretches,
            "source_duration": media.get("duration"), "has_proxy": (w / "proxy.mp4").exists(),
            "assembled": (w / "assembled.mkv").exists() or (w / "assembled.mov").exists(),
            "approval": store.approval(name, "cutlist", w / "cutlist.json")}


def cut_stretch(name, start, end, cut=True, override=False, reason=None):
    """Cut (or restore) any range of the source timeline. A cut shorter than studio.min_cut needs override=True
    (the user confirmed it); the reason saved with the cut says so. Editing clears the approval (hash changes)."""
    start, end = float(start), float(end)
    if end - start < 0.5:
        raise ValueError("the range must be at least 0.5 s long")
    dur = (jload(_w(name) / "media.json", {}) or {}).get("duration")
    if start < 0 or (dur and end > dur + 0.5):
        raise ValueError("the range is outside the recording")
    mc = min_cut()
    short = end - start <= mc
    if cut and short and not override:
        raise ValueError(f"this range is {end - start:.1f} s, not longer than {mc:g} s (gameplay rule): confirm to cut it anyway")
    if cut:
        note = str(reason or "").strip()[:120]
        auto = f"user override: {end - start:.1f} s, under {mc:g} s (Studio)" if short else f"stretch > {mc:g} s (Studio)"
        reason = f"{note} · {auto}" if note else auto
    f = _w(name) / "cutlist.json"
    cl = jload(f, None)
    if cl is None:
        raise ValueError("no cut list yet")
    keep = [dict(k, start=secs(k["start"]), end=secs(k["end"])) for k in cl.get("keep", [])]
    cuts = [c for c in cl.get("cuts", []) if not (abs(secs(c["start"]) - start) < 0.5 and abs(secs(c["end"]) - end) < 0.5)]
    if cut:
        if not any(k["start"] < end and k["end"] > start for k in keep):
            raise ValueError("nothing kept in that range (already cut)")
        new = []
        for k in keep:
            if k["end"] <= start or k["start"] >= end:
                new.append(k)
                continue
            if k["start"] < start:
                new.append({**k, "end": start})
            if k["end"] > end:
                rest = {kk: v for kk, v in k.items() if kk != "chapter"} if k["start"] < start else dict(k)
                new.append({**rest, "start": end})
        keep = new
        cuts.append({"start": round(start, 2), "end": round(end, 2), "reason": reason})
    else:
        keep.append({"start": start, "end": end, "label": "restored"})
        keep.sort(key=lambda k: k["start"])
        merged = []
        for k in keep:   # join touching pieces again (first piece keeps its label/chapter)
            if merged and k["start"] <= merged[-1]["end"] + 0.05:
                merged[-1]["end"] = max(merged[-1]["end"], k["end"])
                if not merged[-1].get("chapter") and k.get("chapter"):
                    merged[-1]["chapter"] = k["chapter"]
            else:
                merged.append(k)
        keep = merged
    cl["keep"] = [{**k, "start": projects.fmt(k["start"]), "end": projects.fmt(k["end"])} for k in keep]
    if cuts:
        cl["cuts"] = sorted(cuts, key=lambda c: secs(c["start"]))
    else:
        cl.pop("cuts", None)
    f.write_text(json.dumps(cl, indent=2, ensure_ascii=False))
    store.log_event(name, "cut_stretch" if cut else "restore_stretch",
                    {"start": start, "end": end, **({"override": True} if cut and short else {})})
    return cutlist_view(name)


def proxy_frames(name, times):
    """Single frames from the proxy (source timeline) for cut-list thumbnails."""
    from concurrent.futures import ThreadPoolExecutor
    w = _w(name)
    proxy = w / "proxy.mp4"
    if not proxy.exists():
        raise ValueError("no proxy yet (run prep)")
    cache = w / "ui_frames"
    cache.mkdir(exist_ok=True)

    def grab(t):
        """Save (or reuse) one small proxy frame at time t."""
        t = round(max(0.0, float(t)), 1)
        f = cache / f"{t:.1f}.jpg"
        if not f.exists():
            subprocess.run([cfg()["ffmpeg"], "-nostdin", "-loglevel", "error", "-y", "-ss", f"{t:.2f}", "-i", str(proxy),
                            "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "5", str(f)], check=False)
        return {"t": t, "file": f"work/ui_frames/{f.name}"}

    with ThreadPoolExecutor(6) as ex:
        return list(ex.map(grab, times[:60]))


# ---------------------------------------------------------------- render + export check

def export_checks(o):
    """Read output/*_export_check.txt into PASS/FAIL rows."""
    out = []
    for f in sorted(o.glob("*_export_check.txt")):
        rows = []
        for line in f.read_text().splitlines():
            m = re.match(r"(PASS|FAIL)\s+(.+?)\s{2,}(.*)", line)
            if m:
                rows.append({"ok": m[1] == "PASS", "name": m[2], "value": m[3]})
        out.append({"file": f.name, "rows": rows, "ok": bool(rows) and all(r["ok"] for r in rows)})
    return out


def render_view(name):
    """Data for the Render tab: readiness, approvals, voice engine, re-encode warnings, checks, outputs."""
    d = projects.long_dir(name)
    w, o = d / "work", d / "output"
    cl = jload(w / "cutlist.json", {}) or {}
    reencode = []
    if cl.get("censor"):
        reencode.append(f"{len(cl['censor'])} censor/blur range(s) in the cut list: the whole video is re-encoded (SDR, 100M)")
    if jload(w / "overlays.json", []):
        reencode.append("cards/overlays are set: the whole video is re-encoded (cards are off for long-form finals)")
    eng = w / "vo_hi" / "engine.txt"
    return {
        "assembled": (w / "assembled.mkv").exists() or (w / "assembled.mov").exists(),
        "narration": {"hi": (w / "vo_hi" / "narration.wav").exists(), "en": (w / "vo" / "narration.wav").exists()},
        "engine_hi": eng.read_text().strip() if eng.exists() else None,
        "approvals": {"cutlist": store.approval(name, "cutlist", w / "cutlist.json"),
                      "script": store.approval(name, "script", w / "voiceover_hi.json")},
        "reencode": reencode, "checks": export_checks(o) if o.exists() else [],
        "outputs": [{"name": f.name, "size": f.stat().st_size} for f in sorted(o.iterdir())
                    if f.is_file() and f.name != ".DS_Store"] if o.exists() else [],
        "guide": (w / "myvoice" / "GUIDE.md").read_text() if (w / "myvoice" / "GUIDE.md").exists() else None,
        "has_work": w.exists(),
    }


def record_guide(name):
    """Run ./vp record-guide and return myvoice/GUIDE.md."""
    r = subprocess.run([str(ROOT / "vp"), "record-guide", str(projects.long_dir(name).relative_to(ROOT))], cwd=ROOT,
                       capture_output=True, text=True, timeout=120)
    g = _w(name) / "myvoice" / "GUIDE.md"
    if r.returncode or not g.exists():
        raise ValueError((r.stdout + r.stderr)[-800:] or "record-guide failed")
    return {"guide": g.read_text()}


# ---------------------------------------------------------------- thumbnails

def to_source(name, t):
    """Assembled time -> source time (inverse of the cut map)."""
    cm = jload(_w(name) / "cutmap.json", [])
    for c in cm:
        length = c["src_end"] - c["src_start"]
        if c["out_start"] - 1e-6 <= t <= c["out_start"] + length + 1e-6:
            return c["src_start"] + (t - c["out_start"])
    return t


def thumbs_view(name):
    """Data for the Thumbnails tab: rendered thumbnails, grabbed stills, candidates."""
    d = projects.long_dir(name)
    o, w = d / "output", d / "work"
    rel = lambda f: str(f.relative_to(d))  # noqa: E731
    return {"thumbnails": [rel(f) for f in sorted(o.glob("thumbnail_*.jpg"))] if o.exists() else [],
            "stills": [rel(f) for f in sorted((w / "thumbsrc").glob("*.jpg"), key=lambda f: f.stat().st_mtime)]
            if (w / "thumbsrc").is_dir() else [],
            "candidates": [rel(f) for f in sorted((o / "thumbs").glob("thumb_*.jpg"))] if (o / "thumbs").is_dir() else [],
            "part": Path(name).name, "duration": projects.duration(name), "has_proxy": (w / "proxy.mp4").exists()}


def grab_still(name, t):
    """Full-resolution tone-mapped still from the raw recording at assembled time t -> work/thumbsrc/."""
    from common import sdr_only
    w = _w(name)
    media = jload(w / "media.json", {}) or {}
    st = to_source(name, float(t))
    src = next((s for s in reversed(media.get("sources", [])) if s.get("offset", 0) <= st), None)
    if not src:
        raise ValueError("no recording info (run prep)")
    local = st - src.get("offset", 0)
    out = w / "thumbsrc" / f"t_{float(t):07.1f}.jpg"
    out.parent.mkdir(exist_ok=True)
    r = subprocess.run([cfg()["ffmpeg"], "-nostdin", "-loglevel", "error", "-y", "-ss", f"{local:.3f}", "-i", src["path"],
                        "-frames:v", "1", "-vf", sdr_only(src), "-q:v", "2", str(out)], capture_output=True, text=True)
    if r.returncode or not out.exists():
        raise ValueError("could not grab the frame: " + r.stderr[-300:])
    tr = jload(w / "transcript.json", {}) or {}
    talk = next((s for s in tr.get("segments", []) if s["start"] - 0.3 <= st <= s["end"] + 0.3), None)
    return {"file": str(out.relative_to(projects.long_dir(name))),
            "warning": f"game dialogue at this moment (\"{talk['text'].strip()[:60]}\"): subtitles may be on screen"
            if talk else None}


# ---------------------------------------------------------------- metadata + upload

TITLE_RE = re.compile(r"^GTA 6 Part (\d+) \| .+ \| .+ \| Hindi")


def metadata_view(name):
    """Data for the Upload tab: metadata.md, title checks, checklists, uploaded flag."""
    d = projects.long_dir(name)
    o, w = d / "output", d / "work"
    md = (o / "metadata.md").read_text() if (o / "metadata.md").exists() else None
    titles = []
    if md:
        sec = re.search(r"## Titles.*?(?=\n## |\Z)", md, re.S)
        for t in re.findall(r"```\n(.*?)\n```", sec[0] if sec else "", re.S):
            t = t.strip()
            issues = []
            if len(t) > 100:
                issues.append(f"{len(t)} characters (YouTube max 100)")
            m = TITLE_RE.match(t)
            if not t.startswith(f"GTA 6 Part {Path(name).name} |"):
                issues.append(f'should start with "GTA 6 Part {Path(name).name} |"')
            elif not m:
                issues.append("format: GTA 6 Part <n> | <Mission Name> Mission | <hook> | Hindi")
            elif "Mission" not in t:
                issues.append("no \"Mission\" in it (fine for a part with no mission card)")
            if "#" in t:
                issues.append("no hashtags in long titles")
            titles.append({"title": t, "issues": issues})
    outs = {f.name for f in o.iterdir()} if o.exists() else set()
    auto = {
        "video": any(n.endswith("_final_hi.mp4") or re.fullmatch(r".+_\d+\.mp4", n) for n in outs),
        "english_audio": any(n.endswith("_audio_en.m4a") for n in outs),
        "thumbnail": any(n.startswith("thumbnail_") for n in outs),
        "chapters": "chapters.txt" in outs,
        "metadata": md is not None,
    }
    manual = jload(w / "upload_checklist.json", {}) if w.exists() else {}
    shorts = SHORTS / name
    return {"markdown": md, "titles": titles, "auto": auto, "manual": manual or {},
            "uploaded": store.flag(name, "uploaded"), "has_shorts": shorts.is_dir(), "stage": projects.stage_of(name)}


MANUAL_ITEMS = {"playlist", "end_screen", "related_video", "audio_track_added", "thumbnail_set", "chapters_in_desc"}


def save_checklist(name, items):
    """Save the manual upload checklist (only known items)."""
    w = _w(name)
    clean = {k: bool(v) for k, v in items.items() if k in MANUAL_ITEMS}
    (w / "upload_checklist.json").write_text(json.dumps(clean, indent=2))
    return clean


def mark_uploaded(name, undo=False):
    """Set (or undo) the 'uploaded' flag; needs a rendered Hindi video."""
    o = projects.long_dir(name) / "output"
    if undo:
        store.clear_flag(name, "uploaded")
    else:
        if not (o.exists() and any(f.name.endswith("_final_hi.mp4") for f in o.iterdir())):
            raise ValueError("there is no rendered Hindi video to upload yet")
        store.set_flag(name, "uploaded", "confirmed in Studio")
    w = projects.long_dir(name) / "work"
    if w.exists():   # mirror for the pipeline/chat side
        ap = jload(w / "approvals.json", {}) or {}
        if undo:
            ap.pop("uploaded", None)
        else:
            ap["uploaded"] = {"at": store.now(), "by": "studio"}
        (w / "approvals.json").write_text(json.dumps(ap, indent=2, ensure_ascii=False))
    return metadata_view(name)


# ---------------------------------------------------------------- cleanup

def cleanup_dry(name):
    """Run ./vp cleanup as a dry run and parse what would be kept and trashed."""
    d = projects.long_dir(name)
    r = subprocess.run([str(ROOT / "vp"), "cleanup", str(d.relative_to(ROOT))], cwd=ROOT, capture_output=True,
                       text=True, timeout=300)
    text = (r.stdout + r.stderr).strip()
    keep = re.search(r"KEEP: (.+)", text)
    items = re.findall(r"^\s+- (.+?)\s+\(([\d.]+ [MG]B)\)$", text, re.M)
    frees = re.search(r"Frees about (.+?) once", text)
    return {"ok": r.returncode == 0, "text": text, "keep": keep[1] if keep else None,
            "items": [{"path": p.replace(str(d) + "/", "").replace(str(Path.home()), "~"), "size": s} for p, s in items],
            "frees": frees[1] if frees else None, "uploaded": store.flag(name, "uploaded"),
            "stage": projects.stage_of(name)}

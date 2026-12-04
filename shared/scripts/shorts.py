"""Shorts: clips.json -> 9:16 reframe (center | blur | follow) -> narration -> captions -> export.

clips.json:
{"clips": [
  {"id": 1, "start": "12:04", "end": "12:51", "layout": "center", "offset": 0.0,
   "slug": "clutch-1v4", "hook": "1 vs 4 CLUTCH 🔥", "title": "...", "description": "...",
   "hashtags": ["#gaming"], "captions": "voiceover",            # voiceover | transcript | none
   "remove_voice": true,                                        # strip original speaker (demucs), keep game/music bed
   "voice": "channel",                                          # optional voice profile override
   "voiceover": [{"at": 0.3, "tts": "...", "caption": "..."}]}  # times relative to clip start
]}
"""
import json
import re
import subprocess
import tempfile

import numpy as np

from common import (Project, cfg, even, ffmpeg, fmt_time, log, parse_time, probe,
                    split_range, to_sdr)
from render import concat, encode_piece, finish, target_fps


def follow_path(p, start, end, src, crop_w):
    """Horizontal crop centre that drifts toward on-screen motion (computed on the proxy)."""
    fps = 10
    W, H = 320, 180
    cmd = [cfg()["ffmpeg"], "-hide_banner", "-nostdin", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}",
           "-i", str(p.path("proxy.mp4")), "-an", "-vf", f"fps={fps},scale={W}:{H},format=gray",
           "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    fr = np.frombuffer(raw, np.uint8).reshape(-1, H, W).astype(np.int16)
    if len(fr) < 3:
        return None
    diff = np.abs(np.diff(fr, axis=0))
    diff[:, :int(H * 0.12)] = 0   # ignore HUD strips top/bottom
    diff[:, int(H * 0.88):] = 0
    cols = diff.sum(axis=1).astype(float)
    xs = np.arange(W) / W
    weight = cols.sum(axis=1)
    cent = np.where(weight > 1, (cols * xs).sum(axis=1) / np.maximum(weight, 1), 0.5)  # motion-weighted horizontal centre per frame
    conf = np.clip(weight / (np.percentile(weight, 90) + 1), 0, 1)  # how much motion there is (0..1)
    cent = 0.5 + (cent - 0.5) * conf          # low motion -> drift back to centre
    from scipy.ndimage import gaussian_filter1d
    cent = gaussian_filter1d(cent, sigma=fps * 1.2)  # smooth ~1.2 s so the crop glides instead of jumping
    frac = crop_w / src["width"]
    cent = np.clip(cent, frac / 2, 1 - frac / 2)  # keep the crop window inside the frame
    px = (cent - frac / 2) * src["width"]
    return [(i / fps, int(x)) for i, x in enumerate(px)]


def reframe_filter(src, layout, offset, crop_path, fps, tmpdir):
    """ffmpeg filter that turns the 16:9 frame into 9:16 for the chosen layout (center, blur or follow)."""
    c = cfg()["shorts"]
    W, H = c["width"], c["height"]
    sw, sh = src["width"], src["height"]
    cw = even(sh * W / H)  # 9:16 crop width at the source height
    if layout == "blur":
        return (f"fps={fps},{to_sdr(src, 1920, even(1920 * sh / sw))},split[a][b];"
                f"[a]scale=-2:{H},crop={W}:{H},boxblur=30:2,eq=brightness=-0.10[bg];"  # background: frame filled to 9:16, blurred and darkened
                f"[b]scale={W}:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2"), True  # foreground: full frame centred on top
    x0 = int((sw - cw) / 2 + offset * (sw - cw) / 2)  # centre crop, shifted by offset (-1 left .. 1 right)
    if layout == "follow" and crop_path:
        cmdfile = tmpdir / "crop_cmds.txt"
        cmdfile.write_text("".join(f"{t:.2f} crop@c x {x};\n" for t, x in crop_path))  # sendcmd script: move the crop's x at each time
        return (f"fps={fps},sendcmd=f={cmdfile},crop@c={cw}:{sh}:{crop_path[0][1]}:0,"
                f"{to_sdr(src, W, H)}"), False
    return f"fps={fps},crop={cw}:{sh}:{x0}:0,{to_sdr(src, W, H)}", False


def transcript_words(p, start, end):
    """Words spoken between start and end (Roman script), with times relative to the clip start, for captions."""
    from transcribe import romanize
    if not p.has("transcript.json"):
        return []
    out = []
    for s in p.load("transcript.json")["segments"]:
        for w in s["words"]:
            if start <= w["s"] < end:
                out.append({"text": romanize(w["w"]), "start": round(w["s"] - start, 3),
                            "end": round(min(w["e"], end) - start, 3)})
    return out


def clip_segments(clip):
    """A clip is one range (start/end) or several scenes stitched together:
    "segments": [["17:22", "17:36.6"], {"start": "50:24", "end": "50:33.6", "layout": "blur", "offset": 0}]"""
    segs = clip.get("segments") or [[clip["start"], clip["end"]]]
    out, t = [], 0.0
    for sg in segs:
        d = sg if isinstance(sg, dict) else {"start": sg[0], "end": sg[1]}
        a, b = parse_time(d["start"]), parse_time(d["end"])
        out.append({"start": a, "end": b, "out": t, "layout": d.get("layout", clip.get("layout")),
                    "offset": d.get("offset", clip.get("offset", 0.0)),
                    "volume_db": d.get("volume_db", clip.get("game_volume_db", 0))})
        t += b - a
    return out, t


def segment_words(p, segs):
    """Transcript words inside the stitched segments, on the Short's own timeline."""
    from transcribe import romanize
    if not p.has("transcript.json"):
        return []
    allw = [w for s in p.load("transcript.json")["segments"] for w in s["words"]]
    out = []
    for g in segs:
        for w in allw:
            if g["start"] <= w["s"] < g["end"]:
                out.append({"text": romanize(w["w"]), "start": round(g["out"] + w["s"] - g["start"], 3),
                            "end": round(g["out"] + min(w["e"], g["end"]) - g["start"], 3)})
    return out


def segment_dialogue(p, segs):
    """In-game speech intervals on the Short's timeline (narration must stay clear of them)."""
    from render import dialogue_intervals
    out = []
    for s0, e0 in dialogue_intervals(p, timeline="source"):
        for g in segs:
            lo, hi = max(s0, g["start"]), min(e0, g["end"])
            if hi > lo:
                out.append((g["out"] + lo - g["start"], g["out"] + hi - g["start"]))
    return sorted(out)


def slugify(s):
    """Make a short safe file name part from a title, e.g. 'Big Heist!' -> 'big-heist'."""
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40] or "clip"


def audio_plan(clip, voice_mode=None, voice_profile=None):
    """Decide per clip: original audio vs our custom narration.

    voice_mode: None (follow clips.json) | "original" | "custom"
      original -> keep the video's own voice/audio, captions from the transcript, no narration
      custom   -> strip the original speaker, narrate the clip's `voiceover` lines in our channel voice
    """
    mode = voice_mode or clip.get("audio") or ("custom" if clip.get("voiceover") else "original")
    if mode == "custom":
        if not clip.get("voiceover"):
            raise SystemExit(f"clip {clip['id']} has no voiceover lines yet: write them in clips.json first "
                             f"(or render it with --voice original)")
        return {"mode": "custom", "remove_voice": clip.get("remove_voice", True),
                "voiceover": clip["voiceover"], "profile": voice_profile or clip.get("voice"),
                "captions": clip.get("captions", "voiceover")}
    caps = clip.get("captions", "transcript")
    return {"mode": "original", "remove_voice": False, "voiceover": None, "profile": None,
            "captions": "transcript" if caps == "voiceover" else caps}


def make(proj_dir, ids=None, music=None, voice_mode=None, voice_profile=None):
    """Render the Shorts in clips.json: cut, reframe to 9:16, voice/captions/overlay, mix -> output/short_XX_*.mp4."""
    p = Project(proj_dir, kind="shorts")
    media = p.media()
    if not p.has("clips.json"):
        raise SystemExit("no work/clips.json yet (Claude writes it after reviewing timeline.md)")
    clips = p.load("clips.json")["clips"]
    fps = target_fps(media, "shorts")
    cdir = p.path("clips")
    cdir.mkdir(exist_ok=True)
    outputs = []
    for clip in clips:
        if ids and clip["id"] not in ids:
            continue
        cid = f"{clip['id']:02d}"
        segs, dur = clip_segments(clip)
        start, end = segs[0]["start"], segs[-1]["end"]
        layout = clip.get("layout", cfg()["shorts"]["default_layout"])
        plan = audio_plan(clip, voice_mode, voice_profile)
        log(f"\n== short {cid}: {len(segs)} scene(s), {dur:.1f}s, layout={layout} "
            f"voice={plan['mode']}{'/' + (plan['profile'] or 'channel') if plan['mode'] == 'custom' else ''}"
            f"{' (keeping game dialogue)' if plan['mode'] == 'custom' and not plan['remove_voice'] else ''}")

        vert = cdir / f"clip_{cid}_vertical.mov"
        parts = []
        with tempfile.TemporaryDirectory() as td:
            from pathlib import Path
            td = Path(td)
            for g in segs:
                lay = g["layout"] or layout
                for src, a, b in split_range(media, g["start"], g["end"]):
                    cw = even(src["height"] * cfg()["shorts"]["width"] / cfg()["shorts"]["height"])
                    path = follow_path(p, src["offset"] + a, src["offset"] + b, src, cw) if lay == "follow" else None
                    vf, complex_ = reframe_filter(src, lay, g["offset"], path, fps, td)
                    part = cdir / f"_p{cid}_{len(parts)}.mov"
                    vol = f",volume={g['volume_db']}dB" if g["volume_db"] else ""
                    encode_piece(src, a, b, vf, part, fade=0.05, filter_complex=complex_, kind="shorts", af_extra=vol)
                    parts.append(part)
            concat(parts, vert, cdir)

        if plan["remove_voice"]:
            from stems import remove_voice
            clean = cdir / f"clip_{cid}_novoice.mov"
            remove_voice(vert, clean, clip.get("bed_gain_db", 10))
            clean.replace(vert)

        # narration
        nar, words = None, []
        if plan["voiceover"]:
            from voice import build_narration
            vo_dir = cdir / f"vo_{cid}"
            vo_dir.mkdir(exist_ok=True)
            script = {"lines": plan["voiceover"]}
            if plan["profile"]:
                script["voice"] = plan["profile"]
            (vo_dir / "script.json").write_text(json.dumps(script, ensure_ascii=False))
            avoid = None if plan["remove_voice"] else segment_dialogue(p, segs)  # game speech kept -> narration must stay out of it
            words = build_narration(vo_dir / "script.json", dur, vo_dir, avoid=avoid)
            nar = vo_dir / "narration.wav"
        mode = plan["captions"]
        if mode == "transcript":
            words = segment_words(p, segs)
        elif mode == "both":  # game dialogue + our narration, in time order
            words = sorted(words + segment_words(p, segs), key=lambda w: w["start"])
        elif mode == "none":
            words = []

        overlays = []
        if clip.get("texts"):   # music edit: text cards, no captions/hook/progress bar
            from overlay import edit_overlay
            ov = cdir / f"clip_{cid}_overlay.mov"
            edit_overlay(ov, dur, fps, clip["texts"])
            overlays.append({"file": str(ov), "start": 0})
        elif words or clip.get("hook") or clip.get("progress", True):
            from overlay import short_overlay
            ov = cdir / f"clip_{cid}_overlay.mov"
            short_overlay(ov, dur, fps, words, hook=clip.get("hook"),
                          progress=clip.get("progress", True))
            overlays.append({"file": str(ov), "start": 0})

        slug = clip.get("slug") or slugify(clip.get("title", f"clip-{cid}"))
        if voice_mode == "original" and clip.get("voiceover"):
            slug += "_original-voice"   # keep both versions side by side
        out = p.out / f"short_{cid}_{slug}.mp4"
        finish(vert, out, "shorts", narration=nar, overlays=overlays, music=music)
        outputs.append(out)
    if outputs:
        build_metadata(proj_dir)
    return outputs


def build_metadata(proj_dir):
    """Upload sheets for YouTube Studio, kept minimal and copy-friendly:
      output/metadata.json : per Short, only what you paste (title, description, tags, ...)
      output/upload.md     : the same as copy blocks, plus the settings shared by all Shorts once at the top
    Source of truth: clips.json (per clip) + config.yaml `upload` (channel defaults)."""
    p = Project(proj_dir, kind="shorts")
    clips = p.load("clips.json")["clips"]
    up = dict(cfg().get("upload") or {})
    follow = up.pop("follow_line", None)
    tz = up.pop("timezone", None)
    include_credit = up.pop("include_credit", False)
    entries, warnings, common_extra = [], [], {}
    for clip in clips:
        cid = f"{clip['id']:02d}"
        slug = clip.get("slug") or slugify(clip.get("title", f"clip-{cid}"))
        for out in sorted(p.out.glob(f"short_{cid}_{slug}*.mp4")):
            u = clip.get("upload", {})
            parts = [clip.get("description", "").strip()]
            if follow and u.get("follow", True):
                parts.append(follow)
            if include_credit and clip.get("credit"):
                parts.append(clip["credit"])
            parts.append(" ".join(clip.get("hashtags", [])))
            desc = "\n\n".join(x for x in parts if x)
            title = clip.get("title", "")
            tags = ", ".join(u.get("tags", []))
            for label, val, lim in (("title", title, 100), ("description", desc, 5000), ("tags", tags, 500)):
                if len(val) > lim:
                    warnings.append(f"{out.name}: {label} is {len(val)} chars (YouTube max {lim})")
            for k in ("game_title", "playlist"):
                if u.get(k):
                    common_extra.setdefault(k, set()).add(u[k])
            sched = u.get("schedule", {})
            entries.append({
                "order": sched.get("order", 99),
                "file": out.name,
                "post_at": sched.get("publish_at"),
                "title": title,
                "description": desc,
                "tags": tags,
                "thumbnail_frame": u.get("thumbnail_frame"),
                "pinned_comment": u.get("pinned_comment"),
                "related_video": u.get("related_video"),   # YouTube Studio > Related video: links the Short to its long part
            })
    entries.sort(key=lambda e: (e["order"], e["file"]))
    (p.out / "metadata.json").write_text(json.dumps(entries, indent=2, ensure_ascii=False))

    # copy-friendly sheet
    labels = {"game_title": "Game title", "playlist": "Playlist"}
    md = [f"# Upload sheet: {p.dir.name}", "", "## Same for every Short (set once)", ""]
    for k, vals in common_extra.items():
        md.append(f"- **{labels[k]}:** {', '.join(sorted(vals))}")
    for k, v in up.items():
        md.append(f"- **{k.replace('_', ' ').capitalize()}:** {'Yes' if v is True else 'No' if v is False else v}")
    if tz:
        md.append(f"- **Times below are in:** {tz}")
    for e in entries:
        md += ["", "---", "", f"## {e['order']}. {e['post_at'] or 'Post anytime'}: `{e['file']}`", "",
               "**Title**", "```", e["title"], "```", "", "**Description**", "```", e["description"], "```", "",
               "**Tags**", "```", e["tags"], "```", ""]
        if e["thumbnail_frame"]:
            md.append(f"**Thumbnail frame:** {e['thumbnail_frame']}")
            md.append("")
        if e.get("related_video"):
            md += [f"**Related video (Studio > Related video):** {e['related_video']}", ""]
        if e["pinned_comment"]:
            md += ["**Pinned comment**", "```", e["pinned_comment"], "```"]
    (p.out / "upload.md").write_text("\n".join(md) + "\n")
    for w in warnings:
        log("WARNING:", w)
    log(f"metadata.json + upload.md: {len(entries)} Short(s)")
    return entries

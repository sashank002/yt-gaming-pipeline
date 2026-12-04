"""Nudity: scan the proxy with NudeNet, and build ffmpeg censor filters (blur | pixelate | black).

Scan output: work/nudity.json  [{start, end, score, labels, box:[x,y,w,h] normalized 0..1}]
             work/sheets/nudity_*.jpg (frames of every flagged scene, for Claude's review)

Censor entries (in cutlist.json "censor", source timeline):
  {"start": "12:03.5", "end": "12:09", "mode": "blur|pixelate|black", "box": [x, y, w, h] (0..1, omit = full frame),
   "mute": false, "label": "strip club"}
"""
import subprocess

import numpy as np

from common import Project, cfg, fmt_time, log, parse_time

NUDE = {"FEMALE_BREAST_EXPOSED", "FEMALE_GENITALIA_EXPOSED", "MALE_GENITALIA_EXPOSED",
        "BUTTOCKS_EXPOSED", "ANUS_EXPOSED"}
W, H = 640, 360


def scan(proj_dir, fps=2.0, min_score=0.45, gap=1.5, pad=0.6):
    """Nudity scan: run NudeNet on the proxy at 2 fps, group hits into scenes -> work/nudity.json + review sheets."""
    from nudenet import NudeDetector
    p = Project(proj_dir)
    det = NudeDetector()
    cmd = [cfg()["ffmpeg"], "-hide_banner", "-nostdin", "-i", str(p.path("proxy.mp4")), "-an",
           "-vf", f"fps={fps},scale={W}:{H}", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    hits, i, frame_bytes = [], 0, W * H * 3
    log("scanning for nudity (2 frames/sec) ...")
    while True:
        buf = proc.stdout.read(frame_bytes)
        if len(buf) < frame_bytes:
            break
        img = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
        found = [d for d in det.detect(img) if d["class"] in NUDE and d["score"] >= min_score]
        if found:
            t = i / fps
            boxes = [d["box"] for d in found]
            x0 = min(b[0] for b in boxes); y0 = min(b[1] for b in boxes)
            x1 = max(b[0] + b[2] for b in boxes); y1 = max(b[1] + b[3] for b in boxes)
            hits.append({"t": t, "score": max(d["score"] for d in found),
                         "labels": sorted({d["class"] for d in found}),
                         "box": [x0 / W, y0 / H, x1 / W, y1 / H]})
        i += 1
        if i % 1200 == 0:
            log(f"  {fmt_time(i / fps)} scanned, {len(hits)} flagged frames")
    proc.wait()

    scenes = []
    for h in hits:
        if scenes and h["t"] - scenes[-1]["_last"] <= gap:  # hit close to the previous one = same scene
            s = scenes[-1]
            s["_last"] = h["t"]
            s["score"] = max(s["score"], h["score"])
            s["labels"] = sorted(set(s["labels"]) | set(h["labels"]))
            b = s["_box"]
            s["_box"] = [min(b[0], h["box"][0]), min(b[1], h["box"][1]),
                         max(b[2], h["box"][2]), max(b[3], h["box"][3])]
            s["frames"].append(round(h["t"], 2))
        else:
            scenes.append({"_last": h["t"], "start": h["t"], "score": h["score"], "labels": h["labels"],
                           "_box": list(h["box"]), "frames": [round(h["t"], 2)]})
    out = []
    for s in scenes:
        x0, y0, x1, y1 = s["_box"]
        mx, my = 0.06, 0.08  # padding around the detection
        x0, y0, x1, y1 = max(0, x0 - mx), max(0, y0 - my), min(1, x1 + mx), min(1, y1 + my)
        out.append({"start": round(max(0, s["start"] - pad), 2), "end": round(s["_last"] + 1 / fps + pad, 2),
                    "score": round(s["score"], 2), "labels": s["labels"],
                    "box": [round(x0, 3), round(y0, 3), round(x1 - x0, 3), round(y1 - y0, 3)],
                    "frames": s["frames"]})
    p.save("nudity.json", out)
    if out:
        from sheets import sheets
        at = sorted({f for s in out for f in s["frames"][:6]})
        sheets(proj_dir, at=at, name="nudity")
    log(f"nudity scan: {len(hits)} flagged frames in {len(out)} scene(s) -> work/nudity.json")
    for s in out:
        log(f"  {fmt_time(s['start'])}–{fmt_time(s['end'])}  score {s['score']}  {', '.join(s['labels'])}")
    return out


def _box_px(box, w, h):
    """Turn a 0..1 box [x, y, w, h] into even pixel values that fit inside the frame (no box = whole frame)."""
    if not box:
        return 0, 0, w, h
    x, y, bw, bh = box
    X, Y = int(x * w) // 2 * 2, int(y * h) // 2 * 2
    BW, BH = max(16, int(bw * w) // 2 * 2), max(16, int(bh * h) // 2 * 2)
    return X, Y, min(BW, w - X), min(BH, h - Y)


def local_censors(censors, src_offset, a, b):
    """Censor entries overlapping a piece [a, b) of a source file -> times relative to the piece start."""
    out = []
    for c in censors or []:
        s, e = parse_time(c["start"]) - src_offset, parse_time(c["end"]) - src_offset
        lo, hi = max(s, a), min(e, b)
        if hi > lo:
            out.append({**c, "t0": round(lo - a, 3), "t1": round(hi - a, 3)})
    return out


def video_chain(base_vf, items, w, h):
    """Filter graph text for encode_piece(filter_complex=True): base filters, then each censor."""
    if not items:
        return base_vf, False
    font = (cfg().get("censor_font") or str(__import__("common").SHARED / "brand/fonts/Poppins-Black.ttf"))
    g = [f"{base_vf}[c0]"]
    for k, c in enumerate(items):
        en = f"enable='between(t,{c['t0']},{c['t1']})'"  # filter is only active during the censor window
        X, Y, BW, BH = _box_px(c.get("box"), w, h)
        mode = c.get("mode", "blur")
        cur, nxt = f"c{k}", f"c{k + 1}"
        if mode == "black":
            if c.get("box"):
                g.append(f"[{cur}]drawbox=x={X}:y={Y}:w={BW}:h={BH}:color=black:t=fill:{en}[{nxt}]")
            else:
                txt = c.get("text", "Scene skipped")
                g.append(f"[{cur}]drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill:{en},"
                         f"drawtext=fontfile='{font}':text='{txt}':fontcolor=white@0.85:fontsize=h/18:"
                         f"x=(w-text_w)/2:y=(h-text_h)/2:{en}[{nxt}]")
            continue
        if mode == "pixelate":
            n = max(8, min(BW, BH) // 24)
            fx = f"scale={max(2, BW // n)}:{max(2, BH // n)}:flags=area,scale={BW}:{BH}:flags=neighbor"  # pixelate: shrink with area averaging, enlarge with blocky nearest-neighbour
        else:
            r = max(4, min(60, min(BW, BH) // 6))
            fx = f"boxblur={r}:4"
        g.append(f"[{cur}]split[m{k}][s{k}];[s{k}]crop={BW}:{BH}:{X}:{Y},{fx}[e{k}];"  # copy the box region, blur/pixelate it ...
                 f"[m{k}][e{k}]overlay={X}:{Y}:{en}[{nxt}]")
    g.append(f"[c{len(items)}]null")
    return ";".join(g), True


def audio_mutes(items):
    """ffmpeg audio filter text that silences each censor marked mute=true."""
    return "".join(f",volume=enable='between(t,{c['t0']},{c['t1']})':volume=0" for c in items if c.get("mute"))

"""Gameplay analysis on the proxy: motion, loudness spikes, black/frozen screens, scene cuts,
dead-time detection, highlight candidates. Writes analysis.json + timeline.md (human readable)."""
import re
import subprocess

import numpy as np

from common import Project, cfg, fmt_time, log

MOTION_FPS = 4
MW, MH = 160, 90


def motion_per_second(proxy, duration):
    """Motion score per second: average pixel change between small grey frames of the proxy."""
    cmd = [cfg()["ffmpeg"], "-hide_banner", "-nostdin", "-i", str(proxy), "-an",
           "-vf", f"fps={MOTION_FPS},scale={MW}:{MH},format=gray", "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    frames = np.frombuffer(raw, np.uint8).reshape(-1, MH, MW).astype(np.int16)  # raw gray bytes -> (frames, H, W); int16 so differences can go negative
    diffs = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2)) if len(frames) > 1 else np.zeros(1)  # mean absolute change between consecutive frames = motion
    diffs = np.concatenate([[diffs[0]], diffs])
    n = int(np.ceil(duration))
    sec = np.zeros(n)
    for i in range(n):
        chunk = diffs[i * MOTION_FPS:(i + 1) * MOTION_FPS]
        sec[i] = chunk.mean() if len(chunk) else 0
    return sec


def loudness_per_second(wav, duration):
    """Loudness per second from the 16 kHz wav: average and peak level in dB."""
    import soundfile as sf
    y, sr = sf.read(str(wav), dtype="float32")
    hop = sr // 4
    n4 = len(y) // hop
    rms = np.sqrt(np.mean(y[:n4 * hop].reshape(n4, hop) ** 2, axis=1) + 1e-10)  # RMS per 0.25 s hop
    db4 = 20 * np.log10(rms + 1e-10)
    n = int(np.ceil(duration))
    sec = np.full(n, -90.0)
    peak = np.full(n, -90.0)
    for i in range(n):
        c = db4[i * 4:(i + 1) * 4]
        if len(c):
            sec[i] = 10 * np.log10(np.mean(10 ** (c / 10)))  # average in the power domain, not of dB values
            peak[i] = c.max()
    return sec, peak


def rolling_median(x, win):
    """Smooth a series with a sliding median (removes short spikes)."""
    from scipy.ndimage import median_filter
    return median_filter(x, size=win, mode="nearest")


def detect_events(proxy):
    """blackdetect + freezedetect + scdet in one pass."""
    r = subprocess.run([cfg()["ffmpeg"], "-hide_banner", "-nostdin", "-i", str(proxy), "-an",
                        "-vf", "blackdetect=d=0.5:pix_th=0.10,freezedetect=n=0.003:d=2,scdet=t=12",
                        "-f", "null", "-"], capture_output=True, text=True)
    err = r.stderr
    black = [(float(a), float(b)) for a, b in
             re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", err)]
    fs = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", err)]
    fe = [float(x) for x in re.findall(r"freeze_end: ([\d.]+)", err)]
    freeze = list(zip(fs, fe + [None] * (len(fs) - len(fe))))
    scenes = [float(x) for x in re.findall(r"lavfi\.scd\.time: ([\d.]+)", err)]
    return black, freeze, scenes


def runs(mask, min_len):
    """Find stretches where mask is True for at least min_len seconds -> [(start, end)]."""
    out, start = [], None
    for i, m in enumerate(list(mask) + [False]):
        if m and start is None:
            start = i
        elif not m and start is not None:
            if i - start >= min_len:
                out.append((start, i))
            start = None
    return out


def zscore(x):
    """Scale a series to 'how unusual' each value is (0 = average); all zeros if the series is flat."""
    s = x.std()
    return (x - x.mean()) / s if s > 1e-6 else x * 0


def analyze(proj_dir, top=12):
    """Main analysis step: motion + loudness + scene cuts -> dead stretches, spikes, highlight candidates; saves analysis.json and timeline.md."""
    p = Project(proj_dir)
    media = p.media()
    dur = media["duration"]
    proxy, wav = p.path("proxy.mp4"), p.path("audio16k.wav")
    ac = cfg()["analysis"]

    log("motion ...")
    motion = motion_per_second(proxy, dur)
    log("loudness ...")
    loud, peak = loudness_per_second(wav, dur)
    log("black / freeze / scene cuts ...")
    black, freeze, scenes = detect_events(proxy)
    freeze = [(a, b if b is not None else dur) for a, b in freeze]
    n = len(motion)

    base = rolling_median(loud, 31)
    spike_mask = peak > base + ac["spike_db"]  # loud moment = peak well above the local (31 s) median
    spikes = [i for i in range(1, n) if spike_mask[i] and not spike_mask[i - 1]]  # keep only the rising edge of each spike

    speech = []
    if p.has("transcript.json"):
        speech = [(s["start"], s["end"], s["text"]) for s in p.load("transcript.json")["segments"]]
    speech_mask = np.zeros(n, bool)
    for a, b, _ in speech:
        speech_mask[int(a):int(np.ceil(b))] = True

    # dead time: black, frozen, or (low motion AND quiet AND no speech)
    low_m = np.percentile(motion, 20)
    quiet = loud < np.percentile(loud, 35)
    dead_mask = (motion <= low_m) & quiet & ~speech_mask  # dead = still AND quiet AND nobody talking
    for a, b in black + freeze:
        dead_mask[int(a):int(np.ceil(b))] = True
    dead = [(a, b) for a, b in runs(dead_mask, ac["dead_min_seconds"])]

    # highlight score
    scene_density = np.zeros(n)
    for t in scenes:
        if int(t) < n:
            scene_density[int(t)] += 1
    from scipy.ndimage import uniform_filter1d
    score = (zscore(uniform_filter1d(motion, 5)) +
             1.2 * zscore(uniform_filter1d(loud, 5)) +
             1.5 * uniform_filter1d(spike_mask.astype(float), 9) * 9 / 3 +
             0.5 * uniform_filter1d(scene_density, 9) * 3)
    score[dead_mask] -= 3  # never suggest dead time as a highlight
    cand, used = [], np.zeros(n, bool)
    for i in np.argsort(-score):
        if len(cand) >= top or score[i] <= 0:
            break
        a, b = max(0, i - 20), min(n, i + 25)
        if used[a:b].any():  # skip windows overlapping an already picked highlight
            continue
        used[a:b] = True
        cand.append({"peak": int(i), "start": int(a), "end": int(b), "score": round(float(score[i]), 2)})

    data = {"duration": dur, "motion": np.round(motion, 2).tolist(), "loud_db": np.round(loud, 1).tolist(),
            "spikes": spikes, "black": black, "freeze": freeze, "scenes": scenes,
            "dead": dead, "candidates": cand}
    p.save("analysis.json", data)
    write_timeline(p, data, speech)
    dead_total = sum(b - a for a, b in dead)
    log(f"analysis: {len(dead)} dead stretches ({fmt_time(dead_total)}), {len(spikes)} spikes, "
        f"{len(scenes)} scene cuts, {len(cand)} highlight candidates -> work/timeline.md")
    return data


def bar(v, lo, hi, width=8):
    """Draw a value as a small text bar (e.g. ███·····) for timeline.md."""
    f = 0 if hi <= lo else (v - lo) / (hi - lo)
    k = int(round(max(0, min(1, f)) * width))
    return "█" * k + "·" * (width - k)


def write_timeline(p, d, speech, win=10):
    """Write work/timeline.md: highlight candidates, dead stretches, and a per-window motion/loudness table."""
    motion, loud = np.array(d["motion"]), np.array(d["loud_db"])
    n = len(motion)
    mlo, mhi = np.percentile(motion, 5), np.percentile(motion, 95)
    llo, lhi = np.percentile(loud, 5), np.percentile(loud, 95)
    lines = [f"# Timeline — {p.dir.name}  ({fmt_time(d['duration'])})", "",
             "## Highlight candidates (auto, unreviewed)", ""]
    for c in d["candidates"]:
        lines.append(f"- {fmt_time(c['start'])}–{fmt_time(c['end'])}  peak {fmt_time(c['peak'])}  score {c['score']}")
    lines += ["", "## Dead stretches (auto)", ""]
    lines += [f"- {fmt_time(a)}–{fmt_time(b)} ({b - a:.0f}s)" for a, b in d["dead"]] or ["- none"]
    lines += ["", f"## Per-{win}s windows", "", "time     motion   loud     flags"]
    for w0 in range(0, n, win):
        w1 = min(n, w0 + win)
        flags = []
        if any(a < w1 and b > w0 for a, b in d["dead"]):
            flags.append("DEAD")
        if any(a < w1 and b > w0 for a, b in d["black"]):
            flags.append("BLACK")
        k = sum(1 for s in d["spikes"] if w0 <= s < w1)
        if k:
            flags.append(f"SPIKE×{k}")
        k = sum(1 for s in d["scenes"] if w0 <= s < w1)
        if k:
            flags.append(f"cuts×{k}")
        said = " / ".join(t for a, b, t in speech if a < w1 and b > w0)
        if said:
            flags.append(f'"{said[:90]}"')
        lines.append(f"{fmt_time(w0):>8} {bar(motion[w0:w1].mean(), mlo, mhi)} "
                     f"{bar(loud[w0:w1].mean(), llo, lhi)} {' '.join(flags)}")
    p.path("timeline.md").write_text("\n".join(lines) + "\n")

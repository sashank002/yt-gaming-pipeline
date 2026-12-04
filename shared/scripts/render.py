"""Cutting, assembling and final mixing (shared by long-form and shorts)."""
import json
import re
import subprocess
from pathlib import Path

from common import (Project, cfg, even, ffmpeg, fmt_time, log, parse_time, probe,
                    split_range, to_sdr, video_encode_args)


def intermediate_args(kind):
    # final-quality video (so finish can stream-copy it) + PCM audio in .mov:
    # concat-safe, no AAC priming gaps
    """Encoder flags for cut pieces: final-quality video + PCM audio, so pieces join cleanly."""
    return [*video_encode_args(kind), "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2"]


def encode_piece(src, a, b, vf, out, fade=0.0, filter_complex=False, kind="long", af_extra="",
                 fade_in=True, fade_out=True):
    """Encode one kept piece (src from a to b) with a video filter and short audio fades at the edges."""
    d = b - a
    args = ["-ss", f"{a:.3f}", "-t", f"{d:.3f}", "-i", src["path"]]  # input-seek to the piece start, read exactly d seconds
    if src["audio_tracks"] == 0:
        args += ["-f", "lavfi", "-t", f"{d:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]  # silent source: feed generated silence so the audio map always exists
    amap = "1:a:0" if src["audio_tracks"] == 0 else "0:a:0"
    af = "aresample=48000" + af_extra
    if fade > 0 and d > 3 * fade:
        if fade_in:
            af += f",afade=t=in:d={fade}"
        if fade_out:
            af += f",afade=t=out:st={d - fade:.3f}:d={fade}"
    if filter_complex:
        args += ["-filter_complex", f"[0:v:0]{vf}[v]", "-map", "[v]"]
    else:
        args += ["-map", "0:v:0", "-vf", vf]
    args += ["-map", amap, "-af", af, *intermediate_args(kind), str(out)]
    ffmpeg(*args)


def encode_tracked(src, a, b, base_vf, box_items, w, h, mask, mask_off, out, fade_in, fade_out, fade):
    """Blur where the tracking mask is white (person blur), plus any fixed-box censors, in one pass."""
    from censor import video_chain
    d = b - a
    chain, _ = video_chain(base_vf, box_items, w, h)          # base filters + box censors, ends unlabelled
    graph = (f"[0:v:0]{chain}[pre];[pre]split[o][bb];"  # two copies of the picture: o = sharp, bb = to be blurred
             f"[bb]scale=iw/4:ih/4,boxblur=12:3,scale={w}:{h}[bl];"  # cheap strong blur: shrink 4x, blur, scale back up
             f"[1:v]scale={w}:{h},format=gray,fps=60[m];[bl][m]alphamerge[ba];"  # mask (white=blur) becomes the alpha of the blurred copy
             f"[o][ba]overlay=format=auto:shortest=1,format=yuv420p[v]")  # blurred copy shows only where the mask is white
    af = "aresample=48000"
    if fade > 0 and d > 3 * fade:
        af += (f",afade=t=in:d={fade}" if fade_in else "") + (f",afade=t=out:st={d - fade:.3f}:d={fade}" if fade_out else "")
    ffmpeg("-ss", f"{a:.3f}", "-t", f"{d:.3f}", "-i", src["path"],
           "-ss", f"{max(0, mask_off):.3f}", "-t", f"{d:.3f}", "-i", mask,
           "-filter_complex", graph, "-map", "[v]", "-map", "0:a:0", "-af", af, *intermediate_args("long"), str(out))


def concat(parts, out, workdir):
    """Join encoded pieces into one file without re-encoding (ffmpeg concat demuxer)."""
    if len(parts) == 1:
        parts[0].replace(out)
        return out
    lst = workdir / "_concat.txt"
    lst.write_text("".join(f"file '{x}'\n" for x in parts))
    ffmpeg("-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", out)  # concat demuxer: joins same-codec files without re-encoding
    lst.unlink()
    for x in parts:
        x.unlink()
    return out


def target_fps(media, kind):
    """Output fps: the highest source fps, capped by config max_fps."""
    return min(max(s["fps"] for s in media["sources"]), cfg()[kind]["max_fps"])


def assembled(p):
    """The assembled long-form video: assembled.mkv (source video stream-copied, no re-encode) or assembled.mov."""
    for n in ("assembled.mkv", "assembled.mov"):
        if p.path(n).exists():
            return p.path(n)
    return p.path("assembled.mov")


def keyframes(path):
    """Times of all keyframes in a video (stream copy can only start cleanly on one)."""
    r = subprocess.run([cfg()["ffprobe"], "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "packet=pts_time,flags", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return sorted(float(t) for t, f in (l.split(",")[:2] for l in r.stdout.splitlines() if "," in l)  # csv rows 'pts_time,flags'; keep times of packets flagged K (keyframe)
                  if "K" in f and t not in ("", "N/A"))


def can_copy(media, censors, h):
    """Stream-copy the source video (zero quality loss) when nothing needs to touch the picture:
    no censors, no resize, one codec. HDR stays HDR (long.hdr: keep) unless set to tonemap."""
    srcs = media["sources"]
    keep_hdr = cfg()["long"].get("hdr", "keep") == "keep"   # HDR passes through untouched -> YouTube HDR
    return (cfg()["long"].get("copy_video", True) and not censors and (keep_hdr or not any(s["hdr"] for s in srcs))
            and len({s["codec"] for s in srcs}) == 1 and all(s["height"] == h for s in srcs))


def copy_segments(media, keep, fade, tmp):
    """Cut by stream copy. Contiguous keeps are merged (no audio dips at chapter marks). Each piece starts on the
    keyframe at or before its start (PS5: every 0.5s), so a cut keeps at most ~0.5s extra, never loses gameplay.
    Only the audio is re-encoded (PCM, lossless) so cut fades stay click-free."""
    ranges = []
    for k in keep:
        if ranges and abs(k["start"] - ranges[-1][1]) < 0.05:  # touching keep ranges (chapter marks) merge: no fade at a chapter boundary
            ranges[-1][1] = k["end"]
        else:
            ranges.append([k["start"], k["end"]])
    kfs, parts, cutmap, out_t = {}, [], [], 0.0
    for i, (rs, re_) in enumerate(ranges):
        for src, a, b in split_range(media, rs, re_):
            ks = kfs.setdefault(src["path"], keyframes(src["path"]))  # keyframe list per source file, probed once
            a = max([k for k in ks if k <= a + 0.001] or [0.0])  # snap the start BACK to the previous keyframe (stream copy must start on one)
            d = b - a
            af = "aresample=48000"
            if fade > 0 and d > 3 * fade:
                af += (f",afade=t=in:d={fade}" if i > 0 else "") + \
                      (f",afade=t=out:st={d - fade:.3f}:d={fade}" if i < len(ranges) - 1 else "")  # fades only at real cuts: none at the very start / end of the video
            part = tmp / f"seg{len(parts):04d}.mkv"
            log(f"copy {len(parts) + 1}: {fmt_time(src['offset'] + a)}–{fmt_time(src['offset'] + b)} (video stream-copied)")
            ffmpeg("-ss", f"{a:.3f}", "-i", src["path"], "-t", f"{d:.3f}", "-map", "0:v:0", "-map", "0:a:0",
                   "-c:v", "copy", "-af", af, "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", str(part))  # video bit-identical; audio decoded to PCM so the fades are click-free
            parts.append(part)
            cutmap.append({"src_start": round(src["offset"] + a, 3), "src_end": round(src["offset"] + b, 3),
                           "out_start": round(out_t, 3), "label": ""})  # cutmap uses the keyframe-snapped start, so source->assembled mapping is exact
            out_t += d
    return parts, cutmap, out_t


# ---------------------------------------------------------------- long-form

def load_cutlist(p):
    """Read work/cutlist.json and turn the keep start/end times into seconds."""
    if not p.has("cutlist.json"):
        raise SystemExit("no work/cutlist.json yet (Claude writes it after reviewing timeline.md)")
    cl = p.load("cutlist.json")
    keep = []
    for k in cl["keep"]:
        keep.append({**k, "start": parse_time(k["start"]), "end": parse_time(k["end"])})
    return cl, keep


def cut_long(proj_dir, preview=False):
    """Build the assembled video from cutlist.json (4K, or 720p with preview) + cutmap.json + chapters.txt."""
    p = Project(proj_dir)
    media = p.media()
    cl, keep = load_cutlist(p)
    fade = cfg()["long"]["audio_fade"]
    if preview:
        proxy = probe(p.path("proxy.mp4"))
        media = {"sources": [{**proxy, "offset": 0.0}], "duration": proxy["duration"]}
        h, fps = proxy["height"], proxy["fps"]
    else:
        h = min(cfg()["long"]["height"], max(s["height"] for s in media["sources"]))
        fps = target_fps(media, "long")
    tmp = p.path("_segments")
    tmp.mkdir(exist_ok=True)
    parts, cutmap, out_t = [], [], 0.0
    total = sum(k["end"] - k["start"] for k in keep)
    from censor import audio_mutes, local_censors, video_chain
    censors = cl.get("censor", [])
    copy = not preview and can_copy(media, censors, h)  # stream copy unless something must touch the picture
    if copy:
        parts, cutmap, out_t = copy_segments(media, keep, fade, tmp)
    else:
        log("re-encoding video (censor / HDR / resize needed): max-quality settings")
    for n, k in enumerate([] if copy else keep):
        joined_prev = n > 0 and abs(keep[n - 1]["end"] - k["start"]) < 0.05   # chapter mark, not a cut
        joined_next = n < len(keep) - 1 and abs(keep[n + 1]["start"] - k["end"]) < 0.05
        for src, a, b in split_range(media, k["start"], k["end"]):
            w = even(src["width"] * h / src["height"])
            # split at censor boundaries so the (slow, 4K) censor filters only run on the censored stretches
            cuts = sorted({a, b} | {min(max(t, a), b) for c in censors
                                    for t in (parse_time(c["start"]) - src["offset"], parse_time(c["end"]) - src["offset"])})
            pieces = [(x, y) for x, y in zip(cuts, cuts[1:]) if y - x > 0.02]  # consecutive boundaries -> pieces; drop slivers under 20 ms
            for i, (pa, pb) in enumerate(pieces):
                items = local_censors(censors, src["offset"], pa, pb)
                tracked = [c for c in items if c.get("track")]
                boxes = [c for c in items if not c.get("track")]
                part = tmp / f"seg{len(parts):04d}.mov"
                note = (f"  ({len(boxes)} box censor{', person tracking' if tracked else ''})" if items else "")
                log(f"segment {n + 1}/{len(keep)}  {fmt_time(src['offset'] + pa)}–{fmt_time(src['offset'] + pb)}{note}")
                base_vf = f"fps={fps},{to_sdr(src, w, h)}"
                if tracked:
                    from track import build_mask
                    mask, mstart = build_mask(p, tracked[0])
                    encode_tracked(src, pa, pb, base_vf, boxes, w, h, str(mask), src["offset"] + pa - mstart,
                                   part, i == 0 and not joined_prev, i == len(pieces) - 1 and not joined_next, fade)
                else:
                    vf, complex_ = video_chain(base_vf, boxes, w, h)
                    encode_piece(src, pa, pb, vf, part, fade, filter_complex=complex_, af_extra=audio_mutes(boxes),
                                 fade_in=(i == 0 and not joined_prev), fade_out=(i == len(pieces) - 1 and not joined_next))
                parts.append(part)
                cutmap.append({"src_start": round(src["offset"] + pa, 3), "src_end": round(src["offset"] + pb, 3),
                               "out_start": round(out_t, 3), "label": k.get("label", "")})
                out_t += pb - pa
    out = p.path("preview.mov" if preview else ("assembled.mkv" if copy else "assembled.mov"))
    for stale in (p.path("assembled.mkv"), p.path("assembled.mov")):
        if not preview and stale != out and stale.exists():
            stale.unlink()   # only one assembled file at a time
    concat(parts, out, tmp)
    tmp.rmdir()
    if not preview:
        p.save("cutmap.json", cutmap)
        chapters = []
        for k in keep:
            if k.get("chapter"):
                t = map_time(cutmap, k["start"])
                chapters.append((t, k["chapter"]))
        for c in cl.get("chapters", []):  # chapters anywhere: {"at": source time, "title": ...}
            t = map_time(cutmap, parse_time(c["at"]))
            if t is None:
                log(f"WARNING: chapter {c['title']!r} at {c['at']} falls in a cut — skipped")
            else:
                chapters.append((t, c["title"]))
        chapters.sort()
        if chapters:
            if chapters[0][0] > 0.5:
                chapters.insert(0, (0.0, "Intro"))  # YouTube needs the first chapter at 0:00
            txt = "\n".join(f"{fmt_time(t).split('.')[0]} {c}" for t, c in chapters)
            (p.out / "chapters.txt").write_text(txt + "\n")
    log(f"{'preview' if preview else 'assembled'}: {fmt_time(out_t)} (from {fmt_time(media['duration'])}) -> {out}")
    return out


def dialogue_intervals(p, merge_gap=0.8, timeline="assembled"):
    """In-game speech from the transcript (word level, merged), on the source or assembled timeline."""
    if not p.has("transcript.json"):
        return []
    words = [(w["s"], w["e"]) for s in p.load("transcript.json")["segments"] for w in s["words"]]
    ivs = []
    for s, e in sorted(words):
        if ivs and s - ivs[-1][1] <= merge_gap:  # words less than merge_gap apart belong to one speech interval
            ivs[-1][1] = max(ivs[-1][1], e)
        else:
            ivs.append([s, e])
    if timeline == "source":
        return [tuple(x) for x in ivs]
    cutmap = p.load("cutmap.json")
    out = []
    for s, e in ivs:  # clip each interval to every kept piece it touches
        for c in cutmap:
            lo, hi = max(s, c["src_start"]), min(e, c["src_end"])  # part of the speech interval that survived in this kept piece
            if hi > lo:
                out.append((round(c["out_start"] + lo - c["src_start"], 3),
                            round(c["out_start"] + hi - c["src_start"], 3)))
    return sorted(out)


def gaps(p, min_len=4.0, timeline="assembled"):
    """Dialogue-free windows (where narration can go)."""
    total = probe(assembled(p))["duration"] if timeline == "assembled" else p.media()["duration"]
    ivs = dialogue_intervals(p, timeline=timeline)
    out, cur = [], 0.0
    for s, e in ivs + [(total, total)]:  # sentinel at the end so the last gap is closed too
        if s - cur >= min_len:
            out.append((round(cur, 2), round(s, 2)))
        cur = max(cur, e)
    return out


def map_time(cutmap, t):
    """Source-timeline second -> assembled-timeline second (None if cut out)."""
    for c in cutmap:
        if c["src_start"] - 0.01 <= t <= c["src_end"] + 0.01:
            return c["out_start"] + (t - c["src_start"])
    return None


P3_D65_1000 = "G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)"   # ST 2086, 1000 nits / 0.0001


def hdr10_levels(video, cache=None, every=20.0):
    """MaxCLL / MaxFALL in nits, measured like an HDR mastering tool: max(R,G,B) per pixel through the PQ curve,
    sampled every `every` seconds. Cached in work/hdr_levels.json."""
    import numpy as np
    if cache and Path(cache).exists():
        d = json.loads(Path(cache).read_text())
        if d.get("video") == str(video):
            return d["maxcll"], d["maxfall"]
    dur = probe(video)["duration"]
    m1, m2, c1, c2, c3 = 0.1593017578125, 78.84375, 0.8359375, 18.8515625, 18.6875  # SMPTE ST 2084 (PQ) constants
    peaks, falls = [], []
    t = 1.0
    while t < dur:
        r = subprocess.run([cfg()["ffmpeg"], "-nostdin", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(video),
                            "-frames:v", "1", "-vf", "scale=960:540:in_range=tv:out_range=pc,format=gbrp10le",  # 10-bit full-range RGB so code values map 0..1023
                            "-f", "rawvideo", "-"], capture_output=True).stdout
        t += every
        if len(r) < 960 * 540 * 6:
            continue
        rgb = np.frombuffer(r[:960 * 540 * 6], np.uint16).reshape(3, 540, 960).astype(np.float64) / 1023
        e = rgb.max(axis=0) ** (1 / m2)  # MaxCLL is defined on max(R,G,B) per pixel; start of the PQ EOTF
        nits = 10000 * (np.maximum(e - c1, 0) / (c2 - c3 * e)) ** (1 / m1)  # PQ code value -> absolute luminance in nits
        peaks.append(float(np.percentile(nits, 99.99)))  # 99.99th percentile: ignore a few hot pixels
        falls.append(float(nits.mean()))
    maxcll, maxfall = int(np.ceil(max(peaks or [1000]))), int(np.ceil(max(falls or [400])))
    if cache:
        Path(cache).write_text(json.dumps({"video": str(video), "maxcll": maxcll, "maxfall": maxfall}))
    return maxcll, maxfall


# ---------------------------------------------------------------- final mix


def aac_encoder():
    """Apple AudioToolbox AAC when this ffmpeg has it: the native 'aac' encoder can add a +4 dB burst (Part 13, 28:33)."""
    want = cfg()["audio"].get("aac_encoder", "aac_at")
    enc = subprocess.run([cfg()["ffmpeg"], "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    return want if f" {want} " in enc else "aac"

def finish(video_in, out, kind, narration=None, overlays=(), music=None, music_db=-22, audio_only=False):
    """Overlay graphics, duck game audio under narration, add music, loudnorm, final encode."""
    a = cfg()["audio"]
    src_info = probe(video_in)
    copy_video = not overlays  # overlays need decoded frames -> only a re-encode can draw them
    meta_in = []   # pro-editor style export: correct colour description + HDR10 static metadata (like DaVinci)
    if copy_video and src_info.get("hdr") and not audio_only:
        cll, fall = hdr10_levels(video_in, Path(video_in).with_name("hdr_levels.json"))
        meta_in = ["-mastering_display:v", P3_D65_1000, "-content_light:v", f"{cll},{fall}"]  # INPUT options (before -i): attach HDR10 side data to the copied stream
        log(f"HDR10 metadata: mastering P3-D65 1000/0.0001 nits, MaxCLL {cll}, MaxFALL {fall}")
    inputs = [*meta_in, "-i", str(video_in)]
    idx = 1
    vchain, last = [], "0:v"
    for ov in overlays:
        inputs += ["-i", ov["file"]]
        s = float(ov["start"])
        vchain.append(f"[{idx}:v]setpts=PTS-STARTPTS+{s}/TB[o{idx}]")  # shift the overlay to start at its time on the timeline
        vchain.append(f"[{last}][o{idx}]overlay=eof_action=pass:format=auto[v{idx}]")
        last = f"v{idx}"
        idx += 1
    achain = ["[0:a]aresample=48000,aformat=channel_layouts=stereo[g]"]
    game = "g"
    mixes = []
    if narration:
        inputs += ["-i", str(narration)]
        achain.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,asplit=2[n1][n2]")  # n1 = sidechain key, n2 = goes into the mix
        achain.append(f"[{game}][n1]sidechaincompress=threshold={a['duck_threshold']}:ratio={a['duck_ratio']}"  # game audio ducks automatically while the narration plays
                      f":attack=15:release=400:makeup=1[gd]")
        game = "gd"
        mixes.append("n2")
        idx += 1
    if music:
        inputs += ["-stream_loop", "-1", "-i", str(music)]  # loop music forever; amix duration=first cuts it at the video end
        achain.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={music_db}dB[m]")
        mixes.append("m")
        idx += 1
    ins = "".join(f"[{x}]" for x in [game] + mixes)
    mix = f"{ins}amix=inputs={1 + len(mixes)}:duration=first:normalize=0"  # normalize=0: amix would otherwise halve every input
    target = f"I={a['loudness']}:TP={a['true_peak']}:LRA=11"
    # pass 1: measure loudness of the full mix (audio only, fast)
    r = ffmpeg(*inputs, "-filter_complex", ";".join(achain + [f"{mix},loudnorm={target}:print_format=json[aout]"]),  # pass 1: measure integrated loudness of the full mix
               "-map", "[aout]", "-f", "null", "-")
    m = json.loads(r.stderr[r.stderr.rindex("{"):r.stderr.rindex("}") + 1])  # loudnorm prints its JSON stats at the end of stderr
    # exact gain to the target loudness, then a true-peak limiter (with headroom for the AAC encoder).
    # The limiter lowers loudness on peaky gameplay audio, so measure the limited result and correct once.
    ceiling = 10 ** ((a["true_peak"] - a.get("limiter_headroom", 1.5)) / 20)   # extra room: AAC overshoots, more on gunfire

    def chain(g):
        """Audio filter chain: mix, gain g dB, then a true-peak limiter."""
        return (f"{mix},volume={g:.2f}dB,aresample=192000,"  # 4x oversampling so the limiter catches inter-sample (true) peaks
                f"alimiter=limit={ceiling:.4f}:attack=1:release=80:level=false,aresample=48000")

    gain = a["loudness"] - float(m["input_i"])  # static gain that would hit -14 LUFS exactly
    for _ in range(2):
        r = ffmpeg(*inputs, "-filter_complex", ";".join(achain + [chain(gain) + ",ebur128[aout]"]),
                   "-map", "[aout]", "-f", "null", "-")
        got = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)[-1])  # last 'I:' line = integrated loudness of the limited mix
        if abs(got - a["loudness"]) < 0.3:
            break
        gain += a["loudness"] - got  # the limiter cost some loudness: correct once and re-measure
    achain.append(chain(gain) + "[aout]")
    graph = ";".join(vchain + achain)
    vmap = f"[{last}]" if vchain else "0:v"
    vargs = video_encode_args(kind) if vchain else ["-c:v", "copy"]
    if not vchain and probe(video_in).get("codec") == "vp9" and cfg()["long"].get("fix_vp9_range", True):
        # PS5 VP9 frames carry color_range=1 (full) although the pixels are limited range (black ~64). VLC trusts the
        # container (looks right) but YouTube trusts the bitstream and squeezes the range again -> grey blacks, washed
        # colours. Rewrite only that header bit: pixels stay bit-identical (verified 2026-11-28).
        vargs += ["-bsf:v", "vp9_metadata=color_range=tv", "-color_range", "tv"]  # rewrite only the range bit in every VP9 frame header (pixels untouched)
    if not vchain:   # explicit container colour description, same as the stream (editors always write it)
        hdr = src_info.get("hdr")
        vargs += ["-color_primaries", "bt2020" if hdr else "bt709", "-color_trc", src_info.get("transfer") if hdr else "bt709",
                  "-colorspace", "bt2020nc" if hdr else "bt709"]
    if audio_only:  # just the full mix (e.g. the English track for YouTube multi-language audio)
        ffmpeg(*inputs, "-filter_complex", ";".join(achain), "-map", "[aout]", "-vn",
               "-c:a", aac_encoder(), "-b:a", "320k", str(out))
        log(f"exported audio -> {out}")
        return out
    ffmpeg(*inputs, "-filter_complex", graph, "-map", vmap, "-map", "[aout]",
           *vargs, "-c:a", aac_encoder(), "-b:a", "320k", "-movflags", "+faststart", "-shortest", str(out))
    log(f"exported -> {out}")
    return out


def export_check(out, source=None):
    """Delivery checklist (like a pro editor's export report) -> output/<name>_export_check.txt."""
    out = Path(out)
    ff, fp = cfg()["ffmpeg"], cfg()["ffprobe"]
    st = json.loads(subprocess.run([fp, "-v", "error", "-select_streams", "v:0", "-show_entries",
                                    "stream=codec_name,width,height,r_frame_rate,pix_fmt,color_range,color_space,color_transfer,"
                                    "color_primaries:stream_side_data", "-of", "json", str(out)],
                                   capture_output=True, text=True).stdout)["streams"][0]
    au = json.loads(subprocess.run([fp, "-v", "error", "-select_streams", "a:0", "-show_entries",
                                    "stream=codec_name,sample_rate,channels,bit_rate", "-of", "json", str(out)],
                                   capture_output=True, text=True).stdout)["streams"][0]
    side = {d.get("side_data_type"): d for d in st.get("side_data_list", [])}
    rng = None
    if st["codec_name"] == "vp9":
        tr = subprocess.run([ff, "-nostdin", "-loglevel", "debug", "-t", "0.05", "-i", str(out), "-map", "0:v:0", "-c", "copy",
                             "-bsf:v", "trace_headers", "-f", "null", "-"], capture_output=True, text=True).stderr  # dump parsed VP9 headers at debug level
        m = re.search(r" color_range\s+\d+ = (\d)", tr)  # the range bit YouTube actually reads (0 = limited)
        rng = m and m.group(1)
    lu = subprocess.run([ff, "-nostdin", "-i", str(out), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"],   # audio only: fast
                        capture_output=True, text=True).stderr
    lufs = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", lu)[-1]); peak = float(re.findall(r"Peak:\s+(-?[\d.]+) dBFS", lu)[-1])
    hdr = st.get("color_transfer") in ("smpte2084", "arib-std-b67")
    rows = [("Resolution", f"{st['width']}x{st['height']}", st["height"] >= 2160),
            ("Frame rate", st["r_frame_rate"], True),
            ("Codec / bit depth", f"{st['codec_name']} {st['pix_fmt']}", True),
            ("Colour tags", f"{st.get('color_primaries')} / {st.get('color_transfer')} / {st.get('color_space')} / {st.get('color_range')}",
             st.get("color_range") == "tv" and st.get("color_primaries") in ("bt2020", "bt709")),
            ("Range flag inside stream", {"0": "limited (correct)", "1": "FULL (YouTube will wash out!)"}.get(rng, "n/a"), rng in (None, "0"))]
    if hdr:
        md, cl = side.get("Mastering display metadata"), side.get("Content light level metadata")
        rows += [("HDR10 mastering display", "present" if md else "MISSING", bool(md)),
                 ("HDR10 MaxCLL / MaxFALL", f"{cl.get('max_content')} / {cl.get('max_average')} nits" if cl else "MISSING", bool(cl))]
    rows += [("Audio", f"{au['codec_name']} {au['sample_rate']} Hz {au['channels']}ch {int(au.get('bit_rate', 0)) // 1000} kbps", au["codec_name"] == "aac"),
             ("Loudness (YouTube -14)", f"{lufs:.1f} LUFS, peak {peak:.1f} dBFS", abs(lufs + 14) <= 0.5 and peak < -1.0)]
    if source:
        rows.append(("Picture vs recording", "stream-copied (no re-encode)" if st["codec_name"] == probe(source)["codec"] else "re-encoded", True))
    txt = "\n".join(f"{'PASS' if ok else 'FAIL'}  {k:26s} {v}" for k, v, ok in rows)
    path = out.with_name(out.stem.replace("_final", "") + "_export_check.txt")
    path.write_text(f"Export check: {out.name}\n\n{txt}\n")
    log(f"export check -> {path.name}\n{txt}")
    return all(ok for _, _, ok in rows)


def video_name(p):
    """Output base name: numbered video folders (<game>/<n>) -> "<game>_<n>", e.g. gta 6/2 -> gta-6_2."""
    d = p.dir
    base = f"{d.parent.name}_{d.name}" if d.name.isdigit() else d.name
    return base.replace(" ", "-")


def vo_paths(p, lang=None):
    """Narration script + output dir per language: en -> voiceover.json / vo, hi -> voiceover_hi.json / vo_hi."""
    if lang in (None, "en"):
        return p.path("voiceover.json"), p.path("vo")
    return p.path(f"voiceover_{lang}.json"), p.path(f"vo_{lang}")


def finish_long(proj_dir, music=None, lang=None, video=False):
    """Hindi (config long.video_lang) gets the full 4K video. Other languages get ONLY the audio-track file
    unless video=True (user rule: no English video unless explicitly asked)."""
    p = Project(proj_dir)
    src = assembled(p)
    if not src.exists():
        raise SystemExit("run cut first")
    overlays = p.load("overlays.json") if p.has("overlays.json") else []
    _, vo_dir = vo_paths(p, lang)
    nar = vo_dir / "narration.wav"
    if lang and not nar.exists():
        raise SystemExit(f"no {lang} narration yet: run ./vp voiceover {p.dir.name!r} --lang {lang}")
    nar = nar if nar.exists() else None
    name = video_name(p)
    suffix = f"_{lang}" if lang else ""
    if lang and lang != cfg()["long"].get("video_lang", "hi") and not video:  # non-Hindi language: audio track only, no second 4K render
        out = p.out / f"{name}_audio{suffix}.m4a"
        finish(src, out, "long", narration=nar, overlays=[], music=music, audio_only=True)
        if (vo_dir / "captions.srt").exists():
            (p.out / f"{name}{suffix}.srt").write_text((vo_dir / "captions.srt").read_text())
        return out
    out = p.out / f"{name}_final{suffix}.mp4"
    finish(src, out, "long", narration=nar, overlays=overlays, music=music)
    try:
        export_check(out, p.sources()[0] if p.sources() else None)
    except Exception as e:  # the check must never block a finished render
        log(f"export check skipped: {e}")
    if (vo_dir / "captions.srt").exists():
        (p.out / f"{name}{suffix}.srt").write_text((vo_dir / "captions.srt").read_text())
    if lang:  # full mix as a separate audio track (YouTube multi-language audio)
        ffmpeg("-i", out, "-vn", "-c:a", "copy", p.out / f"{name}_audio{suffix}.m4a")  # same mix as a separate file for YouTube multi-language audio
    return out


def thumbnails(proj_dir, n=6):
    """Pick visually busy, sharp frames from the final video as thumbnail candidates."""
    import cv2
    import numpy as np
    p = Project(proj_dir)
    vids = sorted(p.out.glob("*_final*.mp4"))
    if not vids:
        raise SystemExit("run finish first")
    vid = vids[0]
    dur = probe(vid)["duration"]
    td = p.out / "thumbs"
    td.mkdir(exist_ok=True)
    cands = []
    for k, t in enumerate(np.linspace(dur * 0.05, dur * 0.95, 40)):
        f = td / f"_c{k:02d}.jpg"
        ffmpeg("-ss", f"{t:.2f}", "-i", vid, "-frames:v", "1", "-q:v", "2", f, check=False)
        img = cv2.imread(str(f))
        if img is None:
            continue
        g = cv2.cvtColor(cv2.resize(img, (640, 360)), cv2.COLOR_BGR2GRAY)
        sharp = cv2.Laplacian(g, cv2.CV_64F).var()  # variance of the Laplacian = sharpness (blurry frames score low)
        sat = cv2.cvtColor(cv2.resize(img, (640, 360)), cv2.COLOR_BGR2HSV)[..., 1].mean()
        cands.append((sharp * (1 + sat / 128), t, f))
    cands.sort(reverse=True)
    keep, gap = [], dur / (n * 2)
    for c in cands:  # best frames, spread across the video
        if len(keep) < n and all(abs(c[1] - k[1]) >= gap for k in keep):
            keep.append(c)
    for i, (_, t, f) in enumerate(keep, 1):
        f.rename(td / f"thumb_{i}_{fmt_time(t).replace(':', '-')}.jpg")
    for c in cands:
        if c not in keep:
            c[2].unlink(missing_ok=True)
    log(f"{len(keep)} thumbnail candidates -> {td}")

"""Probe sources, detect HDR, build a joined 720p SDR proxy + 16 kHz audio for analysis."""
import shutil

from common import Project, cfg, even, ffmpeg, fmt_time, log, probe, to_sdr


def download(url, job_dir):
    """YouTube link -> source/ (only for videos you own or have rights to)."""
    p = Project(job_dir, kind="shorts")
    from common import run
    run(["yt-dlp", "-S", "res:2160,fps", "--merge-output-format", "mp4",
         "-o", str(p.raw / "%(title).80s.%(ext)s"), "--no-playlist", url])
    log("downloaded:", [s.name for s in p.sources()])
    return p


def ingest(proj_dir, force=False):
    """Step 1 of prep: probe every raw file, save media.json (with join offsets), make the 720p SDR proxy and a 16 kHz wav."""
    p = Project(proj_dir)
    srcs = p.sources()
    if not srcs:
        raise SystemExit(f"no video files in {p.raw}")
    infos, offset = [], 0.0
    for s in srcs:
        i = probe(s)
        i["offset"] = round(offset, 3)
        offset += i["duration"]
        infos.append(i)
        log(f"{s.name}: {i['width']}x{i['height']} {i['fps']}fps {fmt_time(i['duration'])} "
            f"{i['codec']} {'HDR(' + i['transfer'] + ')' if i['hdr'] else 'SDR'} audio x{i['audio_tracks']}")
    fps_set = {round(i["fps"]) for i in infos}
    if len(fps_set) > 1:
        log(f"WARNING: mixed frame rates {fps_set} — output will use the highest (capped by config)")
    media = {"sources": infos, "duration": round(offset, 3), "hdr": any(i["hdr"] for i in infos)}
    p.save("media.json", media)

    proxy = p.path("proxy.mp4")
    if force or not proxy.exists():
        pc = cfg()["proxy"]
        parts = []
        for n, i in enumerate(infos):
            h = pc["height"]
            w = even(i["width"] * h / i["height"])
            part = p.path(f"proxy_part{n:02d}.mp4")
            log(f"proxy {n + 1}/{len(infos)} ({'tonemapping HDR' if i['hdr'] else 'SDR'}) ...")
            ffmpeg("-i", i["path"], "-map", "0:v:0", "-map", "0:a:0?",  # '?' = audio map is optional (silent sources don't fail)
                   "-vf", f"fps={pc['fps']},{to_sdr(i, w, h)}",
                   "-c:v", "h264_videotoolbox", "-b:v", "4M",
                   "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", part)
            parts.append(part)
        if len(parts) == 1:
            shutil.move(parts[0], proxy)
        else:
            lst = p.path("proxy_parts.txt")
            lst.write_text("".join(f"file '{x.name}'\n" for x in parts))
            ffmpeg("-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", proxy)
            for x in parts:
                x.unlink()
            lst.unlink()
    wav = p.path("audio16k.wav")
    if force or not wav.exists():
        ffmpeg("-i", proxy, "-vn", "-ac", "1", "-ar", "16000", wav)
    log(f"ingest done: {len(infos)} file(s), total {fmt_time(media['duration'])}, HDR={media['hdr']}")
    return media

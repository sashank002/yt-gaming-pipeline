"""Render Remotion templates as transparent ProRes 4444 overlays."""
import json
import subprocess
import tempfile

from common import REMOTION, cfg, log


def render(composition, props, out):
    """Render a Remotion composition with props to a transparent ProRes 4444 .mov."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(props, f, ensure_ascii=False)
        props_file = f.name
    cmd = ["npx", "remotion", "render", "src/index.ts", composition, str(out),
           f"--props={props_file}", "--codec=prores", "--prores-profile=4444",
           "--pixel-format=yuva444p10le", "--image-format=png", "--log=error"]
    log(f"remotion: {composition} -> {out.name}")
    r = subprocess.run(cmd, cwd=REMOTION, capture_output=True, text=True)
    if r.returncode:
        log(r.stdout[-2000:], r.stderr[-3000:])
        raise SystemExit("remotion render failed")
    return out


def caption_style():
    """Caption style settings from config (font, size, colours)."""
    return dict(cfg()["captions"])


def short_overlay(out, duration, fps, words, hook=None, hook_seconds=2.5, progress=True, title=None):
    """Render the Shorts overlay (word captions, hook text, progress bar) as a transparent video."""
    c = cfg()["shorts"]
    props = {"width": c["width"], "height": c["height"], "fps": fps,
             "durationInFrames": max(1, int(round(duration * fps))),
             "words": words, "hook": hook, "hookSeconds": hook_seconds,
             "progress": progress, "style": caption_style()}
    return render("ShortOverlay", props, out)


def long_card(out, kind, text, sub=None, seconds=3.0, fps=60, width=3840, height=2160):
    """kind: chapter | title | subscribe"""
    props = {"width": width, "height": height, "fps": fps,
             "durationInFrames": int(seconds * fps), "kind": kind, "text": text, "sub": sub,
             "style": caption_style()}
    return render("LongCard", props, out)


def thumbnail(image, out, mission, title, tag="HINDI STORY", game="GTA 6", side="left", focus=0.6,
              accent="#FF4FA3", accent2="#FFB347", label="MISSION"):
    """Custom YouTube thumbnail (1280x720) from any image -> out (.jpg, kept under YouTube's 2 MB limit)."""
    import hashlib
    import shutil
    from pathlib import Path
    from common import ffmpeg
    image, out = Path(image), Path(out)
    pub = REMOTION / "public" / "thumbs"
    pub.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha1(str(image.resolve()).encode()).hexdigest()[:12] + ".jpg"
    # crop cinematic letterbox bars (black strips) so they don't show in the thumbnail
    import re
    from common import run, cfg as _cfg
    det = run([_cfg()["ffmpeg"], "-hide_banner", "-i", image, "-vf", "cropdetect=limit=24:round=2:reset=0",
               "-frames:v", "1", "-f", "null", "-"], check=False).stderr
    m = re.findall(r"crop=(\d+:\d+:\d+:\d+)", det)
    vf = ["-vf", f"crop={m[-1]}"] if m else []
    ffmpeg("-i", image, *vf, "-q:v", "1", pub / name)
    props = {"bg": f"thumbs/{name}", "mission": str(mission), "label": label, "title": title, "tag": tag, "game": game,
             "side": side, "focusX": focus, "accent": accent, "accent2": accent2}
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(props, f, ensure_ascii=False)
        props_file = f.name
    png = out.with_suffix(".png")
    r = subprocess.run(["npx", "remotion", "still", "src/index.ts", "Thumbnail", str(png),
                        f"--props={props_file}", "--log=error"], cwd=REMOTION, capture_output=True, text=True)
    if r.returncode:
        log(r.stdout[-2000:], r.stderr[-3000:])
        raise SystemExit("thumbnail render failed")
    ffmpeg("-i", png, "-q:v", "2", out.with_suffix(".jpg"))
    png.unlink()
    (pub / name).unlink(missing_ok=True)
    log(f"thumbnail -> {out.with_suffix('.jpg')}")
    return out.with_suffix(".jpg")


def edit_overlay(out, duration, fps, texts, accent="#FF4FA3"):
    """Text cards for music edits (see EditOverlay.tsx)."""
    c = cfg()["shorts"]
    props = {"width": c["width"], "height": c["height"], "fps": fps,
             "durationInFrames": max(1, int(round(duration * fps))), "texts": texts, "accent": accent}
    return render("EditOverlay", props, out)

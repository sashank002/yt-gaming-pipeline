"""Shared helpers: config, ffmpeg wrappers, project paths, HDR handling, timeline mapping."""
import json
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SHARED = ROOT / "shared"
REMOTION = SHARED / "remotion"
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}

_cfg = None


def cfg():
    """Load shared/config.yaml once and return it (cached)."""
    global _cfg
    if _cfg is None:
        _cfg = yaml.safe_load((SHARED / "config.yaml").read_text())
    return _cfg


def log(*a):
    """Print a message to stderr (keeps stdout clean for real output)."""
    print(*a, file=sys.stderr, flush=True)


def run(cmd, check=True):
    """Run a command; on failure print its error and stop the program (unless check=False)."""
    cmd = [str(c) for c in cmd]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if check and r.returncode != 0:
        log(r.stderr[-4000:])
        raise SystemExit(f"command failed: {' '.join(cmd[:8])} ...")
    return r


def ffmpeg(*args, check=True):
    """Run the ffmpeg-full binary from config with the usual flags (-y, no prompts)."""
    return run([cfg()["ffmpeg"], "-hide_banner", "-nostdin", "-y", *args], check=check)


def probe(path):
    """Read a video's info with ffprobe: duration, size, fps, codec, HDR or not, audio streams."""
    r = run([cfg()["ffprobe"], "-v", "error", "-print_format", "json",
             "-show_streams", "-show_format", path])
    d = json.loads(r.stdout)
    v = next(s for s in d["streams"] if s["codec_type"] == "video")
    audio = [s for s in d["streams"] if s["codec_type"] == "audio"]
    num, den = (int(x) for x in v.get("avg_frame_rate", "0/1").split("/"))
    fps = num / den if den else 30.0
    transfer = v.get("color_transfer")
    if transfer in (None, "unknown") and v.get("color_space", "").startswith("bt2020") \
            and "10" in (v.get("pix_fmt") or ""):
        transfer = "smpte2084"  # untagged 10-bit BT.2020 (PS5 HDR) -> assume PQ
    return {
        "path": str(path),
        "width": v["width"], "height": v["height"],
        "fps": round(fps, 3),
        "duration": float(d["format"].get("duration") or v.get("duration") or 0),
        "codec": v["codec_name"],
        "pix_fmt": v.get("pix_fmt"),
        "transfer": transfer, "primaries": v.get("color_primaries"),
        "hdr": transfer in ("smpte2084", "arib-std-b67"),
        "audio_tracks": len(audio),
    }


def even(x):
    """Round to the nearest even number (video sizes must be even)."""
    return int(round(x / 2) * 2)


def to_sdr(src, w, h):
    """Filter chain that scales to w x h and converts HDR (PQ/HLG) to SDR bt709 if needed."""
    if not src["hdr"]:
        return f"scale={w}:{h}:flags=lanczos:in_range=tv:out_range=tv,format=yuv420p"
    tin = src["transfer"]
    return (f"zscale=w={w}:h={h}:f=lanczos:tin={tin}:min=bt2020nc:pin=bt2020:rin=tv:t=linear:npl=100,"
            f"format=gbrpf32le,zscale=p=bt709,tonemap=tonemap={cfg()['tonemap']}:desat=0,"
            f"zscale=t=bt709:m=bt709:r=tv,format=yuv420p")


def sdr_only(src):
    """HDR->SDR conversion without scaling (use after a crop)."""
    if not src["hdr"]:
        return "scale=in_range=tv:out_range=tv,format=yuv420p"
    tin = src["transfer"]
    return (f"zscale=tin={tin}:min=bt2020nc:pin=bt2020:rin=tv:t=linear:npl=100,"
            f"format=gbrpf32le,zscale=p=bt709,tonemap=tonemap={cfg()['tonemap']}:desat=0,"
            f"zscale=t=bt709:m=bt709:r=tv,format=yuv420p")


def video_encode_args(kind):
    """ffmpeg video encoder flags for 'long' or 'shorts' (encoder, quality, SDR colour tags)."""
    c = cfg()[kind]
    enc = c.get("encoder", "h264_videotoolbox")
    # limited (tv) range like the PS5 source: without -color_range tv, videotoolbox tags the stream full range (yuvj),
    # and players then show the (still limited-range) pixels washed out
    tags = ["-color_range", "tv", "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
    if enc == "libx264":
        return ["-c:v", "libx264", "-preset", "slow", "-crf", str(c.get("x264_crf", 17)),
                "-pix_fmt", "yuv420p", *tags]
    return ["-c:v", enc, "-b:v", c["video_bitrate"], "-maxrate", c["video_bitrate"],
            "-pix_fmt", "yuv420p", "-profile:v", "high", *tags]


def fmt_time(t):
    """Seconds -> 'mm:ss.ss' (or 'h:mm:ss.ss' past an hour)."""
    t = max(0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}" if h else f"{int(m):02d}:{s:05.2f}"


def parse_time(s):
    """'1:02:03.5' | '12:04' | '734.2' -> seconds."""
    if isinstance(s, (int, float)):
        return float(s)
    parts = [float(p) for p in str(s).strip().split(":")]
    t = 0.0
    for p in parts:
        t = t * 60 + p
    return t


class Project:
    """A long-form project (raw/) or a shorts job (source/)."""

    def __init__(self, path, kind=None):
        """Find the project folder (long-form or shorts) and set raw/source, work/ and output/ paths."""
        p = Path(path)
        bases = [ROOT / "1-long-form" / "projects", ROOT / "2-shorts" / "jobs"]
        if kind == "shorts":  # numbered names like "gta 6/2" exist in both workflows
            bases.reverse()
        if not p.is_absolute() and not p.exists():
            for base in bases:
                if (base / path).exists():
                    p = base / path
                    break
        self.dir = p.resolve()
        self.kind = "shorts" if "2-shorts" in self.dir.parts else "long"
        self.raw = self.dir / ("source" if self.kind == "shorts" else "raw")
        self.work = self.dir / "work"
        self.out = self.dir / "output"
        for d in (self.raw, self.work, self.out):
            d.mkdir(parents=True, exist_ok=True)

    def path(self, name):
        """Path of a file inside work/."""
        return self.work / name

    def has(self, name):
        """True if the file exists in work/."""
        return (self.work / name).exists()

    def load(self, name):
        """Read a JSON file from work/."""
        return json.loads((self.work / name).read_text())

    def save(self, name, data):
        """Write data as JSON into work/."""
        (self.work / name).write_text(json.dumps(data, indent=2, ensure_ascii=False))

    def sources(self):
        """Video files in raw/ (or source/), sorted by name = join order."""
        return sorted(p for p in self.raw.iterdir()
                      if p.suffix.lower() in VIDEO_EXT and not p.name.startswith("."))

    def media(self):
        """media.json from ingest (stops with a hint if ingest hasn't run)."""
        if not self.has("media.json"):
            raise SystemExit(f"run ingest first: ./vp ingest {self.dir.name}")
        return self.load("media.json")


def split_range(media, start, end):
    """Map a range on the joined timeline to [(source, local_start, local_end), ...]."""
    pieces = []
    for s in media["sources"]:
        a, b = s["offset"], s["offset"] + s["duration"]
        lo, hi = max(start, a), min(end, b)
        if hi - lo > 0.01:
            pieces.append((s, lo - a, hi - a))
    return pieces

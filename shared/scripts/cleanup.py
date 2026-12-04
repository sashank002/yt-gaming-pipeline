"""After upload: keep only the final Hindi video in the video folder, move everything else to the Trash.

Default is a dry run (lists what would go + space freed). Only acts with confirm=True, which Claude passes
only after the user says the video is uploaded.
"""
import subprocess
from pathlib import Path

from common import Project, log


def _size(p):
    """Size in bytes of a file, or of everything inside a folder."""
    if p.is_file():
        return p.stat().st_size
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def _gb(n):
    """Readable size: '4.2 GB' or '350 MB'."""
    return f"{n / 1e9:.1f} GB" if n >= 1e8 else f"{n / 1e6:.0f} MB"


def _trash(p):
    """Move straight into ~/.Trash (no Finder permission needed); restorable until the Trash is emptied."""
    import shutil
    import time
    trash = Path.home() / ".Trash"
    dest = trash / p.name
    if dest.exists():  # same name already in the Trash -> add where it came from + time (+ counter) so it's unique
        ctx = "-".join(p.parent.parts[-2:]).replace(" ", "")
        base = f"{p.stem} ({ctx} {time.strftime('%H.%M.%S')})"
        dest, n = trash / f"{base}{p.suffix}", 2
        while dest.exists():
            dest, n = trash / f"{base} {n}{p.suffix}", n + 1
    try:
        shutil.move(str(p), str(dest))
    except OSError:
        r = subprocess.run(["osascript", "-e", f'tell application "Finder" to delete POSIX file "{p}"'],
                           capture_output=True, text=True)
        if r.returncode:
            raise SystemExit(f"could not move to Trash: {p}\n{r.stderr}")


def cleanup(proj_dir, confirm=False, keep_lang="hi"):
    """After upload: keep only the final Hindi video (renamed <game>_<n>.mp4), move everything else to the Trash. Dry run unless confirm=True."""
    p = Project(proj_dir)
    finals = sorted(p.out.glob(f"*_{keep_lang}.mp4")) or sorted(p.out.glob("*.mp4"))
    finals = [f for f in finals if "_audio_" not in f.name]
    if len(finals) != 1:
        raise SystemExit(f"expected exactly one final {keep_lang} video in {p.out}, found: {[f.name for f in finals]}")
    final = finals[0]
    from render import video_name
    keep_as = p.out / f"{video_name(p)}.mp4"          # e.g. gta-6_2.mp4

    # everything except the final video
    doomed = [x for x in p.out.iterdir() if x != final and x.name != ".DS_Store"]
    doomed += [d for d in (p.work, p.raw) if d.exists()]
    # original recordings hard-linked into raw/ (same file -> raw alone frees no space)
    if p.raw.exists():
        inodes = {f.stat().st_ino for f in p.raw.iterdir() if f.is_file()}  # inode = file identity; a hard link shares it
        import os
        from common import cfg
        rec_dirs = [Path(os.path.expanduser(d)) for d in (cfg().get("studio", {}) or {}).get("recordings", [])]
        for parent in {p.dir.parent, p.dir.parent.parent, *(d for d in rec_dirs if d.is_dir())}:  # + where the user drops recordings
            for f in parent.glob("*"):
                if f.is_file() and f.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm"} and f.stat().st_ino in inodes:  # the original recording = same inode as a raw/ file
                    doomed.append(f)
    # space is only freed when the last link to a file goes
    seen, total = set(), 0
    for d in doomed:
        for f in ([d] if d.is_file() else d.rglob("*")):
            if f.is_file() and f.stat().st_ino not in seen:  # count each physical file once (hard links share the space)
                seen.add(f.stat().st_ino)
                total += f.stat().st_size
    print(f"KEEP: {final.relative_to(p.dir)}" + (f"  (renamed to {keep_as.name})" if final != keep_as else ""))
    print("MOVE TO TRASH:")
    for d in doomed:
        print(f"  - {d}  ({_gb(_size(d))})")
    print(f"Frees about {_gb(total)} once the Trash is emptied.")
    if not confirm:
        print("\nDry run only. Nothing was changed.")
        return
    for d in doomed:
        _trash(d)
    if final != keep_as:
        final.rename(keep_as)
    log(f"cleanup done: only {keep_as} is left")

"""Contact sheets: grids of timestamped frames from the proxy so Claude can 'see' the video."""
import cv2
import numpy as np

from common import Project, ffmpeg, fmt_time, log

TW, TH, COLS, ROWS = 320, 180, 4, 4


def grab(proxy, t, out):
    """Save one small frame from the proxy at time t."""
    ffmpeg("-ss", f"{t:.2f}", "-i", proxy, "-frames:v", "1", "-vf", f"scale={TW}:{TH}", "-q:v", "4", out,
           check=False)


def sheets(proj_dir, every=None, start=0.0, end=None, at=None, name="sheet", source="proxy.mp4"):
    """Make contact sheets (grids of frames with timestamps) for a time range or a list of times -> work/sheets/."""
    p = Project(proj_dir)
    proxy = p.path(source)
    from common import probe
    dur = probe(proxy)["duration"]
    end = min(end or dur, dur - 0.05)
    if at:
        times = at
    else:
        every = every or max(2.0, (end - start) / 48)
        times = list(np.arange(start, end, every))
    tmp = p.path("_frames")
    tmp.mkdir(exist_ok=True)
    outdir = p.path("sheets")
    outdir.mkdir(exist_ok=True)
    per = COLS * ROWS
    paths = []
    for si in range(0, len(times), per):
        grid = np.zeros((ROWS * TH, COLS * TW, 3), np.uint8)
        for k, t in enumerate(times[si:si + per]):
            f = tmp / f"f{k}.jpg"
            grab(proxy, t, f)
            img = cv2.imread(str(f))
            if img is None:
                continue
            img = cv2.resize(img, (TW, TH))
            label = fmt_time(t)
            cv2.rectangle(img, (0, 0), (8 + 11 * len(label), 24), (0, 0, 0), -1)
            cv2.putText(img, label, (4, 17), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1, cv2.LINE_AA)
            r, c = divmod(k, COLS)
            grid[r * TH:(r + 1) * TH, c * TW:(c + 1) * TW] = img
        out = outdir / f"{name}_{si // per + 1:03d}.jpg"
        cv2.imwrite(str(out), grid, [cv2.IMWRITE_JPEG_QUALITY, 82])
        paths.append(out)
    for f in tmp.iterdir():
        f.unlink()
    tmp.rmdir()
    log(f"{len(paths)} sheet(s), {len(times)} frames -> {outdir}")
    for x in paths:
        print(x)
    return paths

"""Track a person (e.g. "the woman in the scene") and build a soft blur mask video for a time range.

Censor entry (cutlist.json): {"start": "4:38", "end": "7:20", "mode": "blur", "track": "female"}
  -> every frame: YOLO finds people, NudeNet finds female face/body parts; people containing those parts are
     blurred (Jason etc. stay sharp). Short detection gaps are held; boxes are padded and feathered.
Mask: work/masks/<start>_<end>.mp4 (960x540 gray, 10 fps, white = blur), aligned to the censor start.
"""
import subprocess

import cv2
import numpy as np

from common import ROOT, Project, cfg, fmt_time, log, parse_time

FEMALE = {"FACE_FEMALE", "FEMALE_BREAST_COVERED", "FEMALE_BREAST_EXPOSED",
          "FEMALE_GENITALIA_COVERED", "FEMALE_GENITALIA_EXPOSED"}
MW, MH, FPS = 960, 540, 10


def _overlap(a, b):
    """Overlap area of two boxes (x0, y0, x1, y1)."""
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    return max(0, x1 - x0) * max(0, y1 - y0)


def _hist(img):
    """Colour fingerprint of a person crop (hue/saturation/value histogram), used to tell people apart."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h = cv2.calcHist([hsv], [0, 1, 2], None, [18, 8, 6], [0, 180, 0, 256, 0, 256])  # hue/saturation/value histogram = the person's look (clothes, skin)
    return cv2.normalize(h, h, 1, 0, cv2.NORM_L1).flatten()


def _frame(p, t, W=1280, H=720):
    """One proxy frame at time t as an image array."""
    raw = subprocess.run([cfg()["ffmpeg"], "-hide_banner", "-nostdin", "-ss", f"{t:.2f}", "-i", str(p.path("proxy.mp4")),
                          "-frames:v", "1", "-vf", f"scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                         capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(H, W, 3)


def _ref_hists(p, yolo, refs, W=1280, H=720):
    """refs: [[time, x, y], ...] = a point on the person in that frame -> appearance histograms."""
    out = []
    for t, x, y in refs:
        img = _frame(p, parse_time(t))
        boxes = yolo(img, verbose=False, classes=[0], conf=0.2)[0].boxes.xyxy.tolist()
        px, py = x * W, y * H
        inside = [b for b in boxes if b[0] <= px <= b[2] and b[1] <= py <= b[3]]  # person boxes containing the example point
        pick = min(inside or boxes, key=lambda b: ((b[0] + b[2]) / 2 - px) ** 2 + ((b[1] + b[3]) / 2 - py) ** 2,
                   default=None)
        if pick:
            x0, y0, x1, y1 = (int(v) for v in pick)
            out.append(_hist(img[y0:y1, x0:x1]))
    return out


def detect(p, start, end, spec):
    """Per-frame list of boxes (normalized x0,y0,x1,y1) to blur.
    YOLO tracks every person (stable IDs within a shot). Each track's look (colour histogram of its crops) is
    compared with example frames of the person to blur (spec["target"]) and people to keep (spec["keep"]);
    a track closer to the target examples is blurred for its whole life."""
    from ultralytics import YOLO
    yolo = YOLO(str(ROOT / "shared/models/yolov8n.pt"))
    tgt, keep = _ref_hists(p, yolo, spec["target"]), _ref_hists(p, yolo, spec.get("keep", []))
    W, H = 1280, 720
    cmd = [cfg()["ffmpeg"], "-hide_banner", "-nostdin", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}",
           "-i", str(p.path("proxy.mp4")), "-an", "-vf", f"fps={FPS},scale={W}:{H}",
           "-pix_fmt", "bgr24", "-f", "rawvideo", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    per_frame, n = [], W * H * 3
    yolo2 = YOLO(str(ROOT / "shared/models/yolov8n.pt"))  # fresh model for tracking state
    while True:
        buf = proc.stdout.read(n)
        if len(buf) < n:
            break
        img = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
        res = yolo2.track(img, persist=True, classes=[0], conf=0.2, tracker="bytetrack.yaml", verbose=False)[0]  # class 0 = person; ByteTrack keeps IDs stable within a shot
        items = []
        if res.boxes.id is not None:
            for xyxy, tid in zip(res.boxes.xyxy.tolist(), res.boxes.id.int().tolist()):
                x0, y0, x1, y1 = (int(v) for v in xyxy)
                crop = img[max(0, y0):y1, max(0, x0):x1]
                sc = 0.0
                if crop.size > 100:
                    hh = _hist(crop)
                    st = max(cv2.compareHist(hh, r, cv2.HISTCMP_CORREL) for r in tgt)
                    sk = max((cv2.compareHist(hh, r, cv2.HISTCMP_CORREL) for r in keep), default=0)
                    sc = st - sk  # positive = looks more like the person to blur than the people to keep
                items.append((tid, (xyxy[0] / W, xyxy[1] / H, xyxy[2] / W, xyxy[3] / H), sc))
        per_frame.append(items)
        if len(per_frame) % 300 == 0:
            log(f"  tracked {fmt_time(start + len(per_frame) / FPS)}")
    proc.wait()
    # decide per moment: average this track's score over +-1s (IDs can jump across camera cuts)
    win = FPS
    out = []
    for i, items in enumerate(per_frame):
        keep_boxes = []
        for tid, box, _ in items:
            near = [sc for f in per_frame[max(0, i - win):i + win + 1] for t2, _, sc in f if t2 == tid]  # this track's scores within +-1 s
            if near and sum(near) / len(near) > 0.03:
                keep_boxes.append(box)
        out.append(keep_boxes)
    log(f"  person to blur found in {sum(1 for o in out if o)}/{len(out)} frames")
    return out



def build_mask(p, censor, hold=1.2, spread=0.15, pad=0.15):
    """Make (or reuse) the feathered mask video that blurs the tracked person for one censor -> work/masks/."""
    s, e = parse_time(censor["start"]), parse_time(censor["end"])
    out = p.path(f"masks/{s:.1f}_{e:.1f}.mp4")
    if out.exists():
        return out, s
    out.parent.mkdir(exist_ok=True)
    log(f"tracking person for blur {fmt_time(s)}–{fmt_time(e)} ...")
    frames = detect(p, s, e, censor["track"])
    # hold the last box through short detection gaps
    last, since, held = [], 99, []
    for f in frames:
        if f:
            last, since = f, 0
        else:
            since += 1
        held.append(f if f else (last if since <= hold * FPS else []))  # bridge short detection gaps with the last known box
    k = int(spread * FPS)
    proc = subprocess.Popen([cfg()["ffmpeg"], "-hide_banner", "-nostdin", "-y", "-f", "rawvideo", "-pix_fmt", "gray",
                             "-s", f"{MW}x{MH}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-crf", "12",
                             "-pix_fmt", "yuv420p", str(out)], stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    hit = 0
    for i in range(len(held)):
        m = np.zeros((MH, MW), np.uint8)
        for f in held[max(0, i - k):i + k + 1]:  # union over a small time window = no flicker, covers fast moves
            for x0, y0, x1, y1 in f:
                bw, bh = x1 - x0, y1 - y0
                X0, Y0 = int(max(0, x0 - pad * bw) * MW), int(max(0, y0 - pad * bh) * MH)
                X1, Y1 = int(min(1, x1 + pad * bw) * MW), int(min(1, y1 + pad * bh) * MH)
                cv2.rectangle(m, (X0, Y0), (X1, Y1), 255, -1)
        if m.any():
            hit += 1
            m = cv2.GaussianBlur(m, (0, 0), 9)  # feathered edge
        proc.stdin.write(m.tobytes())
    proc.stdin.close()
    proc.wait()
    log(f"mask: person blurred in {hit}/{len(held)} frames -> {out.name}")
    return out, s


def preview(p, censor, out_jpg, at):
    """Frames from the proxy with the mask applied (for checking before the 4K render)."""
    mask, s = build_mask(p, censor)
    tiles = []
    for t in at:
        fr = subprocess.run([cfg()["ffmpeg"], "-hide_banner", "-nostdin", "-ss", f"{t:.2f}", "-i", str(p.path("proxy.mp4")),
                             "-frames:v", "1", "-vf", "scale=640:360", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                            capture_output=True).stdout
        mk = subprocess.run([cfg()["ffmpeg"], "-hide_banner", "-nostdin", "-ss", f"{t - s:.2f}", "-i", str(mask),
                             "-frames:v", "1", "-vf", "scale=640:360", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                            capture_output=True).stdout
        img = np.frombuffer(fr, np.uint8).reshape(360, 640, 3)
        a = (np.frombuffer(mk, np.uint8).reshape(360, 640, 1) / 255.0) if len(mk) == 640 * 360 else 0
        bl = cv2.GaussianBlur(img, (0, 0), 14)
        mixed = (img * (1 - a) + bl * a).astype(np.uint8)  # preview: blend sharp and blurred through the mask
        cv2.putText(mixed, fmt_time(t), (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
        tiles.append(mixed)
    rows = [np.hstack(tiles[i:i + 4] + [np.zeros_like(tiles[0])] * (4 - len(tiles[i:i + 4]))) for i in range(0, len(tiles), 4)]
    cv2.imwrite(str(out_jpg), np.vstack(rows))
    return out_jpg

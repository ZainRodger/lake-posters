"""Listing video from the real print files: whole poster, slow zoom into a shoreline point, then the
four styles. 1080x1080, 30 fps, about 12 s, H.264.

    python -m lake_posters.video lake-winnipesaukee
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from . import photos
from .styles import ROOT, slug

OUT = ROOT / "output" / "video"
FPS, SIDE = 30, 1080
LAKE_RGB = (0x1E, 0x35, 0x54)  # Classic Navy lake color


def _world(lake: str) -> Image.Image:
    """The Classic Navy poster on the wall tone, framed like the first photo (poster 92% of height)."""
    p = photos._poster(lake, "Classic Navy")
    side = int(p.height / 0.92)
    w = Image.new("RGB", (side, side), photos.BG)
    photos._shadow_paste(w, p, ((side - p.width) // 2, (side - p.height) // 2), blur=60, offset=(0, 40))
    return w, ((side - p.width) // 2, (side - p.height) // 2), p


def _shore_point(p: Image.Image, window: int = 1100) -> tuple[int, int]:
    """A shoreline point of the named lake whose zoomed-in window is about 45% water (the rest land,
    roads and towns), preferring points near the middle of the map box."""
    a = np.asarray(p.reduce(4), dtype=np.int16)
    m = (np.abs(a - np.array(LAKE_RGB)).sum(axis=2) < 40)
    edge = m & ~(np.roll(m, 1, 0) & np.roll(m, -1, 0) & np.roll(m, 1, 1) & np.roll(m, -1, 1))
    ii = np.pad(m.astype(np.int32).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    h = window // 8  # half window in reduced pixels
    ys, xs = np.nonzero(edge)
    keep = (ys > h) & (ys < m.shape[0] - h) & (xs > h) & (xs < m.shape[1] - h)
    ys, xs = ys[keep], xs[keep]
    frac = (ii[ys + h, xs + h] - ii[ys - h, xs + h] - ii[ys + h, xs - h] + ii[ys - h, xs - h]) / (2 * h) ** 2
    cy, cx = a.shape[0] * (1.5 + 8) / 24, a.shape[1] / 2
    dist = np.hypot(ys - cy, xs - cx) / a.shape[1]
    i = int(np.argmin(np.abs(frac - 0.45) + 0.3 * dist))
    return int(xs[i] * 4), int(ys[i] * 4)


def _ease(t: float) -> float:
    return t * t * (3 - 2 * t)


def build(lake: str) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    dst = OUT / f"{lake}.mp4"
    world, (ox, oy), poster = _world(lake)
    sx, sy = _shore_point(poster)
    tx, ty = ox + sx, oy + sy
    full = world.width
    near = 1100  # source px shown at the end of the zoom (about 1:1 at 1080 px)
    flats = {s: photos.flat(lake, s).resize((SIDE, SIDE), Image.LANCZOS) for s in photos.STYLES}

    frames = []
    def cam(t):  # t in [0,1]: zoom from the whole poster to the shoreline window
        e = _ease(t)
        size = full * (near / full) ** e
        cx = full / 2 + (tx - full / 2) * e
        cy = full / 2 + (ty - full / 2) * e
        x0 = min(max(cx - size / 2, 0), full - size)
        y0 = min(max(cy - size / 2, 0), full - size)
        return world.resize((SIDE, SIDE), Image.BICUBIC, box=(x0, y0, x0 + size, y0 + size))

    whole = cam(0)
    frames += [whole] * int(1.5 * FPS)                       # 1.5 s whole poster
    n = int(4.0 * FPS)
    frames += [cam(i / (n - 1)) for i in range(n)]          # 4 s slow zoom
    end = frames[-1]
    frames += [end] * int(1.0 * FPS)                         # 1 s hold on the shoreline
    seq = [end] + [flats[s] for s in photos.STYLES]
    hold, fade = int(1.0 * FPS), int(0.35 * FPS)
    for a, b in zip(seq, seq[1:]):                            # crossfade into each style
        frames += [Image.blend(a, b, (i + 1) / fade) for i in range(fade)]
        frames += [b] * hold
    proc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                             "-s", f"{SIDE}x{SIDE}", "-r", str(FPS), "-i", "-", "-an", "-c:v", "libx264",
                             "-preset", "slow", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                             str(dst)], stdin=subprocess.PIPE)
    for f in frames:
        proc.stdin.write(f.convert("RGB").tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg failed")
    return dst


if __name__ == "__main__":
    for lk in sys.argv[1:]:
        print(build(lk))


def upload(lake: str) -> dict:
    """Attach the video to the live listing (Etsy allows one video per listing). Touches nothing else."""
    from . import etsy
    from .publish import SHOP, load_state, save_state
    st = load_state()
    rec = st[lake]
    lid = rec["listing_id"]
    have = etsy.call("GET", f"/listings/{lid}/videos")["results"]
    if have:
        return {"status": "already has a video", "video_id": have[0]["video_id"]}
    src = OUT / f"{lake}.mp4"
    res = etsy.call("POST", f"/shops/{SHOP['shop_id']}/listings/{lid}/videos",
                    files={"video": (src.name, src.read_bytes(), "video/mp4")}, data={"name": src.name})
    rec["video_id"] = res.get("video_id")
    save_state(st)
    return {"status": "uploaded", "video_id": res.get("video_id"), "state": res.get("video_state")}


def replace(lake: str) -> dict:
    """Swap the listing video for a fresh one: upload the new video, confirm it, then delete the old ones."""
    from . import etsy
    from .publish import SHOP, load_state
    lid = load_state()[lake]["listing_id"]
    sid = SHOP["shop_id"]
    old = [v["video_id"] for v in etsy.call("GET", f"/listings/{lid}/videos")["results"]]
    src = OUT / f"{lake}.mp4"
    new = etsy.call("POST", f"/shops/{sid}/listings/{lid}/videos",
                    files={"video": (src.name, src.read_bytes(), "video/mp4")}, data={"name": src.name})["video_id"]
    now = {v["video_id"]: v for v in etsy.call("GET", f"/listings/{lid}/videos")["results"]}
    if new not in now:
        raise RuntimeError(f"{lake}: new video not on the listing; old one left in place")
    for v in old:
        if v != new:
            etsy.call("DELETE", f"/shops/{sid}/listings/{lid}/videos/{v}")
    left = [(v["video_id"], v["video_state"]) for v in etsy.call("GET", f"/listings/{lid}/videos")["results"]]
    return {"lake": lake, "videos": left, "new": new}

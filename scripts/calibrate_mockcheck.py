"""Check mockcheck thresholds on synthetic mockups: honest ones must pass, altered ones must fail.

    python scripts/calibrate_mockcheck.py output/torch-lake/torch-lake_pine_18x24.png ...
"""
import random
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lake_posters.mockcheck import _regions, check_mockup, text_lines  # noqa: E402

rng = random.Random(3)


def fake_photo(art: Image.Image, seed: int) -> Image.Image:
    r = random.Random(seed)
    W, H = 2720, 1813
    bg = np.zeros((H, W, 3), np.float32)
    base = np.array([r.uniform(120, 220) for _ in range(3)])
    yy, xx = np.mgrid[0:H, 0:W]
    bg[:] = base * (0.8 + 0.3 * xx[..., None] / W)
    bg += np.random.default_rng(seed).normal(0, 6, bg.shape)
    ph = r.randint(800, 1300)
    pw = int(ph * 0.75)
    a = art.convert("RGB").resize((pw, ph), Image.LANCZOS)
    mat = int(ph * 0.06)
    framed = Image.new("RGB", (pw + 2 * mat + 24, ph + 2 * mat + 24), (150, 110, 70))
    framed.paste(Image.new("RGB", (pw + 2 * mat, ph + 2 * mat), (245, 243, 238)), (12, 12))
    framed.paste(a, (12 + mat, 12 + mat))
    fw, fh = framed.size
    x0, y0 = r.randint(100, W - fw - 100), r.randint(40, max(41, H - fh - 40))
    j = lambda: r.uniform(-0.025, 0.025) * fh  # noqa: E731
    src = np.float32([[0, 0], [fw, 0], [fw, fh], [0, fh]])
    dst = np.float32([[x0 + j(), y0 + j()], [x0 + fw + j(), y0 + j()], [x0 + fw + j(), y0 + fh + j()], [x0 + j(), y0 + fh + j()]])
    M = cv2.getPerspectiveTransform(src, dst)
    fr = np.asarray(framed, np.float32)
    warped = cv2.warpPerspective(fr, M, (W, H))
    m = cv2.warpPerspective(np.ones(fr.shape[:2], np.float32), M, (W, H))[..., None]
    img = bg * (1 - m) + warped * m
    img *= (0.75 + 0.35 * (xx / W))[..., None] * np.array([r.uniform(0.9, 1.1) for _ in range(3)])
    glare = np.zeros((H, W), np.float32)
    cv2.ellipse(glare, (r.randint(0, W), r.randint(0, H)), (300, 120), r.uniform(0, 180), 0, 360, 1.0, -1)
    img += cv2.GaussianBlur(glare, (0, 0), 80)[..., None] * 40
    out = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.8))
    import io
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=85)
    return Image.open(buf)


def alter(art: Image.Image, kind: str) -> Image.Image:
    a = art.convert("RGB").resize((1200, 1600), Image.LANCZOS)
    arr = np.asarray(a).copy()
    map_box, title_box = _regions()
    h, w = arr.shape[:2]
    tx0, ty0, tx1, ty1 = (int(title_box[0] * w), int(title_box[1] * h), int(title_box[2] * w), int(title_box[3] * h))
    mx0, my0, mx1, my1 = (int(map_box[0] * w), int(map_box[1] * h), int(map_box[2] * w), int(map_box[3] * h))
    if kind == "letter":
        # swap one letter of the lake name for the letter two places to its left
        gray = np.asarray(a.convert("L"), np.float32)
        top, bot = max(text_lines(gray, title_box), key=lambda t: t[1] - t[0])
        lh = bot - top
        band = np.abs(gray[top:bot] - np.median(gray[top:bot])).max(axis=0) > 40
        cols = np.where(band)[0]
        lw = int(lh * 0.75)
        cx = cols[0] + lw  # second letter: always a letter, never the space
        arr[top - 2:bot + 2, cx:cx + lw] = arr[top - 2:bot + 2, cx + 2 * lw:cx + 3 * lw]
    elif kind == "drop_line":
        # erase the smallest text line (the coordinates) entirely
        gray = np.asarray(a.convert("L"), np.float32)
        top, bot = min(text_lines(gray, title_box), key=lambda t: t[1] - t[0])
        arr[top - 3:bot + 3, tx0:tx1] = arr[ty1 - 5, tx0 + 5]
    elif kind == "shoreline":
        sub = arr[my0:my1, mx0:mx1].astype(np.float32)
        hh, ww = sub.shape[:2]
        yy, xx = np.mgrid[0:hh, 0:ww].astype(np.float32)
        mapx = xx + 10 * np.sin(yy / 35)
        mapy = yy + 10 * np.sin(xx / 45)
        arr[my0:my1, mx0:mx1] = cv2.remap(sub, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT).astype(np.uint8)
    elif kind == "simplified":
        arr[my0:my1, mx0:mx1] = cv2.medianBlur(arr[my0:my1, mx0:mx1], 15)
    elif kind == "mirrored":
        arr[my0:my1, mx0:mx1] = arr[my0:my1, mx0:mx1][:, ::-1]
    out = Image.fromarray(arr)
    out.save(f"/tmp/claude-0/s/246766831281/scratchpad/alter_{kind}.png")
    return out


if __name__ == "__main__":
    posters = [Path(p) for p in sys.argv[1:]]
    results = {"honest": [], "letter": [], "drop_line": [], "shoreline": [], "simplified": [], "mirrored": []}
    for i, p in enumerate(posters):
        art = Image.open(p)
        for k in results:
            for s in range(3):
                src = art if k == "honest" else alter(art, k)
                ok, rep = check_mockup(art, fake_photo(src, seed=100 * i + s))
                results[k].append(ok)
                print(f"{p.stem:42s} {k:10s} {'PASS' if ok else 'fail'}  {rep.get('summary') or rep.get('reason')}")
    print()
    for k, v in results.items():
        print(f"{k:10s} passed {sum(v)}/{len(v)}  (want {'all' if k == 'honest' else 'none'})")

"""Check that a mockup photo shows the poster unchanged.

1. Find the poster in the photo (SIFT features + RANSAC homography). No match -> reject.
2. Warp the photo's poster region back to a flat poster and compare it with the original at the
   resolution the photo actually shows it, after removing lighting and color differences
   (local contrast normalisation).
3. Score small tiles separately so one changed letter or a reshaped shoreline can't hide inside
   an average: every title tile must match, and nearly every map tile must match.
"""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image

from .styles import load_styles

REF_W, REF_H = 1200, 1600
# Thresholds (correlation of local structure, 1 = identical). Calibrated with
# scripts/calibrate_mockcheck.py on synthetic real-vs-altered pairs.
TEXT_MISMATCH_MAX = 0.40  # big lines: share of a letter's ink with no counterpart within 1 px
TEXT_PROFILE_MAX = 0.40  # big lines: per-letter column ink profile difference
SMALL_TEXT_PX = 12     # shorter lines (state, coordinates) are too small to compare letter by letter;
INK_RATIO_MIN = 0.50   # they must still be there with similar ink. The vision check reads them.
MAP_P05 = 0.15          # shape correlation; warped/mirrored maps score below 0
MAP_DETAIL_MIN = 0.46   # map fine detail relative to the title's (catches simplified/redrawn maps)
MAP_EDGE_STD = 4.0    # only map tiles with real edges count (not paper grain)
MIN_INLIERS = 25
MIN_AREA_FRAC = 0.04


def _regions():
    L = next(iter(load_styles().values()))["layout"]
    W, H = 18.0, 24.0
    mx = L["margin_side"] / W
    map_box = (mx, L["margin_top"] / H, 1 - mx, 1 - L["map_bottom"] / H)          # x0,y0,x1,y1 (top-left origin)
    title_box = (mx, 1 - (L["map_bottom"] - 0.25) / H, 1 - mx, 1 - (L["credit_y"] + 0.25) / H)
    return map_box, title_box


def _gray(img: Image.Image, size=None) -> np.ndarray:
    g = img.convert("L")
    if size:
        g = g.resize(size, Image.LANCZOS)
    return np.asarray(g, dtype=np.float32)


def _local_norm(x: np.ndarray, sigma: float) -> tuple[np.ndarray, np.ndarray]:
    hp = x - cv2.GaussianBlur(x, (0, 0), sigma)
    sd = np.sqrt(cv2.GaussianBlur(hp * hp, (0, 0), sigma)) + 2.0
    return hp / sd, hp


def _tile_scores(ref, warped, box, tiles_x, min_std):
    """Correlation per tile, keeping only the most detailed tiles (roads, shorelines)."""
    h, w = ref.shape
    x0, y0, x1, y1 = int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)
    ts = max(8, (x1 - x0) // tiles_x)
    sig = max(1.5, ts / 10)
    rn, rhp = _local_norm(ref, sig)
    wn, _ = _local_norm(warped, sig)
    tiles = []
    for y in range(y0, y1 - ts // 2, ts):
        for x in range(x0, x1 - ts // 2, ts):
            detail = rhp[y:y + ts, x:x + ts].std()
            if detail < min_std:
                continue  # plain paper or flat water: nothing to compare
            a = rn[y:y + ts, x:x + ts].ravel()
            b = wn[y:y + ts, x:x + ts].ravel()
            a, b = a - a.mean(), b - b.mean()
            tiles.append((detail, float((a @ b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-6))))
    tiles.sort(reverse=True)
    return [c for _, c in tiles[: max(4, int(len(tiles) * 0.6))]]


def text_lines(ref: np.ndarray, box) -> list[tuple[int, int]]:
    """(top, bottom) rows of each text line inside box, from the reference poster."""
    h, w = ref.shape
    x0, y0, x1, y1 = int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)
    hp = np.abs(ref[y0:y1, x0:x1] - cv2.GaussianBlur(ref[y0:y1, x0:x1], (0, 0), 3))
    prof = np.percentile(hp, 97, axis=1)  # short lines (the coordinates) vanish in a full-width mean
    base = float(np.median(prof))  # paper texture adds a roughly even floor; most rows hold no text
    on = prof > base + max(1.0, (prof.max() - base) * 0.08)
    lines, start = [], None
    for i, v in enumerate(list(on) + [False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            if i - start >= 3:  # thinner bands are paper texture (e.g. linen weave), not text
                lines.append((y0 + start, y0 + i))
            start = None
    return lines


def _ink(band: np.ndarray, polarity: int, paper: float, ink: float) -> np.ndarray:
    return ((band - paper) * polarity) > 0.5 * abs(ink - paper)


def _line_mismatch(ref, warped, top, bot, box) -> tuple[float, float]:
    """Two per-letter scores, worst window of the line, 0 = identical:
    stray: share of ink with no counterpart nearby in the other image;
    profile: difference of the column ink profiles (catches a letter replaced by a similar-width one,
    whose strokes fall inside the stray tolerance in narrow fonts)."""
    h, w = ref.shape
    x0, x1 = int(box[0] * w), int(box[2] * w)
    lh = bot - top
    pad = max(2, lh // 4)
    r = ref[max(0, top - pad):bot + pad, x0:x1]
    q = warped[max(0, top - pad):bot + pad, x0:x1]
    paper_r = float(np.median(r))
    pol = 1 if np.percentile(r, 99) - paper_r > paper_r - np.percentile(r, 1) else -1
    ink_r = float(np.percentile(r, 99 if pol > 0 else 1))
    paper_q = float(np.median(q))
    ink_q = float(np.percentile(q, 99 if pol > 0 else 1))
    mr, mq = _ink(r, pol, paper_r, ink_r), _ink(q, pol, paper_q, ink_q)
    r_tol = max(1, round(lh / 14))  # alignment/blur tolerance scales with letter size
    k = np.ones((2 * r_tol + 1, 2 * r_tol + 1), np.uint8)
    near_r = cv2.dilate(mr.astype(np.uint8), k).astype(bool)
    near_q = cv2.dilate(mq.astype(np.uint8), k).astype(bool)
    stray = (mr & ~near_q) | (mq & ~near_r)
    ink = mr | mq
    soft_r = np.clip((r - paper_r) * pol / (abs(ink_r - paper_r) + 1e-6), 0, 1).sum(axis=0)
    soft_q = np.clip((q - paper_q) * pol / (abs(ink_q - paper_q) + 1e-6), 0, 1).sum(axis=0)
    kern = np.ones(2 * r_tol + 1) / (2 * r_tol + 1)
    pr, pq = np.convolve(soft_r, kern, "same"), np.convolve(soft_q, kern, "same")
    win = max(4, int(lh * 0.7))
    worst, worst_p = 0.0, 0.0
    for x in range(0, stray.shape[1] - win // 2, max(2, win // 2)):
        n = ink[:, x:x + win].sum()
        if n > win * lh * 0.05:
            worst = max(worst, float(stray[:, x:x + win].sum() / n))
            a, b = pr[x:x + win], pq[x:x + win]
            worst_p = max(worst_p, float(np.abs(a - b).sum() / (a.sum() + b.sum() + 1e-6)))
    return worst, worst_p


def _detail(x, y0, y1, x0, x1):
    b = x[y0:y1, x0:x1]
    return float(np.abs(b - cv2.GaussianBlur(b, (0, 0), 1.5)).mean())


def locate(art: Image.Image, mock: Image.Image) -> tuple[np.ndarray | None, int, str]:
    """Homography from the poster (at REF_W x REF_H) into the photo, its inlier count, or a reason."""
    ref = _gray(art, (REF_W, REF_H))
    mk = _gray(mock)
    sift = cv2.SIFT_create(nfeatures=6000)
    k1, d1 = sift.detectAndCompute(ref.astype(np.uint8), None)
    k2, d2 = sift.detectAndCompute(mk.astype(np.uint8), None)
    if d1 is None or d2 is None:
        return None, 0, "no features"
    good = [m for m, n in (p for p in cv2.BFMatcher().knnMatch(d1, d2, k=2) if len(p) == 2)
            if m.distance < 0.75 * n.distance]
    if len(good) < MIN_INLIERS:
        return None, 0, f"print not found in photo ({len(good)} matches)"
    src = np.float32([k1[m.queryIdx].pt for m in good])
    dst = np.float32([k2[m.trainIdx].pt for m in good])
    H, mask = cv2.findHomography(src, dst, cv2.RANSAC, 4.0)
    inliers = int(mask.sum()) if mask is not None else 0
    if H is None or inliers < MIN_INLIERS:
        return None, inliers, f"print not found reliably ({inliers} inliers)"
    return H, inliers, ""


def composite(art: Image.Image, mock: Image.Image, H: np.ndarray | None = None) -> Image.Image:
    """Put the real poster pixels back into the photo where the generated print is, keeping the
    photo's lighting (a smooth per-channel shading map). The map and text are then exactly as
    rendered, whatever the image model did to small details like the coordinates."""
    if H is None:
        H, _, why = locate(art, mock)
        if H is None:
            raise ValueError(why)
    photo = np.asarray(mock.convert("RGB"), np.float32)
    ph, pw = photo.shape[:2]
    corners = cv2.perspectiveTransform(np.float32([[0, 0], [REF_W, 0], [REF_W, REF_H], [0, REF_H]])[None], H)[0]
    shown_h = max(np.linalg.norm(corners[3] - corners[0]), np.linalg.norm(corners[2] - corners[1]))
    # Downsample the poster to about twice its size in the photo first, so the warp doesn't alias.
    k = min(1.0, 2 * shown_h / art.height)
    src = art.convert("RGB").resize((max(1, round(art.width * k)), max(1, round(art.height * k))), Image.LANCZOS)
    S = np.diag([REF_W / src.width, REF_H / src.height, 1.0])
    Hs = H @ S
    warped = cv2.warpPerspective(np.asarray(src, np.float32), Hs, (pw, ph), flags=cv2.INTER_AREA
                                 if k < 0.5 else cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    mask = cv2.warpPerspective(np.ones(src.size[::-1], np.float32), Hs, (pw, ph), flags=cv2.INTER_LINEAR)
    mask = cv2.erode(mask, np.ones((3, 3), np.uint8))
    sigma = max(3.0, shown_h / 40)
    shade = (cv2.GaussianBlur(photo * mask[..., None], (0, 0), sigma) /
             (cv2.GaussianBlur(warped * mask[..., None], (0, 0), sigma) + 1e-3))
    shade = np.clip(np.nan_to_num(shade, nan=1.0), 0.3, 2.0)
    lit = np.clip(warped * shade, 0, 255)
    # Match the photo's softness so the print doesn't look pasted on.
    lit = cv2.GaussianBlur(lit, (0, 0), 0.35)
    a = cv2.GaussianBlur(mask, (0, 0), 0.7)[..., None]
    out = photo * (1 - a) + lit * a
    return Image.fromarray(out.round().astype(np.uint8))


def check_mockup(art: Image.Image, mock: Image.Image) -> tuple[bool, dict]:
    ref = _gray(art, (REF_W, REF_H))
    mk = _gray(mock)
    H, inliers, why = locate(art, mock)
    if H is None:
        return False, {"reason": why, "summary": ""}

    corners = cv2.perspectiveTransform(np.float32([[0, 0], [REF_W, 0], [REF_W, REF_H], [0, REF_H]])[None], H)[0]
    area = cv2.contourArea(corners)
    frac = area / (mk.shape[0] * mk.shape[1])
    if not cv2.isContourConvex(corners.astype(np.float32)) or frac < MIN_AREA_FRAC:
        return False, {"reason": f"print too small or distorted (covers {frac:.1%} of photo)", "summary": ""}

    # Compare at the resolution the photo really shows, so honest blur isn't penalised.
    s = min(1.0, float(np.sqrt(area / (REF_W * REF_H))))
    size = (max(200, int(REF_W * s)), max(267, int(REF_H * s)))
    warped = cv2.warpPerspective(mk, np.linalg.inv(H), (REF_W, REF_H), flags=cv2.INTER_AREA)
    ref_s = cv2.resize(ref, size, interpolation=cv2.INTER_AREA)
    warped_s = cv2.resize(warped, size, interpolation=cv2.INTER_AREA)

    map_box, title_box = _regions()
    mapt = _tile_scores(ref_s, warped_s, map_box, 10, MAP_EDGE_STD)
    lines = []
    found = text_lines(ref_s, title_box)
    ink = {}
    for top, bot in found:
        pad = max(2, (bot - top) // 4)
        r = ref_s[top - pad:bot + pad]
        w_ = warped_s[top - pad:bot + pad]
        hr = np.abs(r - cv2.GaussianBlur(r, (0, 0), 2)).mean()
        hw = np.abs(w_ - cv2.GaussianBlur(w_, (0, 0), 2)).mean()
        ink[(top, bot)] = hw / (hr + 1e-6)
    big_lines = [ln for ln in found if ln[1] - ln[0] >= SMALL_TEXT_PX]
    # Ink is relative to the big lines, which absorbs overall blur and contrast of the photo.
    norm = np.median([ink[ln] for ln in big_lines]) if big_lines else 1.0
    for top, bot in found:
        big = bot - top >= SMALL_TEXT_PX
        entry = {"rows": [top, bot], "big": big, "ink": round(float(ink[(top, bot)] / norm), 3)}
        if big:
            mis, prof = _line_mismatch(ref_s, warped_s, top, bot, title_box)
            entry["mismatch"], entry["profile"] = round(mis, 3), round(prof, 3)
            entry["ok"] = mis <= TEXT_MISMATCH_MAX and prof <= TEXT_PROFILE_MAX
        else:
            entry["ok"] = entry["ink"] >= INK_RATIO_MIN
        lines.append(entry)
    hh, ww = ref_s.shape
    mx0, my0, mx1, my1 = int(map_box[0] * ww), int(map_box[1] * hh), int(map_box[2] * ww), int(map_box[3] * hh)
    map_detail = (_detail(warped_s, my0, my1, mx0, mx1) / (_detail(ref_s, my0, my1, mx0, mx1) + 1e-6)) / (norm + 1e-6)
    rep = {
        "inliers": inliers, "print_area_frac": round(frac, 3), "compare_px": list(size),
        "text_lines": lines,
        "map_tiles": len(mapt), "map_p05": round(float(np.percentile(mapt, 5)), 3) if mapt else None,
        "map_median": round(float(np.median(mapt)), 3) if mapt else None,
        "map_detail": round(float(map_detail), 3),
    }
    big_mis = max((ln["mismatch"] for ln in lines if ln["big"]), default=None)
    prof_max = max((ln["profile"] for ln in lines if ln["big"]), default=None)
    ink_min = min((ln["ink"] for ln in lines if not ln["big"]), default=None)
    rep["summary"] = (f"title_mismatch={big_mis} title_profile={prof_max} small_ink={ink_min} map_p05={rep['map_p05']} "
                      f"map_detail={rep['map_detail']} inliers={inliers} area={frac:.0%}")
    if not any(ln["big"] for ln in lines) or not mapt:
        rep["reason"] = f"could not compare title or map ({rep['summary']})"
        return False, rep
    if not all(ln["ok"] for ln in lines):
        rep["reason"] = f"text looks changed ({rep['summary']})"
        return False, rep
    if rep["map_p05"] < MAP_P05 or rep["map_detail"] < MAP_DETAIL_MIN:
        rep["reason"] = f"map looks changed ({rep['summary']})"
        return False, rep
    return True, rep

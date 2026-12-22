"""Listing photos made locally from the rendered posters (no AI): hero, 100% detail, size comparison,
bare unframed print and one flat image per style. The one room photo is the Gemini pine-cabin mockup.

    python -m lake_posters.photos lake-winnipesaukee      # writes output/photos/<lake>/
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .styles import FONT_DIR, ROOT, slug

OUTPUT = ROOT / "output"
PHOTOS = OUTPUT / "photos"
STYLES = ["Classic Navy", "Sandbar", "Pine", "Sunset"]
LEAD = "Classic Navy"
BG = (233, 230, 224)        # warm light wall
TABLE = (214, 200, 180)     # light oak tone for the unframed shot
INK = (52, 52, 52)
SIDE = 3000                 # square photos (Etsy thumbnails crop toward square)


def _poster(lake: str, style: str, size: str = "18x24") -> Image.Image:
    return Image.open(OUTPUT / lake / f"{lake}_{slug(style)}_{size}.png").convert("RGB")


def _font(px: int, weight: int = 500) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_DIR / f"montserrat-{weight}-normal.ttf"), px)


def _shadow_paste(canvas: Image.Image, art: Image.Image, xy: tuple[int, int], blur: int = 28, offset=(0, 18),
                  alpha: int = 90) -> None:
    sh = Image.new("L", (art.width + 4 * blur, art.height + 4 * blur), 0)
    ImageDraw.Draw(sh).rectangle((2 * blur, 2 * blur, 2 * blur + art.width, 2 * blur + art.height), fill=alpha)
    sh = sh.filter(ImageFilter.GaussianBlur(blur))
    canvas.paste((0, 0, 0), (xy[0] - 2 * blur + offset[0], xy[1] - 2 * blur + offset[1]), sh)
    canvas.paste(art, xy)


def _caption(canvas: Image.Image, text: str, y: int, px: int = 54) -> None:
    d = ImageDraw.Draw(canvas)
    f = _font(px)
    w = d.textlength(text, font=f)
    d.text(((canvas.width - w) / 2, y), text, font=f, fill=INK)


def hero(lake: str) -> Image.Image:
    """The poster filling ~92% of the photo height on a plain wall tone."""
    c = Image.new("RGB", (SIDE, SIDE), BG)
    h = int(SIDE * 0.92)
    art = _poster(lake, LEAD).resize((h * 3 // 4, h), Image.LANCZOS)
    _shadow_paste(c, art, ((SIDE - art.width) // 2, (SIDE - h) // 2))
    return c


def detail(lake: str) -> Image.Image:
    """A 100% crop (1 print pixel = 1 photo pixel, 300 DPI) from the middle of the map."""
    p = _poster(lake, LEAD)
    cx, cy = p.width // 2, int(300 * (1.5 + 8))   # map box runs 1.5 in to 17.5 in from the top
    half = SIDE // 2
    crop = p.crop((cx - half, cy - half, cx + half, cy + half))
    d = ImageDraw.Draw(crop)
    label = "Actual print detail, 100% at 300 DPI"
    f = _font(52)
    w = d.textlength(label, font=f)
    d.rounded_rectangle(((SIDE - w) / 2 - 36, SIDE - 150, (SIDE + w) / 2 + 36, SIDE - 60), 18, fill=(255, 255, 255))
    d.text(((SIDE - w) / 2, SIDE - 140), label, font=f, fill=INK)
    return crop


def sizes(lake: str) -> Image.Image:
    """12x16 and 18x24 side by side, to scale (1 in = 100 px)."""
    c = Image.new("RGB", (SIDE, SIDE), BG)
    ppi = 100
    a = _poster(lake, LEAD, "12x16").resize((12 * ppi, 16 * ppi), Image.LANCZOS)
    b = _poster(lake, LEAD, "18x24").resize((18 * ppi, 24 * ppi), Image.LANCZOS)
    gap = 160
    x0 = (SIDE - a.width - gap - b.width) // 2
    base = 2650
    _shadow_paste(c, a, (x0, base - a.height), blur=18, offset=(0, 12))
    _shadow_paste(c, b, (x0 + a.width + gap, base - b.height), blur=18, offset=(0, 12))
    d = ImageDraw.Draw(c)
    f = _font(70, 600)
    for art, x, text in ((a, x0, "12 x 16 in"), (b, x0 + a.width + gap, "18 x 24 in")):
        w = d.textlength(text, font=f)
        d.text((x + (art.width - w) / 2, base + 70), text, font=f, fill=INK)
    _caption(c, "Shown to scale. Unframed.", 140, 64)
    return c


def unframed(lake: str) -> Image.Image:
    """The bare print lying on a light table, slightly turned, with a soft shadow."""
    c = Image.new("RGB", (SIDE, SIDE), TABLE)
    grain = Image.effect_noise((SIDE // 4, SIDE), 14).resize((SIDE, SIDE)).filter(ImageFilter.GaussianBlur(2))
    c = Image.composite(c, Image.new("RGB", (SIDE, SIDE), (196, 180, 158)), grain.point(lambda v: 255 - v // 3))
    h = int(SIDE * 0.80)
    art = _poster(lake, LEAD).resize((h * 3 // 4, h), Image.LANCZOS)
    rot = art.convert("RGBA").rotate(-4, expand=True, resample=Image.BICUBIC)
    mask = rot.split()[3]
    sh = Image.new("L", c.size, 0)
    ox, oy = (SIDE - rot.width) // 2, (SIDE - rot.height) // 2
    sh.paste(mask, (ox + 22, oy + 30))
    sh = sh.filter(ImageFilter.GaussianBlur(26)).point(lambda v: v * 70 // 255)
    c.paste((40, 30, 20), (0, 0), sh)
    c.paste(rot, (ox, oy), mask)
    return c


def flat(lake: str, style: str) -> Image.Image:
    c = Image.new("RGB", (SIDE, SIDE), BG)
    h = int(SIDE * 0.92)
    art = _poster(lake, style).resize((h * 3 // 4, h), Image.LANCZOS)
    _shadow_paste(c, art, ((SIDE - art.width) // 2, (SIDE - h) // 2))
    return c


def build(lake: str) -> dict[str, Path]:
    """All local photos for a lake, keyed hero/detail/sizes/unframed/style:<name>."""
    out = PHOTOS / lake
    out.mkdir(parents=True, exist_ok=True)
    jobs = {"hero": lambda: hero(lake), "detail": lambda: detail(lake), "sizes": lambda: sizes(lake),
            "unframed": lambda: unframed(lake)}
    jobs.update({f"style:{s}": (lambda s=s: flat(lake, s)) for s in STYLES})
    newest = max((f.stat().st_mtime for f in (OUTPUT / lake).glob("*.png")), default=0)
    paths = {}
    for key, fn in jobs.items():
        p = out / f"{lake}_{key.replace('style:', 'style-').replace(' ', '-').lower()}.jpg"
        if not p.exists() or p.stat().st_mtime < newest:  # redo photos when the poster was rendered again
            fn().save(p, quality=90)
        paths[key] = p
    return paths


if __name__ == "__main__":
    for lk in sys.argv[1:]:
        for k, p in build(lk).items():
            print(k, p)

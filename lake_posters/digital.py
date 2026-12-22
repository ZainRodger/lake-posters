"""Instant-download packages: one ZIP per style with 12x16 and 18x24 JPGs at 300 DPI, each under
Etsy's 20 MB digital-file limit (a listing takes at most 5 files).

    python -m lake_posters.digital lake-winnipesaukee torch-lake
"""
from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

from PIL import Image

from .listings import STYLE_ORDER
from .styles import ROOT, slug

OUTPUT = ROOT / "output"
DIGITAL = OUTPUT / "digital"
LIMIT = 19_500_000  # bytes, under Etsy's 20 MB
README = """{name} map poster, {style} style: printable files

{name}_{style_slug}_12x16.jpg  12 x 16 inches, 3600 x 4800 px, 300 DPI
{name}_{style_slug}_18x24.jpg  18 x 24 inches, 5400 x 7200 px, 300 DPI

Both are 3:4, so they also print well at 9x12, 15x20 or 24x32 inches (lower DPI at larger sizes).
Print on matte or semi-gloss poster paper at a print shop or a photo lab. Frame not included.
For personal use. Please don't resell or share the files.

Map data (c) OpenStreetMap contributors, available under the Open Database License (openstreetmap.org/copyright).
Lake Line Studio
"""


def _jpeg(src: Path, quality: int) -> bytes:
    buf = io.BytesIO()
    Image.open(src).convert("RGB").save(buf, "JPEG", quality=quality, subsampling=0, dpi=(300, 300), optimize=True)
    return buf.getvalue()


def build(lake_slug: str, name: str) -> list[Path]:
    out = DIGITAL / lake_slug
    out.mkdir(parents=True, exist_ok=True)
    zips = []
    for style in STYLE_ORDER:
        z = out / f"{lake_slug}_{slug(style)}_printable.zip"
        art = [OUTPUT / lake_slug / f"{lake_slug}_{slug(style)}_{size}.png" for size in ("12x16", "18x24")]
        if not z.exists() or z.stat().st_mtime < max((p.stat().st_mtime for p in art if p.exists()), default=0):
            for q in (92, 90, 87, 84):
                files = {f"{lake_slug}_{slug(style)}_{size}.jpg": _jpeg(OUTPUT / lake_slug / f"{lake_slug}_{slug(style)}_{size}.png", q)
                         for size in ("12x16", "18x24")}
                if sum(map(len, files.values())) < LIMIT - 10_000:
                    break
            with zipfile.ZipFile(z, "w", zipfile.ZIP_STORED) as zf:
                for n, b in files.items():
                    zf.writestr(n, b)
                zf.writestr("README.txt", README.format(name=lake_slug, style=style, style_slug=slug(style)))
            assert z.stat().st_size < LIMIT, (z, z.stat().st_size)
        zips.append(z)
    return zips


if __name__ == "__main__":
    for lk in sys.argv[1:]:
        for z in build(lk, lk):
            print(z.name, round(z.stat().st_size / 1e6, 1), "MB")


# ---------------- Etsy draft listings (never activated here) ----------------

import json  # noqa: E402

DRAFTS = ROOT / "data" / "digital_listings.json"
PLACEHOLDER_PRICE = 9.99  # the owner sets the real price before publishing


def _tags(live_tags: list[str]) -> list[str]:
    extra = ["printable lake map", "instant download", "digital lake print", "last minute gift"]
    tags = []
    for t in extra + live_tags:
        if len(t) <= 20 and t not in tags and t not in ("lake lover gift",):
            tags.append(t)
    return tags[:13]


def draft(lake_slug: str) -> dict:
    from . import etsy, photos
    from .listings import lake_info
    from .publish import SHOP, load_state

    st = json.loads(DRAFTS.read_text()) if DRAFTS.exists() else {}
    rec = st.get(lake_slug, {})
    info = lake_info(lake_slug)
    n, state = info["name"], info["state"]
    phys = load_state()[lake_slug]
    live = etsy.call("GET", f"/listings/{phys['listing_id']}")
    sid = SHOP["shop_id"]
    if not rec.get("listing_id"):
        desc = f"""{n} map poster, {state}, as a printable digital download. You get the files right after checkout and can print them at home or at any print shop, in time for a gift.

This is a digital download. Nothing is shipped.

What you get: 4 ZIP files, one per style (Classic Navy, Pine, Sandbar, Sunset). Each holds a 12x16 inch file (3600 x 4800 px) and an 18x24 inch file (5400 x 7200 px), both JPG at 300 DPI. The 3:4 shape also prints at 9x12, 15x20 or 24x32 inches.

The map shows the lake's real shoreline from OpenStreetMap, with the lake's name, the state and its coordinates printed beneath it.

How to print: upload the file to a print shop or photo lab and choose matte or semi-gloss poster paper. Frame not included.

For personal use only. Please don't resell or share the files.

Want the printed poster instead? The same design is in the shop as a print, shipped free in the US.

Map data © OpenStreetMap contributors, available under the Open Database License (openstreetmap.org/copyright).
"""
        title = f"{n} Map Printable, {state} Lake Poster Digital Download, 12x16 and 18x24, 4 Styles"
        res = etsy.call("POST", f"/shops/{sid}/listings", data={
            "quantity": 999, "title": title[:140], "description": desc, "price": PLACEHOLDER_PRICE,
            "who_made": "i_did", "when_made": "2020_2026", "taxonomy_id": 2078, "type": "download",
            "is_supply": "false", "tags": ",".join(_tags(live["tags"])),
            "shop_section_id": SHOP["sections"][info["abbr"]], "should_auto_renew": "false"})
        assert res["state"] == "draft", res["state"]
        rec = {"listing_id": res["listing_id"], "state": res["state"], "price_placeholder": PLACEHOLDER_PRICE}
        st[lake_slug] = rec
        DRAFTS.write_text(json.dumps(st, indent=2, sort_keys=True))
    lid = rec["listing_id"]
    if not rec.get("images_done"):
        ph = photos.build(lake_slug)
        shots = [ph["hero"], ph["style:Classic Navy"], ph["style:Pine"], ph["style:Sandbar"], ph["style:Sunset"],
                 ph["detail"], ph["sizes"]]
        have = etsy.call("GET", f"/listings/{lid}/images")["count"]
        for rank, p in enumerate(shots[have:], have + 1):
            etsy.call("POST", f"/shops/{sid}/listings/{lid}/images", files={"image": (p.name, p.read_bytes(), "image/jpeg")},
                      data={"rank": rank, "alt_text": f"{n} printable map poster, digital download"})
        rec["images_done"] = True
        DRAFTS.write_text(json.dumps(st, indent=2, sort_keys=True))
    if not rec.get("files_done"):
        have = {f["filename"] for f in etsy.call("GET", f"/shops/{sid}/listings/{lid}/files")["results"]}
        for rank, z in enumerate(build(lake_slug, n), 1):
            if z.name not in have:
                etsy.call("POST", f"/shops/{sid}/listings/{lid}/files",
                          files={"file": (z.name, z.read_bytes(), "application/zip")}, data={"name": z.name, "rank": rank})
        rec["files_done"] = True
        DRAFTS.write_text(json.dumps(st, indent=2, sort_keys=True))
    check = etsy.call("GET", f"/listings/{lid}")
    rec["state"] = check["state"]
    DRAFTS.write_text(json.dumps(st, indent=2, sort_keys=True))
    return rec


def cover(lake_slug: str) -> Path:
    """First photo for the download listing: the 4 styles side by side on the shop's wall tone, with a
    plain caption saying it's a printable file. Same look as the other shop photos."""
    from PIL import Image
    from . import photos
    from .listings import lake_info
    S = photos.SIDE
    c = Image.new("RGB", (S, S), photos.BG)
    w = int(S * 0.215)
    h = w * 4 // 3
    gap = (S - 4 * w) // 5
    for i, s in enumerate(photos.STYLES):
        art = photos._poster(lake_slug, s, "12x16").resize((w, h), Image.LANCZOS)
        photos._shadow_paste(c, art, (gap + i * (w + gap), int(S * 0.20)), blur=20, offset=(0, 12), alpha=70)
    n = lake_info(lake_slug)["name"]
    photos._caption(c, "PRINTABLE DIGITAL DOWNLOAD", int(S * 0.59), px=96)
    photos._caption(c, f"{n} map  ·  4 styles  ·  12x16 and 18x24 in  ·  300 DPI JPG", int(S * 0.665), px=60)
    photos._caption(c, "Instant files to print at home or at a print shop. Nothing is shipped.", int(S * 0.715), px=52)
    p = photos.PHOTOS / lake_slug / f"{lake_slug}_digital-cover.jpg"
    c.save(p, quality=90)
    return p

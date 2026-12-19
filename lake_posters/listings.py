"""Etsy listing content, one listing per lake: title, tags, description, options, photos.
publish.py publishes it; this module also writes a markdown draft for review.

Each draft is a Google Doc-ready markdown file saved to DRIVE_REVIEW_DIR/listings/<lake>/ with the
lake's 3 room mockups beside it. Without DRIVE_REVIEW_DIR the files go to ./review/listings.

    python -m lake_posters.listings                 # every lake that has rendered posters
    python -m lake_posters.listings torch-lake --style Pine
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from dotenv import load_dotenv

from .styles import ROOT, load_styles, slug

OUTPUT = ROOT / "output"
MOCKUPS = OUTPUT / "mockups"
ROOMS = ["living-room", "entryway", "kitchen"]
STYLE_ORDER = ["Classic Navy", "Pine", "Sandbar", "Sunset"]  # lead style for the photos, first one with all 3
SIZES = ["12x16 in", "18x24 in"]
PAPERS = ["Enhanced Matte", "Premium Luster"]  # Printful products 1 and 171
TITLE_MAX = 140
TAG_MAX = 20
OSM_NOTE = ("Map data © OpenStreetMap contributors, available under the Open Database License "
            "(openstreetmap.org/copyright).")


def review_root() -> Path:
    d = os.environ.get("DRIVE_REVIEW_DIR", "").strip()
    return Path(d).expanduser() if d and Path(d).expanduser().is_dir() else ROOT / "review"


def lake_info(lake_slug: str) -> dict:
    """Name, state and coordinates as printed on the posters (from the render sidecars)."""
    sides = sorted((OUTPUT / lake_slug).glob("*_18x24.json"))
    if not sides:
        raise FileNotFoundError(f"no rendered posters for {lake_slug} in {OUTPUT / lake_slug}")
    text = json.loads(sides[0].read_text())["text"]
    from .states import resolve_state
    abbr = resolve_state(text[1].title())[0].split("-")[1]
    return {"slug": lake_slug, "name": text[0].title(), "state": text[1].title(), "coords": text[2], "abbr": abbr,
            "styles": [json.loads(s.read_text())["style"] for s in sides]}


def pick_mockups(lake_slug: str, style: str | None = None) -> tuple[str | None, list[Path]]:
    order = [style] if style else STYLE_ORDER
    for st in order:
        files = [MOCKUPS / lake_slug / f"{lake_slug}_{slug(st)}_18x24_{room}.jpg" for room in ROOMS]
        if all(f.exists() for f in files):
            return st, files
    return None, []


def _fit_title(parts: list[str]) -> str:
    title = parts[0]
    for p in parts[1:]:
        if len(title) + 2 + len(p) <= TITLE_MAX:
            title += ", " + p
    return title


def make_title(info: dict) -> str:
    n, st = info["name"], info["state"]
    return _fit_title([f"{n} Map Print", f"{st} Lake House Decor", "Minimalist Lake Map Poster",
                       "Cabin Wall Art", "Lake Life Gift"])


def make_tags(info: dict) -> list[str]:
    n, st = info["name"].lower(), info["state"].lower()
    lat = float(info["coords"].split("°")[0])
    regional = ["up north", f"northern {st}"] if st == "michigan" and lat >= 44 else [f"{st} lake", f"{st} lake life"]
    short = " ".join(w for w in n.split() if w != "lake")  # "lake winnipesaukee" -> "winnipesaukee"
    abbr = info.get("abbr", "").lower()
    # Short-name and abbreviation tags come last: only long names that lose their own tags to the
    # 20-character limit need them, and "torch map" alone would match flashlights.
    candidates = [n, f"{n} map", f"{n} {st}", f"{st} lake map", *regional, "lake house decor",
                  "lake map print", "lake art print", "lake house gift", "cabin wall art", "lake life",
                  "minimalist map", "lake gift", f"{short} map", f"{short} {abbr}".strip(),
                  f"{abbr} lake map".strip(), "lake poster", "housewarming gift", "lake cabin decor"]
    tags, seen = [], set()
    for t in candidates:
        if len(t) <= TAG_MAX and t not in seen:
            tags.append(t)
            seen.add(t)
        if len(tags) == 13:
            break
    return tags


def make_description(info: dict, styles: list[str]) -> str:
    n, st = info["name"], info["state"]
    return f"""{n}, drawn from real map data: the true shoreline, nearby water and the roads around it, with nothing else to clutter the view. A quiet, minimalist print for the cabin, the cottage, or anyone who counts the days until they're back on the water.

Each print is titled with the lake's name, the state and its exact coordinates ({info['coords'].replace('   ', ' ')}).

STYLES: {", ".join(styles)}. The first photos show Classic Navy; the flat images show every style.
SIZES: {", ".join(SIZES)}
PAPER: Enhanced Matte (museum-quality matte paper, 189 g/m², 10.3 mil) or Premium Luster (semi-gloss photo paper, 10 mil).

FRAME NOT INCLUDED. The room photos show how the print looks framed.

MADE TO ORDER. I design every map; each print is made to order by my production partner, Printful, and shipped from their US print facility. Ships in 2-5 business days, with free shipping in the US.

WANT IT PERSONAL? Message the shop before ordering if you'd like a custom name, a date or a spot marked.

ANY LAKE, ANYWHERE. Don't see your lake? Send a message with the lake name and state.

Colors may look slightly different on screen than in print.

{OSM_NOTE}"""


def write_draft(lake_slug: str, style: str | None = None) -> Path:
    info = lake_info(lake_slug)
    lead, mocks = pick_mockups(lake_slug, style)
    styles = [s for s in load_styles() if s in info["styles"]]
    title, tags = make_title(info), make_tags(info)
    assert len(title) < TITLE_MAX and len(tags) == 13 and all(len(t) <= TAG_MAX for t in tags)

    dest = review_root() / "listings" / lake_slug
    dest.mkdir(parents=True, exist_ok=True)
    for f in mocks:
        shutil.copy2(f, dest / f.name)
    photos = "\n".join(f"{i}. {f.name}" for i, f in enumerate(mocks, 1)) or "_No accepted mockups yet._"
    md = f"""# {info['name']} — Etsy listing draft

_Listing content as published by publish.py._

## Title ({len(title)}/140 characters)

{title}

## Tags (13)

{", ".join(tags)}

## Description

{make_description(info, styles)}

## Options

| Option | Values |
|---|---|
| Size | {" / ".join(SIZES)} |
| Paper | {" / ".join(PAPERS)} |
| Style | {" / ".join(styles)} |

## Photos (in this folder)

Style shown: {lead or "none"}

{photos}

Prices: data/prices.csv. Made to order by Printful (production partner); free US shipping.
The OpenStreetMap credit is in the description and on the Printful packing slip.
"""
    path = dest / f"{lake_slug}-listing.md"
    path.write_text(md)
    return path


def main(argv=None) -> int:
    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("lakes", nargs="*", help="lake folder names in ./output (default: all)")
    ap.add_argument("--style", help="style to show in the photos (default: first with all 3 mockups)")
    a = ap.parse_args(argv)
    lakes = a.lakes or sorted(p.parent.name for p in OUTPUT.glob("*/*_18x24.json"))
    for lake in dict.fromkeys(lakes):
        path = write_draft(lake, a.style)
        print(f"  {path}")
    if review_root() == ROOT / "review":
        print("DRIVE_REVIEW_DIR not set (or not found); drafts are in ./review/listings")
    return 0


if __name__ == "__main__":
    sys.exit(main())

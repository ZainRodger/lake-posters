"""Command line: python -m lake_posters "Torch Lake, MI" --style "Classic Navy" --family Smith"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

from dotenv import load_dotenv

from . import geometry as G
from . import lakes, osm, pbf
from .render import SIZES, map_aspect, render
from .states import resolve_state
from .styles import ROOT, get_style, load_styles, slug

OUTPUT_DIR = ROOT / "output"


def parse_place(place: str) -> tuple[str, str, str]:
    if "," not in place:
        raise SystemExit('Give the lake as "Lake Name, ST", e.g. "Torch Lake, MI".')
    name, state = (p.strip() for p in place.rsplit(",", 1))
    iso, state_name = resolve_state(state)
    return name, iso, state_name


def family_line(family: str | None) -> str | None:
    if not family:
        return None
    f = family.strip()
    if f.lower().startswith("the ") and f.lower().endswith(" family"):
        return f
    return f"The {f} Family"


def load_map_data(place: str, style: dict, osm_ref: str | None = None):
    """Lake outline + surrounding roads/water. Local Geofabrik extract where we have one
    (Michigan), Overpass API otherwise."""
    name, iso, state_name = parse_place(place)
    local = pbf.has_extract(iso) and not osm_ref
    if local:
        feats = pbf.find_lake(name, iso)
    elif osm_ref:
        t, i = osm_ref.split("/")
        feats = G.features_from_overpass(osm.fetch_by_id(t, int(i)))
    else:
        feats = G.features_from_overpass(osm.find_lake(name, iso))
    lake = G.pick_lake(feats, name)
    frame = G.frame_for(lake, map_aspect(style), style["layout"]["lake_padding"])
    bbox = G.frame_bbox_ll(frame, lake.proj)
    clip = frame.buffer(max(frame.bounds[2] - frame.bounds[0], frame.bounds[3] - frame.bounds[1]) * 0.01,
                        join_style="mitre")
    if local:
        around = pbf.fetch_bbox(iso, bbox)
    else:
        around = (G.features_from_overpass(osm.fetch_roads(bbox))
                  + G.features_from_overpass(osm.fetch_water(bbox)))
    ctx = G.Context()
    ctx.roads = G.build_roads(around, lake.proj, clip)
    ctx.water, ctx.rivers, ctx.streams = G.build_water(around, lake.proj, clip, lake.osm_ref)
    for attempt in range(5):  # public Overpass servers fail now and then; the town labels need them
        try:
            places = osm.fetch_places(bbox)
            break
        except RuntimeError:
            if attempt == 4:
                raise
            import time
            time.sleep(60 * (attempt + 1))
    ctx.places = G.build_places(places, lake.proj, frame, lake.geom)
    return lake, frame, ctx, state_name


def copy_to_drive(files: list[Path], lake_slug: str) -> None:
    target = os.environ.get("DRIVE_REVIEW_DIR", "").strip()
    if not target:
        print("  DRIVE_REVIEW_DIR not set in .env; skipped Drive copy.")
        return
    root = Path(target).expanduser()
    if not root.is_dir():
        print(f"  Drive folder not found ({root}); skipped Drive copy. Is Drive for desktop running?")
        return
    dest = root / lake_slug
    dest.mkdir(parents=True, exist_ok=True)
    for f in files:
        shutil.copy2(f, dest / f.name)
    print(f"  copied {len(files)} files to {dest}")


def make_posters(place: str, style_names: list[str], family: str | None = None,
                 sizes: list[str] | None = None, osm_ref: str | None = None, drive: bool = True) -> list[Path]:
    styles = [get_style(s) for s in style_names]
    sizes = sizes or list(SIZES)
    # Map framing depends only on layout, which is shared, so fetch once per lake.
    lake, frame, ctx, state_name = load_map_data(place, styles[0], osm_ref)
    lake_slug = lakes.key(lake.name, parse_place(place)[1].split("-")[-1], lake.osm_ref)
    fam = family_line(family)
    written = []
    for style in styles:
        for size in sizes:
            stem = f"{lake_slug}_{slug(style['name'])}_{size}" + (f"_{slug(family)}" if family else "")
            print(f"  rendering {stem}", flush=True)
            written += render(lake, ctx, frame, style, state_name, fam, size, OUTPUT_DIR / lake_slug / stem)
    if drive:
        copy_to_drive(written, lake_slug)
    return written


def main(argv=None) -> int:
    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser(description="Make print-ready lake map posters from OpenStreetMap.")
    ap.add_argument("lake", help='Lake and state, e.g. "Torch Lake, MI"')
    ap.add_argument("--style", action="append", help="Style name from styles.yaml (repeatable)")
    ap.add_argument("--all-styles", action="store_true", help="Render every style")
    ap.add_argument("--family", help='Family name, e.g. Smith -> "The Smith Family"')
    ap.add_argument("--size", action="append", choices=list(SIZES), help="Default: both sizes")
    ap.add_argument("--osm", help="Force a specific OSM feature, e.g. relation/123456")
    ap.add_argument("--no-drive", action="store_true", help="Don't copy to DRIVE_REVIEW_DIR")
    a = ap.parse_args(argv)

    names = list(load_styles()) if a.all_styles else (a.style or [])
    if not names:
        ap.error(f"Pick --style (one of: {', '.join(load_styles())}) or --all-styles")
    files = make_posters(a.lake, names, a.family, a.size, a.osm, drive=not a.no_drive)
    print("\n".join(str(f.relative_to(ROOT)) for f in files))
    return 0


if __name__ == "__main__":
    sys.exit(main())

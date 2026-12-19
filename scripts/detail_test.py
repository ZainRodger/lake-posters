"""Detail test: current style (A) vs. extra detail (B) on one lake, without touching the pipeline.

B adds every road the main pipeline leaves out (service lanes, driveways, parking aisles, tracks)
at hairline weight, plus building footprints within BUILDING_BUFFER_M of the lake shore as small
faint shapes. Colors come from the style; nothing in lake_posters/ or styles.yaml changes.

    python scripts/detail_test.py "Lake Winnipesaukee, NH" --style "Classic Navy"

Writes output/detail-test/<lake>/ : A and B at 18x24 (PNG + PDF) and a 100% crop of the same
shoreline area from each.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from matplotlib.collections import LineCollection, PathCollection
from matplotlib.colors import to_hex, to_rgb
from PIL import Image
from shapely import STRtree
from shapely.prepared import prep

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lake_posters import geometry as G  # noqa: E402
from lake_posters import osm  # noqa: E402
from lake_posters import render as R  # noqa: E402
from lake_posters.cli import family_line, load_map_data  # noqa: E402
from lake_posters.styles import ROOT, get_style, slug  # noqa: E402

HAIRLINE_PT = 0.25          # at 18x24; about one printer pixel at 300 DPI
BUILDING_BUFFER_M = 150
BUILDING_MIX = 0.45         # building fill = this much of road_minor over the land color
EXTRA_HIGHWAYS = "service|track|road|busway"
CROP_PX = (1800, 1200)      # 6 x 4 in at 300 DPI


def fetch_extra(bbox):
    s, w, n, e = (round(v, 5) for v in bbox)
    q = f"""[out:json][timeout:600][maxsize:1073741824];
(
  way["highway"~"^({EXTRA_HIGHWAYS})$"]({s},{w},{n},{e});
  way["building"]({s},{w},{n},{e});
  relation["building"]({s},{w},{n},{e});
);
out geom;"""
    data = osm.run_query(q, "service roads + buildings")
    lines, polys = [], []
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        if "building" in tags:
            p = G.element_polygon(el)
            if p is not None:
                polys.append(p)
        elif tags.get("highway") and el["type"] == "way":
            pts = G._coords(el.get("geometry", []))
            if len(pts) >= 2:
                from shapely.geometry import LineString
                lines.append(LineString(pts))
    return lines, polys


def build_extra(lake, frame, bbox):
    clip = frame.buffer(max(frame.bounds[2] - frame.bounds[0], frame.bounds[3] - frame.bounds[1]) * 0.01,
                        join_style="mitre")
    lines_ll, polys_ll = fetch_extra(bbox)
    lines = [g for g in (lake.proj.project(l).intersection(clip) for l in lines_ll) if not g.is_empty]
    shore = prep(lake.geom.boundary.buffer(BUILDING_BUFFER_M, resolution=4))
    polys = []
    for p in polys_ll:
        g = lake.proj.project(p)
        if not g.is_valid:
            g = g.buffer(0)
        if shore.intersects(g) and clip.intersects(g):
            polys.append(g)
    return lines, polys, len(polys_ll)


def patched_figure(extra, style):
    """plt.figure replacement that adds B's layers to the map axes as soon as render() creates it."""
    orig = R.plt.figure
    C, s_scale = style["colors"], None

    def fig_factory(*a, **k):
        fig = orig(*a, **k)
        add_axes = fig.add_axes
        state = {"done": False}

        def add_axes_hook(*aa, **kk):
            ax = add_axes(*aa, **kk)
            if not state["done"]:  # the first axes render() adds is the map
                state["done"] = True
                s = fig.get_figwidth() / R.BASE_W
                lines, polys = extra
                fill = to_hex(BUILDING_MIX * np.array(to_rgb(C["road_minor"]))
                              + (1 - BUILDING_MIX) * np.array(to_rgb(C["land"])))
                paths = [R.polygons_path(p) for p in polys]
                ax.add_collection(PathCollection([p for p in paths if p is not None], facecolors=fill,
                                                 edgecolors="none", linewidths=0, zorder=1.9))
                segs = R.line_segments(lines)
                ax.add_collection(LineCollection(segs, colors=C["road_minor"], linewidths=HAIRLINE_PT * s,
                                                 capstyle="round", joinstyle="round", zorder=2.9))
            return ax

        fig.add_axes = add_axes_hook
        return fig

    return orig, fig_factory


def to_px(x, y, frame, style, size_key="18x24"):
    W, H = R.SIZES[size_key]
    L = style["layout"]
    mx, my = L["margin_side"], L["map_bottom"]
    mw, mh = W - 2 * mx, H - L["margin_top"] - my
    minx, miny, maxx, maxy = frame.bounds
    px = (mx + (x - minx) / (maxx - minx) * mw) * R.DPI
    py = (H - (my + (y - miny) / (maxy - miny) * mh)) * R.DPI
    return px, py


def densest_shore(polys, lines, frame, style):
    """Crop centre: the 6x4 in window with the most near-shore buildings."""
    W, H = CROP_PX
    pts = np.array([to_px(*p.centroid.coords[0], frame, style) for p in polys])
    best, best_n = None, -1
    for cx, cy in pts[:: max(1, len(pts) // 3000)]:
        n = np.sum((np.abs(pts[:, 0] - cx) < W / 2) & (np.abs(pts[:, 1] - cy) < H / 2))
        if n > best_n:
            best, best_n = (cx, cy), n
    return best


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("lake")
    ap.add_argument("--style", default="Classic Navy")
    ap.add_argument("--crop-center", help="x,y in pixels of the 18x24 PNG (default: densest shoreline)")
    a = ap.parse_args(argv)

    style = get_style(a.style)
    lake, frame, ctx, state_name = load_map_data(a.lake, style)
    out = ROOT / "output" / "detail-test" / slug(lake.name)
    stem = f"{slug(lake.name)}_{slug(style['name'])}_18x24"

    print("  version A (current style)", flush=True)
    R.render(lake, ctx, frame, style, state_name, family_line(None), "18x24", out / f"{stem}_A")

    bbox = G.frame_bbox_ll(frame, lake.proj)
    lines, polys, n_all = build_extra(lake, frame, bbox)
    print(f"  version B: +{len(lines)} service/driveway/track lines, {len(polys)} of {n_all} buildings "
          f"within {BUILDING_BUFFER_M} m of shore", flush=True)
    orig, factory = patched_figure((lines, polys), style)
    R.plt.figure = factory
    try:
        R.render(lake, ctx, frame, style, state_name, family_line(None), "18x24", out / f"{stem}_B")
    finally:
        R.plt.figure = orig

    if a.crop_center:
        cx, cy = (float(v) for v in a.crop_center.split(","))
    else:
        cx, cy = densest_shore(polys, lines, frame, style)
    box = (int(cx - CROP_PX[0] / 2), int(cy - CROP_PX[1] / 2),
           int(cx + CROP_PX[0] / 2), int(cy + CROP_PX[1] / 2))
    for v in "AB":
        Image.open(out / f"{stem}_{v}.png").crop(box).save(out / f"{stem}_{v}_crop100.png", dpi=(R.DPI, R.DPI))
    print(f"  crop box (px): {box}")
    for f in sorted(out.glob("*.png")):
        print(f.relative_to(ROOT))


if __name__ == "__main__":
    main()

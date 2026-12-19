"""Rank candidate lakes by how built-up their shoreline is, adjusted for Etsy competition when
counts are supplied.

    python scripts/rank_lakes.py                      # writes data/lake_ranking.csv
    python scripts/rank_lakes.py --etsy data/etsy_counts.csv

Ranking measure (a proxy for the number of lakeside homes): kilometres of residential lane
(OSM highway=residential/unclassified/living_street) within ROAD_M metres of the shoreline. US roads
in OSM come from the Census TIGER import, so they are complete and consistent across states, and
cottage lanes follow lakeside homes. A lake inside a city also scores high on this; the
waterfront_share column (buildings within 100 m / within 300 m) helps spot those.

Also reported: OSM home-type buildings within 100 m and 300 m of the shore. OSM building coverage
is uneven (good in NY and parts of WI, sparse in rural Michigan), so it is shown, not ranked on.

Not measured: Etsy listings. Etsy blocks automated searches, so data/etsy_counts.csv (lake, state,
etsy_results: the result count of an Etsy search for '<lake name> map') has to be filled in by hand.
With it, score = road_km / (1 + etsy_results / ETSY_HALF): every ETSY_HALF competing listings halve
the lake's score relative to an uncontested one. Without it, score = road_km.
"""
from __future__ import annotations

import argparse
import csv
import sys
import time
from array import array
from pathlib import Path

import numpy as np
import shapely
from shapely.ops import transform

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from lake_posters import pbf  # noqa: E402
from lake_posters.geometry import pick_lake  # noqa: E402
from lake_posters.states import resolve_state  # noqa: E402

SHORE_M = 300
ROAD_M = 150
LANES = {"residential", "unclassified", "living_street"}
WATERFRONT_M = 100
ETSY_HALF = 100
HOME_TYPES = {"yes", "house", "detached", "residential", "cabin", "bungalow", "semidetached_house",
              "static_caravan", "terrace", "apartments", "hut", "farm"}


def load_candidates(path: Path) -> list[dict]:
    with open(path) as f:
        return [r for r in csv.DictReader(f)]


def building_points(pbf_path: Path, boxes: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Lon/lat of the first node of every home-type building way inside any of the boxes."""
    import osmium
    lon, lat = array("d"), array("d")
    w0, s0, e0, n0 = boxes[:, 0].min(), boxes[:, 1].min(), boxes[:, 2].max(), boxes[:, 3].max()
    t = time.time()
    fp = (osmium.FileProcessor(str(pbf_path), osmium.osm.NODE | osmium.osm.WAY)
          .with_locations(pbf.node_store(pbf_path)).with_filter(osmium.filter.KeyFilter("building")))
    for obj in fp:
        if not obj.is_way() or obj.tags.get("building") not in HOME_TYPES:
            continue
        try:
            loc = obj.nodes[0].location
            x, y = loc.lon, loc.lat
        except Exception:
            continue
        if w0 <= x <= e0 and s0 <= y <= n0:
            lon.append(x)
            lat.append(y)
    print(f"  {len(lon):,} home-type buildings in the candidate area ({time.time() - t:.0f}s)", flush=True)
    return np.frombuffer(lon), np.frombuffer(lat)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidates", type=Path, default=ROOT / "data/lake_candidates.csv")
    ap.add_argument("--etsy", type=Path, default=ROOT / "data/etsy_counts.csv")
    ap.add_argument("--out", type=Path, default=ROOT / "data/lake_ranking.csv")
    a = ap.parse_args(argv)

    rows, by_file = [], {}
    for c in load_candidates(a.candidates):
        iso, state_name = resolve_state(c["state"])
        r = {"lake": c["name"], "state": c["state"], "homes_within_300m": "", "waterfront_homes_100m": "", "lake_km2": "",
             "osm_ref": "", "lat": "", "lon": "", "note": ""}
        rows.append(r)
        try:
            lake = pick_lake(pbf.find_lake(c["name"], iso), c["name"])
        except LookupError:
            r["note"] = "not found in OSM under this name"
            continue
        r.update(lake_km2=round(lake.geom.area / 1e6, 1), osm_ref=lake.osm_ref,
                 lat=round(lake.lat, 4), lon=round(lake.lon, 4))
        w_, s_, e_, n_ = lake.geom_ll.buffer(0.01).bounds
        band = lake.geom.buffer(ROAD_M).difference(lake.geom)
        km = 0.0
        for f in pbf.fetch_bbox(iso, (s_, w_, n_, e_)):
            if f["kind"] == "road" and f["tags"].get("highway") in LANES:
                km += lake.proj.project(f["geom"]).intersection(band).length / 1000
        r["shore_road_km"] = round(km, 1)
        ring = (lake.geom.buffer(SHORE_M).difference(lake.geom), lake.geom.buffer(WATERFRONT_M).difference(lake.geom))
        key, urls = pbf.EXTRACTS[iso]
        by_file.setdefault(pbf.CACHE_DIR / urls[0].rsplit("/", 1)[1], []).append((r, lake, ring))

    for path, items in by_file.items():
        print(f"{path.name}: {len(items)} lakes", flush=True)
        boxes = np.array([lake.geom_ll.buffer(0.01).bounds for _, lake, _ in items])
        lon, lat = building_points(path, boxes)
        for r, lake, ring in items:
            w, s, e, n = lake.geom_ll.buffer(0.01).bounds
            sel = (lon >= w) & (lon <= e) & (lat >= s) & (lat <= n)
            x, y = lake.proj.fwd.transform(lon[sel], lat[sel])
            x, y = np.asarray(x), np.asarray(y)
            r["homes_within_300m"] = int(shapely.contains_xy(ring[0], x, y).sum())
            r["waterfront_homes_100m"] = int(shapely.contains_xy(ring[1], x, y).sum())
            r["waterfront_share"] = round(r["waterfront_homes_100m"] / max(1, r["homes_within_300m"]), 2)

    etsy = {}
    if a.etsy.exists():
        with open(a.etsy) as f:
            for e in csv.DictReader(f):
                if e.get("etsy_results", "").strip():
                    etsy[(e["lake"].lower(), e["state"].upper())] = int(e["etsy_results"].replace(",", ""))
    for r in rows:
        homes = r.get("shore_road_km") or 0
        n = etsy.get((r["lake"].lower(), r["state"].upper()))
        r["etsy_results"] = "" if n is None else n
        r["score"] = round(homes / (1 + n / ETSY_HALF), 1) if n is not None else homes
    rows.sort(key=lambda r: -float(r["score"] or 0))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    cols = ["rank", "lake", "state", "score", "shore_road_km", "waterfront_homes_100m", "homes_within_300m", "waterfront_share", "etsy_results", "lake_km2", "lat", "lon",
            "osm_ref", "note"]
    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows({k: r.get(k, "") for k in cols} for r in rows)
    print(f"wrote {a.out} ({'with' if etsy else 'without'} Etsy counts)")
    for r in rows[:15]:
        print(f"  {r['rank']:>3} {r['lake']:<24} {r['state']}  roads={r.get('shore_road_km')}km  waterfront={r['waterfront_homes_100m']}  300m={r['homes_within_300m']}  share={r.get('waterfront_share')}  etsy={r['etsy_results']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

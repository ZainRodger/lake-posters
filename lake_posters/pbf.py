"""Local OpenStreetMap source: a Geofabrik state extract, indexed once into SQLite.

First use downloads the .osm.pbf (cached), then one pass with pyosmium writes every
water area, coastline, river/stream and road into cache/geofabrik/<state>.sqlite
with an R-tree index. Each lake after that is a fast bounding-box lookup.
"""
from __future__ import annotations

import hashlib
import sqlite3
import time
from pathlib import Path

import requests
from shapely import wkb

from .osm import ROAD_CLASSES, USER_AGENT

CACHE_DIR = Path(__file__).resolve().parent.parent / "cache" / "geofabrik"

# States served from a local extract: (index name, mirrors tried in order). Everything else uses
# Overpass. The OSM France mirror has no single-state files for WI, MN or NH, so those (and NY,
# to share one index with NH) come from its regional extracts.
_MIDWEST = ["https://download.openstreetmap.fr/extracts/north-america/us-midwest-latest.osm.pbf"]
_NORTHEAST = ["https://download.openstreetmap.fr/extracts/north-america/us-northeast-latest.osm.pbf"]
EXTRACTS = {
    "US-MI": ("US-MI", [
        "https://download.geofabrik.de/north-america/us/michigan-latest.osm.pbf",
        "https://download.openstreetmap.fr/extracts/north-america/us-midwest/michigan-latest.osm.pbf",
    ]),
    "US-WI": ("us-midwest", _MIDWEST),
    "US-MN": ("us-midwest", _MIDWEST),
    "US-NY": ("us-northeast", _NORTHEAST),
    "US-NH": ("us-northeast", _NORTHEAST),
}
# Rough state boxes (south, west, north, east) to keep same-named lakes of a regional extract apart.
STATE_BBOX = {
    "US-MI": (41.69, -90.42, 48.31, -82.12), "US-WI": (42.49, -92.89, 47.31, -86.25),
    "US-MN": (43.50, -97.24, 49.38, -89.49), "US-NY": (40.50, -79.76, 45.02, -71.85),
    "US-NH": (42.70, -72.56, 45.31, -70.61),
}

ROADS = set(ROAD_CLASSES.split("|"))
WATERWAYS = {"river", "stream", "canal"}
INDEX_VERSION = 2


def has_extract(state_iso: str) -> bool:
    return state_iso in EXTRACTS


def _download(urls: list[str]) -> Path:
    path = CACHE_DIR / urls[0].rsplit("/", 1)[1]
    if path.exists():
        return path
    pre = CACHE_DIR / "regions" / path.name  # fetched ahead of time (e.g. with curl -C - for big files)
    if pre.exists() and pre.with_name(path.name.replace("-latest.osm.pbf", ".osm.pbf.md5")).exists():
        want = pre.with_name(path.name.replace("-latest.osm.pbf", ".osm.pbf.md5")).read_text()[:32]
        md5 = hashlib.md5()
        with open(pre, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 24), b""):
                md5.update(chunk)
        if md5.hexdigest() == want.lower():
            pre.rename(path)
            return path
        raise RuntimeError(f"{pre} does not match its published checksum; delete it and retry")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    errors = []
    for url in urls:
        print(f"  downloading {url} (one time)…", flush=True)
        try:
            md5 = hashlib.md5()
            with requests.get(url, stream=True, timeout=60, headers={"User-Agent": USER_AGENT}) as r:
                r.raise_for_status()
                with open(part, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
                        md5.update(chunk)
            expected = _published_md5(url)
            if expected and expected != md5.hexdigest():
                raise ValueError("checksum mismatch")
            part.rename(path)
            return path
        except (requests.RequestException, ValueError) as e:
            errors.append(f"{url.split('/')[2]}: {type(e).__name__} {e}"[:200])
            part.unlink(missing_ok=True)
    raise RuntimeError("Could not download the extract:\n  " + "\n  ".join(errors))


def _published_md5(url: str) -> str | None:
    """The mirror's .md5 file for the extract, if it publishes one."""
    for cand in (url + ".md5", url.replace("-latest.osm.pbf", ".osm.pbf.md5")):
        try:
            r = requests.get(cand, timeout=30, headers={"User-Agent": USER_AGENT})
            if r.status_code == 200 and r.text[:32].isalnum():
                return r.text[:32].lower()
        except requests.RequestException:
            pass
    return None


def node_store(pbf: Path) -> str:
    """Node-location storage for pyosmium: in memory for a state file, on disk for a region file
    (a 3 GB regional extract runs a 15 GB machine out of memory otherwise)."""
    if pbf.stat().st_size < 1_000_000_000:
        return "flex_mem"
    tmp = pbf.with_suffix(".nodes")
    tmp.unlink(missing_ok=True)
    return f"sparse_file_array,{tmp}"


def _build_index(pbf: Path, db_path: Path) -> None:
    import osmium  # imported here so Overpass-only use doesn't need it

    print(f"  indexing {pbf.name} (one time, a few minutes)…", flush=True)
    t0 = time.time()
    tmp = db_path.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript("""
        CREATE TABLE feat(id INTEGER PRIMARY KEY, ref TEXT, kind TEXT, name TEXT, sub TEXT, geom BLOB);
        CREATE VIRTUAL TABLE feat_idx USING rtree(id, minx, maxx, miny, maxy);
    """)
    wkbf = osmium.geom.WKBFactory()
    rows, n = [], 0

    def add(ref, kind, name, sub, hexwkb):
        nonlocal n
        g = wkb.loads(hexwkb, hex=True)
        if g.is_empty:
            return
        n += 1
        minx, miny, maxx, maxy = g.bounds
        rows.append((n, ref, kind, name, sub, g.wkb, minx, maxx, miny, maxy))
        if len(rows) >= 20000:
            flush()

    def flush():
        db.executemany("INSERT INTO feat VALUES (?,?,?,?,?,?)", [r[:6] for r in rows])
        db.executemany("INSERT INTO feat_idx VALUES (?,?,?,?,?)", [(r[0], *r[6:]) for r in rows])
        rows.clear()

    area_filter = osmium.filter.TagFilter(("natural", "water"), ("waterway", "riverbank"))
    fp = (osmium.FileProcessor(str(pbf))
          .with_locations(node_store(pbf))
          .with_areas(area_filter)
          .with_filter(osmium.filter.KeyFilter("natural", "waterway", "highway")))
    water_rels: dict[int, list[tuple[int, str]]] = {}  # relation id -> [(way id, role)]
    assembled: set[int] = set()
    for obj in fp:
        tags = obj.tags
        try:
            if obj.is_relation():
                if tags.get("natural") == "water" or tags.get("waterway") == "riverbank":
                    water_rels[obj.id] = [(m.ref, m.role) for m in obj.members if m.type == "w"]
                continue
            if obj.is_area():
                if not obj.from_way():
                    assembled.add(obj.orig_id())
                if tags.get("natural") == "water" or tags.get("waterway") == "riverbank":
                    ref = f"{'way' if obj.from_way() else 'relation'}/{obj.orig_id()}"
                    add(ref, "water", (tags.get("name") or "").lower(), tags.get("water", ""),
                        wkbf.create_multipolygon(obj))
            elif obj.is_way():
                hw, ww, nat = tags.get("highway"), tags.get("waterway"), tags.get("natural")
                if hw in ROADS:
                    add(f"way/{obj.id}", "road", "", hw, wkbf.create_linestring(obj))
                elif ww in WATERWAYS:
                    add(f"way/{obj.id}", "waterway", "", ww, wkbf.create_linestring(obj))
                elif nat == "coastline":
                    add(f"way/{obj.id}", "coastline", "", "", wkbf.create_linestring(obj))
        except (osmium.InvalidLocationError, RuntimeError):
            continue  # objects cut off at the extract's edge
    flush()

    # Water relations cut by the extract's edge (e.g. Lake Michigan) can't be assembled into
    # areas. Keep their member ways inside the extract as "shore" lines instead.
    wanted = {}
    for rid, members in water_rels.items():
        if rid not in assembled:
            for wid, role in members:
                wanted[wid] = (rid, role or "outer")
    if wanted:
        for obj in osmium.FileProcessor(str(pbf), osmium.osm.NODE | osmium.osm.WAY).with_locations(node_store(pbf)):
            if obj.is_way() and obj.id in wanted:
                rid, role = wanted[obj.id]
                try:
                    add(f"way/{obj.id}", "shore", f"relation/{rid}", role, wkbf.create_linestring(obj))
                except (osmium.InvalidLocationError, RuntimeError):
                    pass
        flush()
    db.execute("CREATE INDEX feat_name ON feat(kind, name)")
    db.execute(f"PRAGMA user_version = {INDEX_VERSION}")
    db.commit()
    db.close()
    tmp.rename(db_path)
    pbf.with_suffix(".nodes").unlink(missing_ok=True)
    print(f"  indexed {n:,} features in {time.time() - t0:.0f}s", flush=True)


def _db(state_iso: str) -> sqlite3.Connection:
    key, urls = EXTRACTS[state_iso]
    db_path = CACHE_DIR / f"{key}.sqlite"
    if db_path.exists():
        db = sqlite3.connect(db_path)
        if db.execute("PRAGMA user_version").fetchone()[0] == INDEX_VERSION:
            return db
        db.close()
        db_path.unlink()
    _build_index(_download(urls), db_path)
    return sqlite3.connect(db_path)


def _feature(ref, kind, sub, blob) -> dict:
    key = {"road": "highway", "waterway": "waterway", "shore": "role"}.get(kind)
    return {"ref": ref, "kind": kind, "tags": {key: sub} if key else {}, "geom": wkb.loads(blob)}


def find_lake(name: str, state_iso: str) -> list[dict]:
    db = _db(state_iso)
    rows = db.execute("SELECT ref, kind, sub, geom FROM feat WHERE kind='water' AND name=?",
                      (name.lower(),)).fetchall()
    feats = [_feature(*r) for r in rows]
    s, w, n, e = STATE_BBOX.get(state_iso, (-90, -180, 90, 180))
    inside = []
    for f in feats:
        p = f["geom"].representative_point()
        if s <= p.y <= n and w <= p.x <= e:
            inside.append(f)
    return inside


def fetch_bbox(state_iso: str, bbox: tuple[float, float, float, float]) -> list[dict]:
    """Roads, water areas, waterways and coastline intersecting (south, west, north, east)."""
    s, w, n, e = bbox
    db = _db(state_iso)
    rows = db.execute("""
        SELECT f.ref, f.kind, f.sub, f.geom FROM feat f JOIN feat_idx i ON f.id = i.id
        WHERE i.maxx >= ? AND i.minx <= ? AND i.maxy >= ? AND i.miny <= ?""", (w, e, s, n)).fetchall()
    return [_feature(*r) for r in rows]


# ---------------- town labels ----------------

PLACE_KINDS = {"city", "town", "village"}


def places_file(pbf: Path) -> Path:
    return pbf.with_name(pbf.name.replace(".osm.pbf", ".places.json"))


def build_places(pbf: Path) -> Path:
    """Every named city, town and village node in the extract, so town labels need no Overpass."""
    import json
    import osmium

    out = places_file(pbf)
    if out.exists():
        return out
    rows = []
    for o in osmium.FileProcessor(str(pbf), osmium.osm.NODE).with_filter(osmium.filter.KeyFilter("place")):
        if o.tags.get("place") in PLACE_KINDS and o.tags.get("name"):
            rows.append({"type": "node", "lat": o.location.lat, "lon": o.location.lon,
                         "tags": {k: o.tags[k] for k in ("place", "name", "population") if k in o.tags}})
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows))
    tmp.rename(out)
    return out


def local_places(bbox: tuple[float, float, float, float]) -> dict | None:
    """Places in the box from the local extracts' places files; None when there are no places files."""
    import json

    s, w, n, e = bbox
    files = sorted(CACHE_DIR.glob("*.places.json"))
    if not files:
        return None
    seen, els = set(), []
    for f in files:
        for el in json.loads(f.read_text()):
            if s <= el["lat"] <= n and w <= el["lon"] <= e:
                key = (el["tags"]["name"], round(el["lat"], 3), round(el["lon"], 3))
                if key not in seen:
                    seen.add(key)
                    els.append(el)
    return {"elements": els}  # an empty list means no towns nearby (every shop state has an extract)

"""Turn Overpass JSON into projected shapely geometry."""
from __future__ import annotations

from dataclasses import dataclass, field

from pyproj import Transformer
from shapely import STRtree
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.ops import polygonize, transform, unary_union

MAJOR = {"motorway", "trunk", "primary", "motorway_link", "trunk_link", "primary_link"}
MID = {"secondary", "tertiary", "secondary_link", "tertiary_link"}


@dataclass
class Projector:
    """Lon/lat <-> local UTM metres, so lake shapes keep their true proportions."""
    lon0: float
    lat0: float

    def __post_init__(self):
        zone = int((self.lon0 + 180) // 6) + 1
        epsg = (32600 if self.lat0 >= 0 else 32700) + zone
        self.fwd = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
        self.inv = Transformer.from_crs(f"EPSG:{epsg}", "EPSG:4326", always_xy=True)

    def project(self, geom):
        return transform(self.fwd.transform, geom)

    def to_lonlat(self, x, y):
        return self.inv.transform(x, y)


def _coords(el_geom) -> list[tuple[float, float]]:
    return [(p["lon"], p["lat"]) for p in el_geom if p]


def element_polygon(el: dict):
    """Polygon for a closed way or multipolygon relation, in lon/lat, else None."""
    if el["type"] == "way":
        pts = _coords(el.get("geometry", []))
        if len(pts) >= 4 and pts[0] == pts[-1]:
            poly = Polygon(pts)
            return poly if poly.is_valid else poly.buffer(0)
        return None
    if el["type"] == "relation":
        outer, inner = [], []
        for m in el.get("members", []):
            if m.get("type") != "way" or "geometry" not in m:
                continue
            pts = _coords(m["geometry"])
            if len(pts) < 2:
                continue
            (inner if m.get("role") == "inner" else outer).append(LineString(pts))
        if not outer:
            return None
        outer_poly = unary_union(list(polygonize(unary_union(outer))))
        if inner:
            outer_poly = outer_poly.difference(unary_union(list(polygonize(unary_union(inner)))))
        return None if outer_poly.is_empty else outer_poly
    return None


def features_from_overpass(data: dict) -> list[dict]:
    """Overpass JSON -> [{ref, kind, tags, geom (lon/lat)}], the format pbf.py also returns."""
    out = []
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        ref = f"{el['type']}/{el['id']}"
        if el["type"] == "way" and (tags.get("highway") or tags.get("natural") == "coastline"
                                    or tags.get("waterway") in ("river", "stream", "canal")):
            pts = _coords(el.get("geometry", []))
            if len(pts) < 2:
                continue
            kind = ("road" if tags.get("highway") else
                    "coastline" if tags.get("natural") == "coastline" else "waterway")
            out.append({"ref": ref, "kind": kind, "tags": tags, "geom": LineString(pts)})
            continue
        poly = element_polygon(el)
        if poly is not None:
            out.append({"ref": ref, "kind": "water", "tags": tags, "geom": poly})
    return out


@dataclass
class Lake:
    name: str
    osm_ref: str
    geom_ll: object               # lon/lat
    geom: object = None           # projected
    proj: Projector = None
    lat: float = 0.0
    lon: float = 0.0


def pick_lake(features: list[dict], name: str) -> Lake:
    """Largest matching water body (several lakes in a state often share a name)."""
    best, best_area = None, -1.0
    for f in features:
        if f["kind"] != "water":
            continue
        poly = f["geom"]
        c = poly.centroid
        proj = Projector(c.x, c.y)
        g = proj.project(poly)
        if not g.is_valid:
            g = g.buffer(0)
        if g.area > best_area:
            best_area = g.area
            best = Lake(name=name, osm_ref=f["ref"], geom_ll=poly, geom=g, proj=proj)
    if best is None:
        raise LookupError(f"No lake named '{name}' found in OpenStreetMap for that state.")
    # Coordinate shown on the poster: centroid, or a point on the lake if the centroid is on land.
    c = best.geom_ll.centroid
    pt = c if best.geom_ll.contains(c) else best.geom_ll.representative_point()
    best.lon, best.lat = pt.x, pt.y
    return best


def frame_for(lake: Lake, aspect: float, pad: float) -> Polygon:
    """Projected rectangle around the lake with width/height == aspect."""
    minx, miny, maxx, maxy = lake.geom.bounds
    w, h = maxx - minx, maxy - miny
    m = max(w, h) * pad
    w, h = w + 2 * m, h + 2 * m
    if w / h < aspect:
        w = h * aspect
    else:
        h = w / aspect
    cx, cy = (minx + maxx) / 2, (miny + maxy) / 2
    return box(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)


def frame_bbox_ll(frame: Polygon, proj: Projector, extra: float = 0.02):
    """(south, west, north, east) covering the projected frame."""
    minx, miny, maxx, maxy = frame.bounds
    dx, dy = (maxx - minx) * extra, (maxy - miny) * extra
    xs = [minx - dx, (minx + maxx) / 2, maxx + dx]
    ys = [miny - dy, (miny + maxy) / 2, maxy + dy]
    pts = [proj.to_lonlat(x, y) for x in xs for y in ys]
    lons, lats = zip(*pts)
    return min(lats), min(lons), max(lats), max(lons)


@dataclass
class Context:
    roads: dict = field(default_factory=lambda: {"major": [], "mid": [], "minor": []})
    water: object = None          # nearby lakes / ponds / river areas (+ sea from coastline)
    rivers: list = field(default_factory=list)
    streams: list = field(default_factory=list)
    places: list = field(default_factory=list)  # (name, x, y, rank) in projected metres, best first


PLACE_RANK = {"city": 0, "town": 1, "village": 2}


def build_places(data: dict, proj: Projector, frame: Polygon, lake_geom, inset: float = 0.06) -> list:
    """Towns worth labelling: inside the map (away from its edge), on land, cities and towns before
    villages, then by population."""
    minx, miny, maxx, maxy = frame.bounds
    dx, dy = (maxx - minx) * inset, (maxy - miny) * inset
    inner = box(minx + dx, miny + dy, maxx - dx, maxy - dy)
    out = []
    for el in data.get("elements", []):
        t = el.get("tags", {})
        x, y = proj.fwd.transform(el["lon"], el["lat"])
        pt = Point(x, y)
        if not inner.contains(pt) or lake_geom.contains(pt):
            continue
        try:
            pop = int(str(t.get("population", "0")).replace(",", "").split()[0])
        except ValueError:
            pop = 0
        out.append((t["name"], x, y, PLACE_RANK.get(t.get("place"), 3), pop))
    out.sort(key=lambda r: (r[3], -r[4]))
    return [(n, x, y, r) for n, x, y, r, _ in out]


def build_roads(features: list[dict], proj: Projector, clip: Polygon) -> dict:
    out = {"major": [], "mid": [], "minor": []}
    for f in features:
        if f["kind"] != "road":
            continue
        line = proj.project(f["geom"]).intersection(clip)
        if line.is_empty:
            continue
        hw = f["tags"].get("highway", "")
        cls = "major" if hw in MAJOR else "mid" if hw in MID else "minor"
        out[cls].append(line)
    return out


def build_water(features: list[dict], proj: Projector, clip: Polygon, exclude_ref: str):
    polys, rivers, streams, coast, shore, markers = [], [], [], [], [], []
    for f in features:
        kind = f["kind"]
        if f["ref"] == exclude_ref or kind == "road":
            continue
        g = proj.project(f["geom"])
        if kind == "coastline":
            coast.append(g)
        elif kind == "shore":
            shore.append((g, f["tags"].get("role", "outer")))
        elif kind == "waterway":
            line = g.intersection(clip)
            if not line.is_empty:
                (streams if f["tags"].get("waterway") == "stream" else rivers).append(line)
        elif kind == "water":
            if not g.is_valid:
                g = g.buffer(0)
            g = g.intersection(clip)
            if not g.is_empty:
                polys.append(g)
    sea = coastline_water(coast, clip)
    if sea is not None:
        polys.append(sea)
    if shore:
        roads = [proj.project(f["geom"]) for f in features if f["kind"] == "road"]
        big = partial_lake_water(shore, roads + rivers + streams + polys, clip)
        if big is not None:
            polys.append(big)
    water = unary_union(polys) if polys else None
    return water, rivers, streams


def coastline_water(coast: list, clip: Polygon):
    """Water side of OSM coastline (land is on the left of each way) inside the frame."""
    if not coast:
        return None
    pieces = [c.intersection(clip) for c in coast]
    pieces = [p for p in pieces if not p.is_empty]
    if not pieces:
        return None
    faces = list(polygonize(unary_union(pieces + [clip.exterior])))
    if not faces:
        return None
    tree = STRtree(faces)
    votes = [0] * len(faces)
    eps = 3.0  # metres
    for line in coast:
        cs = list(line.coords)
        step = max(1, len(cs) // 200)
        for i in range(0, len(cs) - 1, step):
            (x1, y1), (x2, y2) = cs[i], cs[i + 1]
            dx, dy = x2 - x1, y2 - y1
            ln = (dx * dx + dy * dy) ** 0.5
            if ln == 0:
                continue
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            nx, ny = dy / ln, -dx / ln  # right-hand normal -> water side
            for px, py, v in ((mx + nx * eps, my + ny * eps, 1), (mx - nx * eps, my - ny * eps, -1)):
                p = Point(px, py)
                for idx in tree.query(p):
                    if faces[idx].contains(p):
                        votes[idx] += v
    water = [f for f, v in zip(faces, votes) if v > 0]
    return unary_union(water) if water else None


def partial_lake_water(shore: list, land_markers: list, clip: Polygon):
    """Water side of a lake we only have part of (e.g. Lake Michigan cut by a state extract).

    The shoreline pieces split the frame into regions; regions containing no roads, rivers or
    other lakes are open water. Closed inner rings (islands) are put back as land.
    """
    lines = [g.intersection(clip) for g, _ in shore]
    lines = [g for g in lines if not g.is_empty]
    if not lines:
        return None
    faces = list(polygonize(unary_union(lines + [clip.exterior])))
    if len(faces) < 2:
        return None
    tree = STRtree(faces)
    hits = [0] * len(faces)
    for m in land_markers:
        if m.is_empty:
            continue
        p = m.representative_point() if m.geom_type.endswith("Polygon") else m.interpolate(0.5, normalized=True)
        for idx in tree.query(p):
            if faces[idx].contains(p):
                hits[idx] += 1
    water = [f for f, h in zip(faces, hits) if h <= 1]  # tolerate a stray bridge or pier
    if not water:
        return None
    islands = [Polygon(g.coords) for g, role in shore
               if role == "inner" and g.is_closed and len(g.coords) >= 4]
    result = unary_union(water)
    if islands:
        result = result.difference(unary_union(islands))
    return result


def as_polygons(geom) -> list[Polygon]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, MultiPolygon):
        return list(geom.geoms)
    if hasattr(geom, "geoms"):
        return [g for sub in geom.geoms for g in as_polygons(sub)]
    return []

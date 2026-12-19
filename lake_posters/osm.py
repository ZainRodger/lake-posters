"""OpenStreetMap data via the Overpass API, cached on disk."""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

import requests

DEFAULT_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
CACHE_DIR = Path(__file__).resolve().parent.parent / "cache" / "overpass"
USER_AGENT = "lake-posters/0.1 (map poster generator)"

ROAD_CLASSES = (
    "motorway|trunk|primary|secondary|tertiary|unclassified|residential|living_street"
    "|motorway_link|trunk_link|primary_link|secondary_link|tertiary_link"
)


def run_query(query: str, label: str = "") -> dict:
    """Run an Overpass query, returning cached JSON when we have it."""
    key = hashlib.sha1(query.encode()).hexdigest()[:16]
    path = CACHE_DIR / f"{key}.json"
    if path.exists():
        return json.loads(path.read_text())

    env = os.environ.get("OVERPASS_URL", "").strip()
    urls = [u.strip() for u in env.split(",") if u.strip()] or DEFAULT_URLS
    last_err, delay = None, 10
    for rnd in range(6):  # rounds over all servers, waiting longer each round
        for url in urls:
            host = url.split("/")[2]
            print(f"  fetching {label or 'OSM data'} from {host}…", flush=True)
            try:
                r = requests.post(url, data={"data": query},
                                  headers={"User-Agent": USER_AGENT}, timeout=300)
            except requests.RequestException as e:
                last_err = f"{host}: {type(e).__name__}"
                continue
            try:
                data = r.json() if r.status_code == 200 else None
            except ValueError:  # busy servers answer 200 with an HTML error page
                data = None
            remark = (data or {}).get("remark", "")
            if data is not None and "runtime error" not in remark.lower():
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(data))
                return data
            msg = remark or re.sub(r"<[^>]+>|\s+", " ", r.text)[-200:].strip()
            if data is not None and "timeout" not in remark.lower() and "busy" not in remark.lower():
                raise RuntimeError(f"Overpass error from {host}: {remark}")
            last_err = f"{host}: HTTP {r.status_code} {msg}"
        print(f"  all servers busy; waiting {delay}s ({last_err[:120]})", flush=True)
        time.sleep(delay)
        delay = min(delay * 2, 120)
    raise RuntimeError(f"All Overpass servers failed; last error: {last_err}")


def _regex_literal(name: str) -> str:
    return re.sub(r'([\\^$.|?*+()\[\]{}"])', r"\\\1", name)


def find_lake(name: str, state_iso: str) -> dict:
    """Every water body in the state whose name matches exactly (any case)."""
    pat = _regex_literal(name)
    q = f"""[out:json][timeout:180];
area["ISO3166-2"="{state_iso}"]["admin_level"="4"]->.st;
(
  way["natural"="water"]["name"~"^{pat}$",i](area.st);
  relation["natural"="water"]["name"~"^{pat}$",i](area.st);
);
out geom;"""
    return run_query(q, f"outline of {name}")


def fetch_by_id(osm_type: str, osm_id: int) -> dict:
    q = f"[out:json][timeout:180];{osm_type}({osm_id});out geom;"
    return run_query(q, f"{osm_type} {osm_id}")


def fetch_roads(bbox: tuple[float, float, float, float]) -> dict:
    s, w, n, e = (round(v, 5) for v in bbox)
    q = f"""[out:json][timeout:300];
way["highway"~"^({ROAD_CLASSES})$"]({s},{w},{n},{e});
out geom;"""
    return run_query(q, "roads")


def fetch_water(bbox: tuple[float, float, float, float]) -> dict:
    s, w, n, e = (round(v, 5) for v in bbox)
    b = f"({s},{w},{n},{e})"
    q = f"""[out:json][timeout:300];
(
  way["natural"="water"]{b};
  relation["natural"="water"]{b};
  way["waterway"="riverbank"]{b};
  relation["waterway"="riverbank"]{b};
  way["waterway"~"^(river|stream|canal)$"]{b};
  way["natural"="coastline"]{b};
);
out geom;"""
    return run_query(q, "nearby water")


def fetch_places(bbox: tuple[float, float, float, float]) -> dict:
    """Named cities, towns and villages (nodes) in the box, for the town labels."""
    from .pbf import local_places
    local = local_places(bbox)  # town nodes from the state extracts on disk, when they cover the box
    if local is not None:
        return local
    s, w, n, e = (round(v, 5) for v in bbox)
    q = f"""[out:json][timeout:120];
node["place"~"^(city|town|village)$"]["name"]({s},{w},{n},{e});
out;"""
    return run_query(q, "towns")

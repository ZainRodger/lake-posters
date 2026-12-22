"""One short name (slug) per lake, even when two lakes share a name.

A lake that is already listed keeps the name it has. A new one gets the plain slug (gull-lake) if no other lake has it.
Any other lake with that name gets its state added (gull-lake-mi), and its map id too if that still clashes.
"""
from __future__ import annotations

import csv
import json

from .styles import ROOT, slug

RANKING = ROOT / "data" / "lake_ranking.csv"
LISTINGS = ROOT / "data" / "listings.json"


def _rows() -> list[dict]:
    with open(RANKING) as f:
        return list(csv.DictReader(f))


def key(name: str, state: str, osm_ref: str) -> str:
    """The slug for this lake: its folder, file names and record in listings.json."""
    plain, mine = slug(name), osm_ref.split("/")[-1]
    listed = json.loads(LISTINGS.read_text()) if LISTINGS.exists() else {}
    for known, rec in listed.items():  # a lake keeps the name it was listed under
        if rec.get("lake_id") == mine:
            return known
    if plain not in listed and not [r for r in _rows() if slug(r["lake"]) == plain and r["osm_ref"].split("/")[-1] != mine]:
        return plain
    twin = [r for r in _rows() if slug(r["lake"]) == plain and r["state"] == state
            and r["osm_ref"].split("/")[-1] != mine]
    return f"{plain}-{state.lower()}" + (f"-{mine}" if twin else "")


def find(lake_slug: str) -> dict:
    """The ranking row for a slug."""
    hits = [r for r in _rows() if key(r["lake"], r["state"], r["osm_ref"]) == lake_slug]
    if len(hits) != 1:
        same = [key(r["lake"], r["state"], r["osm_ref"]) for r in _rows() if slug(r["lake"]) == lake_slug]
        raise KeyError(f"{lake_slug}: " + (f"more than one lake has this name, use one of {same}" if same
                                           else "not in data/lake_ranking.csv"))
    return hits[0]

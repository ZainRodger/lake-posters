"""Publish lakes to Etsy and route their orders to Printful.

    python -m lake_posters.publish live  <lake-slug> [...]   # the one to use: draft, print files, activate, link
    python -m lake_posters.publish etsy  <lake-slug> [...]   # Etsy listing only; stays a draft until files are ok
    python -m lake_posters.publish files <lake-slug> [...]   # put the 4 print files in Printful's library
    python -m lake_posters.publish link  <lake-slug> [...]   # map Printful sync variants -> catalog variant + file
    python -m lake_posters.publish status

A listing only goes on sale once Printful holds a good print file for every style. Printful can only
import a listing that is already on Etsy, so the last step (linking) still follows activation.
Lakes that share a name get the state in their slug (gull-lake-mi); see lakes.py.

Route (Printful API docs, read 2026-12-19): the Products API "will never support creating and managing
products in external platforms", so listings are created with the Etsy API. Printful imports them as
Sync Products (seconds to hours later); PUT /sync/variant/{id} then assigns each one a catalog variant
and print file, and Printful imports and fulfils orders for synced variants.

Print files must reach Printful by public URL (data: URLs are refused; Etsy's CDN caps photos at
3000 px, i.e. 125 DPI at 18x24). printfile_jpegs() writes one 5400x7200 JPEG per style to
output/printfiles/<lake>/ for upload to a public host; PRINT_URLS (data/print_urls.json) maps each to
its URL. The 12x16 renders are the 18x24 layout scaled (same 3:4 ratio; mean pixel difference
1.6/255), so one file per style serves both sizes.

State: data/listings.json (listing ids, SKUs, Printful file ids). Never creates or edits orders,
and never touches billing or payment settings.
"""
from __future__ import annotations

import hashlib
import io
import json
import sys
import time
from pathlib import Path

import requests
from PIL import Image  # noqa: E402

from . import etsy, lakes, photos
from .listings import STYLE_ORDER, lake_info, make_description, make_tags, make_title
from .pricing import VARIANTS, _pf, load as load_prices
from .styles import ROOT, slug

OUTPUT = ROOT / "output"
MOCKS = OUTPUT / "mockups"
STATE = ROOT / "data" / "listings.json"
SHOP = json.loads((ROOT / "data" / "etsy_shop.json").read_text())
TAXONOMY_ID = 2078  # Art & Collectibles > Prints > Digital Prints
PROP_STYLE, PROP_SIZE, PROP_PAPER = 513, 514, 516  # Custom1-3 (510 Style and 500 Finish are deprecated)
STYLE_CODE = {"Classic Navy": "CN", "Sandbar": "SB", "Pine": "PI", "Sunset": "SS"}
SIZE_CODE = {"12x16 in": "1216", "18x24 in": "1824"}
PAPER_CODE = {"Enhanced Matte": "M", "Premium Luster": "L"}
QUANTITY = 999
TEXT_VERSION = 2  # bump when titles, tags or descriptions change; older listings are updated
PHOTO_SET = 3     # bump when the photos or the poster art change; older listings get new images,
                  # and new print files first if the art differs from what Printful holds
# Listing attributes for taxonomy 2078: property_id -> (value_ids, values)
ATTRIBUTES = {
    145330288558: ([2342], ["Unframed"]),                      # Framing
    406291158455: ([3460], ["Vertical"]),                      # Orientation
    570246213621: ([5175], ["1"]),                             # Number of pieces
    570246213622: ([5171], ["3:4"]),                           # Aspect ratio
    145330288652: ([2393, 2395], ["Minimalist", "Rustic"]),    # Home style
    145330288592: ([2351, 2354, 2352, 2353], ["Living room", "Bedroom", "Office", "Entryway"]),  # Room
    400394338806: ([3644], ["Landscape & scenery"]),           # Art subject
    148789511775: ([2316], ["No"]),                            # Can be personalized
}


_SNAP: dict[str, str] = {}  # each lake's record as last read, so a save only writes lakes this process changed


def load_state() -> dict:
    st = json.loads(STATE.read_text()) if STATE.exists() else {}
    _SNAP.update({k: json.dumps(v, sort_keys=True) for k, v in st.items()})
    return st


def save_state(st: dict) -> None:
    """Several batch jobs share the file: lock it, re-read it and write back only the changed lakes."""
    import fcntl
    with open(STATE.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cur = json.loads(STATE.read_text()) if STATE.exists() else {}
        for k, v in st.items():
            enc = json.dumps(v, sort_keys=True)
            if _SNAP.get(k) != enc:
                cur[k] = v
                _SNAP[k] = enc
        tmp = STATE.with_suffix(".tmp")
        tmp.write_text(json.dumps(cur, indent=2, sort_keys=True))
        tmp.replace(STATE)


def sku(lake_id: str, style: str, size: str, paper: str) -> str:
    return f"LL-{lake_id}-{STYLE_CODE[style]}-{SIZE_CODE[size]}-{PAPER_CODE[paper]}"


def lake_id(lake_slug: str) -> str:
    """Short stable id: the OSM relation/way number from the ranking."""
    return lakes.find(lake_slug)["osm_ref"].split("/")[1]


def _record(st: dict, lake_slug: str) -> dict:
    if lake_slug not in st:
        raise RuntimeError(f"{lake_slug}: no listing yet. Run `live {lake_slug}`, which makes a draft first.")
    return st[lake_slug]


def check_same_lake(lake_slug: str, info: dict) -> None:
    """Stop if the rendered poster is a different lake that shares the name (Gull Lake MI vs MN)."""
    row = lakes.find(lake_slug)
    if row["state"] != info["abbr"]:
        raise RuntimeError(f"{lake_slug}: the posters in output/ are for {info['name']}, {info['abbr']}, but this "
                           f"listing is the {row['state']} lake. Nothing was changed.")


def art_id(lake_slug: str) -> str:
    """Fingerprint of the poster art, so new photos never go up over old print files."""
    h = hashlib.sha256()
    for style in STYLE_ORDER:
        p = poster(lake_slug, style, "18x24 in")
        if p.exists():
            with Image.open(p) as im:
                h.update(style.encode() + im.convert("RGB").tobytes())
    return h.hexdigest()[:16]


def files_ready(rec: dict, styles: list[str]) -> bool:
    """Printful holds a good print file for every style."""
    files = rec.get("printful_files", {})
    return all(files.get(STYLE_CODE[s], {}).get("status") == "ok" for s in styles)


def poster(lake_slug: str, style: str, size: str) -> Path:
    return OUTPUT / lake_slug / f"{lake_slug}_{slug(style)}_{size.split()[0]}.png"


def photo_jpeg(path: Path) -> bytes:
    """Flat listing photo: the poster at Etsy's 3000 px maximum."""
    im = Image.open(path).convert("RGB")
    im.thumbnail((3000, 3000), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    return buf.getvalue()


PRINT_URLS = ROOT / "data" / "print_urls.json"


def printfile_jpegs(lake_slug: str) -> list[Path]:
    """One full-resolution print file per style (18x24 in at 300 DPI), for the public host."""
    out = OUTPUT / "printfiles" / lake_slug
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for style in STYLE_ORDER:
        src = poster(lake_slug, style, "18x24 in")
        dst = out / f"{lake_slug}_{slug(style)}_18x24.jpg"
        if src.exists() and (not dst.exists() or dst.stat().st_mtime < src.stat().st_mtime):
            Image.open(src).convert("RGB").save(dst, "JPEG", quality=95, subsampling=0, dpi=(300, 300))
        if dst.exists():
            paths.append(dst)
    return paths


# ---------------- Etsy ----------------

def inventory(lake_slug: str, styles: list[str], lid: str) -> dict:
    prices = load_prices()
    products = []
    for style in styles:
        for size in SIZE_CODE:
            for paper in PAPER_CODE:
                products.append({
                    "sku": sku(lid, style, size, paper),
                    "property_values": [
                        {"property_id": PROP_STYLE, "property_name": "Style", "value_ids": [], "values": [style]},
                        {"property_id": PROP_SIZE, "property_name": "Size", "value_ids": [], "values": [size]},
                        {"property_id": PROP_PAPER, "property_name": "Paper", "value_ids": [], "values": [paper]}],
                    "offerings": [{"price": prices[(size, paper)], "quantity": QUANTITY, "is_enabled": True,
                                   "readiness_state_id": SHOP["readiness_state_id"]}]})
    return {"products": products, "price_on_property": [PROP_STYLE, PROP_SIZE, PROP_PAPER],
            "quantity_on_property": [], "sku_on_property": [PROP_STYLE, PROP_SIZE, PROP_PAPER],
            "readiness_state_on_property": []}


def refresh_text(lake_slug: str) -> None:
    """Bring an existing listing's title, tags, description and section up to the current copy."""
    st = load_state()
    rec = st[lake_slug]
    info = lake_info(lake_slug)
    check_same_lake(lake_slug, info)
    styles = [s for s in STYLE_ORDER if s in info["styles"]]
    res = etsy.call("PATCH", f"/shops/{SHOP['shop_id']}/listings/{rec['listing_id']}", data={
        "title": make_title(info), "description": make_description(info, styles),
        "tags": ",".join(make_tags(info)), "shop_section_id": SHOP["sections"][info["abbr"]]})
    rec["title"] = res["title"]
    rec["text_version"] = TEXT_VERSION
    save_state(st)


def publish_etsy(lake_slug: str, activate: bool = True) -> dict:
    """Create or update the Etsy listing. It is only put on sale if Printful has its print files."""
    check_same_lake(lake_slug, lake_info(lake_slug))
    if load_state().get(lake_slug, {}).get("listing_id") and \
            load_state()[lake_slug].get("text_version") != TEXT_VERSION:
        refresh_text(lake_slug)
    st = load_state()
    rec = st.get(lake_slug, {})
    info = lake_info(lake_slug)
    styles = [s for s in STYLE_ORDER if s in info["styles"]]
    for style in styles:
        for size in SIZE_CODE:
            if not poster(lake_slug, style, size).exists():
                raise RuntimeError(f"{lake_slug}: missing {poster(lake_slug, style, size).name}")
    lid = lake_id(lake_slug)
    sid = SHOP["shop_id"]
    prices = load_prices()

    if not rec.get("listing_id"):
        # If an earlier run was cut off before Etsy's reply arrived, its draft is already there: use it.
        known = {v.get("listing_id") for v in st.values()}
        lost = [x for x in etsy.all_listings(sid, "draft")
                if x["title"] == make_title(info) and x["listing_id"] not in known]
        res = lost[0] if lost else etsy.call("POST", f"/shops/{sid}/listings", data={
            "quantity": QUANTITY, "title": make_title(info), "description": make_description(info, styles),
            "price": min(prices.values()), "who_made": "i_did", "when_made": "made_to_order",
            "taxonomy_id": TAXONOMY_ID, "is_supply": "false", "type": "physical",
            "shipping_profile_id": SHOP["shipping_profile_id"], "return_policy_id": SHOP["return_policy_id"],
            "readiness_state_id": SHOP["readiness_state_id"],
            "production_partner_ids": ",".join(str(i) for i in SHOP["production_partner_ids"]),
            "tags": ",".join(make_tags(info)), "materials": "Paper,Archival ink",
            "shop_section_id": SHOP["sections"][info["abbr"]],
            "should_auto_renew": "true", "is_customizable": "true", "is_taxable": "true",
            "item_dimensions_unit": "in"})
        rec = {"listing_id": res["listing_id"], "lake_id": lid, "title": res["title"], "text_version": TEXT_VERSION,
               "state": "draft"}
        st[lake_slug] = rec
        save_state(st)
    listing_id = rec["listing_id"]

    if rec.get("photo_set") != PHOTO_SET:
        if rec.get("state") == "active" and not (files_ready(rec, styles) and rec.get("art") == art_id(lake_slug)):
            raise RuntimeError(f"{lake_slug}: photos not changed, because Printful doesn't have print files for this "
                               f"art yet. Run `live {lake_slug}`, which sends them first.")
        old = [im["listing_image_id"] for im in etsy.call("GET", f"/listings/{listing_id}/images")["results"]]
        ph = photos.build(lake_slug)
        framed, room_pf = printful_mockups(lake_slug)
        n, stl = info["name"], info["state"]
        shots = []
        if FRAMED_FIRST and framed:
            shots.append((framed, f"{n} map print shown in a black frame on a wall. Frame not included: the print ships unframed"))
        shots.append((ph["hero"], f"{n}, {stl} map print, Classic Navy style, unframed poster"))
        if room_pf:
            shots.append((room_pf, f"{n} map poster, unframed, on a wall above a sideboard"))
        shots += [(ph["detail"], f"Close-up of the {n} print at actual size: shoreline, roads and towns"),
                  (ph["sizes"], f"{n} poster in 12x16 and 18x24 inches, shown to scale"),
                  (ph["unframed"], f"The {n} poster as it arrives: an unframed print")]
        shots += [(ph[f"style:{s_}"], f"{n} map print in the {s_} style. Map data OpenStreetMap contributors.")
                  for s_ in styles]
        if len(old) + len(shots) > 20:  # Etsy's limit; uploads come before deletes, so both sets must fit
            raise RuntimeError(f"{lake_slug}: {len(old)} old + {len(shots)} new photos is over Etsy's 20.")
        ids = {}
        for rank, (path, alt) in enumerate(shots, 1):
            r = etsy.call("POST", f"/shops/{sid}/listings/{listing_id}/images",
                          files={"image": (path.name, path.read_bytes(), "image/jpeg")},
                          data={"rank": rank, "alt_text": alt[:250]})
            ids[path.name] = r["listing_image_id"]
        now = {im["listing_image_id"]: im for im in etsy.call("GET", f"/listings/{listing_id}/images")["results"]}
        if not set(ids.values()) <= set(now):
            raise RuntimeError(f"{lake_slug}: new photos not all on the listing; old photos left in place.")
        for im in old:  # only now, with every new photo confirmed, do the old ones go
            if im not in ids.values():
                etsy.call("DELETE", f"/shops/{sid}/listings/{listing_id}/images/{im}")
        rec["style_images"] = {s_: ids[ph[f"style:{s_}"].name] for s_ in styles}
        rec["room_photo"] = bool(room_pf)
        rec["room_photo_source"] = "printful" if room_pf else None
        rec["room_image_id"] = ids.get(room_pf.name) if room_pf else None
        rec["framed_image_id"] = ids.get(framed.name) if (FRAMED_FIRST and framed) else None
        rec["photo_set"] = PHOTO_SET
        rec["photo_art"] = art_id(lake_slug)
        rec.pop("images_done", None)
        rec.pop("variation_images_done", None)
        save_state(st)

    price_sig = {f"{k[0]}|{k[1]}": v for k, v in prices.items()}
    if not rec.get("inventory_done") or rec.get("prices") != price_sig:
        etsy.call("PUT", f"/listings/{listing_id}/inventory", params={"max_variations_supported": "3"},
                  json=inventory(lake_slug, styles, lid))
        rec["inventory_done"] = True
        rec["prices"] = price_sig
        rec.pop("variation_images_done", None)
        rec["skus"] = [p["sku"] for p in inventory(lake_slug, styles, lid)["products"]]
        save_state(st)

    if not rec.get("variation_images_done"):
        vids = {}
        for prod in etsy.call("GET", f"/listings/{listing_id}/inventory")["products"]:
            for pv in prod["property_values"]:
                if pv["property_id"] == PROP_STYLE and pv["value_ids"]:
                    vids[pv["values"][0]] = pv["value_ids"][0]
        etsy.call("POST", f"/shops/{sid}/listings/{listing_id}/variation-images", json={"variation_images": [
            {"property_id": PROP_STYLE, "value_id": vids[s_], "image_id": rec["style_images"][s_]}
            for s_ in styles if s_ in vids]})
        rec["variation_images_done"] = True
        save_state(st)

    if not rec.get("attributes_done"):
        for pid, (vids_, vals) in ATTRIBUTES.items():
            etsy.call("PUT", f"/shops/{sid}/listings/{listing_id}/properties/{pid}",
                      data={"value_ids": ",".join(map(str, vids_)), "values": ",".join(vals)})
        rec["attributes_done"] = True
        save_state(st)

    ready = files_ready(rec, styles) and rec.get("art") == rec.get("photo_art")  # same design in photos and prints
    if activate and rec.get("state") != "active" and not ready:
        print(f"{lake_slug}: left as a draft, because Printful doesn't have the print files for these photos yet. "
              f"Run `live {lake_slug}`.", flush=True)
        return rec
    if activate and rec.get("state") != "active":
        res = etsy.call("PATCH", f"/shops/{sid}/listings/{listing_id}", data={"state": "active"})
        rec["state"] = res["state"]
        rec["url"] = res.get("url", f"https://www.etsy.com/listing/{listing_id}")
        save_state(st)
    return rec


# ---------------- Printful ----------------

def printful_files(lake_slug: str, field: str = "printful_files") -> dict:
    """Printful file-library ids for the lake's print files (one per style, from Etsy's originals)."""
    st = load_state()
    rec = _record(st, lake_slug)
    files = rec.setdefault(field, {})
    urls = json.loads(PRINT_URLS.read_text()).get(lake_slug, {}) if PRINT_URLS.exists() else {}
    if not urls:
        raise RuntimeError(f"{lake_slug}: no public print-file URLs in {PRINT_URLS.name}")
    for style, url in urls.items():
        key = STYLE_CODE[style]
        if files.get(key, {}).get("status") == "ok":
            continue
        if not files.get(key) or files[key].get("status") == "failed":  # a failed file is sent again
            from .private_host import temp_url  # the repo is private: Printful gets a short-lived link, never stored
            res = _pf("POST", "/v2/files", json={"url": temp_url(url),
                                                  "filename": f"{lake_slug}_{slug(style)}_18x24.jpg"})["data"]
            files[key] = {"id": res["id"], "url": url, "status": res.get("status")}
            save_state(st)
        for _ in range(60):
            f = _pf("GET", f"/v2/files/{files[key]['id']}")["data"]
            if f["status"] in ("ok", "failed"):
                break
            time.sleep(5)
        files[key].update(status=f["status"], width=f.get("width"), height=f.get("height"), dpi=f.get("dpi"))
        save_state(st)
        if f["status"] != "ok":
            raise RuntimeError(f"{lake_slug} {style}: Printful file status {f['status']}")
    return files


def _check_public(url: str) -> None:
    """Printful downloads print files with no login, so a private host fails. Say so before sending."""
    code = requests.request("HEAD", url, timeout=60, allow_redirects=True).status_code
    if code != 200:
        why = ("GitHub is busy, so try again in a few minutes." if code in (429, 500, 502, 503, 504) else
               "The print-file repo is private, so new art needs a public link before it can be printed.")
        raise RuntimeError(f"Printful can't download {url} (it answers {code} without a login). {why}")


def _pf_put_variant(sv_id: int, body: dict) -> dict:
    for attempt in range(6):
        try:
            return _pf("PUT", f"/sync/variant/{sv_id}", json=body)
        except requests.HTTPError as e:
            if e.response.status_code == 429:  # 10 per 60 s, then a 60 s lockout
                time.sleep(65)
                continue
            raise RuntimeError(f"PUT /sync/variant/{sv_id}: {e.response.status_code} {e.response.text[:300]}")
    raise RuntimeError(f"PUT /sync/variant/{sv_id}: rate limited")


def printful_link(lake_slug: str) -> dict:
    """Assign every Printful sync variant of the lake's listing a catalog variant and print file."""
    st = load_state()
    rec = _record(st, lake_slug)
    files = rec.get("printful_files", {})
    if not files:
        raise RuntimeError(f"{lake_slug}: no print files in Printful yet. Run `live {lake_slug}`.")
    if rec.get("art") and rec.get("photo_art") and rec["art"] != rec["photo_art"]:
        raise RuntimeError(f"{lake_slug}: the listing's photos and print files are from different versions of the "
                           f"poster. Run `live {lake_slug}`, which brings them back in line.")
    try:
        sp = _pf("GET", f"/sync/products/@{rec['listing_id']}")["result"]
    except requests.HTTPError as e:
        if e.response.status_code == 404:
            return {"status": "not imported by Printful yet"}
        raise
    linked = rec.setdefault("printful_linked", [])
    for sv in sp["sync_variants"]:
        code = sv.get("sku") or ""
        if code in linked:
            continue
        parts = code.split("-")
        if len(parts) != 5 or parts[0] != "LL":
            raise RuntimeError(f"{lake_slug}: unexpected SKU {code!r} on sync variant {sv['id']}")
        style = {v: k for k, v in STYLE_CODE.items()}[parts[2]]
        size = {v: k for k, v in SIZE_CODE.items()}[parts[3]]
        paper = {v: k for k, v in PAPER_CODE.items()}[parts[4]]
        f = files[parts[2]]
        _pf_put_variant(sv["id"], {"variant_id": VARIANTS[(size, paper)], "files": [{"type": "default", "id": f["id"]}]})  # Printful's own copy
        linked.append(code)
        save_state(st)
    sp = _pf("GET", f"/sync/products/@{rec['listing_id']}")["result"]
    rec["printful_sync_product_id"] = sp["sync_product"]["id"]
    rec["printful_synced"] = sp["sync_product"]["synced"]
    rec["printful_variants"] = sp["sync_product"]["variants"]
    save_state(st)
    return {"synced": rec["printful_synced"], "variants": rec["printful_variants"]}


# ---------------- public print-file host: a GitHub repo, one short-lived branch per lake ----------------

HOST_REPO = Path("/home/user/lake-poster-printfiles")
HOST_SLUG = "ZainRodger/lake-poster-printfiles"


def _git(*args: str) -> str:
    import subprocess
    return subprocess.run(["git", "-C", str(HOST_REPO), *args], check=True, capture_output=True, text=True).stdout


def host_branch(lake_slug: str) -> str:
    """One branch per version of the art, so a redesign never reuses a link that may be cached."""
    return f"pf3/{lake_slug}-{art_id(lake_slug)[:8]}"


def host_push(lake_slug: str) -> dict:
    """Push the lake's print files on their own branch and record their raw URLs.
    (pf/ and pf2/ hold earlier files; this session's proxy cannot delete branches, so new files use pf3/.)"""
    import shutil
    files = printfile_jpegs(lake_slug)
    branch = host_branch(lake_slug)
    _git("checkout", "-qf", "main")
    host_delete(lake_slug)  # left over if an earlier push failed
    _git("checkout", "-q", "--orphan", branch)
    _git("rm", "-rqf", "--ignore-unmatch", ".")
    for f in files:
        shutil.copy2(f, HOST_REPO / f.name)
    _git("add", *[f.name for f in files])
    _git("-c", "user.name=lake-posters", "-c", "user.email=lake-posters@users.noreply.github.com",
         "commit", "-qm", f"Print files: {lake_slug}")
    for attempt in range(4):
        try:
            _git("push", "-q", "-f", "origin", branch)
            break
        except Exception:
            time.sleep(5 * 2 ** attempt)
    else:
        raise RuntimeError(f"push of {branch} failed")
    _git("checkout", "-q", "main")
    for f in files:
        (HOST_REPO / f.name).unlink(missing_ok=True)
    urls = {s: f"https://raw.githubusercontent.com/{HOST_SLUG}/{branch}/{lake_slug}_{slug(s)}_18x24.jpg"
            for s in STYLE_ORDER if any(f.name == f"{lake_slug}_{slug(s)}_18x24.jpg" for f in files)}
    allurls = json.loads(PRINT_URLS.read_text()) if PRINT_URLS.exists() else {}
    allurls[lake_slug] = urls
    PRINT_URLS.write_text(json.dumps(allurls, indent=2, sort_keys=True))
    return urls


def host_delete(lake_slug: str) -> None:
    """Drop the local branch. Remote branch deletes are refused by this session's git proxy, so the
    remote copies stay until the owner deletes the repo or makes it private (Printful keeps its own copy)."""
    if _git("branch", "--list", host_branch(lake_slug)).strip():
        _git("branch", "-qD", host_branch(lake_slug))


def go_live(lake_slug: str, wait_import_s: int = 4 * 3600) -> dict:
    """Draft on Etsy, print files to Printful, activate, wait for Printful's import, link every variant.
    On a listing that is already live, changed art goes to Printful before the photos change. The 16 sizes are
    linked right after the photos, so for a few minutes an order could still print the earlier design. If a run
    stops in between, run `live` again to finish it."""
    info = lake_info(lake_slug)
    check_same_lake(lake_slug, info)
    styles = [s for s in STYLE_ORDER if s in info["styles"]]
    if not load_state().get(lake_slug, {}).get("listing_id"):
        publish_etsy(lake_slug, activate=False)
    st = load_state()
    rec = st[lake_slug]
    art = art_id(lake_slug)
    if rec.get("state") != "active" and rec.get("photo_art") != art:
        rec.pop("photo_set", None)  # a draft made from older art gets its photos again
        save_state(st)
    behind = rec.get("art") != art and (rec.get("photo_set") != PHOTO_SET
                                        or rec.get("photo_art") not in (None, rec.get("art")))
    if rec.get("state") == "active" and rec.get("art") and rec["art"] != art and not behind:
        print(f"{lake_slug}: the poster files changed, but the listing keeps the earlier design. "
              f"Raise PHOTO_SET to put the new one on sale.", flush=True)
    if not files_ready(rec, styles) or behind:
        # New files go in beside the old ones and only take over once Printful has all of them.
        if rec.get("next_art") != art:
            import shutil
            for d in (OUTPUT / "printfiles", photos.PHOTOS):  # made from other art, whatever their dates say
                shutil.rmtree(d / lake_slug, ignore_errors=True)
            rec.update(next_art=art, next_files={})
            save_state(st)
        urls = json.loads(PRINT_URLS.read_text()).get(lake_slug, {}) if PRINT_URLS.exists() else {}
        if not urls or not all(f"/{host_branch(lake_slug)}/" in u for u in urls.values()):
            host_push(lake_slug)
        printful_files(lake_slug, "next_files")
        st = load_state()
        rec = st[lake_slug]
        rec.update(printful_files=rec.pop("next_files"), art=rec.pop("next_art"), printful_linked=[])
        rec.pop("printful_synced", None)
        save_state(st)
    publish_etsy(lake_slug, activate=True)
    t0 = time.time()
    while True:
        res = printful_link(lake_slug)
        if res.get("synced") == res.get("variants") == len(load_state()[lake_slug]["skus"]):
            break
        if time.time() - t0 > wait_import_s:
            raise RuntimeError(f"{lake_slug}: Printful import/link incomplete after {wait_import_s}s: {res}")
        time.sleep(60)
    host_delete(lake_slug)
    return load_state()[lake_slug]


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    cmd, lakes = argv[0], argv[1:]
    for lk in lakes:
        fn = {"etsy": publish_etsy, "files": printful_files, "link": printful_link, "host": host_push,
              "live": go_live}[cmd]
        print(lk, json.dumps(fn(lk))[:400], flush=True)
    failed = 0
    if cmd == "link-all":  # after Printful imports the Etsy listings: link every variant to its print file
        for k, v in load_state().items():
            if v.get("state") == "active" and not (v.get("printful_synced") == v.get("printful_variants")
                                                   == len(v["skus"])):
                try:
                    print(k, json.dumps(printful_link(k))[:200], flush=True)
                except RuntimeError as e:  # one lake's problem doesn't stop the others
                    print(f"NOT LINKED {e}", flush=True)
                    failed = 1
    if cmd == "status":
        for k, v in load_state().items():
            print(k, v.get("state"), v.get("listing_id"), v.get("printful_synced"), "/", v.get("printful_variants"))
    return failed




# ---------------- room photo: Printful mockup instead of the AI room ----------------

PF_MOCKS = OUTPUT / "printful_mockups"


def replace_room_photo(lake_slug: str) -> dict:
    """Swap the Gemini room photo (the only non-square image) for Printful's mockup of the real print file.
    Touches images only: no title, tag, description, price or inventory change."""
    st = load_state()
    rec = st[lake_slug]
    if rec.get("room_photo_source") == "printful":
        return {"status": "already done"}
    src = PF_MOCKS / f"{lake_slug}.jpg"
    if not src.exists() or src.stat().st_mtime < poster(lake_slug, "Classic Navy", "18x24 in").stat().st_mtime:
        raise FileNotFoundError(f"{src} is missing, or older than the poster. Make a new mockup first.")
    sid, lid = SHOP["shop_id"], rec["listing_id"]
    imgs = etsy.call("GET", f"/listings/{lid}/images")["results"]
    rooms = [im for im in imgs if im["full_width"] != im["full_height"]]
    keep = set(rec.get("style_images", {}).values())
    rooms = [im for im in rooms if im["listing_image_id"] not in keep]
    info = lake_info(lake_slug)
    new = etsy.call("POST", f"/shops/{sid}/listings/{lid}/images",
                    files={"image": (src.name, src.read_bytes(), "image/jpeg")},
                    data={"rank": 2, "alt_text": f"{info['name']} map poster, unframed, on a wall above a sideboard"[:250]})
    for im in rooms:
        etsy.call("DELETE", f"/shops/{sid}/listings/{lid}/images/{im['listing_image_id']}")
    rec["room_photo_source"] = "printful"
    rec["room_image_id"] = new["listing_image_id"]
    save_state(st)
    return {"status": "replaced", "removed": [im["listing_image_id"] for im in rooms], "new": new["listing_image_id"]}


FRAMED_FIRST = True  # Printful's framed mockup leads the photos; set False to put the flat poster first
POS_18x24 = {"area_width": 5400, "area_height": 7200, "width": 5400, "height": 7200, "top": 0, "left": 0}


def _mockup_task(product: int, body: dict, url: str | None = None) -> list[tuple[str, str]]:
    """Run one Printful mockup task; returns (title|option group, url) for every image it made. With `url`,
    each try gets a fresh temporary link (Printful's download sometimes fails once)."""
    from .private_host import temp_url
    for attempt in range(3):
        if url:
            body["files"][0]["image_url"] = temp_url(url)
        try:
            return _mockup_once(product, body)
        except RuntimeError as e:
            if "could not be downloaded" not in str(e) or attempt == 2:
                raise
            time.sleep(30)


def _mockup_once(product: int, body: dict) -> list[tuple[str, str]]:
    for _ in range(8):
        try:
            t = _pf("POST", f"/mockup-generator/create-task/{product}", json=body)["result"]
            break
        except requests.HTTPError as e:
            if e.response.status_code != 429:  # 2 tasks a minute
                raise
            time.sleep(35)
    else:
        raise RuntimeError("Printful mockup generator: rate limited")
    for _ in range(90):
        time.sleep(8)
        r = _pf("GET", "/mockup-generator/task", params={"task_key": t["task_key"]})["result"]
        if r["status"] != "pending":
            break
    if r["status"] != "completed":
        raise RuntimeError(f"Printful mockup task {r['status']}: {r.get('error')}")
    out = []
    for m in r["mockups"]:
        out.append(("main", m["mockup_url"]))
        out += [(f"{e.get('title', '')}|{e.get('option_group', '')}", e["url"]) for e in m.get("extra", [])]
    return out


def printful_mockups(lake_slug: str) -> tuple[Path | None, Path | None]:
    """Printful's mockups of the current Classic Navy print file: framed on a wall (black frame, sideboard
    scene, with a small 'Frame not included' note) and the unframed room scene used since launch.
    Made again whenever the poster is newer than the saved mockup."""
    import numpy as np
    from PIL import ImageDraw
    from .private_host import temp_url
    PF_MOCKS.mkdir(parents=True, exist_ok=True)
    framed, room = PF_MOCKS / f"{lake_slug}_framed.jpg", PF_MOCKS / f"{lake_slug}.jpg"
    art_t = poster(lake_slug, "Classic Navy", "18x24 in").stat().st_mtime
    url = json.loads(PRINT_URLS.read_text())[lake_slug]["Classic Navy"]
    if not framed.exists() or framed.stat().st_mtime < art_t:
        res = _mockup_task(2, {"variant_ids": [3], "format": "jpg", "width": 2000, "orientation": "vertical",
                               "files": [{"placement": "default", "image_url": "", "position": POS_18x24}],
                               "option_groups": ["Lifestyle", "Lifestyle 2", "Lifestyle 3", "Lifestyle 4"]}, url)
        pick = [u for t, u in res if t in ("Front|Lifestyle 4", "Front Lifestyle 4|Front Lifestyle 4")]
        if not pick:
            raise RuntimeError(f"{lake_slug}: Printful framed mockup scene not found")
        im = Image.open(io.BytesIO(requests.get(pick[0], timeout=120).content)).convert("RGB")
        d = ImageDraw.Draw(im)
        f = photos._font(max(22, im.width // 70))
        txt = "Frame not included"
        w = d.textlength(txt, font=f)
        d.text((im.width - w - im.width * 0.03, im.height * 0.955), txt, font=f, fill=(150, 150, 150))
        im.save(framed, quality=92)
    if not room.exists() or room.stat().st_mtime < art_t:
        ref = np.asarray(Image.open(PF_MOCKS / "_reference_scene.jpg").convert("L").resize((64, 64)), dtype=float)
        res = _mockup_task(1, {"variant_ids": [1], "format": "jpg", "width": 2000,
                               "files": [{"placement": "default", "image_url": "", "position": POS_18x24}],
                               "option_groups": ["Lifestyle", "Lifestyle 2", "Lifestyle 3", "Lifestyle 4", "Lifestyle 5"]}, url)
        best = None
        for _, u in res:
            im = Image.open(io.BytesIO(requests.get(u, timeout=120).content)).convert("RGB")
            dist = float(np.abs(np.asarray(im.convert("L").resize((64, 64)), dtype=float) - ref).mean())
            if im.width >= 2000 and (best is None or dist < best[0]):
                best = (dist, im)
        if best is None or best[0] > 25:
            raise RuntimeError(f"{lake_slug}: Printful room scene not found")
        best[1].save(room, quality=92)
    return framed, room


if __name__ == "__main__":
    sys.exit(main())

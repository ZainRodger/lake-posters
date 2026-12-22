"""Swap the live download listings to the code-made paper grain: rebuild the Classic Navy, Sandbar and
Sunset ZIPs from the new renders, upload each new file before deleting the old one, and replace the photos
(all of them show the poster). Records the new file ids and sizes in data/digital_listings.json."""
import hashlib, json, sys
from . import digital, etsy, photos
from .listings import lake_info
from .publish import SHOP
from .styles import slug

SID = SHOP["shop_id"]
NEW_GRAIN = ["Classic Navy", "Sandbar", "Sunset"]


def rebuild_local(lake: str) -> None:
    for s in NEW_GRAIN:
        (digital.DIGITAL / lake / f"{lake}_{slug(s)}_printable.zip").unlink(missing_ok=True)
    for p in (photos.PHOTOS / lake).glob("*.jpg"):
        p.unlink()
    digital.build(lake, lake_info(lake)["name"])
    photos.build(lake)
    digital.cover(lake)


def swap(lake: str) -> dict:
    st = json.loads(digital.DRAFTS.read_text())
    rec = st[lake]
    lid = rec["listing_id"]
    rebuild_local(lake)
    # files: upload new, then delete the old one of the same name
    old = etsy.call("GET", f"/shops/{SID}/listings/{lid}/files")["results"]
    new_ids = {}
    for rank, s in enumerate(digital.STYLE_ORDER, 1):
        if s not in NEW_GRAIN:
            continue
        z = digital.DIGITAL / lake / f"{lake}_{slug(s)}_printable.zip"
        olds = [f for f in old if f["filename"] == z.name]
        r = etsy.call("POST", f"/shops/{SID}/listings/{lid}/files",
                      files={"file": (z.name, z.read_bytes(), "application/zip")}, data={"name": z.name, "rank": rank})
        for f in olds:
            etsy.call("DELETE", f"/shops/{SID}/listings/{lid}/files/{f['listing_file_id']}")
        new_ids[s] = {"id": r["listing_file_id"], "bytes": z.stat().st_size,
                      "sha1": hashlib.sha1(z.read_bytes()).hexdigest()[:12]}
    # photos: upload the new set, then delete the old images
    old_imgs = [i["listing_image_id"] for i in etsy.call("GET", f"/listings/{lid}/images")["results"]]
    ph = photos.build(lake)
    n = lake_info(lake)["name"]
    shots = [photos.PHOTOS / lake / f"{lake}_digital-cover.jpg", ph["hero"], ph["style:Classic Navy"], ph["style:Pine"],
             ph["style:Sandbar"], ph["style:Sunset"], ph["detail"]]
    # Etsy allows 20 images, so 7 new + 7 old fit; upload ranks after the old ones, then reorder by deleting.
    for k, p in enumerate(shots, 1):
        etsy.call("POST", f"/shops/{SID}/listings/{lid}/images", files={"image": (p.name, p.read_bytes(), "image/jpeg")},
                  data={"rank": k, "alt_text": "Printable digital download, 4 styles, 12x16 and 18x24" if k == 1
                        else f"{n} printable map poster, digital download"})
    for i in old_imgs:
        etsy.call("DELETE", f"/shops/{SID}/listings/{lid}/images/{i}")
    files = etsy.call("GET", f"/shops/{SID}/listings/{lid}/files")["results"]
    imgs = sorted(etsy.call("GET", f"/listings/{lid}/images")["results"], key=lambda i: i["rank"])
    rec["grain"] = "code"
    rec["files"] = {s: v for s, v in new_ids.items()}
    digital.DRAFTS.write_text(json.dumps(st, indent=2, sort_keys=True))
    live_ids = {f["listing_file_id"] for f in files}
    return {"lake": lake, "files": len(files), "new_files_live": all(v["id"] in live_ids for v in new_ids.values()),
            "images": len(imgs), "first_image_alt": imgs[0]["alt_text"][:30],
            "state": etsy.call("GET", f"/listings/{lid}")["state"]}


if __name__ == "__main__":
    for lk in sys.argv[1:]:
        try:
            print(swap(lk), flush=True)
        except Exception as e:
            print("FAILED", lk, str(e)[:300], flush=True)

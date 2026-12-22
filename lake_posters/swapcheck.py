"""Compare a live print listing with data/listing_snapshot_2026-12-22.json after the grain swap."""
import html, json, sys
from . import etsy, publish
from .pricing import _pf

SNAP = json.loads((publish.ROOT / "data" / "listing_snapshot_2026-12-22.json").read_text())


def check(lake: str, expect_title: str | None = None, expect_tags: list | None = None) -> list[str]:
    b, rec = SNAP[lake], publish.load_state()[lake]
    lid = rec["listing_id"]
    L = etsy.call("GET", f"/listings/{lid}")
    probs = []
    if html.unescape(L["title"]) != (expect_title or b["title"]): probs.append("title changed")
    if L["tags"] != (expect_tags or b["tags"]): probs.append("tags changed")
    if html.unescape(L["description"]) != b["description"]: probs.append("description changed")
    if L["state"] != "active": probs.append(f"state {L['state']}")
    inv = etsy.call("GET", f"/listings/{lid}/inventory")["products"]
    now = sorted((p["sku"], p["offerings"][0]["price"]["amount"] / p["offerings"][0]["price"]["divisor"],
                  p["offerings"][0]["is_enabled"]) for p in inv)
    was = sorted((p["sku"], p["price"], p["enabled"]) for p in b["products"])
    if now != was: probs.append("options or prices changed")
    imgs = sorted(etsy.call("GET", f"/listings/{lid}/images")["results"], key=lambda i: i["rank"])
    old_ids = {i[0] for i in b["images"]}
    if old_ids & {i["listing_image_id"] for i in imgs}: probs.append("old photos still there")
    if len(imgs) != 10: probs.append(f"{len(imgs)} photos")
    if imgs and imgs[0]["listing_image_id"] != rec.get("framed_image_id"): probs.append("framed mockup not first")
    if rec.get("room_image_id") not in {i["listing_image_id"] for i in imgs}: probs.append("room photo missing")
    sp = _pf("GET", f"/sync/products/@{lid}")["result"]
    new_files = {v["id"] for v in rec["printful_files"].values()}
    pf_was = {s: v for s, v, _ in b["printful"]["variants"]}
    for v in sp["sync_variants"]:
        fid = [f.get("id") for f in v["files"] if f["type"] == "default"]
        if fid[:1] and fid[0] not in new_files: probs.append(f"{v['sku']} on an old file")
        if pf_was.get(v["sku"]) != v["variant_id"]: probs.append(f"{v['sku']} catalog variant changed")
    if not (sp["sync_product"]["synced"] == sp["sync_product"]["variants"] == 16): probs.append("not all 16 linked")
    vi = etsy.call("GET", f"/listings/{lid}/inventory")  # style photos per option
    return probs


if __name__ == "__main__":
    for lk in sys.argv[1:]:
        print(lk, check(lk) or "OK", flush=True)

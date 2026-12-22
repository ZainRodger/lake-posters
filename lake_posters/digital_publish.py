"""Publish the instant-download drafts (owner approved: top 10 at $14.99). Per listing: cover photo first,
size photo (says "Unframed") removed, price set, auto-renew off, then activate and verify."""
import json, sys
from . import digital, etsy
from .publish import SHOP

PRICE = 14.99
SID = SHOP["shop_id"]


def go(lake: str) -> dict:
    st = json.loads(digital.DRAFTS.read_text())
    rec = st[lake]
    lid = rec["listing_id"]
    L = etsy.call("GET", f"/listings/{lid}")
    if L["state"] == "active":
        return {"lake": lake, "state": "already active", "url": L["url"]}
    imgs = sorted(etsy.call("GET", f"/listings/{lid}/images")["results"], key=lambda i: i["rank"])
    if not rec.get("cover_done"):
        p = digital.cover(lake)
        etsy.call("POST", f"/shops/{SID}/listings/{lid}/images", files={"image": (p.name, p.read_bytes(), "image/jpeg")},
                  data={"rank": 1, "alt_text": "Printable digital download, 4 styles, 12x16 and 18x24"})
        rec["cover_done"] = True
        digital.DRAFTS.write_text(json.dumps(st, indent=2, sort_keys=True))
    if not rec.get("sizes_removed"):
        sizes = [i for i in imgs if i["rank"] == 7]  # upload order: hero, 4 styles, detail, sizes
        for i in sizes:
            etsy.call("DELETE", f"/shops/{SID}/listings/{lid}/images/{i['listing_image_id']}")
        rec["sizes_removed"] = True
        digital.DRAFTS.write_text(json.dumps(st, indent=2, sort_keys=True))
    etsy.call("PUT", f"/listings/{lid}/inventory", json={"products": [{"sku": "", "property_values": [],
              "offerings": [{"price": PRICE, "quantity": 999, "is_enabled": True}]}]})
    etsy.call("PATCH", f"/shops/{SID}/listings/{lid}", data={"should_auto_renew": "false", "state": "active"})
    L = etsy.call("GET", f"/listings/{lid}")
    price = L["price"]["amount"] / L["price"]["divisor"]
    files = etsy.call("GET", f"/shops/{SID}/listings/{lid}/files")["count"]
    n_img = etsy.call("GET", f"/listings/{lid}/images")["count"]
    rec.update({"state": L["state"], "price": price})
    digital.DRAFTS.write_text(json.dumps(st, indent=2, sort_keys=True))
    return {"lake": lake, "state": L["state"], "type": L["listing_type"], "digital": L.get("is_digital"),
            "price": price, "auto_renew": L["should_auto_renew"], "files": files, "images": n_img, "url": L["url"]}


if __name__ == "__main__":
    for lk in sys.argv[1:]:
        try:
            print(go(lk), flush=True)
        except Exception as e:
            print("FAILED", lk, str(e)[:300], flush=True)

"""One-time shop setup for print-on-demand through Printful. Idempotent: finds existing items by name.

    python -m lake_posters.shop_setup

Etsy (shops_w): a free-US-shipping profile, a made-to-order processing profile, a return policy.
Printful: the OpenStreetMap credit belongs on the packing slip message (posters are printed one side
only, so there is no back to label). The API token can't change store settings, so OSM_SLIP is set
by hand in Printful; the credit is also in every listing description. Production partners can't be
created through Etsy's API; the shop owner adds Printful in Shop Manager and this reads its id.
No billing, payment or order settings are touched.
"""
from __future__ import annotations

import json

from . import etsy
from .styles import ROOT

SHIPPING_TITLE = "Free US shipping - printed by Printful"
ORIGIN_ZIP = "28273"  # Printful, Charlotte NC
PROCESSING = (2, 5)   # Printful poster fulfillment, business days
DELIVERY = (3, 7)     # US standard transit, business days
OSM_SLIP = ("Map data (c) OpenStreetMap contributors, available under the Open Database License. "
            "openstreetmap.org/copyright")
STATE = ROOT / "data" / "etsy_shop.json"


def setup() -> dict:
    sid = etsy.shop()["shop_id"]
    out = {"shop_id": sid}

    profs = etsy.call("GET", f"/shops/{sid}/shipping-profiles")["results"]
    prof = next((p for p in profs if p["title"] == SHIPPING_TITLE), None)
    if not prof:
        prof = etsy.call("POST", f"/shops/{sid}/shipping-profiles", data={
            "title": SHIPPING_TITLE, "origin_country_iso": "US", "origin_postal_code": ORIGIN_ZIP,
            "primary_cost": 0, "secondary_cost": 0, "destination_country_iso": "US",
            "min_delivery_days": DELIVERY[0], "max_delivery_days": DELIVERY[1]})
    out["shipping_profile_id"] = prof["shipping_profile_id"]

    rsd = etsy.call("GET", f"/shops/{sid}/readiness-state-definitions")["results"]
    ready = next((r for r in rsd if r["readiness_state"] == "made_to_order"
                  and (r["min_processing_days"], r["max_processing_days"]) == PROCESSING), None)
    if not ready:
        ready = etsy.call("POST", f"/shops/{sid}/readiness-state-definitions", data={
            "readiness_state": "made_to_order", "min_processing_time": PROCESSING[0],
            "max_processing_time": PROCESSING[1], "processing_time_unit": "days"})
    out["readiness_state_id"] = ready["readiness_state_id"]

    pols = etsy.call("GET", f"/shops/{sid}/policies/return")["results"]
    pol = next((p for p in pols if not p["accepts_returns"] and not p["accepts_exchanges"]), None)
    if not pol:
        pol = etsy.call("POST", f"/shops/{sid}/policies/return",
                        data={"accepts_returns": "false", "accepts_exchanges": "false"})
    out["return_policy_id"] = pol["return_policy_id"]

    partners = etsy.call("GET", f"/shops/{sid}/production-partners")["results"]
    if not partners:
        raise SystemExit("No production partner in the shop: add Printful in Shop Manager > Settings > Production partners.")
    out["production_partner_ids"] = [p["production_partner_id"] for p in partners]

    # The Printful token has sync_products/file_library/orders-read scopes only; the packing slip
    # (POST /store/packing-slip) needs stores_list/write, so the owner sets OSM_SLIP in Printful.
    STATE.write_text(json.dumps(out, indent=2))
    return out


if __name__ == "__main__":
    print(json.dumps(setup(), indent=2))

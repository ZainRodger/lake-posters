"""Retail prices that keep at least MIN_MARGIN of each sale after Printful's cost and Etsy's fees.

    python -m lake_posters.pricing            # fetches Printful costs, writes data/prices.csv

Costs (Printful API, live): v2 catalog variant price + US shipping. Shipping is free to US buyers and
built into the price, at the higher of Printful's quoted US standard rate and US_SHIPPING_FLOOR (the
owner's figure, about $8 a poster; /shipping/rates quoted $4.99 on 2026-12-19). The shop ships to
the US only; outside the US Printful charges about $13.99, which these prices don't cover.

Etsy fees for a US shop (Etsy's published schedule; etsy.com/legal/fees blocks automated reads, so
these are not machine-verified and are set on the high side):
  listing/renewal $0.20 per sale, transaction 6.5% of the item price, payment processing 3% + $0.25
  of the order total including sales tax (tax assumed up to 10%, so 3.3% of the price).
Offsite Ads (15% on ad-attributed sales) is NOT in the floor: the shop opts out (Shop Manager >
Settings > Advertising; shops under $10k a year can). The Etsy API has no setting for it.

Prices aim at TARGETS (matte; luster = matte + LUSTER_DELTA) and are raised to the lowest $X.99 that
keeps MIN_MARGIN wherever a target falls short.
"""
from __future__ import annotations

import csv
import math
import os

import requests

from .styles import ROOT

MIN_MARGIN = 0.30
LISTING_FEE = 0.20
TRANSACTION = 0.065
PROCESSING_PCT, PROCESSING_FIXED, TAX_HEADROOM = 0.03, 0.25, 0.10
OFFSITE_ADS = 0.15
STORE_ID = "19260365"
US_SHIPPING_FLOOR = 8.00

TARGETS = {"12x16 in": 34.99, "18x24 in": 44.99}
LUSTER_DELTA = 3.00

# (Etsy option label, Printful product, Printful catalog variant id)
PAPERS = {"Enhanced Matte": 1, "Premium Luster": 171}
VARIANTS = {("12x16 in", "Enhanced Matte"): 1349, ("18x24 in", "Enhanced Matte"): 1,
            ("12x16 in", "Premium Luster"): 6875, ("18x24 in", "Premium Luster"): 6880}
PRICES_CSV = ROOT / "data" / "prices.csv"


def _pf(method, path, **kw):
    h = {"Authorization": f"Bearer {os.environ['PRINTFUL_API_TOKEN']}", "X-PF-Store-Id": STORE_ID}
    r = requests.request(method, "https://api.printful.com" + path, headers=h, timeout=60, **kw)
    r.raise_for_status()
    return r.json()


def printful_cost(variant_id: int) -> tuple[float, float]:
    """(product cost, worst US standard shipping) in USD."""
    techs = _pf("GET", f"/v2/catalog-variants/{variant_id}/prices", params={"currency": "USD"})["data"]["variant"]["techniques"]
    product = max(float(t["discounted_price"] or t["price"]) for t in techs)
    ship = 0.0
    for st, z, city in [("CA", "90001", "Los Angeles"), ("NY", "10001", "New York"), ("HI", "96813", "Honolulu"),
                        ("AK", "99501", "Anchorage"), ("MI", "49686", "Traverse City")]:
        res = _pf("POST", "/shipping/rates", json={"recipient": {"country_code": "US", "state_code": st, "zip": z, "city": city},
                                                   "items": [{"variant_id": variant_id, "quantity": 1}], "currency": "USD"})["result"]
        ship = max(ship, min(float(x["rate"]) for x in res))
    return product, max(ship, US_SHIPPING_FLOOR)


def fees(price: float, offsite: bool = True) -> float:
    return (LISTING_FEE + TRANSACTION * price + PROCESSING_PCT * price * (1 + TAX_HEADROOM) + PROCESSING_FIXED
            + (OFFSITE_ADS * price if offsite else 0))


def min_price(cost: float, offsite: bool = False) -> float:
    variable = TRANSACTION + PROCESSING_PCT * (1 + TAX_HEADROOM) + (OFFSITE_ADS if offsite else 0) + MIN_MARGIN
    return (cost + LISTING_FEE + PROCESSING_FIXED) / (1 - variable)


def floor_99(x: float) -> float:
    """Smallest $X.99 at or above x."""
    return math.ceil(x - 0.99) + 0.99


def retail(cost: float, size: str, paper: str, matte_price: float | None = None) -> float:
    target = TARGETS[size] if paper == "Enhanced Matte" else (matte_price or TARGETS[size]) + LUSTER_DELTA
    return max(target, floor_99(min_price(cost)))


def build() -> list[dict]:
    rows, matte = [], {}
    for (size, paper), vid in sorted(VARIANTS.items(), key=lambda kv: kv[0][1] != "Enhanced Matte"):
        product, ship = printful_cost(vid)
        cost = product + ship
        p = retail(cost, size, paper, matte.get(size))
        if paper == "Enhanced Matte":
            matte[size] = p
        rows.append({"size": size, "paper": paper, "printful_variant_id": vid, "printful_product_usd": f"{product:.2f}",
                     "printful_shipping_usd": f"{ship:.2f}", "printful_total_usd": f"{cost:.2f}", "price_usd": f"{p:.2f}",
                     "target_usd": f"{TARGETS[size] if paper == 'Enhanced Matte' else matte[size] + LUSTER_DELTA:.2f}",
                     "etsy_fees_usd": f"{fees(p, False):.2f}", "profit_usd": f"{p - cost - fees(p, False):.2f}",
                     "margin": f"{(p - cost - fees(p, False)) / p:.1%}",
                     "margin_if_offsite_ad_sale": f"{(p - cost - fees(p)) / p:.1%}"})
    return rows


def load() -> dict[tuple[str, str], float]:
    with open(PRICES_CSV) as f:
        return {(r["size"], r["paper"]): float(r["price_usd"]) for r in csv.DictReader(f)}


def main() -> int:
    rows = build()
    assert all(float(r["margin"].rstrip("%")) >= MIN_MARGIN * 100 for r in rows)
    with open(PRICES_CSV, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print(r)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

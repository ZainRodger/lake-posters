"""Retail prices that keep at least MIN_MARGIN of each sale after Printful's cost and Etsy's fees.

    python -m lake_posters.pricing            # fetches Printful costs, writes data/prices.csv

Costs (Printful API, live): v2 catalog variant price + US shipping. Shipping is free to US buyers and
built into the price, at the higher of Printful's quoted US standard rate and US_SHIPPING_FLOOR (the
owner's figure, about $8 a poster; /shipping/rates quoted $4.99 on 2026-12-19). The shop ships to
the US only; outside the US Printful charges about $13.99, which these prices don't cover.

Etsy fees for a US shop (Etsy's published schedule; etsy.com/legal/fees blocks automated reads, so
these are not machine-verified and are set on the high side):
  listing/renewal $0.20 per sale, transaction 6.5% of the item price, payment processing 3% + $0.25
  of the order total including sales tax (tax assumed up to 10%, so 3.3% of the price), and Offsite
  Ads 15% on sales Etsy attributes to an ad. Offsite Ads is included, so the margin holds even then.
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


def min_price(cost: float) -> float:
    variable = TRANSACTION + PROCESSING_PCT * (1 + TAX_HEADROOM) + OFFSITE_ADS + MIN_MARGIN
    return (cost + LISTING_FEE + PROCESSING_FIXED) / (1 - variable)


def retail(cost: float) -> float:
    """Smallest $X.99 at or above the floor."""
    return math.ceil(min_price(cost) - 0.99) + 0.99


def build() -> list[dict]:
    rows = []
    for (size, paper), vid in VARIANTS.items():
        product, ship = printful_cost(vid)
        cost = product + ship
        p = retail(cost)
        rows.append({"size": size, "paper": paper, "printful_variant_id": vid, "printful_product_usd": f"{product:.2f}",
                     "printful_shipping_usd": f"{ship:.2f}", "printful_total_usd": f"{cost:.2f}", "price_usd": f"{p:.2f}",
                     "etsy_fees_usd": f"{fees(p):.2f}", "profit_usd": f"{p - cost - fees(p):.2f}",
                     "margin": f"{(p - cost - fees(p)) / p:.1%}",
                     "margin_without_offsite_ads": f"{(p - cost - fees(p, False)) / p:.1%}"})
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

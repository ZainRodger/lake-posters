"""Shop-level text: heading, announcement, sale message and additional policies (updateShop, shops_w).

    python -m lake_posters.shop_text

The About section, shop FAQs and Offsite Ads aren't in Etsy's Open API, and Etsy refuses
policy_additional for this shop ("Shop policy is not eligible for EU Terms"), so POLICIES is pasted
into Shop Manager by hand; the same points are in every listing description.
"""
from __future__ import annotations

from . import etsy
from .shop_setup import STATE  # noqa: F401  (shop id lives in data/etsy_shop.json)

TITLE = "Lake map posters by Lake Line Studio"
ANNOUNCEMENT = ("Holiday note: every print is made to order and takes 2-5 business days to print plus 4-6 "
                "to arrive, so orders placed now will likely arrive after December 25.")
SALE_MESSAGE = ("Thank you for your order. I'm getting your lake map printed now: it ships in 2-5 business days "
                "and arrives 4-6 business days after that. If anything arrives damaged or misprinted, send me a "
                "photo and I'll reprint it free. - Lake Line Studio")
POLICIES = """Damaged or misprinted prints are reprinted free. Send a photo within 30 days of delivery and I'll send a new print at no cost.

Shipping: free to US addresses. Prints are made to order, ship in 2-5 business days and usually arrive 4-6 business days after shipping, rolled in a tube. I ship to the US only.

Returns: because each print is made to order, I don't accept returns or exchanges for change of mind.

FAQ
Is the print framed? No. Prints are unframed; the room photos show them in a frame for scale.
What sizes and papers are there? 12x16 or 18x24 inches, on Enhanced Matte or Premium Luster paper.
Who prints it? I design every map. My production partner, Printful, prints and ships it from the US.
Can you make my lake? Yes. Message me with the lake name and state.
Can you add a name, date or marked spot? Message me before ordering and I'll tell you what's possible.

Map data (c) OpenStreetMap contributors, available under the Open Database License (openstreetmap.org/copyright)."""


def apply() -> dict:
    sid = etsy.shop()["shop_id"]
    res = etsy.call("PUT", f"/shops/{sid}", data={"title": TITLE, "announcement": ANNOUNCEMENT,
                                                  "sale_message": SALE_MESSAGE})
    return {k: res.get(k) for k in ("title", "announcement", "sale_message")}


if __name__ == "__main__":
    for k, v in apply().items():
        print(f"{k}: {str(v)[:120]}")

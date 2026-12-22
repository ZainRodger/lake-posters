# Run: PYTHONPATH=. python3 lake_posters/opening.py
"""Replace only the first paragraph of each live description with the new opening. Everything else,
including edits made in Etsy, is kept. Skips a listing whose first paragraph isn't the old generated one."""
import html, json, re, time
from lake_posters import etsy, listings, publish
F = json.load(open("data/opening_facts.json"))
st = publish.load_state()
res = {}
for l, v in st.items():
    i = listings.lake_info(l)
    t = list(dict.fromkeys(i["towns"]))
    marked = f", with {', '.join(t[:-1])} and {t[-1]} marked" if len(t) > 1 else (f", with {t[0]} marked" if t else "")
    new = f"{i['name']} map poster, {i['state']}." + (f" {F[l]}" if F[l] else "") + f" The print is unframed{marked}."
    d0 = html.unescape(etsy.call("GET", f"/listings/{v['listing_id']}")["description"])
    first, sep, rest = d0.partition("\n\n")
    if first == new:
        res[l] = "already"; continue
    if not first.startswith(f"{i['name']} map print, {i['state']}"):
        res[l] = "SKIP: " + first[:80]; continue
    etsy.call("PATCH", f"/shops/69712601/listings/{v['listing_id']}", data={"description": new + sep + rest})
    d1 = html.unescape(etsy.call("GET", f"/listings/{v['listing_id']}")["description"])
    res[l] = "ok" if d1 == new + sep + rest else "MISMATCH"
    print(l, res[l], flush=True)
    time.sleep(0.3)
json.dump(res, open("/tmp/claude-0/s/810658175340/scratchpad/opening_result.json", "w"), indent=1)
print({k: v for k, v in res.items() if v not in ("ok", "already")})

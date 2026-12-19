"""Review gate for the ranked list: render the top N lakes in every style, make 3 mockups each
(lead style), write their listing drafts, and gather it all in <review>/first-5. Then stop."""
import csv
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dotenv import load_dotenv  # noqa: E402

from lake_posters import gemini, listings  # noqa: E402
from lake_posters.cli import OUTPUT_DIR, ROOT, make_posters  # noqa: E402
from lake_posters.styles import load_styles, slug  # noqa: E402

# first_five.py 5                -> ranks 1-5 into <review>/first-5
# first_five.py 15 6 next-15     -> ranks 6-20 into <review>/next-15 (after the first 5 are approved)
N = int(sys.argv[1]) if len(sys.argv) > 1 else 5
START = int(sys.argv[2]) if len(sys.argv) > 2 else 1
FOLDER = sys.argv[3] if len(sys.argv) > 3 else "first-5"
LEAD = "Classic Navy"
load_dotenv(ROOT / ".env")
rows = list(csv.DictReader(open(ROOT / "data/lake_ranking.csv")))[START - 1:START - 1 + N]
STYLES = list(load_styles())
dest = listings.review_root() / FOLDER
dest.mkdir(parents=True, exist_ok=True)
for r in rows:
    name, st = r["lake"], r["state"]
    print(f"#{r['rank']} {name}, {st}", flush=True)
    have = sorted((OUTPUT_DIR / slug(name)).glob("*.json"))
    files = ([f for j in have for f in (j.with_suffix(".png"), j.with_suffix(".pdf"))] if len(have) == 2 * len(STYLES)
             else make_posters(f"{name}, {st}", STYLES, drive=False))
    poster = OUTPUT_DIR / slug(name) / f"{slug(name)}_{slug(LEAD)}_18x24.png"
    for room in gemini.ROOMS:
        if not (gemini.MOCKUP_OUT / slug(name) / f"{poster.stem}_{room}.jpg").exists():
            gemini.make_mockup(poster, room, attempts=3)
    listings.write_draft(slug(name), LEAD)
    d = dest / f"{int(r['rank']):02d}-{slug(name)}"
    d.mkdir(exist_ok=True)
    for f in files:
        shutil.copy2(f, d / f.name)
    for f in (listings.review_root() / "listings" / slug(name)).iterdir():
        shutil.copy2(f, d / f.name)
shutil.copy2(ROOT / "data/lake_ranking.csv", dest / "lake_ranking.csv")
print(f"done: {dest}")

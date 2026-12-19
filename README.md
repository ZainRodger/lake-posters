# Lake posters

Print-ready minimalist lake map posters from OpenStreetMap data.

```bash
pip install -r requirements.txt
cp .env.example .env   # set DRIVE_REVIEW_DIR to your Drive for desktop folder
python -m lake_posters "Torch Lake, MI" --style "Classic Navy" --family Smith
python -m lake_posters "Higgins Lake, MI" --all-styles
```

Each run writes `output/<lake>/<lake>_<style>_<size>[_<family>].png|pdf` at 18x24 and 12x16
(300 DPI) and copies them to `DRIVE_REVIEW_DIR/<lake>/` if that folder exists.

**Data.** Michigan lakes come from the Michigan extract (Geofabrik, or the OpenStreetMap France mirror if Geofabrik is unreachable), downloaded once to
`cache/geofabrik/` and indexed into SQLite on first use (a few minutes). Lakes in other states
use the Overpass API, cached in `cache/overpass/`. When several lakes in a state share a name,
the largest is used; pass `--osm relation/123` to pick another.

**Styles** live in `styles.yaml`: colors, fonts (`assets/fonts`, OFL), line weights, texture
(`assets/textures`, regenerate with `scripts/make_textures.py`).

## Gemini: textures and mockups

    python -m lake_posters.gemini textures            # watercolor paper, linen, aged cream -> textures/
    python -m lake_posters.gemini mockups             # 3 room photos per finished 18x24 poster
    python -m lake_posters.gemini spend               # month to date vs the cap

Needs GEMINI_API_KEY (.env or environment). Every call is logged with its cost to costs.csv; a call
that would push the month past $15 (GEMINI_MONTHLY_BUDGET_USD) is refused. Mockups are checked
geometrically, the real poster pixels are pasted back into the photo under its lighting, and a
vision model then reads the text, which the code compares with the poster's saved text. Rejected
photos are kept in output/mockups/<lake>/rejected with the reason.

## Listings and the lake ranking

    python -m lake_posters.listings                   # Etsy drafts -> DRIVE_REVIEW_DIR/listings (or ./review)
    python scripts/rank_lakes.py                      # data/lake_ranking.csv (see the script for the measure)
    python scripts/first_five.py 5                    # top 5: posters, mockups, drafts -> <review>/first-5

Nothing is published anywhere. Etsy result counts can't be fetched automatically; fill
data/etsy_counts.csv and rerun rank_lakes.py to include them.

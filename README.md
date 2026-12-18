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

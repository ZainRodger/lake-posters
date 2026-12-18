"""Render the five Michigan test lakes in every style, plus small JPG previews."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dotenv import load_dotenv  # noqa: E402
from PIL import Image  # noqa: E402

from lake_posters.cli import OUTPUT_DIR, ROOT, make_posters  # noqa: E402
from lake_posters.styles import load_styles  # noqa: E402

LAKES = ["Torch Lake", "Houghton Lake", "Walloon Lake", "Lake Charlevoix", "Higgins Lake"]

load_dotenv(ROOT / ".env")
prev = OUTPUT_DIR / "previews"
prev.mkdir(parents=True, exist_ok=True)
for lake in LAKES:
    print(lake, flush=True)
    for f in make_posters(f"{lake}, MI", list(load_styles())):
        if f.suffix == ".png" and "_18x24" in f.name:
            Image.open(f).resize((1200, 1600), Image.LANCZOS).save(prev / f.with_suffix(".jpg").name, quality=90)

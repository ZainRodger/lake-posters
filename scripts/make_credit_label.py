"""Back-of-print / packaging credit label for OpenStreetMap data (4 x 1.5 in, PDF + PNG).

OSMF guidelines for physical merchandise: attribution on the packaging, at the point of sale
and, to the extent possible, on the item itself (a label or tag is fine), readable, with the
URL openstreetmap.org/copyright printed out.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.font_manager import FontProperties  # noqa: E402

from lake_posters.styles import FONT_DIR, ROOT  # noqa: E402

OUT = ROOT / "assets" / "credit"
OUT.mkdir(parents=True, exist_ok=True)
fp = FontProperties(fname=str(FONT_DIR / "montserrat-400-normal.ttf"))
fb = FontProperties(fname=str(FONT_DIR / "montserrat-500-normal.ttf"))
fig = plt.figure(figsize=(4, 1.5), dpi=300, facecolor="white")
fig.text(0.5, 0.66, "Map data © OpenStreetMap contributors", ha="center", va="center", fontproperties=fb, size=10, color="#222")
fig.text(0.5, 0.42, "openstreetmap.org/copyright", ha="center", va="center", fontproperties=fp, size=9, color="#222")
fig.text(0.5, 0.18, "Available under the Open Database License (ODbL)", ha="center", va="center", fontproperties=fp, size=6.5, color="#555")
for ext in ("pdf", "png"):
    fig.savefig(OUT / f"osm-credit-label.{ext}", dpi=300, facecolor="white")
print("wrote", *(p.relative_to(ROOT) for p in sorted(OUT.iterdir())))

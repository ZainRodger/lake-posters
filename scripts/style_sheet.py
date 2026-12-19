"""Build a side-by-side preview of one lake in all 4 styles.

Usage: python scripts/style_sheet.py <folder> [<folder> ...]
Each folder must hold <slug>_<style>_18x24.png for every style; writes
<slug>_4-styles.jpg into the same folder.
"""
import sys
from pathlib import Path

from PIL import Image

STYLES = ["classic-navy", "sandbar", "pine", "sunset"]
W, H, PAD = 600, 800, 20


def build(folder: Path) -> Path:
    first = next(folder.glob(f"*_{STYLES[0]}_18x24.png"))
    slug = first.name[: -len(f"_{STYLES[0]}_18x24.png")]
    sheet = Image.new("RGB", (PAD + len(STYLES) * (W + PAD), H + 2 * PAD), "white")
    for i, style in enumerate(STYLES):
        with Image.open(folder / f"{slug}_{style}_18x24.png") as im:
            im = im.convert("RGB")
            im.thumbnail((W, H), Image.LANCZOS)
            sheet.paste(im, (PAD + i * (W + PAD), PAD))
    out = folder / f"{slug}_4-styles.jpg"
    sheet.save(out, quality=88)
    return out


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        print(build(Path(arg)))

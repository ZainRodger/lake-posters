"""Generate the paper textures in assets/textures/.

Each texture is a grayscale PNG where 128 is neutral, darker pixels darken the
poster and lighter pixels lighten it. Run once; the outputs are committed.
"""
from pathlib import Path

import numpy as np
from PIL import Image

OUT = Path(__file__).resolve().parent.parent / "assets" / "textures"
W, H = 1800, 2400  # 100 px/inch at 18x24
rng = np.random.default_rng(7)


def blurred_noise(scale: int) -> np.ndarray:
    """Noise with features about `scale` px across (bicubic upsampling smooths it)."""
    small = rng.normal(0, 1, (H // scale + 2, W // scale + 2)).astype(np.float32)
    a = np.asarray(Image.fromarray(small).resize((W, H), Image.BICUBIC), dtype=np.float32)
    return a / (a.std() + 1e-6)


def save(name: str, a: np.ndarray, contrast: float) -> None:
    a = a / (np.abs(a).max() + 1e-6)
    a = np.clip(128 + a * 127 * contrast, 0, 255).astype(np.uint8)
    Image.fromarray(a, "L").save(OUT / name, optimize=True)
    print("wrote", OUT / name)


def paper() -> np.ndarray:
    mottle = blurred_noise(160) * 0.25 + blurred_noise(30) * 0.2
    grain = rng.normal(0, 1, (H, W)).astype(np.float32) * 0.6
    return mottle + grain


def linen() -> np.ndarray:
    base = paper() * 0.6
    # Horizontal and vertical fibres of random strength.
    rows = rng.normal(0, 1, (H, 1)).astype(np.float32)
    cols = rng.normal(0, 1, (1, W)).astype(np.float32)
    weave = np.repeat(rows, W, axis=1) * 0.5 + np.repeat(cols, H, axis=0) * 0.5
    return base + weave * 0.7


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    save("paper.png", paper(), contrast=0.9)
    save("linen.png", linen(), contrast=0.9)

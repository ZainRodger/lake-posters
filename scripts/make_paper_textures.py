"""Code-only paper grains for Classic Navy, Sandbar and Sunset (replacing the earlier AI-made scans).
Grayscale PNGs, 128 = neutral, same convention as make_textures.py. 150 px/inch at 18x24.

    python scripts/make_paper_textures.py
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

OUT = Path(__file__).resolve().parent.parent / "assets" / "textures"
W, H = 5400, 7200  # full 18x24 print resolution, so the grain is never upscaled
rng = np.random.default_rng(20261222)


def gaussian_filter(a: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian blur via FFT (float precision, no extra dependencies)."""
    fy = np.fft.fftfreq(a.shape[0])[:, None]
    fx = np.fft.rfftfreq(a.shape[1])[None, :]
    k = np.exp(-2 * (np.pi * sigma) ** 2 * (fx ** 2 + fy ** 2))
    return np.fft.irfft2(np.fft.rfft2(a) * k, s=a.shape).astype(np.float32)


def noise(scale: float, aspect: float = 1.0) -> np.ndarray:
    """Smooth noise with features about `scale` px across (`aspect` > 1 stretches them horizontally)."""
    sw, sh = max(2, int(W / (scale * aspect))), max(2, int(H / scale))
    a = np.asarray(Image.fromarray(rng.normal(0, 1, (sh, sw)).astype(np.float32)).resize((W, H), Image.BICUBIC))
    return a / (a.std() + 1e-6)


def fibers(n: int, length: int, width: float) -> np.ndarray:
    """Thin short strokes at random angles, like the fibres in uncoated paper."""
    im = Image.new("F", (W, H), 0.0)
    from PIL import ImageDraw
    d = ImageDraw.Draw(im)
    xs, ys = rng.uniform(0, W, n), rng.uniform(0, H, n)
    ang = rng.uniform(0, np.pi, n)
    ln = rng.uniform(0.4, 1.0, n) * length
    sg = rng.choice([-1.0, 1.0], n) * rng.uniform(0.5, 1.0, n)
    for x, y, a, l, s in zip(xs, ys, ang, ln, sg):
        dx, dy = np.cos(a) * l / 2, np.sin(a) * l / 2
        d.line((x - dx, y - dy, x + dx, y + dy), fill=float(s), width=1)
    a = gaussian_filter(np.asarray(im, dtype=np.float32), width)
    return a / (a.std() + 1e-6)


def save(name: str, a: np.ndarray, std: float = 0.085) -> None:
    a = (a - a.mean()) / (a.std() + 1e-6) * std  # same contrast the renderer uses for scanned papers
    g = np.clip(128 + a * 255, 0, 255).astype(np.uint8)
    Image.fromarray(g, "L").save(OUT / name, optimize=True)
    print("wrote", OUT / name)


def relief(h: np.ndarray, dx: int = 1, dy: int = 1) -> np.ndarray:
    """Light a height field from the top left, like raking light across paper tooth."""
    r = h - np.roll(np.roll(h, dy, 0), dx, 1)
    return r / (r.std() + 1e-6)


def aged_cream() -> np.ndarray:   # Classic Navy: fine, slightly directional tooth with soft mottle
    h = noise(7, 2.2) + noise(3.5, 1.6) * 0.6 + noise(14, 2.5) * 0.5
    return relief(h) + noise(300) * 0.15 + fibers(2500, 24, 0.7) * 0.12


def linen() -> np.ndarray:        # Sandbar: fine regular weave, threads crossing about every 10 px
    p = 10.0
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    jx, jy = noise(400, 1 / 8) * 0.6, noise(400, 8) * 0.6     # threads wander a little
    ax, ay = 1 + 0.25 * noise(90, 1 / 10), 1 + 0.25 * noise(90, 10)  # and vary in thickness
    h = ax * np.cos(2 * np.pi * x / p + jx) + ay * np.cos(2 * np.pi * y / p + jy)
    return relief(gaussian_filter(h, 0.8), 2, 2) + noise(1.2) * 0.25 + noise(300) * 0.1


def watercolor() -> np.ndarray:   # Sunset: cold-press bumps, a little larger and softer than Classic Navy
    h = noise(13, 1.8) + noise(6, 1.4) * 0.5 + noise(28, 2) * 0.4
    return relief(h, 2, 2) + noise(300) * 0.12


if __name__ == "__main__":
    save("aged-cream-code.png", aged_cream())
    save("linen-code.png", linen())
    save("watercolor-code.png", watercolor())

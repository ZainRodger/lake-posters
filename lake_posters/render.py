"""Draw the poster with matplotlib and export PNG + PDF."""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402
from matplotlib.colors import to_rgb  # noqa: E402
from matplotlib.font_manager import FontProperties  # noqa: E402
from matplotlib.ft2font import FT2Font  # noqa: E402
from matplotlib.patches import PathPatch, Rectangle  # noqa: E402
from matplotlib.path import Path as MplPath  # noqa: E402
from matplotlib.textpath import TextPath  # noqa: E402
from matplotlib.transforms import Affine2D  # noqa: E402
from PIL import Image, ImageFilter  # noqa: E402
from shapely.geometry.polygon import orient  # noqa: E402

from .geometry import as_polygons  # noqa: E402
from .styles import FONT_DIR, ROOT, TEXTURE_DIR  # noqa: E402

try:
    from matplotlib.ft2font import Kerning
    _KERN = Kerning.DEFAULT
except ImportError:  # older matplotlib
    from matplotlib.ft2font import KERNING_DEFAULT as _KERN

# OSMF attribution guidelines for physical merchandise: credit on the packaging, at the point of
# sale, and on the item itself (a label on the back is fine), with the URL printed out.
# The back label comes from scripts/make_credit_label.py; listings carry it in their text.
OSM_CREDIT = "Map data © OpenStreetMap contributors · openstreetmap.org/copyright"

BASE_W = 18.0
DPI = 300
SIZES = {"18x24": (18.0, 24.0), "12x16": (12.0, 16.0)}

Image.MAX_IMAGE_PIXELS = None


def map_aspect(style: dict) -> float:
    L = style["layout"]
    return (BASE_W - 2 * L["margin_side"]) / (24.0 - L["margin_top"] - L["map_bottom"])


# ---------- geometry -> matplotlib ----------

def polygons_path(geom) -> MplPath | None:
    verts, codes = [], []
    for poly in as_polygons(geom):
        poly = orient(poly, 1.0)
        for ring in [poly.exterior, *poly.interiors]:
            pts = list(ring.coords)
            if len(pts) < 4:
                continue
            verts += pts
            codes += [MplPath.MOVETO] + [MplPath.LINETO] * (len(pts) - 2) + [MplPath.CLOSEPOLY]
    return MplPath(verts, codes) if verts else None


def line_segments(lines) -> list[np.ndarray]:
    out = []
    for g in lines:
        parts = g.geoms if hasattr(g, "geoms") else [g]
        for p in parts:
            if p.geom_type == "LineString" and len(p.coords) >= 2:
                out.append(np.asarray(p.coords))
    return out


# ---------- text as vector outlines, with letter-spacing ----------

class Typeset:
    def __init__(self, fig, W):
        self.fig, self.W = fig, W
        self._fonts = {}

    def _ft(self, fname):
        if fname not in self._fonts:
            self._fonts[fname] = FT2Font(str(FONT_DIR / fname))
        return self._fonts[fname]

    def width(self, text, fname, size, tracking=0.0) -> float:
        """Advance width in points."""
        ft = self._ft(fname)
        ft.set_size(size, 72)
        w, prev = 0.0, None
        for ch in text:
            gi = ft.get_char_index(ord(ch))
            if prev is not None:
                w += ft.get_kerning(prev, gi, _KERN) / 64.0
            w += ft.load_char(ord(ch)).linearHoriAdvance / 65536.0
            prev = gi
        return w + tracking * size * max(len(text) - 1, 0)

    def cap_height(self, fname, size) -> float:
        fp = FontProperties(fname=str(FONT_DIR / fname), size=size)
        ext = TextPath((0, 0), "H", prop=fp).get_extents()
        return ext.y1  # points

    def draw(self, text, fname, size, x_in, y_in, color, tracking=0.0, ha="center", zorder=4, halo=None):
        ft = self._ft(fname)
        ft.set_size(size, 72)
        fp = FontProperties(fname=str(FONT_DIR / fname), size=size)
        total = self.width(text, fname, size, tracking)
        x0 = {"center": -total / 2, "left": 0.0, "right": -total}[ha]
        x, prev = x0, None
        verts, codes = [], []
        for ch in text:
            gi = ft.get_char_index(ord(ch))
            if prev is not None:
                x += ft.get_kerning(prev, gi, _KERN) / 64.0
            if not ch.isspace():
                tp = TextPath((x, 0), ch, prop=fp)
                if len(tp.vertices):
                    verts.append(tp.vertices)
                    codes.append(tp.codes)
            x += ft.load_char(ord(ch)).linearHoriAdvance / 65536.0 + tracking * size
            prev = gi
        if not verts:
            return
        path = MplPath(np.concatenate(verts), np.concatenate(codes))
        tr = Affine2D().scale(1 / 72).translate(x_in, y_in) + self.fig.dpi_scale_trans
        if halo:  # (color, width in points): a thin outline in the paper color keeps labels legible over water
            self.fig.add_artist(PathPatch(path, transform=tr, facecolor=halo[0], edgecolor=halo[0], lw=halo[1],
                                          joinstyle="round", zorder=zorder - 0.01))
        self.fig.add_artist(PathPatch(path, transform=tr, facecolor=color, lw=0, zorder=zorder))


# ---------- texture ----------

TEXTURE_STD = 0.085  # contrast of the original procedural paper.png, used to match generated textures
PDF_TEXTURE_MAX_W = 2700  # px; keeps PDFs small (150 DPI grain at 18x24), the PNG keeps full resolution


def _texture_path(name: str) -> Path:
    """'paper.png' -> assets/textures; 'textures/linen.png' (any path) -> relative to the repo."""
    p = Path(name)
    return p if p.is_absolute() else (ROOT / p if len(p.parts) > 1 else TEXTURE_DIR / p)


def load_texture(name: str, size: tuple[int, int]) -> np.ndarray:
    """Texture as fine detail in [-0.5, 0.5] around 0, resized to `size` (w, h).

    Grayscale files are used as-is (128 = neutral). Color files (e.g. Gemini scans of
    real paper) lose their overall tone and keep only the fine structure, scaled to
    the same contrast, so each style's own paper color still shows through.
    """
    img = Image.open(_texture_path(name))
    if img.mode == "L":
        g = img.resize(size, Image.BILINEAR) if img.size != size else img
        return np.asarray(g, dtype=np.float32) / 255.0 - 0.5
    g = img.convert("L").resize(size, Image.LANCZOS)
    low = g.filter(ImageFilter.GaussianBlur(radius=max(size) / 80))
    d = np.asarray(g, dtype=np.float32) - np.asarray(low, dtype=np.float32)
    return np.clip(d * (TEXTURE_STD / (d.std() + 1e-6)), -0.5, 0.5)


def _texture_rgba(t: np.ndarray, tex: dict) -> np.ndarray:
    dark, light = np.array(to_rgb(tex["dark"])), np.array(to_rgb(tex["light"]))
    rgba = np.empty(t.shape + (4,), dtype=np.uint8)
    rgba[..., :3] = (np.where(t[..., None] < 0, dark, light) * 255).astype(np.uint8)
    rgba[..., 3] = (np.clip(np.abs(t) * 2 * tex["strength"], 0, 1) * 255).astype(np.uint8)
    return rgba


def texture_overlay(fig, style, W, H):
    tex = style.get("texture")
    if not tex or not tex.get("file") or not tex.get("strength"):
        return None, None
    t = load_texture(tex["file"], (int(W * DPI), int(H * DPI)))
    ax = fig.add_axes([0, 0, 1, 1], zorder=10)
    im = ax.imshow(_texture_rgba(t, tex), extent=(0, 1, 0, 1), aspect="auto", interpolation="nearest")
    ax.set_axis_off()
    pw = min(PDF_TEXTURE_MAX_W, t.shape[1])
    pdf_t = np.asarray(Image.fromarray(t).resize((pw, int(pw * t.shape[0] / t.shape[1])), Image.BILINEAR))
    return im, _texture_rgba(pdf_t, tex)


# ---------- town labels ----------

def draw_places(fig, ts, places, style, bounds, box_in, s, lake_path, ax) -> list[str]:
    """Label up to max_towns towns (dot + name), best first, skipping any label that would overlap
    another label, the lake or the map edge. Returns the names drawn."""
    T = style.get("towns", {})
    if not places or not T.get("max", 0):
        return []
    C, F = style["colors"], style["fonts"]
    minx, miny, maxx, maxy = bounds
    mx, my, mw, mh = box_in
    size, trk, dot = T["size"] * s, T.get("tracking", 0.12), T.get("dot", 0.045) * s
    cap = ts.cap_height(F["town"], size) / 72
    pad = 0.06 * s
    to_in = lambda x, y: (mx + (x - minx) / (maxx - minx) * mw, my + (y - miny) / (maxy - miny) * mh)  # noqa: E731
    from_in = lambda X, Y: (minx + (X - mx) / mw * (maxx - minx), miny + (Y - my) / mh * (maxy - miny))  # noqa: E731
    taken, drawn = [], []
    for name, x, y, _rank in places:
        if len(drawn) >= T["max"]:
            break
        label = name.upper() if T.get("case") == "upper" else name
        X, Y = to_in(x, y)
        w = ts.width(label, F["town"], size, trk) / 72
        for side in (1, -1):
            x0 = X + side * (dot + 0.07 * s) - (w if side < 0 else 0)
            rect = (x0 - pad, Y - cap / 2 - pad, x0 + w + pad, Y + cap / 2 + pad)
            if rect[0] < mx + 0.1 * s or rect[2] > mx + mw - 0.1 * s:
                continue
            if any(not (rect[2] < r[0] or rect[0] > r[2] or rect[3] < r[1] or rect[1] > r[3]) for r in taken):
                continue
            corners = [from_in(a, b) for a in (rect[0], rect[2], (rect[0] + rect[2]) / 2) for b in (rect[1], rect[3], Y)]
            if any(lake_path.contains_point(c) for c in corners):
                continue
            break
        else:
            continue
        ax.add_patch(plt.Circle((x, y), radius=dot / mw * (maxx - minx), facecolor=C["town"], lw=0, zorder=4))
        ts.draw(label, F["town"], size, x0, Y - cap / 2, C["town"], tracking=trk, ha="left", zorder=6,
                halo=(C["land"], 2.2 * s))
        taken.append(rect)
        taken.append((X - dot - pad, Y - dot - pad, X + dot + pad, Y + dot + pad))
        drawn.append(name)
    return drawn


# ---------- poster ----------

def format_coords(lat: float, lon: float) -> str:
    ns, ew = ("N" if lat >= 0 else "S"), ("E" if lon >= 0 else "W")
    return f"{abs(lat):.4f}° {ns}   ·   {abs(lon):.4f}° {ew}"


def _case(text, mode):
    return text.upper() if mode == "upper" else text


def poster_text(lake, style, state_name, family) -> list[str]:
    """The text lines printed on the poster, top to bottom (also saved beside it for mockup checks)."""
    case = style.get("case", {})
    lines = [_case(lake.name, case.get("title")), _case(state_name, case.get("label")),
             format_coords(lake.lat, lake.lon)]
    return lines + ([family] if family else [])


def render(lake, ctx, frame, style, state_name, family, size_key, out_base: Path) -> list[Path]:
    W, H = SIZES[size_key]
    s = W / BASE_W
    L = {k: v * s if isinstance(v, (int, float)) else v for k, v in style["layout"].items()}
    C, F, SZ, TR, LN = style["colors"], style["fonts"], style["sizes"], style["tracking"], style["lines"]
    case = style.get("case", {})

    fig = plt.figure(figsize=(W, H), dpi=DPI, facecolor=C["paper"])

    # Map
    mx, my = L["margin_side"], L["map_bottom"]
    mw, mh = W - 2 * L["margin_side"], H - L["margin_top"] - L["map_bottom"]
    ax = fig.add_axes([mx / W, my / H, mw / W, mh / H])
    minx, miny, maxx, maxy = frame.bounds
    ax.set_xlim(minx, maxx)
    ax.set_ylim(miny, maxy)
    ax.set_axis_off()
    ax.add_patch(Rectangle((minx, miny), maxx - minx, maxy - miny, facecolor=C["land"], lw=0, zorder=0))

    if ctx.water is not None:
        p = polygons_path(ctx.water)
        if p is not None:
            ax.add_patch(PathPatch(p, facecolor=C["water"], lw=0, zorder=1))
    for lines, key in ((ctx.rivers, "river"), (ctx.streams, "stream")):
        segs = line_segments(lines)
        if segs and LN.get(key):
            ax.add_collection(LineCollection(segs, colors=C["water"], linewidths=LN[key] * s,
                                             capstyle="round", joinstyle="round", zorder=1.5))

    lake_path = polygons_path(lake.geom)
    grad = style.get("lake_gradient")
    if grad:
        clip = PathPatch(lake_path, facecolor="none", lw=0, zorder=2)
        ax.add_patch(clip)
        cols = np.array([to_rgb(c) for c in grad])
        n = 512
        pos = np.linspace(0, 1, len(cols))
        ramp = np.stack([np.interp(np.linspace(0, 1, n), pos, cols[:, i]) for i in range(3)], axis=-1)
        lminx, lminy, lmaxx, lmaxy = lake.geom.bounds
        im = ax.imshow(ramp[:, None, :], extent=(lminx, lmaxx, lminy, lmaxy), origin="upper",
                       aspect="auto", interpolation="bicubic", zorder=2)
        im.set_clip_path(clip)
        ax.set_xlim(minx, maxx)
        ax.set_ylim(miny, maxy)
    else:
        ax.add_patch(PathPatch(lake_path, facecolor=C["lake"], lw=0, zorder=2))
    if LN.get("lake_outline"):
        ax.add_patch(PathPatch(lake_path, facecolor="none", edgecolor=style.get("outline_color", C["lake"]),
                               lw=LN["lake_outline"] * s, zorder=2.5))

    for z, cls in ((3.0, "minor"), (3.1, "mid"), (3.2, "major")):
        segs = line_segments(ctx.roads[cls])
        if segs:
            ax.add_collection(LineCollection(segs, colors=C[f"road_{cls}"], linewidths=LN[f"road_{cls}"] * s,
                                             capstyle="round", joinstyle="round", zorder=z))

    if LN.get("frame"):
        fig.add_artist(Rectangle((mx / W, my / H), mw / W, mh / H, transform=fig.transFigure,
                                 fill=False, edgecolor=C["frame"], lw=LN["frame"] * s, zorder=5))

    # Title block
    ts = Typeset(fig, W)
    title = _case(lake.name, case.get("title"))
    title_size = SZ["title"] * s
    tw = ts.width(title, F["title"], title_size, TR["title"]) / 72
    if tw > L["title_max_width"]:
        title_size *= L["title_max_width"] / tw

    rows = [  # text, font key, size, tracking, color, gap above (in, at 18x24)
        (title, "title", title_size, TR["title"], C["text"], 0),
        (_case(state_name, case.get("label")), "label", SZ["label"] * s, TR["label"], C["text"], 0.42),
        (format_coords(lake.lat, lake.lon), "coords", SZ["coords"] * s, TR["coords"], C.get("coords", C["text"]), 0.26),
    ]
    if family:
        rows.append((family, "family", SZ["family"] * s, 0.0, C["text"], 0.55))

    heights = [ts.cap_height(F[k], size) / 72 for _, k, size, *_ in rows]
    total = sum(heights) + sum(r[5] * s for r in rows)
    top_space, bottom_space = my - 0.35 * s, L["credit_y"] + 0.3 * s
    y = (top_space + bottom_space) / 2 + total / 2
    for (text, k, size, trk, color, gap), h in zip(rows, heights):
        y -= gap * s + h
        ts.draw(text, F[k], size, W / 2, y, color, tracking=trk)

    towns = draw_places(fig, ts, ctx.places, style, (minx, miny, maxx, maxy), (mx, my, mw, mh), s, lake_path, ax)

    if style["layout"].get("credit_on_front"):
        ts.draw(OSM_CREDIT, F["credit"], SZ["credit"] * s,
                W - L["margin_side"], L["credit_y"], C["muted"], tracking=0.04, ha="right")

    tex_im, pdf_tex = texture_overlay(fig, style, W, H)

    out_base.parent.mkdir(parents=True, exist_ok=True)
    png, pdf = out_base.with_suffix(".png"), out_base.with_suffix(".pdf")
    fig.savefig(png, dpi=DPI, facecolor=C["paper"])
    if tex_im is not None:
        # Embed the texture at its own resolution in the PDF instead of resampling to 300 DPI.
        tex_im.set_data(pdf_tex)
        tex_im.set_interpolation("none")
    fig.savefig(pdf, dpi=DPI, facecolor=C["paper"])
    plt.close(fig)
    Image.open(png).convert("RGB").save(png, dpi=(DPI, DPI), optimize=False)
    out_base.with_suffix(".json").write_text(json.dumps(
        {"text": poster_text(lake, style, state_name, family), "style": style["name"], "size": size_key,
         "towns": towns},
        ensure_ascii=False, indent=2))
    return [png, pdf]

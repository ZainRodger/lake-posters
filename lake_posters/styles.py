"""Load styles.yaml and merge each style over the shared defaults."""
from __future__ import annotations

import copy
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
STYLES_FILE = ROOT / "styles.yaml"
FONT_DIR = ROOT / "assets" / "fonts"
TEXTURE_DIR = ROOT / "assets" / "textures"


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_styles(path: Path = STYLES_FILE) -> dict[str, dict]:
    raw = yaml.safe_load(path.read_text())
    defaults = raw.get("defaults", {})
    return {name: _merge(defaults, s or {}) for name, s in raw["styles"].items()}


def get_style(name: str, path: Path = STYLES_FILE) -> dict:
    styles = load_styles(path)
    for k, v in styles.items():
        if k.lower() == name.lower() or slug(k) == slug(name):
            v["name"] = k
            return v
    raise KeyError(f"Unknown style '{name}'. Available: {', '.join(styles)}")


def slug(s: str) -> str:
    return "-".join("".join(c.lower() if c.isalnum() else " " for c in s).split())

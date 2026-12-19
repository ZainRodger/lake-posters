"""Gemini API: paper textures and framed-room mockups, with a cost log and monthly cap.

Models and prices are from Google's docs (aistudio.google.com/docs/image-generation and
/docs/pricing, read 2026-12-18). Update PRICES if Google changes them.

    python -m lake_posters.gemini textures                  # generate all paper textures
    python -m lake_posters.gemini mockups                   # every finished 18x24 poster
    python -m lake_posters.gemini mockups --poster output/torch-lake/torch-lake_pine_18x24.png
"""
from __future__ import annotations

import argparse
import base64
import csv
import io
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from PIL import Image

from .styles import ROOT

IMAGE_MODEL = "gemini-nano-banana-3"     # Google's recommended image generation/editing model
CHECK_MODEL = "gemini-3.5-flash-lite"    # cheap vision model for second-opinion checks

# USD per 1M tokens (paid tier, standard).
PRICES = {
    "gemini-nano-banana-3": {"input": 1.50, "output_text": 7.50, "output_image": 30.00},
    "gemini-3.5-flash-lite": {"input": 0.30, "output_text": 2.50, "output_image": 0.0},
}
IMAGE_TOKENS = {"1K": 1120, "2K": 1680, "4K": 3780, "8K": 11340}  # output tokens per image
INPUT_IMAGE_TOKENS = 1120  # estimate per input image, used only before the call

COSTS_CSV = ROOT / "costs.csv"
TEXTURE_OUT = ROOT / "textures"
MOCKUP_OUT = ROOT / "output" / "mockups"
PRINT_PX = (5400, 7200)  # 18x24 in at 300 DPI


class BudgetExceeded(RuntimeError):
    pass


# ---------------- cost log ----------------

FIELDS = ["timestamp_utc", "job", "item", "model", "input_tokens", "output_text_tokens",
          "output_image_tokens", "image_size", "cost_usd", "cost_basis", "status", "month_total_usd"]


def monthly_budget() -> float:
    return float(os.environ.get("GEMINI_MONTHLY_BUDGET_USD", "15"))


def month_total(now: datetime | None = None) -> float:
    now = now or datetime.now(timezone.utc)
    if not COSTS_CSV.exists():
        return 0.0
    prefix = now.strftime("%Y-%m")
    with open(COSTS_CSV, newline="") as f:
        return sum(float(r["cost_usd"] or 0) for r in csv.DictReader(f) if r["timestamp_utc"].startswith(prefix))


def _log(row: dict) -> None:
    new = not COSTS_CSV.exists()
    row["month_total_usd"] = f"{month_total() + float(row['cost_usd']):.4f}"
    with open(COSTS_CSV, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


def estimate(model: str, n_input_images: int, prompt: str, image_size: str | None) -> float:
    p = PRICES[model]
    inp = n_input_images * INPUT_IMAGE_TOKENS + len(prompt) / 4
    out_img = IMAGE_TOKENS[image_size] if image_size else 0
    out_txt = 0 if image_size else 400
    return (inp * p["input"] + out_img * p["output_image"] + out_txt * p["output_text"]) / 1e6


def actual_cost(model: str, usage, image_size: str | None) -> tuple[float, dict]:
    p = PRICES[model]
    inp = usage.total_input_tokens or 0
    img = sum(m.tokens for m in (usage.output_tokens_by_modality or []) if m.modality == "image")
    txt = (usage.total_output_tokens or 0) - img + (usage.total_thought_tokens or 0)
    cost = (inp * p["input"] + img * p["output_image"] + txt * p["output_text"]) / 1e6
    return cost, {"input_tokens": inp, "output_text_tokens": txt, "output_image_tokens": img}


# ---------------- API call ----------------

_client = None


def client():
    global _client
    if _client is None:
        from google import genai
        from google.genai import types
        load_dotenv(ROOT / ".env")
        key = os.environ.get("GEMINI_API_KEY")
        if not key:
            raise SystemExit("GEMINI_API_KEY is not set (put it in .env).")
        # v1beta is required for 8K; long timeout for 4K/8K outputs (milliseconds).
        _client = genai.Client(api_key=key, http_options=types.HttpOptions(api_version="v1beta", timeout=600_000))
    return _client


def _img_part(img: Image.Image, fmt="JPEG", max_side=2048) -> dict:
    img = img.convert("RGB")
    if max(img.size) > max_side:
        img = img.copy()
        img.thumbnail((max_side, max_side), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, fmt, quality=92)
    return {"type": "image", "mime_type": f"image/{fmt.lower()}", "data": base64.b64encode(buf.getvalue()).decode()}


def call(job: str, item: str, model: str, prompt: str, images: list[Image.Image] = (),
         image_size: str | None = None, aspect: str | None = None):
    """One logged API call. Refuses to start if it could push this month past the budget."""
    est = estimate(model, len(images), prompt, image_size)
    spent, cap = month_total(), monthly_budget()
    if spent + est > cap:
        raise BudgetExceeded(f"Month spend ${spent:.2f} + this call ~${est:.3f} would pass the ${cap:.2f} cap.")
    kwargs = {"model": model,
              "input": [*(_img_part(i) for i in images), {"type": "text", "text": prompt}] if images else prompt}
    if image_size:
        kwargs["response_format"] = {"type": "image", "mime_type": "image/png", "image_size": image_size,
                                     **({"aspect_ratio": aspect} if aspect else {})}
    row = {"timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "job": job,
           "item": item, "model": model, "image_size": image_size or ""}
    for attempt in range(3):
        try:
            r = client().interactions.create(**kwargs)
            break
        except Exception as e:  # noqa: BLE001
            msg = f"{type(e).__name__}: {e}"
            dropped = re.search(r"connection|reset|disconnect|timeout|deadline", msg, re.I)
            # A request rejected outright is not billed. One whose connection dropped may have been
            # generated and billed anyway, so it is logged at the estimate to keep the cap safe.
            _log({**row, "input_tokens": 0, "output_text_tokens": 0, "output_image_tokens": 0,
                  "cost_usd": f"{est:.5f}" if dropped else "0",
                  "cost_basis": "estimate, connection dropped" if dropped else "failed, not billed",
                  "status": f"error: {msg[:120]}"})
            if attempt < 2 and (dropped or re.search(r"\b(429|500|503|504)\b", msg)):
                time.sleep(10 * (attempt + 1))
                continue
            raise
    if r.usage:
        cost, toks = actual_cost(model, r.usage, image_size)
        basis = "usage"
    else:
        cost, toks, basis = est, {}, "estimate"
    _log({**row, **{k: toks.get(k, "") for k in ("input_tokens", "output_text_tokens", "output_image_tokens")},
          "cost_usd": f"{cost:.5f}", "cost_basis": basis, "status": "ok"})
    return r


def output_image(r) -> Image.Image:
    if not (r.output_image and r.output_image.data):
        raise RuntimeError(f"No image returned. Model said: {(r.output_text or '')[:200]}")
    return Image.open(io.BytesIO(base64.b64decode(r.output_image.data)))


# ---------------- 1. paper textures ----------------

TEXTURE_PROMPTS = {
    "watercolor-paper": "cold-press watercolor paper: fine irregular tooth, faint pressed felt pattern",
    "linen": "fine natural linen canvas: even woven threads, slight slub variation",
    "aged-cream": "aged cream cotton rag paper: soft mottling, faint fibres, very slight foxing near nothing",
}
TEXTURE_RULES = ("Flat, straight-on, evenly lit scan of a blank sheet filling the entire frame. "
                 "Very subtle, low contrast, neutral color. No objects, edges, shadows, vignetting, "
                 "folds, stains, text, logos or borders. Seamless, uniform across the whole image.")


def make_texture(name: str, description: str | None = None, size: str = "8K") -> Path:
    desc = description or TEXTURE_PROMPTS[name]
    prompt = f"A high-resolution texture of {desc}. {TEXTURE_RULES}"
    r = call("texture", name, IMAGE_MODEL, prompt, image_size=size, aspect="3:4")
    img = output_image(r).convert("RGB").resize(PRINT_PX, Image.LANCZOS)
    TEXTURE_OUT.mkdir(exist_ok=True)
    path = TEXTURE_OUT / f"{name}.jpg"  # JPEG q90 keeps the repo small; the renderer high-passes it anyway
    img.save(path, quality=90, dpi=(300, 300))
    print(f"  saved {path.relative_to(ROOT)} {img.size}")
    return path


# ---------------- 2. mockups ----------------

ROOMS = {
    "living-room": ("3:2", "a cozy northern Michigan lake cabin living room: knotty pine walls, a linen sofa, "
                           "a wool throw, soft daylight from a window with a lake view. The framed print hangs "
                           "centered above the sofa"),
    "entryway": ("4:5", "a bright cottage entryway: a wooden console table with a ceramic lamp, a woven basket "
                        "and a few keys, wide-plank floor. The framed print hangs centered above the console"),
    "kitchen": ("4:3", "a calm farmhouse kitchen: white shaker cabinets, butcher-block counter, open oak shelf "
                       "with a few dishes, morning light. The framed print hangs on the wall beside the shelf"),
}
MOCKUP_RULES = (
    "The first image is a finished 18x24 inch art print. Show it in a thin natural oak frame with a white mat, "
    "as a professional interior photo. Reproduce the print EXACTLY as given, like a photograph of the real print: "
    "do not redraw, restyle, recolor, crop, mirror, simplify or add anything to it. Every shape, line and letter "
    "must stay identical, including the title text. Show the whole print, facing the camera with at most slight "
    "perspective, fully visible and not covered by any object, glare or reflection. Photorealistic, natural light."
)


def make_mockup(poster: Path, room: str, attempts: int = 2) -> Path | None:
    """Generate a room photo, check it, then put the real poster pixels back into it.

    1. The geometric check runs on Gemini's raw photo: it rejects a print that is covered, cropped,
       redrawn or simplified, or whose title lines are missing or changed.
    2. composite() replaces the print area with the actual poster, keeping the photo's lighting, so
       small details the model tends to redraw (the coordinates) are exactly as rendered.
    3. The vision model then reads the final photo's text (compared with the poster's saved text in
       code) and compares the maps."""
    from .mockcheck import check_mockup, composite, locate

    aspect, scene = ROOMS[room]
    art = Image.open(poster)
    side = poster.with_suffix(".json")
    expected = json.loads(side.read_text())["text"] if side.exists() else None
    out = MOCKUP_OUT / poster.parent.name
    out.mkdir(parents=True, exist_ok=True)
    rejected = out / "rejected"
    name = f"{poster.stem}_{room}"
    for n, raw in _tries(poster, room, aspect, scene, art, out, rejected, name, attempts):
        item = f"{poster.stem}:{room}:try{n}"
        ok, report = check_mockup(art, raw)
        mock = raw
        if ok:
            mock = composite(art, raw, locate(art, raw)[0])
            report["composited"] = True
            ok, why = vision_check(art, mock, item, expected, composited=True)
            report["vision"] = why
            if not ok:
                report["reason"] = "vision check: " + "; ".join(json.loads(why)["problems"])
        if ok:
            path = out / f"{name}.jpg"
            mock.save(path, quality=92)
            (out / f"{name}.json").write_text(json.dumps(report, indent=2))
            print(f"  ok   {path.relative_to(ROOT)}  {report['summary']}")
            return path
        rejected.mkdir(exist_ok=True)
        raw.save(rejected / f"{name}_try{n}.jpg", quality=85)
        (rejected / f"{name}_try{n}.json").write_text(json.dumps(report, indent=2))
        print(f"  REJECTED {name} try {n}: {report.get('reason')}")
    return None


def _ask_json(item: str, prompt: str, images: list[Image.Image]) -> dict:
    r = call("mockup-check", item, CHECK_MODEL, prompt, images=images)
    txt = (r.output_text or "").strip()
    m = re.search(r"\{.*\}", txt, re.S)
    try:
        return json.loads(m.group(0)) if m else {"unparseable": txt[:200]}
    except json.JSONDecodeError:
        return {"unparseable": txt[:200]}


def _norm(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def compare_text(expected: list[str], seen: list[str], check_coords: bool = True) -> list[str]:
    """Problems found comparing the poster's real text with what was read off the photo.
    Title, state and family line are large and must be read exactly. The coordinates are often too
    small to read in a room photo: unreadable is fine, but different digits are not."""
    readable = [_norm(x) for x in seen if "UNREADABLE" not in x.upper() and _norm(x)]
    joined = "".join(readable)
    problems = []
    for line in expected:
        e = _norm(line)
        if "°" in line:  # coordinates
            if not check_coords:  # pasted back from the real poster; a misread is the reader's error
                continue
            digits = re.sub(r"\D", "", e)
            seen_digits = [re.sub(r"\D", "", x) for x in readable if len(re.sub(r"\D", "", x)) >= 4]
            if seen_digits and digits not in seen_digits and digits not in "".join(seen_digits):
                problems.append(f"coordinates read as {seen_digits}, expected {digits}")
        elif e not in joined:
            problems.append(f"'{line}' not found in photo text {seen}")
    return problems


def _tries(poster, room, aspect, scene, art, out, rejected, name, attempts):
    """Photos to try, in order: earlier photos worth re-checking now that the print is pasted back
    (accepted before compositing existed, or rejected only for misdrawn coordinates), then new ones."""
    reuse = []
    prev = out / f"{name}.json"
    if prev.exists() and not json.loads(prev.read_text()).get("composited"):
        rejected.mkdir(exist_ok=True)  # set aside; it comes back only if it passes again
        prev.rename(rejected / f"{name}_pre.json")
        (out / f"{name}.jpg").rename(rejected / f"{name}_pre.jpg")
        reuse.append(rejected / f"{name}_pre.jpg")
    for js in sorted(rejected.glob(f"{name}_try*.json")):
        rep = json.loads(js.read_text())
        if rep.get("reason", "").startswith("vision check: coordinates") and not rep.get("reused"):
            rep["reused"] = True
            js.write_text(json.dumps(rep, indent=2))
            reuse.append(js.with_suffix(".jpg"))
    for f in reuse:
        print(f"  re-checking earlier photo {f.name}")
        yield f"-{f.stem.rsplit('_', 1)[1]}-recheck", Image.open(f).convert("RGB")
    used = len([f for f in rejected.glob(f"{name}_try*.jpg") if f.stem.rsplit("try", 1)[1].isdigit()]) \
        if rejected.exists() else 0
    for n in range(used + 1, used + attempts + 1):
        r = call("mockup", f"{poster.stem}:{room}:try{n}", IMAGE_MODEL, f"{MOCKUP_RULES} Scene: {scene}.",
                 images=[art], image_size="2K", aspect=aspect)
        yield n, output_image(r).convert("RGB")


def vision_check(art: Image.Image, mock: Image.Image, item: str, expected: list[str] | None,
                 composited: bool = False) -> tuple[bool, str]:
    """Second opinion from a vision model. Text: it transcribes the framed print from the photo alone
    (it never sees the original, so it cannot copy it) and the code compares that with the real text.
    Map: it compares the framed print with the original."""
    read = _ask_json(item + ":text", (
        "This photo shows a framed art print (a lake map with a title block under it). Transcribe every line "
        "of text printed on the framed print, top to bottom, exactly as printed, letter by letter; do not "
        "correct spelling or guess. Write [unreadable] for a line you can see but cannot read with certainty. "
        'Ignore anything outside the print. Reply with JSON only: {"lines": ["...", "..."]}'), [mock])
    seen = [str(x) for x in read.get("lines", [])]
    looks = _ask_json(item + ":map", (
        "Image 1 is an original art print of a lake map. Image 2 is a room photo that should contain that "
        "exact print in a frame. Compare only the map in the framed print with the map in image 1: same lake "
        "shape and islands, same shoreline detail, same road pattern, same colors. Ignore lighting, "
        "perspective, frame, mat and the text. Reply with JSON only: "
        '{"same_map": true|false, "problems": "..."}'), [art, mock])
    problems = compare_text(expected, seen, check_coords=not composited) if expected else []
    if not expected:
        problems.append("no saved poster text to compare against (re-render the poster)")
    if not seen:
        problems.append(f"no text read from photo: {read}")
    if not looks.get("same_map"):
        problems.append(f"map: {looks.get('problems') or looks}")
    return not problems, json.dumps({"text_in_photo": seen, "map": looks, "problems": problems})


def finished_posters() -> list[Path]:
    out = ROOT / "output"
    return sorted(p for p in out.glob("*/*_18x24*.png") if "mockups" not in p.parts)


# ---------------- CLI ----------------

def main(argv=None) -> int:
    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("textures")
    t.add_argument("names", nargs="*", default=list(TEXTURE_PROMPTS))
    t.add_argument("--size", default="8K", choices=list(IMAGE_TOKENS))
    m = sub.add_parser("mockups")
    m.add_argument("--poster", action="append", type=Path)
    m.add_argument("--room", action="append", choices=list(ROOMS))
    m.add_argument("--attempts", type=int, default=2, help="tries per room before giving up")
    m.add_argument("--redo", action="store_true", help="regenerate mockups that already exist")
    sub.add_parser("spend")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "spend":
            print(f"This month: ${month_total():.4f} of ${monthly_budget():.2f}")
        elif a.cmd == "textures":
            for n in a.names:
                make_texture(n, size=a.size)
        else:
            posters = a.poster or finished_posters()
            failed = []
            for p in posters:
                for room in a.room or list(ROOMS):
                    done = MOCKUP_OUT / p.parent.name / f"{p.stem}_{room}.json"
                    if not a.redo and done.exists() and json.loads(done.read_text()).get("composited"):
                        continue
                    if make_mockup(p, room, a.attempts) is None:
                        failed.append(f"{p.name}:{room}")
            if failed:
                print("No accepted mockup for:", *failed, sep="\n  ")
    except BudgetExceeded as e:
        print(f"STOPPED: {e}")
        return 2
    finally:
        print(f"Month to date: ${month_total():.4f} (cap ${monthly_budget():.2f}); log in costs.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())

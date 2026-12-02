"""One processed version laid over another, for the viewer's slider.

Two versions of a target are rarely on the same pixels: another stack, another crop, another turn of the
frame. Both are plate-solved, so the second one is moved onto the first one's pixels through the sky: every
pixel of the first is looked up in the second by its RA/Dec. The result is a picture the size of the first,
saved in cache/survey/ (served as /survey/<file>) and kept while neither image changes.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np

from . import platesolve
from .crops import _frame_path
from .survey import SURVEY_DIR, SurveyError

KINDS = ("final", "stack", "photo")
LONG_SIDE = 4096    # px: the picture made is this long at most (an onboard stack is 3888 × 6912)
GRID = 32           # px: the sky is looked up on this grid and filled in between (the distortion is smooth)
SHRINK_ABOVE = 1.5  # the other one is shrunk first when its pixels are this much finer than the first's


def _version(key: str, file: str) -> Path:
    from .build import DATA_PATH

    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    t = next((t for t in data["targets"] if t["key"] == key), None)
    v = next((v for v in (t or {}).get("versions", []) if v.get("file") == file and v.get("kind") in KINDS), None)
    path = (v or {}).get("path") or (v or {}).get("image")        # a stack or a photo has its `image`, not a `path`
    if v is None or not path:
        raise SurveyError(f"{file} is not an image of {key} (press Rescan?)")
    return _frame_path(path)


def _solve(image: Path) -> dict:
    sol = platesolve.load(image)
    if sol is None:
        raise SurveyError(f"{image.name} is not plate-solved yet (Solve all, next to Rescan).")
    return sol


def _name(image: Path) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", image.stem)


def aligned(key: str, file: str, other: str) -> dict:
    """`other` on the pixels of `file`: {"file": name in SURVEY_DIR, "size": [w, h], "overlap": share of file's
    pixels that other covers}. Both must be plate-solved."""
    import cv2
    from PIL import Image, ImageOps

    mine, theirs = _version(key, file), _version(key, other)
    out = SURVEY_DIR / f"va_{_name(mine)}__{_name(theirs)}.jpg"       # (va_: the pixel-exact look-up; vs_ ones were half a step off)
    stamp = out.with_suffix(".json")
    solves = [p for p in (platesolve.solution_path(mine), platesolve.solution_path(theirs)) if p.exists()]
    newest = max(p.stat().st_mtime for p in (mine, theirs, *solves))
    if out.exists() and stamp.exists() and out.stat().st_mtime >= newest:
        return json.loads(stamp.read_text(encoding="utf-8"))

    sa, sb = _solve(mine), _solve(theirs)
    with Image.open(theirs) as im:
        rgb = np.asarray(ImageOps.exif_transpose(im).convert("RGB"))
    with Image.open(mine) as im:
        w, h = ImageOps.exif_transpose(im).size
    # the solves went by the pictures as they were; a picture re-saved at another size is scaled to its solve
    ax, ay = sa["width"] / w, sa["height"] / h
    bx, by = rgb.shape[1] / sb["width"], rgb.shape[0] / sb["height"]
    k = 1.0
    if sa["scale_arcsec"] and sb["scale_arcsec"] and sa["scale_arcsec"] / sb["scale_arcsec"] > SHRINK_ABOVE:
        k = sb["scale_arcsec"] / sa["scale_arcsec"]
        rgb = cv2.resize(rgb, (max(1, round(rgb.shape[1] * k)), max(1, round(rgb.shape[0] * k))), interpolation=cv2.INTER_AREA)
        bx, by = rgb.shape[1] / sb["width"], rgb.shape[0] / sb["height"]

    # the sky is looked up every GRID px of the first picture (pixel centres at whole numbers) ...
    xs, ys = np.arange(0, w + GRID, GRID, dtype=float), np.arange(0, h + GRID, GRID, dtype=float)
    gx, gy = np.meshgrid(xs, ys)
    ra, dec = platesolve.image_to_sky(sa, gx.ravel() * ax, gy.ravel() * ay)
    px, py = platesolve.sky_to_image(sb, ra, dec)
    cols = len(xs)
    px, py = (px * bx).reshape(-1, cols).astype(np.float32), (py * by).reshape(-1, cols).astype(np.float32)
    # ... and read off at every pixel of the picture made (at most LONG_SIDE long), between those points
    s = min(1.0, LONG_SIDE / max(w, h))
    W, H = max(1, round(w * s)), max(1, round(h * s))
    ux = (((np.arange(W) + 0.5) / s - 0.5) / GRID).astype(np.float32)
    uy = (((np.arange(H) + 0.5) / s - 0.5) / GRID).astype(np.float32)
    at = lambda grid: cv2.remap(grid, np.tile(ux, (H, 1)), np.tile(uy[:, None], (1, W)), cv2.INTER_LINEAR,
                                borderMode=cv2.BORDER_REPLICATE)
    mapx, mapy = at(px), at(py)
    moved = cv2.remap(rgb, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    inside = (mapx >= 0) & (mapx <= rgb.shape[1] - 1) & (mapy >= 0) & (mapy <= rgb.shape[0] - 1)

    SURVEY_DIR.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".part")
    Image.fromarray(moved).save(tmp, "JPEG", quality=92, optimize=True, progressive=True)
    tmp.replace(out)
    info = {"file": out.name, "size": [W, H], "overlap": round(float(inside.mean()), 3)}
    stamp.write_text(json.dumps(info), encoding="utf-8")
    return info

"""The 3-D view of a solved photo (Plate solving's *Look in 3D*, web/static/stars3d.js): the photo's stars, each at its own
distance from Gaia, in a scene to turn by hand, the photo less those stars far behind them at the target's.

The stars are cut out of the photo as for the 3-D fly-in video (video/fly.py: the photo minus <image>_starless.jpg, one
sprite per star with its halo), at the size of the page's photo, and packed into one picture (the atlas) the page
draws them from. Their depths are the video's too (fly.depths): to scale for the Milky Way, compressed for a galaxy's
field. Made once per image and kept in cache/stars3d/<stem>_<stamp>/: scene.json, atlas.png and back.jpg.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np

from ..core.paths import CACHE_DIR

STARS3D_DIR = CACHE_DIR / "stars3d"
VERSION = 7
LONG_SIDE = 2400         # px: as the page's "large" copy of the photo
ATLAS_W = 4096           # px: the atlas's width; its height grows with the stars,
ATLAS_MAX_H = 8192       # up to this (what any graphics card takes): past it the faintest stars are left in the photo
GAP = 1                  # px between two sprites in the atlas
MATCH_PX = 3.0           # px (the page's photo): how far a sprite's star may be from its star in the distances' list


def _match(xs: np.ndarray, ys: np.ndarray, listed: list[list], k: float) -> np.ndarray:
    """Each sprite's star in the star distances' list (stardist's, its x, y in solve px times k to ours): the nearest
    within MATCH_PX, else −1. So the page can show one colour's stars, or a cluster's, in 3D as on the photo."""
    out = np.full(len(xs), -1, np.int64)
    grid: dict[tuple[int, int], list[int]] = {}
    for j, row in enumerate(listed):
        grid.setdefault((int(row[0] * k // MATCH_PX), int(row[1] * k // MATCH_PX)), []).append(j)
    for i, (x, y) in enumerate(zip(xs, ys)):
        best, bd = -1, MATCH_PX ** 2
        gx, gy = int(x // MATCH_PX), int(y // MATCH_PX)
        for qx in (gx - 1, gx, gx + 1):
            for qy in (gy - 1, gy, gy + 1):
                for j in grid.get((qx, qy), ()):
                    dd = (listed[j][0] * k - x) ** 2 + (listed[j][1] * k - y) ** 2
                    if dd <= bd:
                        best, bd = j, dd
        out[i] = best
    return out


def _pack(sizes: list[tuple[int, int]], order: np.ndarray) -> tuple[dict[int, tuple[int, int]], int]:
    """Shelves, tallest first: {star: (x, y)} for those that fit in ATLAS_W × ATLAS_MAX_H (taken in `order`, the
    brightest first, so the faintest are the ones left out), and the height used."""
    keep: list[int] = []
    area = 0
    for i in order:                              # a first guess at who fits: the area, with room for the shelves
        w, h = sizes[i]
        area += (w + GAP) * (h + GAP)
        if area > ATLAS_W * ATLAS_MAX_H * 0.8:
            break
        keep.append(int(i))
    while True:
        at: dict[int, tuple[int, int]] = {}
        x = y = shelf = 0
        for i in sorted(keep, key=lambda i: -sizes[i][1]):
            w, h = sizes[i]
            if x + w > ATLAS_W:
                x, y, shelf = 0, y + shelf + GAP, 0
            at[i] = (x, y)
            x += w + GAP
            shelf = max(shelf, h)
        height = y + shelf
        if height <= ATLAS_MAX_H or not keep:
            return at, height
        keep = keep[: int(len(keep) * 0.9)]


def _galaxies(image: Path, size: tuple[int, int]) -> tuple[list[list], list[float] | None]:
    """The galaxies Plate solving found in the photo. The others, with a distance: [[name, light-years, x, y, r], …] in
    the page's photo px (r: their circle); the page can set each at its own distance (*Galaxies to scale*), cut out of
    the photo behind. And the image's own target when it is a galaxy: [x, y, r], so to scale the photo is cut down to
    it as the others are, without the grey sheet round it; None when it isn't one (or isn't found)."""
    from ..cards import post
    from . import crops

    try:
        data = post._data()
        for t in data["targets"]:
            for v in t["versions"]:
                if v.get("path") and crops._frame_path(v["path"]) == image:
                    frame, _ = post._frame(data, t, v)
                    px = lambda o: [round(o["x"] * size[0], 1), round(o["y"] * size[1], 1),  # noqa: E731
                                    round(max((o.get("r") or 0) * size[0], 8.0), 1)]
                    others = [[o["name"], float(o["distance_ly"]), *px(o)]
                              for o in frame or [] if o.get("kind") == "galaxy" and not o.get("main") and o.get("distance_ly")]
                    main = next((px(o) for o in frame or [] if o.get("kind") == "galaxy" and o.get("main") and o.get("r")), None)
                    return others, main
    except Exception:  # noqa: BLE001 - the scene is whole without them: no switch on the page
        return [], None
    return [], None


def _ruler(ly: np.ndarray, u: np.ndarray, compressed: bool, distance: float | None) -> list[list[float]]:
    """The marks of the page's ruler along the line of sight: [[light-years, depth], …] at round distances, the depth
    as the stars' own (fly.depths: read off their mapping, so it holds when it is a log scale too). To scale, evenly
    spaced (1, 2 or 5 × a power of ten, about five of them); squeezed (a galaxy's field), each power of ten (and 2 and
    5 × when that makes fewer than four)."""
    ok = (ly > 0) & (u > 0)
    if ok.sum() < 2:
        return []
    order = np.argsort(ly[ok])
    lys, us = ly[ok][order], u[ok][order]
    if compressed:
        ks = range(int(np.floor(np.log10(lys[0]))), int(np.floor(np.log10(lys[-1]))) + 1)
        ticks = [10.0 ** k for k in ks if lys[0] <= 10.0 ** k <= lys[-1]]
        if len(ticks) < 4:                           # a narrow range: 2 and 5 × too
            ticks = [m * 10.0 ** k for k in ks for m in (1, 2, 5) if lys[0] <= m * 10.0 ** k <= lys[-1]]
        return [[t, round(float(np.interp(np.log(t), np.log(lys), us)), 5)] for t in ticks]
    reach = max(float(np.percentile(lys, 99)), distance or 0)
    raw = reach / 5
    step = min((m * 10 ** np.floor(np.log10(raw)) for m in (1, 2, 5, 10)), key=lambda v: abs(v - raw))
    return [[float(t), round(float(t / distance), 5)] for t in np.arange(step, reach * 1.001, step)] if distance else []


def scene(image: Path) -> dict:
    """The 3-D scene of a solved image with a starless copy: {"dir": its folder's name, "count"}, made the first time."""
    from PIL import Image

    from ..core.catalog import Catalog
    from ..video import fly
    from . import gaia, platesolve, stardist, starlight

    bare_path = starlight.starless_of(image)
    if bare_path is None:
        raise ValueError(f"No starless copy of {image.name}: save it beside it as {image.stem}_starless.jpg.")
    sol = platesolve.load(image)
    if not sol:
        raise ValueError("Solve the image first.")
    stamp = f"{int(image.stat().st_mtime)}_{int(bare_path.stat().st_mtime)}_{VERSION}"
    name = f"{image.stem}_{stamp}"
    out = STARS3D_DIR / name
    if (out / "scene.json").exists():
        return {"dir": name, "count": len(json.loads((out / "scene.json").read_text(encoding="utf-8"))["stars"])}

    try:
        rows = gaia.stars(sol, platesolve.image_path(sol).stem)
    except gaia.GaiaError as e:
        raise ValueError(str(e)) from e
    with Image.open(image) as im:
        photo = im.convert("RGB")
    k = min(1.0, LONG_SIDE / max(photo.size))
    size = (round(photo.width * k), round(photo.height * k))
    if k != 1.0:
        photo = photo.resize(size, Image.Resampling.LANCZOS)
    with Image.open(bare_path) as im:
        bare = im.convert("RGB").resize(size, Image.Resampling.LANCZOS)
    sprites, xs, ys, ly, background, _, _ = fly._CUTS.get(photo, bare, sol, rows)

    target = Catalog().find(sol.get("target") or "")
    distance = target.distance_ly if target else None
    u, compressed = fly.depths(np.asarray(ly, np.float64), distance)
    listed = stardist.known(image)
    di = (_match(np.asarray(xs), np.asarray(ys), listed["stars"], size[0] / listed["width"]) if listed
          else np.full(len(xs), -1, np.int64))

    # each sprite as it is in the photo (its first level), the brightest kept first if the atlas fills up
    patches = [np.clip(lv[0] + 0.5, 0, 255).astype(np.uint8) for lv, _, _ in sprites]
    sizes = [(p.shape[1], p.shape[0]) for p in patches]
    flux = np.array([float(p.sum()) for p in patches])
    at, height = _pack(sizes, np.argsort(-flux))
    atlas = np.zeros((max(height, 1), ATLAS_W, 3), np.uint8)
    stars = []
    for i, (ax, ay) in at.items():
        w, h = sizes[i]
        atlas[ay:ay + h, ax:ax + w] = patches[i]
        _, cx, cy = sprites[i]
        stars.append([round(float(xs[i]), 2), round(float(ys[i]), 2), round(float(u[i]), 5), ax, ay, w, h,
                      round(float(cx), 2), round(float(cy), 2), round(float(ly[i])), int(di[i])])
    # a star left out of the atlas goes back into the background, so the photo is still whole from the front
    back = np.asarray(background, np.float32).copy()
    for i in set(range(len(sprites))) - set(at):
        p = patches[i]
        _, cx, cy = sprites[i]
        x0, y0 = int(round(xs[i] - cx)), int(round(ys[i] - cy))
        h, w = p.shape[:2]
        sx0, sy0 = max(0, -x0), max(0, -y0)
        x1, y1 = min(size[0], x0 + w), min(size[1], y0 + h)
        if x1 > max(0, x0) and y1 > max(0, y0):
            back[max(0, y0):y1, max(0, x0):x1] += p[sy0:sy0 + y1 - max(0, y0), sx0:sx0 + x1 - max(0, x0)]

    gals, main_gal = _galaxies(image, size)
    tmp = STARS3D_DIR / f"{name}.part"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    Image.fromarray(atlas).save(tmp / "atlas.png", optimize=False)
    Image.fromarray(np.clip(back + 0.5, 0, 255).astype(np.uint8)).save(tmp / "back.jpg", "JPEG", quality=92)
    (tmp / "scene.json").write_text(json.dumps({
        "v": VERSION, "width": size[0], "height": size[1], "atlas": [ATLAS_W, int(atlas.shape[0])],
        "target": target.common_name if target else sol.get("target"), "distance_ly": distance,
        "compressed": bool(compressed), "left_out": len(sprites) - len(at),
        # the photo's sky (each colour's median, 0 … 1): taken off it as the view turns, so the photo behind the stars
        # fades to its nebula or galaxy instead of a grey sheet
        "sky": [round(float(v) / 255, 4) for v in np.median(back.reshape(-1, 3), axis=0)],
        "galaxies": gals,
        "main_galaxy": main_gal,
        "ruler": _ruler(np.asarray(ly, np.float64), np.asarray(u, np.float64), compressed, distance),
        # per star: x, y (photo px), depth (the target at 1), its sprite in the atlas (x, y, w, h), the star's
        # place in its sprite (cx, cy), light-years, its index in the star distances' list (−1: not in it)
        "stars": stars}, separators=(",", ":")), encoding="utf-8")
    for old in STARS3D_DIR.glob(f"{image.stem}_*"):          # an older look at the same image
        if old.is_dir() and old.name != name and not old.name.endswith(".part"):
            shutil.rmtree(old, ignore_errors=True)
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)
    return {"dir": name, "count": len(stars)}

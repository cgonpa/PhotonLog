"""How far away the stars of a plate-solved image are: every star Siril's findstar detects in it, matched to
ESA's Gaia (photonlog.library.gaia: DR4 with its GSP-Phot distances; DR3 with Bailer-Jones et al.'s where asked before).

findstar fits a star's profile to each detection, so its list is the honest count of the stars in *your*
image (the starless trick of video/fly.py finds blobs, doubles and leftovers included). Its x, y are the
picture's own pixels as you see it. Each star takes the brightest Gaia star within MATCH_PX (more for a wide
one) of its centre; a star Gaia has nothing for (fainter than its G limit, or a blend) stays unmeasured.

Kept in cache/stardist/<image stem>.json, made again when the image or its solution changes. Used by the
Plate solving view (a layer of the stars coloured by distance, and a table) and the glass card *The stars in
this photo*.
"""

from __future__ import annotations

import json
import math
import tempfile
from pathlib import Path

import numpy as np

from ..core.paths import CACHE_DIR
from . import gaia, platesolve

STARDIST_DIR = CACHE_DIR / "stardist"
VERSION = 3
MATCH_PX = 2.5           # px: how far a Gaia star may be from a detection's centre
BIN_DEX = 0.1            # the histogram's bins, in log10 of light-years


class StarDistError(RuntimeError):
    """Something to say in plain words."""


def _findstar(image: Path, siril: Path) -> list[tuple[float, float, float, float]]:
    """(x, y, Siril's instrumental magnitude, FWHM px) of every star findstar detects."""
    with tempfile.TemporaryDirectory(prefix="photonlog-stars-") as tmp:
        ok, lines = platesolve._siril_run(siril, Path(tmp), "\n".join(
            ["requires 1.4.0", f"load {platesolve._siril_path(image)}", "findstar -out=stars.lst", ""]), 300)
        out = Path(tmp) / "stars.lst"
        if not ok or not out.exists():
            raise StarDistError(f"Siril couldn't find the stars in {image.name}: {' '.join(lines[-2:])}")
        rows = [l.split() for l in out.read_text(encoding="utf-8", errors="replace").splitlines()
                if l.strip() and not l.startswith("#")]
    # star#  layer  B  A  beta  X  Y  FWHMx  FWHMy  FWHMx"  FWHMy"  angle  RMSE  mag  …
    return [(float(r[5]), float(r[6]), float(r[13]), max(float(r[7]), float(r[8]))) for r in rows if len(r) > 13]


def _stamp(image: Path, sol: dict) -> list:
    st = image.stat()
    return [st.st_size, int(st.st_mtime), sol.get("solved"), gaia.VERSION]


def of_image(image: Path, siril: Path | None) -> dict:
    """The stars of a solved image with their distances: {"found": how many findstar detected, "stars": [[x, y,
    light-years, Gaia G, BP−RP, A_G, E(BP−RP), pmRA, pmDec], …] nearest first (see gaia.stars), "width", "height", "credit"}. Asks Siril (seconds) and Gaia (half a
    minute, once per field) the first time."""
    sol = platesolve.load(image)
    if sol is None:
        raise StarDistError(f"{image.name} is not plate-solved yet.")
    path = STARDIST_DIR / f"{image.stem}.json"
    stamp = _stamp(image, sol)
    if path.exists():
        kept = json.loads(path.read_text(encoding="utf-8"))
        if kept.get("v") == VERSION and kept.get("stamp") == stamp:
            return kept
    if siril is None:
        raise StarDistError("Siril isn't installed (siril_cli in config/library.yaml): it finds the stars.")
    found = _findstar(image, siril)
    try:
        rows = gaia.stars(sol, image.stem)
    except gaia.GaiaError as e:
        raise StarDistError(str(e)) from e
    g = np.asarray([r[:4] for r in rows], np.float64) if rows else np.zeros((0, 4))      # ra, dec, G, light-years
    gx, gy = platesolve.sky_to_image(sol, g[:, 0], g[:, 1]) if len(g) else (np.zeros(0), np.zeros(0))
    cell = 8.0
    grid: dict[tuple[int, int], list[int]] = {}
    for j, (a, b) in enumerate(zip(gx, gy)):
        grid.setdefault((int(a // cell), int(b // cell)), []).append(j)
    stars, inst = [], []
    for x, y, m, fwhm in found:
        r = max(MATCH_PX, 0.5 * fwhm)
        best = None
        for qx in range(int((x - r) // cell), int((x + r) // cell) + 1):
            for qy in range(int((y - r) // cell), int((y + r) // cell) + 1):
                for j in grid.get((qx, qy), ()):
                    if (gx[j] - x) ** 2 + (gy[j] - y) ** 2 <= r * r and (best is None or g[j, 2] < g[best, 2]):
                        best = j
        if best is not None:
            _, _, _, _, bp_rp, ag, ebr, pmra, pmdec = rows[best]
            stars.append([round(x, 1), round(y, 1), round(float(g[best, 3])), round(float(g[best, 2]), 2), bp_rp, ag, ebr,
                          pmra, pmdec])
            inst.append((m, float(g[best, 2])))
    stars.sort(key=lambda s: s[2])
    out = {"v": VERSION, "stamp": stamp, "found": len(found), "stars": stars, "width": sol["width"],
           "height": sol["height"], "credit": gaia.CREDIT, "depth": _depth([m for _, _, m, _ in found], inst)}
    STARDIST_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)
    return out


EYE_LIMIT = 6.5          # the faintest stars an eye sees on a dark, moonless night


def _depth(mags: list[float], pairs: list[tuple[float, float]]) -> float | None:
    """How faint the photo goes: Siril's brightness of every star it found, set on Gaia's scale by the matched
    ones (their median offset, from stars bright enough to be measured well and not saturated), and the faint end
    of that (the 99th percentile, so a few noise detections don't count). None with too few to tell."""
    good = [g - m for m, g in pairs if 10.0 <= g <= 16.0]
    if len(good) < 20 or not mags:
        return None
    zp = float(np.median(good))
    return round(float(np.percentile(np.asarray(mags) + zp, 99)), 1)


def hr_points(stars: list[list]) -> list[list]:
    """The stars that can go on an HR diagram, as [index into stars, colour, absolute magnitude, dust-corrected]:
    the colour BP−RP and the true brightness M_G = G − 5 log10(distance in pc) + 5, both corrected for the dust in
    front of the star where Gaia measured it (A_G, E(BP−RP)), as seen if it stood 10 parsecs away."""
    out = []
    for i, (_, _, ly, g, bp_rp, ag, ebr, *_) in enumerate(stars):
        if bp_rp is None or ly <= 0:
            continue
        mg = g - 5 * math.log10(ly / gaia.LY_PER_PC) + 5
        dusty = ag is not None and ebr is not None
        if dusty:
            mg, bp_rp = mg - ag, bp_rp - ebr
        out.append([i, round(bp_rp, 3), round(mg, 2), dusty])
    return out


def known(image: Path) -> dict | None:
    """of_image's answer if it was worked out already (nothing is asked), else None."""
    sol = platesolve.load(image)
    path = STARDIST_DIR / f"{image.stem}.json"
    if sol is None or not path.exists():
        return None
    kept = json.loads(path.read_text(encoding="utf-8"))
    return kept if kept.get("v") == VERSION and kept.get("stamp") == _stamp(image, sol) else None


def histogram(dists: list[float]) -> dict:
    """Counts in BIN_DEX-wide bins of log10(light-years), from the bin of the nearest to that of the farthest:
    {"lo": log10 of the first bin's start, "dex": bin width, "counts": […]}."""
    if not dists:
        return {"lo": 2.0, "dex": BIN_DEX, "counts": []}
    logs = np.log10(np.maximum(np.asarray(dists, np.float64), 1.0))
    lo = math.floor(logs.min() / BIN_DEX) * BIN_DEX
    n = max(1, math.ceil((logs.max() - lo) / BIN_DEX + 1e-9))
    counts = np.bincount(np.minimum(((logs - lo) / BIN_DEX).astype(int), n - 1), minlength=n)
    return {"lo": round(lo, 3), "dex": BIN_DEX, "counts": counts.tolist()}


def summary(data: dict) -> dict:
    """The few numbers a page or a card tells: found, measured, nearest, median and farthest (light-years),
    and the histogram. The farthest is the 99th percentile's star, so one bad parallax doesn't speak for all."""
    d = [s[2] for s in data["stars"]]
    if not d:
        return {"found": data["found"], "measured": 0}
    far = int(round(0.99 * (len(d) - 1)))
    return {"found": data["found"], "measured": len(d), "nearest": d[0], "median": float(np.median(d)),
            "farthest": d[far], "nearest_i": 0, "farthest_i": far, "histogram": histogram(d),
            "depth": data.get("depth"), "eye_times": round(10 ** (0.4 * (data["depth"] - EYE_LIMIT)))
            if data.get("depth") else None}

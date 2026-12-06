"""Light curves: how bright each star of a field was, sub after sub, and which of them changed.

Every sub of a night is matched to Gaia's stars as the asteroid search does it (asteroids.sky_map: the S50 Pro is
alt-az, each sub has its own sky-to-pixel map), and the light of every Gaia star down to G = MEASURE_LIMIT is added
up in a small circle around where it is, less the sky around it. A sub has no brightness scale of its own (thin
cloud, the star sinking into thicker air, the darker corners of a frame without flats), so each sub is put on
Gaia's: the difference to Gaia's G of a few hundred steady stars, fitted as a smooth surface over the frame plus a
term in the stars' colour (the camera's light isn't Gaia's G band). What the surface can't follow is taken out
twice more: the frame's own pattern, from where on the frame every steady star was through the night (a flat made
of the stars), and, when the curves are read, what each star's nearest steady stars did together (a patch of thin
cloud). Subs under cloud are left out. What is left of a star's curve is its own.

A sub's point is rough (0.04 mag for a bright star: the star falls on other red, green and blue pixels each time),
so curves are read in bins of BIN_S seconds, a few hundredths to 0.01 mag. A star *varies* when its binned curve
scatters several times more than those of the stars as bright as it, in a smooth way (one bin after another, not
noise), or when its nights differ by far more than its peers' do. It isn't believed where the stars around it are
restless too (the place, not the star), when it was in the frame for only part of the night, or when it has a
neighbour in its circle (every Gaia source down to G = NEIGHBOUR_LIMIT counts).

What is known already comes from the AAVSO's International Variable Star Index (VSX; Watson et al. 2006), asked of
VizieR once per field: a varying star gets its name, type and period from there, and every listed variable within
reach says whether these subs saw it move. Less is asked of a listed star (the index says where to look), but not
when it moves several times more than the index says it does.

Kept in cache/lightcurves/: <target>_<night>_raw.npz (every star's light in every sub as measured: the slow part),
<target>_<night>.npz (the same on Gaia's scale), gaia_<image>.json, vsx_<image>.json and <target>.json (the
varying stars and the known ones, with their binned curves: what the page reads).

Credit when it is shown: AAVSO VSX (Watson et al. 2006) via VizieR (CDS); stars ESA/Gaia/DPAC.

    python -m photonlog.library.lightcurves NGC7331                 every night of the target with subs on disk
    python -m photonlog.library.lightcurves NGC7331 2026-10-12      one night
"""

from __future__ import annotations

import json
import math
import sys
import threading
import urllib.parse
import urllib.request
from datetime import date, datetime
from pathlib import Path

import numpy as np

from ..core.paths import CACHE_DIR
from . import asteroids as ast

LIGHTCURVES_DIR = CACHE_DIR / "lightcurves"
VERSION = 1
CREDIT = "AAVSO VSX (Watson et al. 2006) via VizieR (CDS); stars ESA/Gaia/DPAC"
VIZIER = ("https://vizier.cds.unistra.fr", "https://vizier.cfa.harvard.edu")      # CDS, then its mirror at Harvard

MEASURE_LIMIT = 15.5        # Gaia G: fainter, a sub's point is noise (0.4 mag) and a bin's hardly better
MATCH_LIMIT = 15.5          # the stars a sub is matched to (as the asteroid search)
NEIGHBOUR_LIMIT = 18.0      # Gaia G: every source down to here counts as a neighbour
WIDE_G = 12.5               # Gaia G: brighter stars are read in the wide circle, fainter in the small one
REF_G = (10.5, 14.0)        # the steady stars a sub's scale is fitted on: not saturated, not noisy
COLOUR = (0.0, 2.0)         # BP−RP: the colour term isn't stretched past the steady stars' colours (a carbon star's 4.9
                            # would multiply every sub's small error in the term by four)
MIN_REF = 40                # fewer in a sub: cloud, the sub is left out
RADII = (2.5, 4.0)          # binned px (4.6"/px): the circle for faint stars, and for bright ones
SKY = (7, 10)               # binned px: the ring the sky is read from
CORE = 2.5                  # binned px: where a bright star's own centre is looked for
SATURATED = 60000           # ADU of one raw pixel: brighter, the star's light isn't all counted
CROWD_PX = 2.0              # binned px past a star's circle: a neighbour nearer than that puts all its light in it
CROWD_FAR = 60.0            # arcsec: past its reach only a neighbour's wings come in: CROWD_WING of its light at the
CROWD_WING = 0.05           # reach, falling off as distance cubed, out to CROWD_FAR (enough for a star four magnitudes
                            # brighter, half an arcminute off, to spoil a curve)
CROWD_RING = 0.15           # ... and no less than this while the neighbour stands in the ring the sky is read from: a
                            # star as bright as the one measured, there, moves the sky under it as the field turns
CROWD_MAX = 0.10            # of the star's own light: more from neighbours, the star is left out
CROWD_REF = 0.02            # ... and it is no steady star to fit the scale on
STEADY_MIN = 400            # steady stars wanted: in a Milky Way field with fewer that clean, the least crowded ones
EDGE = SKY[1] + 2
FLAT_CELL = 60              # binned px: the grid of the frame's own pattern (see _frame_pattern)
FLAT_MIN = 30               # measurements in a cell before it says anything

BIN_S = 300.0               # a point of the curve the page shows: five minutes
SCALES = (1, 3, 6)          # a curve is judged in bins of 5, 15 and 30 minutes: a slow drift shows in the long ones
NEIGHBOURS = 24             # the steady stars nearest a star: what they all do together isn't the star's doing
MIN_IN_BIN = 4              # subs: fewer in a bin and it has no point
MIN_BINS = 6                # bins of a night before its curve says anything
MIN_COARSE = 4              # ... and of the longer bins
INDEX_MIN = 4.0             # an unlisted varying star's binned scatter, in units of its peers'
COVER_MIN = 0.8             # of the night's bins: an unlisted star seen for less (it came into the frame late) isn't judged
COVER_KNOWN = 0.5           # ... a listed variable needs less
SOLID_MIN = 0.9             # of the subs between its first and last: an unlisted star missing from more (its core
                            # saturates in the sharper subs, say) isn't judged
LEVEL_MAX = 0.5             # mag from Gaia's G: further, the circle doesn't hold that star alone (a blend, a galaxy)
AMP_KNOWN = 3.0             # a listed variable moving this many times more than the index says: not its doing
AROUND = 10                 # the stars nearest a varying one ...
AROUND_INDEX = 2.0          # ... are they restless too?
AROUND_MAX = 2              # more than this many: it is the place (thin cloud, the frame's edge), not the star
CLOUD_MAG = 0.25            # a sub this much dimmer than the clear ones around it: cloud, left out
CLOUD_NIGHT = 0.5           # ... or than the night's clear subs (a spell of cloud dims every sub around it alike)
CLOUD_FIT = 1.8             # ... or whose steady stars scatter this many times more about its scale than the night's do
GAIA_EPOCH = 2017.5         # when Gaia DR4's positions are for (DR3's: 2016.0); the stars have moved on since
ETA_MAX = 1.0               # von Neumann's ratio: 2 for noise, towards 0 for a smooth curve
NIGHT_SIGMA = 5.0           # nights apart by this many times what the peers' are: it changed between them
NIGHT_UNLISTED = 8.0        # ... and by this many for a star no catalogue lists
NIGHT_MIN = 0.1             # ... and by at least this many magnitudes
NIGHT_AROUND = 2.5          # the stars around it whose nights are this far apart (in the same units) count as restless
NIGHT_SUB = 0.4             # mag a sub: a star rougher than this on a night is too faint for that night's level to count
                            # (subs where it has no light are left out, so its level reads too bright, by the exposure)
SEEN_INDEX = 3.0            # a listed variable "seen": less is asked when a catalogue says where to look

_K = SKY[1]
_DY, _DX = np.mgrid[-_K:_K + 1, -_K:_K + 1]
_RR = np.hypot(_DX, _DY)
_RING = (_RR >= SKY[0]) & (_RR <= SKY[1])
_CORE = _RR <= CORE


class LightCurveError(RuntimeError):
    """Something to say in plain words."""


# --- the stars to measure ---------------------------------------------------------------------

def gaia_field(sol: dict, stem: str) -> list[list]:
    """Every Gaia DR4 source of a solved image's field down to G = NEIGHBOUR_LIMIT, as [ra, dec, G, BP−RP, pmRA, pmDec,
    variable] (BP−RP and the motions None where Gaia has none; variable: Gaia's own photometry found it varying). Not the stars of gaia.stars: those are only the ones with a
    distance, and a star without one (a close pair, mostly) still puts its light in its neighbour's circle. Asked
    once of the same service, kept in cache/lightcurves/gaia_<image>.json."""
    from . import gaia

    path = LIGHTCURVES_DIR / f"gaia_{stem}.json"
    if path.exists():
        kept = json.loads(path.read_text(encoding="utf-8"))
        if kept.get("v") == VERSION and kept.get("center") == sol["center"] and kept.get("cols") == 7:
            return kept["stars"]
    c = sol["center"]
    radius = math.hypot(*sol["fov_arcmin"]) / 120 * 1.02
    query = ("SELECT ra, dec, phot_g_mean_mag, bp_rp, pmra, pmdec, phot_variable_flag FROM gaiadr4.gaia_source "
             f"WHERE 1 = CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', {c['ra']}, {c['dec']}, {radius:.5f})) "
             f"AND phot_g_mean_mag < {NEIGHBOUR_LIMIT}")
    url = gaia.TAP + "?" + urllib.parse.urlencode({"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "json",
                                                   "MAXREC": 1000000, "QUERY": query})
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "photonlog"}), timeout=300) as r:
            rows = json.loads(r.read())["data"]
    except (OSError, ValueError, KeyError) as e:
        raise LightCurveError(f"Couldn't ask Gaia for the stars of this field ({e}).") from e
    keys = ("ra", "dec", "phot_g_mean_mag", "bp_rp", "pmra", "pmdec", "phot_variable_flag")
    out = []
    for row in rows:
        if isinstance(row, dict):
            row = [row.get(k) for k in keys]
        if row[0] is None or row[1] is None or row[2] is None:
            continue
        out.append([round(row[0], 7), round(row[1], 7), round(row[2], 2)] +
                   [None if v is None else round(v, 3) for v in row[3:6]] + [str(row[6]).strip('"') == "VARIABLE"])
    if not out:
        raise LightCurveError("Gaia has no stars for this field.")
    LIGHTCURVES_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps({"v": VERSION, "center": sol["center"], "limit": NEIGHBOUR_LIMIT, "cols": 7,
                               "stars": out}),
                   encoding="utf-8")
    tmp.replace(path)
    return out


def catalogue(sol: dict, stem: str, year: float | None = None) -> dict:
    """Gaia's stars of a solved image's field as arrays: ra, dec, g, colour (BP−RP, the median where Gaia has none),
    xi/eta (arcsec on the tangent plane about the image's centre) and crowd: the light of its neighbours within
    CROWD_PX of its circle over its own. Only the stars down to MEASURE_LIMIT; the fainter ones count as neighbours."""
    rows = gaia_field(sol, stem)
    ra = np.array([r[0] for r in rows], float)
    dec = np.array([r[1] for r in rows], float)
    g = np.array([r[2] for r in rows], float)
    col = np.array([np.nan if r[3] is None else r[3] for r in rows], float)
    col = np.where(np.isfinite(col), col, np.nanmedian(col) if np.isfinite(col).any() else 0.8)
    # where each star is now, not in 2017: a near one has moved an arcsecond or more (xi, eta only; ra, dec stay Gaia's)
    dt = (year if year is not None else datetime.now().year + 0.5) - GAIA_EPOCH
    pmra = np.array([r[4] or 0 for r in rows], float)
    pmdec = np.array([r[5] or 0 for r in rows], float)
    xi, eta = ast._tangent(ra + pmra * dt / 3.6e6 / np.cos(np.radians(dec)), dec + pmdec * dt / 3.6e6,
                           sol["center"]["ra"], sol["center"]["dec"])
    flux = 10 ** (-0.4 * g)
    px = ast.BIN * ast.PIXEL_UM / (ast.FOCAL_MM * 1000) * 206264.8     # arcsec per binned pixel
    reach = (np.where(g < WIDE_G, RADII[1], RADII[0]) + CROWD_PX) * px  # how near a neighbour matters, by the circle
    by_eta = np.argsort(eta)                                          # neighbours are looked for in a band of eta
    eta_sorted = eta[by_eta]
    keep = np.flatnonzero(g < MEASURE_LIMIT)
    keep = keep[np.argsort(eta[keep])]
    crowd = np.zeros(len(keep))
    for a in range(0, len(keep), 300):                               # in pieces: a Milky Way field has 200,000 stars
        k = keep[a:a + 300]
        lo = np.searchsorted(eta_sorted, eta[k].min() - CROWD_FAR)
        hi = np.searchsorted(eta_sorted, eta[k].max() + CROWD_FAR)
        band = by_eta[lo:hi]
        d = np.hypot(xi[k, None] - xi[None, band], eta[k, None] - eta[None, band])
        wing = CROWD_WING * (reach[k, None] / np.maximum(d, 1e-3)) ** 3
        wing = np.where(d < (SKY[1] + 1) * px, np.maximum(wing, CROWD_RING), wing)
        share = np.where(d < reach[k, None], 1.0, np.where(d < CROWD_FAR, wing, 0.0))
        share[band[None, :] == k[:, None]] = 0
        crowd[a:a + 300] = (share * flux[None, band]).sum(axis=1) / flux[k]
    order = np.argsort(g[keep])                                       # brightest first, as the star match wants them
    keep, crowd = keep[order], crowd[order]
    gvar = np.array([bool(r[6]) for r in rows])
    return {"ra": ra[keep], "dec": dec[keep], "g": g[keep], "colour": col[keep], "xi": xi[keep], "eta": eta[keep],
            "crowd": crowd, "gvar": gvar[keep]}


def steady(g: np.ndarray, crowd: np.ndarray) -> np.ndarray:
    """The stars a scale is fitted on: REF_G bright and alone (CROWD_REF); where that leaves fewer than STEADY_MIN,
    the STEADY_MIN least crowded of that brightness, none past CROWD_MAX."""
    bright = (g > REF_G[0]) & (g < REF_G[1])
    limit = CROWD_REF
    if (bright & (crowd < limit)).sum() < STEADY_MIN and bright.sum():
        ranked = np.sort(crowd[bright])
        limit = min(CROWD_MAX, float(ranked[min(STEADY_MIN, len(ranked)) - 1]) + 1e-9)
    return bright & (crowd < limit)


# --- one sub ----------------------------------------------------------------------------------

def _load(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """A sub binned 2x2 (one Bayer cell) as float32, and the brightest raw pixel of each cell (for saturation)."""
    import warnings

    from astropy.io import fits

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        a = fits.getdata(path)
    b = ast.BIN
    h, w = a.shape[0] // b * b, a.shape[1] // b * b
    cells = a[:h, :w].reshape(h // b, b, w // b, b)
    return cells.sum(axis=(1, 3), dtype=np.float32), cells.max(axis=(1, 3))


def _photometry(img: np.ndarray, peak: np.ndarray, xy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Instrumental magnitudes (−2.5 log ADU) of the stars at xy (binned px), one row per circle of RADII, NaN where
    a star is off the sub, saturated or has no light; and the sky under each (ADU per binned px)."""
    h, w = img.shape
    xi, yi = np.rint(xy[:, 0]).astype(int), np.rint(xy[:, 1]).astype(int)
    idx = np.flatnonzero((xi > EDGE) & (xi < w - EDGE - 1) & (yi > EDGE) & (yi < h - EDGE - 1))
    out = np.full((len(RADII), len(xy)), np.nan, np.float32)
    sky = np.full(len(xy), np.nan, np.float32)
    if not len(idx):
        return out, sky
    rows, cols = yi[idx, None, None] + _DY, xi[idx, None, None] + _DX
    s = img[rows, cols]
    pk = peak[rows, cols]
    ring = s[:, _RING]
    bg = np.median(ring, axis=1)
    noise = 1.4826 * np.median(np.abs(ring - bg[:, None]), axis=1) + 1e-6
    d = s - bg[:, None, None]
    core = np.clip(d, 0, None) * _CORE
    tot = core.sum(axis=(1, 2))
    cx = (core * _DX).sum(axis=(1, 2)) / np.maximum(tot, 1e-6)
    cy = (core * _DY).sum(axis=(1, 2)) / np.maximum(tot, 1e-6)
    # a bright star says where it is better than the sub's map does; a faint one's centre is noise: the map's place
    bright = (tot / (noise * math.sqrt(_CORE.sum())) > 15) & (np.hypot(cx, cy) < 2.0)
    cx = np.where(bright, cx, xy[idx, 0] - xi[idx])
    cy = np.where(bright, cy, xy[idx, 1] - yi[idx])
    r = np.hypot(_DX[None] - cx[:, None, None], _DY[None] - cy[:, None, None])
    for k, rad in enumerate(RADII):
        wt = np.clip(rad + 0.5 - r, 0, 1)                             # a soft edge: part of the pixels on it
        flux = (d * wt).sum(axis=(1, 2))
        good = (flux > 0) & ((pk * (wt > 0)).max(axis=(1, 2)) < SATURATED)
        out[k, idx[good]] = -2.5 * np.log10(flux[good])
    sky[idx] = bg
    return out, sky


def _calibrate(inst: np.ndarray, x: np.ndarray, y: np.ndarray, cat: dict, ref: np.ndarray):
    """Put one sub's instrumental magnitudes on Gaia's G: (inst − G) of the steady stars fitted as a quadratic
    surface over the frame plus a colour term. Returns (magnitudes, the scale at the frame's centre, the steady
    stars' scatter about the fit), or None with too few steady stars (cloud)."""
    base = np.column_stack([np.ones_like(x), x, y, x * x, x * y, y * y, np.clip(cat["colour"], *COLOUR) - 0.8])
    k = np.flatnonzero(ref & np.isfinite(inst))
    if len(k) < MIN_REF:
        return None
    dz, bk = inst[k] - cat["g"][k], base[k]
    keep = np.ones(len(k), bool)
    for _ in range(4):
        co, *_ = np.linalg.lstsq(bk[keep], dz[keep], rcond=None)
        res = dz - bk @ co
        sc = 1.4826 * float(np.median(np.abs(res[keep])))
        keep = np.abs(res) < 2.5 * max(sc, 0.01)
        if keep.sum() < MIN_REF:
            return None
    return (inst - base @ co).astype(np.float32), float(co[0]), sc


def _frame_pattern(mags: np.ndarray, x: np.ndarray, y: np.ndarray, ref: np.ndarray, shape: tuple) -> np.ndarray | None:
    """What stays of the frame after the fitted surface: there are no flats, the corners are darker than a
    quadratic says, and through the night the turning field carries each star across the frame. Every steady
    star's departures from its own night's level, gathered by where on the frame it was (cells of FLAT_CELL px,
    all subs together), are that pattern: a flat made of the stars. Returns it as a grid (magnitudes), or None
    with too few measurements."""
    import warnings

    import cv2

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        res = mags[:, ref] - np.nanmedian(mags[:, ref], axis=0)
    ok = np.isfinite(res) & (np.abs(res) < 0.5)
    if ok.sum() < FLAT_MIN:
        return None
    ny, nx = shape[0] // FLAT_CELL + 1, shape[1] // FLAT_CELL + 1
    cell = (y[:, ref][ok] // FLAT_CELL).astype(int) * nx + (x[:, ref][ok] // FLAT_CELL).astype(int)
    vals = res[ok]
    order = np.argsort(cell, kind="stable")
    cell, vals = cell[order], vals[order]
    edges = np.flatnonzero(np.diff(cell)) + 1
    grid = np.full(ny * nx, np.nan, np.float32)
    for c, v in zip(cell[np.r_[0, edges]], np.split(vals, edges)):
        if len(v) >= FLAT_MIN:
            grid[c] = np.median(v)
    grid = grid.reshape(ny, nx)
    if np.isfinite(grid).mean() < 0.5:
        return None
    filled = np.where(np.isfinite(grid), grid, 0).astype(np.float32)
    weight = np.isfinite(grid).astype(np.float32)
    for _ in range(max(ny, nx)):                                          # empty cells take their neighbours' value
        if weight.min() > 0:
            break
        f, wt = cv2.blur(filled * weight, (3, 3)), cv2.blur(weight, (3, 3))
        fill = (weight == 0) & (wt > 0)
        filled[fill], weight[fill] = f[fill] / wt[fill], 1
    return cv2.GaussianBlur(filled, (0, 0), 0.7)


def _pattern_at(grid: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """The pattern where the stars are (x, y: binned px, any shape): between the four cells around each."""
    import cv2

    return cv2.remap(grid, np.ascontiguousarray(x / FLAT_CELL - 0.5, np.float32),
                     np.ascontiguousarray(y / FLAT_CELL - 0.5, np.float32), cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_REPLICATE)


# --- one night --------------------------------------------------------------------------------

def night_path(target: str, night: date) -> Path:
    return LIGHTCURVES_DIR / f"{target}_{night.isoformat()}.npz"


def raw_path(target: str, night: date) -> Path:
    return LIGHTCURVES_DIR / f"{target}_{night.isoformat()}_raw.npz"


def _read_subs(target: str, night: date, sol: dict, stem: str, frames: list, cat: dict, log, progress) -> dict:
    """The slow part, kept on its own in <target>_<night>_raw.npz so that the scales can be worked out again
    without the subs: every star's light in every sub as the sub gives it, and where on the frame it was."""
    ra0, dec0 = sol["center"]["ra"], sol["center"]["dec"]
    match = np.column_stack([cat["xi"], cat["eta"], cat["g"]])[cat["g"] < MATCH_LIMIT]
    n = len(cat["g"])
    inst = np.full((len(RADII), len(frames), n), np.nan, np.float32)
    px = np.zeros((len(frames), n), np.float32)
    py = np.zeros((len(frames), n), np.float32)
    jd, exp, sky, names, used, shape = [], [], [], [], [], (0, 0)
    prior = None
    for i, f in enumerate(frames):
        if progress:
            progress(i, len(frames))
        try:
            img, peak = _load(f.path)
            m = ast.sky_map(img, match, tuple(float(v) for v in ast._tangent(f.ra, f.dec, ra0, dec0)), prior)
        except (ast.AsteroidError, OSError, ValueError) as e:
            log(f"lightcurves: {f.path.name}: {e}")
            continue
        prior, shape = m.prior, img.shape
        xy = m.pixel(cat["xi"], cat["eta"])
        inst[:, i], bg = _photometry(img, peak, xy)
        px[i], py[i] = xy[:, 0], xy[:, 1]
        used.append(i)
        jd.append(f.jd)
        exp.append(f.exp)
        sky.append(float(np.nanmedian(bg)))
        names.append(f.path.name)
    if not used:
        raise LightCurveError("None of the night's subs could be matched to the stars.")
    raw = {"v": VERSION, "image": stem, "inst": inst[:, used], "px": px[used], "py": py[used], "jd": np.array(jd),
           "exp": np.array(exp, np.float32), "sky": np.array(sky, np.float32), "subs": np.array(names),
           "shape": np.array(shape), "total": len(frames), "g": cat["g"].astype(np.float32)}
    LIGHTCURVES_DIR.mkdir(parents=True, exist_ok=True)
    tmp = raw_path(target, night).with_suffix(".part.npz")
    np.savez_compressed(tmp, **raw)
    tmp.replace(raw_path(target, night))
    return raw


def measure(target: str, night: date, sol: dict, stem: str, frames: list, log=print, progress=None,
            reread: bool = False) -> Path:
    """Every star of the catalogue in every sub of one night, on Gaia's scale; kept in cache/lightcurves/."""
    cat = catalogue(sol, stem, night.year + (night.timetuple().tm_yday - 0.5) / 365.25)
    ref = steady(cat["g"], cat["crowd"])
    if ref.sum() < MIN_REF:
        raise LightCurveError("Too few steady stars in this field to put the subs on one scale.")
    raw = None
    if raw_path(target, night).exists() and not reread:
        with np.load(raw_path(target, night), allow_pickle=False) as z:
            if int(z["v"]) == VERSION and str(z["image"]) == stem and len(z["g"]) == len(cat["g"]):
                raw = {k: z[k] for k in z.files}
    if raw is None:
        raw = _read_subs(target, night, sol, stem, frames, cat, log, progress)
    inst, px, py, shape = raw["inst"], raw["px"], raw["py"], tuple(int(v) for v in raw["shape"])
    jd, exp, sky, names = raw["jd"], raw["exp"], raw["sky"], raw["subs"]
    cx, cy = px / 1000 - shape[1] / 2000, py / 1000 - shape[0] / 2000

    def scale(pattern):
        """Every sub on Gaia's scale (less the frame's pattern, once known); a sub with too few steady stars: NaN."""
        mags = np.full(inst.shape, np.nan, np.float32)
        zp, fit = np.full(len(jd), np.nan, np.float32), np.full(len(jd), np.nan, np.float32)
        off = _pattern_at(pattern, px, py) if pattern is not None else np.zeros_like(px)
        for i in range(len(jd)):
            done = [_calibrate(inst[k, i] - off[i], cx[i], cy[i], cat, ref) for k in range(len(RADII))]
            if any(d is None for d in done):
                continue
            for k, d in enumerate(done):
                mags[k, i] = d[0]
            zp[i], fit[i] = done[1][1], done[1][2]
        return mags, zp, fit

    mags, zp, fit = scale(None)
    pattern = None
    for _ in range(2):                                    # the frame's pattern, then the scales again without it
        more = _frame_pattern(mags[1], px, py, ref, shape)
        if more is None:
            break
        pattern = more if pattern is None else pattern + more
        mags, zp, fit = scale(pattern)
    good = np.isfinite(zp)
    for name in names[~good]:
        log(f"lightcurves: {name}: too few steady stars (cloud?)")
    # a sub much dimmer than the clear ones of the half hour around it: cloud passing, its stars aren't to be trusted
    with np.errstate(invalid="ignore"):
        clear = np.array([np.nanpercentile(zp[np.abs(jd - t) < 0.25 / 24], 20) for t in jd])
        good &= ~(zp - clear > CLOUD_MAG) & ~(np.abs(zp - np.nanpercentile(zp, 10)) > CLOUD_NIGHT) &             ~(fit > CLOUD_FIT * np.nanmedian(fit))
    if good.sum() < MIN_IN_BIN * MIN_BINS:
        raise LightCurveError(f"Only {int(good.sum())} of the night's {int(raw['total'])} subs could be measured.")
    mags, zp, fit, jd, exp, sky, names = mags[:, good], zp[good], fit[good], jd[good], exp[good], sky[good], names[good]
    # a bright star in the wide circle (all its light, whatever the seeing), a faint one in the small (less sky);
    # by Gaia's G and not by the night, so that a star is read the same way every night
    wide = cat["g"] < WIDE_G
    mag = np.where(wide[None, :], mags[1], mags[0])
    LIGHTCURVES_DIR.mkdir(parents=True, exist_ok=True)
    path = night_path(target, night)
    tmp = path.with_suffix(".part.npz")
    np.savez_compressed(tmp, v=VERSION, image=stem, jd=jd, exp=exp, zp=zp, fit=fit, sky=sky, subs=names, mag=mag,
                        wide=wide, ra=cat["ra"], dec=cat["dec"], g=cat["g"].astype(np.float32),
                        colour=cat["colour"].astype(np.float32), crowd=cat["crowd"].astype(np.float32),
                        gvar=cat["gvar"], total=int(raw["total"]),
                        pattern=pattern if pattern is not None else np.zeros((1, 1), np.float32))
    tmp.replace(path)
    return path


# --- what is known: the AAVSO's index ---------------------------------------------------------

def vsx(sol: dict, stem: str, refresh: bool = False) -> list[dict]:
    """The variables the AAVSO's index lists in a solved image's field: name, type, ra, dec, max (magnitude at its
    brightest), amp (how far it fades, in magnitudes, where the index says) and period (days). Asked once."""
    path = LIGHTCURVES_DIR / f"vsx_{stem}.json"
    if path.exists() and not refresh:
        kept = json.loads(path.read_text(encoding="utf-8"))
        if kept.get("v") == VERSION and kept.get("center") == sol["center"]:
            return kept["stars"]
    c = sol["center"]
    radius = math.hypot(*sol["fov_arcmin"]) / 120 * 1.02
    q = urllib.parse.urlencode({"-source": "B/vsx/vsx", "-c": f"{c['ra']:.5f} {c['dec']:+.5f}", "-c.rd": f"{radius:.4f}",
                                "-out": "Name,Type,max,f_min,min,Period,RAJ2000,DEJ2000", "-out.max": 20000,
                                "-oc.form": "dec"})
    import time

    text, err = None, None
    for attempt in range(3):                      # a busy server answers with an error page: ask again, both hosts
        for host in VIZIER:
            try:
                req = urllib.request.Request(f"{host}/viz-bin/asu-tsv?{q}", headers={"User-Agent": "photonlog"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    got = r.read().decode("utf-8", "replace")
            except OSError as e:
                err = e
                continue
            if "#Column\tName" in got and "STDB_ERR" not in got:      # the table's own header: a real answer
                text = got
                break
            err = "the server is busy"
        if text is not None:
            break
        time.sleep(3 * (attempt + 1))
    if text is None:
        raise LightCurveError(f"Couldn't ask VizieR for the known variable stars ({err}).")
    out, cols, seen_rule = [], None, False
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        cells = [v.strip() for v in line.split("\t")]
        if cols is None:
            cols = cells
        elif not seen_rule:
            seen_rule = line.startswith("---")
        elif len(cells) == len(cols):
            r = dict(zip(cols, cells))
            num = lambda v: float(v) if v not in ("", None) else None       # noqa: E731
            try:
                mx, mn, per = num(r.get("max")), num(r.get("min")), num(r.get("Period"))
                star = {"name": " ".join(r["Name"].split()), "type": r.get("Type") or None,
                        "ra": float(r["RAJ2000"]), "dec": float(r["DEJ2000"]), "max": mx, "period": per}
            except (ValueError, KeyError):
                continue
            # "min" is the faintest magnitude, or (flagged "(", or smaller than max) how far the star fades
            if mn is not None and mx is not None:
                star["amp"] = round(mn, 3) if "(" in (r.get("f_min") or "") or mn < mx else round(mn - mx, 3)
            else:
                star["amp"] = None
            out.append(star)
    LIGHTCURVES_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps({"v": VERSION, "center": sol["center"], "asked": datetime.now().isoformat(timespec="seconds"),
                               "stars": out}), encoding="utf-8")
    tmp.replace(path)
    return out


def _match_known(ra: np.ndarray, dec: np.ndarray, known: list[dict], tol_arcsec: float = 5.0) -> dict[int, dict]:
    """star index -> the index's variable at its place."""
    out: dict[int, dict] = {}
    cosd = np.cos(np.radians(dec))
    for k in known:
        d = np.hypot((ra - k["ra"]) * cosd, dec - k["dec"]) * 3600
        i = int(np.argmin(d))
        if d[i] < tol_arcsec and (i not in out or (k.get("period") and not out[i].get("period"))):
            out[i] = k
    return out


# --- reading the curves -----------------------------------------------------------------------

def _binned(jd: np.ndarray, mag: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A night's curves in bins of BIN_S: (bin times, values [bins x stars], subs in each value). A value is the
    median of the bin's subs, NaN when the star has fewer than MIN_IN_BIN there."""
    import warnings

    b = np.floor((jd - jd[0]) * 86400 / BIN_S).astype(int)
    ts, vals, cnt = [], [], []
    for k in np.unique(b):
        rows = np.flatnonzero(b == k)
        if len(rows) < MIN_IN_BIN:
            continue
        n = np.isfinite(mag[rows]).sum(axis=0)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            v = np.nanmedian(mag[rows], axis=0)
        vals.append(np.where(n >= MIN_IN_BIN, v, np.nan))
        cnt.append(n)
        ts.append(float(jd[rows].mean()))
    if not ts:
        return np.zeros(0), np.zeros((0, mag.shape[1])), np.zeros((0, mag.shape[1]), int)
    return np.array(ts), np.array(vals), np.array(cnt)


def _peers(g: np.ndarray, val: np.ndarray, ok: np.ndarray, half: int = 40) -> np.ndarray:
    """What `val` is for a typical star of each star's brightness: a running median over the ok stars, by G."""
    idx = np.flatnonzero(ok & np.isfinite(val))
    if len(idx) < 20:
        return np.full(len(g), np.nan)
    order = idx[np.argsort(g[idx])]
    gs, vs = g[order], val[order]
    med = np.array([np.median(vs[max(0, i - half):i + half + 1]) for i in range(len(vs))])
    return np.interp(g, gs, med)


def _local(mag: np.ndarray, d) -> np.ndarray:
    """A night's curves less what each star's nearest steady stars did together (a patch of thin cloud, a corner
    of the frame the fitted surface doesn't follow): the median of their own departures, sub by sub."""
    import warnings

    g, crowd = d["g"].astype(float), d["crowd"]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        res = mag - np.nanmedian(mag, axis=0)
    ref = np.flatnonzero(steady(g, crowd) & (np.isfinite(mag).mean(axis=0) > 0.8))
    if len(ref) <= NEIGHBOURS + 1:
        return mag
    x = (d["ra"] - d["ra"].mean()) * math.cos(math.radians(float(d["dec"].mean())))
    y = d["dec"] - d["dec"].mean()
    out = mag.copy()
    for a in range(0, len(g), 200):
        k = np.arange(a, min(a + 200, len(g)))
        dist = np.hypot(x[k, None] - x[None, ref], y[k, None] - y[None, ref])
        dist[dist < 1e-9] = np.inf                                       # not itself
        nb = ref[np.argpartition(dist, NEIGHBOURS, axis=1)[:, :NEIGHBOURS]]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            out[:, k] -= np.nan_to_num(np.nanmedian(res[:, nb], axis=2))
    return out


def _coarse(t: np.ndarray, b: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray]:
    """Bins k times longer: the mean of k bins in a row (of those the star has, at least half)."""
    import warnings

    if k == 1 or not len(t):
        return t, b
    n = len(t) // k
    if n == 0:
        return np.zeros(0), np.zeros((0, b.shape[1]))
    bb = b[:n * k].reshape(n, k, -1)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        v = np.where(np.isfinite(bb).sum(axis=1) * 2 >= k, np.nanmean(bb, axis=1), np.nan)
    return t[:n * k].reshape(n, k).mean(axis=1), v


def _scatter(b: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per star: points it has, the rms about its median, and von Neumann's ratio (successive differences against
    the scatter: 2 for noise, towards 0 for a smooth curve)."""
    import warnings

    n = b.shape[1]
    if len(b) < 2:
        return np.zeros(n, int), np.full(n, np.nan), np.full(n, np.nan)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        rms = np.sqrt(np.nanmean((b - np.nanmedian(b, axis=0)) ** 2, axis=0))
    both = np.isfinite(b[1:]) & np.isfinite(b[:-1])
    diff2 = np.where(both, (b[1:] - b[:-1]) ** 2, 0).sum(axis=0) / np.maximum(both.sum(axis=0), 1)
    return np.isfinite(b).sum(axis=0), rms, diff2 / np.maximum(rms ** 2, 1e-12)


def _night_stats(d) -> dict:
    """One night's file read: the binned curves and, per star, how its curve compares with its peers' in bins of
    each of SCALES; index and eta are those of the scale where the star stands out most."""
    import warnings

    jd, g = d["jd"], d["g"].astype(float)
    mag = _local(d["mag"], d)
    clean = d["crowd"] < CROWD_MAX
    t, b, _ = _binned(jd, mag)
    nb, rms, eta = _scatter(b)
    enough = nb >= MIN_BINS
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        mean = np.nanmedian(b, axis=0) if len(b) else np.full(len(g), np.nan)
        lo, hi = (np.nanpercentile(b, 5, axis=0), np.nanpercentile(b, 95, axis=0)) if len(b) else (mean, mean)
    # peers by how bright the camera sees the star, not by Gaia's G: behind the IR-cut filter a very red star is one
    # or two magnitudes fainter than its G, and as rough as the stars that faint
    seen = np.where(np.isfinite(mean), mean, g)
    peer = _peers(seen, rms, clean & enough)
    index, scale, smooth = rms / peer, np.ones(len(g), int), eta.copy()
    for k in SCALES[1:]:
        _, bk = _coarse(t, b, k)
        nk, rk, ek = _scatter(bk)
        okk = enough & (nk >= MIN_COARSE)
        ik = np.where(okk, rk / _peers(seen, rk, clean & okk), 0)
        better = np.nan_to_num(ik) > np.nan_to_num(index)
        # smooth in the five-minute bins is smooth; a handful of long bins can only add to that, not take it away
        index, scale = np.where(better, ik, index), np.where(better, k, scale)
        smooth = np.where(better, np.fmin(ek, smooth), smooth)
    # the stars around each one: how many of the nearest are restless too
    x = (d["ra"] - d["ra"].mean()) * math.cos(math.radians(float(d["dec"].mean())))
    y = d["dec"] - d["dec"].mean()
    pool = np.flatnonzero(clean & enough)
    around = np.zeros(len(g), int)
    hot = np.flatnonzero(np.nan_to_num(index) >= AROUND_INDEX)
    if len(pool) > AROUND + 1 and len(hot):
        dist = np.hypot(x[hot, None] - x[None, pool], y[hot, None] - y[None, pool])
        dist[dist < 1e-9] = np.inf
        near = pool[np.argpartition(dist, AROUND, axis=1)[:, :AROUND]]
        around[hot] = (np.nan_to_num(index)[near] >= AROUND_INDEX).sum(axis=1)
    cover = nb / max(len(t), 1)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        sub = 1.4826 * np.nanmedian(np.abs(mag - np.nanmedian(mag, axis=0)), axis=0)
    has = np.isfinite(mag)
    first, last = has.argmax(axis=0), len(mag) - 1 - has[::-1].argmax(axis=0)
    solid = has.sum(axis=0) / np.maximum(last - first + 1, 1)
    return {"sub": sub, "solid": solid, "t": t, "b": b, "nb": nb, "mean": np.where(enough, mean, np.nan), "rms": rms, "eta": eta, "amp": hi - lo,
            "peer": peer, "index": index, "scale": scale, "smooth": smooth, "enough": enough, "clean": clean,
            "around": around, "cover": cover}


def period_of(t: np.ndarray, m: np.ndarray, min_cycles: float = 1.5) -> dict | None:
    """The period that fits a curve best (a sine with its own mean, least squares: Lomb-Scargle), when the curve
    holds at least min_cycles of it and the sine explains most of it. t in days."""
    ok = np.isfinite(t) & np.isfinite(m)
    t, m = t[ok], m[ok]
    if len(t) < 12:
        return None
    span = float(t.max() - t.min())
    step = float(np.median(np.diff(np.sort(t)))) or BIN_S / 86400
    f = np.arange(min_cycles / span, 0.5 / step, 0.1 / span)
    if len(f) < 3:
        return None
    y = m - m.mean()
    best, best_p = None, 0.0
    for chunk in np.array_split(f, max(1, len(f) // 2000)):
        ph = 2 * np.pi * chunk[:, None] * (t[None, :] - t.min())
        c, s = np.cos(ph), np.sin(ph)
        cc, ss, cs = (c * c).sum(1) - c.sum(1) ** 2 / len(t), (s * s).sum(1) - s.sum(1) ** 2 / len(t), \
            (c * s).sum(1) - c.sum(1) * s.sum(1) / len(t)
        yc, ys = c @ y, s @ y
        det = np.maximum(cc * ss - cs ** 2, 1e-12)
        p = (ss * yc ** 2 + cc * ys ** 2 - 2 * cs * yc * ys) / det / max(float(y @ y), 1e-12)
        i = int(np.argmax(p))
        if p[i] > best_p:
            best_p, best = float(p[i]), float(chunk[i])
    if best is None or best_p < 0.6:
        return None
    return {"days": round(1 / best, 5), "power": round(best_p, 2), "cycles": round(span * best, 1)}


def analyse(target: str, nights: list[date], sol: dict, stem: str, log=print) -> dict:
    """The stars that varied in the measured nights and the known variables within reach, with their binned
    curves; kept in cache/lightcurves/<target>.json."""
    data, stats = {}, {}
    for n in nights:
        p = night_path(target, n)
        if p.exists():
            with np.load(p, allow_pickle=False) as z:
                if int(z["v"]) == VERSION:
                    data[n] = {k: z[k] for k in z.files}
                    stats[n] = _night_stats(data[n])
    if not data:
        raise LightCurveError("No night of this target has been measured yet.")
    first = next(iter(data.values()))
    ra, dec, g, col, crowd = (first[k].astype(float) for k in ("ra", "dec", "g", "colour", "crowd"))
    gvar = first["gvar"].astype(bool) if "gvar" in first else np.zeros(len(g), bool)
    same = [n for n in data if len(data[n]["g"]) == len(g)]            # nights measured on another image's stars: left
    try:
        known = vsx(sol, stem)
        known_err = None
    except LightCurveError as e:
        known, known_err = [], str(e)
        log(f"lightcurves: {e}")
    at = _match_known(ra, dec, known)

    # between nights: each star's level on the nights that saw it for long enough, less each night's own offset,
    # in units of what its peers' nights differ by; not where the stars around it differ too (the place, not the star)
    night_sig = np.zeros(len(g))
    night_amp = np.zeros(len(g))
    night_ok = np.zeros(len(g), bool)
    if len(same) > 1:
        import warnings

        levels = np.array([np.where((stats[n]["cover"] >= COVER_KNOWN) & (stats[n]["sub"] <= NIGHT_SUB),
                                    stats[n]["mean"], np.nan) for n in same])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            off = levels - np.nanmedian(levels, axis=0)
            for k in range(len(same)):                                  # a night's own offset (its scale, its air)
                okk = steady(g, crowd) & np.isfinite(off[k])
                off[k] -= np.nanmedian(off[k][okk]) if okk.any() else 0
            two = np.isfinite(off).sum(axis=0) >= 2
            spread = np.where(two, np.nanmax(np.where(two, off, 0), axis=0) - np.nanmin(np.where(two, off, 0), axis=0), 0)
            near_g = np.where(two, np.nanmin(np.where(two, np.abs(levels - g), 0), axis=0), np.nan)   # nearest Gaia's G
        peer = _peers(g, spread, (crowd < CROWD_MAX) & two)
        night_sig = np.nan_to_num(np.where(two, spread / peer, 0))
        night_amp = spread
        x = (ra - ra.mean()) * math.cos(math.radians(float(dec.mean())))
        y = dec - dec.mean()
        pool = np.flatnonzero((crowd < CROWD_MAX) & two)
        hot = np.flatnonzero((night_sig >= NIGHT_SIGMA) & (spread >= NIGHT_MIN) & (crowd < CROWD_MAX))
        if len(pool) > AROUND + 1 and len(hot):
            dist = np.hypot(x[hot, None] - x[None, pool], y[hot, None] - y[None, pool])
            dist[dist < 1e-9] = np.inf
            near = pool[np.argpartition(dist, AROUND, axis=1)[:, :AROUND]]
            calm = (night_sig[near] >= NIGHT_AROUND).sum(axis=1) <= AROUND_MAX
            night_ok[hot[calm]] = True
        unlisted_far = np.nan_to_num(near_g, nan=9) > LEVEL_MAX         # never near Gaia's G: not that star alone
    else:
        unlisted_far = np.zeros(len(g), bool)

    stars = []
    for i in range(len(g)):
        k = at.get(i)
        listed_amp = (k or {}).get("amp")
        per_night, flagged = {}, False
        for n in same:
            s = stats[n]
            if not s["enough"][i]:
                continue
            # the same evidence for any star: it stands out among its peers, smoothly, and the stars around it don't
            moves = bool(s["smooth"][i] <= ETA_MAX and s["around"][i] <= AROUND_MAX and crowd[i] < CROWD_MAX)
            if k or gvar[i]:    # listed: where to look is known, so less is asked; but not far more than the index says
                varies = moves and s["index"][i] >= SEEN_INDEX and s["cover"][i] >= COVER_KNOWN and                     (not listed_amp or s["amp"][i] <= AMP_KNOWN * listed_amp + 0.05)
            else:
                varies = moves and s["index"][i] >= INDEX_MIN and s["cover"][i] >= COVER_MIN and                     abs(s["mean"][i] - g[i]) <= LEVEL_MAX and s["sub"][i] <= NIGHT_SUB and s["solid"][i] >= SOLID_MIN
            flagged |= bool(varies)
            per_night[n] = (s, bool(varies))
        between = bool(night_ok[i] and (k or gvar[i] or (not unlisted_far[i] and night_sig[i] >= NIGHT_UNLISTED))
                       and (not listed_amp or night_amp[i] <= AMP_KNOWN * listed_amp + 0.05))
        if not per_night or not (flagged or between or k or gvar[i]):
            continue
        entry = {"ra": round(float(ra[i]), 6), "dec": round(float(dec[i]), 6), "g": round(float(g[i]), 2),
                 "colour": round(float(col[i]), 2), "crowded": bool(crowd[i] >= CROWD_MAX),
                 "varies": bool(flagged or between), "between_nights": between,
                 "night_sigma": round(float(night_sig[i]), 1), "night_amp": round(float(night_amp[i]), 3),
                 "known": k, "gaia_variable": bool(gvar[i]), "nights": {}}
        ts, ms = [], []
        for n, (s, varies) in per_night.items():
            col_b = s["b"][:, i]
            okb = np.isfinite(col_b)
            entry["nights"][n.isoformat()] = {
                "t": [round(float(v), 5) for v in s["t"][okb]], "mag": [round(float(v), 3) for v in col_b[okb]],
                "index": round(float(s["index"][i]), 1), "eta": round(float(s["smooth"][i]), 2),
                "amp": round(float(s["amp"][i]), 3), "peer": round(float(s["peer"][i]), 4),
                "scale_min": int(s["scale"][i] * BIN_S / 60), "cover": round(float(s["cover"][i]), 2),
                "around": int(s["around"][i]), "level": round(float(s["mean"][i]), 3), "varies": varies}
            ts.append(s["t"][okb])
            ms.append(col_b[okb])
        best = max(entry["nights"].values(), key=lambda v: (v["varies"], v["index"]))
        entry["index"], entry["amp"] = best["index"], max(best["amp"], entry["night_amp"] if between else 0)
        if flagged:
            found = [p for p in (period_of(a, b) for a, b in zip(ts, ms)) if p]
            entry["period"] = max(found, key=lambda p: p["power"]) if found else None
        if k or gvar[i]:                                                # did these subs see the listed one move?
            entry["seen"] = "yes" if entry["varies"] else "no"
        stars.append(entry)
    stars.sort(key=lambda e: (not e["varies"], -max(e["index"], e["night_sigma"] * INDEX_MIN / NIGHT_SIGMA)))
    out = {"v": VERSION, "target": target, "image": stem, "credit": CREDIT, "known_error": known_err,
           "made": datetime.now().isoformat(timespec="seconds"), "bin_s": BIN_S,
           "nights": [{"night": n.isoformat(), "subs": int(len(data[n]["jd"])), "of": int(data[n]["total"]),
                       "bins": int(len(stats[n]["t"])), "stars": int(stats[n]["enough"].sum()),
                       "scale_drift": round(float(np.ptp(data[n]["zp"])), 2),
                       "measured_on": str(data[n]["image"])} for n in data],
           "measured": int(len(g)), "known_in_field": len(known), "stars": stars}
    LIGHTCURVES_DIR.mkdir(parents=True, exist_ok=True)
    path = LIGHTCURVES_DIR / f"{target}.json"
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(out), encoding="utf-8")
    tmp.replace(path)
    return out


# --- all of it for a target -------------------------------------------------------------------

def nights_with_subs(target: str) -> list[date]:
    """The nights of a target that still have subs on disk."""
    from .build import _resolve, load_config
    from .scan import scan_raw
    from .stacks import night_of

    cfg = load_config()
    raw_dir, cutoff = _resolve(cfg["raw_dir"]), int(cfg["night_cutoff_hour"])
    t = (scan_raw(raw_dir) if raw_dir.is_dir() else {}).get(target)
    if t is None:
        return []
    return sorted({night_of(it.ts, cutoff) for (kind, _), it in t.items.items() if kind == "sub" and "fit" in it.files})


def run(target: str, nights: list[date] | None = None, image_stem: str | None = None, refresh: bool = False,
        log=print, progress=None) -> dict:
    """Measure the nights of a target not measured yet (all with subs, or those named), then read the curves."""
    from .build import _resolve, load_config

    cfg = load_config()
    raw_dir, cutoff = _resolve(cfg["raw_dir"]), int(cfg["night_cutoff_hour"])
    try:
        sol, stem = ast.solve_for(target, image_stem)
    except ast.AsteroidError as e:
        raise LightCurveError(str(e)) from e
    every = nights_with_subs(target)
    todo = [n for n in (nights or every) if n in every]
    if not todo:
        raise LightCurveError(f"No subs of {target} on disk for that.")
    for n in todo:
        p = night_path(target, n)
        if p.exists() and not refresh:
            with np.load(p, allow_pickle=False) as z:
                if int(z["v"]) == VERSION and str(z["image"]) == stem:
                    continue
        frames = ast.night_frames(target, n, raw_dir, cutoff)
        log(f"lightcurves: {target} {n}: {len(frames)} subs")
        try:
            measure(target, n, sol, stem, frames, log=log,
                    progress=(lambda i, m, n=n: progress(n, i, m)) if progress else None)
        except LightCurveError as e:
            log(f"lightcurves: {target} {n}: {e}")
    return analyse(target, every, sol, stem, log=log)


def kept(target: str) -> dict | None:
    """What the last run found for a target, or None."""
    path = LIGHTCURVES_DIR / f"{target}.json"
    if not path.exists():
        return None
    out = json.loads(path.read_text(encoding="utf-8"))
    return out if out.get("v") == VERSION else None


# --- for the page: the Variables tab of Explore -----------------------------------------------

def _page_nights(target: str) -> list[date]:
    """The nights of a target whose subs the scan found on disk (from data.json: no folder is read)."""
    from .crops import _data

    out = set()
    for s in _data().get("sessions") or []:
        if s["target"] == target and sum(e.get("subs") or 0 for e in s.get("exposures") or []) > 0:
            out.add(date.fromisoformat(s["date"]))
    return sorted(out)


def _measured(target: str, night: date) -> bool:
    p = night_path(target, night)
    if not p.exists():
        return False
    with np.load(p, allow_pickle=False) as z:
        return int(z["v"]) == VERSION


def of_image(frame: str) -> dict:
    """For Explore's Variables tab: the target's nights, measured or not yet, and the stars its subs saw change,
    placed on this image (whichever image of the target they were measured with)."""
    from . import crops, platesolve

    sol = platesolve.load(crops._frame_path(frame))
    if sol is None:
        raise LightCurveError("Plate-solve this image first.")
    t, _, _ = ast.image_nights(frame)
    key = t["key"]
    nights = _page_nights(key)
    found = kept(key)
    read = set((n["night"] for n in found["nights"])) if found else set()
    rows = [{"night": n.isoformat(), "done": _measured(key, n) and n.isoformat() in read,
             "error": _errors.get((key, n.isoformat()))} for n in nights]
    stars, known_seen = [], 0
    if found:
        for s in found["stars"]:
            if not s["varies"]:
                continue
            x, y = platesolve.sky_to_image(sol, [s["ra"]], [s["dec"]])
            x, y = float(x[0]), float(y[0])
            if not (0 <= x < sol["width"] and 0 <= y < sol["height"]):
                continue
            k = s.get("known") or {}
            known_seen += bool(k or s.get("gaia_variable"))
            stars.append({"name": k.get("name"), "type": k.get("type"), "period": k.get("period"),
                          "amp_listed": k.get("amp"), "max": k.get("max"), "gaia": bool(s.get("gaia_variable")),
                          "g": s["g"], "colour": s["colour"], "amp": s["amp"], "index": s["index"],
                          "between": s["between_nights"], "x": round(x, 1), "y": round(y, 1),
                          "ra": s["ra"], "dec": s["dec"],
                          "nights": [{"night": n, "t": v["t"], "mag": v["mag"], "peer": v["peer"]}
                                     for n, v in sorted(s["nights"].items())]})
    job = status()
    return {"target": key, "nights": rows, "stars": stars, "known_seen": known_seen,
            "known_in_field": found["known_in_field"] if found else None,
            "known_error": found.get("known_error") if found else None,
            "measured": found["measured"] if found else None, "read": [n for n in (found or {}).get("nights", [])],
            "bin_min": int(BIN_S / 60), "credit": CREDIT,
            "job": job if job.get("target") == key else {"running": False, "busy": job.get("running", False)}}


_lock = threading.Lock()
_job: dict = {"running": False}
_errors: dict[tuple[str, str], str] = {}       # (target, night) -> why it couldn't be measured


def status() -> dict:
    with _lock:
        return dict(_job)


def start(frame: str) -> dict:
    """Measure the target's nights not measured yet and read the curves again, in a thread of its own."""
    t, _, _ = ast.image_nights(frame)
    key = t["key"]
    found = kept(key)
    read = set((n["night"] for n in found["nights"])) if found else set()
    nights = _page_nights(key)
    todo = [n for n in nights if not (_measured(key, n) and n.isoformat() in read)]
    with _lock:
        if _job.get("running"):
            if _job.get("target") == key:
                return dict(_job)
            raise LightCurveError("Already measuring another target's subs: try again when it ends.")
        _job.clear()
        _job.update(running=bool(todo), target=key, nights=[n.isoformat() for n in todo], index=0, done=0, total=0,
                    reading=False)
    if todo:
        threading.Thread(target=_run_job, args=(key, todo), name="lightcurves", daemon=True).start()
    return status()


def _run_job(target: str, todo: list[date]) -> None:
    import traceback

    def progress(night: date, done: int, total: int) -> None:
        with _lock:
            _job.update(index=todo.index(night) if night in todo else 0, night=night.isoformat(), done=done,
                        total=total)

    def log(msg: str) -> None:
        for n in todo:                                                    # a night that couldn't be measured
            tag = f"lightcurves: {target} {n}: "
            if msg.startswith(tag) and not msg[len(tag):].rstrip().endswith(" subs"):
                _errors[(target, n.isoformat())] = msg[len(tag):]

    try:
        for n in todo:
            _errors.pop((target, n.isoformat()), None)
        for i, n in enumerate(todo):
            if not _measured(target, n):
                with _lock:
                    _job.update(index=i, night=n.isoformat(), done=0, total=0)
                _measure_one(target, n, log, progress)
        with _lock:
            _job.update(reading=True)
        run(target, log=log)
    except (LightCurveError, ast.AsteroidError, OSError, ValueError) as e:
        _errors[(target, todo[0].isoformat())] = str(e)
    except Exception as e:  # noqa: BLE001 - said on the page instead of lost in a thread
        traceback.print_exc()
        _errors[(target, todo[0].isoformat())] = f"{type(e).__name__}: {e}"
    finally:
        with _lock:
            _job["running"] = False


def _measure_one(target: str, night: date, log, progress) -> None:
    """One night's subs measured (the slow part), without reading the curves after it."""
    from .build import _resolve, load_config

    cfg = load_config()
    raw_dir, cutoff = _resolve(cfg["raw_dir"]), int(cfg["night_cutoff_hour"])
    sol, stem = ast.solve_for(target)
    frames = ast.night_frames(target, night, raw_dir, cutoff)
    try:
        measure(target, night, sol, stem, frames, log=log, progress=lambda i, m: progress(night, i, m))
    except LightCurveError as e:
        _errors[(target, night.isoformat())] = str(e)


def main(argv: list[str] | None = None) -> int:
    from .scan import norm

    args = list(sys.argv[1:] if argv is None else argv)
    refresh = "--refresh" in args
    args = [a for a in args if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    target = norm(args[0])
    nights = [date.fromisoformat(a) for a in args[1:]] or None
    quiet = lambda *a, **k: None                                         # noqa: E731
    try:
        out = run(target, nights, refresh=refresh, log=lambda m: print(m, flush=True) if "subs" in m else quiet())
    except LightCurveError as e:
        print(e)
        return 1
    for n in out["nights"]:
        print(f"{n['night']}: {n['subs']} of {n['of']} subs, {n['bins']} points, {n['stars']} stars, "
              f"scale drifted {n['scale_drift']} mag")
    print(f"{out['known_in_field']} known variables in the field" + (f" ({out['known_error']})" if out["known_error"] else ""))
    for s in out["stars"]:
        k = s["known"]
        what = f"{k['name']} ({k['type']}" + (f", {k['period']:.4g} d" if k.get("period") else "") + ")" if k else "not listed"
        tag = "VARIES" if s["varies"] else f"known, seen: {s.get('seen')}"
        per = f", period {s['period']['days']} d" if s.get("period") else ""
        print(f"  G {s['g']:5.2f}  x{s['index']:4.1f}  amp {s['amp']:.3f}  nights x{s['night_sigma']:4.1f}  {tag:18s} {what}{per}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

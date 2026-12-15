"""Signal to noise: how far an image's faint light stands above its noise, and what more hours would buy.

The measure (the stacking video's, video/stack.py, and the target page's): the faint light is the pixels of a
reference image between 3 and about 30 times its sky's noise (the nebula, the galaxy's arms; not the stars). The
signal is their median, the noise the spread of the darkest 40 % of the reference's sky (where there is no star or
nebula to count as noise), both after each image's own smooth sky is taken off (sky_off). Every image is measured on
the reference's pixels: measured on its own, each stack would read about the same, as the band moves with its noise.

A target's signal to noise (the target page: nebulae and galaxies, not mosaics, with the subs of every night of the
stack behind the ★ picture still on disk: a Seestar's _sub folder, a Dwarf's telephoto runs; a Dwarf target with no
stack of yours is set on the scope's own stack of one run, onboard_stack), worked out from the raw subs, never from a
stack someone else made:
  - every sub of every night is set on the final's pixels (the final binned to the Bayer cell's size; its stars are
    the catalogue each sub is matched to, its rotation carried from one sub to the next through the night) and the
    subs of each night averaged plainly, nearest pixel, so a night's noise is what it is;
  - the noise of each night is measured on its own mean (it follows the sky's brightness as photon noise should);
  - the signal of each night is NOT measured on its own mean: what is left of the faint light once the sky is taken
    off moves with the Moon's and the town's gradients from night to night. The faint light is measured once, on all
    the nights together, and each night's share of it follows its stars: how bright the same stars come out in its
    subs (its transparency and its exposures: the final's own stars in a fixed aperture, the sky round each taken
    off, so how sharp the stars are doesn't count). Dew on the window or haze shows here: on M 33's Sep 11 night
    the stars lost 60 % of their light after midnight while the sky stayed as dark;
  - the check: for sky-limited subs S/N² per hour goes as transparency² / sky, and the nights follow it;
  - each night's sky: the middle of its subs above the camera's BIAS, per second.
From the nights: the S/N each gives per hour (alone and per site), how S/N grows within a night (measured at a
sixteenth, a quarter and all of its subs: t^p, p = 0.5 for pure photon noise) and how the nights add up together.

The forecast for T + Δ hours: today's noise × (T / (T + Δ))^p, a band from the ideal p = 0.5 to the p your subs
grew by (about 0.4 with the Seestar: some noise doesn't average away without dithering). Per site, the hours at
that site's rate: noise × (S² / (S² + r Δ))^p, S today's S/N, r the site's S/N² per hour.

Kept in cache/snr/<target>.json, measured again when the subs or the final change. Measuring reads every sub (a few
minutes a target), so the page asks for it with a button and follows it while it runs.
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from ..core.paths import CACHE_DIR

SNR_DIR = CACHE_DIR / "snr"
VERSION = 2
KINDS = ("Galaxy", "Emission Nebula", "Reflection Nebula", "Planetary Nebula", "Dark Nebula", "Supernova Remnant")
MEASURE_BIN = 2             # the cell grid binned once more before measuring (9.2"/px on the S50 Pro)
TURN = (0, 8, -8, 16, -16, 24, -24)     # degrees tried round the last rotation that matched (as the stacking video)
CHECKPOINTS = (16, 4)       # a night's mean also kept at 1/16 and 1/4 of its subs, for how S/N grows
COVER = 0.8                 # a pixel counts where at least this share of a night's subs reach it, every night
P_RANGE = (0.25, 0.5)       # the growth exponent kept within this
APERTURE = (4.0, 7.0, 11.0)  # star photometry, Bayer-cell pixels (4.6"): the aperture, and the sky ring round it
PHOT_STARS = (10, 160)      # the final's stars measured for transparency: its 10 brightest left out (saturated)
SATURATED = 0.85 * 65535    # a sub's star with a pixel above this is left out of its transparency
PROCESSED_RE = re.compile(r"_AW\d|_v\d+\b|preastrowizard|_pcc|stre?t?ched|starless|starsonly", re.I)


# --- the measure ---------------------------------------------------------------------------------------------------

def sky_off(m: np.ndarray) -> np.ndarray:
    """An image with its sky taken off, colour by colour (a smooth background from a 24× smaller median)."""
    out = np.empty_like(m)
    for c in range(m.shape[2]):
        ch = m[..., c]
        small = cv2.resize(ch, (max(ch.shape[1] // 24, 8), max(ch.shape[0] // 24, 8)), interpolation=cv2.INTER_AREA)
        out[..., c] = ch - cv2.resize(cv2.medianBlur(small, 5), (ch.shape[1], ch.shape[0]), interpolation=cv2.INTER_LINEAR)
    return out


def grey(m: np.ndarray) -> np.ndarray:
    """Sky off, the colours added up."""
    return sky_off(m.astype(np.float32)).sum(axis=2)


def noise(g: np.ndarray, sky: np.ndarray) -> float:
    """The spread of a grey image on the sky pixels (MAD, as a standard deviation)."""
    v = g[sky][::3]
    return 1.4826 * float(np.median(np.abs(v - np.median(v)))) + 1e-6


def regions(d: np.ndarray, inside: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(sky, faint) of a reference grey image: the darkest 40 % of its sky (picked on a blurred copy, so the pick
    doesn't favour the pixels whose own noise happens to be low there) and its light between 3 and 30 times that
    sky's noise; hardly any such light: the brightest part there is, stars aside."""
    ds = cv2.GaussianBlur(d, (0, 0), 4)
    sky = inside & (ds < np.percentile(ds[inside][::5], 40))
    nd = noise(d, sky)
    faint = inside & (d > 3 * nd) & (d < 30 * nd)
    if faint.sum() < 200:
        faint = inside & (d > np.percentile(d[inside], 97)) & (d < np.percentile(d[inside], 99.5))
    return sky, faint


def faint_snr(means: list[np.ndarray], cover: np.ndarray) -> list[float]:
    """The faint light's signal to noise in each mean of one stack growing (the stacking video): the regions and
    the signal from the deepest mean, the noise of each."""
    d = grey(means[-1])
    sky, faint = regions(d, cover > 0.5)
    signal = float(np.median(d[faint]))
    return [signal / noise(grey(m), sky) for m in means]


# --- a target's subs and its final ---------------------------------------------------------------------------------

class SnrError(RuntimeError):
    """Something to say in plain words."""


def _load(path: Path, factor: int) -> np.ndarray:
    """A linear stack as H×W×3 float32, binned factor×factor (channel by channel: a drizzled stack is big)."""
    from astropy.io import fits

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with fits.open(path, memmap=True, do_not_scale_image_data=True) as hdul:
            hd = hdul[0].header
            raw = hdul[0].data
            zero, scale = float(hd.get("BZERO") or 0), float(hd.get("BSCALE") or 1)
            planes = [raw[c] for c in range(raw.shape[0])] if raw.ndim == 3 else [raw]
            out = []
            for p in planes:
                h, w = p.shape[0] // factor * factor, p.shape[1] // factor * factor
                b = np.asarray(p[:h, :w], dtype=np.float32).reshape(h // factor, factor, w // factor, factor).mean(axis=(1, 3))
                out.append(b * scale + zero)
    return np.stack(out, axis=-1)


def _drizzle(path: Path) -> int:
    from astropy.io import fits

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        drizzle = fits.getheader(path).get("DRIZZLE")
    m = re.search(r"drizzle(\d)x", path.name, re.I)        # StackingWizard says it in the name only
    return int(drizzle or (m and m[1]) or 1)


def _bin(a: np.ndarray, k: int) -> np.ndarray:
    h, w = a.shape[0] // k * k, a.shape[1] // k * k
    return a[:h, :w].reshape(h // k, k, w // k, k).mean(axis=(1, 3))


def _bin_all(m: np.ndarray, k: int) -> np.ndarray:
    h, w = m.shape[0] // k * k, m.shape[1] // k * k
    return m[:h, :w].reshape(h // k, k, w // k, k).all(axis=(1, 3))


def raw_folder(raw_dir: Path, key: str, sub: bool = False) -> Path | None:
    """The target's folder in Raw_Seestar ('M 31', 'IC 1805_mosaic'), or its _sub folder of subs."""
    from .scan import norm

    if not raw_dir.is_dir():
        return None
    for d in raw_dir.iterdir():
        name = d.name
        if not d.is_dir() or name.lower().endswith("_sub") != sub:
            continue
        base = re.sub(r"_sub$", "", name, flags=re.I)
        if norm(re.sub(r"_mosaic$", "", base, flags=re.I)) == key:
            return d
    return None


def dwarf_runs(raw_dir: Path, key: str) -> list[Path]:
    """The target's Dwarf telephoto runs (DWARF_RAW_TELE_<object>_…), oldest first."""
    from .scan import DWARF_DIR_RE, norm

    if not raw_dir.is_dir():
        return []
    return sorted(d for d in raw_dir.iterdir() if d.is_dir() and (m := DWARF_DIR_RE.match(d.name))
                  and m["cam"].upper() == "TELE" and norm(m["obj"] or "") == key)


def night_subs(raw_dir: Path, key: str, cutoff_hour: int) -> dict[str, list[Path]]:
    """The target's subs on disk, night by night, in time order: a Seestar's in its _sub folder, a Dwarf's in its
    telephoto runs (not the failed_ ones its own stacking rejected)."""
    from .stacks import night_of, sub_info

    folder = raw_folder(raw_dir, key, sub=True)
    files = [*(folder.glob("Light_*.fit*") if folder else []),
             *(p for run in dwarf_runs(raw_dir, key) for p in run.glob("*.fit*") if not p.name.lower().startswith("failed_"))]
    out: dict[str, list[tuple[datetime, Path]]] = {}
    for p in files:
        if (info := sub_info(p.name)):
            out.setdefault(night_of(info[2], cutoff_hour).isoformat(), []).append((info[2], p))
    return {n: [p for _, p in sorted(v)] for n, v in sorted(out.items())}


def fits_index(dirs: list[Path]) -> dict[str, Path]:
    """Every FITS under the processed and stacking folders by file name (subs' folders left out)."""
    idx: dict[str, Path] = {}
    for root in dirs:
        if root.is_dir():
            for p in root.rglob("*.fit*"):
                if p.suffix.lower() in (".fit", ".fits") and "_sub" not in p.parent.name.lower():
                    idx.setdefault(p.name, p)
    return idx


def final_stack(t: dict, index: dict[str, Path]) -> tuple[dict, Path] | None:
    """The stack behind the ★ picture with its FITS, else the biggest stack on disk (never a rejected one)."""
    def path_of(s: dict) -> Path | None:
        for name in [s.get("file")] + [a + ext for a in s.get("aliases") or [] for ext in (".fit", ".fits")]:
            if name and name in index and not PROCESSED_RE.search(Path(name).stem):
                return index[name]
        return None

    stacks = {s["key"]: s for s in t.get("stacks") or [] if not s.get("rejected")}
    hero = (t.get("hero") or {}).get("file")
    for v in t.get("versions") or []:
        if v.get("file") == hero:
            for k in (v.get("stack") or {}).get("keys") or []:
                if k in stacks and (p := path_of(stacks[k])):
                    return stacks[k], p
    for s in sorted(stacks.values(), key=lambda s: -(s.get("frames") or 0)):
        if p := path_of(s):
            return s, p
    return None


def onboard_stack(t: dict, raw_dir: Path, cutoff_hour: int) -> tuple[dict, Path] | None:
    """Where you have stacked none of a Dwarf target's runs yourself: the scope's own stack of a run (stacked-16_…,
    linear), the one behind the ★ picture when that is a run's stacked.jpg, else the deepest. It is only the grid the
    subs are set on and the stars they are matched to; the S/N still comes from the subs, every night's."""
    from .scan import DWARF_STACK_RE, _dwarf_stack_count, _dwarf_ts
    from .stacks import night_of

    found = []
    for run in dwarf_runs(raw_dir, t["key"]):
        fit = next((p for p in sorted(run.glob("stacked-16_*.fit*")) if DWARF_STACK_RE.match(p.name)), None)
        if fit is None:
            continue
        m = DWARF_STACK_RE.match(fit.name)
        n = _dwarf_stack_count(str(run), fit) or 0
        found.append((run, fit, n, float(m["exp"]), night_of(_dwarf_ts(m["ts"]), cutoff_hour)))
    if not found:
        return None
    hero = (t.get("hero") or {}).get("card")
    shown = {Path(v["image"].replace("\\", "/")).parent.name for v in t.get("versions") or []
             if hero and v.get("card") == hero and v.get("image")}
    run, fit, n, exp, night = max(found, key=lambda f: (f[0].name in shown, f[2]))
    hours = round(n * exp / 3600, 3)
    st = {"key": run.name, "label": f"Onboard {n}", "file": fit.name, "frames": n, "hours": hours, "onboard": True,
          "nights": [{"date": night.isoformat(), "frames": n, "hours": hours}]}
    return st, fit


def _path(key: str) -> Path:
    return SNR_DIR / f"{key}.json"


def _stamp(nights: dict[str, list[Path]], final: Path) -> list:
    subs = [p for ps in nights.values() for p in ps]
    st = final.stat()
    return [VERSION, final.name, st.st_size, int(st.st_mtime), len(subs), sum(p.stat().st_size for p in subs)]


def plan(t: dict, raw_dir: Path, cutoff_hour: int, index: dict[str, Path]) -> dict:
    """What the page can show for the target: {"possible": False, "why": …} or the final and its nights' subs."""
    if t.get("category") not in KINDS or t.get("crop"):
        return {"possible": False, "why": "kind"}
    if t.get("mosaic"):
        return {"possible": False, "why": "mosaic"}
    fin = final_stack(t, index) or onboard_stack(t, raw_dir, cutoff_hour)
    if not fin:
        return {"possible": False, "why": "no final"}
    nights = night_subs(raw_dir, t["key"], cutoff_hour)
    if not nights:
        return {"possible": False, "why": "no subs"}
    used = [n["date"] for n in fin[0].get("nights") or []]
    missing = [d for d in used if d not in nights]
    if missing:
        return {"possible": False, "why": "subs missing", "missing": missing}
    return {"possible": True, "final": fin, "nights": nights, "subs": sum(len(v) for v in nights.values())}


def known(t: dict, p: dict) -> dict | None:
    """The study worked out before, if nothing it read has changed since."""
    f = _path(t["key"])
    if not f.exists():
        return None
    kept = json.loads(f.read_text(encoding="utf-8"))
    try:
        stamp = _stamp(p["nights"], p["final"][1])
    except OSError:
        return None
    return kept if kept.get("stamp") == stamp else None


# --- measuring ------------------------------------------------------------------------------------------------------

@lru_cache(maxsize=8)
def _dwarf_bias(run: Path) -> float:
    """A Dwarf's bias level, which its subs don't write: the median of the telephoto's master bias in the
    CALI_FRAME folder beside its runs; 0 without one."""
    from astropy.io import fits

    for p in sorted((run.parent / "CALI_FRAME" / "bias" / "cam_0").glob("*.fit*")):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                return float(np.median(fits.getdata(p)[::4, ::4]))
        except Exception:  # noqa: BLE001 - a damaged master: the next, or none
            continue
    return 0.0


def _raw(path: Path) -> tuple[np.ndarray, float, float, float]:
    """A sub as the stacking video reads it (one Bayer cell to a pixel, hot pixels out), its exposure and its sky:
    the middle half's median above BIAS, per second; and its arcseconds per pixel, from its telescope.
    A Dwarf mini's subs are 12-bit (0 to 4095) and say no BIAS: they are scaled to 16 bits, as the Seestar's are, so
    the saturation levels hold, and its bias is CALI_FRAME's."""
    from astropy.io import fits

    from ..video.stack import _raw as cells

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        hd = fits.getheader(path)
    rgb = cells(path)
    h, w = rgb.shape[:2]
    exp = float(hd.get("EXPTIME") or 0) or 1.0
    bias = float(hd.get("BIAS") or 0)
    if str(hd.get("ORIGIN") or "").strip().upper() == "DWARFLAB":
        bias = bias or _dwarf_bias(path.parent)
        if rgb.max() <= 4095:
            rgb *= 16
            bias *= 16
    sky = (float(np.median(rgb[h // 4:3 * h // 4:2, w // 4:3 * w // 4:2])) - bias) / exp
    from .asteroids import FOCAL_MM, PIXEL_UM, binned_scale
    return rgb, exp, sky, binned_scale(float(hd.get("XPIXSZ") or PIXEL_UM), float(hd.get("FOCALLEN") or FOCAL_MM))


def _aperture(img: np.ndarray, xs, ys, r: float = APERTURE[0], r1: float = APERTURE[1], r2: float = APERTURE[2]
              ) -> tuple[np.ndarray, np.ndarray]:
    """Each star's light in a fixed aperture, less its ring's median sky (so the stars' sharpness doesn't count), and
    the brightest pixel in the aperture; NaN for a star too near the edge."""
    q = int(math.ceil(r2))
    yy, xx = np.mgrid[-q:q + 1, -q:q + 1]
    rr = np.hypot(xx, yy)
    ap, ring = rr <= r, (rr >= r1) & (rr <= r2)
    h, w = img.shape[:2]
    flux, peak = np.full(len(xs), np.nan), np.full(len(xs), np.nan)
    for i, (x, y) in enumerate(zip(xs, ys)):
        xi, yi = int(round(float(x))), int(round(float(y)))
        if xi - q < 0 or yi - q < 0 or xi + q >= w or yi + q >= h:
            continue
        c = img[yi - q:yi + q + 1, xi - q:xi + q + 1]
        g = c.sum(axis=2) if c.ndim == 3 else c
        flux[i] = float(g[ap].sum() - np.median(g[ring]) * ap.sum())
        peak[i] = float(c[ap].max())
    return flux, peak


def _growth(points: list[tuple[float, float]]) -> float | None:
    """The exponent p of S/N ∝ t^p through (hours, S/N) points (least squares in log-log)."""
    pts = [(math.log(h), math.log(s)) for h, s in points if h > 0 and s > 0]
    if len(pts) < 3:
        return None
    xs, ys = np.array([p[0] for p in pts]), np.array([p[1] for p in pts])
    return float(np.polyfit(xs, ys, 1)[0])


def study(t: dict, p: dict, sessions: list[dict], sites: dict, progress=None, log=print) -> dict:
    """Measure the target's nights from their subs on the final's pixels, and keep it (see the module's words)."""
    from . import asteroids as ast

    t0 = time.time()
    key = t["key"]
    st, final_path = p["final"]
    nights = p["nights"]
    total_subs = p["subs"]
    # the final's pixels in arcseconds: those of the telescope that took the subs (the first night's)
    S = _raw(next(iter(nights.values()))[0])[3]

    ref = _load(final_path, 2 * _drizzle(final_path))
    g = ref.sum(axis=2)
    res = g - ast._background(g)
    det = ast._stars(res, ast._sigma(res), top=500)
    if len(det) < 30:
        raise SnrError(f"Too few stars in {final_path.name} to set the subs on it.")
    # the catalogue: the final's own stars, in arcseconds on its pixels; magnitudes from their flux there, so a sub's
    # zero point is how bright the same stars come out in it
    cat = np.column_stack([det[:, 0] * S, det[:, 1] * S, -2.5 * np.log10(np.maximum(det[:, 2], 1e-9))])
    H, W = g.shape
    centre = (W / 2 * S, H / 2 * S)
    # the stars whose light each sub is compared with: the final's, in the same aperture
    phot = det[PHOT_STARS[0]:PHOT_STARS[1]]
    ref_flux, _ = _aperture(g, phot[:, 0], phot[:, 1])
    keep = np.isfinite(ref_flux) & (ref_flux > 0)
    phot_xy, ref_flux = phot[keep, :2] * S, ref_flux[keep]
    if len(ref_flux) < 15:
        raise SnrError(f"Too few clean stars in {final_path.name} to measure each night's transparency.")
    del ref, g, res

    def place(rgb: np.ndarray, prior, scale: float):
        # the binned sum scaled so asteroids.sky_map's saturation level (4 Bayer pixels) sits where three colours do
        sm = ast.sky_map(rgb.sum(axis=2) * (4 / 3), cat, centre, prior=prior, scale=scale)
        m = sm.a @ np.diag([S, S, 1.0])
        out = cv2.warpAffine(rgb, m, (W, H), flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP,
                             borderMode=cv2.BORDER_CONSTANT, borderValue=(np.nan, np.nan, np.nan))
        return out, sm

    def work(path: Path, prior):
        try:
            rgb, exp, sky, scale = _raw(path)
        except Exception:  # noqa: BLE001 - a sub that can't be read is left out
            return None
        th, sc, f = prior
        for turn in TURN:
            try:
                out, sm = place(rgb, (th + math.radians(turn), sc, f), scale)
            except ast.AsteroidError:
                continue
            if sm.matched >= 20 and sm.rms_px <= 1.5:
                at = sm.pixel(phot_xy[:, 0], phot_xy[:, 1])
                flux, peak = _aperture(rgb, at[:, 0], at[:, 1])
                ok = np.isfinite(flux) & (peak < SATURATED)
                if ok.sum() < 10:
                    return None
                return out, exp, sky, float(np.median(flux[ok] / ref_flux[ok])), sm.prior
        return None

    done = 0
    acc: dict[str, dict] = {}
    for night, paths in nights.items():
        mid = paths[len(paths) // 2]
        try:
            r0 = _raw(mid)
            first = place(r0[0], None, r0[3])[1]
        except ast.AsteroidError:
            log(f"S/N · {key} {night}: its middle sub didn't match the final's stars; night left out")
            done += len(paths)
            continue
        total = np.zeros((H, W, 3))
        count = np.zeros((H, W), np.int32)
        n, secs, taus, rates, skies, snaps = 0, [], [], [], [], []
        marks = {max(1, len(paths) // k) for k in CHECKPOINTS}
        with ThreadPoolExecutor(6) as ex:
            # from the middle sub outward both ways, 6 at a time, each batch from the last rotation that matched;
            # added up as they come (the growth's checkpoints are then the subs nearest the middle of the night)
            for seq in (paths[len(paths) // 2:], paths[:len(paths) // 2][::-1]):
                prior = first.prior
                for i in range(0, len(seq), 6):
                    batch = seq[i:i + 6]
                    for r in ex.map(lambda x: work(x, prior), batch):
                        if r is None:
                            continue
                        prior = r[4]
                        out, exp, sky, tau, _ = r
                        count += ~np.isnan(out[..., 0])
                        total += np.nan_to_num(out, copy=False)        # outside the sub: NaN, adds nothing
                        n += 1
                        secs.append(exp)
                        taus.append(tau)
                        rates.append(tau / exp)
                        skies.append(sky)
                        if n in marks:
                            snaps.append(((total / np.maximum(count, 1)[..., None]).astype(np.float32), n, sum(secs),
                                          float(np.mean(taus))))
                    done += len(batch)
                    if progress:
                        progress(done, total_subs)
        if n < 10:
            log(f"S/N · {key} {night}: only {n} subs matched; night left out")
            continue
        acc[night] = {"total": total, "count": count, "n": n, "of": len(paths), "seconds": sum(secs),
                      "exposures": sorted(set(secs)), "tau": float(np.mean(taus)), "tau_rate": float(np.median(rates)),
                      "sky": float(np.median(skies)),
                      "snaps": snaps}
    if not acc:
        raise SnrError("No night's subs matched the final's stars.")

    # the faint light, once, on all the nights together; every mean measured on the same pixels
    all_total = sum(a["total"] for a in acc.values())
    all_count = sum(a["count"] for a in acc.values())
    cover = np.logical_and.reduce([a["count"] >= COVER * a["n"] for a in acc.values()])
    k = MEASURE_BIN
    inside = _bin_all(cover, k)
    if inside.mean() < 0.1:
        raise SnrError("The nights overlap too little to be measured on the same pixels.")
    mean = lambda tot, cnt: (tot / np.maximum(cnt, 1)[..., None]).astype(np.float32)   # noqa: E731
    d = _bin(grey(mean(all_total, all_count)), k)
    sky_px, faint = regions(d, inside)
    signal_all = float(np.median(d[faint]))
    tau_all = sum(a["tau"] * a["n"] for a in acc.values()) / sum(a["n"] for a in acc.values())
    s0 = signal_all / tau_all                               # the faint light for a sub of transparency 1
    snr_all = signal_all / noise(d, sky_px)

    def snr_of(m: np.ndarray, tau: float) -> float:
        return s0 * tau / noise(_bin(grey(m), k), sky_px)

    by_id = {s["id"]: s for s in sessions}
    out_nights, exps = [], []
    for night, a in acc.items():
        v = snr_of(mean(a["total"], a["count"]), a["tau"])
        hours = a["seconds"] / 3600
        points = [(h_ / 3600, snr_of(m, tau)) for m, _, h_, tau in a["snaps"]] + [(hours, v)]
        p_n = _growth(points)
        if p_n is not None and hours >= 0.25:
            exps.append((p_n, hours))
        sess = by_id.get(f"{key}-{night}") or {}
        site = sites.get(sess.get("site") or "") or {}
        moon = sess.get("moon") or {}
        out_nights.append({
            "date": night, "subs": a["n"], "of": a["of"], "hours": round(hours, 3), "exposures": a["exposures"],
            "snr": round(v, 2), "snr2_per_hour": round(v * v / hours, 2), "transparency": a["tau_rate"],
            "sky_adu_s": round(a["sky"], 1), "growth": round(p_n, 2) if p_n is not None else None,
            "site": sess.get("site"), "site_name": site.get("name"), "bortle": site.get("bortle"),
            "moon_illum": moon.get("illum"), "moon_alt": moon.get("alt")})
    # transparency: the stars' light per second against the final's own, the best night 100 %
    best = max(n.pop("transparency") for n in out_nights) if out_nights else 1
    for n, a in zip(out_nights, acc.values()):
        n["transparency_pct"] = round(100 * a["tau_rate"] / best)

    p_meas = sum(pn * h for pn, h in exps) / sum(h for _, h in exps) if exps else None
    p_low = min(P_RANGE[1], max(P_RANGE[0], p_meas)) if p_meas is not None else P_RANGE[1]
    predicted = math.sqrt(sum(n["snr"] ** 2 for n in out_nights))

    # today: the nights of the final, each by the share of its subs the final used
    fin_nights = {n["date"]: n for n in st.get("nights") or []}
    today2 = sum(n["snr"] ** 2 * min(1.0, fin_nights[n["date"]]["frames"] / max(n["subs"], 1))
                 for n in out_nights if n["date"] in fin_nights)

    # the sites: S/N² per hour over their nights
    per_site: dict[str, dict] = {}
    for n in out_nights:
        s = per_site.setdefault(n["site"] or "?", {"site": n["site"], "name": n["site_name"], "bortle": n["bortle"],
                                                   "hours": 0.0, "snr2": 0.0, "nights": 0, "skies": [], "tr": []})
        s["hours"] += n["hours"]
        s["snr2"] += n["snr"] ** 2
        s["nights"] += 1
        s["skies"].append(n["sky_adu_s"])
        s["tr"].append(n["transparency_pct"])
    sites_out = [{"site": s["site"], "name": s["name"], "bortle": s["bortle"], "nights": s["nights"],
                  "hours": round(s["hours"], 2), "rate": round(s["snr2"] / s["hours"], 2),
                  "sky_adu_s": round(float(np.median(s["skies"])), 1),
                  "transparency_pct": round(float(np.median(s["tr"])))} for s in per_site.values()]

    out = {
        "v": VERSION, "stamp": _stamp(nights, final_path), "target": key,
        "measured": datetime.now().isoformat(timespec="seconds"), "seconds_taken": round(time.time() - t0),
        "scale_arcsec": round(S * k, 1),
        "final": {"key": st["key"], "label": st.get("label"), "file": final_path.name, "frames": st.get("frames"),
                  "onboard": bool(st.get("onboard")),
                  "hours": st.get("hours"), "snr": round(math.sqrt(today2), 2),
                  "nights": [{"date": n["date"], "frames": n["frames"], "hours": n["hours"]} for n in st.get("nights") or []]},
        "nights": out_nights, "sites": sorted(sites_out, key=lambda s: (s["bortle"] or 99)),
        "growth": {"measured": round(p_meas, 2) if p_meas is not None else None, "low": round(p_low, 2), "ideal": 0.5},
        "together": {"measured": round(snr_all, 2), "predicted": round(predicted, 2), "ratio": round(snr_all / predicted, 2)},
    }
    SNR_DIR.mkdir(parents=True, exist_ok=True)
    from ..core import safewrite
    safewrite.write_text(_path(key), json.dumps(out, indent=1))
    log(f"S/N · {t.get('name', key)}: {len(out_nights)} nights from {sum(n['subs'] for n in out_nights)} subs, "
        f"grows t^{out['growth']['measured']}, nights together {out['together']['ratio']}, {out['seconds_taken']} s")
    return out


# --- measuring while the page waits ---------------------------------------------------------------------------------

_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


def job(key: str) -> dict | None:
    with _jobs_lock:
        j = _jobs.get(key)
        return dict(j) if j else None


def start(t: dict, p: dict, sessions: list[dict], sites: dict) -> dict:
    """Measure in the background (one target at a time: it reads every sub); the page follows job(key)."""
    with _jobs_lock:
        if any(j["state"] == "running" for j in _jobs.values()):
            running = next(k for k, j in _jobs.items() if j["state"] == "running")
            if running != t["key"]:
                raise SnrError("Another target is being measured; try again when it is done.")
            return dict(_jobs[running])
        _jobs[t["key"]] = {"state": "running", "done": 0, "total": p["subs"], "error": None}

    def progress(done: int, total: int) -> None:
        with _jobs_lock:
            _jobs[t["key"]].update(done=done, total=total)

    def run() -> None:
        try:
            study(t, p, sessions, sites, progress)
            state, err = "done", None
        except SnrError as e:
            state, err = "failed", str(e)
        except Exception as e:  # noqa: BLE001 - said on the page
            import traceback
            traceback.print_exc()
            state, err = "failed", f"{type(e).__name__}: {e}"
        with _jobs_lock:
            _jobs[t["key"]].update(state=state, error=err)

    threading.Thread(target=run, daemon=True).start()
    return job(t["key"])

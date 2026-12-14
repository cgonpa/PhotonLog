"""Signal to noise: how far an image's faint light stands above its noise, and what more hours would buy.

The measure (the stacking video's, video/stack.py, and the target page's): the faint light is the pixels of a
reference image between 3 and about 30 times its sky's noise (the nebula, the galaxy's arms; not the stars). The
signal is their median, the noise the spread of the darkest 40 % of the reference's sky (where there is no star or
nebula to count as noise), both after each image's own smooth sky is taken off (sky_off). Every image is measured on
the reference's pixels: measured on its own, each stack would read about the same, as the band moves with its noise.

A target's signal to noise (the target page, nebulae and galaxies only):
  - the final: the linear stack behind the target's ★ picture (its Siril or StackingWizard FITS, never a processed
    copy), else the biggest stack of the target still on disk. Its pixels are the reference.
  - the nights: the Seestar's own stack of each session (Raw_Seestar/<target>/Stacked_*.fit), linear and carrying
    the scope's plate solve. A night of two sessions has two; together they are the night.
All are binned to the Bayer cell's size (2×2 camera pixels, a drizzled stack 4× or 6×), the final set on the sky by
its stars matched to the deepest night's (asteroids.sky_map), each night set on the final by its own plate solve,
nearest pixel (no interpolation, so a night's noise is what it is), then measured binned 2×2 once more (9.2"/px on
the S50 Pro): finer than that, how each stacker interpolates its subs shows in the noise. Stacked from the same subs,
Siril's stack and the Seestar's measure within 3 % of each other.

The forecast is from hours alone: the noise falls as 1/√t, so T + Δ hours leave √(T / (T + Δ)) of today's noise,
and halving it takes 3 T more. The nights are its check: added up as √(Σ S/N²), each night counted by the share of
its frames the final used, they should give the final's own S/N. Where they give clearly more (M 33: the galaxy fills
the frame, its faint halo and each night's gradients don't average away), more hours buy less than √t says, and the
page says so.

Kept in cache/snr/<target>.json, measured again when a stack it read changes.
"""

from __future__ import annotations

import json
import math
import re
import threading
import warnings
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from ..core.paths import CACHE_DIR

SNR_DIR = CACHE_DIR / "snr"
VERSION = 1
KINDS = ("Galaxy", "Emission Nebula", "Reflection Nebula", "Planetary Nebula", "Dark Nebula", "Supernova Remnant")
MEASURE_BIN = 2             # the cell grid binned once more before measuring (see the module's words)
MIN_OVERLAP = 0.5           # a night with less of its own frame than this on the final is left out (framed elsewhere)
SHORT = 0.85                # the nights add up to this much more than the final measures, or worse: said on the page
PROCESSED_RE = re.compile(r"_AW\d|_v\d+\b|preastrowizard|_pcc|stre?t?ched|starless|starsonly", re.I)

_lock = threading.Lock()


class SnrError(RuntimeError):
    """Something to say in plain words."""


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


# --- a target's stacks ---------------------------------------------------------------------------------------------

def _load(path: Path, factor: int) -> tuple[np.ndarray, "fits.Header"]:
    """A linear stack as H×W×3 float32, binned factor×factor (channel by channel: a drizzled stack is big)."""
    from astropy.io import fits

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with fits.open(path, memmap=True, do_not_scale_image_data=True) as hdul:
            hd = hdul[0].header.copy()
            raw = hdul[0].data
            zero, scale = float(hd.get("BZERO") or 0), float(hd.get("BSCALE") or 1)
            planes = [raw[c] for c in range(raw.shape[0])] if raw.ndim == 3 else [raw]
            out = []
            for p in planes:
                h, w = p.shape[0] // factor * factor, p.shape[1] // factor * factor
                b = np.asarray(p[:h, :w], dtype=np.float32).reshape(h // factor, factor, w // factor, factor).mean(axis=(1, 3))
                out.append(b * scale + zero)
    return np.stack(out, axis=-1), hd


def _bin(a: np.ndarray, k: int) -> np.ndarray:
    h, w = a.shape[0] // k * k, a.shape[1] // k * k
    return a[:h, :w].reshape(h // k, k, w // k, k).mean(axis=(1, 3))


def _bin_all(m: np.ndarray, k: int) -> np.ndarray:
    h, w = m.shape[0] // k * k, m.shape[1] // k * k
    return m[:h, :w].reshape(h // k, k, w // k, k).all(axis=(1, 3))


def _untangent(xi, eta, ra0: float, dec0: float) -> tuple[np.ndarray, np.ndarray]:
    """asteroids._tangent turned round: arcseconds on the tangent plane about (ra0, dec0) -> RA, Dec in degrees."""
    x, y = np.radians(np.asarray(xi, float) / 3600), np.radians(np.asarray(eta, float) / 3600)
    r0, d0 = math.radians(ra0), math.radians(dec0)
    den = np.cos(d0) - y * np.sin(d0)
    return (np.degrees(r0 + np.arctan2(x, den)) % 360,
            np.degrees(np.arctan2(np.sin(d0) + y * np.cos(d0), np.hypot(x, den))))


def _fine(coarse: np.ndarray, h: int, w: int, step: int) -> np.ndarray:
    """A map worked out every step pixels, at every pixel (bilinear)."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    return cv2.remap(coarse.astype(np.float32), xx / step, yy / step, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def raw_folder(raw_dir: Path, key: str) -> Path | None:
    """The target's folder of onboard stacks in Raw_Seestar ('M 31', 'IC 1805_mosaic'), not its _sub folder."""
    from .scan import norm

    if not raw_dir.is_dir():
        return None
    for d in raw_dir.iterdir():
        if d.is_dir() and not d.name.lower().endswith("_sub") and norm(re.sub(r"_mosaic$", "", d.name, flags=re.I)) == key:
            return d
    return None


def night_stacks(raw_dir: Path, key: str, cutoff_hour: int) -> list[dict]:
    """The Seestar's own stacks of the target: file, night, frames, exposure; oldest first."""
    from .stacks import ONBOARD_RE, night_of

    folder = raw_folder(raw_dir, key)
    out, seen = [], set()
    for p in sorted(folder.glob("Stacked_*.fit*")) if folder else []:
        m = ONBOARD_RE.match(p.name)
        if not m:
            continue
        night = night_of(m["ts"], cutoff_hour).isoformat()
        if (night, m["n"], p.stat().st_size) in seen:      # the same stack saved twice
            continue
        seen.add((night, m["n"], p.stat().st_size))
        out.append({"path": p, "file": p.name, "night": night, "frames": int(m["n"]), "exp": float(m["exp"]),
                    "ts": m["ts"]})
    return sorted(out, key=lambda s: s["ts"])


def _fits_index(dirs: list[Path]) -> dict[str, Path]:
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


def _stamp(paths: list[Path], final_key: str | None) -> list:
    return [VERSION, final_key, [[p.name, p.stat().st_size, int(p.stat().st_mtime)] for p in paths]]


def _path(key: str) -> Path:
    return SNR_DIR / f"{key}.json"


def possible(t: dict, raw_dir: Path) -> bool:
    """Whether the page can show the target's signal to noise: a nebula or a galaxy with the Seestar's stacks on disk."""
    return t.get("category") in KINDS and not t.get("crop") and raw_folder(raw_dir, t["key"]) is not None


def known(t: dict, raw_dir: Path, cutoff_hour: int, index: dict[str, Path]) -> dict | None:
    """The study worked out before, if nothing it read has changed since."""
    p = _path(t["key"])
    if not p.exists():
        return None
    kept = json.loads(p.read_text(encoding="utf-8"))
    fin = final_stack(t, index)
    paths = [s["path"] for s in night_stacks(raw_dir, t["key"], cutoff_hour)] + ([fin[1]] if fin else [])
    try:
        stamp = _stamp(paths, fin[0]["key"] if fin else None)
    except OSError:
        return None
    return kept if kept.get("stamp") == json.loads(json.dumps(stamp)) else None


def study(t: dict, sessions: list[dict], sites: dict, raw_dir: Path, cutoff_hour: int, index: dict[str, Path],
          log=print) -> dict:
    """Measure the target's final and each of its nights on the same pixels, and keep it (see the module's words)."""
    from astropy.wcs import WCS

    from . import asteroids as ast

    key = t["key"]
    stacks = night_stacks(raw_dir, key, cutoff_hour)
    if not stacks:
        raise SnrError(f"No stacks of the Seestar's own for {t.get('name', key)} in the raw folder.")
    fin = final_stack(t, index)
    if t.get("mosaic"):
        # the Seestar's mosaic stacks are deep in one part of the frame and shallow in another: no night measures
        # like the next, so only the hours speak
        out = {"v": VERSION, "stamp": _stamp([s["path"] for s in stacks] + ([fin[1]] if fin else []),
                                             fin[0]["key"] if fin else None),
               "target": key, "measured": datetime.now().isoformat(timespec="seconds"), "mosaic": True,
               "final": _final_out(fin, None), "nights": [], "check": None, "left_out": []}
        SNR_DIR.mkdir(parents=True, exist_ok=True)
        from ..core import safewrite
        safewrite.write_text(_path(key), json.dumps(out, indent=1))
        return out
    with _lock:
        t0 = datetime.now()
        for s in stacks:
            s["img"], s["hd"] = _load(s["path"], 2)
            if "CTYPE1" not in s["hd"]:
                raise SnrError(f"{s['file']} carries no plate solve.")
        deep = max(stacks, key=lambda s: s["frames"] * s["exp"])
        w0 = WCS(deep["hd"], naxis=2)
        ra0, dec0 = float(deep["hd"]["CRVAL1"]), float(deep["hd"]["CRVAL2"])

        # the reference grid: the final's pixels, set on the sky by its stars; no final on disk: the deepest night's
        if fin:
            ref, fh = _load(fin[1], 2 * _drizzle(fin[1]))
            g = deep["img"].sum(axis=2)
            res = g - ast._background(g)
            det = ast._stars(res, ast._sigma(res), top=400)
            ra, dec = w0.all_pix2world(det[:, 0] * 2 + 0.5, det[:, 1] * 2 + 0.5, 0)
            xi, eta = ast._tangent(ra, dec, ra0, dec0)
            cat = np.column_stack([xi, eta, -2.5 * np.log10(np.maximum(det[:, 2], 1))])
            point = ast._tangent(fh["RA"], fh["DEC"], ra0, dec0) if "RA" in fh and "DEC" in fh else (0.0, 0.0)
            try:
                sm = ast.sky_map(ref.sum(axis=2), cat, (float(point[0]), float(point[1])))
            except ast.AsteroidError as e:
                raise SnrError(f"The stars of {fin[1].name} didn't match the Seestar's: {e}") from None
            back = np.linalg.inv(np.vstack([sm.a, [0, 0, 1]]))

            def to_sky(x, y):
                p = np.column_stack([x, y, np.ones(np.size(x))]) @ back.T
                return _untangent(p[:, 0], p[:, 1], ra0, dec0)
            ref_valid = np.abs(ref.sum(axis=2)) > 0
        else:
            ref = deep["img"]

            def to_sky(x, y):
                return w0.all_pix2world(np.asarray(x) * 2 + 0.5, np.asarray(y) * 2 + 0.5, 0)
            ref_valid = np.ones(ref.shape[:2], bool)
        h, w = ref.shape[:2]
        step = 16
        ys, xs = np.mgrid[0:h + step:step, 0:w + step:step].astype(np.float64)
        rr, dd = to_sky(xs.ravel(), ys.ravel())

        # each night's stack on the reference's pixels, nearest pixel
        left_out = []
        for s in stacks:
            px, py = WCS(s["hd"], naxis=2).all_world2pix(rr, dd, 0)
            mx = _fine(((px - 0.5) / 2).reshape(xs.shape), h, w, step)
            my = _fine(((py - 0.5) / 2).reshape(xs.shape), h, w, step)
            ih, iw = s["img"].shape[:2]
            s["cover"] = (mx > 8) & (my > 8) & (mx < iw - 8) & (my < ih - 8) & ref_valid
            s["on_ref"] = cv2.remap(grey(s["img"]), mx, my, cv2.INTER_NEAREST)
            del s["img"]
            if s["cover"].sum() < MIN_OVERLAP * (ih - 16) * (iw - 16):     # most of its own frame off the final
                left_out.append({"file": s["file"], "night": s["night"], "why": "framed elsewhere: most of it is off the final"})
        used = [s for s in stacks if not any(x["file"] == s["file"] for x in left_out)]
        if not used:
            raise SnrError("None of the Seestar's stacks covers enough of the final.")
        inside = np.logical_and.reduce([s["cover"] for s in used])
        k = MEASURE_BIN
        inside_b = _bin_all(inside, k)
        if inside_b.mean() < 0.1:
            raise SnrError("The nights overlap too little to be measured on the same pixels.")
        d = _bin(grey(ref), k)
        sky, faint = regions(d, inside_b)

        def measure(g):
            return float(np.median(g[faint])) / noise(g, sky)
        final_snr = measure(d)
        for s in used:
            s["snr"] = measure(_bin(s["on_ref"], k))

    # the nights: each session's stack measured, a night the sum of its sessions' S/N²
    final_nights = {n["date"]: n for n in (fin[0].get("nights") or [])} if fin else {}
    by_id = {s["id"]: s for s in sessions}
    nights: dict[str, dict] = {}
    for s in used:
        n = nights.setdefault(s["night"], {"date": s["night"], "frames": 0, "seconds": 0.0, "snr2": 0.0, "stacks": []})
        n["frames"] += s["frames"]
        n["seconds"] += s["frames"] * s["exp"]
        n["snr2"] += s["snr"] ** 2
        n["stacks"].append({"file": s["file"], "frames": s["frames"], "exp": s["exp"], "snr": round(s["snr"], 2)})
    out_nights = []
    for date in sorted(nights):
        n = nights[date]
        sess = by_id.get(f"{key}-{date}") or {}
        site = sites.get(sess.get("site") or "") or {}
        moon = sess.get("moon") or {}
        inf = final_nights.get(date)
        out_nights.append({
            "date": date, "frames": n["frames"], "hours": round(n["seconds"] / 3600, 3),
            "exposures": sorted({x["exp"] for x in n["stacks"]}), "snr": round(math.sqrt(n["snr2"]), 2),
            "snr_per_hour": round(n["snr2"] / max(n["seconds"] / 3600, 1e-6), 1),
            "site": sess.get("site"), "site_name": site.get("name"), "bortle": site.get("bortle"),
            "moon_illum": moon.get("illum"), "moon_alt": moon.get("alt"),
            "in_final": {"frames": inf["frames"], "hours": inf["hours"]} if inf else None,
            "stacks": n["stacks"]})

    check = None
    if fin:
        share = [(n, min(1.0, n["in_final"]["frames"] / max(n["frames"], 1))) for n in out_nights if n["in_final"]]
        if share:
            predicted = math.sqrt(sum(n["snr"] ** 2 * f for n, f in share))
            ratio = final_snr / predicted
            missing = [d for d in final_nights if d not in nights]
            check = {"predicted": round(predicted, 2), "measured": round(final_snr, 2), "ratio": round(ratio, 2),
                     "short": ratio < SHORT, "nights_missing": missing}

    paths = [s["path"] for s in stacks] + ([fin[1]] if fin else [])
    out = {
        "v": VERSION, "stamp": _stamp(paths, fin[0]["key"] if fin else None), "target": key,
        "measured": datetime.now().isoformat(timespec="seconds"),
        "scale_arcsec": round(ast.SCALE * MEASURE_BIN, 1),
        "final": _final_out(fin, final_snr),
        "nights": out_nights, "check": check, "left_out": left_out,
        "faint_px": int(faint.sum()), "overlap": round(float(inside_b.mean()), 2),
    }
    SNR_DIR.mkdir(parents=True, exist_ok=True)
    from ..core import safewrite
    safewrite.write_text(_path(key), json.dumps(out, indent=1))
    log(f"S/N · {t.get('name', key)}: final {out['final']['snr'] if fin else '—'}, {len(out_nights)} nights, "
        f"{(datetime.now() - t0).total_seconds():.0f} s")
    return out


def _final_out(fin: tuple[dict, Path] | None, snr: float | None) -> dict | None:
    if not fin:
        return None
    st, path = fin
    return {"key": st["key"], "label": st.get("label"), "file": path.name, "frames": st.get("frames"),
            "hours": st.get("hours"), "snr": round(snr, 2) if snr is not None else None,
            "nights": [{"date": n["date"], "frames": n["frames"], "hours": n["hours"]} for n in st.get("nights") or []]}


def _drizzle(path: Path) -> int:
    from astropy.io import fits

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        drizzle = fits.getheader(path).get("DRIZZLE")
    m = re.search(r"drizzle(\d)x", path.name, re.I)        # StackingWizard says it in the name only
    return int(drizzle or (m and m[1]) or 1)

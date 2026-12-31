"""Known asteroids (and comets) that drifted through a night's subs.

IMCCE's SkyBoT (Berthier et al. 2006, ASP Conf. Ser. 351, 367) is asked which known solar-system bodies were
inside a plate-solved field at the start, middle and end of the night, with their predicted V magnitude,
motion and distances. Those bright enough for the telescope (V <= limit_of(sol)) are then looked for in the subs:
each sub's stars are matched to Gaia's, so every sub gets its own sky-to-pixel map (the S50 Pro is alt-az, its
field turns during the night), and the subs are added up twice around the predicted track: once fixed on
the stars (the asteroid smears into a faint streak) and once shifted along the asteroid's motion (the stars
smear, the asteroid piles up into a point). A point at the predicted place in the second one confirms it.

Sizes (diameter, absolute magnitude) come from IMCCE's ssoCard for the few bright ones. Everything is asked
once and kept in cache/asteroids/<target>_<night>.json.

Credit when it is shown: IMCCE SkyBoT / SsODNet; stars ESA/Gaia/DPAC.

    python -m photonlog.library.asteroids M45 2026-10-05        look for them in one night
"""

from __future__ import annotations

import json
import math
import sys
import threading
import traceback
import urllib.error
import urllib.parse
import urllib.request
import warnings
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from ..core import telescopes
from ..core.paths import CACHE_DIR

ASTEROIDS_DIR = CACHE_DIR / "asteroids"
SKYBOT = "https://ssp.imcce.fr/webservices/skybot/api/conesearch.php"
SSOCARD = "https://ssp.imcce.fr/webservices/ssodnet/api/ssocard/{}"
MAG_LIMIT = 18.0            # an S50's; an image's own is limit_of(sol), from its telescope's aperture
VERSION = 1
CREDIT = "IMCCE SkyBoT / SsODNet; stars ESA/Gaia/DPAC"

AU_KM = 149_597_870.7
EARTH_RADIUS_AU = 6378.137 / AU_KM
BIN = 2                             # subs are binned 2x2 (one Bayer cell, 4.6"/px) before anything else
_DEFAULT = telescopes.default()     # the profile whose pixel and focal length a sub without XPIXSZ, FOCALLEN has
PIXEL_UM, FOCAL_MM = _DEFAULT.pixel_um, _DEFAULT.focal_mm


def limit_of(sol: dict) -> float:
    """The faintest V a night's stack through the solved image's telescope shows (telescopes.limit_mag)."""
    from .platesolve import scope_of
    return telescopes.limit_mag(scope_of(sol))


def binned_scale(pixel_um: float = PIXEL_UM, focal_mm: float = FOCAL_MM) -> float:
    """Arcsec per binned pixel: 4.6 on the S50 Pro, 7.5 on the S30 Pro (160 mm)."""
    return BIN * pixel_um / (focal_mm * 1000) * telescopes.ARCSEC_PER_RAD


SCALE = binned_scale()              # the default telescope's, when a sub's header doesn't say
STAMP_ARCSEC = 2.0 * 60             # margin around a track in the stamps
MASK_PX = 2.5                       # binned px: the body's disc, left out of the stars-only image


class AsteroidError(RuntimeError):
    """Something to say in plain words."""


# --- the night's subs -----------------------------------------------------------------------

@dataclass
class Frame:
    path: Path
    mid: datetime               # mid-exposure, UTC
    exp: float
    ra: float                   # where the scope pointed (FITS RA/DEC), a start for the star match
    dec: float
    lat: float
    lon: float
    scale: float = SCALE        # arcsec per binned pixel, from the sub's XPIXSZ and FOCALLEN

    @property
    def jd(self) -> float:
        return julian(self.mid)


def julian(t: datetime) -> float:
    return t.timestamp() / 86400.0 + 2440587.5


def _local_tz(lat: float | None = None, lon: float | None = None):
    """The clock at a place: its site's (default_site's with no position), the one there, else locations.yaml's."""
    from zoneinfo import ZoneInfo

    from ..core.sites import load_locations, zone_at
    from .build import load_config
    from .scan import nearest_site
    try:
        loc, cfg = load_locations(), load_config()
        key = nearest_site(lat, lon, {k: {"lat": s.lat, "lon": s.lon} for k, s in loc.sites.items()},
                           float(cfg["site_radius_km"])) if lat and lon else cfg.get("default_site")
        return ZoneInfo(loc.sites[key].timezone if key in loc.sites else
                        (zone_at(float(lat), float(lon)) if lat and lon else "") or loc.timezone)
    except Exception:  # noqa: BLE001 - no locations.yaml: UTC, as the Seestar writes
        return timezone.utc


def own_tz(lat: float, lon: float):
    """The time zone of the site at a place, when it isn't locations.yaml's; else None."""
    from ..core.sites import load_locations
    try:
        zone = _local_tz(lat, lon)
        return zone if str(zone) != load_locations().timezone else None
    except Exception:  # noqa: BLE001 - no locations.yaml
        return None


def night_frames(target: str, night: date, raw_dir: Path, cutoff_hour: int) -> list[Frame]:
    """Every sub of one target and night still on disk, in time order, with its mid-exposure time (UTC)."""
    from astropy.io import fits

    from .scan import scan_raw
    from .stacks import night_of

    raw = scan_raw(raw_dir) if raw_dir.is_dir() else {}
    t = raw.get(target)
    if t is None:
        raise AsteroidError(f"No subs of {target} in {raw_dir}.")
    out = []
    for (kind, _), it in t.items.items():
        if kind != "sub" or "fit" not in it.files or night_of(it.ts, cutoff_hour) != night:
            continue
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            h = fits.getheader(it.files["fit"])
        exp = float(h.get("EXPTIME") or it.exp or 0)
        start = datetime.fromisoformat(str(h["DATE-OBS"]))
        if str(h.get("ORIGIN") or "").strip().upper() == "DWARFLAB":
            # a Dwarf's DATE-OBS is the end of the exposure, on the local clock (its site's time zone)
            start = (start - timedelta(seconds=exp)).replace(
                tzinfo=_local_tz(h.get("SITELAT"), h.get("SITELONG"))).astimezone(timezone.utc)
        else:
            start = start.replace(tzinfo=timezone.utc)
        out.append(Frame(it.files["fit"], start + timedelta(seconds=exp / 2), exp, float(h["RA"]), float(h["DEC"]),
                         float(h.get("SITELAT") or 0), float(h.get("SITELONG") or 0),
                         binned_scale(float(h.get("XPIXSZ") or PIXEL_UM), float(h.get("FOCALLEN") or FOCAL_MM))))
    return sorted(out, key=lambda f: f.mid)


# --- SkyBoT ---------------------------------------------------------------------------------

def _get(url: str, timeout: float = 180):
    req = urllib.request.Request(url, headers={"User-Agent": "photonlog"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
    return json.loads(body) if body.strip() else None        # SkyBoT answers an empty cone with 204, no body


def _sexagesimal(s: str, hours: bool) -> float:
    sign = -1.0 if s.strip().startswith("-") else 1.0
    a, b, c = (abs(float(x)) for x in s.split())
    return sign * (a + b / 60 + c / 3600) * (15 if hours else 1)


def skybot(ra: float, dec: float, radius_deg: float, jd: float) -> list[dict]:
    """The known bodies inside a cone at one instant, as seen from the Earth's centre."""
    q = {"-ep": f"{jd:.6f}", "-ra": f"{ra:.6f}", "-dec": f"{dec:.6f}", "-rd": f"{radius_deg:.4f}",
         "-mime": "json", "-output": "all", "-loc": "500", "-filter": "0", "-objFilter": "111",
         "-refsys": "EQJ2000", "-from": "PhotonLog"}
    try:
        rows = _get(SKYBOT + "?" + urllib.parse.urlencode(q))
    except urllib.error.HTTPError as e:
        if e.code == 404:           # nothing in the cone is also a 404 with an empty body
            return []
        raise AsteroidError(f"Couldn't ask IMCCE's SkyBoT which asteroids were there ({e}).") from e
    except (OSError, ValueError) as e:
        raise AsteroidError(f"Couldn't ask IMCCE's SkyBoT which asteroids were there ({e}).") from e
    out = []
    for r in rows if isinstance(rows, list) else []:
        out.append({
            "name": r["Name"], "number": r.get("Num"), "class": r["Class"],
            "ra": _sexagesimal(r["RA (hms)"], True), "dec": _sexagesimal(r["DEC (dms)"], False),
            "mag": r.get("VMag (mag)"), "err_arcsec": r.get("Err (arcsec)"),
            "rate_ra": r.get("dRA (arcsec/h)"), "rate_dec": r.get("dDEC (arcsec/h)"),    # dRA is dRA·cos(dec)
            "dg_au": r.get("dg (ua)"), "dh_au": r.get("dh (ua)"), "phase": r.get("Phase (deg)"),
        })
    return out


def card(name: str, number) -> dict:
    """Diameter (km), absolute magnitude H and albedo from IMCCE's ssoCard, None where it has none."""
    key = str(number) if number else name.replace(" ", "_")
    try:
        c = _get(SSOCARD.format(urllib.parse.quote(key)), timeout=60)
    except (OSError, ValueError):
        return {}
    if not isinstance(c, dict):
        return {}
    par = c.get("parameters") or {}
    phys, dyn = par.get("physical") or {}, par.get("dynamical") or {}
    value = lambda d: (d or {}).get("value") if isinstance(d, dict) else None     # noqa: E731
    h = value((phys.get("absolute_magnitude") or {}).get("H"))
    d_km, albedo = value(phys.get("diameter")), value(phys.get("albedo"))
    out = {"diameter_km": d_km, "diameter_estimated": False, "albedo": albedo, "H": h,
           "a_au": value((dyn.get("orbital_elements") or {}).get("semi_major_axis")),
           "family": (dyn.get("family") or {}).get("family_name")}
    if d_km is None and h is not None:      # from its brightness, for a typical albedo of 0.15
        out.update(diameter_km=round(1329 / math.sqrt(0.15) * 10 ** (-h / 5), 2), diameter_estimated=True)
    return out


# --- where an asteroid was, from where the scope stood -------------------------------------

def _observer(lat: float, lon: float, t: datetime) -> np.ndarray:
    """The observer's offset from the Earth's centre in AU, equatorial axes (precession ignored: a 5″
    parallax correction doesn't need it)."""
    jd = julian(t)
    gmst = math.radians((280.46061837 + 360.98564736629 * (jd - 2451545.0)) % 360)
    lst, la = gmst + math.radians(lon), math.radians(lat)
    return EARTH_RADIUS_AU * np.array([math.cos(la) * math.cos(lst), math.cos(la) * math.sin(lst), math.sin(la)])


def topocentric(ra: float, dec: float, dg_au: float, obs: np.ndarray) -> tuple[float, float]:
    r, d = math.radians(ra), math.radians(dec)
    v = dg_au * np.array([math.cos(d) * math.cos(r), math.cos(d) * math.sin(r), math.sin(d)]) - obs
    return math.degrees(math.atan2(v[1], v[0])) % 360, math.degrees(math.asin(v[2] / np.linalg.norm(v)))


def position(obj: dict, t: datetime, lat: float, lon: float) -> tuple[float, float]:
    """RA/Dec (deg) of a body at one instant from the site: SkyBoT's geocentric places interpolated in time,
    then moved by the parallax (a few arcseconds for a main-belt asteroid, a lot for a near-Earth one)."""
    return topocentric(*geocentric(obj, t), _observer(lat, lon, t))


def geocentric(obj: dict, t: datetime) -> tuple[float, float, float]:
    """RA, Dec (deg) and distance (AU) from the Earth's centre at one instant, SkyBoT's places interpolated."""
    jd = julian(t)
    tr = obj["track"]                                   # [[jd, ra, dec, dg], …] in time order
    i = min(max(int(np.searchsorted([p[0] for p in tr], jd)) - 1, 0), len(tr) - 2)
    (j0, r0, d0, g0), (j1, r1, d1, g1) = tr[i], tr[i + 1]
    f = (jd - j0) / (j1 - j0)
    dr = ((r1 - r0 + 180) % 360) - 180
    return r0 + f * dr, d0 + f * (d1 - d0), g0 + f * (g1 - g0)


# --- asking once a night -------------------------------------------------------------------

def _field(sol: dict, frames: list[Frame]) -> tuple[float, float, float]:
    """Centre and radius (deg) of a cone holding the solved image and every sub's pointing."""
    c = sol["center"]
    half_diag = math.hypot(*sol["fov_arcmin"]) / 120
    from .platesolve import _separation
    drift = max((float(_separation(c["ra"], c["dec"], f.ra, f.dec)) for f in frames), default=0.0)
    return c["ra"], c["dec"], half_diag + min(drift, 1.0) + 0.05


def _inside(sol: dict, ra, dec, margin_px: float = 0) -> bool:
    from .platesolve import sky_to_image
    x, y = sky_to_image(sol, ra, dec)
    return bool(np.any((x >= -margin_px) & (x < sol["width"] + margin_px) & (y >= -margin_px) & (y < sol["height"] + margin_px)))


def lookup(target: str, night: date, sol: dict, frames: list[Frame], image_stem: str, refresh: bool = False,
           log=print) -> dict:
    """Which known bodies were in the field that night (asked of SkyBoT at the night's first, middle and last
    sub), kept in cache/asteroids/<target>_<night>.json. Bodies brighter than limit_of(sol) get their size."""
    path = ASTEROIDS_DIR / f"{target}_{night.isoformat()}.json"
    if path.exists() and not refresh:
        kept = json.loads(path.read_text(encoding="utf-8"))
        if kept.get("v") == VERSION and kept.get("image") == image_stem:
            return kept
    if not frames:
        raise AsteroidError(f"No subs of {target} on the night of {night}.")
    ra, dec, radius = _field(sol, frames)
    epochs = sorted({frames[0].jd, frames[len(frames) // 2].jd, frames[-1].jd})
    seen: dict[str, dict] = {}
    for jd in epochs:
        log(f"asteroids: asking SkyBoT for {radius:.2f} deg around {target} at JD {jd:.4f}")
        for r in skybot(ra, dec, radius, jd):
            o = seen.setdefault(r["name"], {k: r[k] for k in ("name", "number", "class")} | {"at": {}})
            o["at"][jd] = r

    objects, fainter, limit = [], 0, limit_of(sol)
    for o in seen.values():
        mags = [r["mag"] for r in o["at"].values() if r["mag"] is not None]
        mag = min(mags) if mags else None
        if mag is None or mag > limit:
            fainter += 1
            continue
        # every epoch gets a place: one SkyBoT didn't list (outside the cone then) is extrapolated with the rates
        track = []
        for jd in epochs:
            r = o["at"].get(jd)
            if r is None:
                jn = min(o["at"], key=lambda j: abs(j - jd))
                near = o["at"][jn]
                hours = (jd - jn) * 24
                r = dict(near, dec=near["dec"] + near["rate_dec"] * hours / 3600,
                         ra=near["ra"] + near["rate_ra"] * hours / 3600 / math.cos(math.radians(near["dec"])))
            track.append([jd, r["ra"], r["dec"], r["dg_au"]])
        if not any(_inside(sol, p[1], p[2]) for p in track):     # in the cone, not in the picture
            continue
        last = o["at"][max(o["at"])]
        objects.append({
            "name": o["name"], "number": o["number"], "class": o["class"], "mag": mag,
            "rate_arcsec_h": round(math.hypot(last["rate_ra"] or 0, last["rate_dec"] or 0), 2),
            "dg_au": last["dg_au"], "dh_au": last["dh_au"], "phase": last["phase"],
            "err_arcsec": last["err_arcsec"], "track": track,
        })
    for o in objects:
        o.update(card(o["name"], o["number"]))
    objects.sort(key=lambda o: o["mag"])
    out = {"v": VERSION, "target": target, "night": night.isoformat(), "image": image_stem,
           "asked": datetime.now().isoformat(timespec="seconds"), "limit": limit,
           "cone": {"ra": ra, "dec": dec, "radius_deg": round(radius, 4)}, "epochs": epochs,
           "known_in_cone": len(seen), "fainter": fainter, "objects": objects,
           "site": [frames[0].lat, frames[0].lon],
           "frames": [{"file": f.path.name, "mid": f.mid.isoformat(), "exp": f.exp} for f in frames]}
    ASTEROIDS_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(out, indent=1), encoding="utf-8")
    tmp.replace(path)
    return out


# --- each sub's own map of the sky ---------------------------------------------------------

def _tangent(ra, dec, ra0: float, dec0: float) -> tuple[np.ndarray, np.ndarray]:
    """Gnomonic projection about (ra0, dec0): xi (east) and eta (north) in arcseconds."""
    r, d = np.radians(np.asarray(ra, float)), np.radians(np.asarray(dec, float))
    r0, d0 = math.radians(ra0), math.radians(dec0)
    cos_c = np.sin(d0) * np.sin(d) + np.cos(d0) * np.cos(d) * np.cos(r - r0)
    xi = np.cos(d) * np.sin(r - r0) / cos_c
    eta = (np.cos(d0) * np.sin(d) - np.sin(d0) * np.cos(d) * np.cos(r - r0)) / cos_c
    return np.degrees(xi) * 3600, np.degrees(eta) * 3600


def _load(path: Path) -> np.ndarray:
    """A sub binned 2x2 (one Bayer cell: red, two greens and blue together), float32."""
    from astropy.io import fits

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        a = fits.getdata(path).astype(np.float32)
    h, w = a.shape[0] // BIN * BIN, a.shape[1] // BIN * BIN
    return a[:h, :w].reshape(h // BIN, BIN, w // BIN, BIN).sum(axis=(1, 3))


def _background(img: np.ndarray) -> np.ndarray:
    import cv2

    h, w = img.shape
    small = cv2.resize(img, (max(w // 32, 8), max(h // 32, 8)), interpolation=cv2.INTER_AREA)
    return cv2.resize(cv2.medianBlur(small, 5), (w, h), interpolation=cv2.INTER_LINEAR)


def _sigma(a: np.ndarray) -> float:
    s = a[::3, ::3].ravel()
    return float(1.4826 * np.median(np.abs(s - np.median(s)))) or 1.0


def _stars(res: np.ndarray, sigma: float, top: int = 250) -> np.ndarray:
    """(x, y, flux, peak) of the brightest stars, flux-weighted centroids, brightest first."""
    import cv2

    sm = cv2.GaussianBlur(res, (0, 0), 1.0)
    mask = (sm > 5 * _sigma(sm)).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if n < 2:
        return np.zeros((0, 4))
    # only the stars' own pixels (a few per cent of the frame) are summed: the rest add nothing
    ys, xs = np.nonzero(lab)
    lab, v = lab[ys, xs], res[ys, xs]
    w = np.clip(v, 0, None)
    f = np.bincount(lab, weights=w, minlength=n)
    x = np.bincount(lab, weights=w * xs, minlength=n) / np.maximum(f, 1e-9)
    y = np.bincount(lab, weights=w * ys, minlength=n) / np.maximum(f, 1e-9)
    peak = np.zeros(n)
    order = np.lexsort((v, lab))                    # by star, brightest pixel last: that one is its peak
    last = np.r_[lab[order][1:] != lab[order][:-1], True]
    peak[lab[order][last]] = v[order][last]
    ok = (stats[:, cv2.CC_STAT_AREA] >= 2) & (stats[:, cv2.CC_STAT_AREA] <= 600)
    ok[0] = False
    idx = np.flatnonzero(ok)
    idx = idx[np.argsort(-f[idx])][:top]
    return np.column_stack([x[idx], y[idx], f[idx], peak[idx]])


def _vote(det: np.ndarray, cat: np.ndarray, theta: float, scale: float, flip: int, centre: np.ndarray,
          tol: float = 4.0, reach: float = 500.0) -> tuple[int, np.ndarray]:
    """How many detected stars land on catalogue stars under one rotation/scale/parity, and the shift that
    does it: every (star, catalogue star) pair votes for the shift between them."""
    c, s = math.cos(theta), math.sin(theta)
    px = scale * np.column_stack([flip * cat[:, 0], cat[:, 1]]) @ np.array([[c, s], [-s, c]]) + centre
    d = (det[:, None, :2] - px[None, :, :]).reshape(-1, 2)
    d = d[(np.abs(d) < reach).all(axis=1)]
    nb = int(2 * reach / tol) + 1
    q = ((d + reach) / tol).astype(int)
    h = np.bincount(q[:, 0] * nb + q[:, 1], minlength=nb * nb).reshape(nb, nb)
    h2 = h[:-1, :-1] + h[1:, :-1] + h[:-1, 1:] + h[1:, 1:]             # a match on a bin edge still counts
    i, j = np.unravel_index(int(np.argmax(h2)), h2.shape)
    return int(h2[i, j]), np.array([(i + 1) * tol - reach, (j + 1) * tol - reach])


def _fit(det: np.ndarray, cat: np.ndarray, guess, tol: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Affine map tangent-plane arcsec -> pixel from the pairs a guess (a function xi,eta -> x,y) brings
    within tol pixels. Returns (A 2x3, matched det index, matched cat index)."""
    px = guess(cat[:, :2])
    dist = np.hypot(det[:, None, 0] - px[None, :, 0], det[:, None, 1] - px[None, :, 1])
    j = np.argmin(dist, axis=0)                                         # nearest star for each catalogue star
    ok = dist[j, np.arange(len(cat))] < tol
    ci, di = np.flatnonzero(ok), j[ok]
    _, first = np.unique(di, return_index=True)                         # one catalogue star per detected star
    ci, di = ci[first], di[first]
    if len(ci) < 6:
        raise AsteroidError("too few stars matched")
    m = np.column_stack([cat[ci, :2], np.ones(len(ci))])
    a, *_ = np.linalg.lstsq(m, det[di, :2], rcond=None)
    return a.T, di, ci


@dataclass
class SkyMap:
    a: np.ndarray               # 2x3: (xi, eta, 1) arcsec -> (x, y) binned pixel
    matched: int
    rms_px: float
    zp: float | None            # G magnitude of a star of flux 1 (ADU, binned) in this sub
    prior: tuple                # (theta, scale, flip) of the vote, the next sub's starting point

    def pixel(self, xi, eta) -> np.ndarray:
        return np.column_stack([np.atleast_1d(xi), np.atleast_1d(eta), np.ones(np.size(xi))]) @ self.a.T


def sky_map(img: np.ndarray, cat: np.ndarray, pointing: tuple[float, float], prior: tuple | None = None,
            scale: float = SCALE) -> SkyMap:
    """Match a binned sub's stars to Gaia's (cat: xi, eta, G on the night's tangent plane) and fit its map.
    Without a prior every rotation, both parities and ±7 % around the nominal scale are tried."""
    bg = _background(img)
    res = img - bg
    det = _stars(res, _sigma(res))
    if len(det) < 15:
        raise AsteroidError("too few stars (cloud?)")
    centre = np.array([img.shape[1] / 2, img.shape[0] / 2])
    bright = cat[np.argsort(cat[:, 2])]
    nominal = 1 / scale                                                 # pixels per arcsec
    # the scope's own pointing puts the catalogue near the right place; the vote finds the rest
    shifted = bright.copy()
    shifted[:, :2] -= np.array(pointing)
    near = shifted[np.hypot(shifted[:, 0], shifted[:, 1]) < 0.55 * math.hypot(*img.shape) / nominal]
    use_cat, use_det = near[:120], det[:50]
    if prior is None:
        trials = [(math.radians(t), nominal * k, f) for f in (1, -1) for k in np.arange(0.93, 1.071, 0.01)
                  for t in range(0, 360, 1)]
    else:
        th, sc, f = prior
        trials = [(th + math.radians(dt), sc, f) for dt in np.arange(-4, 4.01, 0.5)]
    best = max(((_vote(use_det, use_cat, *t, centre), t) for t in trials), key=lambda v: v[0][0])
    (votes, shift), (th, sc, f) = best
    if votes < 8:
        raise AsteroidError("stars didn't match the catalogue")
    c, s = math.cos(th), math.sin(th)
    rot = np.array([[c, s], [-s, c]])
    first = lambda xy: sc * np.column_stack([f * (xy[:, 0] - pointing[0]), xy[:, 1] - pointing[1]]) @ rot + centre + shift  # noqa: E731
    a, _, _ = _fit(det[:80], bright[:200], first, 6.0)
    for tol, n_cat in ((3.0, 400), (2.0, 800)):
        a, di, ci = _fit(det, bright[:n_cat], lambda xy, a=a: np.column_stack([xy, np.ones(len(xy))]) @ a.T, tol)
    pred = np.column_stack([bright[ci, :2], np.ones(len(ci))]) @ a.T
    rms = float(np.sqrt(np.mean(np.sum((pred - det[di, :2]) ** 2, axis=1))))
    sat = 0.8 * BIN * BIN * 65535 - np.median(bg)
    good = det[di, 3] < sat
    zp = float(np.median(bright[ci[good], 2] + 2.5 * np.log10(det[di[good], 2]))) if good.sum() >= 5 else None
    return SkyMap(a, len(di), rms, zp, (th, sc, f))


# --- looking for them in the subs ----------------------------------------------------------

def _clipped_mean(stack: np.ndarray, k: float = 3.0) -> np.ndarray:
    """Mean along the first axis without the values more than k sigma from the median; NaNs left out."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        med = np.nanmedian(stack, axis=0)
        mad = 1.4826 * np.nanmedian(np.abs(stack - med), axis=0) + 1e-6
    keep = np.abs(stack - med) <= k * mad              # False for NaN
    return np.nan_to_num(np.where(keep, stack, 0).sum(axis=0) / np.maximum(keep.sum(axis=0), 1))


def _measure(img: np.ndarray, at: np.ndarray, search_px: float, r_ap: float = 2.5) -> dict:
    """The brightest point within search_px of `at`: its offset, flux in an aperture and signal to noise."""
    import cv2

    ys, xs = np.indices(img.shape)
    sm = cv2.GaussianBlur(img, (0, 0), 1.0)
    near = np.hypot(xs - at[0], ys - at[1]) <= search_px
    far = np.hypot(xs - at[0], ys - at[1]) > search_px + 3 * r_ap
    noise = _sigma(np.where(far, img, np.median(img[far])))
    i = int(np.argmax(np.where(near, sm, -np.inf)))
    py, px = divmod(i, img.shape[1])
    ap = np.hypot(xs - px, ys - py) <= r_ap
    w = np.clip(img, 0, None) * ap
    cx, cy = (float((w * xs).sum() / max(w.sum(), 1e-9)), float((w * ys).sum() / max(w.sum(), 1e-9)))
    flux = float(img[ap].sum() - np.median(img[far]) * ap.sum())
    return {"x": cx, "y": cy, "flux": flux, "snr": flux / (noise * math.sqrt(ap.sum())),
            "offset_px": float(math.hypot(cx - at[0], cy - at[1]))}


def confirm(found: dict, sol: dict, frames: list[Frame], max_frames: int = 400, keep_stamps: bool = False,
            log=print, progress=None) -> dict:
    """Look for every bright body of `found` (see lookup) in the subs: each chosen sub is matched to Gaia,
    cut around each track, and the cut-outs are added once on the stars and once along the body's motion.
    Adds to each object: subs used, signal to noise at the predicted place, the miss, a rough magnitude
    and `seen`: "yes", "faint" (a weak point, worth a look), "no", or None (too few subs to say). keep_stamps leaves the cut-outs on the objects (numpy arrays, not saved); progress(done, total) is called after each sub."""
    import cv2

    from . import gaia

    objs = found["objects"]
    if not objs:                                      # nothing bright enough: nothing to look for
        found["checked"] = datetime.now().isoformat(timespec="seconds")
        return found
    ra0, dec0 = found["cone"]["ra"], found["cone"]["dec"]
    stem = found["image"]
    stars = np.array([s[:3] for s in gaia.stars(sol, stem)], float)
    cat = np.column_stack([*_tangent(stars[:, 0], stars[:, 1], ra0, dec0), stars[:, 2]])
    cat = cat[cat[:, 2] < 15.5]

    chosen = [frames[i] for i in sorted({round(i) for i in np.linspace(0, len(frames) - 1, max_frames)})]
    s = chosen[0].scale                                               # grid: arcsec per pixel, north up
    t_ref = chosen[len(chosen) // 2].mid
    for o in objs:
        pts = [_tangent(*position(o, f.mid, f.lat, f.lon), ra0, dec0) for f in chosen]
        o["_xy"] = np.array([[float(x), float(y)] for x, y in pts])           # xi, eta per chosen sub
        ref = _tangent(*position(o, t_ref, chosen[0].lat, chosen[0].lon), ra0, dec0)
        lo, hi = o["_xy"].min(axis=0) - STAMP_ARCSEC, o["_xy"].max(axis=0) + STAMP_ARCSEC
        o["_box"] = (hi[0], hi[1])                                       # xi_max, eta_max: grid (0, 0)
        o["_size"] = (int((hi[0] - lo[0]) / s) + 1, int((hi[1] - lo[1]) / s) + 1)
        o["_ref"] = np.array([(hi[0] - float(ref[0])) / s, (hi[1] - float(ref[1])) / s])
        o["_stamps"], o["_shift"] = [], []

    prior, zps, maps = None, [], {}
    for k, f in enumerate(chosen):
        try:
            img = _load(f.path)
            pointing = tuple(float(v) for v in _tangent(f.ra, f.dec, ra0, dec0))
            m = sky_map(img, cat, pointing, prior, f.scale)
        except AsteroidError as e:
            log(f"asteroids: {f.path.name}: {e}")
            continue
        prior = m.prior
        maps[f.path.name] = {"a": [round(float(v), 6) for v in m.a.ravel()], "zp": m.zp, "stars": m.matched,
                             "rms_px": round(m.rms_px, 3)}
        if m.zp is None:
            continue
        zps.append(m.zp)
        res = img - _background(img)
        for o in objs:
            xi_max, eta_max = o["_box"]
            g = np.array([[-s, 0, xi_max], [0, -s, eta_max], [0, 0, 1]])
            warp = m.a @ g                                                # grid (u, v, 1) -> sub pixel
            x, y = m.pixel(*o["_xy"][k])[0]
            if not (0 <= x < img.shape[1] and 0 <= y < img.shape[0]):
                continue                                                  # off this sub
            st = cv2.warpAffine(res, warp, o["_size"], flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                                borderMode=cv2.BORDER_CONSTANT, borderValue=np.nan)
            u, v = (xi_max - o["_xy"][k][0]) / s, (eta_max - o["_xy"][k][1]) / s
            o["_stamps"].append((st, m.zp, (u, v)))
            o["_shift"].append((o["_ref"][0] - u, o["_ref"][1] - v))
        log(f"asteroids: {k + 1}/{len(chosen)} {f.path.name}: {m.matched} stars, {m.rms_px:.2f} px")
        if progress:
            progress(k + 1, len(chosen))

    zp0 = float(np.median(zps)) if zps else 0.0
    for o in objs:
        stamps = o.pop("_stamps")
        shifts = o.pop("_shift")
        o["subs_used"] = len(stamps)
        if len(stamps) < 5:
            o["seen"] = None                                              # not enough subs to say
            continue
        cube = np.array([st * 10 ** (0.4 * (zp0 - zp)) for st, zp, _ in stamps])
        # the stars alone: each sub without the body (a disc where it was then), so a slow one isn't half
        # in it and subtracted from itself
        ys, xs = np.indices(cube.shape[1:])
        without = cube.copy()
        for c, (_, _, (u, v)) in zip(without, stamps):
            c[np.hypot(xs - u, ys - v) <= MASK_PX] = np.nan
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            static = np.nanmedian(without, axis=0)
        static = np.where(np.isnan(static), np.nanmedian(cube, axis=0), static)
        static = np.nan_to_num(static)
        # what's left of a bright star after subtraction would pile up along the track too: left out
        bright = cv2.dilate((static > 10 * _sigma(static)).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        moved = np.array([cv2.warpAffine(np.where(bright, np.nan, c - static), np.float32([[1, 0, du], [0, 1, dv]]),
                                         o["_size"], flags=cv2.INTER_LINEAR, borderValue=np.nan)
                          for c, (du, dv) in zip(cube, shifts)])
        tracked = _clipped_mean(moved)
        span = float(np.hypot(*(o["_xy"][-1] - o["_xy"][0]))) / s            # px moved over the chosen subs
        search = max(2.5, 3 * float(o.get("err_arcsec") or 0) / s)
        meas = _measure(tracked, o["_ref"], search)
        o["confirm"] = {
            "snr": round(meas["snr"], 1), "miss_arcsec": round(meas["offset_px"] * s, 1),
            "moved_px": round(span, 1), "scale_arcsec": round(s, 3),
            "mag_measured": round(zp0 - 2.5 * math.log10(meas["flux"]), 1) if meas["flux"] > 0 else None,
        }
        hit = meas["offset_px"] <= search and span >= 2               # a body that hardly moved can't be told from a star
        o["seen"] = "yes" if hit and meas["snr"] >= 8 else "faint" if hit and meas["snr"] >= 5 else "no"
        if keep_stamps:
            o["_static"], o["_tracked"], o["_cube"] = static, tracked, cube
            o["_uv"] = [uv for _, _, uv in stamps]
        for key in ("_xy", "_box", "_size", "_ref") if not keep_stamps else ():
            o.pop(key, None)
    found["maps"] = {"tangent": [ra0, dec0], "bin": BIN, "subs": maps}
    found["checked"] = datetime.now().isoformat(timespec="seconds")
    return found


def save(found: dict) -> Path:
    path = ASTEROIDS_DIR / f"{found['target']}_{found['night']}.json"
    keep = {**found, "objects": [{k: v for k, v in o.items() if not k.startswith("_")} for o in found["objects"]]}
    ASTEROIDS_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(keep, indent=1), encoding="utf-8")
    tmp.replace(path)
    return path


def find(target: str, night: date, image_stem: str | None = None, refresh: bool = False, log=print,
         progress=None) -> dict:
    """Both steps for one target and night, from the settings in config/library.yaml: the bodies SkyBoT
    knows in the plate-solved field (the target's newest solve unless image_stem says which), then the
    subs checked for the bright ones. Kept in cache/asteroids/ (whichever image of the target asked first:
    another one only changes where the lines are drawn); asked again only with refresh."""
    from .build import _resolve, load_config

    cfg = load_config()
    raw_dir, cutoff = _resolve(cfg["raw_dir"]), int(cfg["night_cutoff_hour"])
    sol, stem = solve_for(target, image_stem)
    path = ASTEROIDS_DIR / f"{target}_{night.isoformat()}.json"
    if path.exists() and not refresh:
        kept = json.loads(path.read_text(encoding="utf-8"))
        if kept.get("v") == VERSION and "checked" in kept:
            return kept
    frames = night_frames(target, night, raw_dir, cutoff)
    found = lookup(target, night, sol, frames, stem, refresh=refresh, log=log)
    found = confirm(found, sol, frames, log=log, progress=progress)
    save(found)
    return found


def solve_for(target: str, image_stem: str | None = None) -> tuple[dict, str]:
    """(solution, image stem) of the target's plate-solved image: the one named, else the newest solve."""
    from .platesolve import SOLVES_DIR
    from .scan import norm

    best = None
    for p in SOLVES_DIR.glob("*.json"):
        if p.name.startswith("_"):
            continue
        sol = json.loads(p.read_text(encoding="utf-8"))
        stem = Path(p.name[: -len(".json")]).stem
        if norm(str(sol.get("target") or "")) != target or (image_stem and stem != image_stem):
            continue
        if best is None or sol.get("solved", "") > best[0].get("solved", ""):
            best = (sol, stem)
    if best is None:
        raise AsteroidError(f"{target} has no plate-solved image (Plate solving in its window).")
    return best


# --- for the page: the nights in an image, its bodies drawn on it ---------------------------

def kind_of(cls: str | None) -> str:
    """SkyBoT's class ("MB>Middle", "NEA>Apollo", "Comet>…") reduced to its family: MB, NEA, Mars-Crosser,
    Hungaria, Trojan, Centaur, KBO, Comet, or "" when it says nothing."""
    return (cls or "").split(">")[0]


def image_nights(frame: str) -> tuple[dict, dict, list[date]]:
    """(target, version, nights) of a processed image (its path as data.json has it): the nights its stacks
    took subs from, else the target's nights up to the image's date."""
    from .crops import _data

    data = _data()
    for t in data["targets"]:
        v = None if t.get("crop") else next((v for v in t["versions"] if v.get("path") == frame), None)
        if v:
            break
    else:
        raise AsteroidError("This image isn't in the library: press Rescan.")
    keys = set((v.get("stack") or {}).get("keys") or [])
    nights = {n["date"] for s in t.get("stacks") or [] if s["key"] in keys for n in s["nights"] if n.get("frames")}
    if not nights:
        nights = {s["date"] for s in data.get("sessions") or []
                  if s["target"] == t["key"] and s.get("frames") and s["date"] <= (v.get("date") or "9999")}
    return t, v, [date.fromisoformat(n) for n in sorted(nights)]


def _kept(target: str, night: date) -> dict | None:
    """A night already looked at (asked and checked), else None."""
    path = ASTEROIDS_DIR / f"{target}_{night.isoformat()}.json"
    if not path.exists():
        return None
    kept = json.loads(path.read_text(encoding="utf-8"))
    return kept if kept.get("v") == VERSION and "checked" in kept else None


def track(o: dict, kept: dict, n: int = 60) -> tuple[list[datetime], list[tuple[float, float]]]:
    """Up to n (time, (ra, dec)) along a body's way across the night's subs, the first and last sub included."""
    mids = [datetime.fromisoformat(f["mid"]) for f in kept["frames"]]
    times = [mids[i] for i in sorted({round(i) for i in np.linspace(0, len(mids) - 1, min(n, len(mids)))})]
    lat, lon = kept.get("site") or (None, None)
    if lat is None:                       # kept before the site was: as the Earth's centre sees it
        return times, [geocentric(o, t)[:2] for t in times]
    return times, [position(o, t, lat, lon) for t in times]


def drawn(o: dict, kept: dict, sol: dict) -> dict:
    """One body as the page shows it: what it is, whether the subs showed it, and its way in the image's pixels."""
    from .platesolve import sky_to_image

    times, pts = track(o, kept)
    ra, dec = [p[0] for p in pts], [p[1] for p in pts]
    x, y = sky_to_image(sol, ra, dec)
    c = o.get("confirm") or {}
    keys = ("name", "number", "mag", "seen", "diameter_km", "diameter_estimated", "H", "albedo", "family", "a_au",
            "dg_au", "dh_au", "rate_arcsec_h")
    return {**{k: o.get(k) for k in keys}, "kind": kind_of(o.get("class")), "night": kept["night"],
            "snr": c.get("snr"), "mag_measured": c.get("mag_measured"), "subs": o.get("subs_used"),
            "start": times[0].isoformat(), "end": times[-1].isoformat(),
            "track": [[round(float(a), 1), round(float(b), 1)] for a, b in zip(x, y)], "inside": _inside(sol, ra, dec)}


SEEN_ORDER = {"yes": 0, "faint": 1, "no": 2, None: 3}


def of_image(frame: str) -> dict:
    """For Plate solving: every night in the image, looked at or not yet, and the bright bodies of those looked
    at, drawn on this image (whichever image of the target they were looked for with)."""
    from . import crops, platesolve

    sol = platesolve.load(crops._frame_path(frame))
    if sol is None:
        raise AsteroidError("Plate-solve this image first.")
    t, _, nights = image_nights(frame)
    rows, objects, limit = [], [], limit_of(sol)
    for n in nights:
        kept = _kept(t["key"], n)
        rows.append({"night": n.isoformat(), "done": kept is not None, "error": _errors.get((t["key"], n.isoformat())),
                     "known": kept["known_in_cone"] if kept else None, "bright": len(kept["objects"]) if kept else None,
                     "subs": len(kept["frames"]) if kept else None})
        if kept:
            # a night looked at before with a fainter limit (an S50's 18) keeps only what this telescope shows
            objects += [drawn(o, kept, sol) for o in kept["objects"] if o["mag"] <= limit]
    objects.sort(key=lambda o: (SEEN_ORDER.get(o["seen"], 3), o["mag"]))
    job = status()
    return {"target": t["key"], "nights": rows, "objects": objects, "limit": limit, "credit": CREDIT,
            "job": job if job.get("target") == t["key"] else {"running": False, "busy": job.get("running", False)}}


def best_of_image(frame: str) -> tuple[dict, dict] | None:
    """(body, its night's record) of the clearest body seen in an image's subs, for the video; None without one."""
    t, _, nights = image_nights(frame)
    best = None
    for n in nights:
        for o in (_kept(t["key"], n) or {}).get("objects") or []:
            if o.get("seen") == "yes" and (best is None or o["confirm"]["snr"] > best[0]["confirm"]["snr"]):
                best = (o, _kept(t["key"], n))
    return best


def seen_of_image(frame: str) -> list[tuple[dict, dict]]:
    """(body, its night's record) of every body seen in an image's subs, each once (its clearest night), in time
    order: the asteroid video's Solar System part (video/solar.py)."""
    t, _, nights = image_nights(frame)
    best: dict[str, tuple[dict, dict]] = {}
    for n in nights:
        kept = _kept(t["key"], n)
        for o in (kept or {}).get("objects") or []:
            k = str(o.get("number") or o["name"])
            if o.get("seen") == "yes" and (k not in best or o["confirm"]["snr"] > best[k][0]["confirm"]["snr"]):
                best[k] = (o, kept)
    return sorted(best.values(), key=lambda b: b[1]["frames"][0]["mid"])


# --- looking in the background (the page's button) -------------------------------------------

_lock = threading.Lock()
_job: dict = {"running": False}
_errors: dict[tuple[str, str], str] = {}       # (target, night) -> why it couldn't be looked at


def status() -> dict:
    with _lock:
        return dict(_job)


def start(frame: str) -> dict:
    """Look at the image's nights not looked at yet, one after the other, in a thread of its own."""
    t, _, nights = image_nights(frame)
    todo = [n for n in nights if _kept(t["key"], n) is None]
    with _lock:
        if _job.get("running"):
            if _job.get("target") == t["key"]:
                return dict(_job)
            raise AsteroidError("Already looking for asteroids in another target's subs: try again when it ends.")
        _job.clear()
        _job.update(running=bool(todo), target=t["key"], nights=[n.isoformat() for n in todo], index=0, done=0, total=0)
    if todo:
        threading.Thread(target=_run, args=(t["key"], Path(frame).stem, todo), name="asteroids", daemon=True).start()
    return status()


def _run(target: str, stem: str, todo: list[date]) -> None:
    def progress(done: int, total: int) -> None:
        with _lock:
            _job.update(done=done, total=total)

    try:
        for i, n in enumerate(todo):
            with _lock:
                _job.update(index=i, night=n.isoformat(), done=0, total=0)
            try:
                find(target, n, stem, log=lambda s: None, progress=progress)
                _errors.pop((target, n.isoformat()), None)
            except (AsteroidError, OSError, ValueError) as e:
                _errors[(target, n.isoformat())] = str(e)
    except Exception as e:  # noqa: BLE001 - said on the page instead of lost in a thread
        traceback.print_exc()
        _errors[(target, todo[0].isoformat())] = f"{type(e).__name__}: {e}"
    finally:
        with _lock:
            _job["running"] = False


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="python -m photonlog.library.asteroids", description=__doc__.split("\n\n")[0])
    ap.add_argument("target", help="target key or folder name (M45, NGC 2419, …)")
    ap.add_argument("night", type=date.fromisoformat, help="the night's date (evening), YYYY-MM-DD")
    ap.add_argument("--image", help="the plate-solved image to use (file name without extension)")
    ap.add_argument("--refresh", action="store_true", help="ask SkyBoT and check the subs again")
    args = ap.parse_args(argv)
    from .scan import norm

    found = find(norm(args.target), args.night, args.image, args.refresh)
    print(f"{found['known_in_cone']} known bodies in the cone, {len(found['objects'])} brighter than V {found['limit']:g} "
          f"in the picture")
    for o in found["objects"]:
        c = o.get("confirm") or {}
        size = f"{o['diameter_km']:g} km" if o.get("diameter_km") else "size unknown"
        verdict = {"yes": "SEEN", "faint": "faint", "no": "not seen", None: "too few subs"}[o.get("seen")]
        print(f"  {o['name']:<16} V {o['mag']:<5} {o['rate_arcsec_h']:>6.1f}\"/h  {o['dg_au']:.2f} AU  {size:<12} "
              f"{verdict}" + (f"  (S/N {c['snr']}, {c['miss_arcsec']}\" off, V~{c['mag_measured']})" if c else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())

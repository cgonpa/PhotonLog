"""Plate-solve a finished image with Siril and list the catalog objects inside the frame.

Siril's own solver does the work: siril-cli loads the image, matches its stars against the online
NOMAD catalogue and saves a FITS copy carrying the solution (a WCS), which is read and thrown away.
It runs with a private copy of your Siril settings, so solving here never changes the focal length,
pixel size or anything else the Siril window remembers.

The solver needs a rough centre and pixel scale. The centre comes from the target the image belongs
to (data/objects.json, matched by file name). Finished Seestar images are usually drizzled 2×
(1.45 µm effective pixels) or not (2.9 µm); both are tried, the more likely one first.

Siril's findstar then counts the stars it detects in the picture, for the cards.

A solution is kept in data/solves/<image file name>.json. The objects in the frame are not stored:
they are looked up each time from Siril's annotation catalogues (Messier, NGC, IC, Sh2, LDN, the
same ones the Siril window draws circles for) and data/objects.json, so catalog additions show up.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import warnings
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import numpy as np

from ..core import telescopes
from ..core.paths import ROOT, remap
from .scan import CATALOG_RE, norm

SOLVES_DIR = ROOT / "data" / "solves"
PREVIEW_DIR = ROOT / "output" / "platesolve"
OBJECTS_PATH = ROOT / "data" / "objects.json"

SIRIL_PLACES = (
    r"C:\Program Files\Siril\bin\siril-cli.exe",
    "/Applications/Siril.app/Contents/MacOS/siril-cli",
    "/usr/bin/siril-cli",
    "/usr/local/bin/siril-cli",
)
# The focal lengths and pixels tried come from the telescope profiles (core/telescopes.py, with your own in
# config/telescopes.yaml): the default telescope's first, then each other's (the S30 Pro's 160 mm after the S50 Pro's 260).
DRIZZLE = {"native": 1, "drizzle 2×": 2, "drizzle 3×": 3}

# Siril's annotation catalogues (share/siril/catalogue/*.csv), in the order an object is named by
SIRIL_CATALOGUES = ("messier", "ngc", "ic", "sh2", "ldn")
WCS_KEY_RE = re.compile(r"^(CTYPE|CUNIT|CRPIX|CRVAL|CDELT|CROTA|PC\d|CD\d|[AB]P?_|LONPOLE|LATPOLE|EQUINOX|RADESYS)")
# findstar's answer: "Found 5034 Gaussian profile stars in image, channel #1 (FWHM 3.769279)"
STARS_RE = re.compile(r"\b(\d+)\b[^#]*\bstars?\b.*channel #\d")
# Siril's words when the catalogue server can't be reached; every online catalogue it has goes through VizieR
SERVER_DOWN_RE = re.compile(r"Server unreachable|unable to retrieve the remote catalogue", re.I)
HTTP_CODE_RE = re.compile(r"HTTP code (\d+)")


class SolveError(RuntimeError):
    pass


# --- Siril ---------------------------------------------------------------------------------

def find_siril(configured: str | None = None) -> Path:
    for c in (configured, shutil.which("siril-cli"), *SIRIL_PLACES):
        if c and Path(c).expanduser().is_file():
            return Path(c).expanduser()
    raise SolveError("siril-cli not found. Install Siril (siril.org) or set siril_cli in config/library.yaml.")


def siril_catalogue_dir(siril: Path) -> Path | None:
    """<install>/bin/siril-cli(.exe) -> <install>/share/siril/catalogue (Windows and Linux layouts)."""
    for d in (siril.parent.parent / "share" / "siril" / "catalogue",
              siril.parent.parent / "Resources" / "share" / "siril" / "catalogue"):
        if d.is_dir():
            return d
    return None


def _user_settings() -> Path | None:
    """The Siril window's own settings file, copied for each run so the solver uses the same catalogue."""
    from ..core.platform import siril_settings_dir
    from .build import _resolve, load_config

    configured = load_config().get("siril_settings")
    base = siril_settings_dir(_resolve(configured) if configured else None)
    found = sorted(base.glob("config*.ini")) if base.is_dir() else []
    return found[-1] if found else None


def _siril_run(siril: Path, work: Path, script: str, timeout: float) -> tuple[bool, list[str]]:
    (work / "solve.ssf").write_text(script, encoding="utf-8")
    ini = work / "siril.ini"
    src = _user_settings()
    text = src.read_text(encoding="utf-8", errors="replace") if src else ""
    # a successful solve would otherwise store its focal length and pixel size as Siril's defaults
    text = re.sub(r"(?m)^update_default_scale=.*$", "update_default_scale=false", text)
    # "save solved" writes solved<extension>, and Siril's FITS extension is a setting ("setext fits" changes it)
    text = re.sub(r"(?m)^extension=.*$", "extension=.fit", text)
    ini.write_text(text, encoding="utf-8")
    p = subprocess.run([str(siril), "-i", str(ini), "-d", str(work), "-s", "solve.ssf"],
                       capture_output=True, timeout=timeout, cwd=work)
    out = p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace")
    lines = [ln[5:].strip() for ln in out.splitlines() if ln.startswith("log: ")]
    return p.returncode == 0, lines


def _scale_order(width: int, height: int, pixel_size: float | None,
                 scope: telescopes.Telescope | None = None) -> list[float]:
    """The pixel sizes to try on a picture this size from this telescope: its sensor's, drizzled 2× and 3×, the
    likeliest first (a picture well over the sensor's short side was drizzled)."""
    if pixel_size:
        return [pixel_size]
    scope = scope or telescopes.default()
    drizzled = min(width, height) > 1.4 * scope.short_side
    first = ("drizzle 2×", "native") if drizzled else ("native", "drizzle 2×")
    return [scope.pixel_um / DRIZZLE[k] for k in (*first, "drizzle 3×")]


def _siril_path(p: Path) -> str:
    return '"' + p.resolve().as_posix().replace('"', '\\"') + '"'


def target_telescope(data: dict, key: str) -> str | None:
    """The telescope a target's nights were mostly taken with, as the scan names it (the main camera over the
    wide-angle one when both were used), for a solve to try first."""
    count: dict[str, int] = {}
    for s in data.get("sessions") or []:
        if s.get("target") == key and s.get("telescope"):
            count[s["telescope"]] = count.get(s["telescope"], 0) + 1
    if not count:
        return None
    return max(count, key=lambda n: (not n.endswith(" · wide-angle camera"), count[n]))


def _first_scope(image: Path, telescope: str | None) -> telescopes.Telescope | None:
    """The optics to try first: the telescope the target's nights name, else the one a FITS image's header names."""
    if telescope:
        return telescopes.camera(telescope)
    if image.suffix.lower() in (".fit", ".fits", ".fts"):
        from astropy.io import fits
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                header = dict(fits.getheader(image))
        except (OSError, ValueError):
            return None
        return telescopes.camera(telescopes.display_name(header))
    return None


def scope_of(sol: dict) -> telescopes.Telescope:
    """The telescope a solved image was taken with: the one its solve names, else the one its target's nights
    were mostly taken with, else the one a FITS image's header names, else the default."""
    if (t := telescopes.camera(sol.get("telescope"))) is not None:
        return t
    if sol.get("target"):
        try:
            from .crops import _data
            if (t := telescopes.camera(target_telescope(_data(), str(sol["target"])))) is not None:
                return t
        except (OSError, ValueError, KeyError):
            pass
    try:
        if (t := _first_scope(image_path(sol), None)) is not None:
            return t
    except (OSError, KeyError, ValueError):
        pass
    return telescopes.default()


def solve(image: Path, ra: float | None, dec: float | None, siril: Path, pixel_size: float | None = None,
          log=print, timeout: float = 180, telescope: str | None = None) -> dict:
    """Plate-solve one image, trying the optics of `telescope` (as a session names it) first. Returns the solution
    in the schema of data/solves/*.json."""
    from astropy.io import fits
    from PIL import Image, ImageOps

    image = image.resolve()
    with Image.open(image) as im:
        width, height = ImageOps.exif_transpose(im).size       # the picture as it is shown
    centre = f" {ra:.5f},{dec:.5f}" if ra is not None and dec is not None else ""   # else Siril reads the header
    tried = []
    with tempfile.TemporaryDirectory(prefix="photonlog-solve-") as tmp:
        work = Path(tmp)
        order = telescopes.solve_order(first=_first_scope(image, telescope))
        for t, px in ((t, px) for t in order for px in _scale_order(width, height, pixel_size, t)):
            focal = t.focal_mm
            scope = "" if t is order[0] else f", {focal:g} mm ({t.name})"
            log(f"  solving {image.name} at {px:.3g} µm pixels{scope} …")
            script = "\n".join([
                "requires 1.4.0",
                f"load {_siril_path(image)}",
                # -noflip: without it Siril mirrors an image it finds upside-down, and the solution then
                # describes the mirrored copy instead of your file
                f"platesolve{centre} -focal={focal:g} -pixelsize={px:g} -noflip",
                "save solved",
                "",
            ])
            ok, lines = _siril_run(siril, work, script, timeout)
            fit = work / "solved.fit"
            if ok and fit.exists():
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    header = fits.getheader(fit)
                program = str(header.get("PROGRAM") or "Siril")
                pixels = pixel_transform(fit, image)
                break
            if any(SERVER_DOWN_RE.search(ln) for ln in lines):     # the other pixel sizes would fail the same way
                code = next((m[1] for ln in lines if (m := HTTP_CODE_RE.search(ln))), None)
                raise SolveError(f"Siril could not reach the star catalogue server (VizieR{f', HTTP {code}' if code else ''}) "
                                 f"to solve {image.name}. It is not the image: try again later.")
            # the last failure Siril names, not the "Script execution failed." every failed script ends with
            tried.append(f"{px:.3g} µm{scope}: " + next((ln for ln in reversed(lines) if "fail" in ln.lower()
                                                  and not ln.startswith("Script execution")),
                                                 lines[-1] if lines else "no output"))
        else:
            raise SolveError(f"Siril could not solve {image.name}. " + " | ".join(tried))

    if pixels["match"] < 0.8:
        log(f"  warning: Siril's copy of {image.name} matches the file only {pixels['match']:.0%}; check the circles")
    wcs = {k: header[k] for k in header if WCS_KEY_RE.match(k)}
    try:                                    # a run of its own: a solve never fails over the count
        stars = count_stars(image, siril)
    except (OSError, subprocess.SubprocessError):
        stars = None
    st = image.stat()
    sol = {
        "image": rel_path(image),
        "file": {"bytes": st.st_size, "modified": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")},
        "width": width,
        "height": height,
        "solved": datetime.now().isoformat(timespec="seconds"),
        "solver": program,
        "hint": {"ra": ra, "dec": dec, "pixel_size_um": px},
        "telescope": t.name,                # the optics it solved with: the stars and asteroids drawn go as faint as it shows
        # how WCS pixels (Siril's array) map onto the picture as shown, found by comparing the pixels
        "pixels": pixels,
        "wcs": wcs,
        **({"stars": stars} if stars is not None else {}),     # else counted when the cards first ask
    }
    sol.update(_geometry(sol))
    return sol


def _stars(lines: list[str]) -> int | None:
    return next((int(m.group(1)) for ln in reversed(lines) if (m := STARS_RE.search(ln))), None)


def count_stars(image: Path, siril: Path, timeout: float = 120) -> int | None:
    """The stars Siril's findstar detects in the picture (in its green channel, with the Siril window's
    star-finder settings): the ones in *your* image, not a catalogue's. None when it can't tell."""
    with tempfile.TemporaryDirectory(prefix="photonlog-stars-") as tmp:
        ok, lines = _siril_run(siril, Path(tmp), "\n".join(["requires 1.4.0", f"load {_siril_path(image)}",
                                                            "findstar", ""]), timeout)
    return _stars(lines) if ok else None


def stars_of(sol: dict, siril: Path | None) -> int | None:
    """A solution's star count; counted (and saved with it) the first time for one solved before stars were."""
    if "stars" in sol or siril is None:
        return sol.get("stars")
    path = image_path(sol)
    if not path.exists() or is_stale(sol):
        return None
    try:
        n = count_stars(path, siril)
    except (OSError, subprocess.SubprocessError):
        return None
    if n is not None:                  # else asked again next time
        sol["stars"] = n
        save(sol)
    return n


# --- stars with a name ------------------------------------------------------------------------

NAMED_STAR_MAG = 8.0                # fainter "named" stars are SIMBAD noise: novae and supergiants of M31 and M33
NOT_STARS = {"Cl*", "As*", "No*", "St*"}        # star clusters, associations, novae, stellar streams
GREEK = {"alf": "α", "bet": "β", "gam": "γ", "del": "δ", "eps": "ε", "zet": "ζ", "eta": "η", "tet": "θ",
         "iot": "ι", "kap": "κ", "lam": "λ", "mu.": "μ", "nu.": "ν", "ksi": "ξ", "omi": "ο", "pi.": "π",
         "rho": "ρ", "sig": "σ", "tau": "τ", "ups": "υ", "phi": "φ", "chi": "χ", "psi": "ψ", "ome": "ω"}
SUPERSCRIPT = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")
LY_PER_PC = 3.26156


def star_name(ids: list[str]) -> str | None:
    """The name to give a star: its proper name (Taygeta), else Bayer (ζ Peg, q Tau), else Flamsteed (21 Tau)."""
    proper = [i[5:].strip() for i in ids if i.startswith("NAME ") and not re.search(r"\d|\*", i)]
    if proper:
        return min(proper, key=len)
    bayer, flamsteed = [], []
    for i in ids:
        m = re.match(r"^\*\s+(?:(\d+)\s+)?([a-z]{2,3}\.?|[A-Za-z])(\d{0,2})\s+([A-Z][A-Za-z]{2})$", i.strip())
        if m and (m[2] in GREEK or len(m[2]) == 1):
            letter = GREEK.get(m[2], m[2])
            bayer.append((m[2] not in GREEK, f"{letter}{m[3].lstrip('0').translate(SUPERSCRIPT)} {m[4]}"))
        elif (m := re.match(r"^\*\s+(\d+)\s+([A-Z][A-Za-z]{2})$", i.strip())):
            flamsteed.append(f"{m[1]} {m[2]}")
    if bayer:
        return sorted(bayer)[0][1]                 # a Greek letter before a Latin one
    return flamsteed[0] if flamsteed else None


def named_stars(sol: dict) -> list[dict] | None:
    """The stars with a name in the picture, brightest first: {name, ra, dec, x, y, mag, sp, distance_ly}.

    Asked of SIMBAD once and kept in the solution; None when SIMBAD can't be reached (asked again next time).
    Only stars of our own galaxy count: bright enough to have a name (V ≤ 8), not clusters or novae."""
    if "named_stars" not in sol:
        from ..web.universe import _tap

        c = sol["center"]
        radius = np.hypot(*sol["fov_arcmin"]) / 120 * 1.05          # half the diagonal, in degrees
        try:
            rows = _tap("SELECT b.oid, b.ra, b.dec, b.otype, b.sp_type, b.plx_value, f.flux, i.id "
                        "FROM basic AS b JOIN ident AS i ON i.oidref = b.oid "
                        "JOIN flux AS f ON f.oidref = b.oid AND f.filter = 'V' "
                        f"WHERE CONTAINS(POINT('ICRS', b.ra, b.dec), CIRCLE('ICRS', {c['ra']}, {c['dec']}, {radius})) = 1 "
                        f"AND f.flux <= {NAMED_STAR_MAG} AND (i.id LIKE 'NAME %' OR i.id LIKE '* %')")
        except Exception:  # noqa: BLE001 - offline, or SIMBAD busy
            return None
        by_oid: dict[int, dict] = {}
        for oid, ra, dec, otype, sp, plx, mag, ident in rows:
            if "*" not in (otype or "") or otype in NOT_STARS:
                continue
            s = by_oid.setdefault(oid, {"ra": ra, "dec": dec, "mag": round(float(mag), 2), "sp": sp or None,
                                        "distance_ly": round(1000 / plx * LY_PER_PC) if plx and plx > 0 else None,
                                        "ids": []})
            s["ids"].append(ident)
        stars = []
        for s in by_oid.values():
            name = star_name(s.pop("ids"))
            if name:
                stars.append({"name": name, **s})
        sol["named_stars"] = sorted(stars, key=lambda s: s["mag"])
        save(sol)
    out = []
    if sol["named_stars"]:
        x, y = sky_to_image(sol, [s["ra"] for s in sol["named_stars"]], [s["dec"] for s in sol["named_stars"]])
        for s, xi, yi in zip(sol["named_stars"], x, y):
            if 0 <= xi < sol["width"] and 0 <= yi < sol["height"]:
                out.append({**s, "x": round(float(xi), 1), "y": round(float(yi), 1)})
    return out


# --- faint galaxies --------------------------------------------------------------------------

# Siril's annotation catalogues stop at NGC/IC; SIMBAD also knows the small galaxies only in UGC, PGC,
# Zwicky's list and the like. Only those at least this wide in the picture are kept, so a frame doesn't
# fill up with smudges: a galaxy 15 px across is a name on a dot.
FAINT_MIN_PX = 40
FAINT_RULES = 2                     # bump when the choice below changes, so kept answers are asked again
# what to call one, in this order: (SIMBAD identifier, our format); PGC numbers are SIMBAD's "LEDA"
FAINT_IDS = [(r"^UGC\s+(\d+[A-Z]?)$", "UGC {}"), (r"^LEDA\s+(\d+)$", "PGC {}"), (r"^MCG\s*([+-]?[\d-]+)$", "MCG {}"),
             (r"^Z\s+([\d.+-]+)$", "Z {}"), (r"^2MFGC\s+(\d+)$", "2MFGC {}"), (r"^2MASX\s+(J[\d.+-]+)$", "2MASX {}")]
SIRIL_IDS_RE = re.compile(r"^(M|NGC|IC)\s+\d")       # those are in Siril's catalogues already
# groups, pairs and clusters of galaxies: their "size" is the spread of their members, not a galaxy you see
GALAXY_GROUP_OTYPES = {"GrG", "CGG", "ClG", "SCG", "PaG", "C?G", "Gr?", "SC?"}


def faint_galaxies(sol: dict) -> list[dict] | None:
    """Galaxies in the frame that Siril's catalogues don't have, at least FAINT_MIN_PX wide:
    {id, aliases, common_name, ra, dec, diameter_arcmin, magnitude, distance_ly}.

    Asked of SIMBAD once and kept in the solution (asked again if FAINT_MIN_PX or FAINT_RULES changes); None when SIMBAD
    can't be reached (asked again next time)."""
    kept = sol.get("faint_galaxies")
    if kept is None or kept.get("min_px") != FAINT_MIN_PX or kept.get("v") != FAINT_RULES:
        from ..web.universe import _GALAXY_OTYPES, _clean, _distance_ly, _tap

        c = sol["center"]
        radius = np.hypot(*sol["fov_arcmin"]) / 120 * 1.05          # half the diagonal, in degrees
        min_arcmin = FAINT_MIN_PX * sol["scale_arcsec"] / 60
        try:
            rows = _tap("SELECT b.oid, b.main_id, b.ra, b.dec, b.otype, b.galdim_majaxis, b.rvz_redshift, f.flux, i.id "
                        "FROM basic AS b JOIN ident AS i ON i.oidref = b.oid "
                        "LEFT OUTER JOIN flux AS f ON f.oidref = b.oid AND f.filter = 'V' "
                        f"WHERE CONTAINS(POINT('ICRS', b.ra, b.dec), CIRCLE('ICRS', {c['ra']}, {c['dec']}, {radius})) = 1 "
                        f"AND b.galdim_majaxis >= {min_arcmin:.4f}")
        except Exception:  # noqa: BLE001 - offline, or SIMBAD busy
            return None
        by_oid: dict[int, dict] = {}
        for oid, main_id, ra, dec, otype, maj, z, mag, ident in rows:
            g = by_oid.setdefault(oid, {"main_id": main_id, "ra": ra, "dec": dec, "otype": otype, "maj": maj, "z": z,
                                        "mag": mag, "ids": []})
            g["ids"].append(ident.strip())
        items = []
        for g in by_oid.values():
            if g["otype"] not in _GALAXY_OTYPES or g["otype"] in GALAXY_GROUP_OTYPES or any(SIRIL_IDS_RE.match(i) for i in g["ids"]):
                continue
            names = [fmt.format(m[1]) for pattern, fmt in FAINT_IDS for i in g["ids"] if (m := re.match(pattern, i))]
            names = list(dict.fromkeys(names)) or [_clean(g["main_id"])]
            common = next((_clean(i) for i in g["ids"] if i.startswith("NAME ")), None)
            dist, _ = _distance_ly({"otype": g["otype"], "rvz_redshift": g["z"]}, [])
            items.append({"id": names[0], "aliases": names[1:4], "common_name": common,
                          "ra": round(float(g["ra"]), 5), "dec": round(float(g["dec"]), 5),
                          "diameter_arcmin": round(float(g["maj"]), 2),
                          "magnitude": round(float(g["mag"]), 1) if g["mag"] is not None else None,
                          "distance_ly": int(float(f"{dist:.3g}")) if dist else None})
        sol["faint_galaxies"] = {"min_px": FAINT_MIN_PX, "v": FAINT_RULES, "items": sorted(items, key=lambda g: -g["diameter_arcmin"])}
        save(sol)
    return sol["faint_galaxies"]["items"]


def pixel_transform(fit: Path, image: Path, size: int = 512) -> dict:
    """Which of the 8 flips/rotations by 90° turns Siril's saved array into the picture as shown.

    Siril stores rows bottom-up, mirrors images it thinks are upside-down (unless told not to) and
    ignores EXIF orientation, so its pixel coordinates can't be trusted to match the file. Comparing
    the two small versions of the pixels settles it: the right orientation correlates almost 1.
    """
    from astropy.io import fits
    from PIL import Image, ImageOps

    with Image.open(image) as im:
        view = ImageOps.exif_transpose(im).convert("L")
        view.thumbnail((size, size), Image.Resampling.BOX)
        d = np.asarray(view, dtype=np.float32)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with fits.open(fit, memmap=True, do_not_scale_image_data=True) as hdul:
            raw = hdul[0].data
            step = max(1, max(raw.shape[-2:]) // (size * 2))
            a = np.asarray(raw[..., ::step, ::step], dtype=np.float32)
    if a.ndim == 3:
        a = a.mean(axis=0)

    def score(c: np.ndarray) -> float:
        small = np.asarray(Image.fromarray(np.ascontiguousarray(c)).resize((d.shape[1], d.shape[0]), Image.Resampling.BOX))
        return float(np.corrcoef(small.ravel(), d.ravel())[0, 1])

    best = None
    for transpose in (False, True):
        b = a.T if transpose else a
        if abs(b.shape[0] / b.shape[1] - d.shape[0] / d.shape[1]) > 0.03:
            continue
        for flip_y in (False, True):
            for flip_x in (False, True):
                r = score(b[::-1 if flip_y else 1, ::-1 if flip_x else 1])
                if best is None or r > best["match"]:
                    best = {"transpose": transpose, "flip_y": flip_y, "flip_x": flip_x, "match": round(r, 4)}
    if best is None:
        raise SolveError(f"Siril's copy of {image.name} has a different shape than the file")
    return best


def rel_path(p: Path) -> str:
    try:
        return Path(os.path.relpath(p, ROOT)).as_posix()
    except ValueError:              # another drive on Windows
        return p.as_posix()


def image_path(sol: dict) -> Path:
    p = Path(remap(sol["image"]))
    return p if p.is_absolute() else (ROOT / p).resolve()


# --- coordinates ---------------------------------------------------------------------------

def _wcs(sol: dict):
    from astropy.io import fits
    from astropy.wcs import WCS

    h = fits.Header()
    h["NAXIS"], h["NAXIS1"], h["NAXIS2"] = 2, sol["width"], sol["height"]
    for k, v in sol["wcs"].items():
        h[k] = v
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return WCS(h, relax=True)


def _transform(sol: dict) -> dict:
    # solutions from before the pixel check only knew Siril's row order
    return sol.get("pixels") or {"transpose": False, "flip_x": False, "flip_y": sol.get("rows", "BOTTOM-UP") == "BOTTOM-UP"}


def sky_to_image(sol: dict, ra, dec) -> tuple[np.ndarray, np.ndarray]:
    """RA/Dec (deg) -> pixel x, y in the picture as you see it (origin top-left, y down)."""
    x, y = _wcs(sol).all_world2pix(np.atleast_1d(ra), np.atleast_1d(dec), 0, quiet=True)
    t = _transform(sol)
    if t["transpose"]:
        x, y = y, x
    if t["flip_y"]:
        y = sol["height"] - 1 - y
    if t["flip_x"]:
        x = sol["width"] - 1 - x
    return x, y


def image_to_sky(sol: dict, x, y) -> tuple[np.ndarray, np.ndarray]:
    x, y = np.atleast_1d(x).astype(float), np.atleast_1d(y).astype(float)
    t = _transform(sol)
    if t["flip_x"]:
        x = sol["width"] - 1 - x
    if t["flip_y"]:
        y = sol["height"] - 1 - y
    if t["transpose"]:
        x, y = y, x
    return _wcs(sol).all_pix2world(x, y, 0)


def _geometry(sol: dict) -> dict:
    """Centre, scale, field and which way north points, for showing the solve to a person."""
    w, h = sol["width"], sol["height"]
    (ra,), (dec,) = image_to_sky(sol, (w - 1) / 2, (h - 1) / 2)
    nx, ny = sky_to_image(sol, ra, dec + 0.05)
    cx, cy = (w - 1) / 2, (h - 1) / 2
    scale = 180.0 / np.hypot(float(nx[0]) - cx, float(ny[0]) - cy)            # arcsec per px
    north = float(np.degrees(np.arctan2(float(nx[0]) - cx, cy - float(ny[0]))))  # 0 = up, + = towards the right
    return {
        "center": {"ra": round(float(ra), 5), "dec": round(float(dec), 5)},
        "scale_arcsec": round(scale, 4),
        "fov_arcmin": [round(w * scale / 60, 1), round(h * scale / 60, 1)],
        "north_deg": round(north, 2),
    }


def _separation(ra1, dec1, ra2, dec2):
    """Angular distance in degrees (vectorised haversine)."""
    r1, d1, r2, d2 = map(np.radians, (ra1, dec1, ra2, dec2))
    a = np.sin((d2 - d1) / 2) ** 2 + np.cos(d1) * np.cos(d2) * np.sin((r2 - r1) / 2) ** 2
    return np.degrees(2 * np.arcsin(np.sqrt(np.clip(a, 0, 1))))


# --- catalogues ----------------------------------------------------------------------------

def display_id(name: str) -> str:
    """Siril's 'NGC7331', 'LdN-1235', 'Sh2-155' -> 'NGC 7331', 'LDN 1235', 'Sh2-155' (data/objects.json style)."""
    if (m := re.match(r"^(NGC|IC)\s*(\d+\w*)$", name, re.I)):
        return f"{m[1].upper()} {m[2]}"
    if (m := re.match(r"^LdN-?(\d+)$", name, re.I)):
        return f"LDN {m[1]}"
    return name


def _number(s: str | None) -> float | None:
    """'8.8', '' or Siril's odd '8.8 Cetus A' (M77's magnitude)."""
    m = re.match(r"\s*(-?\d+(?:\.\d+)?)", s or "")
    return float(m[1]) if m else None


@lru_cache(maxsize=4)
def _siril_entries(cat_dir: str) -> list[dict]:
    """Every object of Siril's annotation catalogues, each once: 'M1' hides 'NGC1952', NGC7322 hides NGC7334."""
    import csv

    out, seen = [], set()
    for cat in SIRIL_CATALOGUES:
        path = Path(cat_dir) / f"{cat}.csv"
        if not path.exists():
            continue
        with open(path, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                name = (row.get("name") or "").strip()
                if not name or norm(name) in seen:
                    continue
                aliases = [a.strip() for a in (row.get("alias") or "").split("/") if a.strip()]
                common = next((a for a in aliases if not CATALOG_RE.search(a) and not re.match(r"^Sh2-", a)), None)
                seen.update(norm(a) for a in [name, *aliases])
                out.append({
                    "id": display_id(name),
                    "catalog": cat.upper() if cat != "messier" else "Messier",
                    "ra": float(row["ra"]), "dec": float(row["dec"]),
                    "diameter_arcmin": _number(row.get("diameter")),
                    "magnitude": _number(row.get("mag")),
                    "aliases": [display_id(a) for a in aliases if a != common],
                    "common_name": common,
                })
    return out


def _major_axis(size) -> float | None:
    if not size:
        return None
    try:
        return float(re.split(r"\s*[x×]\s*", str(size))[0])
    except ValueError:
        return None


def frame_objects(sol: dict, siril: Path | None = None, margin_px: float = 0) -> list[dict]:
    """Catalog objects whose centre falls inside the picture, with their circle in image pixels.

    Each one says whether data/objects.json knows it ("known": its id there), which is what the
    cards and the Universe view need for a name, a type and a distance. The faint galaxies SIMBAD found
    (if it has been asked: see faint_galaxies()) come last among the candidates, marked "faint".
    """
    cat_dir = siril_catalogue_dir(siril) if siril else None
    entries = [dict(e) for e in _siril_entries(str(cat_dir))] if cat_dir else []
    by_key = {}
    for e in entries:
        for k in (e["id"], *e["aliases"]):
            by_key.setdefault(norm(k), e)
    for o in json.loads(OBJECTS_PATH.read_text(encoding="utf-8"))["objects"]:
        hit = next((by_key[norm(k)] for k in (o["id"], *o.get("aliases", [])) if norm(k) in by_key), None)
        info = {"known": o["id"], "common_name": o.get("common_name") or hit and hit["common_name"],
                "type": o.get("type"), "distance_ly": o.get("distance_ly")}
        if hit:
            hit.update(info)
            if hit["diameter_arcmin"] is None:
                hit["diameter_arcmin"] = _major_axis(o.get("size_arcmin"))
        else:
            entries.append({"id": o["id"], "catalog": "objects.json", "ra": float(o["ra_deg"]),
                            "dec": float(o["dec_deg"]), "diameter_arcmin": _major_axis(o.get("size_arcmin")),
                            "magnitude": o.get("magnitude"), "aliases": o.get("aliases", []), **info})
            for k in (o["id"], *o.get("aliases", [])):
                by_key.setdefault(norm(k), entries[-1])
    for g in (sol.get("faint_galaxies") or {}).get("items") or []:
        if any(norm(k) in by_key for k in (g["id"], *g["aliases"])):     # one that was shown is in objects.json
            continue
        entries.append({**g, "catalog": "SIMBAD", "type": "Galaxy", "faint": True})
    if not entries:
        return []

    ra = np.array([e["ra"] for e in entries])
    dec = np.array([e["dec"] for e in entries])
    c = sol["center"]
    radius = np.hypot(*sol["fov_arcmin"]) / 120 * 1.1                   # half the diagonal, in degrees
    near = np.nonzero(_separation(c["ra"], c["dec"], ra, dec) < radius)[0]
    if not len(near):
        return []
    x, y = sky_to_image(sol, ra[near], dec[near])
    w, h, scale = sol["width"], sol["height"], sol["scale_arcsec"]
    out = []
    for i, xi, yi in zip(near, x, y):
        if not (-margin_px <= xi < w + margin_px and -margin_px <= yi < h + margin_px):
            continue
        e = entries[i]
        r = e["diameter_arcmin"] * 30 / scale if e["diameter_arcmin"] else None
        out.append({**e, "x": round(float(xi), 1), "y": round(float(yi), 1),
                    "r": round(r, 1) if r else None,
                    "known": e.get("known"), "common_name": e.get("common_name")})
    out.sort(key=lambda o: (bool(o.get("faint")), o["magnitude"] is None, o["magnitude"] or 0, -(o["diameter_arcmin"] or 0)))
    return out


# --- results on disk -----------------------------------------------------------------------

def solution_path(image: Path) -> Path:
    return SOLVES_DIR / f"{image.name}.json"


def save(sol: dict) -> Path:
    SOLVES_DIR.mkdir(parents=True, exist_ok=True)
    path = solution_path(image_path(sol))
    path.write_text(json.dumps(sol, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return path


def load(image: Path) -> dict | None:
    path = solution_path(image)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def is_stale(sol: dict) -> bool:
    """The image was saved again after it was solved (re-cropped or re-exported, maybe)."""
    p = image_path(sol)
    if not p.exists():
        return True
    st = p.stat()
    return st.st_size != sol["file"]["bytes"] or \
        datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds") != sol["file"]["modified"]


# --- a picture of the solve ----------------------------------------------------------------

def annotate(sol: dict, objects: list[dict], out: Path, long_side: int = 2400, highlight: str | None = None) -> Path:
    """The image with a circle and label for every object, the way Siril's annotation looks."""
    from PIL import Image, ImageDraw, ImageFont

    with Image.open(image_path(sol)) as im:
        im = im.convert("RGB")
        s = min(1.0, long_side / max(im.size))
        if s < 1:
            im = im.resize((round(im.width * s), round(im.height * s)), Image.Resampling.LANCZOS)
    draw = ImageDraw.Draw(im)
    size = max(14, round(im.width / 90))
    font_path = ROOT / "assets" / "fonts" / "DMSans.ttf"
    try:
        font = ImageFont.truetype(str(font_path), size)
    except OSError:
        font = ImageFont.load_default(size)
    hl = norm(highlight) if highlight else None
    for o in objects:
        x, y = o["x"] * s, o["y"] * s
        r = max((o["r"] or 0) * s, size * 0.6)
        main = hl and hl in {norm(o["id"]), norm(o.get("known") or "")}
        colour = (255, 196, 64) if main else (120, 230, 140) if o.get("known") else (110, 200, 255)
        draw.ellipse((x - r, y - r, x + r, y + r), outline=colour, width=max(2, size // 8))
        label = o["id"] + (f" · {o['common_name']}" if o.get("common_name") and o["common_name"] != o["id"] else "")
        tx, ty = x + r * 0.72 + 4, y - r * 0.72 - size
        draw.text((tx, ty), label, font=font, fill=colour, stroke_width=max(2, size // 7), stroke_fill=(0, 0, 0))
    out.parent.mkdir(parents=True, exist_ok=True)
    im.save(out, "JPEG", quality=88)
    return out


# --- the command ---------------------------------------------------------------------------

def guess_target(image: Path):
    """The catalog object an image is of, from its file or folder name ('NGC7331_…' -> NGC 7331)."""
    from ..core.catalog import Catalog

    cat = Catalog()
    for text in (image.stem, *reversed(image.parent.parts)):
        for m in CATALOG_RE.finditer(text):
            prefix = "M" if m[1].lower() in ("m", "messier") else m[1].upper()
            if (obj := cat.find(f"{prefix}{m[2].lstrip('0')}")):
                return obj
        if (obj := cat.find(text)):
            return obj
    return None


def run(image: Path, target: str | None = None, pixel_size: float | None = None, siril_cli: str | None = None,
        preview: bool = True, log=print, telescope: str | None = None) -> dict:
    from ..core.catalog import Catalog

    if telescope and telescopes.camera(telescope) is None:
        known = ", ".join(sorted(t.name for t in telescopes.profiles().values()))
        raise SolveError(f"{telescope} is not a telescope PhotonLog knows (it knows {known}; add yours in Settings).")
    siril = find_siril(siril_cli)
    obj = Catalog().find(target) if target else guess_target(image)
    if target and obj is None:
        raise SolveError(f"{target} is not in data/objects.json; add it in the Universe view's online lookup first.")
    if obj is None and image.suffix.lower() not in (".fit", ".fits", ".tif", ".tiff"):
        raise SolveError(f"Can't tell which target {image.name} shows; pass --target.")
    log(f"{image.name}: centre hint " + (f"{obj.id} ({obj.ra_deg:.4f}, {obj.dec_deg:+.4f})" if obj else "from the file header"))
    sol = solve(image, obj.ra_deg if obj else None, obj.dec_deg if obj else None, siril, pixel_size, log=log,
                telescope=telescope)
    sol["target"] = obj.id if obj else None
    path = save(sol)
    if faint_galaxies(sol) is None:
        log("  SIMBAD could not be reached for the faint galaxies; they're asked for when the page opens the frame")
    objects = frame_objects(sol, siril)
    log(f"  solved: centre RA {sol['center']['ra']:.4f}, Dec {sol['center']['dec']:+.4f} · "
        f"{sol['scale_arcsec']:.3f}″/px · field {sol['fov_arcmin'][0]}′ × {sol['fov_arcmin'][1]}′ · "
        f"north {sol['north_deg']:+.1f}° from up")
    log(f"  saved {rel_path(path)}")
    log(f"  {len(objects)} catalog objects in the frame:")
    for o in objects:
        size = f"{o['diameter_arcmin']:g}′" if o["diameter_arcmin"] else "–"
        mag = f"mag {o['magnitude']:g}" if o["magnitude"] is not None else ""
        known = f"  [in objects.json as {o['known']}]" if o.get("known") else "  [faint, SIMBAD]" if o.get("faint") else ""
        name = f" ({o['common_name']})" if o.get("common_name") and o["common_name"] != o["id"] else ""
        log(f"    {o['id']:<10}{name:<24} x {o['x']:>7.1f}  y {o['y']:>7.1f}  {size:>6} {mag:>9}{known}")
    if preview:
        out = annotate(sol, objects, PREVIEW_DIR / f"{image.stem}_annotated.jpg", highlight=sol["target"])
        log(f"  annotated preview: {rel_path(out)}")
    from . import crops
    crops.fetch_lookups([o["id"] for o in objects if o["diameter_arcmin"] and not o.get("known") and not o.get("faint")],
                        log=log)
    if obj and crops.set_frame_if_missing(obj.id, image):
        log(f"  {image.name} is now {obj.id}'s frame in config/crops.yaml (pick its crops on the page)")
    return sol

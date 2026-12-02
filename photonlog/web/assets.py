"""Third-party files the Universe view needs, fetched once into photonlog/web/static/vendor/.

- three.js (MIT), the 3-D engine, pinned to one release
- sky data from d3-celestial (BSD-3-Clause, Olaf Frohn), pinned to one commit: stars to
  magnitude 6, constellation lines and names, and the Milky Way's outline
- the 2MASS Redshift Survey (Huchra et al. 2012) from VizieR, the cosmic web behind the Universe view

The sky data is converted to galactic coordinates here (sky.json) and the Milky Way outline is
drawn into a galactic equirectangular texture (milkyway.png), so the page does no geometry work.
The survey becomes galactic l/b plus a distance in cosmicweb.json; the page works without it.
`python -m photonlog` calls ensure() before serving; run `python -m photonlog.web.assets --force` to
fetch again.
"""

from __future__ import annotations

import io
import json
import sys
import urllib.request
from pathlib import Path

from ..core.sky import galactic

VENDOR_DIR = Path(__file__).resolve().parent / "static" / "vendor"
THREE_URL = "https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.min.js"
CELESTIAL_URL = "https://cdn.jsdelivr.net/gh/ofrohn/d3-celestial@7e720a3de062059d4c5400a379146a601d9010e0/data/"
FILES = ("three.module.min.js", "sky.json", "milkyway.png")
# 2MRS (J/ApJS/199/26, table 3): position, K magnitude and heliocentric velocity of ~44,600 galaxies
TWOMRS_PATH = "viz-bin/asu-tsv?-source=J/ApJS/199/26/table3&-out=RAJ2000,DEJ2000,Kcmag,cz&-out.max=unlimited"
TWOMRS_HOSTS = ("https://vizier.cfa.harvard.edu/", "https://vizier.cds.unistra.fr/")
COSMIC_FILE = "cosmicweb.json"
H0 = 70.0                          # km/s per Mpc: distance = cz / H0
MLY_PER_MPC = 3.26156
CZ_MIN = 1000                      # km/s: nearer than ~47 Mly the velocity is mostly the galaxy's own motion
# the two clusters whose redshift scatter would stretch them into rays pointing at us: put every member at the
# cluster's distance (ra, dec, radius in degrees, cz range in km/s, distance in Mpc)
COLLAPSE = (
    ("Virgo", 187.70, 12.39, 6.0, (-1000, 2800), 16.5),
    ("Coma", 194.95, 27.98, 2.5, (4000, 10000), 99.0),
)

MW_WIDTH, MW_HEIGHT = 4096, 2048
# the five nested brightness levels (faint outer glow … bright core): weight, blur radius in pixels
MW_LEVELS = [(34, 18), (42, 13), (48, 10), (52, 8), (54, 6)]

NOTICE = """Fetched by photonlog/web/assets.py — do not edit; delete this folder to fetch again.

three.module.min.js  three.js r170, MIT License, https://threejs.org
sky.json             stars (mag <= 6), constellation lines and names, converted to galactic l/b
milkyway.png         Milky Way outline drawn in galactic equirectangular projection (l = 180° at the
                     left edge, 0° in the middle; b = +90° at the top)
cosmicweb.json       galaxies of the 2MASS Redshift Survey as galactic l/b, distance (Mly, cz / 70 km/s/Mpc)
                     and K magnitude

Sky data: d3-celestial by Olaf Frohn, https://github.com/ofrohn/d3-celestial, BSD-3-Clause License.
Galaxies: 2MASS Redshift Survey, Huchra et al. 2012, ApJS 199, 26, from VizieR (CDS, Strasbourg).
"""


def _fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "photonlog"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def _json(name: str) -> dict:
    return json.loads(_fetch(CELESTIAL_URL + name).decode("utf-8"))


def _lb(lon: float, lat: float) -> list[float]:
    """d3-celestial stores RA as longitude in −180…180°."""
    l, b = galactic(lon % 360.0, lat)
    return [round(l, 2), round(b, 2)]


def build_sky(stars: dict, lines: dict, names: dict) -> dict:
    out_stars = []
    for f in stars["features"]:
        mag = f["properties"].get("mag")
        if mag is None:
            continue
        try:
            bv = round(float(f["properties"].get("bv") or 0.6), 2)
        except ValueError:
            bv = 0.6
        out_stars.append([*_lb(*f["geometry"]["coordinates"]), round(float(mag), 2), bv])
    out_lines = []
    for f in lines["features"]:
        for seg in f["geometry"]["coordinates"]:
            out_lines.append([_lb(*p) for p in seg])
    out_names = []
    for f in names["features"]:
        p = f["properties"]
        out_names.append([p.get("name") or f["id"], *_lb(*f["geometry"]["coordinates"]), int(p.get("rank") or 3)])
    return {"stars": out_stars, "lines": out_lines, "names": out_names}


def build_cosmic_web(tsv: str) -> dict:
    """The 2MRS table as parallel columns: galactic l, b (degrees), distance (Mly), K magnitude."""
    import math

    cols: dict[str, list] = {"l": [], "b": [], "d": [], "k": []}
    for line in tsv.splitlines():
        f = line.split("\t")
        if len(f) < 4 or line.startswith("#"):
            continue
        try:
            ra, dec, k, cz = float(f[0]), float(f[1]), float(f[2]), float(f[3])
        except ValueError:                       # the column names and the dashed line under them
            continue
        mpc = cz / H0
        for _, cra, cdec, radius, (lo, hi), cluster_mpc in COLLAPSE:
            if lo <= cz <= hi:
                sep = math.degrees(math.acos(max(-1.0, min(1.0, math.sin(math.radians(dec)) * math.sin(math.radians(cdec))
                    + math.cos(math.radians(dec)) * math.cos(math.radians(cdec)) * math.cos(math.radians(ra - cra))))))
                if sep <= radius:
                    mpc = cluster_mpc
                    cz = max(cz, CZ_MIN)
        if cz < CZ_MIN:
            continue
        l, b = galactic(ra, dec)
        cols["l"].append(round(l, 1))
        cols["b"].append(round(b, 1))
        cols["d"].append(round(mpc * MLY_PER_MPC))
        cols["k"].append(round(k, 1))
    return cols


def fetch_cosmic_web(log=print) -> bool:
    """Download 2MRS and write cosmicweb.json. False when no VizieR mirror answers (the page works without it)."""
    for host in TWOMRS_HOSTS:
        try:
            req = urllib.request.Request(host + TWOMRS_PATH, headers={"User-Agent": "photonlog"})
            with urllib.request.urlopen(req, timeout=15) as r:
                tsv = r.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001 - try the next mirror
            log(f"  {host}: {e}")
            continue
        cols = build_cosmic_web(tsv)
        if len(cols["l"]) < 10000:
            log(f"  {host}: only {len(cols['l'])} galaxies came back")
            continue
        VENDOR_DIR.mkdir(parents=True, exist_ok=True)
        (VENDOR_DIR / COSMIC_FILE).write_text(json.dumps(cols, separators=(",", ":")), encoding="utf-8")
        log(f"  {len(cols['l'])} galaxies")
        return True
    return False


def render_milky_way(mw: dict):
    """The five nested outline levels, filled even-odd, summed and blurred into one grey texture."""
    from PIL import Image, ImageChops, ImageDraw, ImageFilter

    W, H = MW_WIDTH, MW_HEIGHT

    def wrapped_blur(img, radius: int):
        """Gaussian blur that continues across the l = 180° seam instead of fading at the edges."""
        pad = radius * 3
        wide = Image.new(img.mode, (W + 2 * pad, H))
        wide.paste(img, (pad, 0))
        wide.paste(img.crop((W - pad, 0, W, H)), (0, 0))
        wide.paste(img.crop((0, 0, pad, H)), (W + pad, 0))
        return wide.filter(ImageFilter.GaussianBlur(radius)).crop((pad, 0, pad + W, H))

    total = Image.new("L", (W, H), 0)
    for feature, (weight, radius) in zip(sorted(mw["features"], key=lambda f: f["id"]), MW_LEVELS):
        level = Image.new("1", (W, H), 0)
        for polygon in feature["geometry"]["coordinates"]:
            for ring in polygon:
                pts = [_lb(*p) for p in ring]
                xs, ys = [], []
                for l, b in pts:
                    x = ((l - 180.0) % 360.0) / 360.0 * W
                    if xs:                          # keep the outline continuous across the l = 180° seam
                        while x - xs[-1] > W / 2:
                            x -= W
                        while xs[-1] - x > W / 2:
                            x += W
                    xs.append(x)
                    ys.append((90.0 - b) / 180.0 * H)
                poly = list(zip(xs, ys))
                if abs(xs[-1] - xs[0]) > W / 2:
                    # an edge of the band that goes all the way round: close it over the north pole,
                    # so with even-odd filling the two edges leave the band between them
                    poly += [(xs[-1], 0.0), (xs[0], 0.0)]
                mask = Image.new("1", (W, H), 0)
                draw = ImageDraw.Draw(mask)
                for k in (-2, -1, 0, 1, 2):
                    draw.polygon([(x + k * W, y) for x, y in poly], fill=1)
                level = ImageChops.logical_xor(level, mask)
        total = ImageChops.add(total, wrapped_blur(level.convert("L").point(lambda v, w=weight: w if v else 0), radius))
    return total


def missing() -> list[str]:
    return [f for f in FILES if not (VENDOR_DIR / f).exists()]


def fetch_all(log=print) -> None:
    VENDOR_DIR.mkdir(parents=True, exist_ok=True)
    log("fetching three.js ...")
    (VENDOR_DIR / "three.module.min.js").write_bytes(_fetch(THREE_URL))
    log("fetching sky data (stars, constellations, Milky Way) ...")
    stars, lines, names, mw = (_json(n) for n in
                               ("stars.6.json", "constellations.lines.json", "constellations.json", "mw.json"))
    (VENDOR_DIR / "sky.json").write_text(json.dumps(build_sky(stars, lines, names), separators=(",", ":")),
                                         encoding="utf-8")
    log("drawing the Milky Way texture ...")
    buf = io.BytesIO()
    render_milky_way(mw).save(buf, "PNG", optimize=True)
    (VENDOR_DIR / "milkyway.png").write_bytes(buf.getvalue())
    (VENDOR_DIR / "README.txt").write_text(NOTICE, encoding="utf-8")
    log("fetching the 2MASS Redshift Survey (the cosmic web) ...")
    if not fetch_cosmic_web(log):
        log("could not fetch the 2MASS Redshift Survey; the Universe view goes without the cosmic web")


def ensure(log=print) -> bool:
    """Fetch the files if any is missing. False (and a log line) when that fails, e.g. offline."""
    if not missing():
        if not (VENDOR_DIR / COSMIC_FILE).exists():       # added later: fetched alone, never required
            log("fetching the 2MASS Redshift Survey (the cosmic web) ...")
            if fetch_cosmic_web(log):
                (VENDOR_DIR / "README.txt").write_text(NOTICE, encoding="utf-8")
        return True
    try:
        fetch_all(log)
        return True
    except Exception as e:  # noqa: BLE001 - the rest of the database works without the Universe view
        log(f"could not fetch the Universe view's files ({e}); the Universe page needs them once, online")
        return False


if __name__ == "__main__":
    if "--force" in sys.argv:
        fetch_all()
    else:
        print("already present" if ensure() and not missing() else "failed")

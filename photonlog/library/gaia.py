"""How far away the stars of a plate-solved image are: ESA's Gaia DR4 stars in its field, with the distance
Gaia's own GSP-Phot found from each star's BP/RP spectrum, else one over its parallax where that is measured
well (PARALLAX_SNR). Images asked of Gaia DR3 before keep its stars and Bailer-Jones et al.'s (2021) distances.

Asked once of the Gaia TAP service at ARI Heidelberg (it serves DR4 since December 2026, no longer DR3) and
kept in cache/gaia/<image stem>.json. Down to about as faint as the image's telescope shows (telescopes.limit_mag:
G 18 for a Seestar S50, 16.9 for a 30 mm scope): 40,000 stars for the 1.3° field of NGC 281 in the Milky Way
through an S50, a few thousand for a galaxy far from it.

Credit when it is shown: ESA/Gaia/DPAC; distances Bailer-Jones et al. 2021.
"""

from __future__ import annotations

import json
import math
import urllib.error
import urllib.parse
import urllib.request

from ..core.paths import CACHE_DIR

GAIA_DIR = CACHE_DIR / "gaia"
TAP = "https://gaia.ari.uni-heidelberg.de/tap/sync"
MAG_LIMIT = 18.0          # an S50's; an image's own is limit_of(sol)
LY_PER_PC = 3.26156
PARALLAX_SNR = 5.0        # a parallax at least this many times its error gives a distance (1 / parallax)
VERSION = 4               # unchanged by the move to DR4: a DR3 answer already kept stays good
CREDIT = "ESA/Gaia/DPAC"


class GaiaError(RuntimeError):
    """Something to say in plain words."""


def limit_of(sol: dict) -> float:
    """How faint the stars asked for a solved image go: as faint as its telescope shows."""
    from ..core import telescopes
    from .platesolve import scope_of
    return telescopes.limit_mag(scope_of(sol))


def stars(sol: dict, stem: str) -> list[tuple]:
    """The Gaia stars in a solved image's field, fetched once, as (ra, dec, G magnitude, distance in light-years,
    BP−RP colour, A_G, E(BP−RP), pmRA, pmDec): the last five None where Gaia has none. A_G and E(BP−RP) are the
    dimming and reddening by dust GSP-Phot worked out from each star's spectrum (for most of them down to G 18);
    pmRA (already × cos Dec) and pmDec how fast the star moves across the sky, in milliarcseconds a year."""
    path = GAIA_DIR / f"{stem}.json"
    limit = limit_of(sol)
    if path.exists():
        kept = json.loads(path.read_text(encoding="utf-8"))
        if kept.get("v") == VERSION and kept.get("center") == sol["center"] and kept.get("limit", MAG_LIMIT) >= limit:
            return [tuple(r) for r in kept["stars"] if r[2] <= limit]     # kept fainter (an S50's 18): the ones it shows
    c = sol["center"]
    radius = math.hypot(*sol["fov_arcmin"]) / 120 * 1.02          # half the diagonal, in degrees
    query = ("SELECT ra, dec, phot_g_mean_mag, distance_gspphot, parallax, parallax_error, bp_rp, ag, ebpminrp, "
             "pmra, pmdec FROM gaiadr4.gaia_source "
             f"WHERE 1 = CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', {c['ra']}, {c['dec']}, {radius:.5f})) "
             f"AND phot_g_mean_mag < {limit}")
    url = TAP + "?" + urllib.parse.urlencode({"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "json",
                                              "MAXREC": 500000, "QUERY": query})
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "photonlog"}), timeout=300) as r:
            rows = json.loads(r.read())["data"]
    except (OSError, ValueError, KeyError) as e:
        raise GaiaError(f"Couldn't ask Gaia for the stars' distances ({e}).") from e
    keys = ("ra", "dec", "phot_g_mean_mag", "distance_gspphot", "parallax", "parallax_error", "bp_rp", "ag", "ebpminrp",
            "pmra", "pmdec")
    r3 = lambda v: None if v is None else round(v, 3)      # noqa: E731
    out = []
    for row in rows:
        if isinstance(row, dict):
            row = [row.get(k) for k in keys]
        ra, dec, g, gsp, plx, plx_err, bp_rp, ag, ebr, pmra, pmdec = row
        pc = gsp or (1000 / plx if plx and plx_err and plx / plx_err >= PARALLAX_SNR else None)
        if pc and g is not None:
            out.append((round(ra, 7), round(dec, 7), round(g, 2), round(pc * LY_PER_PC, 1), r3(bp_rp), r3(ag), r3(ebr),
                        r3(pmra), r3(pmdec)))
    GAIA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps({"v": VERSION, "center": sol["center"], "limit": limit, "stars": out}), encoding="utf-8")
    tmp.replace(path)
    return out

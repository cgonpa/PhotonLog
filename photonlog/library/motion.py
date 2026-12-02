"""How the stars of a photo move across the sky: the time machine. Gaia measured each star's proper motion (pmRA, pmDec,
in milliarcseconds a year: photonlog.library.gaia), so where it was or will be in N years is a straight step from where
it is now, in the picture's own pixels through its plate solve. Straight is fine for the few hundred thousand years
shown: a star's path round the Galaxy takes a couple of hundred million.

The stars of a cluster were born together and still travel together: on the diagram of their motions (pmRA across,
pmDec up, the "vector-point diagram") they make a tight clump in the loose cloud of the field's stars. The field's own
far stars bunch up too, all moving slowly, so the clump isn't looked for blind: SIMBAD knows the star clusters in the
field and how each moves (from the Gaia studies of them), and the members are the photo's stars round that motion, at
about the cluster's distance, out to the circle where the clump's density falls to the field's round it.

The clusters are asked of SIMBAD once per field and kept in cache/motion/<image stem>.json. Used by the Plate solving
view (the time machine under the star distances: /api/motion) and the time machine video (video/timemachine.py).
"""

from __future__ import annotations

import json
import math

import numpy as np

from ..core.paths import CACHE_DIR
from . import platesolve

MOTION_DIR = CACHE_DIR / "motion"
VERSION = 1
PM_MAX = 400.0            # mas/yr: faster than this is a bad measurement for a star a Seestar sees
CLUSTER_TYPES = ("OpC", "GlC", "Cl*")
R_MIN, R_MAX, R_STEP = 0.05, 5.0, 0.05    # mas/yr: the clump's circle, from … to (one that doesn't close
                                          # before R_MAX is the field's hill, not a cluster)
RING_IN, RING_OUT = 2.0, 4.0      # the ring round the clump whose density is the field's, in times its radius
DIST_ROOM = (1.5, 2.2)    # the members' distance within this factor of the cluster's (near, past 3,000 ly: Gaia's
                          # distances of far stars are rough)
SKY_ROOM = 1.5            # and within this many times the cluster's catalogue radius of its centre (10′ without one)
MIN_MEMBERS = 12          # fewer is not a cluster
MIN_SIGNIFICANCE = 5.0    # its excess over the field, in units of the field's own noise there
BRIGHT_G, BRIGHT_ROOM = 6.0, 2.0  # Gaia's motions of stars brighter than this (G) are rough (it is built for fainter
                                  # ones): they may stray this many times the circle and still be members
SPAN_SHIFT = 0.3          # the time machine's span: what moves the cluster this much of the photo's width past the field
SPAN_FIELD = 0.04         # with no cluster: what moves the field's typical star this much of it
SPANS = (2_000, 5_000, 10_000, 20_000, 50_000, 100_000, 200_000, 500_000)
LY_PER_PC = 3.26156


def pixel_motion(sol: dict, stars: list[list]) -> np.ndarray:
    """Each star's motion in the picture's pixels a year, n×2 (NaN where Gaia has none): its proper motion carried
    through the solve (a thousand years' step, to be clear of rounding)."""
    out = np.full((len(stars), 2), np.nan)
    idx = [i for i, s in enumerate(stars) if _has_pm(s)]
    if not idx:
        return out
    x = np.array([stars[i][0] for i in idx], np.float64)
    y = np.array([stars[i][1] for i in idx], np.float64)
    pmra = np.array([stars[i][7] for i in idx], np.float64)
    pmdec = np.array([stars[i][8] for i in idx], np.float64)
    ra, dec = platesolve.image_to_sky(sol, x, y)
    step = 1000.0 / 3.6e6                                  # a thousand years, mas -> degrees
    x2, y2 = platesolve.sky_to_image(sol, ra + pmra * step / np.cos(np.radians(dec)), dec + pmdec * step)
    out[idx, 0] = (x2 - x) / 1000.0
    out[idx, 1] = (y2 - y) / 1000.0
    return out


def _has_pm(s: list) -> bool:
    return len(s) > 8 and s[7] is not None and s[8] is not None and math.hypot(s[7], s[8]) < PM_MAX


def known_clusters(sol: dict, stem: str) -> list[dict]:
    """SIMBAD's star clusters in the field with a measured motion: [{name, ra, dec, pm: [pmRA, pmDec], ly (None
    without a parallax), radius_arcmin (None without a size)}], asked once (an empty list when SIMBAD can't be
    reached: asked again next time)."""
    path = MOTION_DIR / f"{stem}.json"
    if path.exists():
        kept = json.loads(path.read_text(encoding="utf-8"))
        if kept.get("v") == VERSION and kept.get("center") == sol["center"]:
            return kept["clusters"]
    from ..web.universe import _clean, _tap

    c = sol["center"]
    radius = math.hypot(*sol["fov_arcmin"]) / 120
    types = ", ".join(f"'{t}'" for t in CLUSTER_TYPES)
    try:
        rows = _tap("SELECT main_id, ra, dec, pmra, pmdec, plx_value, galdim_majaxis FROM basic "
                    f"WHERE CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', {c['ra']}, {c['dec']}, {radius:.5f})) = 1 "
                    f"AND otype IN ({types}) AND pmra IS NOT NULL AND pmdec IS NOT NULL")
    except Exception:  # noqa: BLE001 - offline: no cluster this time
        return []
    out = [{"name": _clean(name), "ra": ra, "dec": dec, "pm": [pmra, pmdec],
            "ly": round(1000 / plx * LY_PER_PC) if plx and plx > 0.05 else None,
            "radius_arcmin": size / 2 if size else None}
           for name, ra, dec, pmra, pmdec, plx, size in rows]
    MOTION_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"v": VERSION, "center": sol["center"], "clusters": out}), encoding="utf-8")
    return out


def members(sol: dict, stars: list[list], cl: dict) -> dict | None:
    """A known cluster's members among the photo's stars: the stars near it on the sky and at about its distance,
    round its motion out to the circle (radius r, mas/yr) where they stand out most over the field. The field there is
    the photo's other stars at that distance, away from the cluster (a control field, scaled to the cluster's area),
    or, when the cluster fills the photo, the ring round the circle at RING_IN to RING_OUT times its radius. {"name",
    "pm" (its members' mean), "r", "members": indexes into stars, "ly" (their median distance), "excess", "sigma"},
    or None when too few of its stars are in the photo to tell (or SIMBAD has no distance for it)."""
    if not cl.get("ly"):
        return None
    idx = [i for i, s in enumerate(stars) if _has_pm(s) and s[2] > 0]
    if len(idx) < MIN_MEMBERS:
        return None
    xy = np.array([[stars[i][0], stars[i][1]] for i in idx], np.float64)
    (cx,), (cy,) = platesolve.sky_to_image(sol, cl["ra"], cl["dec"])
    reach = SKY_ROOM * (cl["radius_arcmin"] or 10) * 60 / sol["scale_arcsec"]
    on_sky = np.hypot(xy[:, 0] - cx, xy[:, 1] - cy)
    ly = np.array([stars[i][2] for i in idx], np.float64)
    f = DIST_ROOM[0] if cl["ly"] < 3000 else DIST_ROOM[1]
    near_d = (ly >= cl["ly"] / f) & (ly <= cl["ly"] * f)
    pick = near_d & (on_sky <= reach)
    if pick.sum() < MIN_MEMBERS:
        return None
    pm_all = np.array([[stars[i][7], stars[i][8]] for i in idx], np.float64)
    pm = pm_all[pick]
    # the control field: the same distances, more than twice the reach away; its area against the cluster's (both
    # inside the photo), counted on a coarse grid of the picture
    gy, gx = np.mgrid[0:sol["height"]:16, 0:sol["width"]:16]
    gd = np.hypot(gx - cx, gy - cy)
    a_cl, a_ctrl = float((gd <= reach).sum()), float((gd > 2 * reach).sum())
    ctrl = pm_all[near_d & (on_sky > 2 * reach)]
    use_ctrl = a_ctrl >= a_cl and len(ctrl) >= 3 * MIN_MEMBERS
    radii = np.arange(R_MIN, R_MAX + 1e-9, R_STEP)
    centre = np.asarray(cl["pm"], np.float64)
    for _ in range(2):                            # the circle, then its centre on the members' own mean
        rs = np.sort(np.hypot(*(pm - centre).T))
        n_in = np.searchsorted(rs, radii)
        if use_ctrl:
            expect = np.searchsorted(np.sort(np.hypot(*(ctrl - centre).T)), radii) * (a_cl / a_ctrl)
        else:
            n_ring = np.searchsorted(rs, RING_OUT * radii) - np.searchsorted(rs, RING_IN * radii)
            expect = n_ring / (RING_OUT ** 2 - RING_IN ** 2)
        sig = (n_in - expect) / np.sqrt(expect + 1)
        j = int(np.argmax(sig))
        inside = np.hypot(*(pm - centre).T) < radii[j]
        if inside.sum() < 3:
            return None
        centre = pm[inside].mean(axis=0)
    r, sigma, ex = float(radii[j]), float(sig[j]), float(n_in[j] - expect[j])
    found = [idx[k] for k in np.nonzero(pick)[0][np.hypot(*(pm - centre).T) < r]]
    if len(found) < MIN_MEMBERS or ex < MIN_MEMBERS or sigma < MIN_SIGNIFICANCE or j == len(radii) - 1:
        return None
    return {"name": cl["name"], "pm": [round(float(centre[0]), 3), round(float(centre[1]), 3)], "r": round(r, 2),
            "members": [int(i) for i in found], "ly": round(float(np.median([stars[i][2] for i in found]))),
            "excess": round(ex), "sigma": round(sigma, 1), "control": use_ctrl,
            # the rule, for stars that aren't these (the video's, cut from the photo): the distances and the circle
            # on the sky (solve px) a member is in
            "ly_range": [round(cl["ly"] / f), round(cl["ly"] * f)], "sky": [round(float(cx), 1), round(float(cy), 1), round(reach, 1)]}


def is_member(cl: dict, x: float, y: float, ly: float, pmra: float | None, pmdec: float | None,
              g: float | None = None) -> bool:
    """Whether a star (x, y: solve px; g: its G magnitude) answers a cluster's rule as members() drew it up (with
    BRIGHT_ROOM times the circle for a star brighter than BRIGHT_G: Merope's Gaia motion is 7 mas/yr off the Pleiades')."""
    if pmra is None or pmdec is None:
        return False
    cx, cy, reach = cl["sky"]
    r = cl["r"] * (BRIGHT_ROOM if g is not None and g < BRIGHT_G else 1)
    return (math.hypot(pmra - cl["pm"][0], pmdec - cl["pm"][1]) < r and cl["ly_range"][0] <= ly <= cl["ly_range"][1]
            and math.hypot(x - cx, y - cy) <= reach)


def _nice_span(years: float) -> int:
    return next((s for s in SPANS if s >= years * 0.8), SPANS[-1])


def of_stars(sol: dict, stars: list[list], clusters: list[dict]) -> dict:
    """What the time machine needs: {"px": each star's [dx, dy] picture px a year (null without a motion), "cluster":
    the known cluster with the most members in the photo (members()' answer, with its motion in px a year, "px"), or
    None, "field_px": the other stars' median motion in px a year, "span": the years to show (a round number), so the
    cluster drifts a good part of the photo past the field (with none, the field's typical star a little), "fastest":
    the fastest star across the sky {i, mas_yr, cross_years: how long it takes to cross the photo}}."""
    px = pixel_motion(sol, stars)
    ok = ~np.isnan(px[:, 0])
    out: dict = {"px": [[round(float(a), 7), round(float(b), 7)] if o else None for o, (a, b) in zip(ok, px)],
                 "cluster": None, "field_px": [0.0, 0.0], "span": 50_000, "fastest": None, "measured": int(ok.sum())}
    if not ok.any():
        return out
    width = max(sol["width"], sol["height"])
    found = [m for m in (members(sol, stars, cl) for cl in clusters) if m]
    c = max(found, key=lambda m: m["excess"]) if found else None
    field = ok.copy()
    if c is not None:
        field[c["members"]] = False
    field_px = np.median(px[field if field.any() else ok], axis=0)
    out["field_px"] = [round(float(field_px[0]), 7), round(float(field_px[1]), 7)]
    if c is not None:
        cpx = np.median(px[c["members"]], axis=0)
        c["px"] = [round(float(cpx[0]), 7), round(float(cpx[1]), 7)]
        out["span"] = _nice_span(SPAN_SHIFT * width / max(float(np.hypot(*(cpx - field_px))), 1e-9))
        out["cluster"] = c
    else:
        typical = float(np.median(np.hypot(*(px[ok] - field_px).T)))
        out["span"] = _nice_span(SPAN_FIELD * width / max(typical, 1e-9))
    speed = np.where(ok, np.hypot(px[:, 0], px[:, 1]), -1)
    i = int(np.argmax(speed))
    out["fastest"] = {"i": i, "mas_yr": round(math.hypot(stars[i][7], stars[i][8]), 1),
                      "cross_years": round(width / speed[i])}
    return out


def of_image(image, sol: dict, d: dict) -> dict:
    """of_stars for an image whose stars (stardist.of_image's d) are known, its clusters asked of SIMBAD the first time.
    The cluster takes the photo's target's common name ("Pleiades", not SIMBAD's "Cl Melotte 22") when it is it:
    "label", and "main": True."""
    from ..core.catalog import Catalog

    out = of_stars(sol, d["stars"], known_clusters(sol, image.stem))
    cl = out["cluster"]
    if cl:
        known = next((c for c in known_clusters(sol, image.stem) if c["name"] == cl["name"]), None)
        target = Catalog().find(sol.get("target") or "")
        main = bool(known and target and math.hypot((known["ra"] - target.ra_deg) * math.cos(math.radians(target.dec_deg)),
                                                    known["dec"] - target.dec_deg) * 60 <= max(known["radius_arcmin"] or 0, 5))
        cl["main"], cl["label"] = main, target.common_name if main else cl["name"]
    return out

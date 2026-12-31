"""Server side of the Universe view: the catalog in galactic coordinates, the wishlist, online
lookups (CDS Sesame + SIMBAD), adding objects to data/objects.json, and the Instagram export.

The wishlist lives in config/wishlist.yaml as catalog ids. Objects found online are added to
data/objects.json first, so the scan, the cards and the Universe view all know them by name.
"""

from __future__ import annotations

import json
import re
import statistics
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

import yaml

from ..core.paths import ROOT
from ..library.build import category_of
from ..library.scan import norm
from ..core.sites import site_zone
from ..core.sky import galactic

WISHLIST_PATH = ROOT / "config" / "wishlist.yaml"
OBJECTS_PATH = ROOT / "data" / "objects.json"
EXPORT_DIR = ROOT / "output" / "universe"

# Strasbourg first, then the Harvard (CfA) mirrors of the same services; a mirror that doesn't answer is skipped for an hour
SESAME_URLS = ["https://cds.unistra.fr/cgi-bin/nph-sesame/-oxp/S?",
               "https://vizier.cfa.harvard.edu/viz-bin/nph-sesame/-oxp/S?"]
TAP_URLS = ["https://simbad.cds.unistra.fr/simbad/sim-tap/sync",
            "https://simbad.cfa.harvard.edu/simbad/sim-tap/sync"]
MIRROR_RETRY_S = 3600
LY_PER_PC = 3.26156
H0 = 70.0                       # km/s/Mpc, only for galaxies SIMBAD has no distance measurement for
C_KMS = 299_792.458

_lock = threading.Lock()        # wishlist and catalog writes

WISHLIST_HEADER = """\
# Targets you want to image next. The Universe view (python -m photonlog, then "Universe") adds and
# removes entries when you star a target; you can also edit this file by hand.
# id is a catalog id from data/objects.json (targets found online are added there first).
"""


# --- catalog -------------------------------------------------------------------------------

def _raw_objects() -> list[dict]:
    return json.loads(OBJECTS_PATH.read_text(encoding="utf-8"))["objects"]


def object_json(o: dict) -> dict:
    """One catalog object as the page uses it: galactic position and a broad category."""
    l, b = galactic(float(o["ra_deg"]), float(o["dec_deg"]))
    t = o.get("type", "")
    return {
        "id": o["id"],
        "name": o.get("common_name") or o["id"],
        "type": t,
        "category": category_of(t),
        "constellation": o.get("constellation") or None,
        "ra": float(o["ra_deg"]), "dec": float(o["dec_deg"]),
        "l": round(l, 4), "b": round(b, 4),
        "distance_ly": o.get("distance_ly"),
        "magnitude": o.get("magnitude"),
        "size": o.get("size_arcmin"),
        "aliases": o.get("aliases", []),
        "source": o.get("source"),
    }


def add_or_update_object(obj: dict) -> dict:
    """Append an object to data/objects.json, or change fields of an existing one in place.

    The file keeps one object per line, so this edits that single line and leaves the rest of the
    hand-maintained file exactly as it was.
    """
    fields = ("id", "aliases", "common_name", "type", "constellation", "ra_deg", "dec_deg", "distance_ly",
              "size_arcmin", "magnitude", "source")
    with _lock:
        with open(OBJECTS_PATH, encoding="utf-8", newline="") as f:     # keep the file's own line endings
            text = f.read()
        nl = "\r\n" if "\r\n" in text else "\n"
        objects = json.loads(text)["objects"]
        existing = next((o for o in objects if norm(o["id"]) == norm(obj["id"])), None)
        if existing:
            merged = {**existing, **{k: v for k, v in obj.items() if k in fields and k != "id"}}
            line_re = re.compile(r'^(\s*)\{"id": ' + re.escape(json.dumps(existing["id"], ensure_ascii=False)) + r",.*?\}(,?)\s*$",
                                 re.M)
            m = line_re.search(text)
            if not m:
                raise ValueError(f"{existing['id']}: could not find its line in {OBJECTS_PATH.name}")
            text = text[:m.start()] + m[1] + json.dumps(merged, ensure_ascii=False) + m[2] + text[m.end():]
            result = merged
        else:
            for k in ("id", "ra_deg", "dec_deg"):
                if obj.get(k) in (None, ""):
                    raise ValueError(f"a new catalog object needs {k}")
            result = {k: obj[k] for k in fields if obj.get(k) not in (None, "", [])}
            last = text.rstrip().rfind("}", 0, text.rstrip().rfind("]"))
            text = text[:last + 1] + "," + nl + "    " + json.dumps(result, ensure_ascii=False) + text[last + 1:]
        json.loads(text)                                  # never write a file the cards can't read
        OBJECTS_PATH.write_text(text, encoding="utf-8", newline="")
    return object_json(result)


# --- wishlist ------------------------------------------------------------------------------

def load_wishlist() -> list[dict]:
    if not WISHLIST_PATH.exists():
        return []
    raw = yaml.safe_load(WISHLIST_PATH.read_text(encoding="utf-8")) or {}
    out = []
    for e in raw.get("targets") or []:
        e = {"id": e} if isinstance(e, str) else dict(e or {})
        if e.get("id"):
            out.append({"id": str(e["id"]), "note": str(e.get("note") or ""),
                        "added": str(e.get("added") or "")})
    return out


def _save_wishlist(items: list[dict]) -> None:
    rows = [{k: v for k, v in (("id", e["id"]), ("added", e.get("added") or None), ("note", e.get("note") or None))
             if v} for e in items]
    body = yaml.safe_dump({"targets": rows}, allow_unicode=True, sort_keys=False, default_flow_style=False)
    WISHLIST_PATH.write_text(WISHLIST_HEADER + body, encoding="utf-8", newline="\n")


def set_wishlist(obj_id: str, on: bool, note: str | None = None) -> list[dict]:
    with _lock:
        items = load_wishlist()
        hit = next((e for e in items if norm(e["id"]) == norm(obj_id)), None)
        if on and hit is None:
            items.append({"id": obj_id, "note": note or "", "added": date.today().isoformat()})
        elif on and note is not None:
            hit["note"] = note
        elif not on and hit is not None:
            items.remove(hit)
        _save_wishlist(items)
        return items


DEFAULT_MIN_ALT = 30.0          # degrees: below this a target is not worth shooting, unless a site says otherwise


def observing() -> dict:
    """The sites and time zone of config/locations.yaml, for the altitude chart (computed in the page).
    A site may set `min_alt`, the lowest altitude worth shooting from there; its time zone is given when its clock isn't the file's."""
    path = ROOT / "config" / "locations.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    raw = raw or {}
    tz = raw.get("timezone") or "Europe/Berlin"
    sites = {k: {"name": v.get("name", k), "lat": float(v["lat"]), "lon": float(v["lon"]),
                 "min_alt": float(v.get("min_alt", DEFAULT_MIN_ALT)), "timezone": site_zone(v, tz) or None}
             for k, v in (raw.get("sites") or {}).items() if v and v.get("lat") is not None and v.get("lon") is not None}
    return {"timezone": tz, "sites": sites}


def payload() -> dict:
    return {"objects": [object_json(o) for o in _raw_objects()], "wishlist": load_wishlist(), "observing": observing()}


# --- online lookup -------------------------------------------------------------------------

def _get(url: str, timeout: float = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "photonlog"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


_mirror_down: dict[str, float] = {}     # base url -> time it failed


def _get_mirrored(bases: list[str], suffix: str) -> bytes:
    """Ask the first mirror that answers; one that failed is left alone for MIRROR_RETRY_S."""
    now = time.time()
    live = [b for b in bases if now - _mirror_down.get(b, -MIRROR_RETRY_S) >= MIRROR_RETRY_S] or bases
    err: Exception | None = None
    for base in live:
        try:
            data = _get(base + suffix, timeout=10)
            _mirror_down.pop(base, None)
            return data
        except Exception as e:  # noqa: BLE001 - unreachable or busy: try the next mirror
            _mirror_down[base] = time.time()
            err = e
    raise err


def _tap(query: str) -> list[list]:
    qs = urllib.parse.urlencode({"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "json", "QUERY": query})
    return json.loads(_get_mirrored(TAP_URLS, "?" + qs))["data"]


_OTYPES = {
    "HII": "Emission nebula", "RNe": "Reflection nebula", "DNe": "Dark nebula", "PN": "Planetary nebula",
    "SNR": "Supernova remnant", "OpC": "Open cluster", "GlC": "Globular cluster", "Cl*": "Star cluster",
    "As*": "Stellar association", "SBG": "Starburst galaxy", "Sy1": "Seyfert galaxy", "Sy2": "Seyfert galaxy",
    "SyG": "Seyfert galaxy", "IG": "Interacting galaxy", "PaG": "Interacting galaxy", "LSB": "Low surface brightness galaxy",
    "ISM": "Nebula", "Cld": "Nebula", "MoC": "Molecular cloud", "bub": "Nebula", "HH": "Herbig–Haro object",
}
_GALAXY_OTYPES = {"G", "GiG", "GiP", "GiC", "BiC", "IG", "PaG", "SBG", "Sy1", "Sy2", "SyG", "LIN", "AGN", "LSB",
                  "EmG", "H2G", "bCG", "rG", "BCG", "SCG", "GrG", "CGG", "ClG", "G?", "AG?", "SC?", "C?G", "Gr?"}

# catalog designations in the order we'd rather call an object by: (SIMBAD prefix, our format)
_ID_PREFS = [
    (r"^M\s+(\d+)$", "M{}"), (r"^NGC\s+(\d+[A-Z]?)$", "NGC {}"), (r"^IC\s+(\d+[A-Z]?)$", "IC {}"),
    (r"^SH\s+2-(\d+)$", "Sh2-{}"), (r"^Barnard\s+(\d+)$", "B{}"), (r"^LDN\s+(\d+)$", "LDN {}"),
    (r"^LBN\s+(\d+)$", "LBN {}"), (r"^VDB\s+(\d+)$", "vdB {}"), (r"^C\s+(\d+)$", "Caldwell {}"),
    (r"^Mel\s+(\d+)$", "Mel {}"), (r"^Cl\s+Collinder\s+(\d+)$", "Cr {}"), (r"^PN\s+A66\s+(\d+)$", "Abell {}"),
    (r"^HCG\s+(\d+)$", "HCG {}"), (r"^APG\s+(\d+)$", "Arp {}"),
]


# a cluster SIMBAD also lists as one of these is shown as the nebula people photograph (NGC 1333, the Rosette)
_NEBULA_OTYPES = ("RNe", "HII", "DNe", "PN", "SNR", "GNe", "ISM")
_CLUSTER_OTYPES = {"OpC", "Cl*", "As*"}


def _galaxy_shape(morph: str) -> str:
    """SIMBAD's morphology (de Vaucouleurs/Hubble) as a kind: SAB(s)d -> Barred spiral galaxy, E2 -> Elliptical."""
    m = re.sub(r"[\s?:]", "", morph or "")
    if not m:
        return "Galaxy"
    if re.match(r"^(S[AB]?B?0|S0|L)", m):
        return "Lenticular galaxy"
    if re.match(r"^(SB|SAB)", m):
        return "Barred spiral galaxy"
    if re.match(r"^(SA|S[a-d]|Sm|S\(|S$)", m):
        return "Spiral galaxy"
    if re.match(r"^(c?D?E|cE|dE)", m):
        return "Elliptical galaxy"
    if re.match(r"^(I|dIrr|Irr|IAB|IB|Im)", m):
        return "Irregular galaxy"
    return "Galaxy"


def _designations(idents: list[str]) -> list[str]:
    out = []
    for pattern, fmt in _ID_PREFS:
        for i in idents:
            if (m := re.match(pattern, i.strip(), re.I)):
                out.append(fmt.format(m[1]))
    return out


def _clean(ident: str) -> str:
    return re.sub(r"\s+", " ", ident.replace("NAME ", "")).strip()


def _distance_ly(basic: dict, dists: list[list]) -> tuple[float | None, str]:
    values = []
    for d, unit in dists:
        f = {"pc": 1, "kpc": 1e3, "mpc": 1e6}.get(str(unit or "").strip().lower())
        if f and d:
            values.append(float(d) * f * LY_PER_PC)
    if values:
        n = len(values)
        return statistics.median(values), f"SIMBAD, median of {n} distance measurement{'s' if n > 1 else ''}"
    otype = basic.get("otype") or ""
    plx = basic.get("plx_value")
    if plx and plx >= 0.5 and otype not in _GALAXY_OTYPES:
        return 1000.0 / plx * LY_PER_PC, "SIMBAD parallax"
    z = basic.get("rvz_redshift")
    if z and z > 0.001 and otype in _GALAXY_OTYPES:
        return C_KMS * z / H0 * 1e6 * LY_PER_PC, f"SIMBAD redshift (H0 = {H0:.0f})"
    return None, "SIMBAD (no distance)"


def lookup(name: str) -> dict | None:
    """Resolve a name online. Returns an object in data/objects.json's schema, not yet saved."""
    xml = _get_mirrored(SESAME_URLS, urllib.parse.quote(name.strip())).decode("utf-8", "replace")
    m = re.search(r"<oid>(\d+)</oid>", xml)
    if not m:
        return None
    oid = int(m[1])
    queries = {
        "basic": f"SELECT main_id, ra, dec, otype, rvz_redshift, galdim_majaxis, galdim_minaxis, plx_value, morph_type "
                 f"FROM basic WHERE oid = {oid}",
        "dist": f"SELECT dist, unit FROM mesDistance WHERE oidref = {oid}",
        "ids": f"SELECT id FROM ident WHERE oidref = {oid}",
        "flux": f"SELECT flux FROM flux WHERE oidref = {oid} AND filter = 'V'",
        "otypes": f"SELECT otype FROM otypes WHERE oidref = {oid}",
    }
    with ThreadPoolExecutor(5) as ex:
        res = dict(zip(queries, ex.map(_tap, queries.values())))
    if not res["basic"]:
        return None
    cols = ("main_id", "ra", "dec", "otype", "rvz_redshift", "galdim_majaxis", "galdim_minaxis", "plx_value",
            "morph_type")
    basic = dict(zip(cols, res["basic"][0]))
    idents = [r[0] for r in res["ids"]]
    names = [_clean(i) for i in idents if i.startswith("NAME ") and "*" not in i]
    designations = _designations(idents)
    oid_id = designations[0] if designations else (names[0] if names else _clean(basic["main_id"]))
    otype = basic["otype"] or ""
    others = {str(r[0]).strip() for r in res.get("otypes") or []}
    nebula = next((t for t in _NEBULA_OTYPES if t in others), None) if otype in _CLUSTER_OTYPES else None
    if nebula:
        kind = _OTYPES.get(nebula, "Nebula")
    elif otype in _OTYPES:
        kind = _OTYPES[otype]
    elif otype in _GALAXY_OTYPES:
        kind = _galaxy_shape(basic.get("morph_type"))
    elif "*" in otype:
        kind = "Star"
    else:
        kind = otype or "Object"
    dist, source = _distance_ly(basic, res["dist"])
    size = None
    if basic.get("galdim_majaxis"):
        maj, mnr = basic["galdim_majaxis"], basic.get("galdim_minaxis") or basic["galdim_majaxis"]
        size = f"{maj:.3g}×{mnr:.3g}"
    try:
        from astropy.coordinates import SkyCoord, get_constellation
        constellation = get_constellation(SkyCoord(basic["ra"], basic["dec"], unit="deg"))
    except Exception:  # noqa: BLE001 - a nicety
        constellation = ""
    aliases = [a for a in dict.fromkeys([*designations, *names, _clean(basic["main_id"])]) if norm(a) != norm(oid_id)]
    return {
        "id": oid_id,
        "aliases": aliases[:8],
        "common_name": names[0] if names else oid_id,
        "type": kind,
        "constellation": constellation,
        "ra_deg": round(float(basic["ra"]), 4),
        "dec_deg": round(float(basic["dec"]), 4),
        "distance_ly": int(float(f"{dist:.3g}")) if dist else None,      # three significant figures
        "size_arcmin": size,
        "magnitude": round(float(res["flux"][0][0]), 2) if res["flux"] and res["flux"][0][0] is not None else None,
        "source": f"{source}, {date.today().isoformat()}",
    }


# --- export ---------------------------------------------------------------------------------

EXPORT_W, EXPORT_H = 1080, 1350


def export_png(base_url: str, state: str, scales: tuple[int, ...] = (1, 2)) -> list[Path]:
    """Screenshot the Universe page in its 1080×1350 export layout (headless Chromium, software WebGL)."""
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    stem = f"{datetime.now():%Y-%m-%d_%H%M%S}_universe"
    return [_screenshot(f"{base_url}universe.html?export=1#{state}",
                        EXPORT_DIR / (f"{stem}.png" if scale == 1 else f"{stem}@{scale}x.png"), scale)
            for scale in scales]


def export_card(base_url: str, key: str, out: Path, header: dict[str, str], photo: str | None = None,
                scale: int = 1, size: tuple[int, int] = (EXPORT_W, EXPORT_H)) -> Path:
    """One target's card for the Cards panel: only that target in the sky, its photo on the ring, and the
    header the panel worded (eyebrow, title with *accent*, sub). size: the card's (1080 × 1440 for 3:4); the page
    lays itself out in whatever window it gets."""
    from urllib.parse import urlencode
    q = urlencode({"export": 1, "only": key, **({"photo": photo} if photo else {}), **header})
    return _screenshot(f"{base_url}universe.html?{q}", out, scale, size)


def _screenshot(url: str, path: Path, scale: int, size: tuple[int, int] = (EXPORT_W, EXPORT_H)) -> Path:
    from playwright.sync_api import sync_playwright

    path.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                                          "--ignore-gpu-blocklist"])
        try:
            page = browser.new_page(viewport={"width": size[0], "height": size[1]}, device_scale_factor=scale)
            page.goto(url, wait_until="load")
            page.wait_for_function("window.__universeReady === true", timeout=60_000)
            page.screenshot(path=str(path), clip={"x": 0, "y": 0, "width": size[0], "height": size[1]})
        finally:
            browser.close()
    return path

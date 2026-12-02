"""Other telescopes' pictures of exactly your field, to see next to your own photo on the target page.

CDS's hips2fits service cuts any HiPS (a sky survey, or a mosaic of pointed observations) to any WCS,
so the cutout is given the plate solve's own: the same centre, scale and rotation as the picture as you
see it, and the two line up star for star. Only the solve's linear part is kept (no SIP distortion
terms); across a Seestar frame that is off by about a pixel of the cutout at most.

Per image (or per crop of it):
- the sky survey, always there: DSS2 in colour for a whole frame (on a wide field Pan-STARRS's colour
  images turn blue and harsh, and break up round bright stars: the Pleiades come out in diamonds), and
  Pan-STARRS1 for a crop, where it is the sharpest (DSS2 is soft and burns the cores out). DSS2 also
  where Pan-STARRS doesn't reach.
- the Legacy Surveys (DECam, BASS, MzLS), beside it wherever they cover at least half the field: deeper and
  finer than Pan-STARRS, which makes a real difference for the faint galaxies of a crop.
- Hubble or Webb, when their outreach images (the press photos, placed on the sky) or Hubble's PHAT
  survey of Andromeda cover enough of the field. They only cover small patches of sky, so a whole frame
  almost never gets one; then the close-up: the piece of them that shows the frame's own target (a
  Hubble picture of NGC 7331's core, say), cut out with the same piece of your photo. CDS's MocServer
  says which HiPS reach a field before anything is downloaded. Hubble's archive mosaic (every observation
  stitched together) is left out: its seams and odd colours spoil the comparison.

Each source keeps the credit and terms a card or a post would need (see `Source`), and the links the
viewer offers: the original image (Hubble's outreach HiPS keeps an index of the press photos behind each
patch of sky, so the link goes to that photo's own page on esahubble.org), and ESASky opened on the same
field with that telescope's layer, to explore further. Cutouts are kept in
cache/survey/ (fetched once, on the first look): <image stem>[_<box>]_<source>.jpg, and for Hubble/Webb
a <…>_deep.json saying which one was picked (or that none covers the field) and the close-up, if any,
with your photo's piece as <…>_<box>_photo.jpg.
"""

from __future__ import annotations

import fnmatch
import io
import json
import math
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..core.paths import CACHE_DIR
from . import platesolve

SURVEY_DIR = CACHE_DIR / "survey"
HIPS2FITS = "https://alasky.cds.unistra.fr/hips-image-services/hips2fits"
MOCSERVER = "https://alasky.cds.unistra.fr/MocServer/query"


@dataclass(frozen=True)
class Source:
    key: str
    hips: str               # the HiPS id at CDS (a pattern: the matching ones that reach the field, NIRCam-MIRI first)
    name: str               # as the page says it
    credit: str             # the line a card or a post must carry
    terms: str              # what may be done with it
    south: float = -90.0    # the southernmost declination it covers (whole-sky surveys)
    min_cover: float = 0.0  # the share of the field it must cover to be shown (pointed observations)
    note: str = ""          # said under the picture, when there is something to warn about
    esasky: str = ""        # ESASky's layer for the same telescope, for "Explore in ESASky"
    image_url: str = ""     # the original image's page, {name} from the HiPS's index of what is behind it
    page: str = ""          # the original image's page, when it is always the same one
    search: str = ""        # else a search for the target there, {q}
    viewer: str = ""        # the survey's own viewer on the same field, {ra} {dec} {zoom}


# the sky survey: DSS2 for a field wider than WIDE_ARCMIN, else the first whose sky reaches the whole field
WIDE_ARCMIN = 30
SURVEYS = [
    Source("panstarrs", "CDS/P/PanSTARRS/DR1/color-z-zg-g", "Pan-STARRS1",
           "Pan-STARRS1 Surveys (PS1), Institute for Astronomy, University of Hawaii; via CDS hips2fits",
           "Public data; acknowledge PS1.", south=-29.5, esasky="PanSTARRS DR1 color (i, r, g)"),
    Source("dss2", "CDS/P/DSS2/color", "DSS2",
           "Digitized Sky Survey (DSS2): Palomar and UK Schmidt plates, digitized by STScI; via CDS hips2fits",
           "Non-commercial use with credit; commercial use needs permission.", esasky="DSS2 color"),
]
# a second survey beside it, where it reaches: deeper and finer than Pan-STARRS (DECam, BASS and MzLS stacked, 0.26″
# per px), with real colour; the faint galaxies of the crops are far clearer in it. A field it only partly
# covers (gaps between its tiles, the edge of its sky) is left out.
LEGACY = Source("legacy", "CDS/P/DESI-Legacy-Surveys/DR11/color", "Legacy Surveys",
                "The DESI Legacy Imaging Surveys (DECaLS, BASS, MzLS: NOIRLab, University of Arizona, Lawrence Berkeley "
                "National Laboratory); via CDS hips2fits",
                "Public data; acknowledge the Legacy Surveys (legacysurvey.org/acknowledgment).", min_cover=0.5,
                viewer="https://www.legacysurvey.org/viewer?ra={ra:.5f}&dec={dec:.5f}&zoom={zoom}")
LEGACY_FINEST = 0.26     # arcsec per px: the survey's own pixels
LEGACY_VERSION = 7     # bump when what legacy() keeps changes
# Hubble or Webb: the first that covers enough of the field
DEEP = [
    # one object's own colour composite (Stephan's Quintet, the Cartwheel, …): the press photo as released
    Source("jwst", "CDS/P/JWST/*/NIRCam*", "Webb",
           "NASA, ESA, CSA, STScI (Webb outreach images); via CDS hips2fits",
           "NASA images are public domain (no implied endorsement); ESA/Webb images are CC BY 4.0. "
           "Check the image's own credit line before posting it.", min_cover=0.3,
           esasky="JWST NIRCam Imaging", search="https://esawebb.org/images/?search={q}"),
    # every outreach image in one layer: where they overlap, any of them may come out on top
    Source("jwstepo", "CDS/P/JWST/EPO", "Webb",
           "NASA, ESA, CSA, STScI (Webb outreach images); via CDS hips2fits",
           "NASA images are public domain (no implied endorsement); ESA/Webb images are CC BY 4.0. "
           "Check the image's own credit line before posting it.", min_cover=0.3,
           esasky="JWST NIRCam Imaging", search="https://esawebb.org/images/?search={q}"),
    Source("hst", "CDS/P/HST/EPO", "Hubble",
           "NASA, ESA, STScI (Hubble outreach images); via CDS hips2fits",
           "NASA images are public domain (no implied endorsement); ESA/Hubble images are CC BY 4.0. "
           "Check the image's own credit line before posting it.", min_cover=0.3, esasky="HST ACS",
           image_url="https://esahubble.org/images/{name}/", search="https://esahubble.org/images/?search={q}"),
    Source("phat", "CDS/P/HST/PHAT/color", "Hubble",
           "NASA, ESA, the PHAT team (J. Dalcanton et al., University of Washington); via CDS hips2fits",
           "Public archive data (Hubble's PHAT treasury programme); credit NASA, ESA and the PHAT team.",
           min_cover=0.3, note="PHAT, its survey of Andromeda's disc", esasky="HST ACS",
           page="https://esahubble.org/images/heic1502a/"),
]
DEEP_VERSION = 5        # bump when what deep() keeps changes, so kept answers are worked out again
DEEP_RECHECK_DAYS = 30  # a kept "neither Hubble nor Webb covers it" is asked again after this long
DEEP_CANARY = "CDS/P/DSS2/color"   # all-sky: MocServer always lists it, so a list without it is a bad answer
CLOSE_MIN_ARCMIN = 3     # a close-up's box round the target: its size × CLOSE_MARGIN, at least this
CLOSE_MARGIN = 1.2
FINDER_ORDER = 8         # the HEALPix level the index of a HiPS's original images is read at (about 14′ cells)
ESA_ID = re.compile(r"[a-z]+\d+[a-z]?")      # an ESA/Hubble image id: potw1908a, heic1502a, opo0501a
PROBE_SIDE = 800         # px, the quick look that finds where Hubble or Webb have data
CLOSE_FILL = 0.15        # the share of the close-up their data must fill: not a few scraps far apart
LONG_SIDE = 1600         # px, the cutout's long side at most
FINEST_ARCSEC = 0.5      # a survey no finer than this per px: Pan-STARRS's own pixels are 0.25″, its seeing about 1″
DEEP_FINEST = 0.05       # Hubble and Webb: down to their own pixels, about 0.05″


class SurveyError(RuntimeError):
    """Something the page should say in plain words."""


def _tan_header(sol: dict, box: list[int], size: tuple[int, int]) -> dict:
    """A TAN WCS for a cutout of size (w, h) showing box [x0, y0, x1, y1] of the picture as you see it
    (y down); in FITS order, row 1 at the bottom."""
    x0, y0, x1, y1 = box
    w, h = size
    sx, sy = (x1 - x0) / w, (y1 - y0) / h
    wcs = platesolve._wcs(sol)
    # the cutout's pixels -> the solve's own pixels is affine (a scale, flips, maybe a transpose): fit it on three points
    out = np.array([[0.0, 0.0], [w - 1.0, 0.0], [0.0, h - 1.0]])
    shown_x, shown_y = x0 + (out[:, 0] + 0.5) * sx - 0.5, y0 + (h - 1 - out[:, 1] + 0.5) * sy - 0.5
    t = platesolve._transform(sol)
    px, py = shown_x.copy(), shown_y.copy()
    if t["flip_x"]:
        px = sol["width"] - 1 - px
    if t["flip_y"]:
        py = sol["height"] - 1 - py
    if t["transpose"]:
        px, py = py, px
    A = np.linalg.solve(np.c_[out, np.ones(3)], np.c_[px, py])         # rows: d/dx, d/dy, offset
    lin, off = A[:2].T, A[2]                                            # solve px = lin @ out + off
    cd = wcs.wcs.cd if wcs.wcs.has_cd() else wcs.wcs.get_pc() * wcs.wcs.cdelt[:, None]
    crpix0 = wcs.wcs.crpix - 1                                          # 0-based, in the solve's pixels
    ref = np.linalg.solve(lin, crpix0 - off)                            # the same point in the cutout's pixels
    new_cd = cd @ lin
    return {"NAXIS": 2, "NAXIS1": w, "NAXIS2": h, "CTYPE1": "RA---TAN", "CTYPE2": "DEC--TAN",
            "CUNIT1": "deg", "CUNIT2": "deg", "CRVAL1": float(wcs.wcs.crval[0]), "CRVAL2": float(wcs.wcs.crval[1]),
            "CRPIX1": float(ref[0] + 1), "CRPIX2": float(ref[1] + 1),
            "CD1_1": float(new_cd[0, 0]), "CD1_2": float(new_cd[0, 1]),
            "CD2_1": float(new_cd[1, 0]), "CD2_2": float(new_cd[1, 1])}


def _size(sol: dict, box: list[int], finest: float) -> tuple[int, int]:
    bw, bh = box[2] - box[0], box[3] - box[1]
    arcsec = sol["scale_arcsec"] * max(bw, bh)
    long_side = max(1, min(LONG_SIDE, math.ceil(arcsec / finest)))
    k = long_side / max(bw, bh)
    return max(1, round(bw * k)), max(1, round(bh * k))


def _field(sol: dict, box: list[int]) -> tuple[float, float, float]:
    """The box's centre (RA, Dec) and the radius of the circle round it, in degrees."""
    ra, dec = platesolve.image_to_sky(sol, [(box[0] + box[2]) / 2], [(box[1] + box[3]) / 2])
    radius = sol["scale_arcsec"] * math.hypot(box[2] - box[0], box[3] - box[1]) / 2 / 3600
    return float(ra[0]), float(dec[0]), radius


def _get(url: str, params: dict, what: str) -> bytes:
    req = urllib.request.Request(f"{url}?{urllib.parse.urlencode(params)}", headers={"User-Agent": "photonlog"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return r.read()
    except OSError as e:
        raise SurveyError(f"Couldn't reach CDS for {what} ({e}).") from e


def _fetch(src: Source, sol: dict, box: list[int], size: tuple[int, int], fmt: str, hips: str | None = None,
           head: dict | None = None) -> bytes:
    return _get(HIPS2FITS, {"hips": hips or src.hips, "width": size[0], "height": size[1], "format": fmt,
                            "wcs": json.dumps(head or _tan_header(sol, box, size))}, f"the {src.name} picture")


def _save(out: Path, data: bytes) -> None:
    SURVEY_DIR.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(out)


KEPT = ("cover", "field", "names", "ack", "q", "unmirrored")   # what a picture's record keeps besides its file and size


def _info(src: Source, file: str, size: tuple[int, int], **rec) -> dict:
    """A picture for the page: its file, the source's words and the links, from rec {cover, field: [ra, dec,
    fov], names: the original images behind it, ack: the HiPS's own page for it, q: the target's name,
    unmirrored: the ones put the right way round (see _realign)}."""
    rec = {k: v for k, v in rec.items() if k in KEPT and v is not None}
    note = [src.note] if src.note else []
    note += [f"{n or 'one of its pictures'} is mirrored at CDS, shown the right way round" for n in rec.get("unmirrored", [])]
    return {"source": src.key, "file": file, "survey": src.name, "credit": src.credit, "terms": src.terms,
            "note": "; ".join(note), "size": list(size), **rec, "links": _links(src, rec)}


def _links(src: Source, rec: dict) -> list[dict]:
    out = []
    names = [n for n in rec.get("names", []) if ESA_ID.fullmatch(n)]
    if src.image_url and names:
        out += [{"label": "The original image" + (f" ({n})" if len(names) > 1 else ""), "url": src.image_url.format(name=n)}
                for n in names]
    elif src.page or rec.get("ack"):
        out.append({"label": "The original image", "url": src.page or rec["ack"]})
    elif src.search and rec.get("q"):
        site = urllib.parse.urlsplit(src.search).netloc
        out.append({"label": f"The original image: search {site}",
                    "url": src.search.format(q=urllib.parse.quote_plus(rec["q"]))})
    if src.viewer and rec.get("field"):
        ra, dec, fov = rec["field"]
        # the viewer's zoom 14 is 0.262″ per px, and each step down doubles it; the page is about 1000 px wide
        zoom = min(16, max(1, round(14 - math.log2(max(fov * 3600, 1) / 262))))
        out.append({"label": f"Explore in the {src.name} viewer", "url": src.viewer.format(ra=ra, dec=dec, zoom=zoom)})
    if src.esasky and rec.get("field"):
        ra, dec, fov = rec["field"]
        out.append({"label": "Explore in ESASky", "url": "https://sky.esa.int/esasky/?" + urllib.parse.urlencode(
            {"target": f"{ra:.5f} {dec:+.5f}", "hips": src.esasky, "fov": f"{fov:.3f}", "cooframe": "J2000", "sci": "true"})})
    return out


def _view(sol: dict, box: list[int]) -> list[float]:
    """The box's centre and a field of view that holds it, in degrees, for ESASky."""
    ra, dec, _ = _field(sol, box)
    return [round(ra, 5), round(dec, 5), round(sol["scale_arcsec"] * max(box[2] - box[0], box[3] - box[1]) / 3600 * 1.1, 4)]


def _nest(order: int, ra: float, dec: float) -> int:
    """The HEALPix cell (nested scheme) holding ra, dec at order: what a HiPS's index is filed by."""
    nside = 1 << order
    z, phi = math.sin(math.radians(dec)), math.radians(ra)
    za, tt = abs(z), (phi % (2 * math.pi)) / (math.pi / 2)
    if za <= 2 / 3:
        t1, t2 = nside * (0.5 + tt), nside * z * 0.75
        jp, jm = int(t1 - t2), int(t1 + t2)
        ifp, ifm = jp // nside, jm // nside
        face = (ifp | 4) if ifp == ifm else (ifp if ifp < ifm else ifm + 8)
        ix, iy = jm & (nside - 1), nside - (jp & (nside - 1)) - 1
    else:
        ntt = min(3, int(tt))
        tmp = nside * math.sqrt(3 * (1 - za))
        jp, jm = min(int((tt - ntt) * tmp), nside - 1), min(int((1 - tt + ntt) * tmp), nside - 1)
        face, ix, iy = (ntt, nside - jm - 1, nside - jp - 1) if z >= 0 else (ntt + 8, jp, jm)
    bits = 0
    for b in range(order):
        bits |= ((ix >> b) & 1) << (2 * b) | ((iy >> b) & 1) << (2 * b + 1)
    return face * nside * nside + bits


def _originals(meta: dict, field: list[float]) -> list[str]:
    """The original images a HiPS made the middle of a field from, by their own names (at most 3); none
    when the HiPS keeps no index of them."""
    finder = meta.get("hips_progenitor_url")
    if not finder:
        return []
    n = _nest(FINDER_ORDER, field[0], field[1])
    try:
        text = _get(f"{finder}/Norder{FINDER_ORDER}/Dir{n // 10000 * 10000}/Npix{n}", {}, "the original images").decode()
    except SurveyError:
        return []
    names = []
    for line in text.splitlines():
        try:
            name = json.loads(line).get("name")
        except ValueError:
            continue
        if name and name not in names:
            names.append(name)
    return names[:3]


def _picture(key: str, file: str) -> tuple[Path, list[int] | None, dict | None, str]:
    """The image and box behind one of a target's pictures, as the page names it: a processed image (the
    whole of it, and the target itself for a close-up) or a crop (its box in the image it was cut from)."""
    import re

    from ..core.catalog import Catalog
    from .build import DATA_PATH
    from .crops import _frame_path

    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    t = next((t for t in data["targets"] if t["key"] == key), None)
    v = next((v for v in (t or {}).get("versions", []) if v.get("file") == file and v.get("kind") in ("final", "crop")), None)
    if v is None:
        raise SurveyError(f"{file} is not a processed image of {key} (press Rescan?)")
    if v["kind"] == "crop":
        return _frame_path(v["frame"]["path"]), v["frame"]["box"], None, t["name"]
    o = Catalog().find(t.get("id") or t["name"])
    major = re.match(r"[\d.]+", str(o.size_arcmin or "")) if o else None
    obj = {"name": t["name"], "ra": o.ra_deg, "dec": o.dec_deg, "size": float(major[0]) if major else None} if o else None
    return _frame_path(v["path"]), None, obj, t["name"]


def _solved(image: Path, box: list[int] | None) -> tuple[dict, list[int], str]:
    sol = platesolve.load(image)
    if sol is None:
        raise SurveyError(f"{image.name} is not plate-solved yet.")
    box = [int(round(v)) for v in (box or [0, 0, sol["width"], sol["height"]])]
    whole = box == [0, 0, sol["width"], sol["height"]]
    return sol, box, f"{image.stem}{'' if whole else '_' + '-'.join(map(str, box))}"


def _fresh(path: Path, image: Path) -> bool:
    return path.exists() and path.stat().st_mtime >= image.stat().st_mtime


def for_version(key: str, file: str) -> dict:
    return cutout(*_picture(key, file)[:2])


def deep_for_version(key: str, file: str) -> dict:
    return deep(*_picture(key, file))


def cutout(image: Path, box: list[int] | None = None) -> dict:
    """The sky survey's picture of image (or of box [x0, y0, x1, y1] in it, in pixels as shown), fetched
    once. Returns {"file": name in SURVEY_DIR, "survey", "credit", "terms", "note", "size": [w, h]}."""
    sol, box, stem = _solved(image, box)
    _, dec, radius = _field(sol, box)
    wide = sol["scale_arcsec"] * max(box[2] - box[0], box[3] - box[1]) / 60 > WIDE_ARCMIN
    src = next(s for s in SURVEYS if dec - radius >= s.south and not (wide and s.key == "panstarrs"))
    out = SURVEY_DIR / f"{stem}_{src.key}.jpg"
    size = _size(sol, box, FINEST_ARCSEC)
    if not _fresh(out, image):
        _save(out, _fetch(src, sol, box, size, "jpg"))
    return _info(src, out.name, size, field=_view(sol, box))


def legacy_for_version(key: str, file: str) -> dict:
    return legacy(*_picture(key, file)[:2])


def legacy(image: Path, box: list[int] | None = None) -> dict:
    """The Legacy Surveys' picture of image (or of box in it), when they cover enough of it; fetched once.
    Returns {"picture": {…as cutout()} | None}."""
    sol, box, stem = _solved(image, box)
    known = SURVEY_DIR / f"{stem}_legacy.json"
    if _fresh(known, image):
        found = json.loads(known.read_text(encoding="utf-8"))
        if found.get("v") == LEGACY_VERSION:
            p = found["picture"]
            return {"picture": p and _info(LEGACY, p["file"], tuple(p["size"]), **{k: p[k] for k in KEPT if k in p})}
    size = _size(sol, box, LEGACY_FINEST)
    rgba, _ = _rgba(LEGACY, LEGACY.hips, sol, box, size)
    # where there is no data, its tiles are not transparent: they are filled flat with grey or dark red, which
    # would pass for "covered". Real data always has noise: only those blocks count, the rest goes black.
    real = _textured(rgba)
    picture = None
    if real.mean() >= LEGACY.min_cover and _plausible(rgba, real, sol, box, size):
        out = SURVEY_DIR / f"{stem}_{LEGACY.key}.jpg"
        _save_jpeg(out, np.where(real[..., None], rgba[..., :3], 0).astype(np.uint8))
        picture = {"file": out.name, "size": list(size), "cover": round(float(real.mean()), 2), "field": _view(sol, box)}
    _save(known, json.dumps({"v": LEGACY_VERSION, "picture": picture}).encode("utf-8"))
    return {"picture": picture and _info(LEGACY, picture["file"], size, cover=picture["cover"], field=picture["field"])}


def deep(image: Path, box: list[int] | None = None, obj: dict | None = None, name: str | None = None) -> dict:
    """Hubble's or Webb's picture of the same field, when one covers enough of it (see DEEP); else, given
    the frame's own target obj {name, ra, dec, size (′)}, the close-up: their piece of it next to the same
    piece of your photo. Fetched once. Returns {"picture": {…as cutout(), "cover"} | None,
    "closeup": {"object", "photo": {file, size}, "region": [x0, y0, x1, y1] of your photo, "picture": {…}} | None}."""
    sol, box, stem = _solved(image, box)
    known = SURVEY_DIR / f"{stem}_deep.json"
    if _fresh(known, image):
        found = json.loads(known.read_text(encoding="utf-8"))
        # "neither covers it" is asked again after a while: new pictures are added, and a bad day at CDS can
        # pass for a real "none" (see _tries)
        nothing = not found.get("picture") and not found.get("closeup")
        if found.get("v") == DEEP_VERSION and not (nothing and time.time() - known.stat().st_mtime > DEEP_RECHECK_DAYS * 86400):
            return _words(found)
    picture = _field_picture(sol, image, box, stem, name)
    closeup = _closeup(sol, image, stem, obj) if picture is None and obj else None
    found = {"v": DEEP_VERSION, "picture": picture, "closeup": closeup}
    _save(known, json.dumps(found).encode("utf-8"))
    return _words(found)


def deep_known(key: str, file: str) -> dict | None:
    """deep_for_version's answer if it was looked up already (nothing is fetched), else None. Raises
    SurveyError for an image that can't have one (not plate-solved, not a processed image or a crop)."""
    image, box, _, _ = _picture(key, file)
    sol, box, stem = _solved(image, box)
    known = SURVEY_DIR / f"{stem}_deep.json"
    if _fresh(known, image):
        found = json.loads(known.read_text(encoding="utf-8"))
        if found.get("v") == DEEP_VERSION:
            return _words(found)
    return None


def known_for_version(key: str, file: str) -> dict:
    """Every other telescope's picture of one of a target's pictures that is on this PC already (nothing is fetched:
    only what the page looked up), for the phone's copy: {"pictures": [the sky survey, the Legacy Surveys, Hubble or
    Webb, each as cutout()], "closeup": as deep()'s, or None}. Raises SurveyError for an image that can't have them."""
    image, box, _, _ = _picture(key, file)
    sol, box, stem = _solved(image, box)
    pictures = []
    _, dec, radius = _field(sol, box)
    wide = sol["scale_arcsec"] * max(box[2] - box[0], box[3] - box[1]) / 60 > WIDE_ARCMIN
    src = next(s for s in SURVEYS if dec - radius >= s.south and not (wide and s.key == "panstarrs"))
    out = SURVEY_DIR / f"{stem}_{src.key}.jpg"
    if _fresh(out, image):
        pictures.append(_info(src, out.name, _size(sol, box, FINEST_ARCSEC), field=_view(sol, box)))
    known = SURVEY_DIR / f"{stem}_legacy.json"
    if _fresh(known, image):
        p = json.loads(known.read_text(encoding="utf-8"))
        p = p.get("picture") if p.get("v") == LEGACY_VERSION else None
        if p and (SURVEY_DIR / p["file"]).exists():
            pictures.append(_info(LEGACY, p["file"], tuple(p["size"]), **{k: p[k] for k in KEPT if k in p}))
    deep = deep_known(key, file) or {"picture": None, "closeup": None}
    if deep["picture"] and (SURVEY_DIR / deep["picture"]["file"]).exists():
        pictures.append(deep["picture"])
    c = deep["closeup"]
    closeup = c if c and all((SURVEY_DIR / f).exists() for f in (c["photo"]["file"], c["picture"]["file"])) else None
    return {"pictures": pictures, "closeup": closeup}


def compare_for_version(key: str, file: str) -> dict | None:
    """The two pictures of a Seestar-against-Hubble card: Hubble's or Webb's of the field (or, for a whole
    frame, their close-up of its target) and the same piece of your photo. Fetched once, as deep().
    Returns {"theirs": path, "mine": path, "box": [x0, y0, x1, y1] to cut from mine or None, "source": the
    DEEP key, "survey", "credit", "terms"}, or None when neither telescope has the field."""
    found = deep_for_version(key, file)
    if found["picture"]:
        p = found["picture"]
        image, box, _, _ = _picture(key, file)
        mine, cut = str(image), box
    elif found["closeup"]:
        p = found["closeup"]["picture"]
        mine, cut = str(SURVEY_DIR / found["closeup"]["photo"]["file"]), None
    else:
        return None
    return {"theirs": str(SURVEY_DIR / p["file"]), "mine": mine, "box": cut, "source": p["source"],
            "survey": p["survey"], "credit": p["credit"], "terms": p["terms"]}


def _words(found: dict) -> dict:
    """The credits as the code has them now, not as they were kept."""
    def fresh(p):
        src = next((s for s in DEEP if p and s.key == p.get("source")), None)
        return src and _info(src, p["file"], tuple(p["size"]), **{k: p[k] for k in KEPT if k in p})
    c = found.get("closeup")
    close = c and fresh(c["picture"]) and {**c, "picture": fresh(c["picture"])}
    return {"picture": fresh(found.get("picture")), "closeup": close or None}


def _tries(sol: dict, box: list[int]) -> list[tuple[Source, str, dict]]:
    """The DEEP sources that reach box, as (source, HiPS id, its record at CDS), in order. Asks for an all-sky
    survey too (DEEP_CANARY): when MocServer is having a bad day it can answer with an empty list rather than an
    error, which would pass for "neither covers it" and be kept; without the canary the answer is not trusted."""
    ra, dec, radius = _field(sol, box)
    what = "the list of Hubble and Webb pictures"
    try:
        records = json.loads(_get(MOCSERVER, {"RA": ra, "DEC": dec, "SR": radius, "intersect": "overlaps", "fmt": "json",
                                              "get": "record", "fields": "ID,hips_progenitor_url,obs_ack_url",
                                              "expr": " || ".join(f"ID={h}" for h in [DEEP_CANARY, *(s.hips for s in DEEP)])},
                                    what))
        reach = {r["ID"]: r for r in records}
    except (ValueError, TypeError, KeyError) as e:
        raise SurveyError(f"Couldn't reach CDS for {what} (an answer it couldn't read).") from e
    if DEEP_CANARY not in reach:
        raise SurveyError(f"Couldn't reach CDS for {what} (it answered with an incomplete list).")
    reach.pop(DEEP_CANARY)
    return [(src, hips, reach[hips]) for src in DEEP
            for hips in sorted(fnmatch.filter(reach, src.hips), key=lambda h: (-len(h), h))]


def _rgba(src: Source, hips: str, sol: dict, box: list[int], size: tuple[int, int],
          head: dict | None = None) -> tuple[np.ndarray, np.ndarray]:
    """The cutout, and where it has data."""
    from PIL import Image

    rgba = np.asarray(Image.open(io.BytesIO(_fetch(src, sol, box, size, "png", hips, head))).convert("RGBA"))
    return rgba, _covered(rgba)


def _covered(rgba: np.ndarray) -> np.ndarray:
    return (rgba[..., 3] > 0) & (rgba[..., :3].max(axis=-1) > 8)


# The outreach HiPS places each press photo on the sky by the coordinates it was published with, and a few were
# published mirrored (NGC 281's globule, opo0613a or potw1115a): their piece of a cutout then matches nothing in
# your photo. So each original image's piece (its footprint, from the HiPS's index) is checked against your photo
# by the shapes they share (nebulae, dust lanes; colours differ too much between telescopes). One that matches
# poorly as placed is searched for: turned every REALIGN_STEP degrees, either way round, and slid, on a quick look
# REALIGN_SIDE px long, then finer. When it fits well that way, the same piece of sky is fetched again through
# that turn (the WCS asked of hips2fits carries it), so it comes at full resolution and whole, and is put in
# under the pieces that were right.
REALIGN_SIDE = 256       # px, the quick look
REALIGN_FINE = 640       # px at most, the finer look (no finer than your photo's piece)
REALIGN_STEP = 3         # degrees between the turns tried on the quick look
REALIGN_BAD = 0.5        # a piece whose shapes follow your photo's less than this (correlation) as placed…
REALIGN_GOOD = 0.75      # …and at least this once turned or mirrored, by REALIGN_GAIN more, is put back
REALIGN_GAIN = 0.3
REALIGN_MIN = 0.03       # a piece smaller than this share of the cutout is left as it is
REALIGN_REACH = 0.5      # the farthest it may be slid, as a share of the cutout's sides


def _shapes(gray: np.ndarray, valid: np.ndarray | None = None) -> np.ndarray:
    """The shapes in a picture (0..255), stars smoothed out and the broad glow taken off: what two telescopes'
    pictures of the same sky share whatever their colours. Outside valid it is filled with the mean, so the
    edge of the data draws no shape of its own."""
    from PIL import Image, ImageFilter

    g = gray.astype(float)
    if valid is not None:
        g = np.where(valid, g, g[valid].mean() if valid.any() else 0.0)
    im = Image.fromarray(np.clip(g, 0, 255).astype(np.uint8)).filter(ImageFilter.MedianFilter(5))
    side = max(g.shape)
    return (np.asarray(im.filter(ImageFilter.GaussianBlur(side / 100)), float)
            - np.asarray(im.filter(ImageFilter.GaussianBlur(side / 6)), float))


def _shrink(a: np.ndarray, shape: tuple[int, int], mode: str = "F") -> np.ndarray:
    from PIL import Image

    im = Image.fromarray(a.astype(np.float32) if mode == "F" else a.astype(np.uint8))
    return np.asarray(im.resize((shape[1], shape[0]), Image.Resampling.BOX if mode == "F" else Image.Resampling.LANCZOS), float)


def _warp(a: np.ndarray, M: np.ndarray, o: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    """a moved so that its pixel p lands on M p + o (pixel centres at whole numbers, y down); 0 where nothing lands."""
    from PIL import Image

    Mi = np.linalg.inv(M)
    k = -Mi @ o + 0.5 - Mi @ [0.5, 0.5]                     # PIL's pixel centres are at half numbers
    im = Image.fromarray(a.astype(np.float32))
    return np.asarray(im.transform((shape[1], shape[0]), Image.Transform.AFFINE,
                                   (Mi[0, 0], Mi[0, 1], k[0], Mi[1, 0], Mi[1, 1], k[1]), Image.Resampling.BILINEAR), float)


def _turn(theta: float, mirror: bool) -> np.ndarray:
    c, s = math.cos(math.radians(theta)), math.sin(math.radians(theta))
    return np.array([[c, -s], [s, c]]) @ np.diag([-1.0 if mirror else 1.0, 1.0])


def _score(f: np.ndarray, t: np.ndarray, m: np.ndarray) -> float:
    """How well shapes t (where m) follow shapes f, as they lie."""
    m = m > 0.5
    if m.sum() < 50:
        return -1.0
    return float(np.corrcoef(f[m], t[m])[0, 1])


class _Slide:
    """The correlation of shapes t (where m) with your photo's f, for every slide of t over f, in one go (FFTs)."""

    def __init__(self, f: np.ndarray):
        self.shape = f.shape
        self.P = (2 * f.shape[0], 2 * f.shape[1])
        v = np.ones_like(f)
        self.Fv, self.Ff, self.Fff = (np.fft.rfft2(a, self.P) for a in (v, f, f * f))

    def best(self, t: np.ndarray, m: np.ndarray) -> tuple[float, float, float]:
        """(correlation, dx, dy): the best slide, t's pixel p over f's p + (dx, dy)."""
        F = lambda a: np.fft.rfft2(a, self.P)
        c = lambda A, B: np.fft.irfft2(np.conj(A) * B, self.P)
        Fm, Fmt, Fmtt = F(m), F(m * t), F(m * t * t)
        n = c(Fm, self.Fv)
        st, sf, stf = c(Fmt, self.Fv), c(Fm, self.Ff), c(Fmt, self.Ff)
        stt, sff = c(Fmtt, self.Fv), c(Fm, self.Fff)
        n_ok = n >= max(50.0, 0.5 * m.sum())                 # at least half of the piece over your photo
        n = np.maximum(n, 1.0)
        r = (stf - st * sf / n) / np.sqrt(np.maximum((stt - st * st / n) * (sff - sf * sf / n), 1e-9))
        h, w = self.shape
        dy = np.fft.fftfreq(self.P[0], 1 / self.P[0])[:, None]
        dx = np.fft.fftfreq(self.P[1], 1 / self.P[1])[None, :]
        r = np.where(n_ok & (abs(dy) <= REALIGN_REACH * h) & (abs(dx) <= REALIGN_REACH * w), r, -1.0)
        iy, ix = np.unravel_index(np.argmax(r), r.shape)

        def peak(a, b, c):                                  # the top of a parabola through three samples
            d = a - 2 * b + c
            return 0.0 if d >= 0 else 0.5 * (a - c) / d
        sy = peak(r[iy - 1, ix], r[iy, ix], r[(iy + 1) % self.P[0], ix])
        sx = peak(r[iy, ix - 1], r[iy, ix], r[iy, (ix + 1) % self.P[1]])
        return float(r[iy, ix]), float(dx[0, ix] + sx), float(dy[iy, 0] + sy)


def _search(f: np.ndarray, t: np.ndarray, m: np.ndarray, angles, mirrors) -> tuple[float, float, bool, np.ndarray]:
    """The turn (and mirroring) and slide that fit shapes t (where m) best to f: (correlation, angle, mirrored,
    the slide)."""
    slide = _Slide(f)
    h, w = f.shape
    c = np.array([(w - 1) / 2, (h - 1) / 2])
    best = (-2.0, 0.0, False, np.zeros(2))
    for mirror in mirrors:
        for theta in angles:
            M = _turn(theta, mirror)
            o = c - M @ c
            r, dx, dy = slide.best(_warp(t, M, o, f.shape), _warp(m, M, o, f.shape))
            if r > best[0]:
                best = (r, theta, mirror, np.array([dx, dy]))
    return best


def _look(photo: np.ndarray, gray: np.ndarray, piece: np.ndarray, side: int):
    """Your photo's shapes and the piece's (gray where piece, the cutout's size), side px long: (k, the look's
    pixels per cutout pixel; the piece's mask, your photo's shapes, the piece's shapes)."""
    H, W = piece.shape
    k = side / max(W, H)
    shape = (max(1, round(H * k)), max(1, round(W * k)))
    m = _shrink(piece.astype(float), shape) > 0.5
    return k, m, _shapes(_shrink(photo, shape, "L")), _shapes(_shrink(gray, shape, "L"), m)


def _placement(photo: np.ndarray, gray: np.ndarray, piece: np.ndarray) -> dict:
    """How a piece of their picture (gray where piece, the cutout's size) sits against your photo (gray, any size,
    the same box): {"placed": correlation as placed, "r": the best mirrored, and M, o: where the piece's pixel p
    belongs, M p + o in the cutout's pixels; M None when it is best left as it is}. Only mirrored ones are put
    back: a piece of two pictures (one right, one not) can also fit somewhere turned, by chance."""
    k, m, fs, ts = _look(photo, gray, piece, REALIGN_SIDE)
    placed = _score(fs, ts, m)
    out = {"placed": round(placed, 3), "r": round(placed, 3), "M": None, "o": None}
    if placed >= REALIGN_BAD:
        return out
    r, theta, _, _ = _search(fs, ts, m.astype(float), range(0, 360, REALIGN_STEP), (True,))
    out["r"] = round(r, 3)
    if r < REALIGN_GOOD - 0.1:                              # nowhere near: not worth the finer look
        return out
    k, m, fs, ts = _look(photo, gray, piece, min(REALIGN_FINE, max(photo.shape)))
    r, theta, _, s = _search(fs, ts, m.astype(float), np.arange(-REALIGN_STEP, REALIGN_STEP + 0.01, 0.25) + theta, (True,))
    out.update(r=round(r, 3), theta=round(float(theta) % 360, 2))
    if r < REALIGN_GOOD or r - placed < REALIGN_GAIN:
        return out
    # from the look's pixels (turned round its middle, then slid) to the cutout's
    h, w = m.shape
    M = _turn(theta, True)
    c = np.array([(w - 1) / 2, (h - 1) / 2])
    o_look = c - M @ c + s
    d = np.full(2, 0.5 * k - 0.5)                           # a cutout pixel p is the look's k p + d
    out.update(M=M, o=(M @ d + o_look - d) / k)
    return out


def _turned_header(head: dict, M: np.ndarray, o: np.ndarray) -> dict:
    """head (a _tan_header) for a cutout whose pixel q shows what head's pixel M⁻¹(q − o) does (as you see them)."""
    h = head["NAXIS2"]
    D, e = np.diag([1.0, -1.0]), np.array([0.0, h - 1.0])   # as you see it <-> FITS order, both ways
    L = np.linalg.inv(M)
    A, b = D @ L @ D, D @ L @ e - D @ L @ o + e             # FITS pixel q -> head's FITS pixel A q + b
    cd = np.array([[head["CD1_1"], head["CD1_2"]], [head["CD2_1"], head["CD2_2"]]])
    ref = np.linalg.solve(A, np.array([head["CRPIX1"], head["CRPIX2"]]) - 1 - b)
    cd = cd @ A
    return {**head, "CRPIX1": float(ref[0] + 1), "CRPIX2": float(ref[1] + 1), "CD1_1": float(cd[0, 0]),
            "CD1_2": float(cd[0, 1]), "CD2_1": float(cd[1, 0]), "CD2_2": float(cd[1, 1])}


def _footprints(meta: dict, head: dict) -> dict[str, np.ndarray]:
    """The original images behind a cutout, by name, with their outlines in its pixels (as you see it), from the
    HiPS's index (read at its corners and middle); {} when it keeps none."""
    finder = meta.get("hips_progenitor_url")
    if not finder:
        return {}
    from astropy.io import fits
    from astropy.wcs import WCS

    hdr = fits.Header()
    for key, v in head.items():
        hdr[key] = v
    wcs, W, H = WCS(hdr), head["NAXIS1"], head["NAXIS2"]
    ra, dec = wcs.all_pix2world([0, W - 1, 0, W - 1, (W - 1) / 2], [0, 0, H - 1, H - 1, (H - 1) / 2], 0)
    out = {}
    for n in sorted({_nest(FINDER_ORDER, r, d) for r, d in zip(ra, dec)}):
        try:
            text = _get(f"{finder}/Norder{FINDER_ORDER}/Dir{n // 10000 * 10000}/Npix{n}", {}, "the original images").decode()
        except SurveyError:
            return {}
        for line in text.splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            name, stc = rec.get("name"), rec.get("stc")
            if not name or not isinstance(stc, str) or name in out:
                continue
            first = [p for p in re.split(r"(?i)polygon", stc) if p.strip()][:1]
            vals = []
            for tok in (first[0].split() if first else []):
                try:
                    vals.append(float(tok))
                except ValueError:
                    pass                                    # the frame: J2000, ICRS
            if len(vals) >= 6 and len(vals) % 2 == 0:
                corners = np.array(vals).reshape(-1, 2)
                x, y = wcs.all_world2pix(corners[:, 0], corners[:, 1], 0, quiet=True)
                out[name] = np.c_[x, H - 1 - y]
    return out


def _fill(outline: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    from PIL import Image, ImageDraw

    im = Image.new("L", size, 0)
    ImageDraw.Draw(im).polygon([(float(x), float(y)) for x, y in outline], fill=1)
    return np.asarray(im) > 0


def _parts(mask: np.ndarray, b: int = 8) -> list[np.ndarray]:
    """mask's separate parts (in blocks of b px, side by side counts as touching)."""
    h, w = mask.shape
    hb, wb = -(-h // b), -(-w // b)
    coarse = np.pad(mask, ((0, hb * b - h), (0, wb * b - w))).reshape(hb, b, wb, b).any(axis=(1, 3))
    label = np.zeros(coarse.shape, int)
    n = 0
    for start in zip(*np.nonzero(coarse)):
        if label[start]:
            continue
        n += 1
        label[start] = n
        todo = [start]
        while todo:
            y, x = todo.pop()
            for yy, xx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= yy < hb and 0 <= xx < wb and coarse[yy, xx] and not label[yy, xx]:
                    label[yy, xx] = n
                    todo.append((yy, xx))
    full = np.kron(label, np.ones((b, b), int))[:h, :w]
    return [mask & (full == i) for i in range(1, n + 1)]


def _realign(src: Source, hips: str, meta: dict, sol: dict, box: list[int], size: tuple[int, int],
             rgba: np.ndarray, photo: np.ndarray) -> tuple[np.ndarray, list[str | None]]:
    """rgba with the pieces of it that only fit your photo (gray, 0..255, the same box at any size) once mirrored
    put the right way round; and the names of the original images that were (None for one the HiPS doesn't name)."""
    have = rgba[..., 3] > 0
    W, H = size
    head = _tan_header(sol, box, size)
    gray = rgba[..., :3].astype(float).mean(axis=-1)
    outlines = _footprints(meta, head)
    if outlines:
        masks = {n: _fill(o, size) & have for n, o in outlines.items()}
        pieces = []
        for n, m in masks.items():
            others = np.zeros_like(have)
            for n2, m2 in masks.items():
                if n2 != n:
                    others |= m2
            pieces.append((n, m & ~others, m & others))
    else:
        pieces = [(None, m, np.zeros_like(have)) for m in _parts(have)]
    out, done = rgba.copy(), []
    for name, own, shared in pieces:
        if own.mean() < REALIGN_MIN:
            continue
        p = _placement(photo, gray, own)
        if p["M"] is None:
            continue
        M, o = p["M"], p["o"]
        turned, _ = _rgba(src, hips, sol, box, size, _turned_header(head, M, o))
        # where the turned cutout shows this picture: its outline carried by the turn, less the others' (which
        # of two is on top where they overlap, the HiPS doesn't say)
        if name is not None:
            where = _fill(outlines[name] @ M.T + o, size)
            for n2, o2 in outlines.items():
                if n2 != name:
                    where &= ~_fill(o2 @ M.T + o, size)
        else:
            where = _warp(own.astype(float), M, o, (H, W)) > 0.5
        out[own] = 0
        if shared.any():                                    # where it overlaps another: gone too, if it is on top there
            k, m, fs, ts = _look(photo, gray, shared, REALIGN_SIDE)
            if _score(fs, ts, m) < REALIGN_BAD:
                out[shared] = 0
        put = where & (turned[..., 3] > 0) & (out[..., 3] == 0)   # in under the pieces that were right
        out[put] = turned[put]
        done.append(name)
    return out, done


def _save_jpeg(out: Path, rgb: np.ndarray) -> None:
    from PIL import Image

    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, "JPEG", quality=90, optimize=True, progressive=True)
    _save(out, buf.getvalue())


TEXTURE_BLOCK = 8        # px: the blocks a picture is checked in
TEXTURE_MIN = 2.0        # the standard deviation (of 255) a colour has in a block of real data: noise
TEXTURE_BRIGHT = 90      # a flat colour this bright is a saturated core, not missing data


def _textured(rgba: np.ndarray) -> np.ndarray:
    """A mask the size of rgba: True where it holds real data in all three colours (whole TEXTURE_BLOCK blocks).
    Where a survey has no data (or only one of its bands) its tiles are not transparent: they are a flat grey or
    a dark red, and a colour missing from a block is flat and dark. Real data has noise in every colour, or is
    bright enough to be a saturated core."""
    h, w = rgba.shape[:2]
    b = TEXTURE_BLOCK
    hb, wb = -(-h // b), -(-w // b)
    pad = np.pad(rgba[..., :3].astype(float), ((0, hb * b - h), (0, wb * b - w), (0, 0)), mode="edge")
    blocks = pad.reshape(hb, b, wb, b, 3).transpose(0, 2, 1, 3, 4).reshape(hb, wb, b * b, 3)
    real = ((blocks.std(axis=2) >= TEXTURE_MIN) | (blocks.mean(axis=2) >= TEXTURE_BRIGHT)).all(axis=-1)
    return np.kron(real, np.ones((b, b), dtype=bool))[:h, :w] & (rgba[..., 3] > 0)


LEGACY_MIN_BALANCE = 0.3     # the dimmest colour's mean against the brightest's: less is one band alone (red-only)
LEGACY_MAX_ODD = 0.3         # the share of its blocks that may be far off in colour before it counts as patchwork
LEGACY_MIN_AGREE = 0.7       # how well its light must follow Pan-STARRS's (correlation); patchwork tiles don't


def _plausible(rgba: np.ndarray, real: np.ndarray, sol: dict, box: list[int], size: tuple[int, int]) -> bool:
    """Whether a Legacy Surveys cutout is a proper colour picture of the field: all three colours present, and
    its light follows Pan-STARRS's of the same sky (where that reaches). Where the survey stitched together
    tiles observed in different bands, it comes out red-only or in patches of odd colours."""
    mean = rgba[..., :3][real].mean(axis=0)
    if mean.min() < LEGACY_MIN_BALANCE * mean.max():
        return False
    # patches of one colour: blocks of the picture whose colour is far from grey-ish (one band twice another)
    b = 16
    h, w = rgba.shape[0] // b * b, rgba.shape[1] // b * b
    cells = np.where(real[..., None], rgba[..., :3], 0)[:h, :w].reshape(h // b, b, w // b, b, 3).mean(axis=(1, 3)).reshape(-1, 3)
    cells = cells[cells.min(axis=1) > 6]
    if len(cells) >= 20:
        rg, bg = cells[:, 0] / cells[:, 1], cells[:, 2] / cells[:, 1]
        if ((rg > 2.2) | (rg < 0.45) | (bg > 2.2) | (bg < 0.45)).mean() > LEGACY_MAX_ODD:
            return False
    ps = SURVEYS[0]
    if _field(sol, box)[1] - _field(sol, box)[2] < ps.south:
        return True
    try:
        from PIL import Image

        other = np.asarray(Image.open(io.BytesIO(_fetch(ps, sol, box, size, "png"))).convert("RGB")).astype(float)
    except (SurveyError, OSError):
        return True

    def blocks(a):
        b = TEXTURE_BLOCK
        g = a.mean(axis=-1) if a.ndim == 3 else a
        h, w = g.shape[0] // b * b, g.shape[1] // b * b
        return g[:h, :w].reshape(h // b, b, w // b, b).mean(axis=(1, 3))

    mine, theirs = blocks(rgba[..., :3].astype(float)), blocks(other)
    ok = blocks(real.astype(float)) > 0.99
    ok &= (mine > 0) & (theirs > 0)
    if ok.sum() < 20:
        return True
    return float(np.corrcoef(np.sqrt(mine[ok]), np.sqrt(theirs[ok]))[0, 1]) >= LEGACY_MIN_AGREE


def _black(rgba: np.ndarray) -> np.ndarray:
    return np.where(rgba[..., 3:] > 0, rgba[..., :3], 0).astype(np.uint8)        # no data: black sky


def _mine(image: Path, box: list[int]):
    """The same piece of your photo, LONG_SIDE px long at most."""
    from PIL import Image, ImageOps

    with Image.open(image) as im:
        mine = ImageOps.exif_transpose(im).crop(tuple(box)).convert("RGB")
    mine.thumbnail((LONG_SIDE, LONG_SIDE), Image.Resampling.LANCZOS)
    return mine


def _field_picture(sol: dict, image: Path, box: list[int], stem: str, name: str | None) -> dict | None:
    size = _size(sol, box, DEEP_FINEST)
    for src, hips, meta in _tries(sol, box):
        rgba, covered = _rgba(src, hips, sol, box, size)
        if covered.mean() >= src.min_cover:
            rgba, fixed = _realign(src, hips, meta, sol, box, size, rgba, np.asarray(_mine(image, box).convert("L"), float))
            out = SURVEY_DIR / f"{stem}_{src.key}.jpg"
            _save_jpeg(out, _black(rgba))
            field = _view(sol, box)
            return _info(src, out.name, size, cover=round(float(_covered(rgba).mean()), 2), field=field,
                         names=_originals(meta, field), ack=meta.get("obs_ack_url"), q=name, unmirrored=fixed or None)
    return None


def _closeup(sol: dict, image: Path, stem: str, obj: dict) -> dict | None:
    """Where Hubble or Webb have data on the target itself (round its centre, within a quarter of its
    size): the box round that data, their picture of it and the same piece of your photo."""
    W, H, k = sol["width"], sol["height"], sol["scale_arcsec"]
    (x,), (y,) = platesolve.sky_to_image(sol, [obj["ra"]], [obj["dec"]])
    if not (0 <= x < W and 0 <= y < H):
        return None
    side = min(max(obj.get("size") or 0, CLOSE_MIN_ARCMIN) * CLOSE_MARGIN * 60 / k, W, H)
    x0, y0 = min(max(x - side / 2, 0), W - side), min(max(y - side / 2, 0), H - side)
    around = [round(x0), round(y0), round(x0 + side), round(y0 + side)]
    s = PROBE_SIDE / (around[2] - around[0])                      # probe px per photo px
    core = max(obj.get("size") or CLOSE_MIN_ARCMIN, CLOSE_MIN_ARCMIN) / 4 * 60 / k * s
    for src, hips, meta in _tries(sol, around):
        _, covered = _rgba(src, hips, sol, around, (PROBE_SIDE, PROBE_SIDE))
        ys, xs = np.nonzero(covered)
        cx, cy = (x - around[0]) * s, (y - around[1]) * s
        if not len(xs) or np.hypot(xs - cx, ys - cy).min() > core                 or covered[ys.min():ys.max() + 1, xs.min():xs.max() + 1].mean() < CLOSE_FILL:
            continue
        # the data's own box, a little sky round it, in your photo's pixels
        pad = 0.04 * PROBE_SIDE
        piece = [max(around[0], round(around[0] + (xs.min() - pad) / s)), max(around[1], round(around[1] + (ys.min() - pad) / s)),
                 min(around[2], round(around[0] + (xs.max() + pad) / s)), min(around[3], round(around[1] + (ys.max() + pad) / s))]
        tag = f"{stem}_{'-'.join(map(str, piece))}"
        size = _size(sol, piece, DEEP_FINEST)
        rgba, _ = _rgba(src, hips, sol, piece, size)
        mine = _mine(image, piece)
        rgba, fixed = _realign(src, hips, meta, sol, piece, size, rgba, np.asarray(mine.convert("L"), float))
        covered = _covered(rgba)
        out = SURVEY_DIR / f"{tag}_{src.key}.jpg"
        _save_jpeg(out, _black(rgba))
        photo = SURVEY_DIR / f"{tag}_photo.jpg"
        _save_jpeg(photo, np.asarray(mine))
        field = _view(sol, piece)
        # region: where the piece sits in your photo, as fractions of it, so the viewer can zoom out of the
        # piece into the rest of your photo (theirs has nothing round it)
        return {"object": obj["name"], "photo": {"file": photo.name, "size": list(mine.size)},
                "region": [round(piece[0] / W, 5), round(piece[1] / H, 5), round(piece[2] / W, 5), round(piece[3] / H, 5)],
                "picture": _info(src, out.name, size, cover=round(float(covered.mean()), 2), field=field,
                                 names=_originals(meta, field), ack=meta.get("obs_ack_url"), q=obj["name"],
                                 unmirrored=fixed or None)}
    return None

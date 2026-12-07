"""Cards from the library: one image of cache/data.json (a processed version, an onboard stack or a crop)
becomes a card session with everything the scan knows filled in: the photo, the object, the site, the
night and its window, the subs and the integration of the stack it came from. The page only asks for what
a scan can't know: the crop, which cards, the language and your own words.

A stack of several nights is told by its main night (the one with the most subs in it): the altitude curve
and the sky dome are that night's, the subs and the integration the whole stack's, and the card says how
many nights went in.

Every render saves the session as sessions/<image>.yaml (`python -m photonlog cards render` reads it the
same way) and the PNGs into output/cards/<image>/.

Besides the cards of photonlog/cards/render.py there is one from the Universe view: *On the sky*, the target
alone among the constellations as seen from Earth, with your photo on its ring. The page server renders it
(it is the Universe page in its export layout), so it is made here and not by the command line.
"""

from __future__ import annotations

import contextlib
import json
import re
import threading
from datetime import date
from pathlib import Path

from ..core.catalog import Catalog, format_distance, resolve
from ..core.paths import CACHE_DIR, FONT_DIR, OUTPUT_DIR, SESSIONS_DIR
from ..library import media
from ..library.scan import norm
from . import glass, i18n, render, words
from .config import BASE_HEIGHT, CARD_ASPECT, CARD_SIZES, HIGH_RES_SCALE, PANEL_TOP, load_locations
from .session import Session, load_session

POST_DIR = OUTPUT_DIR / "cards"
DATA_PATH = CACHE_DIR / "data.json"
MEDIA_DIR = CACHE_DIR / "media"

# what the page (or a hand-edited YAML) decides; everything else is read from the scan on every render
EDITABLE = ("description", "description_es", "light_text", "light_text_es", "ladder", "aspect", "focus",
            "zoom", "software", "capture_time", "frame_labels", "frame_stars", "tour")
# what a picked object keeps in the session YAML (the card needs nothing else)
DEFAULT_SOFTWARE = "Stacking & Astrowizard"      # the field's starting text for an image not rendered before
LABEL_KEYS = ("key", "name", "type", "kind", "sp", "mag", "distance_ly", "count", "main", "x", "y", "r")
FRAME_STARS_TICKED = 6        # stars with a name ticked for the card until you choose: the brightest few
LANGS = ("en", "es")
UNIVERSE_CARDS = {"universe_sky": "_universe_sky"}      # card -> file suffix, rendered by the Universe page
_lock = threading.Lock()


class PostError(ValueError):
    """Something the page should say in plain words."""


def _data() -> dict:
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


def _find(data: dict, key: str, file: str) -> tuple[dict, dict]:
    t = next((t for t in data["targets"] if t["key"] == key), None)
    if t is None:
        raise PostError(f"{key} is not one of your targets (press Rescan?)")
    v = next((v for v in t["versions"] if v["file"] == file), None)
    if v is None:
        raise PostError(f"{file} is not an image of {t['name']} (press Rescan?)")
    return t, v


def _owner(data: dict, t: dict) -> dict:
    """The target whose nights and stacks these are: a crop's are its frame's."""
    if not t.get("crop"):
        return t
    return next(x for x in data["targets"] if x["key"] == t["crop"]["parent"])


def stem_of(t: dict, v: dict) -> str:
    """A file name for the image's session and cards folder."""
    s = f"{t['id']}_from_{Path(v['file']).stem}" if t.get("crop") else Path(v["file"]).stem
    return re.sub(r"[^A-Za-z0-9._-]+", "_", s).strip("_")


def _nights(data: dict, owner: dict, v: dict) -> list[tuple[date, int, float]]:
    """(night, subs in the image, their seconds) for every night of the stack the image was made from."""
    used: dict[str, list] = {}
    stacks = {s["key"]: s for s in owner.get("stacks") or []}
    if v.get("stack"):
        for k in v["stack"]["keys"]:
            for n in (stacks.get(k) or {}).get("nights", []):
                if n["frames"]:
                    u = used.setdefault(n["date"], [0, 0.0])
                    u[0] += n["frames"]
                    u[1] += n["hours"] * 3600
    elif v["kind"] in ("stack", "photo"):
        used[v["date"]] = [v["frames"] or 0, v["hours"] * 3600]
    else:                       # no known stack: what had been captured by the day it was made
        made = (v.get("made") or v["date"])[:10]
        for s in data["sessions"]:
            if s["target"] == owner["key"] and s["date"] <= made:
                used[s["date"]] = [s["frames"], s["seconds"]]
    if not used:
        used[v["date"]] = [v["frames"] or 0, v["hours"] * 3600]
    return sorted((date.fromisoformat(d), n, sec) for d, (n, sec) in used.items())


def _exposure(rows: dict[str, dict], nights: list[tuple[date, int, float]], frames: int) -> str | None:
    """'325 × 10 s · IRCUT', or '667 × 10/20 s · IRCUT' for a stack of 10 s and 20 s subs; None without subs.

    A night can hold subs of two exposures while a stack used only one of them, so each night's exposure is
    the one its subs' seconds per sub point to."""
    exps, filters = set(), set()
    for d, n, sec in nights:
        r = rows.get(d.isoformat())
        if not r:
            continue
        filters |= {f["code"] for f in r["filters"]}
        have = sorted({e["exp"] for e in r["exposures"] if e.get("exp") and e.get("frames")})
        per_sub = sec / n if n else 0
        near = [x for x in have if per_sub and abs(x - per_sub) <= 0.05 * x]
        exps |= set(near[:1] or have)
    if not exps or not frames:
        return None
    return f"{frames:,} × {'/'.join(f'{x:g}' for x in sorted(exps))} s" +         (f" · {'/'.join(sorted(filters))}" if filters else "")


def _site(rows: list[dict], main: dict | None) -> tuple[str, list[str]]:
    """(site key, notes)."""
    locs = load_locations()
    for r in [main, *rows]:
        if r and r.get("site") in locs.sites:
            return r["site"], []
    key = next(iter(locs.sites))
    return key, [f"The scope wrote no GPS position that night, so the site is {locs.sites[key].name} "
                 "(the first in config/locations.yaml)."]


def _object(t: dict, catalog: Catalog) -> tuple[str, dict]:
    """The catalog name and, for an object the local catalog doesn't know (a plate-solved crop), what
    the library knows about it."""
    name = t.get("catalog_id") or t["id"]
    if catalog.find(name) is not None or t.get("ra") is None or t.get("dec") is None:
        return name, {}
    size = re.findall(r"\d+(?:\.\d+)?", t.get("size") or "") if "′" in (t.get("size") or "") else []
    try:
        mag = float(t["magnitude"]) if t.get("magnitude") else None
    except ValueError:
        mag = None
    ov = {"common_name": t["name"], "type": t.get("detail") or t.get("category") or "",
          "constellation": t.get("constellation") or "", "ra_deg": t["ra"], "dec_deg": t["dec"],
          "distance_ly": t.get("distance_ly"), "size_arcmin": "×".join(size[:2]) or None, "magnitude": mag}
    return name, {k: v for k, v in ov.items() if v not in (None, "")}


def _picture(t: dict, v: dict) -> dict:
    """The picture to put on the card: its preview for the page, the media name of every pixel of it, and
    the crop to start from. A crop target starts from the whole image it was cut from (its frame, or the other
    solved image of that crop version), zoomed in on the crop."""
    if t.get("crop"):
        f = v.get("frame") or t["crop"]["frame"]
        x0, y0, x1, y1 = f["box"]
        w, h = f["width"], f["height"]
        # the crop a third of the card wide (zoom 1: the frame just covers the card)
        zoom = min(6.0, max(1.0, min(w, h * 4 / 5) / (3 * max(1, x1 - x0))))
        return {"preview": f["large"], "full": f.get("full"), "focus": [(x0 + x1) / 2 / w, (y0 + y1) / 2 / h],
                "zoom": round(zoom, 2), "file": f["file"]}
    return {"preview": v["large"], "full": v.get("full"), "focus": [0.5, 0.5], "zoom": 1.0, "file": v["file"]}


def _photo_path(pic: dict) -> Path:
    name = (pic.get("full") or "").rsplit("/", 1)[-1]
    found = media.full_file(MEDIA_DIR, name) if name else None
    if found is None:
        raise PostError(f"The full-size {pic['file']} isn't there any more (press Rescan).")
    return found


def _frame(data: dict, t: dict, v: dict) -> tuple[list[dict] | None, int | None]:
    """The plate-solved objects of a processed image (crops.frame_labels) and the stars Siril finds in it;
    (None, None) when it isn't solved. An image solved before stars were counted is counted now (once)."""
    from ..library import crops, platesolve
    from ..library.build import load_config as library_config

    if t.get("crop") or v["kind"] != "final" or not v.get("path"):
        return None, None
    sol = platesolve.load(crops._frame_path(v["path"]))
    if sol is None:
        return None, None
    stars = platesolve.stars_of(sol, crops._siril(library_config()))
    labels = crops.frame_labels(t, (x for x in data["targets"] if not x.get("crop")), sol)
    # the stars with a name (Taygeta, φ Cas) after the deep-sky objects, brightest first
    for s in platesolve.named_stars(sol) or []:
        # (keyed by the name as written: norm would drop the Greek letter, and α Cas would be φ Cas)
        labels.append({"key": "star~" + re.sub(r"\s+", "", s["name"].lower()),"id": s["name"], "name": s["name"], "type": "Star",
                       "kind": "star", "sp": s["sp"], "mag": s["mag"], "distance_ly": s["distance_ly"],
                       "distance": format_distance(s["distance_ly"]) if s["distance_ly"] else None, "count": 1,
                       "main": False, "state": "star",
                       "x": round(s["x"] / sol["width"], 5), "y": round(s["y"] / sol["height"], 5), "r": 0})
    return labels, stars


STARLESS_WORDS = ("starless", "nostars")       # names.VARIANTS that mean the stars were taken out


def _starless(t: dict, v: dict) -> Path | None:
    """The same image with its stars taken out, saved beside it as <image>_starless.jpg (or _nostars, any
    image type); for a crop, its frame's. None when there is none."""
    from ..library import crops

    path = (v.get("frame") or t.get("crop", {}).get("frame") or {}).get("path") if t.get("crop") else v.get("path")
    if not path or v["kind"] not in ("final", "crop"):
        return None
    p = crops._frame_path(path)
    for word in STARLESS_WORDS:
        for ext in (".jpg", ".jpeg", ".png", ".tif", ".tiff"):
            for c in (p.with_name(f"{p.stem}_{word}{ext}"), p.with_name(f"{p.stem}_{word}{ext.upper()}")):
                if c.is_file():
                    return c
    return None


def facts(key: str, file: str) -> dict:
    """What the scan says about the image, as the card session needs it."""
    data = _data()
    t, v = _find(data, key, file)
    owner = _owner(data, t)
    nights = _nights(data, owner, v)
    main_day = max(nights, key=lambda n: (n[1], n[0]))[0]
    rows = {s["date"]: s for s in data["sessions"] if s["target"] == owner["key"]}
    main = rows.get(main_day.isoformat())
    site, notes = _site([rows[d.isoformat()] for d, _, _ in nights if d.isoformat() in rows], main)
    obj, overrides = _object(t, Catalog())
    if not t.get("distance_ly"):
        notes.append("No distance in the catalog: the light-travel, ladder and galactic cards are skipped.")
    frames = v["frames"] if v["kind"] != "photo" else 0
    frame, stars = _frame(data, t, v)
    return {
        "target": t, "version": v, "stem": stem_of(t, v), "picture": _picture(t, v),
        "object": obj, "overrides": overrides, "location": site,
        "date": main_day, "nights": [d for d, _, _ in nights], "night_subs": [n for _, n, _ in nights],
        "start": main["start"][11:16] if main and main.get("start") else None,
        "end": main["end"][11:16] if main and main.get("end") else None,
        "exposure": _exposure(rows, nights, frames), "integration_min": round(v["hours"] * 60, 1) if v["hours"] else None,
        "telescope": main.get("telescope") if main else None,
        "frames": frames, "notes": notes, "frame": frame, "stars": stars, "starless": _starless(t, v),
    }


def _saved(stem: str) -> dict:
    """The choices of the last render of this image (sessions/<image>.yaml), if any."""
    p = SESSIONS_DIR / f"{stem}.yaml"
    if not p.exists():
        return {}
    try:
        s = load_session(p)
    except (OSError, ValueError, KeyError):
        return {}
    return {k: getattr(s, k) for k in EDITABLE}


def session_for(f: dict, edits: dict) -> Session:
    """The scan's facts plus the page's choices."""
    focus = edits.get("focus") or f["picture"]["focus"]
    picked = set(edits.get("frame_labels") or [])
    labels = [{k: o[k] for k in LABEL_KEYS if o.get(k) is not None} for o in f["frame"] or [] if o["key"] in picked]
    return Session(
        object=f["object"], photo=str(_photo_path(f["picture"])), location=f["location"], date=f["date"],
        nights=f["nights"] if len(f["nights"]) > 1 else [],
        session_start=f["start"], session_end=f["end"], capture_time=edits.get("capture_time") or None,
        exposure=f["exposure"], overrides=f["overrides"],
        integration_min=f["integration_min"],
        focus=(float(focus[0]), float(focus[1])), zoom=float(edits.get("zoom") or f["picture"]["zoom"]),
        description=str(edits.get("description") or "").strip(),
        description_es=str(edits.get("description_es") or "").strip(),
        light_text=str(edits.get("light_text") or "").strip() or None,
        light_text_es=str(edits.get("light_text_es") or "").strip() or None,
        ladder=edits.get("ladder") if edits.get("ladder") in ("merged", "separate", "off") else "merged",
        aspect=edits["aspect"] if edits.get("aspect") in CARD_SIZES else CARD_ASPECT,
        software=str(edits.get("software") or "").strip(), telescope=f["telescope"], frame_labels=labels,
        frame_stars=f["stars"] if labels and edits.get("frame_stars") else None,
        tour=edits.get("tour") if isinstance(edits.get("tour"), dict) else None,
        starless=str(f["starless"]) if f["starless"] else None,
        source_path=(SESSIONS_DIR / f"{f['stem']}.yaml").resolve(),
    )


# ---------- the cards of one image ----------

SUFFIXES = {**{card: suffix or "_object" for card, (_, _, suffix) in render.CARDS.items()}, **UNIVERSE_CARDS}
SUFFIX_CARD = {suffix: card for card, suffix in SUFFIXES.items()}
# each design's cards, with the Universe view's after them
DESIGNS = {design: [*cards, *UNIVERSE_CARDS] for design, cards in render.DESIGNS.items()}


def designs() -> dict[str, list[str]]:
    """The designs the Cards panel offers: those config/library.yaml's card_designs names (all when none)."""
    from ..library.build import load_config
    wanted = load_config().get("card_designs") or list(DESIGNS)
    return {d: cards for d, cards in DESIGNS.items() if d in wanted} or DESIGNS


def _out_name(stem: str, card: str, lang: str, scale: int) -> str:
    return f"{stem}{SUFFIXES[card]}{'_es' if lang == 'es' else ''}{'_highres' if scale != 1 else ''}.png"


def rendered(stem: str) -> list[dict]:
    """The PNGs already in output/cards/<image>/, in carousel order."""
    folder = POST_DIR / stem
    order = list(SUFFIXES)
    out = []
    for p in folder.glob(f"{stem}_*.png") if folder.is_dir() else []:
        rest = p.stem[len(stem):]
        scale = HIGH_RES_SCALE if rest.endswith("_highres") else 1
        rest = rest.removesuffix("_highres")
        lang = "es" if rest.endswith("_es") else "en"
        card = SUFFIX_CARD.get(rest.removesuffix("_es") if lang == "es" else rest)
        if card:
            out.append({"card": card, "lang": lang, "scale": scale, "name": p.name,
                        "url": f"cards-out/{stem}/{p.name}?v={int(p.stat().st_mtime)}"})
    return sorted(out, key=lambda o: (o["scale"], order.index(o["card"]), o["lang"]))


def page_state(key: str, file: str) -> dict:
    f = facts(key, file)
    t, v, pic = f["target"], f["version"], f["picture"]
    saved = _saved(f["stem"])
    edits = {k: saved.get(k) for k in EDITABLE}
    if not saved:
        edits.update(focus=pic["focus"], zoom=pic["zoom"], ladder="merged", aspect=CARD_ASPECT,
                     software=DEFAULT_SOFTWARE)
    edits["focus"] = list(edits["focus"])
    frame = f["frame"]
    if frame is not None:
        # the objects of the last render, or the ones shown in Plate solving (and the image's own target) and
        # the brightest few stars with a name
        bright = {o["key"] for o in [o for o in frame if o["state"] == "star"][:FRAME_STARS_TICKED]}
        edits["frame_labels"] = [o["key"] for o in saved.get("frame_labels") or []] \
            or [o["key"] for o in frame if o["state"] == "show" or o["key"] in bright]
        # the star count on the card: as in the last render of it, else on
        edits["frame_stars"] = saved.get("frame_stars") is not None if saved.get("frame_labels") else True
    loc = load_locations().sites[f["location"]]
    return {
        "key": key, "file": file, "stem": f["stem"], "title": t["name"],
        "detail": v.get("detail") or v["file"], "preview": pic["preview"], "frame_file": pic["file"],
        "facts": {"object": f["object"], "site": loc.name, "bortle": loc.bortle,
                  "date": f["date"].isoformat(), "nights": [d.isoformat() for d in f["nights"]],
                  "night_subs": f["night_subs"], "start": f["start"], "end": f["end"],
                  "exposure": f["exposure"], "integration_min": f["integration_min"], "frames": f["frames"],
                  "distance": bool(t.get("distance_ly"))},
        "notes": f["notes"], "edits": edits, "saved": bool(saved),
        # What's in this frame: what Plate solving found in the image (None: not solved)
        "frame": [{**{k: o.get(k) for k in ("key", "name", "type", "kind", "mag", "distance", "count", "main", "state")},
                   "type": words.star_kind(o.get("sp")) if o.get("kind") == "star" else o["type"]} for o in frame]
        if frame is not None else None,
        "stars": f["stars"],
        "starless": f["starless"].name if f["starless"] else None,
        "compare": _compare_known(key, file),
        "stardist": _stardist_known(t, v),
        "icons": glass.TAG_ICONS,             # the same icons as the card's name tags, for the list
        "rendered": rendered(f["stem"]), "folder": str(POST_DIR / f["stem"]),
        "redo": _redo_sources(key, file),
        "designs": designs(),
        # each shape's size, and the parts of the photo each design covers with a panel there (for the crop
        # preview): the panels sit at the bottom, so a taller card moves them down and shows more photo above
        "sizes": {a: list(wh) for a, wh in CARD_SIZES.items()}, "high_res": HIGH_RES_SCALE,
        "bands": {a: {"glass": [[render.GLASS_COVER_STRIP_TOP + h - BASE_HEIGHT, h]],
                      "classic": [[PANEL_TOP + h - BASE_HEIGHT, h]]} for a, (_, h) in CARD_SIZES.items()},
    }


def _redo_sources(key: str, file: str) -> list[dict]:
    from . import redo
    return redo.sources(key, file)


def _compare_known(key: str, file: str) -> dict | bool | None:
    """Whether Hubble or Webb has the image's field, as far as is known without asking CDS: {survey, credit,
    terms} when they do, False when they don't (or the image can't be compared: not plate-solved, not a
    processed image or a crop), None when nobody has looked yet (the render will)."""
    from ..library import survey

    try:
        found = survey.deep_known(key, file)
    except survey.SurveyError:
        return False
    if found is None:
        return None
    p = found["picture"] or (found["closeup"] or {}).get("picture")
    return {k: p[k] for k in ("survey", "credit", "terms")} if p else False


def _stardist_image(t: dict, v: dict) -> Path | None:
    """The image whose stars' distances a card can tell: a plate-solved processed image (not a crop)."""
    from ..library import crops, platesolve

    if t.get("crop") or v["kind"] != "final" or not v.get("path"):
        return None
    image = crops._frame_path(v["path"])
    return image if platesolve.load(image) else None


def _stardist_known(t: dict, v: dict) -> dict | bool | None:
    """{found, measured} when the stars' distances are worked out already, None when they will be on the render,
    False when the image can't have them (not a plate-solved processed image)."""
    from ..library import stardist

    image = _stardist_image(t, v)
    if image is None:
        return False
    kept = stardist.known(image)
    return {"found": kept["found"], "measured": len(kept["stars"])} if kept else None


def _stardist(f: dict, skipped: list[str]) -> dict | None:
    """The stars of the image with their Gaia distances and the numbers told about them, for the stars card."""
    from ..library import crops, stardist
    from ..library.build import load_config

    image = _stardist_image(f["target"], f["version"])
    if image is None:
        skipped.append("glass_stars: only for a plate-solved processed image")
        return None
    try:
        data = stardist.of_image(image, crops._siril(load_config()))
    except stardist.StarDistError as e:
        skipped.append(f"glass_stars: {e}")
        return None
    if not data["stars"]:
        return None
    # the stars with a name Plate solving kept from SIMBAD (only if it did: nothing is asked here), at their place
    # on the photo (kept by their sky position, the pixels worked out from the solution)
    from ..library import platesolve
    sol = platesolve.load(image) or {}
    named = [{"name": s["name"], "x": s["x"], "y": s["y"]}
             for s in (platesolve.named_stars(sol) or [] if "named_stars" in sol else [])]
    return {**data, **stardist.summary(data), "named": named}


def _compare(key: str, file: str, skipped: list[str]) -> dict | None:
    """Hubble's or Webb's picture of the field and yours, for the compare card (fetched once)."""
    from ..library import survey

    try:
        return survey.compare_for_version(key, file)
    except survey.SurveyError as e:
        skipped.append(f"glass_compare: {e}")
        return None


def _universe_card(f: dict, catalog: Catalog, lang: str, scale: int, out: Path, base_url: str,
                   aspect: str = CARD_ASPECT) -> Path:
    """*On the sky*: the Universe page with only this target, worded in the card's language."""
    from ..web import universe

    obj = i18n.localize_object(resolve(f["object"], f["overrides"], catalog=catalog), lang)
    gl = lambda key, **kw: i18n.gl(key, lang, **kw)      # noqa: E731
    header = {"eyebrow": " · ".join(x for x in (obj.id, obj.constellation) if x),
              "title": gl("sky_title", const=obj.constellation) if obj.constellation else gl("sky_title_plain"),
              "sub": gl("sky_sub", dist=words.distance_words(obj.distance_ly, lang)) if obj.distance_ly
              else gl("sky_sub_plain")}
    return universe.export_card(base_url, f["target"]["key"], out, header, f["version"].get("card"), scale,
                                size=CARD_SIZES.get(aspect, CARD_SIZES[CARD_ASPECT]))


def render_sky(key: str, file: str, langs: list[str], highres: bool, base_url: str, log=print) -> list[Path]:
    """Only the *On the sky* card of one image, as the command line asks for it: the session YAML is left as it
    is (render_post saves it). base_url: the page server (web.server.temporary_server)."""
    f = facts(key, file)
    catalog = Catalog()
    aspect = _saved(f["stem"]).get("aspect") or CARD_ASPECT      # the shape of the image's other cards
    out = []
    for lang in [l for l in LANGS if l in langs] or ["en"]:
        for scale in ([1, HIGH_RES_SCALE] if highres else [1]):
            path = POST_DIR / f["stem"] / _out_name(f["stem"], "universe_sky", lang, scale)
            _universe_card(f, catalog, lang, scale, path, base_url, aspect)
            log(f"card {path.name}")
            out.append(path)
    return out


def write_session(f: dict, session: Session) -> Path:
    """Save the image's session as sessions/<image>.yaml (what the next Cards panel and the command line read)."""
    SESSIONS_DIR.mkdir(exist_ok=True)
    path = SESSIONS_DIR / f"{f['stem']}.yaml"
    path.write_text(f"# {f['target']['name']} · {f['version']['file']} — written by the PhotonLog page\n"
                    + session.to_yaml(), encoding="utf-8")
    return path


def render_post(key: str, file: str, cards: list[str], langs: list[str], highres: bool, edits: dict,
                base_url: str | None = None, log=print) -> dict:
    """Render the chosen cards of one image into output/cards/<image>/ and save its session YAML."""
    offered = {c for cs in designs().values() for c in cs}
    unknown = [c for c in cards if c not in offered or c in UNIVERSE_CARDS and not base_url]
    if unknown or not cards:
        raise PostError(f"Pick the cards to render{f' ({unknown})' if unknown else ''}.")
    langs = [l for l in LANGS if l in langs] or ["en"]
    if not _lock.acquire(blocking=False):
        raise PostError("Cards are already being rendered.")
    try:
        f = facts(key, file)
        stem = f["stem"]
        session = session_for(f, edits)
        yaml_path = write_session(f, session)
        folder = POST_DIR / stem
        catalog = Catalog()
        made, skipped = [], []
        if "glass_compare" in cards:
            session.compare = _compare(key, file, skipped)
            if session.compare is None and not skipped:
                skipped.append("glass_compare: neither Hubble nor Webb has a picture of this field")
            if session.compare is None:
                cards = [c for c in cards if c != "glass_compare"]
        if "glass_stars" in cards or "glass_hr" in cards:
            session.stardist = _stardist(f, skipped)
            if session.stardist is None:
                cards = [c for c in cards if c not in ("glass_stars", "glass_hr")]
        # the cards share one Chromium (render.one_browser); the Universe card starts its own (with WebGL), so after it
        for group in ([c for c in cards if c not in UNIVERSE_CARDS], [c for c in cards if c in UNIVERSE_CARDS]):
            with render.one_browser() if group and group[0] not in UNIVERSE_CARDS else contextlib.nullcontext():
                for card in group:
                    for lang in langs:
                        for scale in ([1, HIGH_RES_SCALE] if highres else [1]):
                            out = folder / _out_name(stem, card, lang, scale)
                            if card in UNIVERSE_CARDS:
                                _universe_card(f, catalog, lang, scale, out, base_url, session.aspect)
                                log(f"card {out.name}")
                                made.append({"card": card, "lang": lang, "name": out.name, "notes": []})
                                continue
                            try:
                                res = render.render_card(session, card, out, catalog=catalog, scale=scale, lang=lang)
                            except ValueError as e:          # e.g. no distance: skip just this card
                                skipped.append(f"{card} ({lang}): {e}")
                                continue
                            log(f"card {res.png_path.name}")
                            made.append({"card": card, "lang": lang, "name": res.png_path.name, "notes": res.notes})
        return {"made": made, "skipped": skipped, "yaml": str(yaml_path), "rendered": rendered(stem),
                "compare": _compare_known(key, file), "stardist": _stardist_known(f["target"], f["version"])}
    finally:
        _lock.release()


def preview(key: str, file: str, card: str, lang: str, edits: dict) -> dict:
    """One card as HTML for the page to draw in place (the Preview tab): the HTML Render would screenshot, with
    its fonts from the page server (/fonts/). Nothing is written, not even the session YAML, and no lookup is
    made: a Seestar vs Hubble card nobody has looked the picture up for waits for Render."""
    if card in UNIVERSE_CARDS:
        raise PostError("Drawn by the Universe view: it shows once rendered.")
    if card not in render.CARDS:
        raise PostError(f"No card {card!r}.")
    f = facts(key, file)
    session = session_for(f, edits)
    if card == "glass_compare":
        known = _compare_known(key, file)
        if not known:
            raise PostError("Render looks for Hubble's or Webb's picture of this field first."
                            if known is None else "Hubble and Webb have nothing of this field.")
        session.compare = _compare(key, file, [])
    if card in ("glass_stars", "glass_hr"):     # the stars' distances only as kept: Siril and Gaia wait for Render
        known = _stardist_known(f["target"], f["version"])
        if not known:
            raise PostError("Render finds the stars and asks Gaia how far they are first."
                            if known is None else "Only for a processed image that is plate-solved.")
        session.stardist = _stardist(f, [])
    build, template, _ = render.CARDS[card]
    try:
        ctx, res = build(session, catalog=Catalog(), lang=lang if lang in LANGS else "en")
    except ValueError as e:                  # e.g. no distance
        raise PostError(str(e)) from e
    html = render.render_html(ctx, template).replace(FONT_DIR.resolve().as_uri() + "/", "/fonts/")
    return {"html": html, "notes": res.notes}

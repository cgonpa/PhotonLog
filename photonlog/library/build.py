"""Scan the Seestar folders and write cache/data.json plus downscaled images.

The page does all the adding up itself (so the sidebar filters can recompute totals); this
file only provides one row per target, per night and per version.
"""

from __future__ import annotations

import json
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import yaml

from ..core import objtypes, safewrite
from ..core.paths import CACHE_DIR, CONFIG_DIR, ROOT, remap
from ..core import telescopes
from ..core.sky import galactic
from .media import MediaCache
from . import guard, heroes, lineage
from .scan import CATALOG_RE, Night, Processed, RawTarget, match_target, nearest_site, nights_for, norm, \
    merge_raw, scan_processed, scan_raw
from .stacks import Stack, find_stacks

CONFIG_PATH = CONFIG_DIR / "library.yaml"
LOCATIONS_PATH = CONFIG_DIR / "locations.yaml"
DATA_PATH = CACHE_DIR / "data.json"

DEFAULTS = {
    "title": "Imaging Database",
    "eyebrow": "",
    "tagline": "Every photon, logged. <em>Night after night.</em>",
    "subtitle": None,
    "raw_dir": "../Raw_Seestar",
    "processed_dirs": [],
    "stacking_dir": "../STACKING",
    "stacking_links": "hard",
    "sources": [],
    "archive_dir": None,
    "image_extensions": [".jpg", ".jpeg", ".png"],
    "exclude_image_words": [],
    "night_cutoff_hour": 9,
    "site_radius_km": 10,
    "telescope_names": {},
    "bortle_lookup": False,
    "filter_names": {},
    "default_telescope": None,
    "default_site": None,
    "ignored_places": [],
    "object_lookup": True,
    "targets": {},
    "siril_cli": None,
    "siril_settings": None,
    "card_designs": ["classic", "glass"],
}

# Broad groups for the sidebar and the card colour, from the catalog's detailed type.
_PREFIX_CATEGORY = (
    ("emission", "Emission Nebula"), ("reflection", "Reflection Nebula"), ("dark", "Dark Nebula"),
    ("molecular cloud", "Dark Nebula"), ("planetary", "Planetary Nebula"), ("supernova", "Supernova Remnant"),
    ("sun", "Solar System"), ("moon", "Solar System"), ("planet", "Solar System"), ("comet", "Solar System"),
    ("asteroid", "Solar System"), ("space station", "Satellite"), ("satellite", "Satellite"),
    ("wide field", "Wide Field"),
)


def category_of(detail: str) -> str:
    d = (detail or "").lower()
    for prefix, cat in _PREFIX_CATEGORY:
        if d.startswith(prefix):
            return cat
    if "galaxy" in d:
        return "Galaxy"
    if "cluster" in d or "association" in d:
        return "Star Cluster"
    if d == "star" or d.endswith(" star") or "*" in d:
        return "Star"
    if "nebula" in d:               # SIMBAD's plain "Nebula" (ISM, cloud, bubble): most are glowing gas
        return "Emission Nebula"
    return "Other"


def load_config(path: Path = CONFIG_PATH) -> dict:
    cfg = dict(DEFAULTS)
    if path.exists():
        cfg.update({k: v for k, v in (yaml.safe_load(safewrite.read_text(path)) or {}).items()
                    if v is not None or k == "subtitle"})
    cfg["targets"] = {norm(str(k)): v or {} for k, v in (cfg.get("targets") or {}).items()}
    return cfg


def _resolve(p: str) -> Path:
    path = Path(remap(p)).expanduser()
    return path if path.is_absolute() else (ROOT / path).resolve()


def _load_sites() -> dict[str, dict]:
    """locations.yaml's sites; one without a Bortle number gets Clear Outside's estimate (core/skyglow.py)."""
    from ..core import skyglow

    if not LOCATIONS_PATH.exists():
        return {}
    sites = (yaml.safe_load(safewrite.read_text(LOCATIONS_PATH)) or {}).get("sites", {}) or {}
    cfg = load_config()
    for s in sites.values():
        s["bortle"], s["bortle_source"] = skyglow.bortle_for(s, cfg)
    return sites


def describe(t: RawTarget, catalog, overrides: dict) -> dict:
    from ..cards import words          # data/facts.yaml: one interesting sentence per well-known object
    obj = catalog.find(t.folder) if catalog else None
    ov = overrides.get(t.key, {})
    info = {
        "key": t.key,
        # a folder like "NGC 457" is an id even off-catalog; "MilkyWay" or "Lunar" is not
        "id": ov.get("id") or (obj.id if obj else t.folder if CATALOG_RE.search(t.folder) else ov.get("name") or t.folder),
        "name": ov.get("name") or (obj.common_name if obj else t.folder),
        "detail": ov.get("detail") or (obj.type if obj else (objtypes.by_name(t.folder) or ("", ""))[1]),
        "constellation": obj.constellation if obj else None,
        "distance": obj.distance_label if obj and obj.distance_ly else None,
        "magnitude": obj.magnitude_label if obj and obj.magnitude is not None else None,
        "size": obj.size_label if obj and obj.size_arcmin else None,
        "aliases": list(obj.aliases) if obj else [],
        "fact": words.fun_fact(obj.id, "en") if obj else "",
        "mosaic": t.mosaic,
        # where it is, for the Universe view; sky_position() falls back to the scope's own pointing
        "catalog_id": obj.id if obj else None,
        "ra": obj.ra_deg if obj else None,
        "dec": obj.dec_deg if obj else None,
        "distance_ly": obj.distance_ly if obj else None,
    }
    info["category"] = ov.get("category") or category_of(info["detail"]) if info["detail"] else (
        ov.get("category") or (objtypes.by_name(info["name"]) or ("Other",))[0])
    return info


def sky_position(info: dict, nights: list[Night]) -> dict:
    """Galactic l/b from the catalog, else from the RA/DEC the scope wrote into its FITS headers."""
    ra, dec, source = info["ra"], info["dec"], "catalog"
    if ra is None:
        h = next((n.header for n in reversed(nights) if n.header and n.header.get("RA") is not None), None)
        if h is None or h.get("DEC") is None:
            return {"l": None, "b": None, "position_source": None}
        ra, dec, source = float(h["RA"]), float(h["DEC"]), "pointing"
    l, b = galactic(float(ra), float(dec))
    return {"ra": round(float(ra), 4), "dec": round(float(dec), 4), "l": round(l, 4), "b": round(b, 4),
            "position_source": source}


WIDE_CAMERA = " · wide-angle camera"     # after the telescope's name for the Seestar's 6 mm camera (cards/render.py)


def eyebrow(cfg: dict) -> str:
    """The line above the title: library.yaml's eyebrow, unless it's left empty or is a telescope's name (as the
    example's "Seestar S50 Pro" was): then the main telescope, default_telescope, as its profile names it."""
    own = str(cfg.get("eyebrow") or "").strip()
    if own and telescopes.find(own, cfg) is None:
        return own
    main = telescopes.find(cfg.get("default_telescope"), cfg)
    return main.name if main else str(cfg.get("default_telescope") or own)


def telescope_name(header: dict | None, cfg: dict) -> str | None:
    """The telescope as pages and cards name it (its profile's name; telescopes.display_name)."""
    return telescopes.display_name(header, cfg)


def fallback_site(sites: dict, cfg: dict) -> str | None:
    """Where a night with no position was (a Dwarf with Location off): the only site when there is just one,
    else default_site in config/library.yaml, picked in Settings."""
    if len(sites) == 1:
        return next(iter(sites))
    return cfg.get("default_site") if cfg.get("default_site") in sites else None


def session_json(n: Night, cfg: dict, sites: dict, media: MediaCache) -> dict:
    h = n.header or {}
    site, gps = None, None
    if h.get("SITELAT") is not None and h.get("SITELONG") is not None:
        lat, lon = float(h["SITELAT"]), float(h["SITELONG"])
        gps = [round(lat, 3), round(lon, 3)]
        site = nearest_site(lat, lon, sites, float(cfg["site_radius_km"]))
    else:
        site = fallback_site(sites, cfg)
    filters: dict[str, dict] = {}
    for g in n.groups:
        if g.filt:
            f = filters.setdefault(g.filt, {"code": g.filt, "name": cfg["filter_names"].get(g.filt, g.filt),
                                            "frames": 0, "seconds": 0.0})
            f["frames"] += g.frames
            f["seconds"] += g.frames * (g.exp or 0)
    subs, stacked = sum(g.subs for g in n.groups), sum(g.stacked for g in n.groups)
    return {
        "id": f"{n.target}-{n.night.isoformat()}",
        "target": n.target,
        "date": n.night.isoformat(),
        "frames": n.frames,
        "seconds": round(n.seconds, 1),
        "start": n.start.isoformat(timespec="minutes") if n.start else None,
        "end": n.end.isoformat(timespec="minutes") if n.end else None,
        "site": site,
        "gps": gps,
        "telescope": telescope_name(n.header, cfg),
        # EQMODE, which Seestars and Dwarfs both write: 1 = equatorial mode (on a wedge), 0 = alt-az
        "mount": {0: "Alt-az", 1: "EQ"}.get(int(h["EQMODE"])) if str(h.get("EQMODE", "")).strip() in ("0", "1") else None,
        "filters": list(filters.values()),
        "exposures": [{"exp": g.exp, "filter": g.filt, "frames": g.frames, "subs": g.subs, "stacked": g.stacked}
                      | ({"gain": g.gain} if g.gain is not None else {}) for g in n.groups],
        "source": "photos" if not n.groups else ("subs" if subs >= stacked else "onboard stacks"),
        "photos": n.photos,
        "videos": n.videos,
        "image": media.pair(n.best_image),
    }


def scan_library(cfg: dict) -> dict[str, RawTarget]:
    """Every target with its nights wherever they are, raw_dir or archive_dir: what reads subs (asteroids, light
    curves, videos, cards) reads an archived night too. Making a stacking set doesn't: bring the night back first."""
    raw, arch = [scan_raw(d) if d and d.is_dir() else {}
                 for d in (_resolve(cfg["raw_dir"]), _resolve(cfg["archive_dir"]) if cfg.get("archive_dir") else None)]
    return merge_raw(raw, arch)


def _stores(t: RawTarget, archive_dir: Path, cutoff_hour: int) -> dict:
    """Each night of a target: "archive" when all its files are in archive_dir, "working" otherwise."""
    from datetime import timedelta

    out: dict = {}
    for item in t.items.values():
        night = (item.ts - timedelta(hours=cutoff_hour)).date()
        here = any(not guard.under(p, archive_dir) for p in item.files.values())
        out[night] = "working" if here or out.get(night) == "working" else "archive"
    return out


def _final_detail(stem: str, info: dict) -> str:
    """What the file name says about a processed version, minus the target's own name."""
    names = {norm(info["id"]), norm(info["name"]), info["key"]}
    keep = []
    for tok in stem.split("_"):
        t = norm(tok)
        if not t or t.isdigit() or t == "final" or t in names or t in ("m", "ngc", "ic", "sh2"):
            continue
        keep.append(tok)
    return " ".join(keep)


def _stack_use(stacks: list[Stack], night) -> list[dict]:
    """How each stack of the target used one night: frames in it and, for StackingWizard, what was dropped."""
    out = []
    for st in stacks:
        u = st.nights.get(night)
        if u and (u.frames or u.on_disk):
            out.append({"key": st.key, "label": st.label, "tool": st.tool, "frames": u.frames, "exact": st.exact,
                        "graded_out": u.graded_out, "skipped": u.skipped, "on_disk": u.on_disk,
                        "rejected": st.rejected is not None})
    return out


def _sub_marks(n: Night, stacks: list[Stack]) -> dict | None:
    """Each sub of the night for the Universe view's altitude chart: its mid-exposure time (seconds after
    local midnight of the night's date, so after midnight is > 86400) and how the night's main StackingWizard
    stack treated it: u used, g graded out, s skipped (could not be registered), - not offered to it."""
    if not n.sub_files:
        return None
    ref = [st for st in stacks if st.tool == "StackingWizard" and st.nights.get(n.night) and st.nights[n.night].frames]
    ref.sort(key=lambda st: (st.rejected is None, st.nights[n.night].frames), reverse=True)
    st = ref[0] if ref else None
    exps = {exp for _, f, exp in n.sub_files if f in st.used} if st else set()
    midnight = datetime.combine(n.night, datetime.min.time())
    times, use = [], []
    for ts, f, exp in n.sub_files:
        times.append(round((ts - midnight).total_seconds() - (exp or 0) / 2))
        use.append("-" if st is None else "u" if f in st.used else "s" if f in st.skipped
                   else "g" if exp in exps else "-")
    return {"t": times, "use": "".join(use), "stack": st.label if st else None,
            "stack_key": st.key if st else None}


def versions_for(info: dict, nights: list[Night], finals: list[Processed], media: MediaCache,
                 stacks: list[Stack] | None = None, confirmed: dict | None = None,
                 also: dict[Path, list[Path]] | None = None) -> list[dict]:
    """The target's onboard stacks and processed images. A processed image counts the frames, hours and
    nights of the stack(s) it was made from (see lineage.py), else what had been captured by then."""
    from .platesolve import load as load_solution, rel_path

    out = []
    for n in nights:
        if n.best_image is None:
            continue
        out.append({
            "kind": "stack" if n.best_frames else "photo",
            "date": n.night.isoformat(),
            "frames": n.best_frames or n.photos,
            "hours": round(n.best_seconds / 3600, 3),   # what this one stack holds, not the whole night
            "nights": 1,
            "detail": f"Onboard stack · {n.best_frames} frames" if n.best_frames else "Photo",
            "file": n.best_image.name,
            # where the image is and whether it is plate-solved (not `path`: that is for processed images, which the
            # phone copy, the asteroid look and the frame choices go by); the version slider lines it up by its solve
            "image": rel_path(n.best_image),
            "solved": load_solution(n.best_image) is not None,
            **media.pair(n.best_image),
        })
    for p in sorted(finals, key=lambda p: p.when):
        upto = [n for n in nights if n.night <= p.when.date()]
        captured = {"frames": sum(n.frames for n in upto), "hours": round(sum(n.seconds for n in upto) / 3600, 3),
                    "nights": len(upto)}
        picked, how = lineage.resolve(p.path, p.when, stacks or [], confirmed or {})
        if picked:
            used_nights = {d for st in picked for d in st.nights_used}
            numbers = {"frames": sum(st.frames for st in picked),
                       "hours": round(sum(st.seconds for st in picked) / 3600, 3), "nights": len(used_nights)}
            stack = {"keys": [st.key for st in picked], "label": " + ".join(st.label for st in picked),
                     "how": how, "exact": all(st.exact for st in picked),
                     "first": min(used_nights).isoformat() if used_nights else None,
                     "last": max(used_nights).isoformat() if used_nights else None}
        else:
            numbers, stack = captured, None
        made = p.when.isoformat(timespec="minutes")
        out.append({
            "kind": "final",
            # dated by the newest night in its stack(s), so the reprocessings of one stack sit together
            "date": (stack or {}).get("last") or made[:10],
            "made": made,
            **numbers,
            "stack": stack,
            "detail": _final_detail(p.path.stem, info) or "Processed",
            "file": p.path.name,
            "also": [x.name for x in (also or {}).get(p.path, [])],
            "path": rel_path(p.path),
            "solved": load_solution(p.path) is not None,
            **media.pair(p.path),
            **_without_stars(media, p.path),
        })
    out.sort(key=lambda v: (v["date"], v["kind"] == "final", (v.get("stack") or {}).get("label", ""), v.get("made", "")))
    return out


def _without_stars(media: MediaCache, path: Path) -> dict:
    """The target page's *Starless* and *Stars only* switch: your <image>_starless.jpg and <image>_starsonly.jpg
    beside the image (their "large" copies). With a starless copy but no stars-only one, "starsonly": "make": the
    page asks the server for the photo minus the starless copy (starlight.starsonly_photo)."""
    from .starlight import starless_of, starsonly_of

    bare = starless_of(path)
    if bare is None:
        return {}
    own = starsonly_of(path)
    return {"starless": media.url(bare, "large"), "starsonly": media.url(own, "large") if own else "make"}


def _subtitle(sessions: list[dict], sites: dict) -> str:
    hours_by_site: dict[str, float] = defaultdict(float)
    for s in sessions:
        if s["site"]:
            hours_by_site[s["site"]] += s["seconds"]
    years = sorted({s["date"][:4] for s in sessions})
    parts = []
    if hours_by_site:
        main = sites[max(hours_by_site, key=hours_by_site.get)]
        parts.append(main.get("label") or main.get("name", "").upper())
        if main.get("bortle"):
            parts.append(f"BORTLE {main['bortle']}")
        if len(hours_by_site) > 1:
            parts[-1] += f" · +{len(hours_by_site) - 1} SITE{'S' if len(hours_by_site) > 2 else ''}"
    if years:
        parts.append(years[0] if len(years) == 1 else f"{years[0]}–{years[-1]}")
    return " · ".join(parts)


def _add_moon(sessions: list[dict], targets: dict[str, dict], sites: dict, log) -> None:
    """Each session's Moon (core/moon.py): lit fraction, distance from the target, time above the horizon."""
    from ..core import moon

    tz = "UTC"
    if LOCATIONS_PATH.exists():
        tz = (yaml.safe_load(safewrite.read_text(LOCATIONS_PATH)) or {}).get("timezone") or tz
    try:
        found = moon.for_sessions([moon.ask_for(s, targets.get(s["target"], {}), sites) for s in sessions], tz)
    except Exception as e:  # noqa: BLE001 - the Moon is a nicety: a scan never fails over it
        log(f"Moon not worked out ({e})")
        found = [None] * len(sessions)
    for s, m in zip(sessions, found):
        s["moon"] = m


def _astrobin_filters(cfg: dict) -> dict[str, int]:
    """library.yaml's astrobin_filters: a filter code (IRCUT, LP, …) -> its id in AstroBin's equipment database."""
    out = {}
    for code, v in (cfg.get("astrobin_filters") or {}).items():
        try:
            out[str(code)] = int(v)
        except (TypeError, ValueError):
            continue
    return out
def session_position(row: dict, sites: dict) -> tuple[float, float] | None:
    """Where a session was: its site's position, else the GPS position its files carry."""
    site = sites.get(row.get("site") or "") or {}
    if site.get("lat") is not None and site.get("lon") is not None:
        return float(site["lat"]), float(site["lon"])
    return (float(row["gps"][0]), float(row["gps"][1])) if row.get("gps") else None


def add_weather(sessions: list[dict], sites: dict, cache: dict | None = None) -> None:
    """Each session's weather (core/weather.py) from what was looked up before: never goes online."""
    from ..core import weather

    cache = weather.load() if cache is None else cache
    if not cache:
        return
    for s in sessions:
        pos = session_position(s, sites)
        start = datetime.fromisoformat(s["start"]).replace(tzinfo=None) if s.get("start") else None
        end = datetime.fromisoformat(s["end"]).replace(tzinfo=None) if s.get("end") else None
        w = weather.summary(cache, *pos, start, end) if pos else None
        if w:
            s["weather"] = w


def build(config_path: Path = CONFIG_PATH, log=print, allow_missing: bool = False) -> dict:
    """Scan the folders and write cache/data.json. Raises guard.MissingFolders, before changing anything, when a
    folder that held files at the last scan holds none now (a drive or share not connected), unless allow_missing."""
    t0 = time.perf_counter()
    cfg = load_config(config_path)
    raw_dir = _resolve(cfg["raw_dir"])
    sites = _load_sites()
    try:
        from ..core.catalog import Catalog
        catalog = Catalog()
    except Exception as e:  # noqa: BLE001 - names and types are a nicety, not a requirement
        log(f"catalog unavailable ({e}); using folder names")
        catalog = None

    media = MediaCache(CACHE_DIR / "media")
    raw = scan_raw(raw_dir) if raw_dir.is_dir() else {}
    archive_dir = _resolve(cfg["archive_dir"]) if cfg.get("archive_dir") else None
    archived = scan_raw(archive_dir) if archive_dir and archive_dir.is_dir() else {}
    in_working = len(raw)
    raw = merge_raw(raw, archived)          # nights moved to archive_dir (python -m photonlog archive) stay on the page
    if not raw:
        log(f"no Seestar or Dwarf files found in {raw_dir}")
    if catalog is not None and cfg.get("object_lookup", True):     # targets the catalog doesn't know: ask SIMBAD once
        unknown = [t.folder for k, t in raw.items() if not cfg["targets"].get(k, {}).get("category")]
        if objtypes.look_up(unknown, lambda n: catalog.find(n) is not None, log=log):
            from ..core.catalog import Catalog
            catalog = Catalog()

    infos = {k: describe(t, catalog, cfg["targets"]) for k, t in raw.items()}
    nights = {k: nights_for(t, int(cfg["night_cutoff_hour"])) for k, t in raw.items()}

    names = sorted({(norm(n), k) for k, i in infos.items() for n in (i["name"], i["id"], *i["aliases"]) if norm(n)},
                   key=lambda nk: -len(nk[0]))
    finals, unmatched = scan_processed(
        [_resolve(d) for d in cfg["processed_dirs"]], {e.lower() for e in cfg["image_extensions"]},
        [w.lower() for w in cfg["exclude_image_words"]], set(infos), names)
    # what went into each stack, which stack each image came from, and images saved twice
    from .platesolve import load as load_solution
    processed_dirs = [_resolve(d) for d in cfg["processed_dirs"]]
    keys = set(infos)
    stacks = find_stacks(raw_dir, processed_dirs, raw, int(cfg["night_cutoff_hour"]),
                         lambda p: match_target(p.stem, keys, names) or match_target(p.parent.name, keys, names),
                         _resolve(cfg["stacking_dir"]))
    stacks_by_target: dict[str, list[Stack]] = defaultdict(list)
    for st in stacks:
        stacks_by_target[st.target].append(st)
    from .stackset import list_sets
    sets_by_target: dict[str, list[dict]] = defaultdict(list)
    for s in list_sets(_resolve(cfg["stacking_dir"]), raw, int(cfg["night_cutoff_hour"])):
        sets_by_target[s.target].append(s.json())
    confirmed = lineage.load()
    picked_heroes = heroes.load()
    from . import notes as notes_mod
    own_notes = notes_mod.load()
    also =lineage.duplicates([p.path for p in finals],
                              prefer=lambda q: (load_solution(q) is None, q.stat().st_mtime))
    copies = {x for xs in also.values() for x in xs}
    # what each folder held, written into data.json: a folder that held something and now holds nothing is
    # probably a drive or share that isn't connected, and the scan stops here (library/guard.py)
    folders = {str(raw_dir): in_working}
    if archive_dir:
        folders[str(archive_dir)] = len(archived)
    for d in processed_dirs:
        folders[str(d)] = sum(guard.under(p, d) for p in [f.path for f in finals] + list(unmatched))
    if not allow_missing:
        guard.check(folders, guard.previous(DATA_PATH))
    finals = [p for p in finals if p.path not in copies]

    finals_by_target: dict[str, list[Processed]] = defaultdict(list)
    for p in finals:
        finals_by_target[p.target].append(p)

    sessions, targets = [], []
    for key, info in infos.items():
        rows = [session_json(n, cfg, sites, media) for n in nights[key]]
        if archived:
            stores = _stores(raw[key], archive_dir, int(cfg["night_cutoff_hour"]))
            for row, n in zip(rows, nights[key]):
                row["store"] = stores.get(n.night, "working")
        for row, n in zip(rows, nights[key]):
            row["stacks"] = _stack_use(stacks_by_target[key], n.night)
            row["subs"] = _sub_marks(n, stacks_by_target[key])
        night_notes = notes_mod.for_target(own_notes, "nights", info)
        for row in rows:
            row.update(night_notes.get(row["date"]) or {})
        sessions.extend(rows)
        versions = versions_for(info, nights[key], finals_by_target[key], media, stacks_by_target[key], confirmed, also)
        image_notes = notes_mod.for_target(own_notes, "images", info)
        for v in versions:
            v.update(image_notes.get(v["file"]) or {})
        targets.append({**info, **sky_position(info, nights[key]), "versions": versions,
                        "stacks": [st.json() for st in stacks_by_target[key]],
                        "stacksets": sets_by_target[key],
                        # the ★ picked one (config/heroes.yaml), else the newest processed image
                        "hero": heroes.hero_json(versions, heroes.chosen(picked_heroes, info))})

    _add_moon(sessions, {t["key"]: t for t in targets}, sites, log)
    add_weather(sessions, sites)

    # targets cut out of plate-solved frames (config/crops.yaml): no sessions of their own
    from .crops import crop_targets
    crops = crop_targets(cfg, {t["key"]: t for t in targets}, nights, media, catalog, log)
    targets.extend(crops)

    made, errors = media.generate()
    used_sites = {s["site"] for s in sessions if s["site"]}
    data = {
        "meta": {
            "title": cfg["title"],
            "eyebrow": eyebrow(cfg),
            "tagline": cfg["tagline"],
            "subtitle": cfg["subtitle"] or _subtitle(sessions, sites),
            "generated": datetime.now().isoformat(timespec="seconds"),
            "raw_dir": str(raw_dir),
            "folders": folders,
            "unmatched_images": [p.name for p in unmatched],
            "image_errors": errors,
        },
        # AstroBin's numeric filter ids (library.yaml's astrobin_filters), for the AstroBin acquisition CSV
        "astrobin_filters": _astrobin_filters(cfg),
        "sites": {k: {"name": v.get("name", k), "label": v.get("label"), "bortle": v.get("bortle"),
                      "bortle_source": v.get("bortle_source"), "note": v.get("note")} for k, v in sites.items() if k in used_sites},
        "targets": targets,
        "sessions": sorted(sessions, key=lambda s: (s["date"], s["target"])),
    }
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = DATA_PATH.with_suffix(".part")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(DATA_PATH)

    secs = time.perf_counter() - t0
    hours = sum(s["seconds"] for s in sessions) / 3600
    shown = sum(1 for c in crops if c["crop"]["visibility"] == "show")
    summary = {"targets": len(targets) - len(crops), "crops": shown, "hidden_crops": len(crops) - shown,
               "sessions": len(sessions), "nights": len({s["date"] for s in sessions}),
               "frames": sum(s["frames"] for s in sessions), "hours": round(hours, 2),
               "finals": len(finals), "stacks": len(stacks), "duplicates": len(copies),
               "images_made": made, "seconds": round(secs, 1)}
    cropped = f" (+{shown} cut from plate-solved frames, {len(crops) - shown} hidden)" if crops else ""
    log(f"{summary['targets']} targets{cropped}, {summary['nights']} nights, {summary['sessions']} sessions, "
        f"{summary['frames']:,} frames, {hours:.1f} h, {len(stacks)} stacks, {len(finals)} processed images "
        f"({made} new previews) in {secs:.1f} s")
    for e in errors:
        log(f"  image skipped: {e}")
    for kept, others in also.items():
        log(f"  same image saved {len(others) + 1} times: {kept.name} (also {', '.join(x.name for x in others)})")
    if unmatched:
        log(f"  {len(unmatched)} processed image(s) matched no target: "
            + ", ".join(p.name for p in unmatched[:6]) + (" …" if len(unmatched) > 6 else ""))
    return summary

"""The setup screen: where the folders are, what the observing sites are called, the telescopes, the Instagram name.

It shows what config/library.yaml and config/locations.yaml say, checks the folders, and lists the places the
Seestar was at (the GPS position it writes into its files, as the last scan found it): those within
site_radius_km of a site are that site's nights, the rest are offered as new sites to name. A Dwarf writes no
position, so a site can also be added by hand with its latitude and longitude. Nothing is written
until the page's Save: then raw_dir, processed_dirs and handle are replaced in library.yaml (its comments and
other settings kept) and locations.yaml is written again from the sites kept (fields the screen doesn't show,
such as min_alt or region, kept as they were).

The telescopes are the ones the last scan's sessions name, each with the profile PhotonLog uses for it
(core/telescopes.py: built in, or config/telescopes.yaml's). One it has no profile for can be given one here:
Save adds it to telescopes.yaml, written whole (its header comment kept), as locations.yaml is.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

from ..core import geocode, safewrite, skyglow, telescopes
from ..core.platform import TRASH
from ..library.build import CONFIG_PATH, DATA_PATH, LOCATIONS_PATH, WIDE_CAMERA, _resolve, load_config
from ..library.scan import distance_km

PICK_FOLDER = """
import tkinter as tk
from tkinter import filedialog
root = tk.Tk()
root.withdraw()
root.attributes("-topmost", True)
print(filedialog.askdirectory(parent=root, title=__import__("sys").argv[1], initialdir=__import__("sys").argv[2] or None) or "")
"""


def _raw_locations() -> dict:
    if not LOCATIONS_PATH.exists():
        return {}
    return yaml.safe_load(safewrite.read_text(LOCATIONS_PATH)) or {}


def _sessions() -> list[dict]:
    try:
        return json.loads(DATA_PATH.read_text(encoding="utf-8")).get("sessions") or []
    except (OSError, ValueError):
        return []


def _folder(text: str) -> dict:
    """What the screen says of a folder: where it is and whether it's there."""
    path = _resolve(text) if text else None
    return {"text": text, "path": str(path) if path else "", "found": bool(path and path.is_dir())}


def _raw_check(path: Path) -> str:
    if not path.is_dir():
        return ""
    subs = [p for p in path.iterdir() if p.is_dir() and p.name.lower().endswith("_sub")]
    runs = [p for p in path.iterdir() if p.is_dir() and p.name.upper().startswith("DWARF_RAW_")]
    found = [f"{len(subs)} Seestar target folders with subs"] * bool(subs) + [f"{len(runs)} Dwarf runs"] * bool(runs)
    return (" and ".join(found) if found
            else "No telescope folders here (a Seestar's end in _sub, such as M 31_sub; "
                 "a Dwarf's Astronomy folder has DWARF_RAW_… folders)")


def sites_state(cfg: dict | None = None) -> list[dict]:
    """The sites in locations.yaml with how many nights the last scan found at each, then the places
    the Seestar was at that are no site yet (grouped within site_radius_km), with their nights."""
    cfg = cfg or load_config()
    radius = float(cfg["site_radius_km"])
    rows = [{"key": key, "name": str(s.get("name") or key), "region": str(s.get("region") or ""), "bortle": s.get("bortle"),
             "lat": float(s["lat"]), "lon": float(s["lon"]), "nights": set()}
            for key, s in (_raw_locations().get("sites") or {}).items()]
    found: list[dict] = []
    for s in _sessions():
        if not s.get("gps"):        # a night with no position: the site it was given (only site, or default_site)
            r = next((r for r in rows if r["key"] == s.get("site")), None)
            if r:
                r["nights"].add(s["date"])
            continue
        lat, lon = s["gps"]
        near = [r for r in rows + found if distance_km(lat, lon, r["lat"], r["lon"]) <= radius]
        if near:
            r = min(near, key=lambda r: distance_km(lat, lon, r["lat"], r["lon"]))
            r["nights"].add(s["date"])
            r.get("points", []).append((lat, lon))
        else:
            found.append({"key": None, "name": "", "region": "", "bortle": None, "lat": lat, "lon": lon, "nights": {s["date"]},
                          "points": [(lat, lon)]})
    for r in found:     # a new place sits where its nights were, not where the first one was
        pts = r.pop("points")
        r["lat"], r["lon"] = (round(sum(p[i] for p in pts) / len(pts), 3) for i in (0, 1))
        r["first"], r["last"] = min(r["nights"]), max(r["nights"])
    # places marked "Not a site" in Settings stay out of the list
    ignored = [(float(p[0]), float(p[1])) for p in cfg.get("ignored_places") or [] if isinstance(p, (list, tuple)) and len(p) == 2]
    found = [r for r in found if not any(distance_km(r["lat"], r["lon"], a, b) <= radius for a, b in ignored)]
    # a site without a Bortle number shows Clear Outside's estimate if it was looked up before; opening Settings
    # never goes online (the places in `found` may be ones the user never wants to name)
    for r in rows + found:
        r["bortle"], r["bortle_source"] = skyglow.bortle_for(r, cfg, online=False)
        r["estimate"] = skyglow.cached(r["lat"], r["lon"])      # what Clear Outside says, beside your own number
    return [{**r, "nights": len(r["nights"])} for r in rows + found]


_PROFILE_KEYS = ("aperture_mm", "focal_mm", "pixel_um", "sensor_px")


def _profile_row(t: telescopes.Telescope, mine: dict) -> dict:
    yours = any(telescopes._key(m) == telescopes._key(t.model) for m in mine)
    return {"model": t.model, "name": t.name, "known": True,
            "source": ("yours" if t.model not in telescopes.BUILTIN else "built in, changed in telescopes.yaml")
            if yours else "built in",
            "aperture_mm": t.aperture_mm, "focal_mm": t.focal_mm, "pixel_um": t.pixel_um, "sensor_px": list(t.sensor_px),
            "wide": t.has_wide and {"focal_mm": t.wide_focal_mm, "pixel_um": t.wide_pixel_um}}


def telescopes_state(cfg: dict | None = None) -> list[dict]:
    """The telescopes the last scan's sessions name, with their nights and the profile each one gets; one with no
    profile is `known: False` (its model as the files name it, to give one); then telescopes.yaml's own profiles
    that no session names yet."""
    cfg = cfg or load_config()
    mine = telescopes.read_mine()
    every = telescopes.profiles(cfg, mine)
    by_name = {str(v): str(k) for k, v in (cfg.get("telescope_names") or {}).items()}   # a name back to its model
    rows: dict[str, dict] = {}
    for s in _sessions():
        seen = str(s.get("telescope") or "").strip()
        if not seen:
            continue
        wide = seen.endswith(WIDE_CAMERA)
        base = seen[:-len(WIDE_CAMERA)] if wide else seen
        t = telescopes.find(base, cfg)
        key = t.model if t else base
        if key not in rows:
            rows[key] = (_profile_row(every.get(t.model, t), mine) if t else
                         {"model": by_name.get(base, base), "name": base, "known": False, "source": "",
                          "aperture_mm": None, "focal_mm": None, "pixel_um": None, "sensor_px": None, "wide": False})
            rows[key].update(nights=set(), wide_nights=set())
        rows[key]["wide_nights" if wide else "nights"].add(s.get("date"))
    out = [{**r, "nights": len(r["nights"]), "wide_nights": len(r["wide_nights"])}
           for r in sorted(rows.values(), key=lambda r: (r["known"], -len(r["nights"]) - len(r["wide_nights"])))]
    named = {telescopes._key(r["model"]) for r in out}
    for model in mine:
        t = telescopes.lookup(str(model), every)
        if t is not None and telescopes._key(t.model) not in named:
            out.append({**_profile_row(t, mine), "nights": 0, "wide_nights": 0})
    for model, message in telescopes.problems(cfg).items():   # the file, or an entry it can't use: shown to fix or remove
        given = mine.get(model) or next((v for m, v in mine.items() if telescopes._key(m) == telescopes._key(model)), {})
        given = given if isinstance(given, dict) else {}
        row = next((r for r in out if r["model"] == model and not r["known"]), None)
        if row is None:
            row = {"model": model, "name": model, "known": False, "source": "", "wide": False, "nights": 0, "wide_nights": 0}
            out.insert(0, row)
        sensor = given.get("sensor_px")
        num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else None   # noqa: E731
        row.update(error=message, file_error=not model, name=str(given.get("name") or row["name"]),
                   aperture_mm=num(given.get("aperture_mm")), focal_mm=num(given.get("focal_mm")),
                   pixel_um=num(given.get("pixel_um")),
                   sensor_px=[num(v) for v in sensor] if isinstance(sensor, list) and len(sensor) == 2 else None)
    return out


def _telescopes_text(rows: list, cfg: dict) -> str | None:
    """telescopes.yaml's new text with the profiles the screen gives for unknown telescopes; None if it gives none."""
    mine = telescopes.read_mine()
    added, dropped = {}, set()
    for row in rows or []:
        model = str(row.get("model") or "").strip()
        if row.get("remove"):           # an entry of telescopes.yaml that can't be used, taken out
            dropped |= {m for m in mine if telescopes._key(m) == telescopes._key(model)}
            continue
        given = {k: row.get(k) for k in ("name", *_PROFILE_KEYS)}
        if all(v in (None, "", []) for v in given.values()) or (model and all(
                v in (None, "", []) for k, v in given.items() if k != "name")):
            continue                    # left empty: no profile yet
        if not model:
            raise ValueError(f"{given['name'] or 'A telescope you added'}: give its model as its files' TELESCOP "
                             "says it (e.g. RedCat51), so PhotonLog knows which files are its.")
        missing = [k for k in _PROFILE_KEYS if given[k] in (None, "", [])]
        if missing or len(given["sensor_px"]) != 2:
            raise ValueError(f"{given['name'] or model}: a telescope's profile needs its lens or mirror across (mm), "
                             "focal length (mm), pixel size (µm) and sensor (width × height in pixels).")
        try:
            prof = {"name": str(given["name"] or model).strip(), "aperture_mm": float(given["aperture_mm"]),
                    "focal_mm": float(given["focal_mm"]), "pixel_um": float(given["pixel_um"]),
                    "sensor_px": [int(v) for v in given["sensor_px"]]}
        except (TypeError, ValueError):
            raise ValueError(f"{given['name'] or model}: the profile's sizes must be numbers.") from None
        if min(prof["aperture_mm"], prof["focal_mm"], prof["pixel_um"], *prof["sensor_px"]) <= 0:
            raise ValueError(f"{prof['name']}: the profile's sizes must be more than 0.")
        for k in ("aperture_mm", "focal_mm", "pixel_um"):
            prof[k] = int(prof[k]) if prof[k].is_integer() else prof[k]       # 51, not 51.0
        added[model] = prof
    if not added and not dropped:
        return None
    unread = telescopes.problems(cfg).get("")
    if unread:                          # never write over a file that didn't read: what's in it would be lost
        raise ValueError(f"{unread}. Fix it in a text editor first; until then only the built-in telescopes are used.")
    for m in dropped:
        mine.pop(m, None)
    for model in added:                 # the screen's spelling replaces the file's ("Dwarf 3" for "DWARF 3")
        for m in [m for m in mine if telescopes._key(m) == telescopes._key(model)]:
            mine.pop(m)
    mine.update(added)
    bad = telescopes.problems(cfg, {m: mine[m] for m in added})
    if bad:
        raise ValueError(next(iter(bad.values())))
    text = safewrite.read_text(telescopes.TELESCOPES_PATH) if telescopes.TELESCOPES_PATH.exists() else ""
    header = []
    for line in text.splitlines():
        if line.strip() and not line.startswith("#"):
            break
        header.append(line)
    return ("\n".join(header).rstrip() + "\n" if header else "") \
        + yaml.safe_dump({"telescopes": mine}, sort_keys=False, allow_unicode=True, default_flow_style=None, width=200)


def state() -> dict:
    cfg = load_config()
    raw = _folder(str(cfg["raw_dir"] or ""))
    raw["check"] = _raw_check(Path(raw["path"])) if raw["found"] else ""
    return {
        "ok": True,
        "needs_setup": not raw["found"],
        "raw_dir": raw,
        "processed_dirs": [_folder(str(p)) for p in cfg["processed_dirs"] or []],
        "handle": cfg.get("handle") or "",
        "timezone": _raw_locations().get("timezone") or "",
        "sites": sites_state(cfg),
        "telescopes": telescopes_state(cfg),
        "builtin_telescopes": [t.name for t in telescopes.profiles(cfg).values() if t.model in telescopes.BUILTIN],
        "telescope_choices": [t.name for t in telescopes.profiles(cfg).values()],
        "main_telescope": telescopes.default(cfg).name,
        "site_radius_km": cfg["site_radius_km"],
        "default_site": cfg.get("default_site") or "",
        "sky_bortle": cfg.get("sky_bortle") or "",
        "ignored_places": len(cfg.get("ignored_places") or []),
        "scanned": bool(_sessions()),
        "trash": TRASH,
    }


def check(text: str) -> dict:
    """A folder typed or picked on the screen, checked before Save."""
    f = _folder(text.strip())
    f["check"] = _raw_check(Path(f["path"])) if f["found"] else ""
    return {"ok": True, **f}


def pick_folder(title: str, start: str = "") -> dict:
    """Windows' folder picker, opened by the server (it runs on this PC), in a process of its own so Tk
    has a main thread to itself."""
    start_dir = _resolve(start) if start else None
    r = subprocess.run([sys.executable, "-c", PICK_FOLDER, title,
                        str(start_dir) if start_dir and start_dir.is_dir() else ""],
                       capture_output=True, text=True, timeout=600)
    path = r.stdout.strip()
    return {"ok": True, "path": str(Path(path)) if path else ""}


# --- Save -----------------------------------------------------------------------------------------

def _yaml_str(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def _set_key(text: str, key: str, block: str) -> str:
    """Replace a top-level key of library.yaml (its line, and the indented list under it), or add it at the end."""
    pat = re.compile(rf"^{key}:.*\n(?:[ \t]+.*\n|[ \t]*\n(?=[ \t]+-))*", re.M)
    if pat.search(text):
        return pat.sub(lambda _: block, text, count=1)
    return text.rstrip("\n") + "\n\n" + block


def _slug(name: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "site"
    key, i = base, 2
    while key in taken:
        key, i = f"{base}_{i}", i + 1
    return key


def bortle(lat: str, lon: str) -> dict:
    """Clear Outside's Bortle estimate for a spot, looked up when Settings' "Look up online" asks for it."""
    try:
        lat_f, lon_f = float(lat), float(lon)
    except ValueError:
        raise ValueError("Give the site its latitude and longitude first.") from None
    est = skyglow.lookup(lat_f, lon_f, retry=True)       # the user asked: try again even after a failure
    if est is None:
        raise ValueError("Clear Outside couldn't be reached or has no estimate for this spot: type the number.")
    return {"ok": True, "estimate": est}


def find_place(text: str) -> dict:
    """Places for a town or address typed in Settings, from OpenStreetMap, when "Find" is pressed."""
    text = text.strip()
    if not text:
        raise ValueError("Type a town or a place to look for, such as “San Marcos, CA”.")
    try:
        places = geocode.search(text)
    except (OSError, ValueError):
        raise ValueError("OpenStreetMap couldn't be reached: type the latitude and longitude instead.") from None
    if not places:
        raise ValueError(f"OpenStreetMap found no place called “{text}”.")
    return {"ok": True, "places": places}


def save_sky(bortle) -> int | None:
    """Settings' "Your sky" Save: the one Bortle number the typical hours for a goal use (library.yaml's
    sky_bortle); empty clears it, and then each target's own site's number is used."""
    if bortle in (None, ""):
        b = None
    else:
        try:
            b = int(bortle)
        except (TypeError, ValueError):
            raise ValueError("Your sky: a Bortle number from 1 (darkest) to 9 (inner city).") from None
        if not 1 <= b <= 9:
            raise ValueError("Your sky: the Bortle number goes from 1 to 9.")
    with safewrite.CONFIG_LOCK:
        lib = safewrite.read_text(CONFIG_PATH) if CONFIG_PATH.exists() else ""
        safewrite.write_text(CONFIG_PATH, _set_key(lib, "sky_bortle", f"sky_bortle: {b if b else 'null'}\n"))
    return b


def save(body: dict) -> dict:
    """Settings' Save: library.yaml, locations.yaml and telescopes.yaml, together and one Save at a time (the Phone
    popover's Share writes library.yaml too)."""
    with safewrite.CONFIG_LOCK:
        return _save_settings(body)


def _save_settings(body: dict) -> dict:
    raw_dir = str(body.get("raw_dir") or "").strip()
    if not raw_dir:
        raise ValueError("Pick the folder you copy off your telescope.")
    processed = [p.strip() for p in body.get("processed_dirs") or [] if str(p).strip()]
    handle = str(body.get("handle") or "").strip()
    if handle and not handle.startswith("@"):
        handle = "@" + handle

    old = _raw_locations()
    old_sites = old.get("sites") or {}
    sites: dict[str, dict] = {}
    for row in body.get("sites") or []:
        name = str(row.get("name") or "").strip()
        if row.get("remove") or row.get("ignore") or not name:
            continue
        bortle = row.get("bortle")
        if bortle in (None, "") and row.get("lat") not in (None, "") and row.get("lon") not in (None, ""):
            bortle = skyglow.bortle_for({"lat": row["lat"], "lon": row["lon"]})[0]
        if bortle in (None, ""):
            raise ValueError(f"Give {name} its Bortle number (1 = darkest sky, 9 = inner city), "
                             "or press “Look up online” for Clear Outside's estimate.")
        bortle = int(bortle)
        if not 1 <= bortle <= 9:
            raise ValueError(f"{name}: the Bortle number goes from 1 to 9.")
        # the cards print the region, and the site's name when there is none: so a region is asked for
        region = str(row.get("region") or "").strip()
        if not region:
            raise ValueError(f"Give {name} a region, such as “Bavaria, Germany”: the cards print it, never the "
                             "site's name.")
        key = row.get("key")
        site = dict(old_sites.get(key) or {}) if key in old_sites else {}
        if site.get("name") != name or not site.get("label"):
            site["label"] = name.upper()
        if site.get("region") != region:
            site.pop("region_es", None)         # the Spanish one was of the old region
        site.update(name=name, region=region, bortle=bortle)
        new = not key or key not in old_sites
        if new:
            key = _slug(name, set(sites) | set(old_sites))
        if new or row.get("moved"):         # a new site, or a saved one whose position was changed in Settings
            try:
                lat, lon = float(row["lat"]), float(row["lon"])
            except (KeyError, TypeError, ValueError):
                raise ValueError(f"Give {name} its latitude and longitude (e.g. 33.14 and -117.17).") from None
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError(f"{name}: latitude goes from -90 to 90, longitude from -180 to 180.")
            site.update(lat=round(lat, 3), lon=round(lon, 3))
        # name first, as a person would write it
        sites[key] = {"name": site.pop("name"), "label": site.pop("label"), **site}
    if not sites:
        raise ValueError("Keep or name at least one observing site.")
    # nights with no position: picked by the site's key, or its name for a site added just now
    pick = str(body.get("default_site") or "").strip()
    default_site = pick if pick in sites else next(
        (k for k, v in sites.items() if pick and v["name"].casefold() == pick.casefold()), None)

    cfg_before = load_config()
    lib = safewrite.read_text(CONFIG_PATH) if CONFIG_PATH.exists() else ""
    lib = _set_key(lib, "raw_dir", f"raw_dir: {_yaml_str(raw_dir)}\n")
    lib = _set_key(lib, "processed_dirs", "processed_dirs:\n" + "".join(f"  - {_yaml_str(p)}\n" for p in processed)
                   if processed else "processed_dirs: []\n")
    lib = _set_key(lib, "handle", f"handle: {_yaml_str(handle) if handle else 'null'}\n")
    # found places marked "Not a site" (or all of them shown again)
    ignored = [] if body.get("show_ignored") else [list(p) for p in cfg_before.get("ignored_places") or []]
    ignored += [[round(float(r["lat"]), 2), round(float(r["lon"]), 2)] for r in body.get("sites") or []
                if r.get("ignore") and not r.get("key") and r.get("lat") not in (None, "") and r.get("lon") not in (None, "")]
    lib = _set_key(lib, "ignored_places", "ignored_places: " + (json.dumps(ignored) if ignored else "[]") + "\n")
    lib = _set_key(lib, "default_site", f"default_site: {_yaml_str(default_site) if default_site and len(sites) > 1 else 'null'}\n")

    loc_text = safewrite.read_text(LOCATIONS_PATH) if LOCATIONS_PATH.exists() else ""
    header = []
    for line in loc_text.splitlines():
        if line.strip() and not line.startswith("#"):
            break
        header.append(line)
    timezone = str(body.get("timezone") or old.get("timezone") or "UTC")
    loc = ("\n".join(header).rstrip() + "\n" if header else "") + f"timezone: {timezone}\n\n" \
        + yaml.safe_dump({"sites": sites}, sort_keys=False, allow_unicode=True, default_flow_style=False)

    cfg = load_config()
    scopes = _telescopes_text(body.get("telescopes") or [], cfg)
    main = str(body.get("main_telescope") or "").strip()
    if main:
        mine = telescopes.read_mine()
        if scopes is not None:
            mine = (yaml.safe_load(scopes) or {}).get("telescopes") or {}
        t = telescopes.find(main, cfg) or telescopes.lookup(main, telescopes.profiles(cfg, mine)) or next(
            (t for t in telescopes.profiles(cfg, mine).values() if t.name.casefold() == main.casefold()), None)
        if t is None:
            raise ValueError(f"{main} isn't a telescope PhotonLog knows: add it under Your telescopes first.")
        lib = _set_key(lib, "default_telescope", f"default_telescope: {_yaml_str(t.name)}\n")

    yaml.safe_load(lib), yaml.safe_load(loc)        # both must still read before either is written
    safewrite.write_text(CONFIG_PATH, lib)
    safewrite.write_text(LOCATIONS_PATH, loc)
    if scopes is not None:
        safewrite.write_text(telescopes.TELESCOPES_PATH, scopes)
    return {"ok": True}

"""The setup screen: where the folders are, what the observing sites are called, the Instagram name.

It shows what config/library.yaml and config/locations.yaml say, checks the folders, and lists the places the
Seestar was at (the GPS position it writes into its files, as the last scan found it): those within
site_radius_km of a site are that site's nights, the rest are offered as new sites to name. Nothing is written
until the page's Save: then raw_dir, processed_dirs and handle are replaced in library.yaml (its comments and
other settings kept) and locations.yaml is written again from the sites kept (fields the screen doesn't show,
such as min_alt or region, kept as they were).
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

from ..core.platform import TRASH
from ..library.build import CONFIG_PATH, DATA_PATH, LOCATIONS_PATH, _resolve, load_config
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
    return yaml.safe_load(LOCATIONS_PATH.read_text(encoding="utf-8")) or {}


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
    return (f"{len(subs)} target folders with subs" if subs
            else "No Seestar target folders here (the scope's folders end in _sub, such as M 31_sub)")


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
        if not s.get("gps"):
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
    return [{**r, "nights": len(r["nights"])} for r in rows + found]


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
        "site_radius_km": cfg["site_radius_km"],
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


def save(body: dict) -> dict:
    raw_dir = str(body.get("raw_dir") or "").strip()
    if not raw_dir:
        raise ValueError("Pick the folder you copy off your Seestar.")
    processed = [p.strip() for p in body.get("processed_dirs") or [] if str(p).strip()]
    handle = str(body.get("handle") or "").strip()
    if handle and not handle.startswith("@"):
        handle = "@" + handle

    old = _raw_locations()
    old_sites = old.get("sites") or {}
    sites: dict[str, dict] = {}
    for row in body.get("sites") or []:
        name = str(row.get("name") or "").strip()
        if row.get("remove") or not name:
            continue
        bortle = row.get("bortle")
        if bortle in (None, ""):
            raise ValueError(f"Give {name} its Bortle number (1 = darkest sky, 9 = inner city).")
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
        if not key or key not in old_sites:
            key = _slug(name, set(sites) | set(old_sites))
            site.update(lat=round(float(row["lat"]), 3), lon=round(float(row["lon"]), 3))
        # name first, as a person would write it
        sites[key] = {"name": site.pop("name"), "label": site.pop("label"), **site}
    if not sites:
        raise ValueError("Keep or name at least one observing site.")

    lib = CONFIG_PATH.read_text(encoding="utf-8") if CONFIG_PATH.exists() else ""
    lib = _set_key(lib, "raw_dir", f"raw_dir: {_yaml_str(raw_dir)}\n")
    lib = _set_key(lib, "processed_dirs", "processed_dirs:\n" + "".join(f"  - {_yaml_str(p)}\n" for p in processed)
                   if processed else "processed_dirs: []\n")
    lib = _set_key(lib, "handle", f"handle: {_yaml_str(handle) if handle else 'null'}\n")

    loc_text = LOCATIONS_PATH.read_text(encoding="utf-8") if LOCATIONS_PATH.exists() else ""
    header = []
    for line in loc_text.splitlines():
        if line.strip() and not line.startswith("#"):
            break
        header.append(line)
    timezone = str(body.get("timezone") or old.get("timezone") or "UTC")
    loc = ("\n".join(header).rstrip() + "\n" if header else "") + f"timezone: {timezone}\n\n" \
        + yaml.safe_dump({"sites": sites}, sort_keys=False, allow_unicode=True, default_flow_style=False)

    yaml.safe_load(lib), yaml.safe_load(loc)        # both must still read before either is written
    CONFIG_PATH.write_text(lib, encoding="utf-8")
    LOCATIONS_PATH.write_text(loc, encoding="utf-8")
    return {"ok": True}

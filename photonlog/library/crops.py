"""Extra targets cut out of plate-solved frames.

config/crops.yaml says, per target, which of its processed images is "the frame" (solved with
`python -m photonlog solve IMAGE` or the page's Plate solving section) and what to do with each catalog
object inside it:

    NGC 7331:
      frame: ../PROCESSED/AstroWizard/JPGs/NGC7331_secondNight_SuperNova.jpg
      show:                     # own card and Universe ring, cropped out of the frame
        - NGC 7343
        - {name: Stephan's Quintet, id: HCG 92, members: [NGC 7317, NGC 7318A, NGC 7318B, NGC 7319, NGC 7320]}
      hide: []                  # only in the Universe view, with "All plate-solved objects" on
      ignore: [NGC 7325]        # left out

An object that isn't listed is hidden if the catalogue gives it a size and ignored if not (those are mostly
single stars that got an NGC number). The faint galaxies SIMBAD adds (UGC, PGC and the like, at least
platesolve.FAINT_MIN_PX wide in the picture) are ignored unless listed, so they never crowd the Universe view. A crop is a square around the object's catalogue circle (around
all of a group's circles) with sky around it, at least 3′ wide. Crops follow the objects, not pixels:
solve a better image, make it the frame, and every crop is cut again from it.

A crop has no nights of its own. The page shows its frame target's hours and nights on its card, but
totals only ever add up sessions, and those stay with the frame's target.

Distances and types come from data/objects.json; objects it doesn't know are looked up on SIMBAD once
(cached in data/solves/_simbad.json). Shown targets are added to data/objects.json like a wishlist
lookup, so the cards know them too.
"""

from __future__ import annotations

import json
import re
import statistics
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import yaml

from . import platesolve
from ..core.paths import ROOT, remap
from .build import category_of
from .scan import norm
from ..core.sky import galactic

CROPS_PATH = ROOT / "config" / "crops.yaml"
LOOKUPS_PATH = platesolve.SOLVES_DIR / "_simbad.json"
MIN_CROP_ARCMIN = 3.0
CROP_MARGIN = 1.6              # crop side = this × the extent of the circles
STATES = ("show", "hide", "ignore")

HEADER = """\
# Extra targets cut out of plate-solved frames. The imaging database's "Plate solving" section writes
# this file; you can edit it by hand too (then press Rescan). Per target:
#   frame:  the processed image that was plate-solved (its solution is in data/solves/)
#   show:   objects with their own card and Universe ring, cut out of the frame. An entry is a catalog id,
#           or {name, id, members} for several objects shown as one target (id: its catalog id, if any)
#   hide:   only in the Universe view, with "All plate-solved objects" on (the default for anything with a size)
#   ignore: left out (the default for objects without a size, mostly stars that got an NGC number, and for the
#           faint galaxies only SIMBAD knows: UGC, PGC and the like)
# Optional on a show/hide entry: size_arcmin, the crop's side (default: the circles plus some sky, ≥ 3′).
"""

_lock = threading.Lock()


# --- config/crops.yaml ---------------------------------------------------------------------

def load_config(path: Path = CROPS_PATH) -> dict[str, dict]:
    """Target name as written in the file -> its entry."""
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {str(k): v or {} for k, v in raw.items()}


def entry_for(cfg: dict[str, dict], key: str, target_id: str | None = None) -> tuple[str | None, dict]:
    """The entry for a target, matched like folder names ("NGC 7331", "ngc7331", "NGC_7331")."""
    for name, e in cfg.items():
        if norm(name) in (key, norm(target_id or "")):
            return name, e
    return None, {}


def _entries(items) -> list[dict]:
    """show/hide items -> {id, name, members, size_arcmin}; a plain id is a group of one."""
    out = []
    for it in items or []:
        if isinstance(it, str):
            out.append({"id": it, "name": None, "members": [it], "size_arcmin": None})
        elif isinstance(it, dict) and (it.get("members") or it.get("id")):
            members = [str(m) for m in it.get("members") or [it["id"]]]
            out.append({"id": str(it["id"]) if it.get("id") else None, "name": it.get("name") or None,
                        "members": members, "size_arcmin": it.get("size_arcmin")})
    return out


def _yaml_entry(e: dict):
    if e.get("name") is None and len(e["members"]) == 1 and norm(e["members"][0]) == norm(e.get("id") or e["members"][0]) \
            and not e.get("size_arcmin"):
        return e["members"][0]
    out = {k: v for k, v in (("name", e.get("name")), ("id", e.get("id")), ("members", e["members"]),
                             ("size_arcmin", e.get("size_arcmin"))) if v}
    return out


def save_entry(target_name: str, entry: dict | None, path: Path = CROPS_PATH) -> None:
    """Replace one target's entry (None removes it), keeping the others as they are."""
    with _lock:
        cfg = load_config(path)
        old = next((k for k in cfg if norm(k) == norm(target_name)), None)
        if old:
            del cfg[old]
        if entry:
            cfg[target_name] = {
                "frame": entry["frame"],
                **({"show": [_yaml_entry(e) for e in entry.get("show", [])]} if entry.get("show") else {}),
                **({"hide": [_yaml_entry(e) for e in entry.get("hide", [])]} if entry.get("hide") else {}),
                **({"ignore": sorted(set(entry.get("ignore", [])), key=_natural)} if entry.get("ignore") else {}),
            }
        lines = []
        for name, e in sorted(cfg.items(), key=lambda kv: _natural(kv[0])):
            lines.append(f"{_flow(name)}:")
            for k, v in e.items():
                if k in ("show", "hide") and isinstance(v, list):     # one target per line
                    lines.append(f"  {k}:")
                    lines += [f"    - {_flow(item)}" for item in v]
                else:
                    lines.append(f"  {k}: {_flow(v)}")
        path.write_text(HEADER + "\n" + "\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _flow(v) -> str:
    """One YAML value on one line: NGC 7343, {name: Stephan's Quintet, members: [NGC 7317, …]}."""
    out = yaml.safe_dump(v, default_flow_style=True, sort_keys=False, allow_unicode=True, width=10 ** 6).strip()
    return out[:-4].rstrip() if out.endswith("\n...") else out


def _natural(s: str):
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", s)]


def set_frame_if_missing(target_name: str, image: Path) -> bool:
    _, e = entry_for(load_config(), norm(target_name))
    if e.get("frame"):
        return False
    save_entry(target_name, {"frame": platesolve.rel_path(image.resolve())})
    return True


def _frame_path(frame: str) -> Path:
    p = Path(remap(frame))
    return p if p.is_absolute() else (ROOT / p).resolve()


# --- SIMBAD, once per object ---------------------------------------------------------------

def load_lookups() -> dict[str, dict | None]:
    if not LOOKUPS_PATH.exists():
        return {}
    return json.loads(LOOKUPS_PATH.read_text(encoding="utf-8"))


def fetch_lookups(ids: list[str], log=print) -> dict[str, dict | None]:
    """Look up the ids SIMBAD hasn't been asked about yet (two at a time, to be gentle with it)."""
    from ..web.universe import lookup

    known = load_lookups()
    todo = [i for i in dict.fromkeys(ids) if norm(i) not in known]
    if todo:
        log(f"  looking up {len(todo)} object(s) on SIMBAD …")

        def one(i):
            try:
                return i, lookup(i), None
            except Exception as e:  # noqa: BLE001 - offline, or SIMBAD busy: try again next time
                return i, None, e

        with ThreadPoolExecutor(2) as ex:
            results = list(ex.map(one, todo))
        with _lock:
            known = load_lookups()
            for i, obj, err in results:
                if err is None:
                    known[norm(i)] = obj
            platesolve.SOLVES_DIR.mkdir(parents=True, exist_ok=True)
            LOOKUPS_PATH.write_text(json.dumps(known, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                                    encoding="utf-8", newline="\n")
        failed = [i for i, _, err in results if err is not None]
        if failed:
            log(f"  SIMBAD lookup failed for {', '.join(failed)} (offline?); they'll be tried again")
    return known


# --- one frame: its objects and what happens to each -----------------------------------------

def _siril(cfg: dict | None):
    try:
        return platesolve.find_siril((cfg or {}).get("siril_cli"))
    except platesolve.SolveError:
        return None              # objects then come from data/objects.json only


def own_targets(targets) -> dict[str, str]:
    """Catalog key -> target key, for every target with nights of its own (those are never cropped)."""
    own = {}
    for t in targets:
        for i in (t["key"], t.get("id"), t.get("catalog_id"), *(t.get("aliases") or [])):
            if i:
                own.setdefault(norm(i), t["key"])
    return own


def frame_state(target: dict, own_targets: dict[str, str], cfg: dict | None = None, frame: str | None = None) -> dict:
    """Everything the Plate solving section shows for one target.

    target: the target's row in data.json; own_targets: catalog key -> target key of every target
    that has nights of its own (those are never cropped). frame: show this image instead of the
    configured one.
    """
    name, entry = entry_for(load_config(), target["key"], target.get("id"))
    frame = frame or entry.get("frame")
    out = {"target": target["key"], "config_name": name, "frame": frame, "configured_frame": entry.get("frame"),
           "solution": None, "objects": [], "groups": [], "named_stars": [], "faint_min_px": platesolve.FAINT_MIN_PX}
    if not frame:
        return out
    path = _frame_path(frame)
    sol = platesolve.load(path)
    if sol is None:
        return out
    out["solution"] = {k: sol.get(k) for k in ("image", "width", "height", "solved", "solver", "center",
                                               "scale_arcsec", "fov_arcmin", "north_deg")}
    out["solution"]["stale"] = platesolve.is_stale(sol)
    platesolve.faint_galaxies(sol)          # asked of SIMBAD once, for frames solved before they were
    objects, groups = _classify(target, own_targets, sol, entry, cfg)    # choices are by object: any frame
    out["objects"], out["groups"] = objects, groups
    # the stars with a name, as the glass frame card tags them ("Taygeta · blue-white subgiant · 342 ly")
    from ..cards import glass, words
    out["named_stars"] = [{**s, "kind": words.star_kind(s.get("sp"))} for s in platesolve.named_stars(sol) or []]
    out["star_icon"] = glass.TAG_ICONS["star"]
    return out


def _classify(target: dict, own_targets: dict[str, str], sol: dict, entry: dict, cfg: dict | None):
    objects = platesolve.frame_objects(sol, _siril(cfg))
    lookups = load_lookups()
    by_id = {norm(o["id"]): o for o in objects}
    for o in objects:
        for a in o.get("aliases") or []:
            by_id.setdefault(norm(a), o)
    parent_ids = {target["key"], norm(target.get("id") or ""), norm(target.get("catalog_id") or "")} - {""}

    groups = []
    claimed: dict[str, str] = {}
    explicit: dict[str, str] = {}
    for state in ("show", "hide"):
        for e in _entries(entry.get(state)):
            present = [by_id[norm(m)]["id"] for m in e["members"] if norm(m) in by_id]
            if not present:
                continue
            if e["name"] or len(e["members"]) > 1:
                g = {**e, "members": present, "state": state, "missing": [m for m in e["members"] if norm(m) not in by_id]}
                g["name"] = g["name"] or g["id"] or " + ".join(present)
                groups.append(g)
                for m in present:
                    claimed[norm(m)] = g["name"]
                # the group's own catalog entry (HCG 92 for Stephan's Quintet) is the group, not one more object
                for i in (g["id"], g["name"]):
                    if i and norm(i) in by_id and by_id[norm(i)]["id"] not in present:
                        claimed[norm(by_id[norm(i)]["id"])] = g["name"]
                        by_id[norm(i)]["group_self"] = True
            else:
                explicit[norm(present[0])] = state
                if e.get("size_arcmin"):
                    by_id[norm(present[0])]["size_arcmin_crop"] = e["size_arcmin"]
    for i in entry.get("ignore") or []:
        explicit.setdefault(norm(str(i)), "ignore")

    rows = []
    for o in objects:
        k = norm(o["id"])
        keys = {k, norm(o.get("known") or "")} | {norm(a) for a in o.get("aliases") or []}
        lk = lookups.get(k) or {}
        row = {**o, "type": o.get("type") or lk.get("type"), "distance_ly": o.get("distance_ly") or lk.get("distance_ly"),
               "common_name": o.get("common_name") or (lk.get("common_name") if lk.get("common_name") != lk.get("id") else None),
               "group": claimed.get(k), "own_target": None}
        if keys & parent_ids:
            row["state"], row["own_target"] = "parent", target["key"]
        elif (own := next((own_targets[x] for x in keys if x in own_targets), None)):
            row["state"], row["own_target"] = "own", own
        elif row["group"]:
            row["state"] = next(g["state"] for g in groups if g["name"] == row["group"])
        else:
            row["state"] = explicit.get(k) or default_state(o)
        rows.append(row)
    return rows, groups


def default_state(o: dict) -> str:
    """What happens to an object config/crops.yaml doesn't mention."""
    return "hide" if o["diameter_arcmin"] and not o.get("faint") else "ignore"


def crop_box(sol: dict, circles: list[dict], size_arcmin: float | None = None) -> list[int]:
    """A square around the circles, with sky around them, inside the picture: [x0, y0, x1, y1] in pixels."""
    w, h, scale = sol["width"], sol["height"], sol["scale_arcsec"]
    default_r = 15 / scale                                  # a 0.5′ circle for objects without a size
    x0 = min(c["x"] - (c["r"] or default_r) for c in circles)
    x1 = max(c["x"] + (c["r"] or default_r) for c in circles)
    y0 = min(c["y"] - (c["r"] or default_r) for c in circles)
    y1 = max(c["y"] + (c["r"] or default_r) for c in circles)
    side = float(size_arcmin) * 60 / scale if size_arcmin else max(max(x1 - x0, y1 - y0) * CROP_MARGIN,
                                                                     MIN_CROP_ARCMIN * 60 / scale)
    side = min(side, w, h)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    left = min(max(cx - side / 2, 0), w - side)
    top = min(max(cy - side / 2, 0), h - side)
    s = round(side)                                         # exactly square, still inside the picture
    x0, y0 = min(round(left), w - s), min(round(top), h - s)
    return [x0, y0, x0 + s, y0 + s]


# --- the scan: crops become targets ----------------------------------------------------------

def crop_targets(cfg: dict, targets: dict[str, dict], nights: dict, media, catalog, log=print) -> list[dict]:
    """Target rows (data.json schema) for every shown and hidden crop of every configured frame."""
    from ..core.catalog import format_distance

    crops_cfg = load_config()
    if not crops_cfg:
        return []
    own = own_targets(targets.values())
    lookups = load_lookups()
    out = []
    for name, entry in crops_cfg.items():
        parent = next((t for k, t in targets.items() if norm(name) in (k, norm(t.get("id") or ""))), None)
        if parent is None:
            log(f"  config/crops.yaml: {name} is not one of your targets")
            continue
        if not entry.get("frame"):
            continue
        path = _frame_path(entry["frame"])
        sol = platesolve.load(path)
        if sol is None or not path.exists():
            log(f"  config/crops.yaml: {name}'s frame {Path(entry['frame']).name} is " +
                ("missing" if not path.exists() else "not plate-solved yet"))
            continue
        if platesolve.is_stale(sol):
            log(f"  {path.name} changed after it was plate-solved; crops may be off (solve it again)")
        rows, groups = _classify(parent, own, sol, entry, cfg)
        frame_media = media.pair(path)
        when = datetime.fromtimestamp(path.stat().st_mtime).date()
        upto = [n for n in nights.get(parent["key"], []) if n.night <= when]
        frame_version = next((v for v in parent.get("versions", []) if v.get("kind") == "final"
                              and path.name in (v.get("file"), *v.get("also", []))), None)
        frame = {"file": path.name, "path": platesolve.rel_path(path), "date": when.isoformat(),
                 "width": sol["width"], "height": sol["height"], **(frame_media or {})}
        parent["frame"] = {"path": frame["path"], "file": path.name, "crops": []}

        units = [{"name": g["name"], "id": g.get("id"), "members": [r for r in rows if r["group"] == g["name"] and not r.get("group_self")],
                  "state": g["state"], "size_arcmin": g.get("size_arcmin")} for g in groups]
        units += [{"name": None, "id": r["id"], "members": [r], "state": r["state"], "size_arcmin": r.get("size_arcmin_crop")}
                  for r in rows if not r["group"] and r["state"] in ("show", "hide")]
        for u in units:
            if u["state"] not in ("show", "hide") or not u["members"]:
                continue
            row = _crop_row(u, parent, sol, catalog, lookups, format_distance)
            box = crop_box(sol, u["members"], u["size_arcmin"])
            crop_media = media.pair(path, box=box)
            # what is in the frame image: its stack's numbers, else what was captured by then
            numbers = {"frames": sum(n.frames for n in upto), "hours": round(sum(n.seconds for n in upto) / 3600, 3),
                       "nights": len(upto), "stack": None}
            if (fv := frame_version) is not None:
                numbers = {k: fv.get(k) for k in ("frames", "hours", "nights", "stack")}
            cut = {**frame, "box": box, "circles": [{"id": m["id"], "x": m["x"], "y": m["y"], "r": m["r"]} for m in u["members"]]}
            row["versions"] = [{
                "kind": "crop", "date": frame["date"], **numbers,
                "detail": f"Cut from {path.name}", "file": path.name, "frame": cut, **(crop_media or {}),
            }, *_crop_versions(parent, path, sol, u, media)]
            row["hero"] = crop_media
            row["crop"] = {
                "parent": parent["key"], "parent_name": parent["name"],
                "visibility": "show" if u["state"] == "show" else "hidden",
                "members": sorted((m["id"] for m in u["members"]), key=_natural),
                "frame": cut,
            }
            if u["state"] == "show":
                row["crop"]["export"] = export_crop(path, box, row["name"], log)
            parent["frame"]["crops"].append(row["key"])
            out.append(row)
    return out


def _crop_versions(parent: dict, frame_path: Path, frame_sol: dict, u: dict, media) -> list[dict]:
    """The same crop cut from the parent's other plate-solved processed images, newest first: from each one
    that holds all of it, with that image's stack numbers and its own frame (so its cards start from it).
    The frame's crop stays the crop's picture; these sit beside it."""
    members = u["members"]
    k = frame_sol["scale_arcsec"]
    out = []
    for v in reversed(parent.get("versions", [])):
        if v.get("kind") != "final" or not v.get("solved") or not v.get("path"):
            continue
        src = _frame_path(v["path"])
        if src.resolve() == frame_path.resolve() or not src.exists():
            continue
        sol = platesolve.load(src)
        if sol is None or platesolve.is_stale(sol):
            continue
        xs, ys = platesolve.sky_to_image(sol, [m["ra"] for m in members], [m["dec"] for m in members])
        w, h = sol["width"], sol["height"]
        if not all(0 <= x < w and 0 <= y < h for x, y in zip(xs, ys)):
            continue
        # the catalogue circles again, in this image's pixels
        circles = [{"id": m["id"], "x": round(float(x), 1), "y": round(float(y), 1),
                    "r": round(m["r"] * k / sol["scale_arcsec"], 1) if m["r"] else None} for m, x, y in zip(members, xs, ys)]
        box = crop_box(sol, circles, u["size_arcmin"])
        when = datetime.fromtimestamp(src.stat().st_mtime).date().isoformat()
        cut = {"file": src.name, "path": platesolve.rel_path(src), "date": when, "width": w, "height": h,
               **(media.pair(src) or {}), "box": box, "circles": circles}
        out.append({"kind": "crop", "date": when, **{x: v.get(x) for x in ("frames", "hours", "nights", "stack")},
                    "detail": f"Cut from {src.name}", "file": src.name, "frame": cut, **(media.pair(src, box=box) or {})})
    return out


def kind_of(detail: str) -> str | None:
    """What icon a name tag gets: galaxy, cluster, nebula or star (None: none fits)."""
    d = detail.lower()
    for word, kind in (("galax", "galaxy"), ("cluster", "cluster"), ("nebula", "nebula"), ("remnant", "nebula"),
                       ("cloud", "nebula"), ("star", "star")):
        if word in d:
            return kind
    return None


def frame_labels(target: dict, targets, sol: dict, catalog=None) -> list[dict]:
    """What is in one solved image, for the cards' *What's in this frame*: one entry per name on the card
    (a group is one, ignored objects none), its circle as fractions of the image width and height.

    targets: every target with nights of its own (data.json rows). Main first, then the shown ones, the
    nearest first.
    """
    from .build import load_config as library_config
    from ..core.catalog import Catalog, format_distance

    targets = list(targets)
    _, entry = entry_for(load_config(), target["key"], target.get("id"))
    rows, groups = _classify(target, own_targets(targets), sol, entry, library_config())
    lookups, catalog = load_lookups(), catalog or Catalog()
    names = {t["key"]: t for t in targets}
    w, h = sol["width"], sol["height"]
    default_r = 15 / sol["scale_arcsec"]
    units = [{"name": g["name"], "id": g.get("id"), "state": g["state"],
              "members": [r for r in rows if r["group"] == g["name"] and not r.get("group_self")]} for g in groups]
    seen_own = set()
    for r in rows:
        if r["group"] or r["state"] not in ("show", "hide", "parent", "own"):
            continue
        if r["own_target"]:                        # a target of its own (the main one too) is named once
            if r["own_target"] in seen_own:
                continue
            seen_own.add(r["own_target"])
        units.append({"name": None, "id": r["id"], "state": r["state"], "members": [r], "own": r["own_target"]})
    out = []
    for u in units:
        ms = u["members"]
        if not ms:
            continue
        if u.get("own"):
            t = names.get(u["own"]) or target
            key, cid, name, dist, kind = t["key"], t["id"], t["name"], t.get("distance_ly"), t.get("detail") or ""
        else:
            row = _crop_row({**u, "size_arcmin": None}, target, sol, catalog, lookups, format_distance)
            key, cid, name, dist, kind = norm(u["name"] or u["id"]), row["id"], row["name"], row["distance_ly"], row["detail"]
        x0 = min(m["x"] - (m["r"] or default_r) for m in ms)
        x1 = max(m["x"] + (m["r"] or default_r) for m in ms)
        y0 = min(m["y"] - (m["r"] or default_r) for m in ms)
        y1 = max(m["y"] + (m["r"] or default_r) for m in ms)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        r = max(((m["x"] - cx) ** 2 + (m["y"] - cy) ** 2) ** 0.5 + (m["r"] or default_r) for m in ms)
        out.append({"key": key, "id": cid, "name": name, "type": kind or "", "kind": kind_of(kind or ""), "distance_ly": dist,
                    "distance": format_distance(dist) if dist else None, "count": len(ms),
                    "main": u["state"] == "parent", "state": "show" if u["state"] in ("parent", "own") else u["state"],
                    "x": round(cx / w, 5), "y": round(cy / h, 5), "r": round(r / w, 5)})
    out.sort(key=lambda o: (not o["main"], o["state"] != "show", o["distance_ly"] or 1e30))
    keys = set()
    out = [o for o in out if not (o["key"] in keys or keys.add(o["key"]))]
    # two with the same name (M32 and M110 are both "Andromeda companion"): their catalog ids tell them apart
    same = {n for n in (o["name"] for o in out) if sum(o["name"] == n for o in out) > 1}
    for o in out:
        if o["name"] in same and o["id"]:
            o["name"] = o["id"]
    return out


EXPORT_DIR = ROOT / "output" / "crops"


def export_crop(src: Path, box: list[int], name: str, log=print) -> str | None:
    """The crop at full resolution in output/crops/, for the cards: rewritten when the frame or the box changes."""
    from PIL import Image, ImageOps

    safe = re.sub(r"[^\w.-]+", "_", name).strip("_") or "crop"
    out = EXPORT_DIR / f"{safe}_from_{src.stem}.jpg"
    stamp = out.with_suffix(".box")
    want = f"{','.join(map(str, box))}|{src.stat().st_mtime_ns}"
    try:
        if not (out.exists() and stamp.exists() and stamp.read_text() == want):
            EXPORT_DIR.mkdir(parents=True, exist_ok=True)
            with Image.open(src) as im:
                ImageOps.exif_transpose(im).crop(box).convert("RGB").save(out, "JPEG", quality=95)
            stamp.write_text(want)
        return platesolve.rel_path(out)
    except Exception as e:  # noqa: BLE001 - the page works without it
        log(f"  could not write {out.name}: {e}")
        return None


def _crop_row(u: dict, parent: dict, sol: dict, catalog, lookups: dict, format_distance) -> dict:
    from ..cards import words
    members = u["members"]
    ids = [i for i in (u["id"], u["name"]) if i]
    if len(members) == 1:
        ids.append(members[0]["id"])
    obj = next((o for i in ids if i and catalog and (o := catalog.find(i))), None)
    lk = next((lookups[norm(i)] for i in ids if i and lookups.get(norm(i))), None) or {}

    if obj:
        ra, dec, dist = obj.ra_deg, obj.dec_deg, obj.distance_ly
        detail, constellation = obj.type, obj.constellation
        size, mag = (obj.size_label if obj.size_arcmin else None), (obj.magnitude_label if obj.magnitude is not None else None)
        cat_id, aliases, common = obj.id, list(obj.aliases), obj.common_name
    else:
        dists = [d for m in members if (d := m.get("distance_ly") or (lookups.get(norm(m["id"])) or {}).get("distance_ly"))]
        ra = lk.get("ra_deg") or statistics.fmean(m["ra"] for m in members)
        dec = lk.get("dec_deg") or statistics.fmean(m["dec"] for m in members)
        dist = lk.get("distance_ly") or (statistics.median(dists) if dists else None)
        types = {m.get("type") for m in members if m.get("type")}
        detail = lk.get("type") or (types.pop() if len(types) == 1 else "Galaxy group" if types == {"Galaxy"} else "")
        constellation = lk.get("constellation") or None
        diam = members[0]["diameter_arcmin"] if len(members) == 1 else None
        size = f"{diam:g}′" if diam else None
        mag = f"{members[0]['magnitude']:.1f}" if len(members) == 1 and members[0]["magnitude"] is not None else None
        cat_id, aliases, common = lk.get("id"), list(lk.get("aliases") or []), lk.get("common_name")
    tid = u["id"] or cat_id or (members[0]["id"] if len(members) == 1 else None)
    name = u["name"] or (common if common and norm(common) != norm(tid or "") else None) or tid
    if len(members) > 1:
        aliases += [m["id"] for m in members]
    l, b = galactic(float(ra), float(dec))
    return {
        "key": f"{parent['key']}~{norm(u['name'] or tid)}",
        "id": tid or name, "name": name, "detail": detail or "", "category": category_of(detail or ""),
        "constellation": constellation, "distance": format_distance(dist) if dist else None,
        "magnitude": mag, "size": size, "aliases": list(dict.fromkeys(a for a in aliases if a)), "mosaic": False,
        "fact": words.fun_fact(cat_id, "en") if cat_id else "",
        "catalog_id": obj.id if obj else None,
        "ra": round(float(ra), 4), "dec": round(float(dec), 4), "l": round(l, 4), "b": round(b, 4),
        "distance_ly": dist, "position_source": "catalog" if obj or lk else "plate solve",
    }


# --- saving decisions from the page ----------------------------------------------------------

def promote(entries: list[dict], log=print) -> list[str]:
    """Make sure every shown target is in data/objects.json (looked up on SIMBAD if need be).

    A group gets the catalog id SIMBAD has for its name (Stephan's Quintet -> HCG 92), if any.
    Returns notes for the page.
    """
    from ..core.catalog import Catalog
    from ..web.universe import add_or_update_object, lookup

    notes = []
    cat = Catalog()
    lookups = load_lookups()
    for e in entries:
        group = bool(e.get("name")) or len(e["members"]) > 1
        want = e.get("id") or (e.get("name") if group else e["members"][0])
        if not want or cat.find(want):
            continue
        if norm(want) in lookups:                   # None: SIMBAD was asked and doesn't know it
            found = lookups[norm(want)]
        else:
            try:
                found = lookup(want)
            except Exception as err:  # noqa: BLE001
                notes.append(f"{want}: online lookup failed ({err}); shown without a catalog entry")
                continue
        if not found:
            if group:
                notes.append(f"SIMBAD doesn't know {want}; its distance is the median of its members'")
            continue
        if group and e.get("name") and norm(found["common_name"]) != norm(e["name"]):
            found = {**found, "aliases": list(dict.fromkeys([e["name"], *found.get("aliases", [])]))}
        if group:
            e["id"] = found["id"]
        if not cat.find(found["id"]):
            add_or_update_object(found)
            notes.append(f"{found['id']} added to data/objects.json ({found.get('source', 'SIMBAD')})")
        cat = Catalog()
    return notes


def lookup_frame(sol: dict, cfg: dict | None = None, log=print) -> None:
    """SIMBAD facts for everything with a size in a freshly solved frame, so hidden ones have distances,
    and the faint galaxies only SIMBAD knows (those come with their facts)."""
    if platesolve.faint_galaxies(sol) is None:
        log("  SIMBAD could not be reached for the faint galaxies; they're asked for next time the frame opens")
    objs = platesolve.frame_objects(sol, _siril(cfg))
    fetch_lookups([o["id"] for o in objs if o["diameter_arcmin"] and not o.get("known") and not o.get("faint")], log=log)


# --- the page's Plate solving section ---------------------------------------------------------

def _data() -> dict:
    from .build import DATA_PATH
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


def _target(data: dict, key: str) -> dict:
    t = next((t for t in data["targets"] if t["key"] == key and not t.get("crop")), None)
    if t is None:
        raise ValueError(f"{key} is not one of your targets (press Rescan?)")
    return t


def page_state(key: str, frame: str | None = None) -> dict:
    from .build import load_config as library_config

    data = _data()
    t = _target(data, key)
    return frame_state(t, own_targets(x for x in data["targets"] if not x.get("crop")), library_config(), frame)


def solve_frame(key: str, path: str, log=print) -> dict:
    """Solve one of a target's processed images; the first one solved becomes its frame."""
    from .build import load_config as library_config

    data = _data()
    t = _target(data, key)
    if path not in {v.get("path") for v in t["versions"]}:
        raise ValueError(f"{Path(path).name} is not one of {t['name']}'s processed images")
    cfg = library_config()
    sol = platesolve.solve(_frame_path(path), t.get("ra"), t.get("dec"), platesolve.find_siril(cfg.get("siril_cli")),
                           log=log, telescope=platesolve.target_telescope(data, key))
    sol["target"] = t.get("catalog_id") or t["id"]
    platesolve.save(sol)
    lookup_frame(sol, cfg, log)
    name, entry = entry_for(load_config(), key, t["id"])
    if not entry.get("frame"):
        save_entry(name or t["id"], {"frame": path})
    return sol


def save_choices(key: str, frame: str, groups: list[dict], states: dict[str, str], log=print) -> list[str]:
    """Store what the page decided, as briefly as config/crops.yaml allows (defaults are left out)."""
    from .build import load_config as library_config

    data = _data()
    t = _target(data, key)
    sol = platesolve.load(_frame_path(frame))
    if sol is None:
        raise ValueError(f"{Path(frame).name} is not plate-solved yet")
    defaults = {norm(o["id"]): default_state(o) for o in platesolve.frame_objects(sol, _siril(library_config()))}
    in_group = {norm(m) for g in groups for m in g.get("members") or []}
    show, hide, ignore = [], [], []
    for g in groups:
        members = [str(m) for m in g.get("members") or []]
        if not members or g.get("state") not in STATES:
            continue
        e = {"name": (g.get("name") or "").strip() or None, "id": g.get("id") or None, "members": members,
             "size_arcmin": g.get("size_arcmin")}
        if len(members) == 1 and not e["name"]:
            states[members[0]] = g["state"]
            in_group.discard(norm(members[0]))
            continue
        {"show": show, "hide": hide, "ignore": ignore}[g["state"]].append(e if g["state"] != "ignore" else members)
    ignore = [m for ms in ignore for m in ms]
    for oid, state in states.items():
        k = norm(oid)
        if k in in_group or k not in defaults or state not in STATES:
            continue
        default = defaults[k]
        if state == "show":
            show.append({"name": None, "id": oid, "members": [oid], "size_arcmin": None})
        elif state != default:
            (hide.append({"name": None, "id": oid, "members": [oid], "size_arcmin": None}) if state == "hide"
             else ignore.append(oid))
    notes = promote(show, log)
    name, _ = entry_for(load_config(), key, t["id"])
    save_entry(name or t["id"], {"frame": frame, "show": show, "hide": hide, "ignore": ignore})
    return notes

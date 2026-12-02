"""Plate solving on the phone, to look at only: what Plate solving shows for a solved image, written once per image
into a small script for the phone's copy (photonlog/web/phone/solver.js draws it). Nothing is asked of Siril, Gaia
or IMCCE here: only what the PC already worked out goes in.

    media/<name>.js     (self.PHOTONLOG_SOLVE ||= {})[file] = {solution, objects, groups, stars, dist, motion, ast}

A script, not JSON, so it also loads when the copy is opened straight from a folder (file://), as data.js does.
An image whose 3-D view was opened on the PC (*Look in 3D*, library/stars3d.py) also takes its scene along, as
media/<name>.scene.json, .atlas.png and .back.jpg, for the same viewer (web/static/stars3d.js) on the phone.
The star distances keep the MAX_STARS brightest (the nearest, the farthest and a cluster's members always): the
numbers under them (found, measured, the histogram) are of every star. Rewritten only when what it comes from
changed, so the live share's refreshes stay cheap.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..core.paths import CACHE_DIR

SOLVE_DIR = CACHE_DIR / "phone" / "solve"
MAX_STARS = 6000          # dots on the photo: enough to see the field, light enough for a phone


def _r(v, n: int):
    return None if v is None else round(float(v), n)


def _sig(v, n: int = 4):
    """A small number to n significant digits (a star's motion in px a year is ~1e-4)."""
    if v is None or v == 0:
        return v
    return float(f"{v:.{n}g}")


def _sources(image: Path, key: str) -> list[Path]:
    from ..library import asteroids, crops, motion, platesolve, stardist

    return [image, platesolve.solution_path(image), stardist.STARDIST_DIR / f"{image.stem}.json", crops.CROPS_PATH,
            motion.MOTION_DIR / f"{image.stem}.json", *asteroids.ASTEROIDS_DIR.glob(f"{key}_*.json"), Path(__file__)]


def scene3d(image: Path, put) -> str | None:
    """The 3-D scene of an image, as the PC made it (none is made here): its files put in the copy under one name
    (`put(copy path, source)`), the prefix stars3d.js adds scene.json, atlas.png and back.jpg to; None without one."""
    import hashlib

    from ..library import stars3d, starlight

    bare = starlight.starless_of(image)
    if bare is None:
        return None
    name = f"{image.stem}_{int(image.stat().st_mtime)}_{int(bare.stat().st_mtime)}_{stars3d.VERSION}"
    folder = stars3d.STARS3D_DIR / name
    if not (folder / "scene.json").exists():
        return None
    prefix = f"media/{hashlib.sha1(name.encode('utf-8')).hexdigest()[:12]}."
    for part in ("scene.json", "atlas.png", "back.jpg"):
        put(prefix + part, folder / part)
    return prefix


def of_version(t: dict, v: dict, own: dict, cfg: dict, add, log=print, put=None) -> dict | None:
    """The phone's plate solving for one processed image: {"src": the script's path in the copy, "starless": the
    starless copy's (for the time machine) or None, "s3d": its 3-D scene's (scene3d) or None, "layers": [...]}, or
    None when it isn't solved. `add(path)` puts a file in the copy and returns its path there; `put(copy path,
    source)` one under a name of its own."""
    from ..library import crops, platesolve, starlight

    if v.get("kind") != "final" or not v.get("solved") or not v.get("path"):
        return None
    image = crops._frame_path(v["path"])
    if platesolve.load(image) is None:
        return None
    out = SOLVE_DIR / f"{image.stem}.js"
    meta = out.with_suffix(".json")              # what the page needs before the script loads: its layers
    newest = max((p.stat().st_mtime for p in _sources(image, t["key"]) if p.exists()), default=0)
    if not (out.exists() and meta.exists() and out.stat().st_mtime >= newest):
        try:
            body = build(t, v, image, own, cfg)
        except Exception as e:  # noqa: BLE001 - one image left out, not the whole copy
            log(f"phone: plate solving of {image.name} left out ({type(e).__name__}: {e})")
            return None
        SOLVE_DIR.mkdir(parents=True, exist_ok=True)
        js = ("(self.PHOTONLOG_SOLVE = self.PHOTONLOG_SOLVE || {})[" + json.dumps(v["file"]) + "] = "
              + json.dumps(body, ensure_ascii=False, separators=(",", ":")) + ";\n")
        tmp = out.with_suffix(".part")
        tmp.write_text(js, encoding="utf-8")
        tmp.replace(out)
        meta.write_text(json.dumps({"layers": layers(body)}), encoding="utf-8")
    bare = None
    try:
        b = starlight.starless_photo(image)
        bare = add(b["path"]) if b else None
    except OSError:
        pass
    s3d = None
    if put:
        try:
            s3d = scene3d(image, put)
        except (OSError, ImportError):         # no 3-D view on this PC (library/stars3d.py): no button on the phone
            pass
    return {"src": add(out), "starless": bare, "s3d": s3d, "layers": json.loads(meta.read_text(encoding="utf-8"))["layers"]}


def layers(body: dict) -> list[str]:
    return [k for k, on in (("objects", body["objects"] or body["stars"]), ("dist", body["dist"]),
                            ("ast", body["ast"]), ("time", body["motion"])) if on]


def build(t: dict, v: dict, image: Path, own: dict, cfg: dict) -> dict:
    from ..library import crops, platesolve, stardist

    st = crops.frame_state(t, own, cfg, v["path"])
    sol = st["solution"]
    groups = [g for g in st["groups"] if g["state"] != "ignore"]
    in_group = {m: g["name"] for g in groups for m in g["members"]}

    def state(o):
        if o.get("own_target"):
            return "parent" if o.get("state") == "parent" else "own"
        g = next((g for g in groups if o["id"] in g["members"]), None)
        return g["state"] if g else o.get("state")

    objects = []
    for o in st["objects"]:
        s = state(o)
        if o.get("group_self") or s == "ignore" or s is None:
            continue
        objects.append({"id": o["id"], "name": o.get("common_name") if o.get("common_name") != o["id"] else None,
                        "type": o.get("type"), "ly": o.get("distance_ly"), "size": o.get("diameter_arcmin"),
                        "mag": o.get("magnitude"), "x": _r(o["x"], 1), "y": _r(o["y"], 1), "r": _r(o.get("r") or 0, 1),
                        "state": s, "group": in_group.get(o["id"]), "faint": bool(o.get("faint"))})
    order = {"parent": 0, "show": 1, "own": 2, "hide": 3}
    objects.sort(key=lambda o: (order.get(o["state"], 4), o["faint"]))
    stars = [{"name": s["name"], "kind": s.get("kind"), "mag": s.get("mag"), "sp": s.get("sp"),
              "ly": s.get("distance_ly"), "x": _r(s["x"], 1), "y": _r(s["y"], 1)} for s in st["named_stars"]]
    full = platesolve.load(image)
    d = stardist.known(image)
    dist, mot = (_dist(image, full, d) if d and d["stars"] else (None, None))
    return {"target": t["name"], "file": v["file"], "date": v.get("date"),
            "solution": {k: sol[k] for k in ("width", "height", "scale_arcsec", "fov_arcmin", "north_deg", "solved",
                                             "solver")},
            "objects": objects, "groups": [{"name": g["name"], "members": g["members"], "state": g["state"]}
                                           for g in groups],
            "stars": stars, "star_icon": st.get("star_icon"), "dist": dist, "motion": mot, "ast": _ast(v["path"])}


def _dist(image: Path, sol: dict, d: dict) -> tuple[dict, dict | None]:
    """The star distances, the brightest MAX_STARS of them, as columns; and the time machine's motions for the same."""
    from ..library import motion, stardist

    full = d["stars"]
    summ = stardist.summary(d)
    try:
        mot = motion.of_image(image, sol, d)
    except Exception:  # noqa: BLE001 - SIMBAD out of reach the first time: no time machine on the phone yet
        mot = None
    keep = set(sorted(range(len(full)), key=lambda i: full[i][3])[:MAX_STARS])
    keep |= {0, summ["farthest_i"]}
    if mot:
        keep |= set((mot["cluster"] or {}).get("members") or [])
        if mot["fastest"]:
            keep.add(mot["fastest"]["i"])
    idx = sorted(keep)                            # nearest first, as the full list
    new = {old: n for n, old in enumerate(idx)}
    hr = {p[0]: p for p in stardist.hr_points(full)}
    cols = {"x": [], "y": [], "ly": [], "g": [], "c": [], "m": [], "pm": []}
    for i in idx:
        s = full[i]
        cols["x"].append(_r(s[0], 1))
        cols["y"].append(_r(s[1], 1))
        cols["ly"].append(s[2])
        cols["g"].append(_r(s[3], 2))
        p = hr.get(i)
        cols["c"].append(p[1] if p else None)
        cols["m"].append(p[2] if p else None)
        cols["pm"].append([_r(s[7], 2), _r(s[8], 2)] if len(s) > 8 and s[7] is not None and s[8] is not None else None)
    dist = {**cols, **{k: summ.get(k) for k in ("found", "measured", "nearest", "median", "farthest", "histogram",
                                                  "depth", "eye_times")},
            "farthest_i": new[summ["farthest_i"]], "credit": d.get("credit"), "kept": len(idx)}
    if not mot or not mot.get("measured"):
        return dist, None
    cl = mot["cluster"]
    m = {"px": [[_sig(a), _sig(b)] if (p := mot["px"][i]) and (a := p[0]) is not None and (b := p[1]) is not None
                else None for i in idx],
         "span": mot["span"], "measured": mot["measured"],
         "fastest": {**mot["fastest"], "i": new[mot["fastest"]["i"]]} if mot["fastest"] else None,
         "cluster": {"name": cl["name"], "label": cl.get("label"), "ly": cl.get("ly"), "pm": cl["pm"], "r": cl["r"],
                     "px": cl["px"], "members": [new[i] for i in cl["members"]]} if cl else None}
    return dist, m


def _ast(frame: str) -> dict | None:
    """The asteroids looked for in the image's subs, as Plate solving lists them; None before any night was looked at."""
    from ..library import asteroids

    try:
        a = asteroids.of_image(frame)
    except (asteroids.AsteroidError, OSError, ValueError):
        return None
    done = [n for n in a["nights"] if n["done"]]
    if not done:
        return None
    keys = ("name", "number", "kind", "mag", "mag_measured", "seen", "snr", "diameter_km", "diameter_estimated",
            "family", "dg_au", "dh_au", "rate_arcsec_h", "night", "start", "end", "track")
    return {"nights": [n["night"] for n in done], "known": sum(n["known"] or 0 for n in done), "limit": a["limit"],
            "credit": a["credit"], "objects": [{k: o.get(k) for k in keys} for o in a["objects"]],
            "left": len(a["nights"]) - len(done)}


def _check() -> None:
    """Every solved image's script built once, sizes printed (for a look from the venv, not used by the page)."""
    import time

    from ..library import crops
    from ..library.build import load_config

    data = crops._data()
    own = crops.own_targets(x for x in data["targets"] if not x.get("crop"))
    cfg = load_config()
    for t in data["targets"]:
        for v in t["versions"]:
            t0 = time.time()
            r = of_version(t, v, own, cfg, lambda p: str(p), print)
            if r:
                print(f"{v['file']}: {Path(r['src']).stat().st_size / 1e3:.0f} kB · {r['layers']} · "
                      f"{'starless' if r['starless'] else 'no starless'} · {time.time() - t0:.1f} s")


if __name__ == "__main__":
    _check()

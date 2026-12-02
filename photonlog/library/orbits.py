"""The asteroids your subs caught, with their orbits, for the Solar System view (web/static/solar.html).

Every body looked for in a night's subs (library/asteroids.py, cache/asteroids/) is gathered by name, with
the nights it crossed one of your fields, how clearly the subs showed it, and its way across that photo.
Its orbit (osculating elements, J2000 ecliptic) comes from NASA/JPL's Small-Body Database, asked once per
body and kept in cache/orbits/<number>.json. The main belt behind them is the real one too: every asteroid
inside Jupiter's distance brighter than H = 14 (about 25,000), asked once of JPL's SBDB Query API and kept
in cache/orbits/belt.json. The page works out where each one is on any date (Kepler's equation); the planets
come from JPL's approximate elements (Standish), written into the page.

Credit when it is shown: orbits NASA/JPL Small-Body Database; asteroids found with IMCCE SkyBoT.

    python -m photonlog.library.orbits          fetch what is missing and print the bodies
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

from ..core.paths import CACHE_DIR
from . import asteroids

ORBITS_DIR = CACHE_DIR / "orbits"
BELT_PATH = ORBITS_DIR / "belt.json"
SBDB = "https://ssd-api.jpl.nasa.gov/sbdb.api?{}"
SBDB_QUERY = "https://ssd-api.jpl.nasa.gov/sbdb_query.api?{}"
BELT_H, BELT_A = 14.0, 6.0          # brighter than H 14, closer than 6 AU: main belt, Hildas, Trojans, a few NEAs
CREDIT = "Orbits: NASA/JPL Small-Body Database · asteroids found with IMCCE SkyBoT · planets: JPL approximate elements"
SEEN_RANK = {"yes": 0, "faint": 1, "no": 2, None: 3}
ELEMENTS = ("a", "e", "i", "om", "w", "ma")


def _key(number, name: str) -> str:
    return str(number) if number else name.replace(" ", "_")


def elements(number, name: str, refresh: bool = False) -> dict:
    """The body's orbit and a few physical facts from JPL's SBDB, kept in cache/orbits/; {} when it can't be had."""
    key = _key(number, name)
    path = ORBITS_DIR / f"{key}.json"
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    q = urllib.parse.urlencode({"sstr": str(number) if number else name, "full-prec": 1, "phys-par": 1})
    try:
        j = asteroids._get(SBDB.format(q), timeout=60)
    except (OSError, ValueError):
        return {}
    orb = (j or {}).get("orbit") or {}
    el = {e["name"]: e["value"] for e in orb.get("elements") or []}
    if not all(el.get(k) for k in ELEMENTS) or not orb.get("epoch"):
        return {}
    phys = {p["name"]: p["value"] for p in j.get("phys_par") or []}
    num = lambda v: float(v) if v not in (None, "") else None      # noqa: E731
    out = {
        "fullname": (j.get("object") or {}).get("fullname"),
        "orbit_class": ((j.get("object") or {}).get("orbit_class") or {}).get("name"),
        "elements": {k: float(el[k]) for k in ELEMENTS} | {"epoch": float(orb["epoch"])},
        "period_d": num(el.get("per")), "q": num(el.get("q")), "ad": num(el.get("ad")),
        "first_obs": orb.get("first_obs"), "n_obs": orb.get("n_obs_used"),
        "rot_h": num(phys.get("rot_per")), "spec": phys.get("spec_B") or phys.get("spec_T"),
        "diameter_km": num(phys.get("diameter")), "albedo": num(phys.get("albedo")), "H": num(phys.get("H")),
        "asked": datetime.now().isoformat(timespec="seconds"),
    }
    ORBITS_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def belt(refresh: bool = False) -> dict:
    """{fields, rows, names}: the bright asteroids inside Jupiter's distance, one row of elements each."""
    if BELT_PATH.exists() and not refresh:
        return json.loads(BELT_PATH.read_text(encoding="utf-8"))
    q = urllib.parse.urlencode({"fields": "full_name,a,e,i,om,w,ma,epoch,H", "sb-kind": "a",
                                "sb-cdata": json.dumps({"AND": [f"H|LT|{BELT_H}", f"a|LT|{BELT_A}"]})})
    try:
        j = asteroids._get(SBDB_QUERY.format(q), timeout=180)
    except (OSError, ValueError) as e:
        raise asteroids.AsteroidError(f"Couldn't ask NASA/JPL for the main belt ({e}).") from e
    rows, names = [], {}
    for r in j.get("data") or []:
        try:
            a, e, i, om, w, ma, epoch, h = (float(x) for x in r[1:])
        except (TypeError, ValueError):
            continue
        if a <= 0 or e >= 1:    # "a < 6" lets the hyperbolic ones (negative a) through
            continue
        if h < 6.5:             # Ceres, Vesta, Pallas, Hygiea…: labelled on the page
            names[len(rows)] = r[0].strip()
        rows.append([round(a, 5), round(e, 5), round(i, 4), round(om, 4), round(w, 4), round(ma, 4), epoch, h])
    out = {"fields": ["a", "e", "i", "om", "w", "ma", "epoch", "H"], "rows": rows, "names": names,
           "limit": {"H": BELT_H, "a": BELT_A}, "asked": datetime.now().isoformat(timespec="seconds")}
    ORBITS_DIR.mkdir(parents=True, exist_ok=True)
    BELT_PATH.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    return out


def _photo(data: dict, t: dict, kept: dict, o: dict) -> dict | None:
    """The image the body was looked for with: its picture and the body's way across it (0–1 of its width and
    height), for the panel's crop."""
    stem = kept.get("image")
    v = next((v for v in t.get("versions") or [] if v.get("file") and Path(v["file"]).stem == stem), None)
    if not v or not v.get("large"):
        return None
    try:
        sol, _ = asteroids.solve_for(t["key"], stem)
    except asteroids.AsteroidError:
        return None
    d = asteroids.drawn(o, kept, sol)
    w, h = sol["width"], sol["height"]
    return {"src": v["large"], "aspect": w / h, "file": v["file"],
            "track": [[round(x / w, 5), round(y / h, 5)] for x, y in d["track"]]}


def _videos(targets: dict) -> dict[tuple[str, str, str], list[dict]]:
    """The asteroid videos made (video/asteroid.py), by (target, night, body name): an image's shows the clearest
    body of its subs (asteroids.best_of_image), so it is that body's, on that night. Finished ones only, one per shape
    and language: the 1080 one when a 1440 one is there too, as the phone takes them (web/phone.py). Each has the
    page's "src" and its "file" under output/cards/, for the phone's copy."""
    from ..cards import post
    from ..video import make

    found: dict[tuple[str, str, str], dict[tuple[str, str], dict]] = {}
    for t in targets.values():
        for v in t.get("versions") or []:
            if not v.get("path"):
                continue
            stem = post.stem_of(t, v)
            made = [x for x in make.rendered(stem) if x["kind"] == "asteroid" and not x["draft"]]
            if not made:
                continue
            try:
                best = asteroids.best_of_image(v["path"])
            except asteroids.AsteroidError:
                continue
            if not best:
                continue
            o, kept = best
            mine = found.setdefault((kept["target"], kept["night"], o["name"]), {})
            for x in sorted(made, key=lambda x: (x["res"], -x["made"])):
                mine.setdefault((x["fmt"], x["lang"]), {"fmt": x["fmt"], "lang": x["lang"], "src": x["url"],
                                                        "file": f"{stem}/{x['name']}"})
    return {k: list(v.values()) for k, v in found.items()}


def bodies(fetch: bool = True) -> list[dict]:
    """Every body looked for in your subs, by name: what it is, its orbit, and each night it crossed a field (with
    the asteroid video made of it that night, if one was)."""
    from .crops import _data

    data = _data()
    targets = {t["key"]: t for t in data["targets"] if not t.get("crop")}
    videos = _videos(targets)
    out: dict[str, dict] = {}
    for p in sorted(asteroids.ASTEROIDS_DIR.glob("*.json")):
        kept = json.loads(p.read_text(encoding="utf-8"))
        if kept.get("v") != asteroids.VERSION or "checked" not in kept:
            continue
        t = targets.get(kept["target"])
        for o in kept.get("objects") or []:
            key = _key(o.get("number"), o["name"])
            b = out.setdefault(key, {
                "key": key, "name": o["name"], "number": o.get("number"), "class": o.get("class"),
                "kind": asteroids.kind_of(o.get("class")), "family": o.get("family"),
                "diameter_km": o.get("diameter_km"), "diameter_estimated": o.get("diameter_estimated"),
                "albedo": o.get("albedo"), "H": o.get("H"), "caught": []})
            c = o.get("confirm") or {}
            jd, ra, dec, dg = o["track"][len(o["track"]) // 2]
            b["caught"].append({
                "target": kept["target"], "target_name": (t or {}).get("name") or kept["target"],
                "target_id": (t or {}).get("id"), "distance_ly": (t or {}).get("distance_ly"),
                "night": kept["night"], "jd": jd, "ra": ra, "dec": dec, "dg_au": dg, "dh_au": o.get("dh_au"),
                "seen": o.get("seen"), "snr": c.get("snr"), "mag": o.get("mag"), "mag_measured": c.get("mag_measured"),
                "subs": o.get("subs_used"), "cone": kept.get("cone"),
                "photo": _photo(data, t, kept, o) if t else None,
                "videos": videos.get((kept["target"], kept["night"], o["name"]), [])})
    for b in out.values():
        b["caught"].sort(key=lambda c: (SEEN_RANK.get(c["seen"], 3), c["night"]))
        b["seen"] = b["caught"][0]["seen"]
        orbit = elements(b["number"], b["name"]) if fetch else {}
        b["orbit"] = orbit.get("elements")
        for k in ("fullname", "orbit_class", "period_d", "q", "ad", "first_obs", "rot_h", "spec"):
            b[k] = orbit.get(k)
        for k in ("diameter_km", "albedo", "H"):        # JPL's where IMCCE had none
            if b.get(k) is None and orbit.get(k) is not None:
                b[k] = orbit[k]
                if k == "diameter_km":
                    b["diameter_estimated"] = False
    return sorted(out.values(), key=lambda b: (SEEN_RANK.get(b["seen"], 3), b["caught"][0]["night"]))


# the Sun, the Moon and the planets as a target can be named (its key, id or name, any case)
OWN_BODIES = {"sun": "sun", "solar": "sun", "moon": "moon", "lunar": "moon", "luna": "moon",
              **{p: p for p in ("mercury", "venus", "mars", "jupiter", "saturn", "uranus", "neptune")}}
KIND_RANK = {"final": 0, "crop": 1, "photo": 2, "stack": 3}
_STAMP = re.compile(r"(20\d\d)-?(\d\d)-?(\d\d)-(\d\d)(\d\d)(\d\d)")


def _taken(v: dict, sessions: list[dict]) -> datetime:
    """When a picture was taken, in UTC: the time in its file name (the Seestar's, local), else its night's first
    sub, else that evening at 10 pm; local times are this PC's."""
    m = _STAMP.search(v["file"])
    if m:
        t = datetime(*map(int, m.groups()))
    else:
        start = next((s["start"] for s in sessions if s["date"] == v["date"] and s.get("start")), None)
        t = datetime.fromisoformat(start) if start else datetime.fromisoformat(f"{v['date']}T22:00")
    return t.astimezone(timezone.utc)


def own_bodies() -> list[dict]:
    """Your pictures of the Sun, the Moon and the planets, for the Solar System view: per body, each picture with the
    night it belongs to and the moment it was taken (the page works out where everything was then)."""
    from .crops import _data

    data = _data()
    out: dict[str, dict] = {}
    for t in data["targets"]:
        if t.get("crop"):
            continue
        body = next((OWN_BODIES[w] for w in (str(t.get(k) or "").strip().lower() for k in ("key", "id", "name"))
                     if w in OWN_BODIES), None)
        if not body:
            continue
        sessions = [s for s in data.get("sessions") or [] if s["target"] == t["key"]]
        hero = (t.get("hero") or {}).get("file")
        o = out.setdefault(body, {"key": body, "body": body, "target": t["key"], "name": t.get("name") or body.title(),
                                  "shots": []})
        for v in t.get("versions") or []:
            if not v.get("large"):
                continue
            at = _taken(v, sessions)
            o["shots"].append({"night": v["date"], "jd": round(at.timestamp() / 86400.0 + 2440587.5, 5),
                               "taken": at.isoformat(timespec="minutes"), "src": v["large"], "file": v["file"],
                               "kind": v["kind"], "detail": v.get("detail") or "", "hero": v["file"] == hero})
    for o in out.values():
        # one picture a night: the ★ one, else the most worked on, else the latest
        best: dict[str, dict] = {}
        for s in sorted(o["shots"], key=lambda s: (not s["hero"], KIND_RANK.get(s["kind"], 4), -s["jd"])):
            best.setdefault(s["night"], s)
        o["shots"] = sorted(best.values(), key=lambda s: s["jd"])
    order = list(dict.fromkeys(OWN_BODIES.values()))
    return sorted((o for o in out.values() if o["shots"]), key=lambda o: order.index(o["body"]))


def page() -> dict:
    """For the Solar System view."""
    bs = bodies()
    missing = [b["name"] for b in bs if not b["orbit"]]
    return {"bodies": bs, "own": own_bodies(), "credit": CREDIT,
            "note": f"No orbit yet for {', '.join(missing)}: NASA/JPL couldn't be reached." if missing else ""}


if __name__ == "__main__":
    for b in bodies():
        print(f"{b['name']:<14} {b['seen'] or '-':<6} {len(b['caught'])} night(s)  orbit: {'yes' if b['orbit'] else 'NO'}")
    print(f"belt: {len(belt()['rows'])} asteroids")

"""A small local web server: the pages, their data, the image cache, a rescan endpoint, plate solving
(solve an image, what is in a frame, crop choices), the Instagram cards of an image (what the scan knows
about it, rendering them in the background), its tour video (rendered in the background, its progress asked for), the
known asteroids in its subs (looked for in the background), the variable stars in them (measured in the background),
their orbits for the Solar System view, and the Universe view's API (wishlist, online lookup, catalog additions, export).

Only binds to 127.0.0.1. Nothing here is meant to be exposed to a network: the phone viewer shared on the network is a
look-only server of its own (web/share.py).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import threading
import traceback
from datetime import date, datetime
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import yaml

from ..library import crops, media, survey
from . import guard, setup, universe
from ..core import safewrite
from ..core.paths import OUTPUT_DIR
from ..library.build import CACHE_DIR, DATA_PATH, ROOT, build

WEB_DIR = Path(__file__).resolve().parent / "static"
ROUTES = {                      # URL prefix -> folder on disk
    "/media/": CACHE_DIR / "media",
    "/fonts/": ROOT / "assets" / "fonts",
    "/exports/": universe.EXPORT_DIR,
    "/cards-out/": OUTPUT_DIR / "cards",
    "/survey/": survey.SURVEY_DIR,
    "/stills/": CACHE_DIR / "stills",          # the Video tab's look at a slow zoom's last frame
    "/starcolour/": CACHE_DIR / "starcolour",  # Plate solving's photo with only one colour's stars
    "/stars3d/": CACHE_DIR / "stars3d",        # Plate solving's 3-D view: the stars' atlas, the photo behind them
    "/": WEB_DIR,
}

_build_lock = threading.Lock()
_export_lock = threading.Lock()


def _stackset(target: str | None, nights: list[str], remove: str | None = None) -> dict:
    """Make a stacking set of those nights, or remove one (its links only)."""
    from datetime import date

    from ..library.build import _resolve, load_config
    from ..library.scan import scan_raw
    from ..library.stackset import make_set, remove_set

    cfg = load_config()
    raw = scan_raw(_resolve(cfg["raw_dir"]))
    lines: list[str] = []
    if remove:
        out = remove_set(remove, _resolve(cfg["stacking_dir"]), raw, int(cfg["night_cutoff_hour"]), log=lines.append)
    else:
        out = make_set(raw, str(target), [date.fromisoformat(n) for n in nights], int(cfg["night_cutoff_hour"]),
                       _resolve(cfg["stacking_dir"]), log=lines.append)
    return {**out, "log": lines}


def _set_hero(key: str, file: str | None) -> dict:
    """Keep the ★ pick in config/heroes.yaml and put it in data.json too, so it shows without a rescan."""
    from ..library import heroes

    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    t = next((t for t in data["targets"] if t["key"] == key and not t.get("crop")), None)
    if t is None:
        raise ValueError(f"No target {key!r}.")
    if file and not any(v.get("file") == file and v.get("card") for v in t["versions"]):
        raise ValueError(f"{file} is not one of {t['name']}'s pictures.")
    heroes.save(t["name"], file)
    t["hero"] = heroes.hero_json(t["versions"], file)
    tmp = DATA_PATH.with_suffix(".part")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(DATA_PATH)
    return {"ok": True, "hero": t["hero"]}


def _rotate(key: str, file: str, quarters: int) -> dict:
    """Turn one of a target's processed pictures for good (library/rotate.py), then scan so every copy follows."""
    from ..library import rotate
    from ..library.crops import _frame_path

    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    t = next((t for t in data["targets"] if t["key"] == key and not t.get("crop")), None)
    v = next((v for v in (t or {}).get("versions", []) if v.get("file") == file and v.get("kind") == "final"), None)
    if v is None:
        raise ValueError(f"{file} is not a processed picture of {key} (press Rescan?)")
    out = rotate.turn(_frame_path(v["path"]), int(quarters))
    build(log=print)
    return out


def _look_up_weather(key: str) -> dict:
    """Ask Open-Meteo for the hours of a target's nights not looked up yet (core/weather.py), per site, and put each
    session's weather in data.json, so it shows without a rescan."""
    from ..core import weather
    from ..library import build as lib

    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    if not any(t["key"] == key for t in data["targets"]):
        raise ValueError(f"No target {key!r}.")
    rows = [s for s in data["sessions"] if s["target"] == key]
    loc = (yaml.safe_load(safewrite.read_text(lib.LOCATIONS_PATH)) or {}) if lib.LOCATIONS_PATH.exists() else {}
    sites, tz = loc.get("sites") or {}, loc.get("timezone") or "UTC"     # positions: data.json leaves them out
    wanted: dict[str, tuple[float, float, set]] = {}
    for s in rows:
        pos = lib.session_position(s, sites)
        if pos is None:
            continue
        start = datetime.fromisoformat(s["start"]).replace(tzinfo=None) if s.get("start") else None
        end = datetime.fromisoformat(s["end"]).replace(tzinfo=None) if s.get("end") else None
        w = wanted.setdefault(weather.spot(*pos), (pos[0], pos[1], set()))
        w[2].update(weather.days_for(start, end, date.fromisoformat(s["date"])))
    if not wanted:
        return {"ok": False, "error": "None of these nights has a site or a GPS position to look the weather up for."}
    missing = 0
    try:
        for lat, lon, days in wanted.values():
            missing += weather.fetch(lat, lon, days, tz)[1]
    except (OSError, ValueError) as e:
        return {"ok": False, "error": f"Couldn't get the weather from {weather.SOURCE} ({e})."}
    lib.add_weather(rows, sites, weather.load())
    tmp = DATA_PATH.with_suffix(".part")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(DATA_PATH)
    return {"ok": True, "weather": {s["id"]: s.get("weather") for s in rows}, "missing": missing}


def _set_note(key: str, kind: str, item: str, note: str, rating) -> dict:
    """Keep a note and rating in config/notes.yaml and put them in data.json too, so they show without a rescan."""
    from ..library import notes

    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    t = next((t for t in data["targets"] if t["key"] == key and not t.get("crop")), None)
    if t is None:
        raise ValueError(f"No target {key!r}.")
    if kind == "nights":
        rows = [s for s in data["sessions"] if s["target"] == key and s["date"] == item]
    elif kind == "images":
        rows = [v for v in t["versions"] if v.get("file") == item]
    else:
        raise ValueError("kind is nights or images.")
    if not rows:
        raise ValueError(f"{item} is not one of {t['name']}'s {'nights' if kind == 'nights' else 'pictures'}.")
    try:
        rating = int(rating or 0)
    except (TypeError, ValueError):
        raise ValueError("rating is a whole number from 0 to 5.") from None
    entry = notes.save(t, kind, item, str(note or ""), rating)
    for r in rows:
        r.pop("note", None)
        r.pop("rating", None)
        r.update(entry or {})
    tmp = DATA_PATH.with_suffix(".part")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(DATA_PATH)
    return {"ok": True, "note": (entry or {}).get("note", ""), "rating": (entry or {}).get("rating", 0)}


def _set_goal(key: str, hours) -> dict:
    """Keep a target's hours goal in config/goals.yaml and put it in data.json too, so it shows without a rescan."""
    from ..library import goals

    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    t = next((t for t in data["targets"] if t["key"] == key and not t.get("crop")), None)
    if t is None:
        raise ValueError(f"No target {key!r}.")
    t["goal_hours"] = goals.save(t, hours)
    tmp = DATA_PATH.with_suffix(".part")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(DATA_PATH)
    return {"ok": True, "goal_hours": t["goal_hours"]}


def _set_sky(bortle) -> dict:
    """Settings' "Your sky": keep the Bortle number in library.yaml and work every target's typical hours out again in
    data.json, so the goal windows show it without a rescan."""
    from ..library import goals
    from ..library.build import load_config

    b = setup.save_sky(bortle)
    cfg = load_config()
    if DATA_PATH.exists():
        data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
        for t in data["targets"]:
            if "goal_basis" in t:
                t["goal_suggested"] = goals.suggest_for(t, cfg)
        tmp = DATA_PATH.with_suffix(".part")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(DATA_PATH)
    return {"ok": True, "sky_bortle": b}


def _open_folder(folder: Path) -> dict:
    """Show the cards' folder in Explorer or the Finder (the page runs on this machine)."""
    from ..cards.post import POST_DIR, PostError
    from ..core.platform import open_folder
    folder = folder.resolve()
    if folder != POST_DIR.resolve() and POST_DIR.resolve() not in folder.parents:
        raise PostError("Not a cards folder.")
    if not folder.is_dir():
        raise PostError("No cards rendered yet.")
    open_folder(folder)
    return {"ok": True}


class Handler(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map,
                      ".js": "text/javascript", ".json": "application/json", ".ttf": "font/ttf",
                      ".mp4": "video/mp4"}

    def send_head(self):
        """Byte ranges for videos, so the page's player can seek in a tour video."""
        rng = self.headers.get("Range")
        path = self.translate_path(self.path)
        if not rng or not path.endswith(".mp4") or not os.path.isfile(path):
            return super().send_head()
        size = os.path.getsize(path)
        # one range, digits only (as web/share.py reads it); a suffix longer than the file is the whole file, never a
        # position before its start
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", rng.strip().split(",")[0].strip())
        if not m or not (m[1] or m[2]):
            return super().send_head()
        if m[1]:
            start, end = int(m[1]), min(int(m[2]) if m[2] else size - 1, size - 1)
        else:
            start, end = max(0, size - int(m[2])), size - 1
        if start >= size or start > end:
            self.send_error(416)
            return None
        f = open(path, "rb")  # noqa: SIM115 - closed by the base class after copyfile
        f.seek(start)
        self.send_response(206)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        self._range_left = end - start + 1
        return f

    def copyfile(self, source, outputfile):
        left = getattr(self, "_range_left", None)
        if left is None:
            return super().copyfile(source, outputfile)
        self._range_left = None
        while left > 0:
            chunk = source.read(min(256 * 1024, left))
            if not chunk:
                break
            outputfile.write(chunk)
            left -= len(chunk)

    def translate_path(self, path: str) -> str:
        path = unquote(urlsplit(path).path)
        if path == "/data.json":
            return str(DATA_PATH)
        if path == "/workflow.html" and (WEB_DIR / "workflow.local.html").is_file():   # your own guide (git ignores it)
            return str(WEB_DIR / "workflow.local.html")
        if path.startswith("/media/") and path.endswith("_full.jpg"):    # every pixel, for zooming in
            found = media.full_file(ROUTES["/media/"], path[len("/media/"):])
            return str(found) if found else str(WEB_DIR / "__not_found__")
        for prefix, folder in ROUTES.items():
            if path.startswith(prefix):
                target = (folder / path[len(prefix):]).resolve()
                if target == folder.resolve() or folder.resolve() in target.parents:
                    return str(target)
                break
        return str(WEB_DIR / "__not_found__")

    def _foreign(self) -> bool:
        """Refuse (and say so) a request not addressed to this page, or started by another web site (web/guard.py)."""
        try:
            guard.check_loopback(self.headers, self.server.server_address[1])
        except guard.Refused as e:
            self._json(e.status, {"ok": False, "error": str(e)})
            return True
        return False

    def do_HEAD(self) -> None:
        if not self._foreign():
            super().do_HEAD()

    def do_GET(self) -> None:
        if self._foreign():
            return
        url = urlsplit(self.path)
        if url.path == "/favicon.ico":     # the page ships its icon inline
            self.send_response(204)
            self.end_headers()
            return
        if url.path == "/api/universe":
            self._api(lambda: {"ok": True, **universe.payload()})
            return
        if url.path == "/api/setup":
            self._api(setup.state)
            return
        if url.path == "/api/setup/bortle":
            q = parse_qs(url.query)
            self._api(lambda: setup.bortle((q.get("lat") or [""])[0], (q.get("lon") or [""])[0]))
            return
        if url.path == "/api/setup/place":
            self._api(lambda: setup.find_place((parse_qs(url.query).get("q") or [""])[0]))
            return
        if url.path == "/api/setup/check":
            self._api(lambda: setup.check((parse_qs(url.query).get("path") or [""])[0]))
            return
        if url.path == "/api/lookup":
            q = (parse_qs(url.query).get("q") or [""])[0].strip()
            self._api(lambda: {"ok": True, "object": universe.lookup(q) if q else None})
            return
        if url.path == "/api/post":
            q = parse_qs(url.query)
            self._post(lambda post: {"ok": True, **post.page_state((q.get("target") or [""])[0],
                                                                    (q.get("file") or [""])[0])})
            return
        if url.path == "/api/redo":
            from ..cards import redo
            q = parse_qs(url.query)
            key, file, source = ((q.get(k) or [""])[0] for k in ("target", "file", "from"))
            self._post(lambda post: {"ok": True, "sources": (s := redo.sources(key, file)), "own": redo.own(key, file),
                                     "plan": redo.plan(key, file, source or s[0]["file"])
                                     if s and (q.get("plan") or ["1"])[0] != "0" else None})
            return
        if url.path == "/api/post/status":
            self._post(lambda post: {"ok": True, "job": _cards_job().status()})
            return
        if url.path == "/api/video":
            q = parse_qs(url.query)
            self._video(lambda make, job: {"ok": True, **make.page_state((q.get("target") or [""])[0],
                                                                          (q.get("file") or [""])[0]),
                                           "job": job.status()})
            return
        if url.path == "/api/video/still":
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            self._video(lambda make, job: {"ok": True, **make.still(q.get("target", ""), q.get("file", ""),
                                                                    q.get("format", "reel"), q.get("opening", "zoomin"),
                                                                    float(q.get("end") or 0))})
            return
        if url.path == "/api/video/status":
            self._video(lambda make, job: {"ok": True, "job": job.status()})
            return
        if url.path == "/api/survey":
            q = parse_qs(url.query)
            self._api(lambda: {"ok": True, **survey.for_version((q.get("target") or [""])[0], (q.get("file") or [""])[0])})
            return
        if url.path == "/api/survey/legacy":
            q = parse_qs(url.query)
            self._api(lambda: {"ok": True, **survey.legacy_for_version((q.get("target") or [""])[0],
                                                                         (q.get("file") or [""])[0])})
            return
        if url.path == "/api/survey/deep":
            q = parse_qs(url.query)
            self._api(lambda: {"ok": True, **survey.deep_for_version((q.get("target") or [""])[0],
                                                                      (q.get("file") or [""])[0])})
            return
        if url.path == "/api/solveall":
            from ..library import solveall
            self._api(lambda: {"ok": True, "job": solveall.status(), "pending": len(solveall.pending())})
            return
        if url.path == "/api/vcompare":
            from ..library import vcompare
            q = parse_qs(url.query)
            self._api(lambda: {"ok": True, **vcompare.aligned((q.get("target") or [""])[0], (q.get("file") or [""])[0],
                                                              (q.get("other") or [""])[0])})
            return
        if url.path == "/api/stardist":
            q = parse_qs(url.query)
            self._stardist((q.get("frame") or [""])[0], bool(q.get("kept")))
            return
        if url.path == "/api/snr":
            q = parse_qs(url.query)
            self._snr((q.get("target") or [""])[0])
            return
        if url.path == "/api/motion":
            q = parse_qs(url.query)
            self._motion((q.get("frame") or [""])[0])
            return
        if url.path == "/api/asteroids":
            q = parse_qs(url.query)
            self._asteroids(lambda a: a.of_image((q.get("frame") or [""])[0]))
            return
        if url.path == "/api/lightcurves":
            q = parse_qs(url.query)
            self._lightcurves(lambda lc: lc.of_image((q.get("frame") or [""])[0]))
            return
        if url.path == "/api/share":
            from . import share
            self._api(lambda: {"ok": True, **share.status()})
            return
        if url.path in ("/api/solar", "/api/solar/belt"):
            from ..library import orbits
            self._asteroids(lambda a: orbits.page() if url.path == "/api/solar" else orbits.belt())
            return
        if url.path == "/api/stars3d":
            q = parse_qs(url.query)
            self._stars3d((q.get("frame") or [""])[0])
            return
        if url.path == "/api/starcolour":
            q = parse_qs(url.query)
            self._starcolour((q.get("frame") or [""])[0], (q.get("band") or [""])[0])
            return
        if url.path == "/api/starsonly":
            from ..library import starlight
            q = parse_qs(url.query)
            self._api(lambda: {"ok": True, "url": "starcolour/" + starlight.starsonly_photo(
                crops._frame_path((q.get("frame") or [""])[0]))["name"]})
            return
        if url.path == "/api/frames":
            q = parse_qs(url.query)
            self._api(lambda: {"ok": True, **crops.page_state((q.get("target") or [""])[0],
                                                               (q.get("frame") or [None])[0])})
            return
        super().do_GET()

    def list_directory(self, path):  # no folder listings
        self.send_error(404)
        return None

    def send_response(self, code, message=None) -> None:
        self._status = code
        super().send_response(code, message)

    def end_headers(self) -> None:
        ok = getattr(self, "_status", 0) == 200
        if ok and self.path.startswith("/media/"):          # file names carry a content hash
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        elif ok and self.path.startswith("/fonts/"):
            self.send_header("Cache-Control", "public, max-age=86400")
        else:
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_POST(self) -> None:
        if self._foreign():
            return
        path = urlsplit(self.path).path
        if path in ("/api/wishlist", "/api/catalog", "/api/export", "/api/solve", "/api/crops", "/api/stackset",
                    "/api/post", "/api/redo", "/api/solveall", "/api/post/open", "/api/post/preview", "/api/video", "/api/video/cancel", "/api/video/plan", "/api/video/favourite", "/api/video/delete", "/api/hero", "/api/rotate",
                    "/api/share", "/api/asteroids", "/api/lightcurves", "/api/setup", "/api/setup/pick", "/api/weather", "/api/notes", "/api/snr", "/api/goal", "/api/sky"):
            try:
                body = guard.read_json(self, MAX_BODY)
            except guard.Refused as e:
                self._json(e.status, {"ok": False, "error": str(e)})
                self.close_connection = True       # what is left of a refused body is not read
                return
            if path == "/api/snr":
                self._snr(str(body.get("target") or ""), start=True)
            elif path == "/api/setup":
                self._setup_save(body)
            elif path == "/api/setup/pick":
                self._api(lambda: setup.pick_folder(str(body.get("title") or "Pick a folder"), str(body.get("start") or "")))
            elif path == "/api/wishlist":
                self._api(lambda: {"ok": True, "wishlist": universe.set_wishlist(
                    str(body["id"]), bool(body.get("on", True)), body.get("note"))})
            elif path == "/api/catalog":
                self._api(lambda: {"ok": True, "object": universe.add_or_update_object(body["object"])})
            elif path == "/api/solve":
                self._rebuilding(lambda log: (crops.solve_frame(str(body["target"]), str(body["path"]), log=log),
                                              {"frame": str(body["path"])})[1], str(body.get("target")))
            elif path == "/api/asteroids":
                self._asteroids(lambda a: {"job": a.start(str(body.get("frame") or ""))})
            elif path == "/api/lightcurves":
                self._lightcurves(lambda lc: {"job": lc.start(str(body.get("frame") or ""))})
            elif path == "/api/weather":
                self._locked(lambda: _look_up_weather(str(body.get("target") or "")))


            elif path == "/api/notes":
                self._locked(lambda: _set_note(str(body.get("target") or ""), str(body.get("kind") or ""),
                                               str(body.get("item") or ""), body.get("note"), body.get("rating")))
            elif path == "/api/goal":
                self._locked(lambda: _set_goal(str(body.get("target") or ""), body.get("hours")))
            elif path == "/api/sky":
                self._locked(lambda: _set_sky(body.get("bortle")))
            elif path == "/api/hero":
                self._hero(str(body.get("target") or ""), body.get("file") or None)
            elif path == "/api/rotate":
                self._locked(lambda: _rotate(str(body.get("target") or ""), str(body.get("file") or ""),
                                             int(body.get("turns") or 0)))
            elif path == "/api/stackset":
                self._stackset_scanned(lambda: _stackset(body.get("target"), list(body.get("nights") or []),
                                                         body.get("remove")))
            elif path == "/api/post":
                self._post(lambda post: {"ok": True, "job": _cards_job().start(
                    str(body["target"]), str(body["file"]), list(body.get("cards") or []),
                    list(body.get("langs") or ["en"]), bool(body.get("highres")), dict(body.get("edits") or {}),
                    base_url=f"http://127.0.0.1:{self.server.server_address[1]}/")})
            elif path == "/api/solveall":
                from ..library import solveall
                self._solveall(solveall)
            elif path == "/api/redo":
                from ..cards import redo
                self._post(lambda post: {"ok": True, **redo.start(
                    str(body["target"]), str(body["file"]), str(body["from"]),
                    base_url=f"http://127.0.0.1:{self.server.server_address[1]}/")})
            elif path == "/api/video":
                self._video(lambda make, job: {"ok": True, "job": job.start(
                    str(body["target"]), str(body["file"]), list(body.get("stops") or []),
                    list(body.get("formats") or ["reel"]), list(body.get("langs") or ["en"]), bool(body.get("draft")),
                    str(body.get("opening") or "pullback"), int(body.get("res") or 1080),
                    str(body.get("stars") or "keep"), int(body.get("fps") or 0) or None,
                    float(body.get("end") or 0), str(body.get("style") or ""),
                    str(body.get("hrstars") or "real"), float(body.get("speed") or 1.0), body.get("tmclean") is not False,
                    body.get("orbit") is True, str(body["hr3d"]) if body.get("hr3d") else None,
                    body.get("solar") is not False)})
            elif path == "/api/video/cancel":
                self._video(lambda make, job: {"ok": True, "job": job.cancel(
                    float(body["qid"]) if body.get("qid") is not None else None, clear=bool(body.get("clear")))})
            elif path == "/api/video/favourite":
                self._video(lambda make, job: {"ok": True, "favourites": make.set_favourite(
                    str(body.get("row") or ""), None if body.get("value") is None else str(body["value"]))})
            elif path == "/api/video/delete":
                self._video(lambda make, job: {"ok": True, "videos": make.delete_video(
                    str(body["target"]), str(body["file"]), str(body.get("name") or ""))})
            elif path == "/api/video/plan":
                self._video(lambda make, job: {"ok": True, **make.plan_for(
                    str(body["target"]), str(body["file"]), list(body.get("stops") or []), bool(body.get("auto")),
                    str(body.get("opening") or "pullback"))})
            elif path == "/api/post/preview":
                self._post(lambda post: {"ok": True, **post.preview(
                    str(body["target"]), str(body["file"]), str(body.get("card") or ""), str(body.get("lang") or "en"),
                    dict(body.get("edits") or {}))})
            elif path == "/api/post/open":
                self._post(lambda post: _open_folder(post.POST_DIR / str(body.get("stem") or "")))
            elif path == "/api/share":
                from . import share
                if body.get("renew"):
                    share.renew_key()
                    self._api(lambda: {"ok": True, **share.status()})
                else:
                    self._api(lambda: {"ok": True, **share.set_on(bool(body.get("on")))})
            elif path == "/api/crops":
                self._rebuilding(lambda log: {"notes": crops.save_choices(
                    str(body["target"]), str(body["frame"]), list(body.get("groups") or []),
                    dict(body.get("states") or {}), log=log)}, str(body.get("target")))
            else:
                self._export(str(body.get("state") or ""))
            return
        if path != "/api/rescan":
            self.send_error(404)
            return
        if not _build_lock.acquire(blocking=False):
            self._json(409, {"ok": False, "error": "A scan is already running."})
            return
        try:
            lines: list[str] = []
            summary = build(log=lambda s: (print(s), lines.append(s)))
            self._json(200, {"ok": True, "summary": summary, "log": lines})
        except Exception as e:  # noqa: BLE001 - report it to the page instead of dropping the request
            traceback.print_exc()
            self._json(500, {"ok": False, "error": str(e)})
        finally:
            _build_lock.release()

    def _setup_save(self, body: dict) -> None:
        """The setup screen's Save: write the settings, then scan with them (not while a scan runs)."""
        if not _build_lock.acquire(blocking=False):
            self._json(409, {"ok": False, "error": "A scan is running; try again when it's done."})
            return
        try:
            setup.save(body)
            build(log=print)
            self._json(200, {"ok": True})
        except ValueError as e:
            self._json(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001 - report it to the page instead of dropping the request
            traceback.print_exc()
            self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})
        finally:
            _build_lock.release()

    def _hero(self, key: str, file: str | None) -> None:
        """Pick a target's picture; not while a scan is rewriting data.json."""
        self._locked(lambda: _set_hero(key, str(file) if file else None))

    def _locked(self, fn) -> None:
        """Answer with fn(), not while a scan is rewriting data.json."""
        if not _build_lock.acquire(blocking=False):
            self._json(409, {"ok": False, "error": "A scan is running; try again when it's done."})
            return
        try:
            self._json(200, fn())
        except ValueError as e:
            self._json(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001 - report it to the page instead of dropping the request
            traceback.print_exc()
            self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})
        finally:
            _build_lock.release()

    def _solveall(self, solveall) -> None:
        """Plate-solve every image that isn't, then scan again (the scan waits for any other one to end)."""
        def rescan() -> None:
            with _build_lock:
                build(log=print)

        try:
            self._json(200, {"ok": True, "job": solveall.start(rescan), "pending": len(solveall.pending())})
        except ValueError as e:
            self._json(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001 - report it to the page instead of dropping the request
            traceback.print_exc()
            self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})

    def _stackset_scanned(self, fn) -> None:
        """Make or remove a stacking set, then scan again so the target window lists the sets as they are."""
        from ..library.stackset import StackSetError

        if not _build_lock.acquire(blocking=False):
            self._json(409, {"ok": False, "error": "A scan or a plate solve is already running."})
            return
        try:
            out = fn()
            summary = build(log=print)
            self._json(200, {"ok": True, **out, "summary": summary})
        except StackSetError as e:                   # a refusal, said in plain words
            self._json(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001 - report it to the page instead of dropping the request
            traceback.print_exc()
            self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})
        finally:
            _build_lock.release()

    def _rebuilding(self, fn, target: str) -> None:
        """Solve or save crop choices, then scan again so data.json has the crops: one at a time."""
        if not _build_lock.acquire(blocking=False):
            self._json(409, {"ok": False, "error": "A scan or a plate solve is already running."})
            return
        try:
            lines: list[str] = []
            log = lambda s: (print(s), lines.append(s))   # noqa: E731
            extra = fn(log)
            summary = build(log=log)
            state = crops.page_state(target, extra.pop("frame", None))
            self._json(200, {"ok": True, **extra, **state, "summary": summary, "log": lines})
        except Exception as e:  # noqa: BLE001 - report it to the page instead of dropping the request
            traceback.print_exc()
            self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})
        finally:
            _build_lock.release()

    def _post(self, fn) -> None:
        """The cards of one image; a refusal (unknown image, a render already running) said in plain words."""
        from ..cards import post
        try:
            self._json(200, fn(post))
        except post.PostError as e:
            self._json(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001 - report it to the page instead of dropping the request
            traceback.print_exc()
            self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})

    def _video(self, fn) -> None:
        """The tour video of one image; a refusal (not solved, one already rendering) said in plain words."""
        from ..cards.post import PostError
        from ..video.encode import VideoError
        try:
            from ..video import job, make     # needs OpenCV: a missing package is said, not a dropped request
            self._json(200, fn(make, job))
        except ImportError as e:
            self._json(500, {"ok": False, "error": f"{e}. Install the requirements: "
                                                   "pip install -r requirements.txt"})
        except (PostError, VideoError) as e:
            self._json(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001 - report it to the page instead of dropping the request
            traceback.print_exc()
            self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})

    def _stars3d(self, path: str) -> None:
        """The 3-D view of a solved image (library/stars3d.py), made once and kept."""
        from ..library import stars3d
        try:
            out = stars3d.scene(crops._frame_path(path))
            self._json(200, {"ok": True, "url": f"stars3d/{out['dir']}/", "count": out["count"]})
        except ValueError as e:
            self._json(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001 - report it to the page instead of dropping the request
            traceback.print_exc()
            self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})

    def _starcolour(self, path: str, band: str) -> None:
        """The photo with only one colour's stars in it (library/starlight.py), made once and kept."""
        from ..library import starlight
        try:
            out = starlight.colour_photo(crops._frame_path(path), band)
            self._json(200, {"ok": True, "url": f"starcolour/{out['name']}", "count": out["count"]})
        except ValueError as e:
            self._json(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001 - report it to the page instead of dropping the request
            traceback.print_exc()
            self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})

    def _asteroids(self, fn) -> None:
        """Known asteroids in an image's subs (library/asteroids.py): what is known so far, or the look started."""
        from ..library import asteroids
        try:
            self._json(200, {"ok": True, **fn(asteroids)})
        except (asteroids.AsteroidError, ValueError) as e:
            self._json(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001 - report it to the page instead of dropping the request
            traceback.print_exc()
            self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})

    def _lightcurves(self, fn) -> None:
        """Variable stars in an image's subs (library/lightcurves.py): what is known so far, or the measuring started."""
        from ..library import asteroids, lightcurves
        try:
            self._json(200, {"ok": True, **fn(lightcurves)})
        except (lightcurves.LightCurveError, asteroids.AsteroidError, ValueError) as e:
            self._json(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001 - report it to the page instead of dropping the request
            traceback.print_exc()
            self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})

    def _motion(self, path: str) -> None:
        """How the stars of a solved image move (library/motion.py): the time machine under the star distances."""
        from ..library import motion, platesolve, stardist, starlight
        try:
            image = crops._frame_path(path)
            d = stardist.known(image)
            if d is None:
                raise ValueError("Show the stars' distances first: their motions come with them, from Gaia.")
            out = motion.of_image(image, platesolve.load(image), d)
            bare = starlight.starless_photo(image)
            self._json(200, {"ok": True, **out, "starless": f"starcolour/{bare['name']}" if bare else None})
        except ValueError as e:
            self._json(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001 - report it to the page instead of dropping the request
            traceback.print_exc()
            self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})

    def _stardist(self, path: str, kept_only: bool = False) -> None:
        """The stars of a solved image with their Gaia distances (Plate solving's layer and table). `kept_only`:
        answer only from what was worked out before, {"none": true} if nothing was."""
        from ..library import stardist, starlight
        from ..library.build import load_config
        try:
            image = crops._frame_path(path)
            if kept_only:
                data = stardist.known(image)
                if data is None:
                    self._json(200, {"ok": True, "none": True})
                    return
            else:
                data = stardist.of_image(image, crops._siril(load_config()))
            self._json(200, {"ok": True, "stars": data["stars"], "credit": data["credit"], **stardist.summary(data),
                             # the photo can show one colour's stars alone with a starless copy beside it
                             "starless": starlight.starless_of(image) is not None, "bands": starlight.BANDS})
        except stardist.StarDistError as e:
            self._json(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001 - report it to the page instead of dropping the request
            traceback.print_exc()
            self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})

    def _snr_plan(self, key: str):
        from ..library import snr
        from ..library.build import _resolve, load_config
        cfg = load_config()
        data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
        t = next((x for x in data["targets"] if x["key"] == key), None)
        if t is None:
            return None, None, data
        index = snr.fits_index([_resolve(p) for p in cfg.get("processed_dirs") or []] + [_resolve(cfg["stacking_dir"])])
        return t, snr.plan(t, _resolve(cfg["raw_dir"]), int(cfg["night_cutoff_hour"]), index), data

    def _snr(self, key: str, start: bool = False) -> None:
        """A nebula's or a galaxy's signal to noise from its raw subs (library/snr.py): what was measured before, or
        how far the measuring has got; `start` (POST) sets it going. {"possible": false, "why": …} where there is
        nothing to measure (not a nebula or a galaxy, a mosaic, no final, the subs of a night of it gone)."""
        from ..library import snr
        try:
            t, p, data = self._snr_plan(key)
            if t is None or not p["possible"]:
                self._json(200, {"ok": True, "possible": False, **({k: v for k, v in (p or {}).items() if k != "possible"})})
                return
            kept = snr.known(t, p)
            job = snr.job(key)
            if kept is not None and not (job and job["state"] == "running"):
                self._json(200, {"ok": True, "possible": True, **{k: v for k, v in kept.items() if k != "stamp"}})
                return
            if start:
                job = snr.start(t, p, data["sessions"], data.get("sites") or {})
            if job and job["state"] in ("running", "failed"):
                self._json(200, {"ok": True, "possible": True, "job": job})
                return
            self._json(200, {"ok": True, "possible": True, "none": True, "subs": p["subs"],
                             "nights": len(p["nights"]), "final": p["final"][1].name})
        except snr.SnrError as e:
            self._json(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001 - report it to the page instead of dropping the request
            traceback.print_exc()
            self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})

    def _api(self, fn) -> None:
        try:
            self._json(200, fn())
        except survey.SurveyError as e:          # not solved, or the survey out of reach: said in plain words
            self._json(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001 - report it to the page instead of dropping the request
            traceback.print_exc()
            self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})

    def _export(self, state: str) -> None:
        if not _export_lock.acquire(blocking=False):
            self._json(409, {"ok": False, "error": "An export is already running."})
            return
        try:
            base = f"http://127.0.0.1:{self.server.server_address[1]}/"
            paths = universe.export_png(base, state)
            print(f"exported {', '.join(p.name for p in paths)}")
            self._json(200, {"ok": True, "files": [{"name": p.name, "url": f"exports/{p.name}",
                                                    "path": str(p)} for p in paths]})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})
        finally:
            _export_lock.release()

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_request(self, code="-", size="-") -> None:  # quiet, except rescans and errors
        if self.command == "POST" or str(getattr(code, "value", code))[:1] in ("4", "5"):
            super().log_request(code, size)


def _cards_job():
    from ..cards import job
    return job


MAX_BODY = 2_000_000        # bytes of JSON a POST may send: Settings, the largest, is a few kilobytes

class Server(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets a second server bind a port that is already taken.
    allow_reuse_address = os.name != "nt"


@contextlib.contextmanager
def temporary_server():
    """The page served on a free port while the block runs, for what only the page can draw (the Universe
    view's cards); yields its base URL."""
    from .assets import ensure
    ensure()
    server = Server(("127.0.0.1", 0), partial(Handler, directory=str(WEB_DIR)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


def serve(port: int = 8765, open_browser: bool = True) -> None:
    from .assets import ensure
    ensure()                    # three.js and the sky data for the Universe page, fetched once
    server = None
    for p in range(port, port + 20):
        try:
            server = Server(("127.0.0.1", p), partial(Handler, directory=str(WEB_DIR)))
            break
        except OSError:
            continue
    if server is None:
        raise SystemExit(f"no free port between {port} and {port + 19}")
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Imaging database running at {url}  (Ctrl+C to stop)")
    from . import share
    share.autostart(url)        # the phone viewer on the network, if it was left on
    if open_browser:
        import webbrowser
        threading.Timer(0.6, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("stopped")
    finally:
        server.server_close()

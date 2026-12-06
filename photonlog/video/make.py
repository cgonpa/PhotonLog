"""A tour video of one plate-solved image, from the library: the stops to visit, and the MP4.

Its input is what the Cards panel works from (post.facts): the full-resolution photo, the objects Plate
solving found in it (and the stars with a name), their kind and distance. The stops and how long each is
held are kept as `tour:` in sessions/<image>.yaml, written when a video is rendered.

Videos go to output/cards/<image>/<image>_TOUR[_es]_<reel|feed34|feed>[_<choice>…][_1440][_draft].mp4 (the choices
that aren't the defaults, option_tags: 3Dhist, dots, fade, 0.75x, 30fps …), with a cover image (the
last view with the title) as …_cover.png beside the full render.
"""

from __future__ import annotations

import math
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import yaml
from PIL import Image

from ..cards import glass, i18n, post, render as cards_render, words
from ..cards.session import load_session
from ..core.paths import CONFIG_DIR, SESSIONS_DIR
from . import frames as fr
from . import tour as tr
from .encode import Encoder, VideoError, find_ffmpeg, info_line, probe
from .overlay import make_sprites
from .watermark import stamped, watermark

# the layout, in 1080 px wide units: the Reel, and the feed at 3:4 (Instagram's portrait now, the default) or 4:5
# (the older one; "feed" in the file names of the videos made before 3:4)
FORMATS = {"reel": (1080, 1920), "feed34": (1080, 1440), "feed": (1080, 1350)}
BOTH = ("reel", "feed34")     # "Both" in the page: the Reel and the feed's default shape
RESOLUTIONS = (1080, 1440)   # the width made: the same video, 1440 sharper on a big screen (Instagram shows 1080)
# where text may go (1080 px wide units): the Reel's top and bottom are under Instagram's own buttons (the top only
# its "Reels" label and camera icon: 150 px clears them, the titles get the room)
SAFE = {"reel": (150, 340), "feed34": (56, 56), "feed": (56, 56)}
# and the Reel's right side, from about the middle down: Instagram's like, comment, share and audio buttons
SAFE_RIGHT = {"reel": 150, "feed34": 0, "feed": 0}
RING_TOP = 60        # px from the top the end view's rings stay below
FPS = 60            # Reels play up to 60 fps: a slow zoom glides on it
FPS_CHOICES = (30, 60)
SPEEDS = (0.5, 0.75, 1.0, 1.5, 2.0)     # how fast the fly-in, fly-out and HR videos play (1: as designed)
DRAFT_SCALE = 0.5
HOLDS = (1.5, 2.5, 4.0)
MODES = ("auto", "zoom", "ring")


KINDS = ("tour", "zoom", "fly", "flyorbit", "flyout", "orbit", "hr", "hrclean", "hrsort", "time", "asteroid", "stack")   # a tour of the stops, one slow
                                                     # zoom (tour.ZOOMS), the 3-D fly-in or fly-out, the HR diagram filling
                                                     # up (video/hr.py, as a card; video/hrclean.py, over the photo), the
                                                     # stars moving through the years (video/timemachine.py), or an
                                                     # asteroid crossing the subs (video/asteroid.py), or the
                                                     # subs adding up, the noise melting away (video/stack.py), or
                                                     # the 3-D orbit round the stars (video/orbit.py; "flyorbit": the
                                                     # fly-in with the orbit after it)
OPENINGS = (*tr.OPENINGS, "hr", "time", "asteroid", "stack", "orbit")
# the fly-out's histogram of the stars by distance, along the bottom (1080 px wide units: its height, and the gap
# between it and the name above it)
FLY_HIST = {"reel": 170, "feed34": 150, "feed": 140}
FLY_HIST_GAP = 22
SPAN_LAG = 0.35         # s: how quickly the histogram's axis opens out to the farthest star come in


def safe_bottom(fmt: str) -> int:
    """The px at the bottom (1080 px wide units) nothing but the watermark goes in: Instagram's own, and the
    watermark's strip over it when there's a handle."""
    from .watermark import RESERVE
    return SAFE[fmt][1] + (RESERVE if _handle() else 0)


def video_name(stem: str, fmt: str, lang: str, draft: bool, res: int = 1080, kind: str = "tour",
               tags: tuple[str, ...] = ()) -> str:
    """tags: the choices it was made with that aren't the defaults (option_tags), so versions sit side by side."""
    big = "_1440" if res == 1440 and not draft else ""          # a draft is always half of 1080
    opts = "".join(f"_{t}" for t in tags)
    return f"{stem}_{kind.upper()}{'_es' if lang == 'es' else ''}_{fmt}{opts}{big}{'_draft' if draft else ''}.mp4"


def option_tags(fps: int = FPS, speed: float = 1.0, *, stars: str = "keep", end: float | None = None,
                hrstars: str = "real", hr3d: str = "window", tmclean: bool = True, solar: bool = True) -> tuple[str, ...]:
    """A video's choices that differ from the defaults, as words for its file name (none: the name as ever)."""
    tags = []
    if hr3d != "window":
        tags.append(f"3D{hr3d}")                 # 3Dhist, 3Doff
    if hrstars != "real":
        tags.append(hrstars)                     # dots
    if stars != "keep":
        tags.append({"fade": "fade", "back": "fadeback"}.get(stars, stars))
    if end:
        tags.append(f"end{round(end, 2):g}")
    if not tmclean:
        tags.append("rings")                     # the time machine's tails kept in the pauses (the old name)
    if not solar:
        tags.append("photoend")                  # the asteroid video without its Solar System part
    if speed != 1.0:
        tags.append(f"{speed:g}x")
    if fps != FPS:
        tags.append(f"{fps}fps")
    return tuple(tags)


def rendered(stem: str) -> list[dict]:
    """The tour and zoom videos already made for an image, found by their names."""
    folder = post.POST_DIR / stem
    out = []
    try:
        ffmpeg = find_ffmpeg(_ffmpeg_config())
    except VideoError:
        ffmpeg = None
    # the kind is upper case in the name (video_name): Windows finds it either way, macOS and Linux only so
    for p, kind in sorted((p, k) for k in KINDS for p in (folder.glob(f"{stem}_{k.upper()}_*.mp4") if folder.is_dir() else [])):
        rest = p.stem[len(stem) + len(kind) + 1:]
        if rest.endswith(".part"):
            continue
        draft = rest.endswith("_draft")
        rest = rest.removesuffix("_draft")
        res = 1440 if rest.endswith("_1440") else 1080
        rest = rest.removesuffix("_1440")
        lang = "es" if rest.startswith("_es") else "en"
        fmt, *tags = rest.removeprefix("_es").lstrip("_").split("_")
        if fmt in FORMATS:
            out.append({"name": p.name, "kind": kind, "fmt": fmt, "lang": lang, "draft": draft, "res": res, "tags": tags,
                        "url": f"cards-out/{stem}/{p.name}?v={int(p.stat().st_mtime)}",
                        "made": int(p.stat().st_mtime),
                        # what the file really is (ffprobe), in one line for under the player
                        "info": info_line(probe(ffmpeg, p) if ffmpeg else None,
                                          next((t for t in tags if t.endswith("x")), "1x"), p.stat().st_mtime)})
    return sorted(out, key=lambda o: -o["made"])


def delete_video(key: str, file: str, name: str) -> list[dict]:
    """Move one of an image's videos (and its _cover.png) to the Recycle Bin, or the Trash on macOS and Linux (a slip can be undone there); the videos
    left."""
    stem = post.facts(key, file)["stem"]
    if name not in {v["name"] for v in rendered(stem)}:    # only a video the page lists, never another path
        raise VideoError(f"No video {name!r} for this image.")
    path = post.POST_DIR / stem / name
    _to_recycle_bin(path)
    cover = path.with_name(path.stem + "_cover.png")          # its still for the post goes with it
    if cover.is_file():
        _to_recycle_bin(cover)
    return rendered(stem)


def _to_recycle_bin(path: Path) -> None:
    """The system's own delete with undo: Windows' Recycle Bin, the Trash elsewhere (core/platform.py)."""
    from ..core.platform import move_to_trash
    try:
        move_to_trash(path)
    except OSError as e:
        raise VideoError(str(e)) from e


# --- what there is to visit ------------------------------------------------------------------------

def _facts(key: str, file: str) -> dict:
    f = post.facts(key, file)
    if not f["frame"]:
        raise VideoError("A tour needs a plate-solved image: press Solve on it first.")
    return f


def _photo_size(f: dict) -> tuple[int, int]:
    from ..library import platesolve, crops
    sol = platesolve.load(crops._frame_path(f["version"]["path"]))
    return sol["width"], sol["height"]


def candidates(f: dict, size: tuple[int, int]) -> list[dict]:
    """Everything that can be a stop, with its circle in photo px: the shown objects, then the hidden
    ones, then the stars with a name. The image's own target is the start, not a stop."""
    sw, sh = size
    return [{"key": o["key"], "name": o["name"], "kind": o.get("kind"), "state": o["state"], "main": bool(o["main"]),
             "type": words.star_kind(o.get("sp")) if o.get("kind") == "star" else o.get("type"),
             "distance": o.get("distance"), "x": o["x"] * sw, "y": o["y"] * sh, "r": (o.get("r") or 0) * sw,
             "mag": o.get("mag"), "sp": o.get("sp"), "distance_ly": o.get("distance_ly"), "count": o.get("count")}
            for o in f["frame"]]


def _saved_tour(stem: str) -> dict | None:
    p = SESSIONS_DIR / f"{stem}.yaml"
    if not p.exists():
        return None
    try:
        return load_session(p).tour
    except (OSError, ValueError, KeyError):
        return None


def _stop_objs(cands: list[dict], picked: list[dict]) -> list[tr.Stop]:
    by_key = {c["key"]: c for c in cands}
    out = []
    for p in picked:
        c = by_key.get(p.get("key"))
        if c is None or c["main"]:
            continue
        hold = float(p.get("hold") or tr.HOLD)
        mode = p.get("mode") if p.get("mode") in MODES else "auto"
        out.append(tr.Stop(key=c["key"], name=c["name"], line="", kind=c["kind"], x=c["x"], y=c["y"], r=c["r"],
                           mag=c["mag"], hold=min(max(hold, 0.8), 8.0), mode=mode))
    return out


def _main_stop(cands: list[dict], size: tuple[int, int]) -> tr.Stop:
    m = next((c for c in cands if c["main"]), None)
    if m is None:              # the target isn't among the solved objects: start on the middle of the photo
        return tr.Stop(key="~main", name="", line="", kind=None, x=size[0] / 2, y=size[1] / 2, r=0, main=True)
    return tr.Stop(key=m["key"], name=m["name"], line="", kind=m["kind"], x=m["x"], y=m["y"], r=m["r"], main=True)


def page_state(key: str, file: str) -> dict:
    """For the Video tab: the candidates, the stops (the saved ones, else the shown objects in a path
    that doesn't zigzag) and the videos already made."""
    f = _facts(key, file)
    size = _photo_size(f)
    cands = candidates(f, size)
    saved = _saved_tour(f["stem"])
    if saved and saved.get("stops"):
        stops = [s for s in saved["stops"] if any(c["key"] == s.get("key") for c in cands)]
    else:
        start = _main_stop(cands, size)
        auto = tr.auto_order((start.x, start.y), _stop_objs(cands, [{"key": c["key"]} for c in cands
                                                                   if c["state"] == "show" and not c["main"]]))
        stops = [{"key": s.key, "hold": tr.HOLD, "mode": "auto"} for s in auto]
    # what the image's last video was made with; what it never had, the ★ favourites, else the defaults
    favs = favourites()
    got = dict(saved or {})
    for k, v in favs.items():
        if k not in got:
            got[k] = {"tmclean": v != "marks", "orbit": v == "orbit", "solar": v != "photo"}.get(k, v)
    fmt = got.get("format") if got.get("format") in (*FORMATS, "both") else "reel"
    asteroid = _asteroid(f)
    opening = _opening(got.get("opening"))
    # a favourite story this image can't have yet gives way to the default
    if opening in ("time", "orbit") and not f["starless"] or opening == "asteroid" and not asteroid:
        opening = "pullback"
    # with a starless copy the 3-D fly-in stands in for the slow zooms (the page hides them), and is the first choice;
    # without one, the slow zooms stand in for it
    if f["starless"] and (opening in ("zoomin", "zoomout") or not got.get("opening")):
        opening = "fly"
    elif not f["starless"] and opening in ("fly", "flyout"):
        opening = "zoomin" if opening == "fly" else "zoomout"
    main = _main_stop(cands, size)
    return {"stem": f["stem"], "photo": list(size), "candidates": cands, "stops": stops, "format": fmt,
            "opening": opening, "res": _res(got.get("res")), "saved": bool(saved), "holds": HOLDS,
            "stars": _stars(got.get("stars")), "starless": f["starless"].name if f["starless"] else None,
            "fps": _fps(got.get("fps")), "speed": _speed(got.get("speed")), "end": _end(got.get("end")),
            "style": _style(got.get("style")), "hrstars": _hrstars(got.get("hrstars")),
            "tmclean": _tmclean(got.get("tmclean")), "orbit": got.get("orbit") is True, "solar": _solar(got.get("solar")),
            "hr3d": _hr3d(got.get("hr3d")), "favourites": favs, "previews": _previews(),
            "orbit_seconds": _orbit_seconds(cands),
            # how close each slow zoom may end, per format: {opening: {fmt: {min, max, default}}}
            "ends": {o: {k: tr.end_range(FORMATS[k], size, main, o) for k in FORMATS} for o in tr.ZOOMS},
            "target": [main.x, main.y],
            "videos": rendered(f["stem"]), "asteroid": asteroid, **_plans(cands, size, stops, opening)}


# --- the ★ favourites: one choice per row of the Video tab, the one an image without a video of its own starts with ---

FAVOURITES_PATH = CONFIG_DIR / "video_favourites.yaml"
FAVOURITES_HEADER = """\
# Your favourite choice in each row of the Video tab, as the page's buttons name them. The ★ beside a row
# writes this; you can edit it by hand too. An image whose video was already made opens as it was made;
# any other starts with these, and what isn't listed with the defaults.
"""
_num = lambda xs: tuple(f"{x:g}" for x in xs)   # noqa: E731 - numbers as the buttons write them
FAVOURITE_CHOICES = {"opening": OPENINGS, "style": ("clean", "sort", "card"), "hrstars": ("real", "dots"),
                     "hr3d": ("window", "hist", "off"), "tmclean": ("clean", "marks"), "orbit": ("name", "orbit"),
                     "solar": ("solar", "photo"),
                     "stars": tr.STARS, "speed": _num(SPEEDS), "format": (*FORMATS, "both"),
                     "res": _num(RESOLUTIONS), "fps": _num(FPS_CHOICES), "lang": ("en", "es", "both")}


def favourites() -> dict[str, str]:
    """The ★ choices kept, row -> the button's value; one that isn't a choice (any more) left out."""
    try:
        raw = yaml.safe_load(FAVOURITES_PATH.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    out = {}
    for k, v in raw.items() if isinstance(raw, dict) else ():
        v = f"{v:g}" if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)
        if v in FAVOURITE_CHOICES.get(k, ()):
            out[k] = v
    return out


def set_favourite(row: str, value: str | None) -> dict[str, str]:
    """Make `value` the row's favourite (None: no favourite, the default again); all of them, as now kept."""
    if row not in FAVOURITE_CHOICES:
        raise VideoError(f"No row {row!r} to have a favourite.")
    favs = favourites()
    if value is None:
        favs.pop(row, None)
    elif str(value) in FAVOURITE_CHOICES[row]:
        favs[row] = str(value)
    else:
        raise VideoError(f"{value!r} is not one of the {row} choices.")
    favs = {k: favs[k] for k in FAVOURITE_CHOICES if k in favs}
    FAVOURITES_PATH.parent.mkdir(exist_ok=True)
    FAVOURITES_PATH.write_text(FAVOURITES_HEADER + (yaml.safe_dump(favs, sort_keys=False) if favs else ""), encoding="utf-8")
    return favs


def _previews() -> list[str]:
    """The hover clips there are (video/previews.py), as <row>-<value>."""
    from .previews import CLIP_DIR
    return sorted(p.stem for p in CLIP_DIR.glob("*.mp4"))


def _asteroid(f: dict) -> dict | None:
    """The asteroid the video of one would show (the clearest seen in the image's subs), None without one; with
    every one seen (the Solar System part shows them all) and how long the video runs with that part and without."""
    from ..library import asteroids, crops, platesolve
    from . import asteroid, solar
    try:
        best = asteroids.best_of_image(f["version"]["path"])
        seen = asteroids.seen_of_image(f["version"]["path"])
    except asteroids.AsteroidError:
        return None
    if best is None:
        return None
    sol = platesolve.load(crops._frame_path(f["version"]["path"]))
    flipped = bool(sol) and solar.mirrored(sol)
    o, kept = best
    name = lambda o: f"({o['number']}) {o['name']}" if o.get("number") else o["name"]     # noqa: E731
    return {"name": name(o), "night": kept["night"],
            "diameter_km": o.get("diameter_km"), "subs": len(kept.get("maps", {}).get("subs", {})),
            "all": [{"name": name(b), "night": k["night"]} for b, k in seen],
            "seconds": {"solar": round(asteroid.seconds(len(seen), flipped), 1), "photo": round(asteroid.seconds(), 1)}}


def _orbit_seconds(cands: list[dict]) -> dict:
    """How long the 3-D orbit runs, on its own and after the fly-in (longer with a galaxy: it goes to scale)."""
    from . import orbit
    main = next((c for c in cands if c["main"]), None)
    scale = orbit.has_scale_part((main or {}).get("distance_ly"))
    return {"alone": orbit.seconds(scale), "after": orbit.seconds(scale, after=True)}


def _opening(v) -> str:
    return v if v in OPENINGS else "pullback"


def _style(v) -> str:
    """The HR video's look: "card" (the card's panel, the photo small), "clean" (over the photo) or "sort" (the
    photo's stars sorting themselves into the diagram, video/hrsort.py)."""
    return v if v in ("card", "clean", "sort") else "clean"


def _hrstars(v) -> str:
    """The clean HR video's stars: "real" (their own light, over the starless copy) or "dots"."""
    return v if v in ("real", "dots") else "real"


def _hr3d(v) -> str:
    """The clean HR video's stars in 3-D (video/hr3d.py): "window" (sliding in under the histogram while they come
    in), "hist" (in the histogram's place) or "off" (as it was)."""
    return v if v in ("off", "hist", "window") else "window"


def _tmclean(v) -> bool:
    """The time machine's pauses: the photo alone (the rings and tails fade out), unless turned off."""
    return v is not False


def _solar(v) -> bool:
    """The asteroid video's Solar System part at the end (video/solar.py), unless turned off."""
    return v is not False


def _stars(v) -> str:
    return v if v in tr.STARS else "keep"


def _fps(v) -> int:
    try:
        return int(v) if int(v) in FPS_CHOICES else FPS
    except (TypeError, ValueError):
        return FPS


def _speed(v) -> float:
    try:
        return float(v) if float(v) in SPEEDS else 1.0
    except (TypeError, ValueError):
        return 1.0


def _end(v) -> float | None:
    """A slow zoom's end (video px per photo px), or None for the default."""
    try:
        return min(max(float(v), 0.1), tr.END_MAX) if v else None
    except (TypeError, ValueError):
        return None


def _res(v) -> int:
    try:
        return int(v) if int(v) in RESOLUTIONS else 1080
    except (TypeError, ValueError):
        return 1080


TITLE_H = 330        # px, about the end title's height (the real one is measured when rendering)


def plan(cands: list[dict], size: tuple[int, int], picked: list[dict], fmt: str, opening: str = "pullback",
         end: float | None = None) -> tr.Tour | SimpleNamespace:
    if opening == "hr":                 # no camera: only how long it runs (the clean style's a little longer)
        from . import hr, hrclean, hrsort
        return SimpleNamespace(duration=max(hr.seconds(), hrclean.seconds(), hrsort.seconds()))
    if opening == "time":               # nor here (with a cluster to travel with: the longer one)
        from . import timemachine
        return SimpleNamespace(duration=timemachine.seconds(True))
    if opening == "asteroid":
        from . import asteroid
        return SimpleNamespace(duration=asteroid.seconds())
    if opening == "stack":
        from . import stack
        return SimpleNamespace(duration=stack.seconds())
    if opening == "orbit":
        from . import orbit
        main = next((c for c in cands if c["main"]), None)
        return SimpleNamespace(duration=orbit.seconds(orbit.has_scale_part((main or {}).get("distance_ly"))))
    W, H = FORMATS[fmt]
    band = (RING_TOP, H - safe_bottom(fmt) - TITLE_H)
    return tr.build_tour(FORMATS[fmt], size, _main_stop(cands, size), _stop_objs(cands, picked), end_band=band,
                         opening=_opening(opening), end=end)


def plan_for(key: str, file: str, picked: list[dict], auto: bool = False, opening: str = "pullback") -> dict:
    """The page's stops as they stand (put in a path that doesn't zigzag, with auto) and how long the
    video of them runs in each format."""
    f = _facts(key, file)
    size = _photo_size(f)
    cands = candidates(f, size)
    if auto:
        start = _main_stop(cands, size)
        by_key = {p["key"]: p for p in picked}
        picked = [by_key[s.key] for s in tr.auto_order((start.x, start.y), _stop_objs(cands, picked))]
    return {"stops": picked, **_plans(cands, size, picked, opening)}


def _plans(cands: list[dict], size: tuple[int, int], picked: list[dict], opening: str) -> dict:
    """How long the video runs in each format, and its parts for the page's strip (timeline)."""
    tours = {k: plan(cands, size, picked, k, opening) for k in FORMATS}
    return {"durations": {k: round(t.duration, 1) for k, t in tours.items()},
            "timelines": {k: timeline(t, _opening(opening)) for k, t in tours.items()}}


def timeline(tour, opening: str) -> list[dict]:
    """The parts of a video in time, for the strip under the player: [{part, key, t0, t1}] in s. part: the opening
    (pullback, dive, zoomin …: the target, key its candidate's), "stop" (key: the stop's) or "title". The moves
    between stops are the gaps. The HR video has no camera: no parts."""
    if not isinstance(tour, tr.Tour):
        return []
    main = tour.main.key if tour.main is not None else None
    r = lambda x: round(x, 2)                   # noqa: E731
    if tour.zoom:
        t0, t1 = tour.zoom
        return [{"part": opening, "key": main, "t0": 0.0, "t1": r(t1)},
                {"part": "title", "key": None, "t0": r(tour.title_at), "t1": r(tour.duration)}]
    # the opening runs until the camera sets off for the first stop (or, with none, back to the whole photo)
    first = tour.stops[0].arrive if tour.stops else tour.end_at
    sets_off = next((g.t0 for g in tour.segments if g.kind == "move" and abs(g.t1 - first) < 1e-6), first)
    return ([{"part": opening, "key": main, "t0": 0.0, "t1": r(sets_off)}]
            + [{"part": "stop", "key": st.key, "t0": r(st.arrive), "t1": r(st.leave)} for st in tour.stops]
            + [{"part": "title", "key": None, "t0": r(tour.end_at), "t1": r(tour.duration)}])


STILLS_DIR = post.CACHE_DIR / "stills"


def still(key: str, file: str, fmt: str, opening: str, end: float) -> dict:
    """A slow zoom's last frame as the photo's own pixels show it there (no stars flying, no name), at the
    full video's size, for the Video tab to show what detail the zoom ends on. end 0: the default.
    Returns {"url", "end": video px per photo px, "view": [cx, cy, w] in photo px}."""
    if fmt not in FORMATS:
        raise VideoError(f"Unknown format {fmt!r}: reel, feed34 or feed.")
    f = _facts(key, file)
    size = _photo_size(f)
    main = _main_stop(candidates(f, size), size)
    W, H = FORMATS[fmt]
    _, (cx, cy, w) = tr.zoom_views((W, H), size, main, _opening(opening), _end(end))
    with Image.open(post._photo_path(f["picture"])) as im:
        sx, sy = im.width / size[0], im.height / size[1]
        h = w * H / W
        box = (round((cx - w / 2) * sx), round((cy - h / 2) * sy), round((cx + w / 2) * sx), round((cy + h / 2) * sy))
        frame = im.crop(box).convert("RGB").resize((W, H), Image.Resampling.LANCZOS)
    STILLS_DIR.mkdir(parents=True, exist_ok=True)
    for old in STILLS_DIR.glob(f"{f['stem']}_*.jpg"):     # only the last look is kept
        old.unlink(missing_ok=True)
    name = f"{f['stem']}_{fmt}_{W / w:.3f}.jpg"
    frame.save(STILLS_DIR / name, "JPEG", quality=92)
    return {"url": f"stills/{name}?v={int(time.time())}", "end": round(W / w, 3), "view": [cx, cy, w]}


# --- words ------------------------------------------------------------------------------------------

def _line(c: dict, lang: str) -> str:
    """'A spiral galaxy, 40 million light-years away' / 'Estrella gigante naranja, a 403 años luz'."""
    if c["kind"] == "star":
        kind = words.star_kind(c.get("sp"), lang)
        kind = words.kind_phrase(kind[0].upper() + kind[1:], lang)
    else:
        typ = c.get("type") or ""
        kind = words.kind_phrase(i18n.TYPE_ES.get(typ, typ) if lang == "es" else typ, lang) if typ else ""
    if (c.get("count") or 1) > 1 and c["kind"] == "galaxy":             # a group: Stephan's Quintet
        kind = f"{c['count']} {'galaxias' if lang == 'es' else 'galaxies'}"
    if kind and c.get("distance_ly"):
        return i18n.gl("cover_line", lang, kind=kind, dist=words.distance_words(c["distance_ly"], lang)).rstrip(".")
    return kind


def _title(f: dict, cands: list[dict], stops: list[tr.Stop], lang: str) -> dict:
    ctx_labels = [c for c in cands if c["main"] or any(s.key == c["key"] for s in stops)]
    labels = [{"name": c["name"], "type": c["type"], "kind": c["kind"], "count": c["count"], "main": c["main"],
               "distance_ly": c["distance_ly"]} for c in ctx_labels]
    main = next((x for x in labels if x["main"]), None)
    line = cards_render._frame_sentence(labels, main, lang, f["stars"])
    minutes = f["integration_min"]
    left = " · ".join(x for x in (f["exposure"], glass.integration_words(minutes, lang) if minutes else None) if x)
    return {"kicker": i18n.gl("frame_title", lang), "line": line, "by_left": left}


# --- the render ----------------------------------------------------------------------------------------

def save_tour(f: dict, stops: list[dict], fmt: str, opening: str = "pullback", res: int = 1080,
              stars: str = "keep", fps: int = FPS, end: float | None = None, style: str = "card",
              hrstars: str = "real", speed: float = 1.0, tmclean: bool = True, orbit: bool = False,
              hr3d: str = "window", solar: bool = True) -> None:
    """Keep the stops as `tour:` in sessions/<image>.yaml (the rest of it as the last card render left it)."""
    path = SESSIONS_DIR / f"{f['stem']}.yaml"
    tour = {"stops": [{"key": s["key"], "hold": float(s.get("hold") or tr.HOLD), "mode": s.get("mode") or "auto"}
                      for s in stops], "format": fmt, "opening": opening, "res": res, "stars": stars, "fps": fps,
            "end": round(end, 3) if end else None, "style": style, "hrstars": hrstars, "speed": speed,
            "tmclean": tmclean, "orbit": orbit, "hr3d": hr3d, "solar": solar}
    if path.exists():
        text = path.read_text(encoding="utf-8")
        head = "".join(l + "\n" for l in text.splitlines() if l.startswith("#"))
        raw = yaml.safe_load(text) or {}
        raw["tour"] = tour
        path.write_text(head + yaml.safe_dump(raw, sort_keys=False, allow_unicode=True), encoding="utf-8")
        return
    session = post.session_for(f, {"tour": tour})
    SESSIONS_DIR.mkdir(exist_ok=True)
    path.write_text(f"# {f['target']['name']} · {f['version']['file']} — written by the PhotonLog page\n"
                    + session.to_yaml(), encoding="utf-8")


def render_video(key: str, file: str, stops: list[dict] | None = None, fmt: str = "reel", lang: str = "en",
                 draft: bool = False, fps: int | None = None, progress=None, cancelled=None, log=print,
                 save: bool = True, opening: str | None = None, res: int | None = None,
                 stars: str | None = None, end: float | None = None, style: str | None = None,
                 hrstars: str | None = None, speed: float | None = None, tmclean: bool | None = None,
                 orbit: bool | None = None, hr3d: str | None = None, solar: bool | None = None) -> dict:
    """Render one tour video. stops: [{key, hold, mode}] in the order to visit (None: the saved tour, else
    the default); opening "pullback" or "dive", or "zoomin" / "zoomout" / "fly" for one slow zoom instead of
    a tour (no stops: it ends on the target's name), res 1080 or 1440 and fps 30 or 60 (None: the saved ones,
    else pullback, 1080 and 60). stars: a slow zoom's "keep", "fade" (out, to the starless copy) or "back"
    (out and back in). end: how close a slow zoom gets (tour.zoom_views; None: the saved one, else the default).
    orbit: after the 3-D fly-in, the 3-D orbit (video/orbit.py) from where it stops, back to its first frame.
    hr3d: the clean HR video's stars in 3-D too (_hr3d). solar: the asteroid video's Solar System part (_solar).
    progress(done, total) is called as frames are made; cancelled() stops it early.
    Returns {"video": Path, "cover": Path | None, "seconds": float, "frames": int}."""
    if fmt not in FORMATS:
        raise VideoError(f"Unknown format {fmt!r}: reel, feed34 or feed.")
    lang = i18n.norm_lang(lang)
    ffmpeg = find_ffmpeg(_ffmpeg_config())
    f = _facts(key, file)
    size = _photo_size(f)
    cands = candidates(f, size)
    if stops is None or opening is None or res is None or stars is None or fps is None or end is None             or style is None or hrstars is None or speed is None or tmclean is None or orbit is None or hr3d is None             or solar is None:
        st = page_state(key, file)
        stops = st["stops"] if stops is None else stops
        opening = st["opening"] if opening is None else opening
        res = st["res"] if res is None else res
        stars = st["stars"] if stars is None else stars
        fps = st["fps"] if fps is None else fps
        end = st["end"] if end is None else end
        style = st["style"] if style is None else style
        hrstars = st["hrstars"] if hrstars is None else hrstars
        speed = st["speed"] if speed is None else speed
        tmclean = st["tmclean"] if tmclean is None else tmclean
        orbit = st["orbit"] if orbit is None else orbit
        hr3d = st["hr3d"] if hr3d is None else hr3d
        solar = st["solar"] if solar is None else solar
    speed = _speed(speed)
    opening, res, stars, fps, end = _opening(opening), _res(res), _stars(stars), _fps(fps), _end(end)
    style, hrstars, tmclean, hr3d, solar = _style(style), _hrstars(hrstars), _tmclean(tmclean), _hr3d(hr3d), _solar(solar)
    if save:
        save_tour(f, stops, fmt, opening, res, stars, fps, end, style, hrstars, speed, tmclean, bool(orbit), hr3d,
                  solar)
    if opening == "hr" and style == "sort":
        from .hrsort import render_sort_video
        return render_sort_video(key, file, fmt, lang, draft, fps, res, hrstars, progress, cancelled, log, speed)
    if opening == "hr" and style == "clean":
        from .hrclean import render_clean_video
        return render_clean_video(key, file, fmt, lang, draft, fps, res, hrstars, progress, cancelled, log, speed,
                                  hr3d)
    if opening == "time":
        if not f["starless"]:
            raise VideoError("The time machine moves the stars out of the photo: save the same image without its stars "
                             "beside it as <image>_starless.jpg.")
        from .timemachine import render_time_video
        return render_time_video(key, file, fmt, lang, draft, fps, res, progress, cancelled, log, speed, tmclean)
    if opening == "asteroid":
        from .asteroid import render_asteroid_video
        return render_asteroid_video(key, file, fmt, lang, draft, fps, res, progress, cancelled, log, speed, solar)
    if opening == "stack":
        from .stack import render_stack_video
        return render_stack_video(key, file, fmt, lang, draft, fps, res, progress, cancelled, log, speed)
    if opening == "orbit":
        from .orbit import render_orbit_video
        return render_orbit_video(key, file, fmt, lang, draft, fps, res, progress, cancelled, log, speed)
    if opening == "hr":
        from .hr import render_hr_video
        return render_hr_video(key, file, fmt, lang, draft, fps, res, progress, cancelled, log, speed)
    zoom, flying = opening in tr.ZOOMS, opening in ("fly", "flyout")
    if not flying:
        speed = 1.0                              # only the flights and the HR videos have a pace to choose
    if flying and not f["starless"]:
        raise VideoError(f"The 3D fly-{'out' if opening == 'flyout' else 'in'} takes the stars out of the photo: save the same image without its stars "
                         "beside it as <image>_starless.jpg.")
    if not zoom or flying or not f["starless"]:
        stars = "keep"                           # the stars only fade in a slow zoom, from a starless copy
    scale = DRAFT_SCALE if draft else res / 1080
    W, H = (round(FORMATS[fmt][0] * scale) // 2 * 2, round(FORMATS[fmt][1] * scale) // 2 * 2)
    u = W / 1080
    main, stop_objs = _main_stop(cands, size), [] if zoom else _stop_objs(cands, stops)
    by_key = {c["key"]: c for c in cands}

    # the photo, the accent and the words the cards would use
    t0 = time.time()
    keys = [c["key"] for c in cands if c["main"]] + [s.key for s in stop_objs]
    session = post.session_for(f, {"frame_labels": keys})
    ctx = cards_render._glass_context(session, None, lang, "frame")
    src: Image.Image = ctx["_src"]
    if src.size != size:            # the solve and the file disagree (re-saved since): go by the file
        sx, sy = src.size[0] / size[0], src.size[1] / size[1]
        for s in [main, *stop_objs]:
            s.x, s.y, s.r = s.x * sx, s.y * sy, s.r * sx
    accent = ctx["accent"]
    accent_rgb = fr.hex_rgb(accent) if accent.startswith("#") else (239, 200, 143)
    name = ctx["name"]
    if main.key != "~main":
        main.name = name

    tags = []
    for s in stop_objs:
        c = by_key[s.key]
        s.line = _line(c, lang)
        tags.append({"key": s.key, "name": i18n.common_name(s.name, lang), "line": s.line, "icon": glass.TAG_ICONS.get(s.kind or ""),
                     "main": False})
    title = {**_title(f, cands, stop_objs, lang), "name": name, "by_right": ctx["footer_left"], "handle": _handle()}
    tint = max(0.46, glass.glass_tint(ctx["_photo"], 1.0, None, target=60.0))
    caption = _caption(ctx, lang) if zoom else None
    right = SAFE_RIGHT[fmt] * u                 # a Reel's buttons, down its right side
    sprites = make_sprites(tags, title, ctx["fonts"], accent, tint, lang, W, caption, SAFE_RIGHT[fmt])

    top, bottom = SAFE[fmt][0] * u, H - safe_bottom(fmt) * u
    tb = sprites["~title"]["box"]
    title_top = bottom - (tb[3] - tb[1])
    # the path is the full-size video's, so a draft moves exactly as the final one will
    # (rings may go up under the Reel's top bar: it only holds a name, and they aren't text)
    tour = tr.build_tour(FORMATS[fmt], src.size, main, stop_objs, end_band=(RING_TOP, title_top / u),
                         opening=opening, end=end)
    then_orbit = opening == "fly" and bool(orbit)
    if then_orbit:                               # the orbit backs out of the target itself, turning as it goes
        tr.without_back(tour)
    flight = _flight(f, src, session, ctx, tour, (W, H), log) if flying else None
    hist = _fly_hist(flight, tour, fmt, u, lang, log) if opening == "flyout" else None
    name_bottom = hist["top"] - FLY_HIST_GAP * u if hist else bottom
    hook = _hook(tour, opening, name, _hook_line(opening, by_key, stop_objs, flight, ctx, lang), fmt, W)
    canvas = flight.canvas if flight else fr.Canvas(src, (W, H), tour.views())
    # the starless copy on the same canvas (the same pixel grid, the same margin), to cross to as the stars fade
    bare = fr.Canvas(cards_render._starless_photo(session, src.size), (W, H), tour.views()) if stars != "keep" else None
    log(f"photo {src.size[0]}×{src.size[1]} · " + (f"slow {opening} · stars {stars}" if zoom else f"{len(tour.stops)} stops")
        + f" · {tour.duration / speed:.1f} s at {fps} fps · {W}×{H} · ready in {time.time() - t0:.1f} s")
    k_whole = W / tour.whole[2]
    sides = {}                                   # each tag's side of its ring, chosen once at its stop

    def ring_px(s: tr.Stop, cam) -> tuple[float, float, float]:
        cx, cy, w = cam
        k = W / w                                # the camera is in full-size video terms; k scales to this one
        sx, sy = (s.x - cx) * k + W / 2, (s.y - cy) * k + H / 2
        if s.r:
            r = max(s.r * k * 1.15, 14 * u)
        else:                                    # a star: the brighter, the wider (as on the frame card),
            # and wider as the camera closes in and its glow grows
            grow = min(max(math.sqrt(k / k_whole), 1.0), 3.0)
            r = (14 + min(max(6.0 - float(s.mag or 6), 0.0), 5.0) * 3.4) * u * grow * 1.2
        return sx, sy, r

    def tag_xy(s: tr.Stop, cam, sp: dict) -> tuple[int, int]:
        sx, sy, r = ring_px(s, cam)
        x0, y0, x1, y1 = sp["box"]
        pw, ph = x1 - x0, y1 - y0
        gap = 22 * u
        if s.key not in sides:
            vx, vy, vr = ring_px(s, tour._clamp(s.view))
            sides[s.key] = "below" if vy + vr + gap + ph <= bottom else "above"
        y = sy + r + gap if sides[s.key] == "below" else sy - r - gap - ph
        y = min(max(y, top), bottom - ph)
        x = min(max(sx - pw / 2, 40 * u), W - max(40 * u, right if y + ph > H / 2 else 0) - pw)
        return round(x - x0), round(y - y0)

    def make(i: int) -> np.ndarray:
        t = i / fps * speed
        cam = tour.camera(t)
        frame = flight.frame(t) if flight else canvas.view(cam)
        mix =tour.starless(t, stars) if bare is not None else 0.0
        if mix > 0.002:
            gone = bare.view(cam).astype(np.float32)
            frame = np.clip(frame + (gone - frame) * mix + 0.5, 0, 255).astype(np.uint8)
        if hist:
            hist["draw"](frame, t)
        ov = tour.overlays(t)
        for ring in ov["rings"]:
            s = ring["stop"]
            sx, sy, r = ring_px(s, cam)
            if r > 0.42 * W:                     # bigger than the frame (M31 in its own photo): no ring
                continue
            color = accent_rgb if s.main else (255, 255, 255)
            fr.draw_ring(frame, sx, sy, r, color, (2.6 if s.main else 2.2) * u * (1.3 if W < 800 else 1),
                         ring["draw"], ring["alpha"] * (1.0 if s.main else 0.88))
        for tag in ov["tags"]:
            s = tag["stop"]
            sp = sprites[s.key]
            x, y = tag_xy(s, cam, sp)
            fr.frost(frame, x, y, sp, tag["alpha"])
        hook(frame, t)
        if ov["title"] > 0:
            sp = sprites["~name" if zoom else "~title"]
            x0, y0, x1, y1 = sp["box"]
            fr.frost(frame, round((W - right - (x1 - x0)) / 2 - x0), round(name_bottom - (y1 - y0) - y0), sp, ov["title"])
        return frame

    stem = f["stem"]
    kind = ("flyorbit" if then_orbit else opening) if flying else "zoom" if zoom else "tour"
    out = post.POST_DIR / stem / video_name(stem, fmt, lang, draft, res, kind,
                                            option_tags(fps, speed, stars=stars, end=end if zoom else None))
    total = math.ceil(tour.duration / speed * fps)
    mark = watermark(fmt, (W, H))
    after = None
    if then_orbit:                               # the fly-in's first and last frames: the orbit starts and ends on them
        after = {"first": make(0), "last": make(total - 1),
                 "total": math.ceil(_orbit_follow_seconds(ctx) / speed * fps)}
    make = stamped(make, mark)
    enc = Encoder(ffmpeg, out, (W, H), fps, draft)
    workers = max(2, min(8, (os.cpu_count() or 4) - 1))
    t1 = time.time()
    try:
        with ThreadPoolExecutor(workers) as ex:
            batch = workers * 3
            for start in range(0, total, batch):
                if cancelled and cancelled():
                    raise VideoError("Cancelled.")
                for frame in ex.map(make, range(start, min(total, start + batch))):
                    enc.write(frame)
                if progress:
                    progress(min(total, start + batch), total + (after["total"] if after else 0))
        if after:
            flight.release()
            _orbit_after(f, src, ctx, flight, tour, fmt, lang, after, enc, fps, speed, mark, workers,
                         lambda done: progress and progress(total + done, total + after["total"]), cancelled, log)
    except BaseException:
        enc.abort()
        if flight:
            flight.release()
        raise
    enc.close()
    cover = None
    if not draft:
        cover = out.with_name(out.stem + "_cover.png")
        t_cover = min(tour.duration - 1 / fps, tour.title_at + tr.TITLE_FADE + 0.6)
        Image.fromarray(make(round(t_cover / speed * fps))).save(cover)
    if flight:
        flight.release()
    total += after["total"] if after else 0
    log(f"{out.name}: {total} frames in {time.time() - t1:.1f} s")
    return {"video": out, "cover": cover, "seconds": total / fps, "frames": total}


HOOK_IN = 0.2, 0.6      # s: the opening words come in at, over (the first frame is the photo alone: a Reel loops)
HOOK_OUT = 0.6          # s they take to go
HOOK_GAP = 0.3          # s between them gone and a slow zoom's name coming in at its end


def _hook_line(opening: str, by_key: dict, stops: list[tr.Stop], flight, ctx: dict, lang: str) -> str:
    """What the video is about to show, under the name from the first second: a tour's '6 galaxies hide in this
    photo' (a group counts its members; all one kind, else objects), a flight's 'Flying past 4,832 stars', a slow
    zoom's 'A closer look, 2.7 million light-years away'. "" when there's nothing to say (the name alone)."""
    num = lambda n: f"{n:,}".replace(",", "." if lang == "es" else ",")       # noqa: E731
    if opening in ("fly", "flyout"):
        n = len(flight.ly) if flight is not None else 0
        return i18n.gl(f"hook_{opening}", lang, n=num(n)) if n > 1 else ""
    if opening in tr.ZOOMS:
        d = ctx["obj"].distance_ly
        return i18n.gl(f"hook_{opening}", lang, dist=words.distance_words(d, lang)) if d else ""
    cs = [by_key[s.key] for s in stops]
    if not cs:
        return ""
    kinds = {c["kind"] for c in cs}
    if kinds == {"star"}:
        return i18n.gl("hook_tour_stars", lang, n=num(len(cs))) if len(cs) > 1 else i18n.gl("hook_tour_star", lang)
    n = sum(int(c.get("count") or 1) for c in cs)
    kind = next(iter(kinds)) if len(kinds) == 1 and kinds <= {"galaxy", "cluster", "nebula"} else "object"
    what = i18n.gl(f"frame_{kind}" if n == 1 else
                   f"frame_{ {'galaxy': 'galaxies', 'cluster': 'clusters', 'nebula': 'nebulae'}.get(kind, 'objects') }", lang)
    return i18n.gl("hook_tour_one" if n == 1 else "hook_tour", lang, n=num(n), what=what)


def _hook(tour: tr.Tour, opening: str, name: str, line: str, fmt: str, W: int):
    """The opening words of a tour, a 3-D flight or a slow zoom, at the top left as the story videos have theirs:
    the target's name and a line on what's coming, from the first second (a Reel is judged in it) until the camera
    sets off for the first stop (a tour) or, in a slow zoom, just before its name comes in at the end.
    Returns draw(frame, t)."""
    from .hrclean import COUNT_PX, INK, INK_2, M, NAME_PX, lay, text_sprite

    s = W / 1080
    room = W - 2 * M * s

    def fit(text, weight, ink, px):
        if not text:
            return None
        sp = text_sprite([(text, weight, ink)], round(px * s))
        if sp["w"] - 2 * sp["pad"] > room:
            sp = text_sprite([(text, weight, ink)], round(px * s * room / (sp["w"] - 2 * sp["pad"])))
        return sp

    name_sp, line_sp = fit(name, "semibold", INK, NAME_PX), fit(line, "medium", INK_2, COUNT_PX)
    top = (SAFE[fmt][0] + 12) * s
    if tour.zoom:
        gone = tour.title_at - HOOK_GAP
    else:                                        # when the camera sets off for the first stop (none: for the end)
        first = tour.stops[0].arrive if tour.stops else tour.end_at
        gone = next((g.t0 for g in tour.segments if g.kind == "move" and abs(g.t1 - first) < 1e-6), first) + HOOK_OUT

    def draw(frame: np.ndarray, t: float) -> None:
        k = tr.smoother((t - HOOK_IN[0]) / HOOK_IN[1]) * (1.0 - tr.smoother((t - (gone - HOOK_OUT)) / HOOK_OUT))
        if k <= 0.003:
            return
        for sp, y in ((name_sp, top), (line_sp, top + NAME_PX * 1.25 * s)):
            if sp is not None:
                lay(frame, sp, M * s - sp["pad"], y - sp["pad"], k)
    return draw


def _orbit_follow_seconds(ctx: dict) -> float:
    from . import orbit
    return orbit.seconds(orbit.has_scale_part(ctx["obj"].distance_ly), after=True)


def _orbit_after(f: dict, src: Image.Image, ctx: dict, flight, tour: tr.Tour, fmt: str, lang: str, after: dict, enc,
                 fps: int, speed: float, mark, workers: int, progress, cancelled, log) -> None:
    """The 3-D orbit after the fly-in (video/orbit.py), into the same video: its frames written after the fly-in's."""
    from ..library import crops, stars3d
    from . import orbit

    distance = ctx["obj"].distance_ly
    galaxies = stars3d._galaxies(crops._frame_path(f["version"]["path"]), src.size)[0] if orbit.has_scale_part(distance) else []
    _, make_t, release = orbit.follow(flight, tour, galaxies, distance, ctx["name"], fmt, lang, after["first"],
                                      after["last"], log)
    make = stamped(lambda i: make_t(i / fps * speed), mark)
    n = after["total"]
    try:
        with ThreadPoolExecutor(workers) as ex:
            batch = workers * 3
            for start in range(0, n, batch):
                if cancelled and cancelled():
                    raise VideoError("Cancelled.")
                for frame in ex.map(make, range(start, min(n, start + batch))):
                    enc.write(frame)
                progress(min(n, start + batch))
    finally:
        release()


def _caption(ctx: dict, lang: str) -> dict:
    """A slow zoom's (and the 3-D fly-in's) last words, as the cover says them: its id and constellation, its
    name, what it is and how far. Nothing about the stars' distances: the video shows them."""
    obj = ctx["obj"]
    kind = words.kind_phrase(obj.type, lang)
    line = i18n.gl("cover_line", lang, kind=kind, dist=words.distance_words(obj.distance_ly, lang)) \
        if kind and obj.distance_ly else (f"{kind}." if kind else "")
    const = obj.constellation.upper() if obj.constellation else ""
    return {"kicker": " · ".join(x for x in (obj.id if ctx["name"] != obj.id else "", const) if x),
            "name": ctx["name"], "line": line}


def _flight(f: dict, src: Image.Image, session, ctx: dict, tour: tr.Tour, size: tuple[int, int], log):
    """The 3-D fly-in's stars and background, with Gaia's distances (asked once per image)."""
    from ..library import crops, gaia, platesolve
    from . import fly

    sol = platesolve.load(crops._frame_path(f["version"]["path"]))
    try:
        rows = gaia.stars(sol, platesolve.image_path(sol).stem)
    except gaia.GaiaError as e:
        raise VideoError(str(e)) from e
    return fly.Flight(src, cards_render._starless_photo(session, src.size), sol, rows, ctx["obj"].distance_ly,
                      tour, size, log)


def _fly_hist(flight, tour: tr.Tour, fmt: str, u: float, lang: str, log=print) -> dict:
    """The fly-out's histogram along the bottom: each star counted as it comes into the frame, the axis opening
    out to the farthest of them so far (its 99th percentile at most: a few far outliers would squash the rest).
    Returns {"top": its top in frame px, "draw": draw(frame, t)}."""
    from .hr import _nice
    from .hrclean import DistHist

    W, H = FORMATS[fmt]
    h = FLY_HIST[fmt]
    box = (44, H - safe_bottom(fmt) - h, W - 88, h)
    dh = DistHist(box, u, lang, bins=60)
    step = 1 / 30
    when = flight.entries(step)
    ly = flight.ly
    cap = float(np.percentile(ly, 99)) if len(ly) else 10.0
    order = np.argsort(when)
    far = np.maximum.accumulate(np.minimum(ly[order], cap)) if len(ly) else np.zeros(0)
    times = np.arange(0.0, tour.duration + 2 * step, step)
    spans, cur = [], None
    for t in times:                              # the farthest come in so far, the axis easing out to it
        n = int(np.searchsorted(when[order], t, side="right"))
        aim = max(float(far[n - 1]) if n else 10.0, 10.0)
        cur = aim if cur is None else cur + (max(aim, cur) - cur) * (1 - math.exp(-step / SPAN_LAG))
        spans.append(cur)
    spans = np.asarray(spans)
    first = float(when.min()) if len(when) and np.isfinite(when.min()) else math.inf
    note = i18n.gl("fly_credit", lang)

    def draw(frame: np.ndarray, t: float) -> None:
        k = tr.smoother((t - first) / 0.5) if math.isfinite(first) else 0.0
        span = float(np.interp(t, times, spans))
        n = int((when <= t).sum())
        title = i18n.gl("hrv_count_one" if n == 1 else "hrv_count", lang, n=f"{n:,}", d=words.distance_words(_nice(span), lang))
        dh.draw(frame, ly[when <= t], span, title, note, k)

    log(f"histogram: {int(np.isfinite(when).sum()):,} of {len(ly):,} stars come into the frame · axis up to {cap:,.0f} ly")
    return {"top": box[1] * u, "draw": draw}


def _handle() -> str | None:
    """`handle:` of config/library.yaml as '@name' (None when unset)."""
    from ..library.build import load_config
    h = str(load_config().get("handle") or "").strip()
    return f"@{h.lstrip('@')}" if h else None


def _ffmpeg_config() -> str | None:
    from ..library.build import load_config
    return load_config().get("ffmpeg")

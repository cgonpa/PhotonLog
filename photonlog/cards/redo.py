"""The same set again, for another version of a target.

A picture that got its cards and videos is replaced by a better processing, or a new ★ is picked: everything
that was made for the old one is made again for the new one. Nothing is logged for that: the old picture's
output folder says which cards and videos there are (the file names carry the card or video, the language, the
format, the size, a draft), and its session YAML keeps the crop, the words and the tour's stops. This reads
them, finds what the new picture allows, carries the crop over by the sky (the two may differ in size, scale and
turn), and starts the same cards and videos for it.
"""

from __future__ import annotations

from pathlib import Path

from ..core.paths import SESSIONS_DIR
from . import post
from .config import card_size
from .post import PostError

ZOOM_MAX = 8.0                    # the Cards panel's own limit
NEEDS_DISTANCE = {"light", "ladder", "galaxy", "galaxy3d", "milkyway", "glass_galaxy", "glass_galaxy3d", "glass_milkyway"}
NEEDS_STARLESS = {"fly", "flyout", "time"}                # the videos that take the stars out of the photo
WHOLE_PHOTO = 1.05               # a zoom this close to 1 is the photo filling the card, not a place in it
SAME_TURN_DEG = 2.0              # the new picture is this far turned from the old one: the crop can't follow the turn
KIND_WORDS = {"tour": "Tour", "zoom": "Slow zoom", "fly": "3D fly-in", "flyout": "3D fly-out", "hr": "HR diagram (card)",
              "hrclean": "HR diagram", "hrsort": "HR diagram (stars sorting)", "time": "Time machine", "asteroid": "Asteroid"}


def _make():
    """The video module, or None where OpenCV isn't installed (the cards can still be made)."""
    try:
        from ..video import make
        return make
    except ImportError:
        return None


def _made(stem: str) -> tuple[list[dict], list[dict]]:
    """(cards, videos) in the image's output folder: the final ones, not the 3× copies' own entries and not drafts."""
    cards = post.rendered(stem)
    make = _make()
    videos = [v for v in (make.rendered(stem) if make else []) if not v["draft"]]
    return cards, videos


def own(key: str, file: str) -> dict:
    """How many cards and videos (finished ones) the image has itself: {cards, videos}."""
    t, v = post._find(post._data(), key, file)
    cards, videos = _made(post.stem_of(t, v))
    return {"cards": len([c for c in cards if c["scale"] == 1]), "videos": len(videos)}


def sources(key: str, file: str) -> list[dict]:
    """The other versions of the target that have cards or videos, the newest output first:
    [{file, label, cards, videos, made}]. The first is the one to copy from unless another is picked."""
    data = post._data()
    t, _ = post._find(data, key, file)
    out = []
    for v in t["versions"]:
        if v["file"] == file:
            continue
        stem = post.stem_of(t, v)
        cards, videos = _made(stem)
        if not cards and not videos:
            continue
        folder = post.POST_DIR / stem
        made = max(p.stat().st_mtime for p in folder.iterdir() if p.suffix in (".png", ".mp4"))
        out.append({"file": v["file"], "label": v.get("detail") or v["file"], "cards": len([c for c in cards if c["scale"] == 1]),
                    "videos": len(videos), "made": int(made)})
    return sorted(out, key=lambda o: -o["made"])


# ---------- what was made ----------

def recipe(stem: str) -> dict:
    """What the old image's output folder holds, read from the file names:
    {"cards": [{card, langs, highres}], "videos": [{kind, fmts, langs, res}]}."""
    cards, videos = _made(stem)
    by_card: dict[str, dict] = {}
    for c in cards:
        e = by_card.setdefault(c["card"], {"card": c["card"], "langs": set(), "highres": False})
        e["langs"].add(c["lang"])
        e["highres"] |= c["scale"] != 1
    order = list(post.SUFFIXES)
    # videos: a kind in one size, the formats of it that were made in the same languages, together
    by_vid: dict[tuple, dict] = {}
    for v in videos:
        by_vid.setdefault((v["kind"], v["res"], v["fmt"]), set()).add(v["lang"])
    merged: dict[tuple, dict] = {}
    for (kind, res, fmt), langs in by_vid.items():
        e = merged.setdefault((kind, res, frozenset(langs)), {"kind": kind, "res": res, "langs": langs, "fmts": []})
        e["fmts"].append(fmt)
    return {"cards": [{**e, "langs": sorted(e["langs"])} for e in sorted(by_card.values(), key=lambda e: order.index(e["card"]))],
            "videos": [{**e, "langs": sorted(e["langs"])} for e in sorted(merged.values(), key=lambda e: (list(KIND_WORDS).index(e["kind"]), -e["res"]))]}


def _card_off(card: str, st: dict) -> str:
    """Why a card can't be made from the new image ("" when it can), as the Cards panel says it."""
    if card in NEEDS_DISTANCE and not st["facts"]["distance"]:
        return "needs a distance, and the catalog has none"
    if card == "glass_frame" and not st["frame"]:
        return "needs the image plate-solved"
    if card == "glass_starless" and not st["starless"]:
        return "needs <image>_starless.jpg beside it"
    if card in ("glass_stars", "glass_hr") and st["stardist"] is False:
        return "needs the image plate-solved"
    if card == "glass_compare" and st["compare"] is False:
        return "Hubble and Webb have nothing of this field"
    return ""


def _video_off(kind: str, f: dict, ast) -> str:
    if not f["frame"]:
        return "needs the image plate-solved (Solve)"
    if kind in NEEDS_STARLESS and not f["starless"]:
        return "needs <image>_starless.jpg beside it"
    if kind == "asteroid" and not ast:
        return "no asteroid seen in its subs"
    return ""


def plan(key: str, file: str, source: str) -> dict:
    """What would be made for `file` like `source`: {source, cards: [{card, langs, highres}], videos: [{kind, fmts,
    langs, res}], skipped: [{what: "card" | "video", id, why}], notes: [..], files: how many files}."""
    data = post._data()
    t, old = post._find(data, key, source)
    post._find(data, key, file)
    r = recipe(post.stem_of(t, old))
    st = post.page_state(key, file)
    skipped, cards = [], []
    for c in r["cards"]:
        why = _card_off(c["card"], st)
        if why:
            skipped.append({"what": "card", "id": c["card"], "why": why})
        else:
            cards.append(c)
    videos = []
    if r["videos"]:
        f = post.facts(key, file)
        make = _make()
        try:
            ast = make._asteroid(f) if make and f["frame"] and any(v["kind"] == "asteroid" for v in r["videos"]) else None
        except Exception:      # noqa: BLE001 - the look is only a check: the render says it again if it can't
            ast = None
        for v in r["videos"]:
            why = "needs OpenCV (pip install -r requirements.txt)" if make is None else _video_off(v["kind"], f, ast)
            if why:
                skipped.append({"what": "video", "id": v["kind"], "why": why})
            else:
                videos.append(v)
    files = sum(len(c["langs"]) * (2 if c["highres"] else 1) for c in cards) + sum(len(v["fmts"]) * len(v["langs"]) for v in videos)
    return {"source": source, "cards": cards, "videos": videos, "skipped": skipped, "files": files,
            "notes": _crop(key, file, source)[2]}


# ---------- the crop and the words ----------

def _crop(key: str, file: str, source: str) -> tuple[list[float] | None, float | None, list[str]]:
    """The old crop's centre and zoom on the new picture, by the sky: (focus, zoom, notes), or (None, None, notes)
    when the crop is to stay as the old picture had it (a crop target, or a picture that isn't plate-solved)."""
    from ..library import crops, platesolve

    data = post._data()
    t, new = post._find(data, key, file)
    _, old = post._find(data, key, source)
    saved = post._saved(post.stem_of(t, old))
    if t.get("crop") or not saved.get("focus") or new["kind"] != "final" or old["kind"] != "final":
        return None, None, []
    if float(saved.get("zoom") or 1.0) <= WHOLE_PHOTO:            # the whole photo stays the whole photo, whatever sky it holds
        return None, None, []
    a, b = (platesolve.load(crops._frame_path(v["path"])) for v in (old, new))
    if a is None or b is None:
        return None, None, [f"Not plate-solved, so the crop is kept as it was on {old['file']}: check it in the Crop tab."]
    notes = []
    fx, fy = saved["focus"]
    ra, dec = platesolve.image_to_sky(a, fx * a["width"] - 0.5, fy * a["height"] - 0.5)       # pixel centres at whole numbers
    x, y = platesolve.sky_to_image(b, ra, dec)
    focus = [min(max((float(x[0]) + 0.5) / b["width"], 0.0), 1.0), min(max((float(y[0]) + 0.5) / b["height"], 0.0), 1.0)]
    cw, ch = card_size(saved.get("aspect"))
    cover = lambda s: max(cw / s["width"], ch / s["height"]) / s["scale_arcsec"]        # card px per arcsec at zoom 1
    zoom = min(ZOOM_MAX, max(1.0, float(saved.get("zoom") or 1.0) * cover(a) / cover(b)))
    turn = abs((a["north_deg"] - b["north_deg"] + 180) % 360 - 180)
    if turn > SAME_TURN_DEG:
        notes.append(f"{new['file']} is turned {turn:.0f}° from {old['file']}: the crop keeps the same centre and field, not the turn.")
    return focus, round(zoom, 2), notes


def carry_edits(key: str, file: str, source: str) -> dict:
    """The panel's choices for the new image: its own, with what the old image's last render kept (the words, the
    shape, the objects ringed, the tour) and the old crop moved onto the new picture."""
    t, old = post._find(post._data(), key, source)
    st = post.page_state(key, file)
    edits = dict(st["edits"])
    saved = post._saved(post.stem_of(t, old))
    if not saved:
        return edits
    for k in ("description", "description_es", "light_text", "light_text_es", "ladder", "aspect", "software",
              "capture_time", "tour"):
        if saved.get(k) is not None:
            edits[k] = saved[k]
    focus, zoom, _ = _crop(key, file, source)
    if focus:
        edits.update(focus=focus, zoom=zoom)
    elif saved.get("focus"):                 # kept as it was: a crop target's, the whole photo, or a picture not solved
        edits.update(focus=list(saved["focus"]), zoom=saved.get("zoom") or edits["zoom"])
    if st["frame"] is not None and saved.get("frame_labels"):
        here = {o["key"] for o in st["frame"]}
        kept = [o["key"] for o in saved["frame_labels"] if o["key"] in here]
        if kept:
            edits["frame_labels"] = kept
            edits["frame_stars"] = saved.get("frame_stars") is not None
    return edits


# ---------- start it ----------

def _opening(kind: str, tour: dict) -> tuple[str, str]:
    """(opening, style) of a video kind. The names don't say a tour's start or a zoom's way: the saved tour does."""
    had = (tour or {}).get("opening")
    return {"tour": (had if had in ("pullback", "dive") else "pullback", "card"),
            "zoom": (had if had in ("zoomin", "zoomout") else "zoomin", "card"),
            "hr": ("hr", "card"), "hrclean": ("hr", "clean"), "hrsort": ("hr", "sort")}.get(kind, (kind, "card"))


def start(key: str, file: str, source: str, base_url: str | None = None) -> dict:
    """Make for `file` what `source` has: the cards now, the videos queued behind whatever is rendering.
    Returns {"plan": plan, "cards": the cards job or None, "video": the video job or None}."""
    from . import job

    p = plan(key, file, source)
    if not p["cards"] and not p["videos"]:
        raise PostError("Nothing of that set can be made for this picture" + (f" ({'; '.join(p['skipped'])})." if p["skipped"] else "."))
    if p["cards"] and job.status().get("running"):
        raise PostError("Cards are already being rendered: start this when they are done.")
    edits = carry_edits(key, file, source)
    f = post.facts(key, file)
    post.write_session(f, post.session_for(f, edits))        # the videos and the cards both find it there
    tour = edits.get("tour") or {}
    out = {"plan": p, "cards": None, "video": None}
    if p["cards"]:
        langs = sorted({l for c in p["cards"] for l in c["langs"]})
        out["cards"] = job.start(key, file, [c["card"] for c in p["cards"]], langs, any(c["highres"] for c in p["cards"]),
                                 edits, base_url=base_url)
    if p["videos"]:
        from ..video import job as video_job
        # a tour visits the stops the old one did (those this picture has too), else the ones Plate solving shows
        stops = list(tour.get("stops") or []) or (_make().page_state(key, file)["stops"] if any(v["kind"] == "tour" for v in p["videos"]) else [])
        for v in p["videos"]:
            opening, style = _opening(v["kind"], tour)
            out["video"] = video_job.start(
                key, file, stops, v["fmts"], v["langs"], False, opening, v["res"],
                str(tour.get("stars") or "keep"), int(tour.get("fps") or 0) or None, float(tour.get("end") or 0), style,
                str(tour.get("hrstars") or "real"), float(tour.get("speed") or 1.0), tour.get("tmclean") is not False,
                hr3d=tour.get("hr3d"))
    return out

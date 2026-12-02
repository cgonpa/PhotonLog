"""PhotonLog on the phone, to look at only: the page's library (targets, their processed images in order, the facts,
the cards and the videos, the stats) as the phone's viewer shows it, served straight from this PC by web/share.py.

Everything is made on this PC (the scan, plate solving, Gaia, the renders); collect() gathers what there is to see:

    index.html, phone.css, phone.js     the viewer (photonlog/web/phone/)
    solver.css, solver.js               plate solving to look at, from each solved image's script in media/
                                        (web/phone_solve.py)
    data.js                             the library as `self.PHOTONLOG = {...}`
    manifest.webmanifest, icons/        what puts it on the home screen
    media/                              each image's thumbnail and large copy, the cards' PNGs and the videos, and
                                        a 3-D scene where the PC has one (web/phone_solve.py scene3d)
    stars3d.js, vendor/three.module.min.js   the PC page's 3-D view of a photo's stars, as it is
    solar.html, solar.css, universe.css the Solar System view (web/static/solar.*), when an asteroid has an orbit (or
    solar.bundle.js, solar-data.js      you shot the Sun, the Moon or a planet): three.js and the view as one plain
                                        script, and its data (the asteroids, their orbits, the main belt)

Only the versions worth seeing: the processed images (and a shown crop's), not the onboard stacks unless a target
has nothing else, and no starless or labelled copies unless asked (the scan leaves those out; asked, they are
looked up beside their image).
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import threading
import time
from pathlib import Path

from ..core.paths import CACHE_DIR

APP_DIR = Path(__file__).resolve().parent / "phone"
APP_FILES = ("index.html", "phone.css", "phone.js", "solver.css", "solver.js")
STATIC_DIR = Path(__file__).resolve().parent / "static"
SOLAR_FILES = ("solar.html", "solar.css", "universe.css", "solar.bundle.js", "solar-data.js")
S3D_FILES = ("stars3d.js", "vendor/three.module.min.js")      # web/static/'s, as they are, for "Look in 3D"
COPY_WORDS = ("starless", "nostars", "labelled", "labeled", "annotated", "annotations")    # names.VARIANTS
LARGE_PX = 2400           # the long side of a starless or labelled copy, as the scan's large copies
MID_PX = 1600             # the long side of the picture on a target's page (a phone's width at 3× pixels); the
                          # large copy only full screen, about half the bytes on the page


class PhoneError(ValueError):
    """Something the page should say in plain words."""


def _copies(v: dict) -> list[tuple[str, Path]]:
    """The starless and labelled copies saved beside a processed image: [(what, path)]."""
    from ..library import crops

    if not v.get("path"):
        return []
    p = crops._frame_path(v["path"])
    if not p.parent.is_dir():
        return []
    out = []
    for c in sorted(p.parent.iterdir()):
        rest = c.stem[len(p.stem):].lstrip("_- ").lower() if c.stem.lower().startswith(p.stem.lower()) else ""
        if c != p and c.suffix.lower() in (".jpg", ".jpeg", ".png") and rest in COPY_WORDS:
            out.append(("Without the stars" if rest in ("starless", "nostars") else "Labelled", c))
    return out


def _worth(t: dict) -> list[dict]:
    """A target's versions worth seeing on the phone: its processed images (a crop's are its crops), else its photos,
    else its newest onboard stack."""
    vs = t.get("versions") or []
    keep = [v for v in vs if v["kind"] in ("final", "crop")]
    if not keep:
        keep = [v for v in vs if v["kind"] == "photo"]
    if not keep:
        keep = sorted((v for v in vs if v["kind"] == "stack"), key=lambda v: v["date"])[-1:]
    return keep


def _cards_and_videos(t: dict, v: dict, with_videos: bool) -> tuple[list[tuple[Path, dict]], list[tuple[Path, dict]]]:
    """The cards rendered for an image (no 3× copies) and its finished videos (no drafts; the 1080 one when a
    1440 one is there too), each with its record (post.rendered's card and lang; make.rendered's kind, fmt, lang)."""
    from ..cards import post

    folder_ = post.POST_DIR / post.stem_of(t, v)
    if not folder_.is_dir():
        return [], []
    cards = [(folder_ / r["name"], r) for r in post.rendered(folder_.name) if r["scale"] == 1]
    videos = []
    if with_videos:
        from ..video import make

        made = [x for x in make.rendered(folder_.name) if not x["draft"]]
        seen = set()
        for x in sorted(made, key=lambda x: x["res"]):
            k = (x["kind"], x["fmt"], x["lang"])
            if k not in seen:
                seen.add(k)
                videos.append((folder_ / x["name"], x))
    return cards, videos


# a video's name on the phone, by its kind (video/make.py KINDS), as the page's video panel names them
VIDEO_WHAT = {"tour": "Tour", "zoom": "Zoom", "fly": "3D fly-in", "flyorbit": "3D fly-in + orbit", "flyout": "3D fly-out",
              "orbit": "3D orbit", "hr": "HR diagram card",
              "hrclean": "HR diagram", "time": "Time machine", "asteroid": "Asteroid",
              "stack": "Stacking"}
FORMAT_WHAT = {"reel": "Reel", "feed34": "Feed 3:4", "feed": "Feed 4:5"}
POSTER_AT = 3.0           # s into a video for its still (the openings fade in from the photo)
POSTER_PX = 360           # the still's width: a tile in the phone's strip, at 3× pixels


def _poster(src: Path) -> Path | None:
    """One frame of a video for its tile, made once with ffmpeg into cache/phone/ (None without ffmpeg)."""
    from ..video import encode, make

    tmp = CACHE_DIR / "phone" / _name(src, ".poster.jpg")
    if tmp.exists() and tmp.stat().st_mtime >= src.stat().st_mtime:
        return tmp
    try:
        ffmpeg = encode.find_ffmpeg(make._ffmpeg_config())
    except encode.VideoError:
        return None
    tmp.parent.mkdir(parents=True, exist_ok=True)
    for at in (POSTER_AT, 0):                  # a video shorter than POSTER_AT: its first frame
        try:
            subprocess.run([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-ss", str(at), "-i", str(src),
                            "-frames:v", "1", "-vf", f"scale={POSTER_PX}:-2", "-q:v", "4", str(tmp)],
                           capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            return None
        if tmp.exists() and tmp.stat().st_mtime >= src.stat().st_mtime:
            return tmp
    return None


def _video_tiles(videos: list[tuple[Path, dict]], add) -> list[dict]:
    """An image's videos as the phone's tiles: one per kind and shape, its languages side by side (English first),
    each with a still and a short name."""
    groups: dict[tuple, list] = {}
    for p, x in videos:
        groups.setdefault((x["kind"], x["fmt"]), []).append((p, x))
    fmts = {}
    for kind, fmt in groups:
        fmts.setdefault(kind, set()).add(fmt)
    out = []
    for (kind, fmt), items in groups.items():
        items.sort(key=lambda px: px[1]["lang"] != "en")
        poster = _poster(items[0][0])
        what = VIDEO_WHAT.get(kind, kind.capitalize())
        out.append({"what": f"{what} · {FORMAT_WHAT.get(fmt, fmt)}" if len(fmts[kind]) > 1 else what, "fmt": fmt,
                    "poster": add(poster, ".jpg") if poster else None,
                    "langs": [{"lang": x["lang"], "src": add(p), "info": x.get("info", "")} for p, x in items],
                    "names": [p.name for p, _ in items]})       # what Delete on the live share asks to remove
    return out


def _sky_ok(v: dict) -> bool:
    """A version other telescopes' pictures go with: a plate-solved processed image, or a crop (cut from a solved one)."""
    return v["kind"] in ("final", "crop") and bool(v.get("solved", v["kind"] == "crop"))


_fill_lock = threading.Lock()
_fill = {"thread": None, "at": 0.0}
FILL_EVERY_S = 15 * 60    # the live share looks for missing ones at most this often (CDS down: not every refresh)


def fill_survey(log=print) -> dict:
    """Fetch the other telescopes' pictures (the sky survey, the Legacy Surveys, Hubble or Webb) of every image and crop
    the phone shows that the PC page hasn't fetched yet, the hero of each target first; what was fetched once is kept
    (library/survey.py), so a second run only looks. A source CDS can't reach is left out for the rest of the run (one
    wait for its timeout, not one per image), to try again next time. Returns {"fetched": versions that got a picture,
    "unreachable": bool}."""
    from ..library import survey

    data_path = CACHE_DIR / "data.json"
    if not data_path.exists():
        return {"fetched": 0, "unreachable": False}
    data = json.loads(data_path.read_text(encoding="utf-8"))
    todo = []
    for t in _shown(data):
        hero = (t.get("hero") or {}).get("file")
        vs = sorted((v for v in _worth(t) if _sky_ok(v)), key=lambda v: v["file"] != hero)
        todo += [(t, v) for v in vs]
    fetched = 0
    live = [survey.for_version, survey.legacy_for_version, survey.deep_for_version]
    with _fill_lock:
        for t, v in todo:
            if not live:
                break
            try:
                before = survey.known_for_version(t["key"], v["file"])
            except Exception:  # noqa: BLE001 - not solved after all, or rescanned since: nothing to fetch
                continue
            have = {p["survey"] for p in before["pictures"]}
            for fetch in list(live):
                try:
                    fetch(t["key"], v["file"])
                except survey.SurveyError as e:
                    if "Couldn't reach" in str(e):   # that service is down: the rest of this run without it
                        log(f"phone: other telescopes' pictures: {e} Trying again next time.")
                        live.remove(fetch)
                except Exception as e:  # noqa: BLE001 - one picture that fails doesn't stop the rest
                    log(f"phone: other telescopes' pictures of {t['name']} ({v['file']}): {e}")
            after = survey.known_for_version(t["key"], v["file"])
            if {p["survey"] for p in after["pictures"]} - have or (after["closeup"] and not before["closeup"]):
                fetched += 1
                log(f"phone: other telescopes' pictures of {t['name']} ({v['file']}) fetched")
    return {"fetched": fetched, "unreachable": len(live) < 3}


def fill_in_background() -> None:
    """fill_survey in a thread of its own, for the live share (its next refresh shows what came in); at most every
    FILL_EVERY_S, never two at once."""
    th = _fill["thread"]
    if (th and th.is_alive()) or time.time() - _fill["at"] < FILL_EVERY_S:
        return
    _fill["at"] = time.time()
    _fill["thread"] = threading.Thread(target=fill_survey, kwargs={"log": lambda s: None}, name="phone-survey",
                                       daemon=True)
    _fill["thread"].start()


def _shown(data: dict) -> list[dict]:
    """The targets on the phone: every one but the crops not marked shown."""
    return [t for t in data["targets"] if not t.get("crop") or t["crop"].get("visibility") == "show"]


def _survey(t: dict, v: dict, add) -> dict | None:
    """Other telescopes' pictures of a processed image or a crop, the ones on this PC (the page's, or fill_survey's;
    nothing is fetched here): {"pictures": [{what, src, credit, note}], "closeup": {object, mine, theirs: {…}}}, or None."""
    from ..library import survey

    if not _sky_ok(v):
        return None
    try:
        k = survey.known_for_version(t["key"], v["file"])
    except Exception:  # noqa: BLE001 - not solved, not scanned: no row on the phone
        return None
    pic = lambda p: {"what": p["survey"], "src": add(survey.SURVEY_DIR / p["file"]), "credit": p["credit"],
                     "note": p.get("note") or ""}
    c = k["closeup"]
    out = {"pictures": [pic(p) for p in k["pictures"]],
           "closeup": c and {"object": c["object"], "mine": add(survey.SURVEY_DIR / c["photo"]["file"]),
                             "theirs": pic(c["picture"])}}
    return out if out["pictures"] or out["closeup"] else None


def _name(src: Path, suffix: str = "") -> str:
    """A file's name in the export: short, unique, the same every time for the same source."""
    h = hashlib.sha1(str(src.resolve()).encode("utf-8")).hexdigest()[:12]
    return f"{h}{suffix or src.suffix.lower()}"


def collect(with_copies: bool = False, with_videos: bool = True, log=print) -> dict:
    """What the phone's copy holds, nothing written: {library, files, solar, counts}. `files` maps each media path of
    the copy to its source on this PC; `solar` maps the Solar System view's files to their text (or a source path),
    None without an asteroid with an orbit. The share (web/share.py) serves it as it is."""
    from PIL import Image, ImageOps

    data_path = CACHE_DIR / "data.json"
    if not data_path.exists():
        raise PhoneError("Nothing scanned yet: press Rescan first.")
    data = json.loads(data_path.read_text(encoding="utf-8"))
    want: dict[str, Path] = {}                 # copy path -> source

    def add(src: Path, suffix: str = "") -> str:
        rel = f"media/{_name(src, suffix)}"
        want[rel] = src
        return rel

    def put(rel: str, src: Path) -> str:      # a file under a name chosen for it (a 3-D scene's three)
        want[rel] = src
        return rel

    def media(rel: str | None) -> str | None:  # the scan's own copies (media/…_card.jpg, …_large.jpg)
        if not rel:
            return None
        src = CACHE_DIR / rel
        return add(src) if src.is_file() else None

    def resized(src: Path) -> str:              # a starless or labelled copy at the large copies' size
        rel = f"media/{_name(src, '.jpg')}"
        tmp = CACHE_DIR / "phone" / Path(rel).name
        if not tmp.exists() or tmp.stat().st_mtime < src.stat().st_mtime:
            tmp.parent.mkdir(parents=True, exist_ok=True)
            with Image.open(src) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((LARGE_PX, LARGE_PX), Image.Resampling.LANCZOS)
                im.save(tmp, "JPEG", quality=88)
        want[rel] = tmp
        return rel

    def mid(rel: str | None) -> str | None:     # the scan's large copy at MID_PX, made once into cache/phone/
        src = CACHE_DIR / rel if rel else None
        if not src or not src.is_file():
            return None
        tmp = CACHE_DIR / "phone" / _name(src, ".mid.jpg")
        if not tmp.exists() or tmp.stat().st_mtime < src.stat().st_mtime:
            with Image.open(src) as im:
                if max(im.size) <= MID_PX:      # small already: the page shows the large copy itself
                    return media(rel)
                tmp.parent.mkdir(parents=True, exist_ok=True)
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((MID_PX, MID_PX), Image.Resampling.LANCZOS)
                im.save(tmp, "JPEG", quality=86)
        return add(tmp, ".jpg")

    shown = _shown(data)
    nights = {}
    for s in data["sessions"]:
        nights.setdefault(s["target"], []).append(s)
    targets, n_img, n_cards, n_vid = [], 0, 0, 0
    # plate solving to look at, for each solved image: its own script in media/ (web/phone_solve.py)
    from ..library import crops
    from ..library.build import load_config
    from . import phone_solve
    own, cfg = crops.own_targets(x for x in data["targets"] if not x.get("crop")), load_config()
    for t in shown:
        versions = []
        for v in sorted(_worth(t), key=lambda v: (v["date"], v.get("made", "")), reverse=True):
            cards, videos = _cards_and_videos(t, v, with_videos) if v["kind"] in ("final", "crop") else ([], [])
            item = {"kind": v["kind"], "date": v["date"], "detail": v.get("detail") or v["file"], "file": v["file"],
                    "frames": v.get("frames"), "hours": v.get("hours"), "nights": v.get("nights"),
                    "card": media(v.get("card")), "mid": mid(v.get("large")), "large": media(v.get("large")),
                    # each card with its kind and language: the phone shows one language, the other's own cards too
                    "cards": [{"src": add(p), "card": r["card"], "lang": r["lang"]} for p, r in cards],
                    "videos": _video_tiles(videos, add),
                    "solve": phone_solve.of_version(t, v, own, cfg, add, log, put),
                    "survey": _survey(t, v, add),
                    "copies": [{"what": what, "large": resized(p)} for what, p in _copies(v)]
                    if with_copies and v["kind"] == "final" else []}
            if not item["large"]:
                continue
            n_img += 1 + len(item["copies"])
            n_cards += len(item["cards"])
            n_vid += sum(len(x["langs"]) for x in item["videos"])
            versions.append(item)
        if not versions:
            continue
        rows = nights.get((t.get("crop") or {}).get("parent") or t["key"], [])
        # a crop's hero is its cut from the frame (config/crops.yaml), as the PC page opens it; its hero has no file
        hero = (t.get("hero") or {}).get("file") or ((t.get("crop") or {}).get("frame") or {}).get("file")
        # the hero leads (the page opens on it), the rest newest first; ★ only on one picked in the page
        versions.sort(key=lambda x: x["file"] != hero)
        for x in versions:
            x["star"] = bool(x["file"] == hero and (t.get("hero") or {}).get("picked"))
        targets.append({
            **{k: t.get(k) for k in ("key", "id", "name", "detail", "category", "constellation", "distance",
                                     "magnitude", "size", "fact")},
            "parent": (t.get("crop") or {}).get("parent"),
            "hero": next((x for x in versions if x["file"] == hero), versions[0])["card"],
            "hours": round(sum(s["seconds"] for s in rows) / 3600, 2), "nights": len({s["date"] for s in rows}),
            "last": max([s["date"] for s in rows] + [x["date"] for x in versions]),
            "versions": versions,
        })
    targets.sort(key=lambda t: t["last"], reverse=True)
    line, solar = _solar(media, add if with_videos else None, log)
    meta = data.get("meta") or {}
    library = {"title": meta.get("title") or "PhotonLog", "eyebrow": meta.get("eyebrow") or "",
               "exported": time.strftime("%Y-%m-%dT%H:%M"), "targets": targets, "solar": line,
               "stats": _stats(data, shown)}
    return {"library": library, "files": want, "solar": solar,
            "counts": {"targets": len(targets), "images": n_img, "cards": n_cards, "videos": n_vid}}


def _stats(data: dict, shown: list[dict]) -> dict:
    """What the phone's Stats page counts, as the PC's Stats tab does (web/static/app.js renderStats, all years and
    filters): every session as [target, date, seconds, frames, site, telescope, [[filter, seconds]], [[exposure s,
    frames]]], the sites, and the targets: the ones with nights and the shown crops (for the distance records; they
    have no hours of their own)."""
    rows = [[s["target"], s["date"], s.get("seconds") or 0, s.get("frames") or 0, s.get("site"), s.get("telescope"),
             [[f["name"], f["seconds"]] for f in s.get("filters") or []],
             [[e["exp"], e["frames"]] for e in s.get("exposures") or [] if e.get("exp")]] for s in data["sessions"]]
    keys = {r[0] for r in rows}
    keys |= {t["key"] for t in shown if t.get("crop") and t["crop"].get("parent") in keys}
    targets = {t["key"]: {**{k: t.get(k) for k in ("name", "id", "category", "distance", "distance_ly", "size",
                                                   "magnitude")},
                          "from": (t.get("crop") or {}).get("parent_name")}
               for t in data["targets"] if t["key"] in keys}
    sites = {k: {"name": v.get("name") or k, "bortle": v.get("bortle")} for k, v in (data.get("sites") or {}).items()}
    return {"sessions": rows, "targets": targets, "sites": sites}


def data_js(library: dict) -> str:
    return "self.PHOTONLOG = " + json.dumps(library, ensure_ascii=False, separators=(",", ":")) + ";\n"


def manifest(library: dict) -> str:
    return json.dumps({
        "name": library["title"], "short_name": "PhotonLog", "start_url": "./", "scope": "./",
        "display": "standalone", "background_color": "#07090b", "theme_color": "#07090b",
        "icons": [{"src": f"icons/icon-{n}.png", "sizes": f"{n}x{n}", "type": "image/png", "purpose": "any maskable"}
                  for n in (192, 512)]}, indent=1)


def _solar(media, add=None, log=print) -> tuple[str | None, dict | None]:
    """The Solar System view, for the phone: its page as it is, its data written into solar-data.js, and three.js and
    solar.js joined into one plain script (a page opened from a folder can't load modules or fetch). The asteroid
    videos come along through add (the same media/ files as the image's tiles), or are left out without it. Returns
    the line under its link on the phone and {file: text or source path}, or (None, None) when no asteroid has an
    orbit yet and nothing of the Sun, the Moon or a planet was shot."""
    from ..cards import post
    from ..library import asteroids, orbits

    try:
        page = orbits.page()
    except (OSError, ValueError, asteroids.AsteroidError) as e:
        log(f"phone: no Solar System view ({e})")
        page = {"bodies": []}
    mine = [b for b in page["bodies"] if b.get("orbit")]
    if not mine and not page.get("own"):
        return None, None
    for o in page.get("own") or []:                 # your Sun, Moon and planets: their large copies
        for x in o["shots"]:
            x["src"] = media(x["src"])
    for b in mine:
        for c in b["caught"]:
            if c.get("photo"):
                c["photo"]["src"] = media(c["photo"]["src"])
            c["videos"] = [{"fmt": x["fmt"], "lang": x["lang"], "src": add(post.POST_DIR / x["file"])}
                           for x in c.get("videos") or []] if add else []
    try:
        belt = orbits.belt()
    except asteroids.AsteroidError as e:
        log(f"phone: the main belt left out ({e})")
        belt = None
    kept = {"api/solar": {"ok": True, **page}, **({"api/solar/belt": {"ok": True, **belt}} if belt else {})}
    files: dict[str, str | Path] = {
        "solar-data.js": f"self.PHOTONLOG_SOLAR = {json.dumps(kept, ensure_ascii=False, separators=(',', ':'))};\n"}

    # three.js: its closing export{a as B,…} becomes self.THREE = {B: a, …}, the whole in a function of its own
    three = (STATIC_DIR / "vendor" / "three.module.min.js").read_text(encoding="utf-8")
    m = re.search(r"export\s*\{([^}]*)\}\s*;?\s*$", three)
    if not m:
        raise PhoneError("three.js isn't in the form the phone copy expects.")
    pairs = [x.split(" as ") if " as " in x else (x, x) for x in m.group(1).split(",")]
    names = ",".join(f"{b.strip()}:{a.strip()}" for a, b in pairs)
    view = (STATIC_DIR / "solar.js").read_text(encoding="utf-8")
    load = 'const THREE = await import("./vendor/three.module.min.js").catch(() => null);'
    if load not in view:
        raise PhoneError("solar.js no longer loads three.js the way the phone copy expects.")
    view = view.replace(load, "const THREE = self.THREE || null;")
    files["solar.bundle.js"] = ("// three.js r170 (MIT, mrdoob/three.js) and PhotonLog's Solar System view, joined by "
                                "photonlog/web/phone.py\n"
                                f"(() => {{\n{three[:m.start()]}\nself.THREE = {{{names}}};\n}})();\n"
                                f"(async () => {{\n{view}\n}})();\n")

    html = (STATIC_DIR / "solar.html").read_text(encoding="utf-8")
    html = html.replace('<script type="module" src="solar.js"></script>',
                        '<script src="solar-data.js"></script>\n  <script src="solar.bundle.js"></script>')
    html = html.replace('title="Back to the imaging database"', 'title="Back to the library"') \
               .replace("<span>Imaging database</span>", "<span>Library</span>")
    files["solar.html"] = html
    files["solar.css"] = STATIC_DIR / "solar.css"
    css = (STATIC_DIR / "universe.css").read_text(encoding="utf-8")        # its fonts come from the PC's server
    files["universe.css"] = re.sub(r"(?m)^@font-face.*\n", "", css)
    seen = [b for b in mine if b.get("seen") in ("yes", "faint")]
    n = len(seen) or len(mine)
    own = [o["name"] if o["body"] not in ("sun", "moon") else f"the {o['name']}" for o in page.get("own") or []]
    own_words = f"{', '.join(own[:-1])} and {own[-1]}" if len(own) > 1 else "".join(own)
    if not n:
        return f"{own_words[0].upper()}{own_words[1:]} as you shot them, where they were those nights", files
    line = f"{n} asteroid{'s' if n != 1 else ''} your subs caught, on {'their' if n != 1 else 'its'} orbits"
    return f"{line}, and {own_words} as you shot them" if own else line, files


def icons() -> Path:
    """The folder of the home-screen icons, drawn once into the cache (for the live share)."""
    d = CACHE_DIR / "phone" / "icons"
    d.parent.mkdir(parents=True, exist_ok=True)
    _icons(d)
    return d


def _icons(folder_: Path) -> None:
    """The home-screen icons: the page's mark (a ring, a dot, the crosshair) on near-black, drawn once."""
    from PIL import Image, ImageDraw

    folder_.mkdir(exist_ok=True)
    for n in (192, 512):
        p = folder_ / f"icon-{n}.png"
        if p.exists():
            continue
        k = n / 32
        im = Image.new("RGB", (n, n), (7, 9, 11))
        d = ImageDraw.Draw(im)
        c, r = n / 2, 7.5 * k          # inside the maskable safe zone
        d.ellipse((c - r, c - r, c + r, c + r), outline=(196, 123, 116), width=max(2, round(1.6 * k)))
        d.ellipse((c - 2.4 * k, c - 2.4 * k, c + 2.4 * k, c + 2.4 * k), fill=(232, 228, 220))
        w = max(1, round(1.2 * k))
        for a, b in (((c, 4 * k), (c, 8 * k)), ((c, n - 8 * k), (c, n - 4 * k)),
                     ((4 * k, c), (8 * k, c)), ((n - 8 * k, c), (n - 4 * k, c))):
            d.line((a, b), fill=(142, 150, 152), width=w)
        im.save(p)

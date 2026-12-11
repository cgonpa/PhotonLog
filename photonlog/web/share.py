"""PhotonLog on the phone, from this PC: the phone's viewer (web/phone/) served live on the network, so a phone on the
home Wi-Fi, or anywhere through a VPN into it (WireGuard, Tailscale), opens the library straight from here.

The library as phone.collect gathers it, built on the fly and rebuilt at most every REFRESH_S seconds, so it is
always what the PC has now and nothing is copied. Look-only, with one exception: a server of its own on
its own port (8770 unless `share_port` in config/library.yaml says otherwise) that answers GET for the copy's files
and, live only, the Universe view (its page marked look-only, the library's data and pictures); the one thing the
phone may ask is to render an image's cards or video on this PC, as last set up in the page (api/render), to
move one of them to the PC's Recycle Bin or Trash (api/delete), or to turn a processed picture for good (api/rotate,
as the PC viewer's Keep turn). The
PhotonLog page and its API stay on 127.0.0.1. It needs PhotonLog running: there is no offline copy.

Only a phone that has the share's key gets in (CWE-306): the QR code and the address the PC shows carry it
(?k=…), and the first visit keeps it in a cookie, so the phone needs it only once. Anyone else on the network gets a
page that says to scan the code. The key is random, kept in cache/share_key.txt; New key (in the Phone popover)
makes another, and every phone then needs the new code.

On or off is `phone_share` in config/library.yaml, written by the Phone popover's Share button; when on, it starts
with PhotonLog every time.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import json
import mimetypes
import os
import re
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

from . import guard, phone
from ..core.paths import CACHE_DIR, ROOT
from ..core.platform import TRASH
from ..library import media
from ..library.build import DATA_PATH

DEFAULT_PORT = 8770
REFRESH_S = 20
SOLAR = set(phone.SOLAR_FILES)
# the Universe view's files served as the PC page has them (web/static/); universe.html is served look-only
UNIVERSE_FILES = {"universe.js", "nightsky.js", "universe.css", "lightbox.js", "lightbox.css",
                  "vendor/three.module.min.js", "vendor/sky.json", "vendor/milkyway.png", "vendor/cosmicweb.json"}

KEY_PATH = CACHE_DIR / "share_key.txt"
COOKIE = "photonlog_key"
KEY_DAYS = 400                  # how long a phone keeps the key (the most browsers allow a cookie)
_lock = threading.Lock()
_state: dict = {"server": None, "error": None, "page": None, "asked": False}
_copy: dict = {"at": 0.0, "c": None}


def _config() -> dict:
    from ..library.build import load_config
    return load_config()


def port() -> int:
    try:
        return int(_config().get("share_port") or DEFAULT_PORT)
    except (TypeError, ValueError):
        return DEFAULT_PORT


def key() -> str:
    """The share's key: made the first time, kept in cache/share_key.txt."""
    try:
        k = KEY_PATH.read_text(encoding="utf-8").strip()
        if len(k) >= 20:
            return k
    except OSError:
        pass
    return renew_key()


def renew_key() -> str:
    """A new key: phones that had the old one must scan the code again."""
    k = secrets.token_urlsafe(18)
    KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
    KEY_PATH.write_text(k, encoding="utf-8")
    return k


def enabled() -> bool:
    return bool(_config().get("phone_share"))


def _save(on: bool) -> None:
    """phone_share: true/false in config/library.yaml, the rest of the file (and its comments) left as it is."""
    from ..core import safewrite
    from ..library.build import CONFIG_PATH

    with safewrite.CONFIG_LOCK:          # Settings' Save writes this file too: one change at a time
        text = safewrite.read_text(CONFIG_PATH) if CONFIG_PATH.exists() else ""
        line = f"phone_share: {'true' if on else 'false'}"
        if re.search(r"(?m)^phone_share:.*$", text):
            text = re.sub(r"(?m)^phone_share:.*$", line, text)
        else:
            text = text.rstrip("\n") + ("\n\n# The phone viewer served live on your network (Phone → Share on my network): "
                                        f"on or off; its port is share_port ({DEFAULT_PORT} unless set).\n{line}\n")
        safewrite.write_text(CONFIG_PATH, text)


def copy() -> dict:
    """The phone's copy as it is now: rebuilt when older than REFRESH_S, else the last one (also when a rebuild fails,
    e.g. while a scan rewrites data.json). Other telescopes' pictures the PC page hasn't fetched are fetched meanwhile,
    in the background (phone.fill_in_background): a later rebuild shows them."""
    with _lock:
        if _copy["c"] is None or time.time() - _copy["at"] > REFRESH_S:
            phone.fill_in_background()
            try:
                _copy["c"] = phone.collect(with_copies=False, with_videos=True, log=lambda s: None)
            except (phone.PhoneError, OSError, ValueError):
                if _copy["c"] is None:
                    raise
            _copy["at"] = time.time()
        return _copy["c"]


def _universe_html() -> str:
    """The Universe page as the PC has it, marked look-only (universe.js then leaves out the wishlist, the distances,
    the online lookup and the export), its back link to the phone's library."""
    html = (phone.STATIC_DIR / "universe.html").read_text(encoding="utf-8")
    return html.replace('<html lang="en">', '<html lang="en" class="look-only">', 1) \
               .replace('title="Back to the imaging database"', 'title="Back to the library"') \
               .replace("<span>Imaging database</span>", "<span>Library</span>") \
               .replace('placeholder="Find or add a target…"', 'placeholder="Find a target…"')


def _cache_media(name: str) -> Path:
    """A picture of the library's cache (cache/media/, as the PC page's /media/): a card or large copy, or a full one
    made on demand for zooming in."""
    folder = CACHE_DIR / "media"
    if name.endswith("_full.jpg"):
        return media.full_file(folder, name) or folder / "__not_here__"
    return folder / name


NEEDS_DISTANCE = {"light", "ladder", "galaxy", "galaxy3d", "milkyway", "glass_galaxy", "glass_galaxy3d", "glass_milkyway"}
DEFAULT_CARDS = ["glass_cover", "glass_frame", "glass_session", "object", "light", "galaxy"]
_cards_queue: list[dict] = []           # card renders asked for from the phone while one is going on


def _image(c: dict, key: str, file: str) -> None:
    if not any(t["key"] == key and any(v["file"] == file for v in t["versions"]) for t in c["library"]["targets"]):
        raise ValueError("Not an image of the library.")


def _options(c: dict, key: str, file: str) -> dict:
    """The phone's Make panel for one image: each card that can or can't be made (and why), the ones made already,
    and the video as last set up in the page (or why there can't be one)."""
    from ..cards import post
    _image(c, key, file)
    st = post.page_state(key, file)

    def off(x: str) -> str:
        return ("Needs a distance, and the catalog has none" if not st["facts"]["distance"] and x in NEEDS_DISTANCE
                else "Plate-solve this image first" if x in ("glass_frame", "glass_stars", "glass_hr") and not st["frame"]
                else "Needs <image>_starless.jpg beside it" if x == "glass_starless" and not st["starless"]
                else "Hubble and Webb have nothing of this field" if x == "glass_compare" and st["compare"] is False
                else "Drawn by the PC page" if x in post.UNIVERSE_CARDS and not _state["page"] else "")
    made = list(dict.fromkeys(r["card"] for r in st["rendered"]))
    out = {"ok": True, "designs": st["designs"], "off": {x: off(x) for d in st["designs"].values() for x in d},
           "made": made, "picked": made or DEFAULT_CARDS}
    try:
        from ..video import make
        v = make.page_state(key, file)
        out["video"] = {k: v[k] for k in ("format", "opening", "res", "fps", "speed", "stars", "style", "hrstars", "tmclean", "orbit")}
        out["video"].update(starless=bool(v["starless"]), asteroid=bool(v["asteroid"]),
                            stops=len(v["stops"]), made=len(v["videos"]))
    except Exception as e:  # noqa: BLE001 - not solved, OpenCV missing: said in the panel
        out["video_off"] = str(e)
    return out


def _cards_next() -> None:
    """Start the card renders waiting, each once none is going on (a thread while the queue isn't empty)."""
    from ..cards import job
    while True:
        time.sleep(2)
        with _lock:
            if not _cards_queue:
                return
            if job.status().get("running"):
                continue
            a = _cards_queue.pop(0)
        try:
            job.start(**a["args"])
        except Exception:  # noqa: BLE001 - the page started one meanwhile: try again
            with _lock:
                _cards_queue.insert(0, a)


def _render(c: dict, body: dict) -> dict:
    """The phone's Make panel: an image's chosen cards, or its video with the chosen settings (its stops as last
    set in the page), in the chosen languages; after the ones already asked for."""
    key, file, what = str(body.get("target") or ""), str(body.get("file") or ""), body.get("what")
    _image(c, key, file)
    langs = [x for x in ("en", "es") if x in (body.get("langs") or [])] or ["en"]
    if what == "cards":
        from ..cards import job, post
        cards = [x for x in body.get("cards") or [] if x in post.SUFFIXES]
        if not cards:
            raise ValueError("Pick a card.")
        args = dict(key=key, file=file, cards=cards, langs=langs, highres=bool(body.get("highres")),
                    edits=post.page_state(key, file)["edits"], base_url=_state["page"])
        with _lock:
            busy = bool(job.status().get("running") or _cards_queue)
            if busy:
                _cards_queue.append({"qid": time.time(), "args": args})
                first = len(_cards_queue) == 1
        if not busy:
            job.start(**args)
        elif first:
            threading.Thread(target=_cards_next, name="phone-cards-queue", daemon=True).start()
    elif what == "video":
        from ..video import job, make
        st, v = make.page_state(key, file), body.get("video") or {}
        fmts = list(make.BOTH) if v.get("format") == "both" else [v.get("format") or st["format"]]
        job.start(key, file, st["stops"], fmts, langs, bool(v.get("draft")), make._opening(v.get("opening")),
                  make._res(v.get("res")), make._stars(v.get("stars")), make._fps(v.get("fps")), st["end"],
                  make._style(v.get("style")), make._hrstars(v.get("hrstars")), make._speed(v.get("speed")),
                  make._tmclean(v.get("tmclean", st["tmclean"])),
                  orbit=make._opening(v.get("opening")) == "fly" and v.get("orbit", st["orbit"]) is True)
    else:
        raise ValueError("Cards or video?")
    _state["asked"] = True
    return _render_status()


def _cancel(body: dict) -> dict:
    """✕ in the phone's queue: a card render waiting, a video waiting, or the video rendering now."""
    qid = body.get("qid")
    if body.get("what") == "cards":
        with _lock:
            _cards_queue[:] = [q for q in _cards_queue if q["qid"] != qid]
    else:
        from ..video import job
        job.cancel(float(qid) if qid is not None else None)
    return _render_status()


def _delete(c: dict, body: dict) -> dict:
    """Delete on the phone: one of an image's cards (every language of it, and its 3× copies) or one of its videos
    (the tile's files: each language, in every size, with its _cover.png; drafts and other choices stay) to the PC's Recycle Bin (the Trash on macOS and Linux). Only files
    the listings find by name, never a path the phone sends. The copy is made again at once, so the phone's next load
    no longer has it."""
    from ..cards import post
    from ..core.platform import move_to_trash
    key, file, what = str(body.get("target") or ""), str(body.get("file") or ""), body.get("what")
    _image(c, key, file)
    stem = post.facts(key, file)["stem"]
    if what == "card":
        names = [r["name"] for r in post.rendered(stem) if r["card"] == body.get("card")]
    elif what == "video":
        from ..video import make
        made = [x for x in make.rendered(stem) if not x["draft"]]
        same = lambda x: (x["kind"], x["fmt"], x["lang"], tuple(x["tags"]))   # noqa: E731 - the video, any size
        shown = {same(x) for x in made if x["name"] in (body.get("names") or [])}
        names = [x["name"] for x in made if same(x) in shown]
        names += [c.name for n in names if (c := post.POST_DIR / stem / (Path(n).stem + "_cover.png")).is_file()]
    else:
        raise ValueError("A card or a video?")
    if not names:
        raise ValueError("Already gone: reload the page.")
    try:
        for n in names:
            move_to_trash(post.POST_DIR / stem / n)
    finally:
        _copy["at"] = 0.0
    return {"ok": True, "deleted": len(names)}


def _rotate(c: dict, body: dict) -> dict:
    """Keep turn on the phone: the same as the PC viewer's (web/server.py _rotate), for an image of the copy.
    The copy is made again at once, so the phone's next load shows it turned."""
    from . import server
    key, file = str(body.get("target") or ""), str(body.get("file") or "")
    _image(c, key, file)
    if not server._build_lock.acquire(blocking=False):
        raise ValueError("The PC is scanning; try again when it's done.")
    try:
        return server._rotate(key, file, int(body.get("turns") or 0))
    finally:
        server._build_lock.release()
        _copy["at"] = 0.0


def _name(key: str) -> str:
    t = next((t for t in ((_copy["c"] or {}).get("library") or {}).get("targets", []) if t["key"] == key), None)
    return t["name"] if t else key


def _vline(x: dict) -> str:
    return " · ".join([x.get("opening", ""), "+".join(x.get("fmts") or []), f"{x.get('res')}p",
                       "/".join(lg.upper() for lg in x.get("langs") or [])] + (["draft"] if x.get("draft") else []))


def _render_status() -> dict:
    """What the PC is rendering and what waits, as the phone's queue; once all is done the copy is made again at
    once, so the new cards and videos show on the next load."""
    from ..cards import job as cards_job
    items = []
    cj = cards_job.status()
    if cj.get("running"):
        items.append({"what": "cards", "name": _name(cj["key"]), "now": True,
                      "line": f"{cj.get('done', 0)} of {cj.get('total', 0)}"})
    elif cj.get("error") and _state["asked"]:
        items.append({"what": "cards", "name": _name(cj.get("key", "")), "line": cj["error"], "error": True})
    with _lock:
        items += [{"what": "cards", "name": _name(q["args"]["key"]), "line": f"{len(q['args']['cards'])} cards · waiting",
                   "qid": q["qid"]} for q in _cards_queue]
    try:
        from ..video import job as video_job
        vj = video_job.status()
    except ImportError:
        vj = {}
    if vj.get("running"):
        pct = round(100 * vj.get("frame", 0) / max(vj.get("total") or 1, 1))
        eta = f" · about {max(1, round(vj['eta'] / 60))} min left" if vj.get("eta") else ""
        items.append({"what": "video", "name": _name(vj["key"]), "now": True,
                      "line": f"{_vline(vj)} · {vj.get('index', 0) + 1} of {vj.get('count', 1)} · {pct}%{eta}"})
    elif (vj.get("last") or {}).get("error") and _state["asked"]:
        items.append({"what": "video", "name": _name(vj["last"].get("key", "")), "line": vj["last"]["error"],
                      "error": True})
    items += [{"what": "video", "name": _name(q["key"]), "line": _vline(q) + " · waiting", "qid": q["qid"]}
              for q in vj.get("queue") or []]
    out = {"ok": True, "items": items, "running": any(not x.get("error") for x in items)}
    if not out["running"] and _state["asked"]:
        _state["asked"] = False
        _copy["at"] = 0.0
        out["done"] = True
    return out


def _same(given: str, want: str) -> bool:
    """given is the key, compared in constant time; as bytes, so a key with any characters is simply wrong (a str
    with non-ASCII characters makes hmac.compare_digest raise)."""
    return hmac.compare_digest(given.encode("utf-8", "surrogatepass"), want.encode("utf-8"))


class ShareHandler(BaseHTTPRequestHandler):
    server_version = "PhotonLog"
    # a connection that sends nothing for this long is closed: a device on the network can't hold the server's
    # threads with connections left open (the key is only checked once a request has arrived)
    timeout = 60

    def _let_in(self, head: bool) -> bool:
        """Whether the request carries the share's key (its cookie, or ?k= from the QR code); else answer it here:
        the QR code's first visit is sent on with the key kept in a cookie, anyone else gets 401."""
        want = key()
        jar = SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie") or "")
        except Exception:  # noqa: BLE001 - a cookie header we can't read counts as none
            pass
        if COOKIE in jar and _same(jar[COOKIE].value, want):
            return True
        url = urlsplit(self.path)
        q = parse_qs(url.query)
        if _same((q.pop("k", [""]) or [""])[0], want):
            if self.command == "POST":
                return True
            # keep the key on the phone, and leave it out of the address bar (and of bookmarks and screenshots)
            self.send_response(303)
            self.send_header("Location", url.path + (f"?{urlencode(q, doseq=True)}" if q else ""))
            self.send_header("Set-Cookie", f"{COOKIE}={want}; Max-Age={KEY_DAYS * 86400}; Path=/; HttpOnly; SameSite=Lax")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return False
        page = ("<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
                "<title>PhotonLog</title><body style='font:16px system-ui;background:#0b0e12;color:#e8e4dc;padding:2em'>"
                "<h2>PhotonLog</h2><p>This library opens only on a phone that has its code. On the PC, open PhotonLog, "
                "press <b>Phone</b> and scan the code with this phone's camera.</p>").encode()
        self.send_response(401)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if not head:
            self.wfile.write(page)
        return False

    def do_POST(self) -> None:
        if not self._let_in(False):
            self.close_connection = True
            return
        path = urlsplit(self.path).path
        if path not in ("/api/render", "/api/render/cancel", "/api/delete", "/api/rotate"):
            self._body(404, b"Not here.", "text/plain; charset=utf-8", False)
            return
        try:
            guard.check_same_origin(self.headers)
            body = guard.read_json(self, 10_000)
        except guard.Refused as e:
            self.close_connection = True
            self._body(e.status, json.dumps({"ok": False, "error": str(e)}).encode(), "application/json", False)
            return
        try:
            out = (_render(copy(), body) if path == "/api/render" else _delete(_copy["c"] or copy(), body) if path == "/api/delete"
                   else _rotate(_copy["c"] or copy(), body) if path == "/api/rotate" else _cancel(body))
        except Exception as e:  # noqa: BLE001 - said on the phone (a render already running, not solved, ...)
            out = {"ok": False, "error": str(e)}
        self._body(200, json.dumps(out).encode(), "application/json", False)

    def do_GET(self) -> None:
        self._send(head=False)

    def do_HEAD(self) -> None:
        self._send(head=True)

    def _send(self, head: bool) -> None:
        if not self._let_in(head):
            return
        path = unquote(urlsplit(self.path).path).lstrip("/") or "index.html"
        try:
            c = copy()
        except phone.PhoneError as e:
            self._body(503, str(e).encode(), "text/plain; charset=utf-8", head)
            return
        if path in phone.APP_FILES:
            self._file(phone.APP_DIR / path, head)
        # the Universe view, live only: the PC page's own files, its data and pictures, with the editing left out
        elif path == "universe.html":
            self._body(200, _universe_html().encode(), "text/html; charset=utf-8", head)
        elif path in phone.S3D_FILES:         # "Look in 3D": the PC page's own viewer
            self._file(phone.STATIC_DIR / path, head)
        elif path in UNIVERSE_FILES:
            self._file(phone.STATIC_DIR / path, head)
        elif path == "data.json":
            self._file(DATA_PATH, head)
        elif path == "api/render":
            self._body(200, json.dumps(_render_status()).encode(), "application/json", head)
        elif path == "api/render/options":
            q = parse_qs(urlsplit(self.path).query)
            try:
                out = _options(c, (q.get("target") or [""])[0], (q.get("file") or [""])[0])
            except Exception as e:  # noqa: BLE001 - said in the panel
                out = {"ok": False, "error": str(e)}
            self._body(200, json.dumps(out).encode(), "application/json", head)
        elif path == "api/universe":
            from . import universe
            self._body(200, json.dumps({"ok": True, **universe.payload()}).encode(), "application/json", head)
        elif m := re.fullmatch(r"fonts/([\w-]+\.ttf)", path):
            self._file(ROOT / "assets" / "fonts" / m.group(1), head, cache=True)
        elif (m := re.fullmatch(r"media/([\w-]+\.jpg)", path)) and path not in c["files"]:
            self._file(_cache_media(m.group(1)), head, cache=True)
        elif path == "data.js":
            # live: the viewer offers Make on the PC and Delete
            self._body(200, phone.data_js({**c["library"], "live": True, "trash": TRASH}).encode(), "text/javascript; charset=utf-8", head)
        elif path == "manifest.webmanifest":
            # an app added to an iPhone's home screen keeps cookies apart from Safari: its start page carries the key
            m = json.loads(phone.manifest(c["library"]))
            m["start_url"] = f"./?k={key()}"
            self._body(200, json.dumps(m).encode(), "application/manifest+json", head)
        elif path in ("icons/icon-192.png", "icons/icon-512.png"):
            self._file(phone.icons() / Path(path).name, head)
        elif path in SOLAR and c["solar"] and path in c["solar"]:
            body = c["solar"][path]
            if isinstance(body, Path):
                self._file(body, head)
            else:
                self._body(200, body.encode(), _type(path), head)
        elif path in c["files"]:              # media/<name>: only what the copy holds, nothing else on the disk
            self._file(c["files"][path], head, cache=True)
        else:
            self._body(404, b"Not here.", "text/plain; charset=utf-8", head)

    def _unchanged(self, etag: str) -> bool:
        """The phone already has this (its If-None-Match names the same tag): a 304, a few hundred bytes, instead
        of the file again."""
        if etag not in [t.strip().removeprefix("W/") for t in (self.headers.get("If-None-Match") or "").split(",")]:
            return False
        self.send_response(304)
        self.send_header("ETag", etag)
        self.end_headers()
        return True

    def _body(self, status: int, body: bytes, ctype: str, head: bool) -> None:
        etag = f'"{hashlib.sha1(body).hexdigest()[:16]}"'
        if status == 200 and self._unchanged(etag):
            return
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        if status == 200:
            self.send_header("ETag", etag)
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def _file(self, p: Path, head: bool, cache: bool = False) -> None:
        """A file, with byte ranges (a video's player asks for them to seek) and a tag of its size and time, so a
        phone coming back to it after the 5 minutes it may keep it only asks whether it changed."""
        if not p.is_file():
            self._body(404, b"Not here.", "text/plain; charset=utf-8", head)
            return
        st = p.stat()
        size, etag = st.st_size, f'"{st.st_size:x}-{st.st_mtime_ns:x}"'
        if not self.headers.get("Range") and self._unchanged(etag):
            return
        start, end = 0, size - 1
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range") or "")
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start, end = int(m.group(1)), min(int(m.group(2) or size - 1), size - 1)
            else:                               # bytes=-N: the last N
                start = max(0, size - int(m.group(2)))
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", _type(p.name))
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", "max-age=300" if cache else "no-cache")
        self.end_headers()
        if head:
            return
        with p.open("rb") as f:
            f.seek(start)
            left = end - start + 1
            try:
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except ConnectionError:     # the phone stopped the video or left (reset, aborted, broken pipe)
                pass

    def log_message(self, fmt, *args) -> None:  # quiet
        pass


def _type(name: str) -> str:
    if name.endswith(".js"):
        return "text/javascript; charset=utf-8"
    t = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return f"{t}; charset=utf-8" if t.startswith("text/") else t


# --- on and off ----------------------------------------------------------------------------

class ShareServer(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets a second PhotonLog bind the port too, and the older one keeps answering the phone
    # (as server.Server)
    allow_reuse_address = os.name != "nt"
    daemon_threads = True

    def handle_error(self, request, client_address) -> None:
        # a phone that gave up or left mid-answer is no error worth a traceback in the server window
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):     # or went quiet (ShareHandler.timeout)
            return
        super().handle_error(request, client_address)


def start() -> None:
    with _lock:
        if _state["server"]:
            return
        try:
            srv = ShareServer(("0.0.0.0", port()), ShareHandler)
        except OSError as e:
            _state["error"] = (f"Port {port()} is taken ({e.strerror or e}): is another PhotonLog sharing? Close it, or set "
                               "another share_port in config/library.yaml.")
            return
        _state.update(server=srv, error=None)
    threading.Thread(target=srv.serve_forever, name="phone-share", daemon=True).start()


def stop() -> None:
    with _lock:
        srv, _state["server"] = _state["server"], None
    if srv:
        srv.shutdown()
        srv.server_close()


def set_on(on: bool) -> dict:
    """The Share button: on or off now, and the same every time PhotonLog starts."""
    _save(on)
    start() if on else stop()
    return status()


def autostart(page: str | None = None) -> None:
    """At PhotonLog's start: share again if it was left on. page: the PC page's address (it draws the Universe card)."""
    _state["page"] = page
    if enabled():
        start()
        if _state["error"]:
            print(f"phone share: {_state['error']}")
        else:
            print(f"Phone viewer shared on the network, port {port()}")


# --- where the phone finds it ----------------------------------------------------------------

_addr: dict = {"at": 0.0, "list": []}


def addresses() -> list[dict]:
    """This PC's network addresses a phone can reach ([{ip, name, public}]), Windows' adapter names and network
    categories where it says them; link-local and loopback left out."""
    if time.time() - _addr["at"] < 60:
        return _addr["list"]
    out = []
    try:
        ps = ("$p = @{}; Get-NetConnectionProfile | ForEach-Object { $p[$_.InterfaceAlias] = [string]$_.NetworkCategory }; "
              "Get-NetIPAddress -AddressFamily IPv4 | ForEach-Object { [pscustomobject]@{ ip = $_.IPAddress; "
              "name = $_.InterfaceAlias; cat = $p[$_.InterfaceAlias] } } | ConvertTo-Json -Compress")
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        rows = json.loads(r.stdout or "[]")
        for x in rows if isinstance(rows, list) else [rows]:
            out.append({"ip": x["ip"], "name": x.get("name") or "", "public": x.get("cat") == "Public"})
    except (OSError, ValueError, subprocess.SubprocessError, KeyError, TypeError):
        try:
            out = [{"ip": a[4][0], "name": "", "public": False}
                   for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
        except OSError:
            out = []
        if (ip := _route_ip()):             # Linux names the host 127.0.1.1, so the lookup above finds nothing there
            out.append({"ip": ip, "name": "", "public": False})
    seen, keep = set(), []
    for a in out:
        if a["ip"].startswith(("127.", "169.254.")) or a["ip"] in seen:
            continue
        seen.add(a["ip"])
        keep.append(a)
    keep.sort(key=lambda a: (not a["ip"].startswith("192.168."), a["ip"]))
    _addr.update(at=time.time(), list=keep)
    return keep


def _route_ip() -> str | None:
    """The address of the network card the default route leaves by (a UDP connect sends nothing)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return None


def _qr(url: str) -> str:
    try:
        import segno
    except ImportError:
        return ""
    # border=4: the light margin of four squares the QR standard asks for, so a phone camera picks it out of the dark
    # popover at once
    return segno.make(url, error="m").svg_inline(scale=4, border=4, dark="#0b0e12", light="#e8e4dc")


def status() -> dict:
    on = bool(_state["server"])
    p, k = port(), key()
    return {"on": on, "saved": enabled(), "port": p, "error": _state["error"],
            "addresses": [{**a, "url": (u := f"http://{a['ip']}:{p}/?k={k}"), "qr": _qr(u) if on else ""}
                          for a in addresses()]}

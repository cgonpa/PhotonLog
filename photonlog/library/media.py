"""Downscaled copies of the photos the page shows, cached by source path, size and mtime.

The Seestar's stacks are 2160 × 3840 JPEGs and finished images can be 25 MB, far too heavy
for a grid of cards. Each source gets a "card" copy (short side 640 px, enough for a card or a
version tile on a high-DPI screen) and a "large" one (long side 2400 px) for the lightbox. A copy can
also be of a box cut out of the source: the targets cropped from a plate-solved frame.

Zooming in the lightbox asks for the "full" size, every pixel of the source. It is not made by a scan:
a JPEG source is served as it is, anything else (a crop, a PNG or TIFF) is made into a JPEG the first
time it is asked for. full.json, written by each scan, says which source each "full" name stands for.
"""

from __future__ import annotations

import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = None   # your own mosaics, not untrusted uploads

SIZES = {
    "card": ("short", 640, 82),
    "large": ("long", 2400, 88),
    "full": ("long", 0, 92),     # 0: not downscaled
}
FULL_MANIFEST = "full.json"
_full_lock = threading.Lock()


def _target_size(w: int, h: int, mode: str, px: int) -> tuple[int, int]:
    ref = min(w, h) if mode == "short" else max(w, h)
    if not px or ref <= px:
        return w, h
    s = px / ref
    return max(1, round(w * s)), max(1, round(h * s))


class MediaCache:
    def __init__(self, out_dir: Path, url_prefix: str = "media/"):
        self.out_dir = out_dir
        self.url_prefix = url_prefix
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.wanted: dict[str, tuple[Path, str, tuple | None]] = {}

    def url(self, src: Path, size: str, box: list[int] | None = None) -> str:
        st = src.stat()
        crop = f"|{','.join(map(str, box))}" if box else ""
        digest = hashlib.sha1(f"{src.resolve()}|{st.st_size}|{st.st_mtime_ns}|{size}{crop}".encode()).hexdigest()[:16]
        name = f"{digest}_{size}.jpg"
        self.wanted[name] = (src, size, tuple(box) if box else None)
        return self.url_prefix + name

    def pair(self, src: Path | None, box: list[int] | None = None) -> dict | None:
        """box: [x0, y0, x1, y1] in pixels of the picture as shown (EXIF rotation applied), as plate solving counts them."""
        if src is None or not src.exists():
            return None
        return {"card": self.url(src, "card", box), "large": self.url(src, "large", box),
                "full": self.url(src, "full", box)}

    def _render(self, name: str, src: Path, size: str, box: tuple | None = None) -> str | None:
        mode, px, quality = SIZES[size]
        try:
            with Image.open(src) as im:
                if box:
                    im = ImageOps.exif_transpose(im).crop(box)     # the box is in the picture as shown
                tw, th = _target_size(*im.size, mode, px)
                if im.format == "JPEG" and not box:
                    im.draft("RGB", (tw, th))   # let libjpeg decode at 1/2, 1/4 or 1/8 scale
                im = (im if box else ImageOps.exif_transpose(im)).convert("RGB")
                tw, th = _target_size(*im.size, mode, px)
                if (tw, th) != im.size:
                    im = im.resize((tw, th), Image.Resampling.LANCZOS, reducing_gap=3.0)
                tmp = self.out_dir / (name + ".part")
                im.save(tmp, "JPEG", quality=quality, optimize=True, progressive=True)
                tmp.replace(self.out_dir / name)
            return None
        except Exception as e:  # noqa: BLE001 - one broken image must not stop the build
            return f"{src.name}: {e}"

    def generate(self, workers: int = 4) -> tuple[int, list[str]]:
        """Write every requested copy that is not cached yet (but "full" ones only when asked for); drop
        copies nobody asked for."""
        full = {n: [str(src), list(box) if box else None] for n, (src, size, box) in self.wanted.items() if size == "full"}
        tmp = self.out_dir / (FULL_MANIFEST + ".part")
        tmp.write_text(json.dumps(full), encoding="utf-8")
        tmp.replace(self.out_dir / FULL_MANIFEST)
        todo = {n: v for n, v in self.wanted.items() if v[1] != "full" and not (self.out_dir / n).exists()}
        errors: list[str] = []
        if todo:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for err in pool.map(lambda kv: self._render(kv[0], *kv[1]), todo.items()):
                    if err:
                        errors.append(err)
        for f in self.out_dir.glob("*.jpg"):
            if f.name not in self.wanted:
                f.unlink(missing_ok=True)
        return len(todo), errors


def full_file(out_dir: Path, name: str) -> Path | None:
    """The file to send for a "full" name: the source itself if it is a whole JPEG, else a copy made now."""
    try:
        src, box = json.loads((out_dir / FULL_MANIFEST).read_text(encoding="utf-8"))[name]
    except (OSError, ValueError, KeyError):
        return None
    src = Path(src)
    if not src.exists():
        return None
    if not box and src.suffix.lower() in (".jpg", ".jpeg"):
        return src
    out = out_dir / name
    with _full_lock:               # a 250 MB TIFF is decoded once, not once per request
        if not out.exists() and MediaCache(out_dir)._render(name, src, "full", tuple(box) if box else None):
            return None
    return out

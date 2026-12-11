"""Turn a processed picture by quarter turns for good: the lightbox's Keep button.

The pixels themselves are turned, not just an EXIF orientation flag, because the videos, the star tools and the
card renderer read the pixels as they are. Before the first turn the untouched file is kept in data/unrotated/;
every later turn starts again from it (a JPEG is never re-encoded twice in a row), and turning it back upright
puts the original back, byte for byte.

The picture's <image>_starless and <image>_starsonly copies beside it are turned with it, and its plate solve is
turned too (the same solve, its pixels counted the new way), so nothing has to be solved again.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps

from ..core.paths import DATA_DIR
from . import platesolve

Image.MAX_IMAGE_PIXELS = None   # your own mosaics, not untrusted uploads

UNROTATED_DIR = DATA_DIR / "unrotated"
# clockwise quarter turns -> PIL's transpose (PIL's ROTATE_* turn counter-clockwise)
_TURN = {1: Image.Transpose.ROTATE_270, 2: Image.Transpose.ROTATE_180, 3: Image.Transpose.ROTATE_90}


class RotateError(ValueError):
    pass


def _backup(path: Path) -> tuple[Path, Path]:
    tag = hashlib.sha1(str(path.resolve()).lower().encode()).hexdigest()[:10]
    return UNROTATED_DIR / f"{tag}_{path.name}", UNROTATED_DIR / f"{tag}_{path.name}.json"


def turns_of(path: Path) -> int:
    """Quarter turns clockwise the file has had since its original was kept (0: as you saved it)."""
    _, meta = _backup(path)
    try:
        return int(json.loads(meta.read_text(encoding="utf-8"))["turns"]) % 4
    except (OSError, ValueError, KeyError):
        return 0


def _write_turned(src: Path, dst: Path, turns: int) -> None:
    """dst = src as shown (EXIF orientation applied), turned `turns` quarter turns clockwise, same format."""
    with Image.open(src) as im:
        fmt = im.format
        kw: dict = {}
        if im.info.get("icc_profile"):
            kw["icc_profile"] = im.info["icc_profile"]
        if fmt == "JPEG":
            from PIL import JpegImagePlugin
            # the original's own quantisation tables and chroma subsampling: as close to lossless as re-encoding gets
            kw.update(qtables=im.quantization, subsampling=JpegImagePlugin.get_sampling(im), optimize=True)
            if im.info.get("progressive") or im.info.get("progression"):
                kw["progressive"] = True
        elif fmt == "TIFF":
            comp = im.info.get("compression")
            if comp and comp != "raw":
                kw["compression"] = comp
        out = ImageOps.exif_transpose(im).transpose(_TURN[turns])
        exif = out.getexif()
        exif.pop(0x0112, None)          # the turn is in the pixels now
        if len(exif):
            kw["exif"] = exif.tobytes()
        if fmt == "JPEG" and kw.get("subsampling") == -1:
            kw.pop("subsampling")
        tmp = dst.with_name(dst.name + ".part")
        out.save(tmp, fmt, **kw)
    tmp.replace(dst)


def _turn_file(path: Path, quarters: int) -> int:
    """Turn one file by `quarters` more; returns its turns from the original after it."""
    backup, meta = _backup(path)
    if not backup.exists():
        UNROTATED_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup)
        meta.write_text(json.dumps({"path": str(path.resolve()), "turns": 0}), encoding="utf-8")
    total = (turns_of(path) + quarters) % 4
    if total == 0:
        shutil.copyfile(backup, path)   # upright again: the original itself (a new mtime, so every copy is made anew)
        backup.unlink()
        meta.unlink(missing_ok=True)
    else:
        _write_turned(backup, path, total)
        meta.write_text(json.dumps({"path": str(path.resolve()), "turns": total}), encoding="utf-8")
    return total


def _shown_after(x, y, w: int, h: int, quarters: int):
    """A pixel of the picture as shown, after turning it `quarters` clockwise (w, h: its size before)."""
    for _ in range(quarters):
        x, y, w, h = h - 1 - y, x, h, w
    return x, y


def _turn_solve(sol: dict, image: Path, quarters: int) -> None:
    """The same solve, for the turned file: which of the 8 flips/turns maps Siril's pixels onto the picture now."""
    import numpy as np

    w, h = sol["width"], sol["height"]
    nw, nh = (h, w) if quarters % 2 else (w, h)
    xs, ys = np.array([0.0, w - 1.0, 0.0, 17.0]), np.array([0.0, 0.0, h - 1.0, 5.0])   # points of the picture as shown
    ra, dec = platesolve.image_to_sky(sol, xs, ys)
    want = _shown_after(xs, ys, w, h, quarters)
    old = sol.get("pixels")
    for transpose in (False, True):
        for flip_y in (False, True):
            for flip_x in (False, True):
                sol.update(width=nw, height=nh, pixels={"transpose": transpose, "flip_y": flip_y, "flip_x": flip_x,
                                                        "match": (old or {}).get("match")})
                gx, gy = platesolve.sky_to_image(sol, ra, dec)
                if np.allclose(gx, want[0], atol=0.05) and np.allclose(gy, want[1], atol=0.05):
                    st = image.stat()
                    sol["file"] = {"bytes": st.st_size,
                                   "modified": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")}
                    sol.update(platesolve._geometry(sol))
                    platesolve.save(sol)
                    return
    raise RotateError(f"Could not turn the plate solve of {image.name}; solve it again.")


def turn(image: Path, quarters: int) -> dict:
    """Turn a picture (and its starless and stars-only copies) by `quarters` clockwise, for good."""
    from .starlight import starless_of, starsonly_of

    quarters %= 4
    if quarters == 0:
        return {"ok": True, "turns": turns_of(image)}
    if not image.is_file():
        raise RotateError(f"{image.name} is not there any more.")
    sol = platesolve.load(image)
    fresh = sol is not None and not platesolve.is_stale(sol)
    total = _turn_file(image, quarters)
    for other in (starless_of(image), starsonly_of(image)):
        if other is not None:
            _turn_file(other, quarters)
    if fresh:
        _turn_solve(sol, image, quarters)
    return {"ok": True, "turns": total}

"""Each star's own light in a photo: the photo minus its starless copy, cut into patches, each patch given to one of
the stars of the solve (stardist's) that falls in it. Used by the clean HR video (video/hrclean.py: the stars
switching on one by one, and only one colour's stars during its sweep) and by the Plate solving page (the photo
with only the blue, white … or red stars, or only a star cluster's: web/server.py, /api/starcolour).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..core.paths import CACHE_DIR

THRESHOLD = 12           # of 255: a star's light (photo − starless), in grey, brighter than this is a star's patch
GROW_PX = 2              # px a patch reaches past it: its faint wings
CLIP_LO, CLIP_HI = 215, 250   # of 255, brightest channel: a star's core clipping (blends in), clipped (Gaia's colour)
CORE_MIN = 12            # px clipped: a star this blown out is recoloured (a smaller one keeps its own light)
TINT_WHITE = 0.5         # a blown-out star's Gaia colour, this far towards white
TINT_G_MAX = 11.0        # Gaia G: a star fainter than this can't blow out a core; one that seems to has the patch of a
                         # brighter star without a distance (not in the list), whose colour it isn't

# the colour bands in Gaia's BP−RP, dust-corrected (about 15,000 K, 8,000, 6,000 like the Sun, 4,500 and 3,500 K)
BANDS = {"blue": (-0.5, 0.15), "white": (0.15, 0.55), "yellow": (0.55, 0.95), "orange": (0.95, 1.6),
         "red": (1.6, 3.5)}


def split(photo: np.ndarray, bare: np.ndarray, xs, ys, rank, tints=None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """photo, bare: H×W×3 uint8 of the same view; xs, ys: the stars in its px; rank: per star, lower wins a patch two
    stars fall in; tints: per star, its colour by Gaia (n×3 RGB, NaN: none), for the blown-out ones. Returns (bare
    as float32, each pixel's star light H×W×3 float32, the star whose light each pixel is: H×W int32 index into xs,
    −1 for light no star claims and for the sky)."""
    import cv2

    bare_f = bare.astype(np.float32)
    light = np.clip(photo.astype(np.float32) - bare_f, 0, None)
    gray = light.mean(axis=2)
    n, labels = cv2.connectedComponents((gray > THRESHOLD).astype(np.uint8), connectivity=8)
    H, W = gray.shape
    grown = cv2.dilate(labels.astype(np.float32), np.ones((2 * GROW_PX + 1,) * 2, np.uint8)).astype(np.int32)
    star_of = np.full(n, -1, np.int64)
    best = np.full(n, np.inf)
    for j, (x, y, r) in enumerate(zip(xs, ys, rank)):
        ix, iy = int(round(x)), int(round(y))
        if 0 <= ix < W and 0 <= iy < H:
            lab = labels[iy, ix] or grown[iy, ix]      # a star a pixel or two off its patch still finds it
            if lab and r < best[lab]:
                best[lab], star_of[lab] = r, j
    star_of[0] = -1
    # a pixel takes its patch's star, the wings their nearest patch's (dilated)
    own = np.where(labels > 0, labels, grown)
    owner = star_of[own].astype(np.int32)
    _recolour_cores(photo, light, owner, len(xs), tints)
    return bare_f, light, owner


def _recolour_cores(photo: np.ndarray, light: np.ndarray, owner: np.ndarray, n: int, tints=None) -> None:
    """A bright star's core is clipped white in the photo: its colour is lost there, and the photo minus the
    starless copy turns it the opposite of the nebula under it (a blue reflection nebula leaves it yellow, and its
    glow too: the starless copy keeps some of it, and the photo's own glow there is partly the nebula's). A star
    with a clipped core and a colour by Gaia (tints, NaN: none) takes it all over its patch, TINT_WHITE of the way
    to white (a photo's star is paler than the diagram's dot), as bright as its light is there, the clipped pixels
    as bright as the photo; the others keep their light as it is. In place."""
    peak = photo.max(axis=2).astype(np.float32)
    w = np.clip((peak - CLIP_LO) / (CLIP_HI - CLIP_LO), 0, 1)
    w = w * w * (3 - 2 * w)
    if tints is None:
        return
    hit = (w > 0) & (owner >= 0)
    clipped = np.bincount(owner[hit & (w >= 0.5)], minlength=n)
    hit &= clipped[np.maximum(owner, 0)] >= CORE_MIN
    if not hit.any():
        return
    g = np.asarray(tints, np.float64) * (1 - TINT_WHITE) + 255 * TINT_WHITE
    known = ~np.isnan(g).any(axis=1)
    tint = np.where(known[:, None], g / np.where(known, g.max(axis=1), 1)[:, None], 0)
    hit &= known[np.maximum(owner, 0)]
    if not hit.any():
        return
    patch = np.isin(owner, np.unique(owner[hit]))
    c = tint[owner[patch]].astype(np.float32)
    lum = light[patch].mean(axis=1, keepdims=True)
    k = w[patch][:, None]
    light[patch] = c * (lum / c.mean(axis=1, keepdims=True) * (1 - k) + peak[patch][:, None] * k)


# --- the Plate solving page: the photo with only one colour's stars -------------------------------------------------

STARCOLOUR_DIR = CACHE_DIR / "starcolour"
LONG_SIDE = 2400         # px: as the page's "large" copy of the photo, which it lies over


def starless_of(image: Path) -> Path | None:
    """The same image without its stars, beside it as <image>_starless.jpg (or _nostars, any image type)."""
    for word in ("starless", "nostars"):         # as cards/post.py STARLESS_WORDS, without loading the card renderer
        for ext in (".jpg", ".jpeg", ".png", ".tif", ".tiff"):
            for c in (image.with_name(f"{image.stem}_{word}{ext}"), image.with_name(f"{image.stem}_{word}{ext.upper()}")):
                if c.is_file():
                    return c
    return None


def starsonly_of(image: Path) -> Path | None:
    """Your own stars-only copy, beside the image as <image>_starsonly.jpg (any image type)."""
    for ext in (".jpg", ".jpeg", ".png", ".tif", ".tiff"):
        for c in (image.with_name(f"{image.stem}_starsonly{ext}"), image.with_name(f"{image.stem}_starsonly{ext.upper()}")):
            if c.is_file():
                return c
    return None


def starsonly_photo(image: Path) -> dict:
    """The stars alone on black, worked out as the photo minus its starless copy, for the target page's
    *Stars only* when there is no <image>_starsonly.jpg of your own: made once per image at the size of the page's
    photo, kept in cache/starcolour/. {"path", "name"}."""
    from PIL import Image

    bare_path = starless_of(image)
    if bare_path is None:
        raise ValueError(f"No starless copy of {image.name}: save it beside it as {image.stem}_starless.jpg.")
    name = f"{image.stem}_starsonly_{int(image.stat().st_mtime)}_{int(bare_path.stat().st_mtime)}.jpg"
    out = STARCOLOUR_DIR / name
    if not out.exists():
        with Image.open(image) as im:
            photo = im.convert("RGB")
        k = LONG_SIDE / max(photo.size) if max(photo.size) > LONG_SIDE else 1.0
        if k != 1.0:
            photo = photo.resize((round(photo.width * k), round(photo.height * k)), Image.Resampling.LANCZOS)
        with Image.open(bare_path) as im:
            bare = im.convert("RGB").resize(photo.size, Image.Resampling.LANCZOS)
        stars = np.clip(np.asarray(photo, np.int16) - np.asarray(bare, np.int16), 0, 255).astype(np.uint8)
        STARCOLOUR_DIR.mkdir(parents=True, exist_ok=True)
        for old in STARCOLOUR_DIR.glob(f"{image.stem}_starsonly_*.jpg"):
            old.unlink(missing_ok=True)
        Image.fromarray(stars).save(out, "JPEG", quality=92)
    return {"path": out, "name": name}


def colour_photo(image: Path, band: str) -> dict:
    """The photo with only the stars of one colour band (BANDS) in it, the others and those Gaia gave no colour
    taken out (the starless copy where they were), or with band "cluster" only the stars of the star cluster the time
    machine finds among them (library/motion.py): made once per image and band, kept in cache/starcolour/.
    Returns {"path", "name", "count": how many stars of that colour, or of the cluster}."""
    from PIL import Image

    from . import stardist

    if band not in BANDS and band != "cluster":
        raise ValueError(f"Unknown colour {band!r}: {', '.join(BANDS)} or cluster.")
    bare_path = starless_of(image)
    if bare_path is None:
        raise ValueError(f"No starless copy of {image.name}: save it beside it as {image.stem}_starless.jpg.")
    d = stardist.known(image)
    if d is None:
        raise ValueError("Show the stars' distances first: their colours come with them, from Gaia.")
    stars = d["stars"]
    sel = np.zeros(len(stars), bool)             # the stars kept
    stamp = f"{int(image.stat().st_mtime)}_{int(bare_path.stat().st_mtime)}_{stardist.VERSION}"
    if band == "cluster":
        from . import motion, platesolve

        cl = motion.of_image(image, platesolve.load(image), d)["cluster"]
        if not cl:
            raise ValueError("The time machine finds no star cluster among this photo's stars.")
        sel[cl["members"]] = True
        stamp += f"_{len(cl['members'])}"
    else:
        lo, hi = BANDS[band]
        for p in stardist.hr_points(stars):
            sel[p[0]] = lo <= p[1] < hi
    name = f"{image.stem}_{band}_{stamp}.jpg"
    out = STARCOLOUR_DIR / name
    count = int(sel.sum())
    if not out.exists():
        with Image.open(image) as im:
            photo = im.convert("RGB")
            k = LONG_SIDE / max(photo.size) if max(photo.size) > LONG_SIDE else 1.0
            size = (round(photo.width * k), round(photo.height * k))
            photo = photo.resize(size, Image.Resampling.LANCZOS) if k != 1.0 else photo
        with Image.open(bare_path) as im:
            bare = im.convert("RGB").resize(size, Image.Resampling.LANCZOS)
        sx, sy = size[0] / d["width"], size[1] / d["height"]
        # the brightest star wins a patch two fall in; a star not kept still claims its patch, so its light goes
        # with it instead of lending itself to a kept neighbour
        bare_f, light, owner = split(np.asarray(photo), np.asarray(bare), [s[0] * sx for s in stars],
                                     [s[1] * sy for s in stars], [s[3] for s in stars])
        keep = np.append(sel, False)[owner].astype(np.float32)
        img = np.clip(bare_f + light * keep[..., None] + 0.5, 0, 255).astype(np.uint8)
        STARCOLOUR_DIR.mkdir(parents=True, exist_ok=True)
        for old in STARCOLOUR_DIR.glob(f"{image.stem}_{band}_*.jpg"):      # an older look at the same image
            old.unlink(missing_ok=True)
        Image.fromarray(img).save(out, "JPEG", quality=90)
    return {"path": out, "name": name, "count": count}


def starless_photo(image: Path) -> dict | None:
    """The starless copy at the size of the page's photo, for the time machine's stars to move over: made once per
    image, kept in cache/starcolour/. {"path", "name"}, or None without a starless copy."""
    from PIL import Image

    bare_path = starless_of(image)
    if bare_path is None:
        return None
    name = f"{image.stem}_starless_{int(image.stat().st_mtime)}_{int(bare_path.stat().st_mtime)}.jpg"
    out = STARCOLOUR_DIR / name
    if not out.exists():
        with Image.open(image) as im:
            size = im.size
        k = LONG_SIDE / max(size) if max(size) > LONG_SIDE else 1.0
        with Image.open(bare_path) as im:
            bare = im.convert("RGB").resize((round(size[0] * k), round(size[1] * k)), Image.Resampling.LANCZOS)
        STARCOLOUR_DIR.mkdir(parents=True, exist_ok=True)
        for old in STARCOLOUR_DIR.glob(f"{image.stem}_starless_*.jpg"):
            old.unlink(missing_ok=True)
        bare.save(out, "JPEG", quality=90)
    return {"path": out, "name": name}

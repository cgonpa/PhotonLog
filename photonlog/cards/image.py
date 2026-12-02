"""Photo preparation: cover-fit to the card, luminance probe under the panel,
data-URI embedding and a synthetic placeholder for testing."""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from .config import BASE_HEIGHT, CARD_HEIGHT, CARD_WIDTH, PANEL_TOP


def crop_box(src_size: tuple[int, int], focus: tuple[float, float] = (0.5, 0.5), zoom: float = 1.0,
             size: tuple[int, int] = (CARD_WIDTH, CARD_HEIGHT)) -> tuple[int, int, int, int]:
    """Source-pixel box (left, top, right, bottom) that `fit_cover` will cut out.

    `zoom` = 1 is the plain cover-fit (the photo just fills `size`); 2 shows half
    the width/height, i.e. 2× magnification. `focus` (x, y in 0..1) is the point
    of the photo that lands in the centre of the window, clamped so the window
    never leaves the photo.
    """
    sw, sh = src_size
    zoom = max(1.0, float(zoom))
    scale = max(size[0] / sw, size[1] / sh) * zoom       # card px per source px
    cw, ch = size[0] / scale, size[1] / scale             # window in source px
    fx = min(1.0, max(0.0, focus[0])) * sw
    fy = min(1.0, max(0.0, focus[1])) * sh
    left = min(max(fx - cw / 2, 0.0), sw - cw)
    top = min(max(fy - ch / 2, 0.0), sh - ch)
    return (round(left), round(top), round(left + cw), round(top + ch))


def load_photo(path: str | Path) -> Image.Image:
    img = Image.open(path)
    return ImageOps.exif_transpose(img).convert("RGB")


def fit_cover(path: str | Path | Image.Image, focus: tuple[float, float] = (0.5, 0.5), zoom: float = 1.0,
              size: tuple[int, int] = (CARD_WIDTH, CARD_HEIGHT)) -> Image.Image:
    """Scale + crop the photo so it fills `size` (like CSS object-fit: cover),
    optionally magnified by `zoom` and panned with `focus` — see `crop_box`."""
    img = path if isinstance(path, Image.Image) else load_photo(path)
    box = crop_box(img.size, focus, zoom, size)
    return img.resize(size, resample=Image.Resampling.LANCZOS, box=box)


@dataclass(frozen=True)
class PanelContrast:
    mean: float           # 0..255 mean luminance under the panel
    p90: float            # 90th percentile luminance
    panel_alpha: float    # glass opacity actually used
    panel_blur_px: int
    bright: bool          # True → use brighter description text

    def describe(self) -> str:
        return (f"panel luminance mean={self.mean:.0f} p90={self.p90:.0f} → "
                f"alpha={self.panel_alpha:.2f} blur={self.panel_blur_px}px"
                + (" (bright region: text lifted)" if self.bright else ""))


def probe_luminance(img: Image.Image, box: tuple[int, int, int, int] | None = None) -> PanelContrast:
    """Measure how bright the photo is where the frosted panel will sit and
    derive the panel opacity/blur that keeps the text readable."""
    box = box or (0, PANEL_TOP + CARD_HEIGHT - BASE_HEIGHT, CARD_WIDTH, CARD_HEIGHT)
    region = np.asarray(img.crop(box).convert("L"), dtype=np.float32)
    mean = float(region.mean())
    p90 = float(np.percentile(region, 90))
    alpha = 0.62 + (p90 / 255.0) * 0.30
    alpha = float(min(0.92, max(0.62, alpha)))
    blur = 22 if p90 > 120 else 14
    return PanelContrast(mean=mean, p90=p90, panel_alpha=round(alpha, 3),
                         panel_blur_px=blur, bright=mean > 90)


def to_data_uri(img: Image.Image, fmt: str = "JPEG", quality: int = 94) -> str:
    buf = io.BytesIO()
    if fmt.upper() == "JPEG":
        img.save(buf, format="JPEG", quality=quality, subsampling=0)
        mime = "image/jpeg"
    else:
        img.save(buf, format="PNG")
        mime = "image/png"
    return f"data:{mime};base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def make_placeholder(path: str | Path, seed: int = 31, bright_bottom: bool = False) -> Path:
    """Write a synthetic starfield with a tilted 'galaxy' so the pipeline can be
    exercised before a real photo is available."""
    rng = np.random.default_rng(seed)
    w, h = CARD_WIDTH, CARD_HEIGHT
    base = np.full((h, w, 3), (11, 13, 18), dtype=np.float32)
    # faint gradient / vignette
    yy, xx = np.mgrid[0:h, 0:w]
    r = np.sqrt(((xx - w / 2) / w) ** 2 + ((yy - h / 2) / h) ** 2)
    base -= (r * 12)[..., None]
    img = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))

    # galaxy: soft ellipse layers, blurred
    gal = Image.new("RGB", (w, h), (0, 0, 0))
    d = ImageDraw.Draw(gal)
    cx, cy = w // 2, int(h * 0.42)
    for k, (rx, ry, col) in enumerate([(420, 160, (60, 66, 82)), (300, 105, (96, 92, 84)),
                                        (150, 55, (170, 158, 132)), (60, 24, (240, 232, 210))]):
        layer = Image.new("L", (w, h), 0)
        ImageDraw.Draw(layer).ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=255)
        layer = layer.rotate(-28, center=(cx, cy), resample=Image.Resampling.BICUBIC)
        layer = layer.filter(ImageFilter.GaussianBlur(40 - k * 8))
        gal = Image.composite(Image.new("RGB", (w, h), col), gal, layer)
    img = Image.blend(img, gal, 0.0)  # keep types aligned
    img = Image.fromarray(np.clip(np.asarray(img, dtype=np.float32)
                                  + np.asarray(gal, dtype=np.float32) * 0.9, 0, 255).astype(np.uint8))

    if bright_bottom:
        # emulate a bright nebula filling the lower part of the frame
        neb = Image.new("L", (w, h), 0)
        ImageDraw.Draw(neb).ellipse((-200, 850, w + 200, h + 300), fill=255)
        neb = neb.filter(ImageFilter.GaussianBlur(120))
        img = Image.composite(Image.new("RGB", (w, h), (150, 70, 60)), img, neb)

    # stars
    d = ImageDraw.Draw(img)
    for _ in range(900):
        x, y = rng.uniform(0, w), rng.uniform(0, h)
        s = rng.choice([0.6, 0.8, 1.0, 1.4, 2.0], p=[0.4, 0.3, 0.18, 0.09, 0.03])
        v = int(rng.uniform(120, 255))
        d.ellipse((x - s, y - s, x + s, y + s), fill=(v, v, int(v * 0.95)))
    img = img.filter(ImageFilter.GaussianBlur(0.6))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, quality=92)
    return path

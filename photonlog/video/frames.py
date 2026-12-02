"""Pixels of a tour video: the photo seen through the camera, and the rings and tags over it.

The photo sits on a larger canvas whose margin is a blurred, darker copy of itself (as on the glass
frame card), so a view wider than the photo needs no special case. A pyramid of that canvas (1, ½, ¼ …)
is made once; each frame resamples (bicubic) the level that is at most twice its own size, so a zoomed-out frame
is quick and a close one comes straight from the full-resolution pixels. The crop box is in fractional
pixels: a slow pan glides instead of stepping a pixel at a time.
"""

from __future__ import annotations

import math

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

Image.MAX_IMAGE_PIXELS = None

SHADOW = (0, 0, 0)


class Canvas:
    def __init__(self, photo: Image.Image, size: tuple[int, int], views):
        """photo: the full-resolution image; size: the video's; views: the camera's (cx, cy, w) along the
        tour (photo px), so the margin covers every one of them."""
        W, H = size
        sw, sh = photo.size
        px = py = 0.0
        for cx, cy, w in views:
            h = w * H / W
            px = max(px, w / 2 - cx, cx + w / 2 - sw)
            py = max(py, h / 2 - cy, cy + h / 2 - sh)
        self.pad_x = max(0, math.ceil(px * 1.02 + 4)) if px > 0 else 0
        self.pad_y = max(0, math.ceil(py * 1.02 + 4)) if py > 0 else 0
        cw, ch = sw + 2 * self.pad_x, sh + 2 * self.pad_y
        if self.pad_x or self.pad_y:
            # the margin: the photo enlarged to cover the canvas, out of focus and dimmed, so the sky goes on
            # (its stars soft dots) instead of stopping at a dark band; worked at a quarter size for speed
            q = 4
            scale = max(cw / sw, ch / sh)
            bw, bh = round(sw * scale / q), round(sh * scale / q)
            small = photo.resize((bw, bh), Image.Resampling.BILINEAR)
            small = small.crop(((bw - cw // q) // 2, (bh - ch // q) // 2,
                                (bw - cw // q) // 2 + cw // q, (bh - ch // q) // 2 + ch // q))
            small = small.filter(ImageFilter.GaussianBlur(max(1.5, min(sw, sh) * 0.0016)))
            small = ImageEnhance.Brightness(ImageEnhance.Contrast(small).enhance(1.25)).enhance(0.62)
            canvas = small.resize((cw, ch), Image.Resampling.BICUBIC)
            mask = Image.new("L", photo.size, 0)
            f = max(8, round(min(sw, sh) * 0.03))          # a soft seam, only on the sides that show
            ImageDraw.Draw(mask).rectangle((f if self.pad_x else -1, f if self.pad_y else -1,
                                            sw - 1 - (f if self.pad_x else -1), sh - 1 - (f if self.pad_y else -1)),
                                           fill=255)
            canvas.paste(photo, (self.pad_x, self.pad_y), mask.filter(ImageFilter.GaussianBlur(f / 2)))
        else:
            canvas = photo
        levels = [canvas]
        # down to a level no bigger than the video
        while min(levels[-1].size) > 2 * min(W, H):
            levels.append(levels[-1].reduce(2))
        self.levels = [np.asarray(im) for im in levels]
        self.size = size

    def view(self, cam: tuple[float, float, float]) -> np.ndarray:
        """The frame for camera (cx, cy, w) in photo px, as an H×W×3 uint8 array (a new one, to draw on).
        Bicubic (OpenCV): as sharp as Pillow's Lanczos and no more shimmer on a slow zoom, 7× quicker."""
        W, H = self.size
        cx, cy, w = cam
        h = w * H / W
        k = W / w                                           # video px per photo px
        # the smallest level that still has at least as many pixels as the frame
        lv = 0
        while lv + 1 < len(self.levels) and k * 2 ** (lv + 1) <= 1.0:
            lv += 1
        f = 2 ** lv
        im = self.levels[lv]
        x0, y0 = (cx + self.pad_x - w / 2) / f, (cy + self.pad_y - h / 2) / f
        x1, y1 = x0 + w / f, y0 + h / f
        # each video pixel's centre on the level, as Pillow's resize with a box has it
        sx, sy = (x1 - x0) / W, (y1 - y0) / H
        M = np.float64([[sx, 0, x0 + 0.5 * sx - 0.5], [0, sy, y0 + 0.5 * sy - 0.5]])
        frame = cv2.warpAffine(im, M, (W, H), flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
                               borderMode=cv2.BORDER_REPLICATE)
        # past the canvas' edge (never for a clamped view): black
        ih, iw = im.shape[:2]
        bx0, by0, bx1, by1 = max(0.0, x0), max(0.0, y0), min(float(iw), x1), min(float(ih), y1)
        if (bx0, by0, bx1, by1) != (x0, y0, x1, y1):
            ox0, oy0 = round((bx0 - x0) / (x1 - x0) * W), round((by0 - y0) / (y1 - y0) * H)
            ox1, oy1 = round((bx1 - x0) / (x1 - x0) * W), round((by1 - y0) / (y1 - y0) * H)
            keep = np.zeros((H, W), bool)
            if bx1 > bx0 and by1 > by0:
                keep[max(oy0, 0):max(oy1, 0), max(ox0, 0):max(ox1, 0)] = True
            frame[~keep] = 0
        return frame


# --- rings ---------------------------------------------------------------------------------------

def hex_rgb(color: str) -> tuple[int, int, int]:
    c = color.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def draw_ring(frame: np.ndarray, cx: float, cy: float, r: float, color: tuple[int, int, int], width: float,
              draw: float = 1.0, alpha: float = 1.0) -> None:
    """An antialiased ring at sub-pixel precision, drawn clockwise from the top for `draw` of the way
    round, with a soft dark halo under it so it reads on bright stars too."""
    if alpha <= 0.003 or draw <= 0 or r <= 0:
        return
    H, W = frame.shape[:2]
    pad = int(width * 4 + 6)
    x0, y0 = max(0, int(cx - r) - pad), max(0, int(cy - r) - pad)
    x1, y1 = min(W, int(cx + r) + pad + 1), min(H, int(cy + r) + pad + 1)
    if x0 >= x1 or y0 >= y1:
        return
    roi = frame[y0:y1, x0:x1]
    mask = np.zeros(roi.shape[:2], np.uint8)
    halo = np.zeros(roi.shape[:2], np.uint8)
    S = 16                                           # cv2's shift=4: 1/16 px
    c = (round((cx - x0) * S), round((cy - y0) * S))
    axes = (round(r * S), round(r * S))
    end = -90 + 360 * min(draw, 1.0)
    cv2.ellipse(halo, c, axes, 0, -90, end, 255, max(1, round(width + 3)), cv2.LINE_AA, 4)
    cv2.ellipse(mask, c, axes, 0, -90, end, 255, max(1, round(width)), cv2.LINE_AA, 4)
    halo_a = cv2.GaussianBlur(halo, (0, 0), 1.6 + width * 0.5).astype(np.float32) * (0.45 * alpha / 255)
    ring_a = mask.astype(np.float32) * (alpha / 255)
    out = roi.astype(np.float32)
    out *= (1 - halo_a)[..., None]
    out += (np.asarray(color, np.float32)[None, None, :] - out) * ring_a[..., None]
    roi[:] = np.clip(out, 0, 255).astype(np.uint8)


# --- glass sprites (tags, the title) -----------------------------------------------------------------

def frost(frame: np.ndarray, x: int, y: int, sprite: dict, alpha: float) -> None:
    """Lay a glass sprite on the frame at (x, y): the frame blurred behind its panel (the frosted glass),
    then the sprite's tint, text and edge on top, all faded by alpha."""
    if alpha <= 0.003:
        return
    rgba = sprite["rgba"]                       # h×w×4 float32, 0..1, premultiplied
    panel = sprite["panel"]                     # h×w float32, 0..1: where the glass is
    H, W = frame.shape[:2]
    h, w = rgba.shape[:2]
    fx0, fy0, fx1, fy1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
    if fx0 >= fx1 or fy0 >= fy1:
        return
    sx0, sy0 = fx0 - x, fy0 - y
    sx1, sy1 = sx0 + (fx1 - fx0), sy0 + (fy1 - fy0)
    roi = frame[fy0:fy1, fx0:fx1].astype(np.float32) / 255
    blur = sprite["blur"]
    if not blur:                                # no glass: the words alone
        s = sprite["rgba"][sy0:sy1, sx0:sx1]
        out = roi + (s[..., :3] + roi * (1 - s[..., 3:4]) - roi) * alpha
        frame[fy0:fy1, fx0:fx1] = np.clip(out * 255 + 0.5, 0, 255).astype(np.uint8)
        return
    # blur a little more than the panel so its edge has real pixels to blur from
    m = int(blur * 2)
    bx0, by0, bx1, by1 = max(0, fx0 - m), max(0, fy0 - m), min(W, fx1 + m), min(H, fy1 + m)
    big = frame[by0:by1, bx0:bx1].astype(np.float32) / 255
    soft = cv2.GaussianBlur(big, (0, 0), blur)[fy0 - by0:fy0 - by0 + (fy1 - fy0), fx0 - bx0:fx0 - bx0 + (fx1 - fx0)]
    gray = soft.mean(axis=2, keepdims=True)
    soft = np.clip(gray + (soft - gray) * 1.4, 0, 1)            # saturate(1.4), as the cards' backdrop-filter
    p = panel[sy0:sy1, sx0:sx1, None]
    under = roi * (1 - p) + soft * p
    s = rgba[sy0:sy1, sx0:sx1]
    over = s[..., :3] + under * (1 - s[..., 3:4])
    out = roi + (over - roi) * alpha
    frame[fy0:fy1, fx0:fx1] = np.clip(out * 255 + 0.5, 0, 255).astype(np.uint8)


def sprite_from_png(img: Image.Image, panel_box: tuple[int, int, int, int], radius: float, blur: float,
                    plain: bool = False) -> dict:
    """A glass sprite from a transparent screenshot: premultiplied RGBA, and the rounded panel it frosts
    (plain: none, only the words over the photo)."""
    a = np.asarray(img.convert("RGBA"), np.float32) / 255
    a[..., :3] *= a[..., 3:4]
    panel = np.zeros(a.shape[:2], np.uint8)
    if plain:
        return {"rgba": a, "panel": panel.astype(np.float32), "blur": 0.0,
                "box": panel_box, "w": a.shape[1], "h": a.shape[0]}
    x0, y0, x1, y1 = panel_box
    S = 16
    rr = max(1, round(radius))
    # a rounded rectangle, antialiased: two bars and four discs
    cv2.rectangle(panel, (x0 + rr, y0), (x1 - rr, y1), 255, -1)
    cv2.rectangle(panel, (x0, y0 + rr), (x1, y1 - rr), 255, -1)
    for cx, cy in ((x0 + rr, y0 + rr), (x1 - rr, y0 + rr), (x0 + rr, y1 - rr), (x1 - rr, y1 - rr)):
        cv2.circle(panel, (cx * S, cy * S), rr * S, 255, -1, cv2.LINE_AA, 4)
    return {"rgba": a, "panel": panel.astype(np.float32) / 255, "blur": blur,
            "box": panel_box, "w": a.shape[1], "h": a.shape[0]}

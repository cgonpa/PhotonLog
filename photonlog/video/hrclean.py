"""The HR video without the card: the photo fills the screen, and over it only what the stars need. The name and
the running count at the top left, under them a small histogram of the stars by distance whose axis opens out as
the light-years go by (0 to the distance reached, linear: the near ones squeezed to the left), the loupe under it,
and the HR diagram square at the top right beside them: the middle and the bottom of the photo, where what matters
usually is, stay clear.

It opens on the finished photo with only the watermark; the name comes in, and under it "Analysing the stars in
this frame" with a spinner. With the starless copy ("real") the nebula fades out first, leaving the stars alone on
black (the photo − the starless copy: their colours as the finished photo has them), then the stars fade out too;
without it ("dots") the stars fade out of the photo. The empty diagram and histogram come in, the count in the
words' place. Then the stars come in the nearest first, as in the card style (video/hr.py), one of two ways: their
own pixels switched on over black (each patch of light at the time of the Gaia star in it; the light no Gaia star
claims comes in at the end; the nebula back under them once the sweep is over), or coloured dots over the photo
("dots"). Each time a star lands it lights the diagram and the histogram. Then the nearest, the brightest to us (as
seen from here), the brightest in itself (the top of the diagram) and the farthest are ringed on the photo and on the
diagram, the loupe on each with what it is and how far (a thin line from it to the star, a dashed line on the
histogram at its distance); the Sun comes in, the diagram grows to fill the
lower part of the screen, and the kinds of star are named on it. Last, the diagram goes back to its corner and a
band sweeps it from blue to red, the stars in it bright and the others dim (on the photo too), and the loupe shows
one star of each colour as the photo has it: the brightest with a name, else the brightest (the biggest on the
photo), with little dust in front of it, so the colour on the diagram (corrected for the dust) and in the loupe
agree. Under the loupe, its kind by where it is on the diagram ("Red giant") and its temperature. Meanwhile the
count and the histogram give way to one bar of the stars by colour (the histogram's bars sinking away first, the
panel staying), each colour's part lighting with its share as the band comes to it, and its number in place of the
count. At the end everything fades away and the finished photo is left alone, as the video began: a Reel loops.

Only the stars inside the frame count (the photo is cut to the video's shape): every dot is a star you can see.
The diagram's still parts are drawn once by Chromium, large, and scaled down to the size of the moment.
"""

from __future__ import annotations

import io
import math
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ..cards import i18n, image, post, render as cards_render, words
from ..cards.config import FONT_DIR, GLASS_DESIGN
from ..library import starlight
from . import frames as fr
from . import tour as tr
from .fly import _ring_medians
from .encode import Encoder, VideoError, find_ffmpeg
from .hr import DotLayer, _arrivals, _nice, flash, START
from .watermark import stamped, watermark

TEMPLATES = Path(__file__).resolve().parent / "templates"
STYLES = ("card", "clean")
STARS = ("real", "dots")

# the layout, in 1080 px wide units: the diagram's side grown, the loupe's diameter, the histogram's box (the
# diagram's side small: what is left beside the histogram)
SIZES = {"reel": {"big": 880, "loupe": 280, "hist": (460, 172)},
         "feed34": {"big": 900, "loupe": 240, "hist": (450, 152)},
         "feed": {"big": 840, "loupe": 230, "hist": (440, 144)}}
M = 44                   # px from the sides
GAP = 20                 # px between the histogram and the diagram
HR_CSS = 600             # the diagram's panel is laid out this many px across and drawn to the size of the moment:
                         # its tags have the room they need, whatever its side beside the histogram
HR_PAD = 14              # px inside the diagram's panel
HR_DOT, HR_ALPHA = 2.0, 0.66
PHOTO_DOT, PHOTO_ALPHA, PHOTO_DIM = 1.0, 0.55, 0.8      # the dots style
LOUPE_SRC = 48           # photo px (of the solve) across the loupe, as on the Plate solving page
BINS = 40                # the histogram's bars
SHADOW = 0.8             # how dark the shadow under the words over the photo
# the words' sizes (1080 px wide units), big enough to read on a phone: the name, the count on the line under it,
# the loupe's two lines, the credit, the histogram's title and ticks
NAME_PX, COUNT_PX, LOUPE_PX, LOUPE_2_PX, CREDIT_PX = 42, 31, 32, 26, 21
LOUPE_STEP = 32          # px between the loupe's smaller lines
HEAD_H = round(NAME_PX * 1.25 + COUNT_PX * 1.3)     # the name and the count, top to bottom
HIST_TITLE, HIST_TICK = 21, 18
BAR_H, BAR_PCT = 44, 22  # the colour bar's height and its shares' words

# the opening, in seconds from the first frame: the finished photo alone, the name, the words that the stars are
# being looked at (a spinner after them), the nebula fading out (the stars alone on black), the stars fading out,
# the empty diagram and histogram; the rest of the timeline counts from its end (INTRO)
# (paced for a Reel: the name within the first second, the photo already changing in the second)
TITLE_AT, TITLE_IN = 0.3, 0.6
ANALYSE_AT, ANALYSE_IN = 0.8, 0.5
NEBULA_OUT_AT, NEBULA_OUT = 1.4, 1.2
STARS_OUT_AT, STARS_OUT = 2.8, 1.0
PANELS_AT, PANELS_IN = 3.6, 0.6
SPIN = 1.1               # s for one turn of the spinner
NEBULA_BACK = 1.4        # the nebula back under the stars once the sweep is over (before everything fades away)
INTRO = PANELS_AT + PANELS_IN
# the timeline, in seconds (the fill starts as in the card style, hr.START, and runs quicker)
FILL = 8.0               # the stars coming in, the nearest first
ON = 0.12                # a star's light switching on
SPREAD = 70              # px/s (1080 wide): a big star's halo spreads out from its core this fast, not all at once
WINGS, WING_MIN = 1.5, 4 # a star's faint wings, which come in with it: out to this times its patch's radius, for
                         # a patch this many px (1080 wide) across or more
FLASH_R = 5, 18         # px (1080 wide): a star's light this wide flashes fully, this wide or more a quarter
REST_AFTER, REST_FADE = 0.2, 0.9        # the light no Gaia star claims, after the fill
HOP_FADE = 0.4           # the loupe going from one star to the next
LOUPE_ZOOM = 1.6         # the loupe opens this many times wider than it ends, and closes in on the star
ZOOM_S = 3.0             # s it takes (easing out: quick at first, then slow)
LINE_GROW = 0.6          # s for the line to reach from the loupe to the star
RING_DRAW = 0.4          # s for the ring round the star to draw itself, as the line arrives
MARKS_AT, MARK_GAP = 0.7, 2.4           # the ringed stars (ROLES): time to read each
SUN_AFTER = 1.0          # after the last ring has drawn itself (the last loupe still up)
GROW_AFTER, GROW = 0.6, 1.0             # after the Sun, the diagram grows
REGIONS_AFTER, REGION_GAP, FADE = 0.2, 0.5, 0.5
SHRINK_AFTER = 0.9       # after the last kind of star is named, the diagram goes back to its corner (as long as
                         # it grew) for the sweep, so the stars of nearly the whole photo can be the loupe's
# the sweep from blue to red: the colour bands in BP−RP (library/starlight.py), the photo's other stars fading
SWEEP = tuple(starlight.BANDS.values())
SWEEP_AFTER = 0.3        # after the diagram is back in its corner
SWEEP_IN = 0.5           # the band coming in on the first colour
SWEEP_STOP = 1.7         # s at each colour after the first,
SWEEP_MOVE = 0.6         # the first of them moving over from the one before
SWEEP_OUT = 0.6
SWEEP_DIM = 0.3          # the dots outside the band
HIST_OUT, BAR_IN, BAR_AFTER = 0.45, 0.5, 0.35    # the histogram sinking away, then the colour bar coming in
END_HOLD = 2.0
END_FADE, END_CLEAN = 1.1, 1.2          # everything fading away, then the finished photo alone (the first frame)


def seconds(marks: int = 4, regions: int = 2, colours: int = len(SWEEP)) -> float:
    return INTRO + _timeline(marks, regions, colours)["end"]


def _timeline(marks: int, regions: int, colours: int = len(SWEEP)) -> dict:
    m0 = START + FILL + MARKS_AT
    sun = m0 + max(marks - 1, 0) * MARK_GAP + tr.RING_DRAW + SUN_AFTER
    grow = sun + GROW_AFTER
    r0 = grow + GROW + REGIONS_AFTER
    named_end = r0 + max(regions - 1, 0) * REGION_GAP + FADE
    shrink = named_end + SHRINK_AFTER if colours else math.inf
    sweep = shrink + GROW + SWEEP_AFTER
    out = sweep + SWEEP_IN + colours * SWEEP_STOP
    outro = (out + SWEEP_OUT if colours else named_end) + END_HOLD
    return {"marks": [m0 + i * MARK_GAP for i in range(marks)], "sun": sun, "grow": grow, "shrink": shrink,
            "regions": [r0 + i * REGION_GAP for i in range(regions)],
            # each colour's stop starts (the band moving to it), and when the band leaves
            "sweep": [sweep] + [sweep + SWEEP_IN + j * SWEEP_STOP for j in range(1, colours)], "sweep_out": out,
            "outro": outro, "end": outro + END_FADE + END_CLEAN}


def layout(fmt: str) -> dict:
    """Where everything goes, in 1080 px wide units: the name and the count at the top left, the histogram under
    them and the loupe under it, the diagram beside them at the top right. Grown, in a Reel the diagram keeps to the
    left: Instagram's buttons run down the right of its lower half (SAFE_RIGHT)."""
    from .make import FORMATS, SAFE, SAFE_RIGHT, safe_bottom

    W, H = FORMATS[fmt]
    z = SIZES[fmt]
    top, bottom = SAFE[fmt][0] + 12, H - safe_bottom(fmt)
    hw, hh = z["hist"]
    D = z["loupe"]
    B = z["big"]
    S = W - 2 * M - hw - GAP
    gy = top + HEAD_H + 20
    right = SAFE_RIGHT[fmt]
    win_y = gy + hh + CREDIT_PX + 16
    return {"W": W, "H": H, "top": top,
            "hist": (M, gy, hw, hh),
            # the 3-D window (video/hr3d.py): under the histogram's credit, down to the diagram's foot, in the loupe's
            # place while the stars come in
            "win": (M, win_y, hw, gy + S - win_y),
            # under the histogram and its credit, low enough that its words run under the diagram, not into it
            "loupe": (M + D / 2, max(gy + hh + CREDIT_PX + 36 + D / 2, gy + S - D / 2), D),
            "hr": (W - M - S, gy, S),
            "big": (M if right else (W - B) / 2, bottom - B, B)}


# --- words over the photo -------------------------------------------------------------------------------------------

_FONTS: dict = {}


def _font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    key = (weight, size)
    if key not in _FONTS:
        path = FONT_DIR / {"regular": "Inter-Regular.ttf", "medium": "Inter-Medium.ttf",
                           "semibold": "Inter-SemiBold.ttf"}[weight]
        _FONTS[key] = ImageFont.truetype(str(path), size) if path.exists() else ImageFont.load_default(size)
    return _FONTS[key]


INK = (245, 246, 248, 255)
INK_2 = (236, 239, 245, 200)
INK_3 = (236, 239, 245, 150)


def text_sprite(parts: list[tuple[str, str, tuple]], size: int, shadow: bool = True) -> dict:
    """A line of words, [(text, weight, rgba)], with a soft dark shadow under it so it reads on the photo:
    {"rgba": premultiplied h×w×4 float32, "w", "h", "pad"} (pad: the shadow's room round the text's box)."""
    pad = max(2, round(size * 0.35)) if shadow else 1
    width = sum(_font(wt, size).getlength(t) for t, wt, _ in parts)
    asc, desc = _font(parts[0][1], size).getmetrics()
    img = Image.new("RGBA", (round(width) + 2 * pad + 2, asc + desc + 2 * pad), (0, 0, 0, 0))
    dr = ImageDraw.Draw(img)
    x = float(pad)
    for t, wt, col in parts:
        dr.text((x, pad), t, font=_font(wt, size), fill=col)
        x += _font(wt, size).getlength(t)
    a = np.asarray(img, np.float32) / 255
    if shadow:
        sh = np.asarray(img.getchannel("A").filter(ImageFilter.GaussianBlur(size * 0.16)), np.float32) / 255
        sh = np.clip(sh * 1.6, 0, 1) * SHADOW
        out = np.zeros_like(a)
        out[..., 3] = sh                                    # black, so its colour is nothing
        al = a[..., 3:4]
        out[..., :3] = a[..., :3] * al
        out[..., 3:4] = al + out[..., 3:4] * (1 - al)
        a = out
    else:
        a[..., :3] *= a[..., 3:4]
    return {"rgba": a, "w": a.shape[1], "h": a.shape[0], "pad": pad}


def lay(frame: np.ndarray, sp: dict | None, x: float, y: float, k: float = 1.0) -> None:
    """A premultiplied sprite over the frame with its top left at (x, y), clipped to the frame, faded by k."""
    if sp is None or k <= 0.003:
        return
    a = sp["rgba"]
    H, W = frame.shape[:2]
    x, y = round(x) + sp.get("ox", 0), round(y) + sp.get("oy", 0)      # (ox, oy: a Scaled layer's empty margin cut off)
    h, w = a.shape[:2]
    fx0, fy0, fx1, fy1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
    if fx0 >= fx1 or fy0 >= fy1:
        return
    a = a[fy0 - y:fy1 - y, fx0 - x:fx1 - x]
    roi = frame[fy0:fy1, fx0:fx1]
    out = roi * (1 - a[..., 3:4] * k) + a[..., :3] * (255 * k)
    frame[fy0:fy1, fx0:fx1] = u8(out)


def spinner(frame: np.ndarray, cx: float, cy: float, r: float, t: float, k: float) -> None:
    """A ring of dots going round, the brightest at the head, fading behind it."""
    n = 10
    dot = max(1.5, r * 0.22)
    x0, y0 = int(cx - r - dot - 2), int(cy - r - dot - 2)
    x1, y1 = int(cx + r + dot + 3), int(cy + r + dot + 3)
    if x0 < 0 or y0 < 0 or x1 > frame.shape[1] or y1 > frame.shape[0] or k <= 0.003:
        return
    roi = frame[y0:y1, x0:x1].astype(np.float32)
    head = (t / SPIN) % 1.0 * n
    sub = 4                                  # cv2 draws at 1/16 px
    for j in range(n):
        a = math.tau * j / n - math.pi / 2
        alpha = k * (0.15 + 0.85 * max(0.0, 1 - ((head - j) % n) / (n * 0.8)))
        ov = roi.copy()
        cv2.circle(ov, (round((cx + r * math.cos(a) - x0) * 2 ** sub), round((cy + r * math.sin(a) - y0) * 2 ** sub)),
                   round(dot * 2 ** sub), (245, 246, 248), -1, cv2.LINE_AA, sub)
        roi += (ov - roi) * alpha
    frame[y0:y1, x0:x1] = np.clip(roi, 0, 255).astype(np.uint8)


def u8(a: np.ndarray) -> np.ndarray:
    """A float picture (0 … 255 and a little over, never under) as uint8, rounded and clipped, in one pass."""
    return cv2.convertScaleAbs(a)


def _round_rect(w: int, h: int, r: float) -> np.ndarray:
    """An antialiased rounded rectangle's cover, h×w float32 0..1."""
    S = 16
    m = np.zeros((h, w), np.uint8)
    rr = max(1, round(r))
    cv2.rectangle(m, (rr, 0), (w - 1 - rr, h - 1), 255, -1)
    cv2.rectangle(m, (0, rr), (w - 1, h - 1 - rr), 255, -1)
    for cx, cy in ((rr, rr), (w - 1 - rr, rr), (rr, h - 1 - rr), (w - 1 - rr, h - 1 - rr)):
        cv2.circle(m, (cx * S, cy * S), rr * S, 255, -1, cv2.LINE_AA, 4)
    return m.astype(np.float32) / 255


def _backing(w: int, h: int, r: float, alpha: float = 0.5) -> dict:
    """A dark rounded panel with a faint edge, as a sprite."""
    cover = _round_rect(w, h, r)
    inner = np.zeros_like(cover)
    inner[1:-1, 1:-1] = _round_rect(w - 2, h - 2, max(1, r - 1))
    edge = np.clip(cover - inner, 0, 1)
    a = np.zeros((h, w, 4), np.float32)
    a[..., 3] = cover * alpha + edge * 0.16 * (1 - alpha)
    a[..., :3] = (edge * 0.16)[..., None]
    return {"rgba": a, "w": w, "h": h}


def draw_line(frame: np.ndarray, p0, p1, color, width: float, alpha: float) -> None:
    """An antialiased line with a soft dark halo, faded by alpha."""
    if alpha <= 0.003:
        return
    H, W = frame.shape[:2]
    pad = int(width * 3 + 4)
    x0, y0 = max(0, int(min(p0[0], p1[0])) - pad), max(0, int(min(p0[1], p1[1])) - pad)
    x1, y1 = min(W, int(max(p0[0], p1[0])) + pad + 1), min(H, int(max(p0[1], p1[1])) + pad + 1)
    if x0 >= x1 or y0 >= y1:
        return
    S = 16
    a, b = (round((p0[0] - x0) * S), round((p0[1] - y0) * S)), (round((p1[0] - x0) * S), round((p1[1] - y0) * S))
    m = np.zeros((y1 - y0, x1 - x0), np.uint8)
    halo = np.zeros_like(m)
    cv2.line(halo, a, b, 255, max(1, round(width + 3)), cv2.LINE_AA, 4)
    cv2.line(m, a, b, 255, max(1, round(width)), cv2.LINE_AA, 4)
    ha = cv2.GaussianBlur(halo, (0, 0), 1.2 + width * 0.5).astype(np.float32) * (0.4 * alpha / 255)
    la = m.astype(np.float32) * (alpha / 255)
    roi = frame[y0:y1, x0:x1].astype(np.float32)
    roi *= (1 - ha)[..., None]
    roi += (np.asarray(color, np.float32)[None, None, :] - roi) * la[..., None]
    frame[y0:y1, x0:x1] = np.clip(roi, 0, 255).astype(np.uint8)


class DistHist:
    """The histogram of the stars by distance on its dark panel: box (x, y, w, h) in 1080 px wide units, s frame px
    per unit. Its axis runs from 0 to the span it is given, linear, with 2 to 5 round ticks; the stars beyond the
    span are left out of the bars."""

    def __init__(self, box: tuple[float, float, float, float], s: float, lang: str, bins: int = BINS):
        self.box, self.s, self.bins = box, s, bins
        self.back = _backing(round(box[2] * s), round(box[3] * s), 18 * s, 0.5)
        self.unit = i18n.gl("hrv_ly", lang)
        self.title_words = i18n.gl("hrv_hist", lang)
        self.cache: dict[tuple, dict] = {}
        self.rgb: dict[int, np.ndarray] = {}

    def text(self, text: str, size: float, weight: str = "regular", ink=INK_3) -> dict:
        key = (text, size, weight)
        sp = self.cache.get(key)
        if sp is None:
            if len(self.cache) > 96:
                self.cache.clear()
            self.cache[key] = sp = text_sprite([(text, weight, ink)], round(size * self.s), shadow=False)
        return sp

    def draw(self, frame: np.ndarray, ly: np.ndarray, span: float, title: str | None = None,
             note: str | None = None, k: float = 1.0, lines=(), tall: float = 1.0, back: bool = True,
             bars: bool = True) -> None:
        """The bars of the distances ly, the axis 0 to span, the title at the top left (default: "Stars by
        distance") and a note at the top right, all faded by k; lines: [(ly, alpha)], a dashed upright line at each
        distance (the loupe's star; past the span, at the axis' end); tall: the bars' height, 0..1 (sinking away);
        back: with its dark panel; bars: False, only the panel and its words (the 3-D view in their place)."""
        if k <= 0.003:
            return
        s, bins = self.s, self.bins
        gx, gy, gw, gh = self.box
        x0, y0 = gx * s, gy * s
        if back:
            lay(frame, self.back, x0, y0, k)
        tt = self.text(title or self.title_words, HIST_TITLE, "semibold", INK_2)
        lay(frame, tt, x0 + 14 * s - tt["pad"], y0 + 10 * s - tt["pad"], k)
        if note:
            nt = self.text(note, HIST_TICK)
            lay(frame, nt, x0 + (gw - 14) * s - nt["w"] + nt["pad"], y0 + 11 * s - nt["pad"], k)
        if not bars:
            return
        top = y0 + (HIST_TITLE + 22) * s
        base = y0 + (gh - HIST_TICK - 18) * s
        left, width = x0 + 16 * s, (gw - 32) * s
        counts, _ = np.histogram(ly, bins=bins, range=(0, span))
        peak = max(int(counts.max()) if len(counts) else 0, 5)
        bw = width / bins
        for j, c in enumerate(counts):
            if not c:
                continue
            h = (base - top) * c / peak * tall
            mid = span * (j + 0.5) / bins
            key_ = int(math.log10(max(mid, 1)) * 40)
            rgb = self.rgb.setdefault(key_, np.asarray(fr.hex_rgb(cards_render.dist_color(mid)), np.float32))
            xa, xb = int(round(left + j * bw + 1)), int(round(left + (j + 1) * bw - 1))
            ya, yb = int(round(base - h)), int(round(base))
            if xb > xa and yb > ya:
                roi = frame[ya:yb, xa:xb].astype(np.float32)
                frame[ya:yb, xa:xb] = (roi * (1 - 0.9 * k) + rgb * (0.9 * k)).astype(np.uint8)
        for v, a in lines:
            a *= k
            if a <= 0.003:
                continue
            xc = left + width * min(max(v / span, 0.0), 1.0)
            dash, gap, half = 7 * s, 5 * s, max(1.0, 1.1 * s)
            y = top - 4 * s
            while y < base:
                ya, yb = int(round(y)), int(round(min(y + dash, base)))
                for hw, ink, ka in ((half + 1.5 * s, 0.0, 0.5 * a), (half, 255.0, 0.95 * a)):  # a dark edge, then white
                    xa, xb = int(round(xc - hw)), max(int(round(xc + hw)), int(round(xc - hw)) + 1)
                    roi = frame[ya:yb, xa:xb].astype(np.float32)
                    frame[ya:yb, xa:xb] = (roi + (ink - roi) * ka).astype(np.uint8)
                y += dash + gap
        grey = np.asarray((150, 152, 158), np.float32)

        def rule(ya, yb, xa, xb):
            roi = frame[ya:yb, xa:xb].astype(np.float32)
            frame[ya:yb, xa:xb] = (roi + (grey - roi) * k).astype(np.uint8)
        rule(int(base), int(base) + max(1, round(s)), int(left), int(left + width))
        # ticks at a round step, 2 to 4 of them (their words are big enough to read on a phone): 0, 1,000, 2,000 …
        # as the axis opens out
        e = 10 ** math.floor(math.log10(span))
        step = next(m * e for m in (0.5, 1, 2, 5, 10) if span / (m * e) <= 3.5)
        v = step
        while v <= span * 1.0001:
            tx = left + width * v / span
            rule(int(base), int(base + 6 * s), int(tx), int(tx) + max(1, round(s)))
            sp = self.text(f"{int(v):,} {self.unit}" if v >= 1 else f"{v:g} {self.unit}", HIST_TICK)
            lay(frame, sp, min(tx - sp["w"] / 2, left + width - sp["w"] + 6 * s), base + 7 * s, k)
            v += step
        lay(frame, self.text("0", HIST_TICK), left - 3 * s, base + 7 * s, k)


def _pct(x: float) -> str:
    return "<1%" if 0 < x < 0.005 else f"{round(x * 100)}%"


class ColourBar:
    """The stars by colour on the histogram's panel, for the sweep: one bar split into the colour bands (SWEEP) by
    how many stars each has (counts), each part faint until the band comes to it, then lit in its colour with its
    share under it (the band's own always, the others when they fit). Its note says how many have a colour when
    some of the stars counted (of: how many) have none."""

    def __init__(self, hist: DistHist, counts: list[int], of: int, lang: str):
        self.hist, self.s = hist, hist.s
        total = max(sum(counts), 1)
        self.share = [c / total for c in counts]
        self.rgb = [np.asarray(fr.hex_rgb(cards_render.star_rgb((lo + hi) / 2)), np.float32) for lo, hi in SWEEP]
        self.title = i18n.gl("hrv_colours", lang)
        self.note = i18n.gl("hrv_colours_of", lang, n=f"{sum(counts):,}") if sum(counts) < of else ""
        self.words = [{ink: text_sprite([(_pct(sh), "semibold", ink)], round(BAR_PCT * self.s), shadow=False)
                       for ink in (INK, INK_3)} for sh in self.share]

    def draw(self, frame: np.ndarray, lit: list[float], current: int | None, k: float) -> None:
        """lit: how far each band's part is lit, 0..1; current: the band the sweep is on (None after it). Without
        the panel under it: the histogram's stays there through the change."""
        if k <= 0.003:
            return
        s, hist = self.s, self.hist
        gx, gy, gw, gh = hist.box
        x0, y0 = gx * s, gy * s
        tt = hist.text(self.title, HIST_TITLE, "semibold", INK_2)
        lay(frame, tt, x0 + 14 * s - tt["pad"], y0 + 10 * s - tt["pad"], k)
        if self.note:
            nt = hist.text(self.note, HIST_TICK)
            lay(frame, nt, x0 + (gw - 14) * s - nt["w"] + nt["pad"], y0 + 11 * s - nt["pad"], k)
        left, width = x0 + 16 * s, (gw - 32) * s
        ya, yb = int(round(y0 + (HIST_TITLE + 34) * s)), int(round(y0 + (HIST_TITLE + 34 + BAR_H) * s))
        parts, x = [], left
        for sh, rgb, on in zip(self.share, self.rgb, lit):
            w = width * sh
            xa, xb = int(round(x + 1)), int(round(x + w - 1))
            if xb > xa:
                a = (0.16 + 0.74 * on) * k
                roi = frame[ya:yb, xa:xb].astype(np.float32)
                frame[ya:yb, xa:xb] = (roi * (1 - a) + rgb * a).astype(np.uint8)
            parts.append((x + w / 2, w))
            x += w

        def spot(j: int, ink) -> tuple[dict, float]:
            sp = self.words[j][ink]
            cx = min(max(parts[j][0], left + sp["w"] / 2 - sp["pad"]), left + width - sp["w"] / 2 + sp["pad"])
            return sp, cx - sp["w"] / 2
        taken = []
        if current is not None and lit[current] > 0.003:
            sp, xl = spot(current, INK)
            taken.append((xl, xl + sp["w"]))
            lay(frame, sp, xl, yb + 8 * s - sp["pad"], k * lit[current])
        for j, on in enumerate(lit):
            if j == current or on <= 0.003:
                continue
            sp, xl = spot(j, INK_3)
            if sp["w"] - 2 * sp["pad"] > parts[j][1] - 6 * s or any(xl < b and xl + sp["w"] > a for a, b in taken):
                continue
            lay(frame, sp, xl, yb + 8 * s - sp["pad"], k * on)


# --- the photo's stars, switched on one by one ------------------------------------------------------------------------

class RealStars:
    """The photo as the starless copy plus each star's light, at the video's size (library/starlight.py): the light
    of each patch at the time of the earliest star in it (xs, ys, times: the stars in frame px), the rest at `rest`;
    during the sweep only the light of the stars whose colour (dust-corrected BP−RP, NaN: none) is in the band."""

    def __init__(self, photo: np.ndarray, bare: np.ndarray, xs, ys, times, colours, rest: float, s: float = 1.0,
                 mags=None):
        # a patch two stars fall in is the brighter one's (mags: Gaia G), its light: a faint nearer star in a bright
        # one's glow would bring all of it in early
        tints = [fr.hex_rgb(cards_render.star_rgb(c)) if c == c and (mags is None or g <= starlight.TINT_G_MAX)
                 else (np.nan,) * 3 for c, g in zip(colours, mags if mags is not None else colours)]
        self.bare, light, owner = starlight.split(photo, bare, xs, ys, times if mags is None else mags, tints)
        self.stars = light.copy()                # all the stars over black, for the opening (the cores recoloured)
        # a big star's halo: the median of each ring round it (smooth, round, blind to the fainter stars in it), out to
        # WINGS times its patch's radius, fading. It comes in with the big star, past its patch and under the fainter
        # stars in it too, which keep only their own light over it: else the halo shows as a ragged disc, holed where
        # they are, until they and the rest come in. The bigger star's where two overlap.
        H, W = owner.shape
        xs, ys = np.asarray(xs, np.float32), np.asarray(ys, np.float32)
        area = np.bincount(owner[owner >= 0], minlength=len(xs))
        r = np.sqrt(area / math.pi)
        base = np.zeros_like(light)
        base_of = np.full(owner.shape, -1, np.int32)
        for j in np.argsort(r):
            if r[j] < WING_MIN * s:
                continue
            R = r[j] * (1 + WINGS)
            x0, y0 = max(0, int(xs[j] - R)), max(0, int(ys[j] - R))
            x1, y1 = min(W, int(xs[j] + R) + 2), min(H, int(ys[j] + R) + 2)
            if x0 >= x1 or y0 >= y1:
                continue
            gy, gx = np.mgrid[y0:y1, x0:x1]
            d = np.hypot(gx - xs[j], gy - ys[j])
            bins = np.minimum(d, R + 1).astype(np.int32)
            lit = light[y0:y1, x0:x1]
            halo = np.minimum(lit, _ring_medians(bins, lit, np.ones(bins.shape, bool), int(R) + 2)[bins])
            k = np.clip((R - d) / (R - r[j]), 0, 1)
            k = (k * k * (3 - 2 * k))[..., None]
            take = (owner[y0:y1, x0:x1] != j) & (k[..., 0] > 0)
            base[y0:y1, x0:x1][take] = (halo * k)[take]
            base_of[y0:y1, x0:x1][take] = j
        # the rest of the light: each patch's own (by its star) or no star's (the sky's too: it fades in slowly, all
        # at once, one number for all of it)
        self.light = light - base
        # each star's pixels, by its star's time and colour, the farther from the star the later and the slower (a
        # big star's halo opens out from its core instead of popping in)
        self.idx = np.flatnonzero(owner >= 0)
        self.when, self.ramp, self.colour = self._timing(self.idx, owner, xs, ys, times, colours, s)
        self.s_bare = self.bare.reshape(-1, 3)[self.idx]
        self.s_light = self.light.reshape(-1, 3)[self.idx]
        self.b_idx = np.flatnonzero(base_of >= 0)
        self.b_when, self.b_ramp, self.b_colour = self._timing(self.b_idx, base_of, xs, ys, times, colours, s)
        self.b_light = base.reshape(-1, 3)[self.b_idx]
        # each star's light, how wide (its patch as a disc's radius): the flash on a big one, quieter
        r = r / s
        self.flash_gain = np.clip(1 - 0.75 * (r - FLASH_R[0]) / (FLASH_R[1] - FLASH_R[0]), 0.25, 1).astype(np.float32)
        self.rest = rest

    @staticmethod
    def _timing(idx, owner, xs, ys, times, colours, s):
        own = owner.ravel()[idx]
        py, px = np.divmod(idx, owner.shape[1])
        lag = np.hypot(px - xs[own], py - ys[own]) / (SPREAD * s)
        return (np.asarray(times, np.float32)[own] + lag, (ON + lag).astype(np.float32),
                np.asarray(colours, np.float32)[own])

    @staticmethod
    def _on(t, when, ramp, colour, band):
        on = np.clip((t - when) / ramp, 0.0, 1.0)
        on = on * on * (3 - 2 * on)
        if band:                                 # only the band's stars; the others (and those with no colour) fade
            lo, hi, ka = band
            with np.errstate(invalid="ignore"):
                inside = np.nan_to_num(np.clip(np.minimum(colour - lo, hi - colour) / 0.06 + 0.5, 0, 1))
            on *= 1 - ka * (1 - inside)
        return on

    def frame(self, t: float, band: tuple[float, float, float] | None = None, nebula: float = 1.0) -> np.ndarray:
        """nebula: how much of the starless copy under the stars (0: black)."""
        k_late = min(max((t - self.rest) / REST_FADE, 0.0), 1.0)
        if band:
            k_late *= 1 - band[2]                # no colour: outside every band
        out = cv2.scaleAdd(self.light, k_late, self.bare if nebula >= 1 else self.bare * nebula)
        flat = out.reshape(-1, 3)
        flat[self.idx] = self.s_bare * nebula + self.s_light * self._on(t, self.when, self.ramp, self.colour, band)[:, None]
        flat[self.b_idx] += self.b_light * self._on(t, self.b_when, self.b_ramp, self.b_colour, band)[:, None]
        return out


# --- the diagram, drawn once large ------------------------------------------------------------------------------------

def _shoot_panel(html: str, side: int, scale: float, layers: list[tuple[str, int]],
                 height: int | None = None) -> tuple[np.ndarray, dict]:
    """The diagram's panel (side × side css px, or side × height, at scale) as it stands and each layer alone, on transparent,
    full panel size: premultiplied h×w×4 float32 each."""
    from playwright.sync_api import sync_playwright

    def grab(png: bytes) -> np.ndarray:
        a = np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"), np.float32) / 255
        a[..., :3] *= a[..., 3:4]
        return a

    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        page_path = Path(tmp) / "hr_panel.html"
        page_path.write_text(html, encoding="utf-8")
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": side, "height": height or side}, device_scale_factor=scale)
            page.goto(page_path.as_uri(), wait_until="load")
            page.evaluate("document.fonts.ready")
            page.wait_for_timeout(150)
            clip = {"x": 0, "y": 0, "width": side, "height": height or side}
            base = grab(page.screenshot(clip=clip, omit_background=True))
            for sel, i in layers:
                page.evaluate("""([sel, i]) => {
                    document.documentElement.classList.add("layer");
                    document.querySelectorAll(".on").forEach((e) => e.classList.remove("on"));
                    document.querySelectorAll(sel)[i].classList.add("on");
                }""", [sel, i])
                out[(sel, i)] = grab(page.screenshot(clip=clip, omit_background=True))
            browser.close()
    return base, out


class Scaled:
    """A large premultiplied layer, scaled down to the size asked for (the last few kept)."""

    def __init__(self, rgba: np.ndarray):
        self.rgba = rgba
        self.cache: dict[int, dict] = {}

    def at(self, px: int) -> dict | None:
        if px in self.cache:
            return self.cache[px]
        a = self.rgba if px == self.rgba.shape[0] else cv2.resize(self.rgba, (px, px), interpolation=cv2.INTER_AREA)
        # a layer is mostly empty (a ring's name, the Sun): only the part with something in it is laid
        ys, xs = np.nonzero(a[..., 3] > 0)
        sp = None
        if len(xs):
            x0, y0 = int(xs.min()), int(ys.min())
            sp = {"rgba": a[y0:ys.max() + 1, x0:xs.max() + 1], "ox": x0, "oy": y0}
        if len(self.cache) > 6:
            self.cache.pop(next(iter(self.cache)))
        self.cache[px] = sp
        return sp


# --- the loupe --------------------------------------------------------------------------------------------------------

# a star's kind by where it is on the diagram: the main sequence (M_G by dust-corrected BP−RP, Pecaut & Mamajek's
# dwarfs, about), and its temperature by its colour (about, for dwarfs: as the diagram's axis, cards/render.py)
MAIN_SEQ = ((-0.35, -3.4), (-0.2, -1.5), (0.0, 0.8), (0.2, 1.9), (0.42, 2.6), (0.59, 3.3), (0.82, 4.6), (0.98, 5.6),
            (1.4, 7.0), (1.84, 8.2), (2.6, 10.3), (3.5, 12.5))
KELVIN = ((-0.4, 30000), (-0.2, 15000), (0.0, 10000), (0.35, 7500), (0.73, 6000), (0.98, 5200), (1.4, 4400),
          (1.75, 4000), (2.2, 3500), (3.0, 3000), (3.5, 2800))


def star_kind(c: float, mg: float, lang: str) -> tuple[str, str]:
    """("Red giant", "about 3,800 K") for a star of dust-corrected BP−RP c and absolute magnitude mg."""
    band = next((k for k, (lo, hi) in starlight.BANDS.items() if c < hi), "red")
    above = float(np.interp(c, *zip(*MAIN_SEQ))) - mg          # magnitudes brighter than a dwarf of its colour
    if above < -4:
        key = "hrv_wd"
    elif above > 1.5 and mg < -4.5:
        key = f"hrv_super_{band}"
    elif above > (1.5 if c >= 0.6 else 2.0):
        key = f"hrv_giant_{band}"
    else:
        key = f"hrv_ms_{band}"
    k = 10 ** float(np.interp(c, [a for a, _ in KELVIN], [math.log10(b) for _, b in KELVIN]))
    k = round(k, -3 if k >= 10000 else -2)
    return i18n.gl(key, lang), i18n.gl("hrv_temp", lang, k=f"{int(k):,}")


def _around(a: tuple, b: tuple, box: tuple) -> list[tuple[tuple, tuple]]:
    """The parts of the line a→b outside the box (x0, y0, x1, y1): a line that would cross the words under the loupe
    goes round them (Liang–Barsky)."""
    t0, t1 = 0.0, 1.0
    dx, dy = b[0] - a[0], b[1] - a[1]
    for q, r in ((-dx, a[0] - box[0]), (dx, box[2] - a[0]), (-dy, a[1] - box[1]), (dy, box[3] - a[1])):
        if q == 0:
            if r < 0:
                return [(a, b)]
        elif q < 0:
            t0 = max(t0, r / q)
        else:
            t1 = min(t1, r / q)
    if t0 >= t1:
        return [(a, b)]
    at = lambda t: (a[0] + dx * t, a[1] + dy * t)      # noqa: E731
    return [(p, q) for p, q in ((a, at(t0)), (at(t1), b)) if math.dist(p, q) > 4]


# --- the ringed stars -------------------------------------------------------------------------------------------------

# in the order the loupe visits them: the nearest, the brightest as seen from here (apparent), the brightest in itself
# (absolute: the top of the diagram), the farthest
ROLES = ("dist_nearest", "hrv_bright_us", "hrv_bright_self", "dist_farthest")
CLUSTER_ROOM = 1.3      # a cluster's stars count as bright in themselves out to this times its catalogue distance


def _times(x: float) -> str:
    """How many Suns: 0.31 → '0.3', 2.54 → '2.5', 1234 → '1,200' (two significant figures)."""
    return words._short(x) if x < 10 else f"{int(words._round_sig(x, 2)):,}"


def _marks(d: dict, points: list[list], seen: list[tuple], lang: str, cluster_ly: float | None = None) -> list[dict]:
    """The ringed stars among the stars seen (cards/render._seen_stars' tuples) that are on the diagram, one entry a
    star with all it is, in ROLES' order: [{bp_rp, mg, color, x, y (photo px of the solve), i (index into
    d["stars"]), label (beside it on the diagram), title (under the loupe)}]. The farthest and the brightest in
    itself are no farther than the 99th percentile's distance: a far star whose distance Gaia overestimates would
    look brighter than it is. cluster_ly: a star cluster's catalogue distance; its giants may lie past that
    percentile (M15's do), so the brightest in itself may be as far as CLUSTER_ROOM times it. The brightest in
    itself is inside the diagram's frame: a bad dust correction can lift a star far over its top."""
    by_index = {p[0]: p for p in points}
    seen = [st for st in seen if st[6] in by_index]
    if not seen:
        return []
    cap = d.get("farthest") or max(seen)[0]
    sane = [st for st in seen if st[0] <= cap] or seen
    on_chart = lambda st: (cards_render.HR_X[0] <= by_index[st[6]][1] <= cards_render.HR_X[1]      # noqa: E731
                           and cards_render.HR_Y[0] <= by_index[st[6]][2] <= cards_render.HR_Y[1])
    self_cap = max(cap, CLUSTER_ROOM * cluster_ly) if cluster_ly else cap
    bright = [st for st in seen if st[0] <= self_cap and on_chart(st)] or sane
    us = min(seen, key=lambda st: st[3])
    picks: dict[int, tuple[tuple, list[str]]] = {}
    for st, role in zip((min(seen), us, min(bright, key=lambda st: by_index[st[6]][2]), max(sane)), ROLES):
        picks.setdefault(st[6], (st, []))[1].append(role)
    marks = []
    for st, roles in sorted(picks.values(), key=lambda v: min(ROLES.index(r) for r in v[1])):
        p = by_index[st[6]]
        words_ = " · ".join(i18n.gl(r, lang) for r in roles)
        marks.append({"bp_rp": p[1], "mg": p[2], "color": cards_render.dist_color(st[0]), "x": st[4], "y": st[5],
                      "i": st[6], "roles": roles, "label": words_.lower() if lang == "en" else words_[0] + words_[1:].lower(),
                      "title": words_[0] + words_[1:].lower()})
    return marks


# --- the render -------------------------------------------------------------------------------------------------------

def render_clean_video(key: str, file: str, fmt: str = "reel", lang: str = "en", draft: bool = False, fps: int = 60,
                       res: int = 1080, stars: str = "real", progress=None, cancelled=None, log=print, speed: float = 1.0,
                       hr3d: str = "off") -> dict:
    """Render the clean HR video of one image. stars: "real" (needs the starless copy; else dots) or "dots".
    hr3d: the stars in 3-D too (video/hr3d.py): "hist" in the histogram's place, "window" sliding in under it while
    they come in, or "off". Returns {"video": Path, "cover": Path | None, "seconds", "frames"}."""
    from ..library import stardist
    from .make import DRAFT_SCALE, _facts, _ffmpeg_config, option_tags, video_name

    lang = i18n.norm_lang(lang)
    gl = lambda k, **kw: i18n.gl(k, lang, **kw)      # noqa: E731
    ffmpeg = find_ffmpeg(_ffmpeg_config())
    t0 = time.time()
    f = _facts(key, file)
    d = post._stardist(f, skipped := [])
    if not d:
        raise VideoError(skipped[0].split(": ", 1)[-1] if skipped else "No stars with a distance in this image.")
    if stars == "real" and not f["starless"]:
        stars = "dots"
    session = post.session_for(f, {})
    ctx = cards_render._glass_context(session, None, lang, "hr")
    src: Image.Image = ctx["_src"]
    obj = ctx["obj"]

    L = layout(fmt)
    scale = DRAFT_SCALE if draft else res / 1080
    W, H = round(L["W"] * scale) // 2 * 2, round(L["H"] * scale) // 2 * 2
    s = W / L["W"]

    # the photo cut to the video's shape, round the cover's focus; the stars of the solve in frame px
    l, t_, r, b = image.crop_box(src.size, session.focus, 1.0, (W, H))
    photo = np.asarray(src.crop((l, t_, r, b)).resize((W, H), Image.Resampling.LANCZOS))
    kf = W / (r - l)
    sx, sy = src.width / d["width"], src.height / d["height"]
    fx = lambda x: (x * sx - l) * kf      # noqa: E731
    fy = lambda y: (y * sy - t_) * kf     # noqa: E731
    in_frame = [i for i, st in enumerate(d["stars"]) if 2 <= fx(st[0]) <= W - 2 and 2 <= fy(st[1]) <= H - 2]
    if len(in_frame) < 50:
        raise VideoError("Too few stars with a distance from Gaia in the frame.")
    keep = set(in_frame)
    points = [p for p in stardist.hr_points(d["stars"]) if p[0] in keep]
    if len(points) < 50:
        raise VideoError("Too few stars with a colour and a distance from Gaia for an HR diagram.")

    # where the words and panels are, in frame px: a star under them can't be ringed or shown in the loupe
    hx, hy, S = L["hr"]
    lx, ly_, D = L["loupe"]
    gx, gy, gw, gh = L["hist"]
    covered = [((hx - 10) * s, (hy - 10) * s, (hx + S + 10) * s, (hy + S + 10) * s),
               ((lx - D / 2 - 30) * s, (ly_ - D / 2 - 30) * s, (lx + D / 2 + 30) * s, (ly_ + D / 2 + 30) * s),
               ((lx - D / 2 - 30) * s, (ly_ + D / 2) * s, (lx - D / 2 + 520) * s, (ly_ + D / 2 + 110) * s),
               ((gx - 10) * s, (L["top"] - 10) * s, (gx + gw + 10) * s, (gy + gh + 40) * s)]
    clear = lambda x, y: all(not (a <= x <= c and b_ <= y <= e) for a, b_, c, e in covered) \
        and 40 * s < x < W - 40 * s and 40 * s < y < H - 40 * s     # noqa: E731
    seen = [(st[2], 0.0, 0.0, st[3], st[0], st[1], i) for i, st in enumerate(d["stars"])
            if i in keep and clear(fx(st[0]), fy(st[1]))]
    tg = f["target"]
    marks = _marks(d, points, seen, lang, tg.get("distance_ly") if tg.get("category") == "Star Cluster" else None)
    title_of = {m["i"]: m["title"] for m in marks}
    # the brightest two: how many Suns of light (in Gaia's G, from the diagram's absolute magnitude)
    sun_times = {m["i"]: _times(10 ** ((cards_render.SUN_MG - m["mg"]) / 2.5)) for m in marks
                 if {"hrv_bright_us", "hrv_bright_self"} & set(m["roles"])}

    # the arrivals: every star in the frame with a distance comes in by it (the ones without a colour light the
    # photo and the histogram, not the diagram)
    farthest = d.get("farthest") or max(d["stars"][i][2] for i in in_frame)
    all_pts = [[i, None, None, False] for i in in_frame]
    times_all, reached = _arrivals(d["stars"], all_pts, farthest, FILL)
    t_of = dict(zip(in_frame, times_all))
    order_t = np.sort(times_all)
    ly_all = np.array([d["stars"][i][2] for i in in_frame])
    t_arr = np.array([t_of[i] for i in in_frame])

    # the diagram's panel, drawn once at its grown size
    B = L["big"][2]
    inner = HR_CSS - 2 * HR_PAD
    svg = cards_render._hr_svg(points, marks, lang, inner, inner, with_dots=False)
    regions = svg.count('class="region"')

    # one star of each colour for the sweep, clear of the words and of the diagram (back in its corner by then)
    named = set()
    for nm in d.get("named") or []:
        near = min(in_frame, key=lambda i: (d["stars"][i][0] - nm["x"]) ** 2 + (d["stars"][i][1] - nm["y"]) ** 2)
        if (d["stars"][near][0] - nm["x"]) ** 2 + (d["stars"][near][1] - nm["y"]) ** 2 <= 16:
            named.add(near)
    picks = []                                   # ((BP−RP from, to), star index)
    for lo, hi in SWEEP:
        cands = [p[0] for p in points if lo <= p[1] < hi and d["stars"][p[0]][4] is not None
                 and lo <= d["stars"][p[0]][4] < hi
                 and clear(fx(d["stars"][p[0]][0]), fy(d["stars"][p[0]][1]))]
        if cands:
            picks.append(((lo, hi), min(cands, key=lambda i: (i not in named, d["stars"][i][3]))))
    tl = _timeline(len(marks), regions, len(picks))
    env = Environment(loader=FileSystemLoader([str(TEMPLATES), str(cards_render.TEMPLATE_DIR)]),
                      autoescape=select_autoescape(["html", "j2"]))
    html = env.get_template("hr_panel.html.j2").render(fonts=ctx["fonts"], g=GLASS_DESIGN, lang=lang, side=HR_CSS,
                                                       pad=HR_PAD, hr_svg=svg)
    layer_keys = ([(".hr .mark", i) for i in range(len(marks))] + [(".hr .sunmk", 0)]
                  + [(".hr .region", i) for i in range(regions)])
    big_px = round(B * s)
    base_l, layers_l = _shoot_panel(html, HR_CSS, big_px / HR_CSS, layer_keys)
    panel = Scaled(base_l)
    layers = {k: Scaled(v) for k, v in layers_l.items()}
    _, _, _, _, X, Y = cards_render.hr_scale(inner, inner)
    by_i = {p[0]: p for p in points}
    inside, step = cards_render._hr_inside(points)
    drawn = inside[::step]
    hr_times = np.array([t_of[p[0]] for p in drawn])
    hr_colors = [fr.hex_rgb(cards_render.star_rgb(p[1])) for p in drawn]
    hr_u = [HR_PAD + X(p[1]) for p in drawn]          # panel css px
    hr_v = [HR_PAD + Y(p[2]) for p in drawn]

    def hr_box(t: float) -> tuple[float, float, float]:
        """The diagram's panel at a time: (x, y, side) in frame px, growing from the corner to the middle."""
        g = tr.smoother(min(max((t - tl["grow"]) / GROW, 0.0), 1.0))
        g *= 1 - tr.smoother(min(max((t - tl["shrink"]) / GROW, 0.0), 1.0))      # and back, for the sweep
        bx, by, bs = L["big"]
        return ((hx + (bx - hx) * g) * s, (hy + (by - hy) * g) * s, (S + (bs - S) * g) * s)

    dots_cache: dict[int, DotLayer] = {}

    def hr_dots(x: float, y: float, px: int) -> DotLayer:
        lay_ = dots_cache.get(px)
        if lay_ is None:
            k = px / HR_CSS
            lay_ = DotLayer((0, 0, px, px), [u * k for u in hr_u], [v * k for v in hr_v], hr_colors, hr_times,
                            HR_DOT * k, HR_ALPHA)
            if len(dots_cache) > 4:
                dots_cache.pop(next(iter(dots_cache)))
            dots_cache[px] = lay_
        return lay_

    # the photo's stars: their own light over the starless copy, or dots over the photo
    xs_f = np.array([fx(d["stars"][i][0]) for i in in_frame], np.float32)
    ys_f = np.array([fy(d["stars"][i][1]) for i in in_frame], np.float32)
    col_f = np.array([fr.hex_rgb(cards_render.star_rgb(by_i[i][1])) if i in by_i else (255, 244, 226)
                      for i in in_frame], np.float32)
    if stars == "real":
        bare = np.asarray(cards_render._starless_photo(session, src.size).crop((l, t_, r, b))
                          .resize((W, H), Image.Resampling.LANCZOS))
        hue = [by_i[i][1] if i in by_i else np.nan for i in in_frame]
        photo_f = photo.astype(np.float32)
        real = RealStars(photo, bare, xs_f, ys_f, t_arr, hue, START + FILL + REST_AFTER, s,
                         [d["stars"][i][3] for i in in_frame])
        photo_dots = None
    else:
        real = None
        dim = (photo.astype(np.float32) * PHOTO_DIM).astype(np.uint8)
        photo_dots = DotLayer((0, 0, W, H), xs_f, ys_f, [tuple(int(v) for v in c) for c in col_f], t_arr,
                              PHOTO_DOT * s, PHOTO_ALPHA * min(1.0, s))

    # the loupe's hops: the rings' stars once the photo is full (none while it fills: they'd pull the eye away)
    hops: list[tuple[float, int, tuple | None]] = [(at, m["i"], None) for m, at in zip(marks, tl["marks"])]
    # the sweep's: the kind of star, the ring in its colour
    hops += [(at + (SWEEP_MOVE * 0.5 if j else 0), i, fr.hex_rgb(cards_render.star_rgb(by_i[i][1])))
             for j, ((_, i), at) in enumerate(zip(picks, tl["sweep"]))]
    loupe_px = round(D * s)
    disc = _round_rect(loupe_px, loupe_px, loupe_px / 2)
    ring_sp = _backing(loupe_px + 2, loupe_px + 2, loupe_px / 2 + 1, 0.0)
    loupe_cache: dict[int, dict] = {}

    def loupe_sprite(i: int, sweep: bool = False) -> dict:
        """The loupe's picture of a star and its two lines: what it is (the nearest …) and how far, or in the sweep
        its kind and temperature."""
        sp = loupe_cache.get((i, sweep))
        if sp is None:
            x, y = d["stars"][i][0] * sx, d["stars"][i][1] * sy
            # LOUPE_ZOOM times wider than it ends: it closes in on the star (loupe_img)
            half = LOUPE_SRC * LOUPE_ZOOM * sx / 2
            big = round(loupe_px * LOUPE_ZOOM)
            crop = src.crop((round(x - half), round(y - half), round(x + half), round(y + half)))
            a = np.asarray(crop.resize((big, big), Image.Resampling.LANCZOS), np.float32) / 255
            st = d["stars"][i]
            size = round(LOUPE_PX * s)
            if sweep:
                w1, *more = star_kind(by_i[i][1], by_i[i][2], lang)
            else:
                # what it is (the nearest …), its kind, how far and, for the brightest two, how bright against the Sun
                w1 = title_of[i]
                far = words.distance_words(_nice(st[2]) if st[2] >= 100 else round(st[2]), lang)
                if i in sun_times:
                    far += " · " + i18n.gl("hrv_x_sun", lang, n=sun_times[i])
                more = [star_kind(by_i[i][1], by_i[i][2], lang)[0], far] if i in by_i else [far]
            l1 = text_sprite([(w1, "semibold", INK)], size)
            lines = [text_sprite([(w, "regular", INK_2)], round(LOUPE_2_PX * s)) for w in more]
            loupe_cache[(i, sweep)] = sp = {"src": a, "l1": l1, "more": lines}
        return sp

    def loupe_img(lp: dict, since: float) -> dict:
        """The loupe's picture `since` s into its hop: slowly closing in, from LOUPE_ZOOM times wider to LOUPE_SRC."""
        a = lp["src"]
        z = 1 + (LOUPE_ZOOM - 1) * (1 - (1 - min(max(since / ZOOM_S, 0.0), 1.0)) ** 2)     # ease out
        k = loupe_px * z / a.shape[0]
        M = np.float32([[k, 0, loupe_px / 2 - k * a.shape[1] / 2], [0, k, loupe_px / 2 - k * a.shape[0] / 2]])
        rgba = np.empty((loupe_px, loupe_px, 4), np.float32)
        rgba[..., :3] = cv2.warpAffine(a, M, (loupe_px, loupe_px), flags=cv2.INTER_LINEAR) * disc[..., None]
        rgba[..., 3] = disc
        return {"rgba": rgba}

    # the words: the name, the running count under it, the histogram's
    name_sp = {}
    name_line = text_sprite([(ctx["name"], "semibold", INK)], round(NAME_PX * s))

    def count_line(text: str, bright: tuple[str, ...]) -> dict:
        """The line under the name, its numbers (bright, in order) brighter than the rest."""
        parts = []
        rest = text
        for b_ in bright:
            k_ = rest.find(b_)
            if k_ < 0:
                continue
            parts += [(rest[:k_], "medium", INK_2), (b_, "semibold", INK)]
            rest = rest[k_ + len(b_):]
        parts.append((rest, "medium", INK_2))
        return text_sprite([p for p in parts if p[0]], round(COUNT_PX * s))

    def head(n: int, ly: float) -> dict:
        dist = words.distance_words(_nice(ly), lang)
        key_ = (n, dist)
        sp = name_sp.get(key_)
        if sp is None:
            count = gl("hrv_count_one" if n == 1 else "hrv_count", n=f"{n:,}", d=dist)
            sp = count_line(count, (f"{n:,}", dist.split(" ")[0]))
            if len(name_sp) > 64:
                name_sp.clear()
            name_sp[key_] = sp
        return sp

    dist_hist = DistHist((gx, gy, gw, gh), s, lang)
    # the stars by colour for the sweep: each band's count (the bluest and the reddest in the end bands), its part of
    # the bar lit as the band settles on it (a band with no star to show, with the next one)
    band_n = [0] * len(SWEEP)
    for pt in points:
        band_n[next((j for j, (_, hi) in enumerate(SWEEP) if pt[1] < hi), len(SWEEP) - 1)] += 1
    colour_bar = ColourBar(dist_hist, band_n, len(in_frame), lang)
    band_of = [SWEEP.index(rng) for rng, _ in picks]
    settles = [at + (SWEEP_MOVE if j else SWEEP_IN * 0.6) for j, at in enumerate(tl["sweep"][:len(picks)])]
    lit_at = [max(next((st for b, st in zip(band_of, settles) if b >= j), tl["sweep_out"]),
                  tl["sweep"][0] + HIST_OUT + BAR_AFTER) for j in range(len(SWEEP))]      # not before the bar is in
    band_lines = []
    for name, n_ in zip(starlight.BANDS, band_n):
        pct = _pct(n_ / max(sum(band_n), 1))
        band_lines.append(count_line(gl("hrv_band_one" if n_ == 1 else "hrv_band", c=gl(f"hrv_c_{name}"),
                                        n=f"{n_:,}", p=pct), (f"{n_:,}", pct)))
    credit = text_sprite([(gl("hr_credit"), "regular", INK_3)], round(CREDIT_PX * s))
    analyse_line = text_sprite([(gl("hrv_analysing"), "medium", INK_2)], round(COUNT_PX * s))
    nebula_back = (tl["sweep_out"] + SWEEP_OUT) if picks else tl["outro"] - END_HOLD

    def histogram(frame: np.ndarray, t: float, k: float, lines, tall: float = 1.0, back: bool = True) -> None:
        dist_hist.draw(frame, ly_all[t_arr <= t], max(reached(t), 10.0), k=k, lines=lines, tall=tall, back=back)

    # the same stars in 3-D: in the histogram's place, or a window sliding in under it while they come in
    cone = window = None
    if hr3d in ("hist", "window"):
        from . import hr3d as h3
        pos_of = {i: j for j, i in enumerate(in_frame)}
        tdist = tg.get("distance_ly")
        scene = dict(size=(W, H), xs=xs_f, ys=ys_f, ly=ly_all, colors=col_f, times=t_arr,
                     gmag=[d["stars"][i][3] for i in in_frame], reached=reached,
                     target=(ctx["name"], float(tdist)) if tdist and tdist < farthest else None)
        if hr3d == "hist":
            cone = h3.Cone("hist", ((gw - 16) * s, (gh - HIST_TITLE - 26) * s), s, lang=lang, **scene)
        else:
            m0 = tl["marks"][0] if tl["marks"] else START + FILL + MARKS_AT
            window = h3.Window(L["win"], s, lang, (h3.WIN_IN, m0 - 0.1), **scene)

    log(f"HR video, clean · {len(in_frame):,} stars in the frame, {len(points):,} on the diagram · {stars} · "
        f"3D {hr3d} · "
        f"{len(marks)} ringed · {INTRO + tl['end']:.1f} s at {fps} fps · {W}×{H} · ready in {time.time() - t0:.1f} s")

    def ease(x: float) -> float:
        return tr.smoother(min(max(x, 0.0), 1.0))

    _, plot_top, _, plot_h, _, _ = cards_render.hr_scale(inner, inner)

    def sweep_band(t: float) -> tuple[float, float, float] | None:
        """The band at a time: (BP−RP from, to, how much it shows), None before and after the sweep."""
        starts = tl["sweep"]
        if t < starts[0] or t > tl["sweep_out"] + SWEEP_OUT:
            return None
        ka = ease((t - starts[0]) / SWEEP_IN) * (1 - ease((t - tl["sweep_out"]) / SWEEP_OUT))
        j = max(n_ for n_, at in enumerate(starts) if at <= t)
        lo, hi = picks[j][0]
        if j:
            g = ease((t - starts[j]) / SWEEP_MOVE)
            plo, phi = picks[j - 1][0]
            lo, hi = plo + (lo - plo) * g, phi + (hi - phi) * g
        return max(lo, cards_render.HR_X[0]), min(hi, cards_render.HR_X[1]), ka

    def loupe_now(t: float) -> tuple[float, list[tuple[int, float, float]]]:
        """How much the loupe shows, and the hops it shows: [(hop, picture, words)], the one before fading out (not
        across from the rings to the sweep)."""
        k_loupe = ease((t - hops[0][0]) / HOP_FADE) * (1 - ease((t - tl["grow"]) / 0.5)) if hops else 0
        if picks:                                # back for the sweep, until the band leaves
            k_loupe = max(k_loupe, ease((t - tl["sweep"][0]) / SWEEP_IN) * (1 - ease((t - tl["sweep_out"]) / SWEEP_OUT)))
        if k_loupe <= 0.003:
            return 0.0, []
        j = max(k for k, (at, *_) in enumerate(hops) if at <= t) if t >= hops[0][0] else 0
        since = t - hops[j][0]
        first = j == 0 or (hops[j - 1][2] is None) != (hops[j][2] is None)
        # the picture crosses over; the words go out, then the new ones come in (two at once can't be read)
        out = [] if first else [(j - 1, 1 - ease(since / HOP_FADE), 1 - ease(since / (HOP_FADE / 2)))]
        out.append((j, 1.0, 1.0 if first else ease((since - HOP_FADE / 2) / (HOP_FADE / 2))))
        return k_loupe, [(jj, kk * k_loupe, kw * k_loupe) for jj, kk, kw in out if kk > 0.003]

    def make(i: int) -> np.ndarray:
        ta = i / fps * speed                     # from the first frame; t: from the end of the opening
        t = ta - INTRO
        k_out = ease((ta - STARS_OUT_AT) / STARS_OUT)
        if real is not None:
            # the stars over black; the nebula back under them once the sweep is over
            frame = real.frame(t, sweep_band(t) if picks else None, ease((t - nebula_back) / NEBULA_BACK))
            flash(frame, xs_f, ys_f, col_f, t_arr, t, 1.2 * s, real.flash_gain)
            # the opening: the finished photo, its nebula fading out (the stars alone on black), then its stars
            if k_out < 1:
                k_neb = ease((ta - NEBULA_OUT_AT) / NEBULA_OUT)
                opening = cv2.addWeighted(photo_f, 1 - k_neb, real.stars, k_neb, 0)
                frame = cv2.addWeighted(opening, 1 - k_out, frame, k_out, 0)
            frame = u8(frame)
        else:
            frame = dim.copy()
            photo_dots.lay(frame, t)
            # the opening: the finished photo, its stars fading out before they come back one by one
            if k_out < 1:
                frame = cv2.addWeighted(photo, 1 - k_out, frame, k_out, 0)
        k_ui = ease((ta - PANELS_AT) / PANELS_IN)
        # the rings on the photo (not the ones the grown diagram has come over: they'd show through it), gone as it
        # goes back for the sweep
        bx, by, bs = hr_box(t)
        for m, at in zip(marks, tl["marks"]):
            draw = ease((t - at) / tr.RING_DRAW)
            if draw > 0 and not (bx - 14 * s <= fx(m["x"]) <= bx + bs + 14 * s and by - 14 * s <= fy(m["y"]) <= by + bs + 14 * s):
                fr.draw_ring(frame, fx(m["x"]), fy(m["y"]), 11 * s, fr.hex_rgb(m["color"]), 2.6 * s, draw,
                             1 - ease((t - tl["shrink"]) / 0.5))
        # the head and the histogram (a dashed line at the loupe's star)
        k_loupe, shown = loupe_now(t)
        n = int(np.searchsorted(order_t, t, side="right"))
        lay(frame, name_line, M * s - name_line["pad"], L["top"] * s - name_line["pad"], ease((ta - TITLE_AT) / TITLE_IN))
        # in the sweep the count and the histogram give way to each colour's count and the bar of them all (it
        # stays to the end, the count back over it)
        # (one thing goes out, then the next comes in: two at once in the same place can't be read)
        sw0 = tl["sweep"][0]
        k_gone = ease((t - sw0) / HIST_OUT) if picks else 0.0                   # the histogram and the count out
        k_sw = ease((t - sw0 - HIST_OUT * 0.8) / BAR_IN) if picks else 0.0     # then the bar and the colour in
        k_band = k_sw * (1 - ease((t - tl["sweep_out"]) / (SWEEP_OUT / 2)))
        k_count = 1 - k_gone * (1 - ease((t - tl["sweep_out"] - SWEEP_OUT / 2) / (SWEEP_OUT / 2)))
        y_count = (L["top"] + NAME_PX * 1.25) * s
        sp = head(n, reached(t))
        lay(frame, sp, M * s - sp["pad"], y_count - sp["pad"], k_ui * k_count)
        # the words that the stars are being looked at, in the count's place until it comes in
        k_an = ease((ta - ANALYSE_AT) / ANALYSE_IN) * (1 - ease((ta - PANELS_AT + 0.45) / 0.4))
        if k_an > 0.003:
            lay(frame, analyse_line, M * s - analyse_line["pad"], y_count - analyse_line["pad"], k_an)
            spinner(frame, M * s + analyse_line["w"] - 2 * analyse_line["pad"] + COUNT_PX * 0.75 * s,
                    y_count + COUNT_PX * 0.62 * s, COUNT_PX * 0.36 * s, ta, k_an)
        if k_band > 0.003:
            j = max(n_ for n_, at in enumerate(tl["sweep"][:len(picks)]) if at <= t) if t >= tl["sweep"][0] else 0
            since = t - tl["sweep"][j]
            # the words go out, then the new ones come in, as the band moves over
            for jj, kw in ([(j - 1, 1 - ease(since / 0.25)), (j, ease((since - 0.25) / 0.25))] if j else [(j, 1.0)]):
                bl = band_lines[band_of[jj]]
                lay(frame, bl, M * s - bl["pad"], y_count - bl["pad"], k_band * kw)
        if k_gone > 0:                           # the panel stays; the bars sink away under the bar coming in
            lay(frame, dist_hist.back, gx * s, gy * s, k_ui)
        if cone is None:
            histogram(frame, t, k_ui * (1 - k_gone), [(d["stars"][hops[jj][1]][2], kk) for jj, kk, _ in shown],
                      tall=1 - k_gone, back=not k_gone)
        else:                                    # the cone in the bars' place, the loupe's star ringed in it
            dist_hist.draw(frame, ly_all[:0], 10.0, k=k_ui * (1 - k_gone), back=not k_gone, bars=False)
            cone.draw(frame, t, (gx + 8) * s, (gy + HIST_TITLE + 22) * s, k_ui * (1 - k_gone),
                      [(pos_of[hops[jj][1]], kk) for jj, kk, _ in shown])
        if window is not None:
            window.draw(frame, t, k_ui)
        if k_sw > 0.003:
            on_band = band_of[max(n_ for n_, at in enumerate(settles) if at <= t)] \
                if t >= settles[0] and t < tl["sweep_out"] else None
            colour_bar.draw(frame, [ease((t - at) / 0.35) for at in lit_at], on_band, k_ui * k_sw)
        lay(frame, credit, gx * s - credit["pad"], (gy + gh + 8) * s - credit["pad"], k_ui)
        # the loupe: the star of the last hop, the one before fading out
        if k_loupe > 0.003:
            cxl, cyl = lx * s, ly_ * s
            for jj, kk, kw in shown:
                at, star, tone = hops[jj]
                lp = loupe_sprite(star, tone is not None)
                lay(frame, loupe_img(lp, t - at), cxl - loupe_px / 2, cyl - loupe_px / 2, kk)
                left_ = (lx - D / 2) * s
                lay(frame, lp["l1"], left_ - lp["l1"]["pad"], cyl + loupe_px / 2 + 8 * s - lp["l1"]["pad"], kw)
                for n_, ln in enumerate(lp["more"]):
                    lay(frame, ln, left_ - ln["pad"], cyl + loupe_px / 2 + (42 + LOUPE_STEP * n_) * s - ln["pad"], kw)
                last = lp["more"][-1]
                ex, ey = lp["l1"]["w"], max(ln["w"] for ln in lp["more"])
                # the line from the loupe's edge to the star, and a small ring round it
                stx, sty = fx(d["stars"][star][0]), fy(d["stars"][star][1])
                dx, dy = stx - cxl, sty - cyl
                dd = math.hypot(dx, dy) or 1
                kl = kk * ease((t - at) / HOP_FADE)
                if dd > loupe_px / 2 + 20 * s:
                    words_box = (left_ - 8 * s, cyl + loupe_px / 2 + 6 * s,
                                 left_ + max(ex, ey) - 2 * lp["l1"]["pad"] + 8 * s,
                                 cyl + loupe_px / 2 + (42 + LOUPE_STEP * (len(lp["more"]) - 1)) * s
                                 + last["h"] - last["pad"])
                    hist_box = ((gx - 4) * s, (gy - 4) * s, (gx + gw + 4) * s, (gy + gh + 4) * s)
                    # the line grows from the loupe to the star, then the ring draws itself round it
                    grow = ease((t - at) / LINE_GROW)
                    p0 = (cxl + dx / dd * (loupe_px / 2 + 3 * s), cyl + dy / dd * (loupe_px / 2 + 3 * s))
                    p1 = (stx - dx / dd * 13 * s, sty - dy / dd * 13 * s)
                    p1 = (p0[0] + (p1[0] - p0[0]) * grow, p0[1] + (p1[1] - p0[1]) * grow)
                    for a, b_ in _around(p0, p1, words_box):
                        for a2, b2 in _around(a, b_, hist_box):      # behind the histogram, not across its bars
                            for a3, b3 in _around(a2, b2, (bx - 4 * s, by - 4 * s, bx + bs + 4 * s, by + bs + 4 * s)):
                                draw_line(frame, a3, b3, (255, 255, 255), 1.6 * s, 0.75 * kl)      # nor the diagram
                    fr.draw_ring(frame, stx, sty, 12 * s, tone or (255, 255, 255), (1.8 if tone is None else 2.6) * s,
                                 ease((t - at - LINE_GROW * 0.8) / RING_DRAW), 0.8 * kl if tone is None else kl)
            lay(frame, ring_sp, cxl - loupe_px / 2 - 1, cyl - loupe_px / 2 - 1, k_loupe)
        # the diagram: its panel, its dots, its rings and words, at the size of the moment
        px = int(round(bs))
        lay(frame, panel.at(px), bx, by, k_ui)
        x0, y0 = int(round(bx)), int(round(by))
        x1, y1 = min(W, x0 + px), min(H, y0 + px)
        sub = frame[y0:y1, x0:x1]
        k = px / HR_CSS
        band = sweep_band(t) if picks else None
        k_cols = 1.0
        if band:
            lo_u, hi_u, ka = band
            ua, ub = (HR_PAD + X(lo_u)) * k, (HR_PAD + X(hi_u)) * k
            cols = np.arange(px, dtype=np.float32)
            inside_ = np.clip(np.minimum(cols - ua, ub - cols) / (5 * k) + 0.5, 0, 1)
            k_cols = 1 - (1 - SWEEP_DIM) * ka * (1 - inside_)
            # the band itself: a faint wash in its colour over the plot, its edges a little brighter
            ya, yb = int(round((HR_PAD + plot_top) * k)), int(round((HR_PAD + plot_top + plot_h) * k))
            xa, xb = int(round(ua)), int(round(ub))
            if xb > xa and 0 <= ya < yb <= sub.shape[0]:
                tone = np.asarray(fr.hex_rgb(cards_render.star_rgb((lo_u + hi_u) / 2)), np.float32)
                roi = sub[ya:yb, xa:xb].astype(np.float32)
                sub[ya:yb, xa:xb] = np.clip(roi + (tone - roi) * 0.10 * ka, 0, 255).astype(np.uint8)
                for xe in (xa, xb - 1):
                    roi = sub[ya:yb, xe:xe + 1].astype(np.float32)
                    sub[ya:yb, xe:xe + 1] = np.clip(roi + (tone - roi) * 0.45 * ka, 0, 255).astype(np.uint8)
        hr_dots(x0, y0, px).lay(sub, t, k_cols) if sub.shape[0] == px and sub.shape[1] == px else None
        # the colour's star on the diagram: a ring in its colour once the band has come to it, a pulse as it does
        for j, ((_, star), at) in enumerate(zip(picks, tl["sweep"])):
            settle = at + (SWEEP_MOVE if j else SWEEP_IN * 0.6)
            until = tl["sweep"][j + 1] if j + 1 < len(picks) else tl["sweep_out"]
            kr = ease((t - settle) / 0.35) * (1 - ease((t - until) / 0.3))
            if kr <= 0.003:
                continue
            p = by_i[star]
            u = HR_PAD + X(min(max(p[1], cards_render.HR_X[0]), cards_render.HR_X[1]))
            v = HR_PAD + Y(min(max(p[2], cards_render.HR_Y[0]), cards_render.HR_Y[1]))
            tone = fr.hex_rgb(cards_render.star_rgb(p[1]))
            if t - settle < 0.6 and sub.shape[0] == px and sub.shape[1] == px:
                roi = sub.astype(np.float32)
                flash(roi, np.array([u * k], np.float32), np.array([v * k], np.float32),
                      np.array([tone], np.float32), np.array([settle], np.float32), t, 5 * k)
                sub[:] = np.clip(roi, 0, 255).astype(np.uint8)
            fr.draw_ring(frame, bx + u * k, by + v * k, 9 * k, tone, 2.6 * k, ease((t - settle) / 0.35), kr)
        for j, (m, at) in enumerate(zip(marks, tl["marks"])):
            draw = ease((t - at) / tr.RING_DRAW)
            if draw <= 0:
                continue
            u = HR_PAD + X(min(max(m["bp_rp"], cards_render.HR_X[0]), cards_render.HR_X[1]))
            v = HR_PAD + Y(min(max(m["mg"], cards_render.HR_Y[0]), cards_render.HR_Y[1]))
            fr.draw_ring(frame, bx + u * k, by + v * k, 12 * k, fr.hex_rgb(m["color"]), 3 * k, draw)
            lay(frame, layers[layer_keys[j]].at(px) if layer_keys[j] in layers else None, bx, by,
                ease((t - at - 0.3) / 0.4))
        sun_key = (".hr .sunmk", 0)
        lay(frame, layers[sun_key].at(px) if sun_key in layers else None, bx, by, ease((t - tl["sun"]) / FADE))
        for j, at in enumerate(tl["regions"]):
            key_ = layer_keys[len(marks) + 1 + j]
            lay(frame, layers[key_].at(px) if key_ in layers else None, bx, by, ease((t - at) / FADE))
        # the end: the words, the panels and the rings fade away into the finished photo, as the first frame has it
        k_end = ease((t - tl["outro"]) / END_FADE)
        if k_end > 0:
            frame = cv2.addWeighted(frame, 1 - k_end, photo, k_end, 0)
        return frame

    stem = f["stem"]
    out = post.POST_DIR / stem / video_name(stem, fmt, lang, draft, res, "hrclean",
                                            option_tags(fps, speed, hrstars=stars, hr3d=hr3d))
    total = math.ceil((INTRO + tl["end"]) / speed * fps)
    make = stamped(make, watermark(fmt, (W, H)))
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
                    progress(min(total, start + batch), total)
    except BaseException:
        enc.abort()
        raise
    enc.close()
    cover = None
    if not draft:
        cover = out.with_name(out.stem + "_cover.png")
        Image.fromarray(make(min(total - 1, int((INTRO + tl["outro"]) / speed * fps)))).save(cover)   # all of it, before the end
    log(f"{out.name}: {total} frames in {time.time() - t1:.1f} s")
    return {"video": out, "cover": cover, "seconds": (INTRO + tl["end"]) / speed, "frames": total}

"""The HR video where the photo's own stars build the diagram: they leave their places in the sky and sort themselves,
first sideways by colour (hot blue to the left, cool red to the right, a colour bar growing under them), then up and
down by how bright each one truly is (Gaia's absolute magnitude), until they stand as the HR diagram: the main
sequence, the giants, the white dwarfs. The Sun and the kinds of star are named; then they fly back home and the
finished photo is left as the video began, so a Reel loops.

It opens on the finished photo; the nebula fades out (with the starless copy: the stars alone on black, their own
light, library/starlight.py), and each star's own patch of light is what moves, shrinking a little on its way so
the diagram's thousands of stars don't melt into one. Without the starless copy each star is a dot in its Gaia
colour, as big as it is bright. The stars with no colour or distance from Gaia, and the light no Gaia star claims,
fade away as the others set off, and come back with the nebula at the end.

The diagram's frame, the Sun and the kinds of star are the clean HR video's panel (video/hrclean.py), drawn once by
Chromium and laid at its size. Videos: output/cards/<image>/<image>_HRSORT[_es]_<fmt>[_1440][_draft].mp4.
"""

from __future__ import annotations

import math
import os
import time
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image

from ..cards import i18n, image, post, render as cards_render
from ..cards.config import GLASS_DESIGN
from ..library import starlight
from . import frames as fr
from . import tour as tr
from .encode import Encoder, VideoError, find_ffmpeg
from .hrclean import (COUNT_PX, CREDIT_PX, HEAD_H, HR_CSS, HR_PAD, INK, INK_2, INK_3, M, NAME_PX, TEMPLATES,
                      _round_rect, _shoot_panel, lay, layout, text_sprite, u8)
from .watermark import stamped, watermark

BAR_H, BAR_GAP = 20, 16  # px (1080 wide): the colour bar under the diagram, and the gap over it
BAR_WORDS = 30           # px: "Hot" and "Cool" under its ends, big enough for a phone (the credit between them smaller)
BAR_ROOM = BAR_GAP + BAR_H + 8 + BAR_WORDS + 6 + CREDIT_PX + 16      # and its words under it, the credit under them
TALL = 1.3               # the diagram up to this many times taller than wide, where there is room (a Reel)
SHRINK = 0.6             # a star's patch this big once it has left the photo (the diagram's stars are many)
TINT = 0.75              # out of the photo a star's light takes on this much of its Gaia colour (the photo's are
                         # pale: the colour sort would hardly show), and back to its own as it lands home
GLOW = 1.35              # and is this much brighter, so the diagram reads on a phone
FLIGHT_GLOW = 0.7        # a star in flight this much brighter at the middle of its way (and FLIGHT_GROW bigger),
FLIGHT_GROW = 0.25       # settling as it lands: the eye can follow them going
KNEE = 190               # of 255: light over this rolls off softly, the colour kept (the main sequence's thousands
                         # of stars would add up to plain white)
SEED = 7                 # a little jitter in the stars' order of setting off: the same every time
JITTER = 0.08            # of a move's length

# the timeline, in seconds from the first frame
TITLE_AT, TITLE_IN = 0.3, 0.6
NEBULA_OUT_AT, NEBULA_OUT = 1.0, 1.2     # the finished photo to the stars alone on black
SORT1_AT, SORT1 = 1.9, 4.4               # sideways by colour, in a wave: the bluest set off first, the reddest last
OTHERS_OUT = 0.8                         # the stars that don't move fading away as the others set off
STAGGER = 0.55                           # of a move: the wave's spread (each star moves for the rest of it)
PAUSE = 0.7                              # sorted by colour, before they go up and down
SORT2 = 4.2                              # up and down by true brightness
SUN_AFTER, REGIONS_AFTER, REGION_GAP, FADE = 0.4, 0.7, 0.55, 0.5
HOLD = 2.6                               # the finished diagram, named
BACK = 2.5                               # home again
NEBULA_BACK = 1.2                        # the nebula back once they are home
END_CLEAN = 0.8                          # the finished photo alone (the first frame)
BAR_PAINT = 0.35                         # s for one colour of the bar to paint itself in
WORDS_SWAP = 0.25                        # one line of words out, then the next in


def _timeline(regions: int) -> dict:
    sort2 = SORT1_AT + SORT1 + PAUSE
    sun = sort2 + SORT2 + SUN_AFTER
    r0 = sun + REGIONS_AFTER
    back = r0 + max(regions - 1, 0) * REGION_GAP + FADE + HOLD
    home = back + BACK
    return {"sort2": sort2, "sun": sun, "regions": [r0 + i * REGION_GAP for i in range(regions)], "back": back,
            "home": home, "end": home + NEBULA_BACK + END_CLEAN}


def seconds(regions: int = 3) -> float:
    return _timeline(regions)["end"]


def ease(x: float) -> float:
    return tr.smoother(min(max(x, 0.0), 1.0))


def knee(a: np.ndarray) -> np.ndarray:
    """Light over KNEE rolled off softly towards 255, each pixel's colour kept (scaled by its brightest channel)."""
    m = a.max(axis=2)
    over = m > KNEE
    if not over.any():
        return a
    mo = m[over]
    k = (KNEE + (255 - KNEE) * (1 - np.exp(-(mo - KNEE) / (255 - KNEE)))) / mo
    a[over] *= k[:, None]
    return a


def _ease_v(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return x * x * x * (x * (x * 6 - 15) + 10)


def _dots(H: int, W: int, xs, ys, gmag, colours, s: float) -> tuple[np.ndarray, np.ndarray]:
    """Without the starless copy: each star a soft dot in its Gaia colour, as big as it is bright. (light H×W×3
    float32, owner H×W int32 as starlight.split's)."""
    light = np.zeros((H, W, 3), np.float32)
    owner = np.full((H, W), -1, np.int32)
    best = np.zeros((H, W), np.float32)
    for j in np.argsort(-np.asarray(gmag, np.float32)):          # the faint first: a bright one wins the overlap
        r = float(np.clip(1.3 + (12.5 - gmag[j]) * 0.5, 1.0, 7.0)) * s
        R = int(math.ceil(r * 2.2)) + 1
        x0, y0 = max(0, int(xs[j]) - R), max(0, int(ys[j]) - R)
        x1, y1 = min(W, int(xs[j]) + R + 1), min(H, int(ys[j]) + R + 1)
        if x0 >= x1 or y0 >= y1:
            continue
        gy, gx = np.mgrid[y0:y1, x0:x1]
        a = np.exp(-((gx - xs[j]) ** 2 + (gy - ys[j]) ** 2) / (2 * (r * 0.7) ** 2)).astype(np.float32)
        a[a < 0.04] = 0
        take = a > best[y0:y1, x0:x1]
        best[y0:y1, x0:x1][take] = a[take]
        owner[y0:y1, x0:x1][take] = j
        light[y0:y1, x0:x1][take] = (a[..., None] * np.asarray(colours[j], np.float32))[take]
    return light, owner


class Movers:
    """The moving stars' pixels: each one's light and where it sits from its star, splatted (bilinear: they glide,
    not hop from pixel to pixel) wherever its star is at the moment, its patch scaled round the star."""

    def __init__(self, light: np.ndarray, owner: np.ndarray, which: np.ndarray, xs, ys):
        H, W = owner.shape
        self.H, self.W = H, W
        local = np.full(len(xs), -1, np.int32)
        local[which] = np.arange(len(which))
        own = owner.ravel()
        idx = np.flatnonzero((own >= 0) & (local[np.maximum(own, 0)] >= 0))
        self.star = local[own[idx]]
        py, px = np.divmod(idx, W)
        cx, cy = np.asarray(xs, np.float32)[which], np.asarray(ys, np.float32)[which]
        self.rx = (px - cx[self.star]).astype(np.float32)
        self.ry = (py - cy[self.star]).astype(np.float32)
        self.rgb = light.reshape(-1, 3)[idx]
        self.home = np.zeros((H, W, 3), np.float32)
        self.home.reshape(-1, 3)[idx] = self.rgb
        self.lum = self.rgb.mean(axis=1)
        self.tone = None

    def tint_with(self, colours: np.ndarray) -> None:
        """Each moving star's Gaia colour (n×3 RGB): out of the photo its light takes it on (tint in splat)."""
        c = np.asarray(colours, np.float32)
        self.tone = (c / np.maximum(c.mean(axis=1, keepdims=True), 1.0))[self.star]

    def splat(self, x: np.ndarray, y: np.ndarray, scale: np.ndarray, gain: np.ndarray,
              tint: np.ndarray | None = None) -> np.ndarray:
        """x, y, scale, gain per moving star (tint: how far towards its Gaia colour): H×W×3 float32 of their light
        where they are."""
        H, W = self.H, self.W
        st = self.star
        fx = x[st] + self.rx * scale[st]
        fy = y[st] + self.ry * scale[st]
        rgb = self.rgb
        if tint is not None and self.tone is not None:
            m = tint[st][:, None]
            rgb = rgb * (1 - m) + (self.lum[:, None] * self.tone) * m
        rgb = rgb * gain[st][:, None]
        x0, y0 = np.floor(fx), np.floor(fy)
        ax, ay = fx - x0, fy - y0
        x0, y0 = x0.astype(np.int64), y0.astype(np.int64)
        out = np.zeros(H * W * 3, np.float64)
        for dx, dy, w in ((0, 0, (1 - ax) * (1 - ay)), (1, 0, ax * (1 - ay)), (0, 1, (1 - ax) * ay), (1, 1, ax * ay)):
            ix, iy = x0 + dx, y0 + dy
            ok = (ix >= 0) & (ix < W) & (iy >= 0) & (iy < H) & (w > 1e-4)
            flat = (iy[ok] * W + ix[ok]) * 3
            ww = (rgb[ok] * w[ok][:, None]).astype(np.float64)
            for c in range(3):
                out += np.bincount(flat + c, weights=ww[:, c], minlength=H * W * 3)
        return out.reshape(H, W, 3).astype(np.float32)


def _fit(rgba: np.ndarray, w: int, h: int) -> dict | None:
    """A premultiplied layer scaled to w × h, cut to the part with something in it (as hrclean.Scaled)."""
    a = rgba if rgba.shape[:2] == (h, w) else cv2.resize(rgba, (w, h), interpolation=cv2.INTER_AREA)
    ys, xs = np.nonzero(a[..., 3] > 0)
    if not len(xs):
        return None
    x0, y0 = int(xs.min()), int(ys.min())
    return {"rgba": a[y0:ys.max() + 1, x0:xs.max() + 1], "ox": x0, "oy": y0}


def _bar(w: int, h: int) -> np.ndarray:
    """The colour bar: Gaia's BP−RP across the diagram's own axis, as a premultiplied rounded sprite."""
    cols = np.array([fr.hex_rgb(cards_render.star_rgb(cards_render.HR_X[0] + (cards_render.HR_X[1] - cards_render.HR_X[0])
                                                      * (i + 0.5) / w)) for i in range(w)], np.float32) / 255
    cover = _round_rect(w, h, h / 2)
    a = np.zeros((h, w, 4), np.float32)
    a[..., 3] = cover
    a[..., :3] = cols[None, :, :] * cover[..., None]
    return a


def render_sort_video(key: str, file: str, fmt: str = "reel", lang: str = "en", draft: bool = False, fps: int = 60,
                      res: int = 1080, stars: str = "real", progress=None, cancelled=None, log=print,
                      speed: float = 1.0) -> dict:
    """Render the HR video where the stars sort themselves into the diagram. stars: "real" (their own light, needs
    the starless copy; else dots) or "dots". Returns {"video": Path, "cover": Path | None, "seconds", "frames"}."""
    from ..library import stardist
    from .make import DRAFT_SCALE, SAFE_RIGHT, _facts, _ffmpeg_config, option_tags, safe_bottom, video_name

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

    L = layout(fmt)
    scale = DRAFT_SCALE if draft else res / 1080
    W, H = round(L["W"] * scale) // 2 * 2, round(L["H"] * scale) // 2 * 2
    s = W / L["W"]

    # the photo cut to the video's shape; the stars of the solve in frame px
    l, t_, r, b = image.crop_box(src.size, session.focus, 1.0, (W, H))
    photo = np.asarray(src.crop((l, t_, r, b)).resize((W, H), Image.Resampling.LANCZOS))
    photo_f = photo.astype(np.float32)
    kf = W / (r - l)
    sx, sy = src.width / d["width"], src.height / d["height"]
    in_frame = [i for i, st in enumerate(d["stars"])
                if 2 <= (st[0] * sx - l) * kf <= W - 2 and 2 <= (st[1] * sy - t_) * kf <= H - 2]
    keep = set(in_frame)
    points = [p for p in stardist.hr_points(d["stars"]) if p[0] in keep]
    inside, _ = cards_render._hr_inside(points)
    if len(inside) < 50:
        raise VideoError("Too few stars with a colour and a distance from Gaia in the frame for an HR diagram.")
    by_i = {p[0]: p for p in inside}
    xs = np.array([(d["stars"][i][0] * sx - l) * kf for i in in_frame], np.float32)
    ys = np.array([(d["stars"][i][1] * sy - t_) * kf for i in in_frame], np.float32)
    gmag = np.array([d["stars"][i][3] for i in in_frame], np.float32)
    which = np.array([j for j, i in enumerate(in_frame) if i in by_i], np.int64)      # the stars that move
    colour = np.array([by_i[in_frame[j]][1] for j in which], np.float32)
    absmag = np.array([by_i[in_frame[j]][2] for j in which], np.float32)

    # each star's light, and the light of everything that stays (the stars that don't move, the light no star claims)
    if stars == "real":
        bare = np.asarray(cards_render._starless_photo(session, src.size).crop((l, t_, r, b))
                          .resize((W, H), Image.Resampling.LANCZOS))
        tints = [fr.hex_rgb(cards_render.star_rgb(by_i[i][1])) if i in by_i and g <= starlight.TINT_G_MAX
                 else (np.nan,) * 3 for i, g in zip(in_frame, gmag)]
        _, light, owner = starlight.split(photo, bare, xs, ys, gmag, tints)
    else:
        cols = [fr.hex_rgb(cards_render.star_rgb(by_i[i][1])) if i in by_i else (255, 244, 226) for i in in_frame]
        light, owner = _dots(H, W, xs, ys, gmag, cols, s)
    movers = Movers(light, owner, which, xs, ys)
    movers.tint_with([fr.hex_rgb(cards_render.star_rgb(c)) for c in colour])
    still = light - movers.home                     # what doesn't move

    # the diagram: as wide as it may be (in a Reel to the left, clear of Instagram's buttons), and taller than wide
    # as far as the room between the words and the bottom goes, its bar under it; centred in what is left
    top = L["top"] + HEAD_H + 24
    bottom = H / s - safe_bottom(fmt)
    room = bottom - top - BAR_ROOM
    B = min(L["big"][2], room)
    BH = min(room, B * TALL)
    bx = M if SAFE_RIGHT[fmt] else (L["W"] - B) / 2
    by = top + max(0.0, (room - BH) / 2)
    px, pxh = int(round(B * s)), int(round(BH * s))
    k = px / HR_CSS
    css_h = round(HR_CSS * BH / B)
    inner, inner_h = HR_CSS - 2 * HR_PAD, css_h - 2 * HR_PAD
    pl, pt, pw, ph, X, Y = cards_render.hr_scale(inner, inner_h)
    svg = cards_render._hr_svg(points, [], lang, inner, inner_h, with_dots=False)
    regions = svg.count('class="region"')
    tl = _timeline(regions)
    env = Environment(loader=FileSystemLoader([str(TEMPLATES), str(cards_render.TEMPLATE_DIR)]),
                      autoescape=select_autoescape(["html", "j2"]))
    html = env.get_template("hr_panel.html.j2").render(fonts=ctx["fonts"], g=GLASS_DESIGN, lang=lang, side=HR_CSS,
                                                       height=css_h, pad=HR_PAD, hr_svg=svg)
    layer_keys = [(".hr .sunmk", 0)] + [(".hr .region", i) for i in range(regions)]
    base_l, layers_l = _shoot_panel(html, HR_CSS, k, layer_keys, css_h)
    panel = _fit(base_l, px, pxh)
    layers = [_fit(layers_l[kk], px, pxh) if kk in layers_l else None for kk in layer_keys]
    ox, oy = bx * s, by * s                          # the panel's top left, frame px

    # where each moving star goes: home (the photo), sorted by colour (the photo squeezed into the plot, each star
    # at its colour across), then at its true brightness up and down
    x0, y0 = xs[which], ys[which]
    x1 = (ox + (HR_PAD + np.array([X(c) for c in colour], np.float32)) * k).astype(np.float32)
    y1 = (oy + (HR_PAD + pt + y0 / H * ph) * k).astype(np.float32)
    y2 = (oy + (HR_PAD + np.array([Y(m) for m in absmag], np.float32)) * k).astype(np.float32)
    # each move a wave: by colour the bluest set off first, by brightness the brightest first (a little jitter, so
    # it flows); home again in no order
    rng = np.random.default_rng(SEED)

    def wave(order: np.ndarray) -> np.ndarray:
        rank = np.empty(len(order), np.float32)
        rank[order] = np.linspace(0, 1, len(order), dtype=np.float32)
        return np.clip(rank * (STAGGER - JITTER) + rng.random(len(order)).astype(np.float32) * JITTER, 0, STAGGER)

    lag1, lag2 = wave(np.argsort(colour, kind="stable")), wave(np.argsort(absmag, kind="stable"))
    # home again: the farthest from home set off first, so they all land close together (a snap back)
    lag3 = wave(np.argsort(-np.hypot(x1 - x0, y2 - y0), kind="stable"))

    def phase(t: float, at: float, dur: float, lag: np.ndarray) -> np.ndarray:
        return _ease_v((t - at - lag * dur) / (dur * (1 - STAGGER)))

    # the colour bar and its words, the lines of words at the top
    bar_w = int(round(pw * k))
    bar = _bar(bar_w, max(4, round(BAR_H * s)))
    bar_x, bar_y = ox + (HR_PAD + pl) * k, oy + pxh + BAR_GAP * s
    # when each column of the bar is painted: as the stars of its colour land (their place in the wave, most of the
    # way through their move)
    bar_c = cards_render.HR_X[0] + (cards_render.HR_X[1] - cards_render.HR_X[0]) * (np.arange(bar_w) + 0.5) / bar_w
    q = np.searchsorted(np.sort(colour), bar_c) / max(len(colour) - 1, 1)
    bar_t = (SORT1_AT + SORT1 * (np.clip(q, 0, 1) * (STAGGER - JITTER) + (1 - STAGGER) * 0.6)).astype(np.float32)
    hot = text_sprite([(gl("hrs_hot"), "semibold", INK)], round(BAR_WORDS * s))
    cool = text_sprite([(gl("hrs_cool"), "semibold", INK)], round(BAR_WORDS * s))
    credit = text_sprite([(gl("hr_credit"), "regular", INK_3)], round(CREDIT_PX * s))
    name_line = text_sprite([(ctx["name"], "semibold", INK)], round(NAME_PX * s))
    n = len(which)
    done, num = gl("hrs_done", n=f"{n:,}"), f"{n:,}"
    a_, _, c_ = done.partition(num)
    steps = [(SORT1_AT - 0.2, text_sprite([(gl("hrs_colour"), "medium", INK_2)], round(COUNT_PX * s))),
             (tl["sort2"] - 0.2, text_sprite([(gl("hrs_bright"), "medium", INK_2)], round(COUNT_PX * s))),
             (tl["sun"], text_sprite([p for p in ((a_, "medium", INK_2), (num, "semibold", INK), (c_, "medium", INK_2))
                                      if p[0]], round(COUNT_PX * s))),
             (tl["back"] + 0.2, None)]
    y_words = (L["top"] + NAME_PX * 1.25) * s

    log(f"HR video, sorting · {len(in_frame):,} stars in the frame, {n:,} on the diagram · {stars} · "
        f"{tl['end']:.1f} s at {fps} fps · {W}×{H} · ready in {time.time() - t0:.1f} s")

    def make(i: int) -> np.ndarray:
        t = i / fps * speed
        k_ui = 1 - ease((t - tl["back"]) / 0.6)                      # the diagram's things, gone as they fly home
        # the stars: those that stay fading away as the others set off (back with the nebula), the movers where they are
        k_still = 1 - ease((t - SORT1_AT) / OTHERS_OUT) + ease((t - tl["home"]) / NEBULA_BACK)
        frame = still * min(k_still, 1.0) if k_still > 0.003 else np.zeros((H, W, 3), np.float32)
        frame = u8(frame)
        k_panel = ease((t - tl["sort2"] + 0.3) / 0.6) * k_ui
        lay(frame, panel, ox, oy, k_panel)
        if SORT1_AT <= t < tl["home"] + 0.05:
            p1 = phase(t, SORT1_AT, SORT1, lag1)
            p2 = phase(t, tl["sort2"], SORT2, lag2)
            p3 = phase(t, tl["back"], BACK, lag3)
            gx = x0 + (x1 - x0) * p1
            gy = y0 + (y1 - y0) * p1
            gy = gy + (y2 - gy) * p2
            gx, gy = gx + (x0 - gx) * p3, gy + (y0 - gy) * p3
            flying = np.sin(np.pi * p1) + np.sin(np.pi * p2) + np.sin(np.pi * p3)     # 0 at rest, 1 mid-way
            sc = (1 + (SHRINK - 1) * p1 * (1 - p3)) * (1 + FLIGHT_GROW * flying)
            gain = sc ** 1.5 * (1 + (GLOW - 1) * p1 * (1 - p3)) * (1 + FLIGHT_GLOW * flying)
            lit = movers.splat(gx, gy, sc, gain, TINT * p1 * (1 - p3))
        else:
            lit = movers.home
        frame = u8(knee(cv2.add(frame.astype(np.float32), lit)))
        # the colour bar, wiping in as they sort by colour, its two ends named
        k_bar = ease((t - SORT1_AT) / 0.4) * k_ui
        if k_bar > 0.003:
            # each colour of the bar painted as its stars land in their column
            on = _ease_v((t - bar_t) / BAR_PAINT)
            cut = int(np.count_nonzero(on > 0.003))
            wipe = cut / bar_w
            if cut:
                lay(frame, {"rgba": bar[:, :cut] * on[None, :cut, None]}, bar_x, bar_y, k_bar)
            ly_ = bar_y + bar.shape[0] + 6 * s
            lay(frame, hot, bar_x - hot["pad"], ly_ - hot["pad"], k_bar * float(on[0]))     # with the bar's first colour
            lay(frame, cool, bar_x + bar_w - cool["w"] + cool["pad"], ly_ - cool["pad"], k_bar * ease(wipe * 1.2 - 0.2))
            lay(frame, credit, bar_x + (bar_w - credit["w"]) / 2 + credit["pad"],
                ly_ + hot["h"] - 2 * hot["pad"] + 6 * s - credit["pad"], k_panel)
        # the Sun, then each kind of star
        lay(frame, layers[0], ox, oy, ease((t - tl["sun"]) / FADE) * k_ui)
        for lyr, at in zip(layers[1:], tl["regions"]):
            lay(frame, lyr, ox, oy, ease((t - at) / FADE) * k_ui)
        # the words: the name, and under it what the stars are doing (one line out, then the next in)
        lay(frame, name_line, M * s - name_line["pad"], L["top"] * s - name_line["pad"],
            ease((t - TITLE_AT) / TITLE_IN) * (1 - ease((t - tl["home"]) / NEBULA_BACK)))
        for j, (at, sp) in enumerate(steps[:-1]):
            k_in = ease((t - at - (WORDS_SWAP if j else 0)) / WORDS_SWAP)
            k_out = 1 - ease((t - steps[j + 1][0]) / WORDS_SWAP)
            if sp is not None and k_in * k_out > 0.003:
                lay(frame, sp, M * s - sp["pad"], y_words - sp["pad"], k_in * k_out)
        # the finished photo at the start and the end: it fades to the stars alone, and back
        w_photo = 1 - ease((t - NEBULA_OUT_AT) / NEBULA_OUT) + ease((t - tl["home"]) / NEBULA_BACK)
        if w_photo > 0.003:
            w = min(w_photo, 1.0)
            out = cv2.addWeighted(photo_f, w, frame.astype(np.float32), 1 - w, 0)
            # the name stays over the photo while it shows
            frame = u8(out)
            if t < NEBULA_OUT_AT + NEBULA_OUT:
                lay(frame, name_line, M * s - name_line["pad"], L["top"] * s - name_line["pad"],
                    ease((t - TITLE_AT) / TITLE_IN) * w)
        return frame

    stem = f["stem"]
    out = post.POST_DIR / stem / video_name(stem, fmt, lang, draft, res, "hrsort", option_tags(fps, speed, hrstars=stars))
    total = math.ceil(tl["end"] / speed * fps)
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
        Image.fromarray(make(min(total - 1, int((tl["back"] - 0.1) / speed * fps)))).save(cover)   # the named diagram
    log(f"{out.name}: {total} frames in {time.time() - t1:.1f} s")
    return {"video": out, "cover": cover, "seconds": tl["end"] / speed, "frames": total}

"""The stacking video: the noise melting away as the subs add up, from one raw sub to all of the image's nights.

It opens on the finished photo with only the watermark; the name comes in, and under it how the photo was made
("667 frames of 10 s"). The photo gives way to a single raw sub, set on the photo's stars and stretched as the whole
stack will be: a grain of noise with a few stars in it. A small plot at the bottom left, lines and words over the
photo, follows its signal to noise. It holds
there; then the subs add up, doubling at an even pace (1, 2, 4 … every one), each step the mean of the subs so far,
so the noise sinks and the faint light comes up out of it, while the plot's line climbs beside the √N an ideal
stack would follow, its head saying how many times one frame's it is. Both axes grow with the stack (the frames so far
along, a little more than the signal to noise so far up), so the line always fills the plot and √N stays the curve that
flattens out; the frames and the hours of light are the x axis' end. At the end the finished
photo comes back over the stack ("…then processed"), and the words fade away to the photo alone, as the video began:
a Reel loops.

The signal to noise is the faint light's: the median of the pixels of the deepest mean between 3 and about 30 times
its sky's noise (the nebula, the galaxy's arms; not the stars), over the noise in each mean, measured the same way
in all of them on the darkest 40 % of the deepest mean's sky (where there is no star or nebula to count as noise).

The subs are the image's own: the nights its stacks took subs from (library/asteroids.image_nights), every sub still on
disk, in time order. Each is read raw (one Bayer cell to a pixel: red, the two greens and blue), its hot pixels taken
out, and set on the photo by its stars: matched to Gaia's as for the asteroids (library/asteroids.sky_map), the
photo's plate solve putting them on its pixels. A sub whose stars don't match (cloud) is left out.
The means are plain means, nothing rejected, one stretch for all of them (the deepest one's): the grain you see in
the first frames is the noise there really is.
"""

from __future__ import annotations

import math
import os
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from ..cards import i18n, post, render as cards_render
from . import frames as fr
from . import tour as tr
from .encode import Encoder, VideoError, find_ffmpeg
from .hrclean import COUNT_PX, HIST_TICK, HIST_TITLE, INK, INK_2, INK_3, M, NAME_PX, draw_line, layout, lay, \
    text_sprite, u8
from .watermark import stamped, watermark

SUB_SCALE = 2.3           # arcsec a pixel of the subs, full resolution (2.9 µm at 260 mm); binned 2x2: twice
TURN = (0, 8, -8, 16, -16, 24, -24)   # degrees tried round the field's last rotation (the vote spans ±4 each)
MIN_SUBS = 16             # fewer than this and there's no story to tell
LEVELS = 40               # the means kept, evenly spaced in log(count) from 1 to all
HOT = 6.0                 # a pixel this many times the noise over its 3x3 median is a hot pixel
BLACK = 1.5               # the stretch, from the deepest mean: the sky's noise this many times over black,
SKY_AT = 0.10             # the sky there; the bright end at the 99.95th percentile of the light
WHITE_PCT = 99.95
PLOT_W, PLOT_H = 320, 250  # the signal-to-noise plot's x axis and its height (1080 px wide units), at the bottom
                           # left: lines and words over the photo, no panel
LINE, DASH, AXIS = (245, 246, 248), (165, 172, 184), (236, 239, 245)   # the measured line, the ideal √N, the axes
LINE_W = 2.6

# the timeline, in seconds from the first frame
TITLE_AT, TITLE_IN = 1.0, 0.8
SUBS_AT, SUBS_IN = 2.6, 1.0      # the photo giving way to the first sub
ONE = 1.8                        # the single sub, held
GROW = 9.0                       # 1 to every sub
DEEP = 1.2                       # all of them, held
BACK_IN = 1.4                    # the finished photo coming back over the stack
PHOTO = 2.6
END_FADE, END_CLEAN = 1.0, 1.4


def _timeline() -> dict:
    t = {"subs": SUBS_AT, "one": SUBS_AT + SUBS_IN}
    t["grow"] = t["one"] + ONE
    t["deep"] = t["grow"] + GROW
    t["back"] = t["deep"] + DEEP
    t["photo"] = t["back"] + BACK_IN
    t["fade"] = t["photo"] + PHOTO
    t["end"] = t["fade"] + END_FADE + END_CLEAN
    return t


def seconds() -> float:
    return _timeline()["end"]


def _ease(x: float) -> float:
    return tr.smoother(min(max(x, 0.0), 1.0))


def _frames(frame: str, log) -> list:
    """The image's subs still on disk (library/asteroids.Frame), in time order, with the nights they came from."""
    from ..library import asteroids
    from ..library.build import _resolve, load_config

    cfg = load_config()
    t, _, nights = asteroids.image_nights(frame)
    raw_dir, cutoff = _resolve(cfg["raw_dir"]), int(cfg["night_cutoff_hour"])
    out = []
    for n in nights:
        try:
            out += [(n, f) for f in asteroids.night_frames(t["key"], n, raw_dir, cutoff)]
        except asteroids.AsteroidError:
            continue
    return out


def _raw(path) -> np.ndarray:
    """A sub, one GRBG Bayer cell to a pixel: h/2 × w/2 × 3 float32 RGB (the two greens averaged)."""
    from astropy.io import fits

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        a = fits.getdata(path).astype(np.float32)
    h, w = a.shape[0] // 2 * 2, a.shape[1] // 2 * 2
    a = a[:h, :w]
    g = (a[0::2, 0::2] + a[1::2, 1::2]) / 2
    rgb = np.dstack([a[0::2, 1::2], g, a[1::2, 0::2]])
    med = cv2.medianBlur(rgb, 3)
    d = rgb - med
    noise = 1.4826 * np.median(np.abs(d[::4, ::4]), axis=(0, 1)) + 1e-3
    hot = d > HOT * noise
    rgb[hot] = med[hot]
    return rgb


def _means(frames: list, cat: np.ndarray, tangent: tuple[float, float], tangent_to_video: np.ndarray,
           size: tuple[int, int], cancelled, log, progress=None
           ) -> tuple[list[np.ndarray], list[int], list[float], list[float], np.ndarray]:
    """The subs set on the video's frame and added up in time order: the means at LEVELS counts (float16 RGB: 40 of
    them at 1080p is about 500 MB), the counts, the seconds of light in each, the subs' exposures (each once), and the share of the subs that cover
    each pixel. Each sub is matched to Gaia's stars (cat, on the tangent plane) as for the asteroids: its night's
    middle sub first, from nothing, then every sub from there."""
    from ..library import asteroids

    W, H = size
    nights: dict = {}
    for n, f in frames:
        nights.setdefault(n, []).append(f)
    workers = max(2, min(8, (os.cpu_count() or 4) - 1))
    point = lambda f: tuple(float(v) for v in asteroids._tangent(f.ra, f.dec, *tangent))     # noqa: E731

    priors = {}                       # each night's field rotation, from its first subs, then carried along it
    for n, fs in nights.items():
        for f in fs[:12:3]:               # a cloudy one: try the next
            try:
                priors[n] = asteroids.sky_map(_raw(f.path).sum(axis=2), cat, point(f), scale=f.scale).prior
                break
            except asteroids.AsteroidError:
                continue
        else:
            log(f"Stacking · the night of {n} didn't match Gaia's stars: left out")
    if not priors:
        raise VideoError("None of the image's nights matched Gaia's stars.")

    def one(item):
        n, f = item
        rgb = _raw(f.path)
        grey = rgb.sum(axis=2)
        th, sc, fl = priors[n]
        for d in TURN:                    # the field turns through the night: look a little further each time
            try:
                m = asteroids.sky_map(grey, cat, point(f), (th + math.radians(d), sc, fl), f.scale)
                break
            except asteroids.AsteroidError:
                continue
        else:
            return None
        sub_to_tangent = np.linalg.inv(np.vstack([m.a, [0, 0, 1]]))
        w = (tangent_to_video @ sub_to_tangent)[:2].astype(np.float32)
        img = cv2.warpAffine(rgb, w, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        cover = cv2.warpAffine(np.ones(rgb.shape[:2], np.float32), w, (W, H), flags=cv2.INTER_LINEAR,
                               borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        return img, cover, f.exp, n, m.prior

    todo = [(n, f) for n, f in frames if n in priors]
    total = len(todo)
    want = sorted({max(1, round(total ** (i / (LEVELS - 1)))) for i in range(LEVELS)})
    acc = np.zeros((H, W, 3), np.float32)
    cov = np.zeros((H, W), np.float32)
    used, light, out, counts, secs, exps = 0, 0.0, [], [], [], set()
    keep = lambda: out.append((acc / np.maximum(cov, 0.5)[..., None]).astype(np.float16))    # noqa: E731
    t0 = time.time()
    with ThreadPoolExecutor(workers) as ex:
        for start in range(0, total, workers * 2):
            if cancelled and cancelled():
                raise VideoError("Cancelled.")
            for r in ex.map(one, todo[start:start + workers * 2]):
                if r is None:
                    continue
                img, cover, exp, n, prior = r
                priors[n] = prior
                acc += img
                cov += cover
                used += 1
                light += exp
                exps.add(exp)
                if used in want:
                    keep()
                    counts.append(used)
                    secs.append(light)
            if progress:
                progress(min(total, start + workers * 2), total)
    if used < MIN_SUBS:
        raise VideoError(f"Only {used} of the image's subs matched Gaia's stars: too few to show them adding up.")
    if counts[-1] != used:
        keep()
        counts.append(used)
        secs.append(light)
    log(f"Stacking · {used} of {total} subs set on the photo in {time.time() - t0:.0f} s, {len(counts)} means")
    return out, counts, secs, sorted(exps), cov / used


def _sky_off(m: np.ndarray) -> np.ndarray:
    """A mean with its sky taken off, colour by colour (a smooth background from a 24× smaller median)."""
    out = np.empty_like(m)
    for c in range(m.shape[2]):
        ch = m[..., c]
        small = cv2.resize(ch, (max(ch.shape[1] // 24, 8), max(ch.shape[0] // 24, 8)), interpolation=cv2.INTER_AREA)
        out[..., c] = ch - cv2.resize(cv2.medianBlur(small, 5), (ch.shape[1], ch.shape[0]), interpolation=cv2.INTER_LINEAR)
    return out


def _snr(means: list[np.ndarray], cover: np.ndarray) -> list[float]:
    """The faint light's signal to noise in each mean (see the module's words)."""
    inside = cover > 0.5
    grey = lambda m: _sky_off(m.astype(np.float32)).sum(axis=2)        # noqa: E731
    d = grey(means[-1])
    # the noise on the darkest part of the deepest mean's sky only: no star, no nebula there to count as noise
    # (picked on a blurred copy, so the pick doesn't favour the pixels whose own noise happens to be low there)
    ds = cv2.GaussianBlur(d, (0, 0), 4)
    sky = inside & (ds < np.percentile(ds[inside][::5], 40))

    def noise(g: np.ndarray) -> float:
        v = g[sky][::3]
        return 1.4826 * float(np.median(np.abs(v - np.median(v)))) + 1e-6

    nd = noise(d)
    faint = inside & (d > 3 * nd) & (d < 30 * nd)
    if faint.sum() < 200:                          # hardly any: the brightest part there is, stars aside
        faint = inside & (d > np.percentile(d[inside], 97)) & (d < np.percentile(d[inside], 99.5))
    signal = float(np.median(d[faint]))
    return [signal / noise(grey(m)) for m in means]


def _stretch(means: list[np.ndarray], cover: np.ndarray) -> list[np.ndarray]:
    """Every mean stretched as the deepest one asks (its sky off, each colour's light scaled to the same white, an
    asinh curve): uint8 RGB. The sky is taken off each mean by its own smooth background."""
    deep = means[-1].astype(np.float32)
    inside = cover > 0.5            # where most of the subs reach
    sky_off = _sky_off
    d = sky_off(deep)
    noise = np.array([1.4826 * np.median(np.abs(d[..., c][inside][::7])) for c in range(3)]) + 1e-6
    white = np.array([np.percentile(d[..., c][inside][::3], WHITE_PCT) for c in range(3)]) + 1e-6
    gain = white.mean() / white                                     # each colour to the same white
    w = float(white.mean())
    floor = BLACK * float((noise * gain).mean()) / w                # the sky's noise, as a share of white
    # asinh with its strength chosen so `floor` lands at SKY_AT
    k = 1.0
    for _ in range(60):
        k *= 1.25 if math.asinh(k * floor) / math.asinh(k) < SKY_AT else 0.8 ** 0.5
    out = []
    for m in means:
        x = sky_off(m.astype(np.float32)) * gain / w + floor * 0.6
        y = np.arcsinh(k * np.clip(x, 0, None)) / math.asinh(k)
        y[~inside] = 0
        out.append(u8(np.clip(y, 0, 1) * 255))
    return out


def render_stack_video(key: str, file: str, fmt: str = "reel", lang: str = "en", draft: bool = False, fps: int = 60,
                       res: int = 1080, progress=None, cancelled=None, log=print, speed: float = 1.0) -> dict:
    """Render the stacking video of one image. Returns {"video": Path, "cover": Path | None, "seconds", "frames"}."""
    from ..library import crops, platesolve
    from .make import DRAFT_SCALE, _facts, _ffmpeg_config, safe_bottom, option_tags, video_name

    lang = i18n.norm_lang(lang)
    gl = lambda k, **kw: i18n.gl(k, lang, **kw)      # noqa: E731
    ffmpeg = find_ffmpeg(_ffmpeg_config())
    t0 = time.time()
    f = _facts(key, file)
    sol = platesolve.load(crops._frame_path(f["version"]["path"]))
    session = post.session_for(f, {})
    ctx = cards_render._glass_context(session, None, lang, "hr")
    src = ctx["_src"]
    sw, sh = src.size

    L = layout(fmt)
    scale = DRAFT_SCALE if draft else res / 1080
    W, H = round(L["W"] * scale) // 2 * 2, round(L["H"] * scale) // 2 * 2
    s = W / L["W"]
    # the camera holds still on the photo cut to fill the video
    w0 = min(sw, sh * W / H)
    cam = (sw / 2, sh / 2, w0)
    canvas = fr.Canvas(src, (W, H), [cam])
    photo_to_video = np.array([[W / w0, 0, -(sw / 2 - w0 / 2) * W / w0],
                               [0, W / w0, -(sh / 2 - w0 * H / W / 2) * W / w0], [0, 0, 1]])

    frames = _frames(f["version"]["path"], log)
    if len(frames) < MIN_SUBS:
        raise VideoError(f"Only {len(frames)} of this image's subs are still on disk (Raw_Seestar): too few to show "
                         "them adding up.")
    # Gaia's stars on the tangent plane at the photo's middle, and the photo's pixels on that plane (a TAN solve
    # is affine to it)
    from ..library import gaia
    from .asteroid import _photo_to_tangent
    kx = sw / sol["width"]
    ra0, dec0 = platesolve.image_to_sky(sol, sol["width"] / 2, sol["height"] / 2)
    tangent = (float(ra0[0]), float(dec0[0]))
    stars = np.array([g[:3] for g in gaia.stars(sol, f["stem"])], float)
    from ..library.asteroids import _tangent
    cat = np.column_stack([*_tangent(stars[:, 0], stars[:, 1], *tangent), stars[:, 2]])
    cat = cat[cat[:, 2] < 15.5]
    p2t = _photo_to_tangent(sol, kx, (0, 0, sw, sh), tangent)
    means, counts, secs, exps, cover = _means(frames, cat, tangent, photo_to_video @ np.linalg.inv(p2t), (W, H), cancelled,
                                        log, progress)
    snr = np.array(_snr(means, cover))
    looks = _stretch(means, cover)
    del means
    n_all, light_all = counts[-1], secs[-1]
    logc = np.log(np.array(counts, float))

    # the words
    def fit(text: str, weight: str, ink: tuple, px: float) -> dict:
        sp = text_sprite([(text, weight, ink)], round(px * s))
        room = (L["W"] - 2 * M) * s
        if sp["w"] - 2 * sp["pad"] > room:
            sp = text_sprite([(text, weight, ink)], round(px * s * room / (sp["w"] - 2 * sp["pad"])))
        return sp

    def nf(n: int) -> str:
        t = f"{n:,}"
        return t.replace(",", ".") if lang == "es" else t

    def dur(sec: float) -> str:
        sec = round(sec)
        if sec < 60:
            return gl("stk_s", n=sec)
        if sec < 3600:
            return gl("stk_min", n=round(sec / 60))
        h, m = divmod(round(sec / 60), 60)
        return gl("stk_h", h=h, m=f"{m:02d}")

    name_sp = fit(ctx["name"], "semibold", INK, NAME_PX)
    how = gl("stk_how", n=nf(n_all), s=f"{exps[0]:g}") if len(exps) == 1 else gl("stk_how_mixed", n=nf(n_all))
    how_sp = fit(how, "medium", INK_2, COUNT_PX)
    done_sp = fit(gl("stk_done"), "medium", INK_2, COUNT_PX)
    y_how = (L["top"] + NAME_PX * 1.25) * s

    # the signal-to-noise plot at the bottom left (clear of a Reel's buttons on the right): frames along, signal to noise
    # (as times one frame's) up, both from 0, both axes growing with the stack so the line always fills the plot and the
    # √N an ideal stack follows is the curve that flattens out. The frames and the light so far are the x axis' end.
    bx, bh = M * s, PLOT_H * s
    by = (L["H"] - safe_bottom(fmt) - 8) * s - bh
    px0, px1 = bx + 38 * s, bx + 38 * s + PLOT_W * s                 # room on the left for the y axis' marks
    py0, py1 = by + 40 * s, by + bh - 34 * s
    gains = snr / snr[0]
    title_sp = text_sprite([(gl("stk_snr"), "medium", INK_3)], round(HIST_TITLE * s))
    zero_sp = text_sprite([("0", "regular", INK_3)], round(HIST_TICK * s))
    root_sp = text_sprite([("√N", "regular", INK_3)], round(HIST_TICK * s))
    cache: dict = {}

    def sprite(key, parts, px):
        if key not in cache:
            cache[key] = text_sprite(parts, round(px * s))
        return cache[key]

    def marks(top: float) -> list[tuple[float, float]]:
        """The y axis' marks for a range 0…top, (value, how strongly): steps of 1, 2, 5, 10 … about three to the axis,
        one step fading into the next as the range grows, so the marks slide and change without a jump."""
        steps = [m * 10 ** e for e in range(0, 4) for m in (1, 2, 5)]
        want = top / 3
        k = max(0, min(len(steps) - 2, int(np.searchsorted(steps, want)) - 1))
        a, b = steps[k], steps[k + 1]
        f = min(max((math.log(want) - math.log(a)) / (math.log(b) - math.log(a)), 0.0), 1.0) if want > a else 0.0
        out: dict = {}
        for st, w in ((a, 1 - f), (b, f)):
            v = st
            while v <= top:
                out[v] = max(out.get(v, 0.0), w)
                v += st
        return sorted(out.items())

    def plot(frame: np.ndarray, lc: float, k: float) -> None:
        """The plot as far as log(count) lc, its axes reaching just past it, faded by k."""
        if k <= 0.003:
            return
        n_now = math.exp(lc)
        g_now = float(np.interp(lc, logc, gains))
        xmax = max(n_now, 2.0)
        ymax = max(g_now, math.sqrt(n_now), 2.0) * 1.15
        X = lambda n: px0 + (px1 - px0) * n / xmax                          # noqa: E731
        Y = lambda g: py1 - (py1 - py0) * g / ymax                          # noqa: E731
        lay(frame, title_sp, bx - title_sp["pad"], by - title_sp["pad"], k)
        draw_line(frame, (px0, py1), (px1, py1), AXIS, 1.0 * s, 0.35 * k)
        draw_line(frame, (px0, py0), (px0, py1), AXIS, 1.0 * s, 0.35 * k)
        lay(frame, zero_sp, px0 - 8 * s - zero_sp["w"] + zero_sp["pad"], py1 - zero_sp["h"] / 2, k)
        for v, w in marks(ymax):
            y = Y(v)
            draw_line(frame, (px0 - 5 * s, y), (px0, y), AXIS, 1.0 * s, 0.35 * k * w)
            sp = sprite(("y", v), [(f"{v:g}×", "regular", INK_3)], HIST_TICK)
            lay(frame, sp, px0 - 8 * s - sp["w"] + sp["pad"], y - sp["h"] / 2, k * w)
        # the ideal √N, dashed, from 0 to the frames so far
        xs = np.linspace(0, n_now, 25)
        pts = [(X(x), Y(math.sqrt(x))) for x in xs]
        for a, b in zip(pts[0::2], pts[1::2]):
            draw_line(frame, a, b, DASH, 1.8 * s, 0.85 * k)
        q = pts[16]                                      # its name beside it, clear of the line's head at the end
        lay(frame, root_sp, q[0] - root_sp["w"] / 2, q[1] - root_sp["h"] - 2 * s, k)
        # the measured line from 0 as far as the frames so far, its head a dot with the value
        m = int(np.searchsorted(logc, lc, side="right"))
        head = (X(n_now), Y(g_now))
        line = [(X(0), Y(0))] + [(X(c), Y(g)) for c, g in zip(counts[:m], gains[:m])] + [head]
        for a, b in zip(line, line[1:]):
            draw_line(frame, a, b, LINE, LINE_W * s, k)
        over = np.zeros_like(frame)
        cv2.circle(over, (int(head[0] * 16), int(head[1] * 16)), round(5.5 * s * 16), tuple(int(c * k) for c in LINE), -1,
                   cv2.LINE_AA, 4)
        frame[:] = np.maximum(frame, over)
        txt = f"{g_now:.1f}×" if g_now < 9.95 else f"{g_now:.0f}×"
        if lang == "es":
            txt = txt.replace(".", ",")
        v_sp = sprite(("v", txt), [(txt, "semibold", INK)], 24)
        lay(frame, v_sp, head[0] - v_sp["w"] / 2, head[1] - v_sp["h"] - 4 * s, k)
        # the x axis' end: the frames and the light so far
        n = min(n_all, max(1, round(n_now)))
        word = gl("stk_frame") if n == 1 else gl("stk_frames")
        e_sp = sprite(("e", n), [(f"{nf(n)} ", "semibold", INK), (word, "medium", INK_2),
                                 (f" · {dur(float(np.interp(n, counts, secs)))}", "medium", INK_2)], HIST_TITLE * 1.15)
        lay(frame, e_sp, px1 - e_sp["w"] + e_sp["pad"], py1 + 8 * s - e_sp["pad"], k)
    tl = _timeline()
    log(f"Stacking · {n_all} subs, {dur(light_all)} · {tl['end']:.1f} s at {fps} fps · {W}×{H} · "
        f"ready in {time.time() - t0:.1f} s")

    def level(t: float) -> float:
        """log(count) shown at time t: 0 on the first sub, log(all) at the end of the growth."""
        return _ease((t - tl["grow"]) / GROW) * logc[-1] if t >= tl["grow"] else 0.0

    def stack_at(lc: float) -> tuple[np.ndarray, int]:
        j = int(np.searchsorted(logc, lc, side="right")) - 1
        j = min(max(j, 0), len(logc) - 1)
        if j == len(logc) - 1:
            return looks[j], counts[j]
        frac = (lc - logc[j]) / (logc[j + 1] - logc[j])
        img = cv2.addWeighted(looks[j], 1 - frac, looks[j + 1], frac, 0)
        return img, max(counts[j], min(counts[j + 1], round(math.exp(lc))))

    def make(i: int) -> np.ndarray:
        t = i / fps * speed
        frame = np.ascontiguousarray(canvas.view(cam))
        k_subs = _ease((t - tl["subs"]) / SUBS_IN) * (1 - _ease((t - tl["back"]) / BACK_IN))
        lc = level(t)
        if k_subs > 0.003:
            img, _ = stack_at(lc)
            frame = cv2.addWeighted(frame, 1 - k_subs, img, k_subs, 0)
        k_end = 1 - _ease((t - tl["fade"]) / END_FADE)
        k_title = _ease((t - TITLE_AT) / TITLE_IN) * k_end
        lay(frame, name_sp, M * s - name_sp["pad"], L["top"] * s - name_sp["pad"], k_title)
        k_done = _ease((t - tl["back"] - BACK_IN * 0.4) / 0.8)
        lay(frame, how_sp, M * s - how_sp["pad"], y_how - how_sp["pad"], k_title * (1 - k_done))
        lay(frame, done_sp, M * s - done_sp["pad"], y_how - done_sp["pad"], k_done * k_end)
        # the plot goes with the subs: the finished photo may have been stacked from fewer of them
        k_plot = _ease((t - tl["subs"] - SUBS_IN * 0.5) / 0.6) * (1 - _ease((t - tl["back"]) / (BACK_IN * 0.6)))
        plot(frame, lc, k_plot)
        return frame

    stem = f["stem"]
    out = post.POST_DIR / stem / video_name(stem, fmt, lang, draft, res, "stack", option_tags(fps, speed))
    out.parent.mkdir(parents=True, exist_ok=True)
    total = math.ceil(tl["end"] / speed * fps)
    make_w = stamped(make, watermark(fmt, (W, H)))
    enc = Encoder(ffmpeg, out, (W, H), fps, draft)
    workers = max(2, min(8, (os.cpu_count() or 4) - 1))
    t1 = time.time()
    try:
        with ThreadPoolExecutor(workers) as ex:
            batch = workers * 3
            for start in range(0, total, batch):
                if cancelled and cancelled():
                    raise VideoError("Cancelled.")
                for frame in ex.map(make_w, range(start, min(total, start + batch))):
                    enc.write(frame)
                if progress:
                    progress(min(total, start + batch), total)
    except BaseException:
        enc.abort()
        raise
    enc.close()
    cover = None
    if not draft:
        from PIL import Image
        cover = out.with_name(out.stem + "_cover.png")
        Image.fromarray(make_w(min(total - 1, int((tl["one"] + ONE * 0.5) / speed * fps)))).save(cover)
    log(f"{out.name}: {total} frames in {time.time() - t1:.1f} s")
    return {"video": out, "cover": cover, "seconds": tl["end"] / speed, "frames": total}

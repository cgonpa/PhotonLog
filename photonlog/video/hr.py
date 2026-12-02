"""The HR diagram filling up, as a video: the photo at the top, the diagram under it, and the stars of the photo
coming in on both at the same moment, the nearest first, so the diagram fills as the light-years go by (the faint
dwarfs near us, then only brighter and brighter stars far away); then the nearest, the farthest and the brightest
ringed on both, the Sun, and the names of the kinds of star. The same stars, colours and words as the card *What
kind of stars they are* (cards/render.py, build_glass_hr_context).

The still parts (the glass panel, the photo, the diagram's frame, the title) are drawn once by Chromium in the
glass cards' style; what comes in later (each ring's name, the Sun, each kind of star) is shot from the same page
alone on transparent, so it lands exactly where the card would put it. The dots are drawn once into a layer per
panel that keeps, for each pixel, the time its star comes in: a frame shows the pixels whose time has come, and
the newest stars flash as they land. The running count is drawn with Pillow in the same Inter.

Videos go beside the tour's: output/cards/<image>/<image>_HR[_es]_<reel|feed34|feed>[_1440][_draft].mp4.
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
from PIL import Image, ImageDraw, ImageFont

from ..cards import glass, i18n, image, post, render as cards_render, words
from ..cards.config import FONT_DIR, GLASS_DESIGN
from . import frames as fr
from . import tour as tr
from .encode import Encoder, VideoError, find_ffmpeg
from .watermark import stamped, watermark

TEMPLATES = Path(__file__).resolve().parent / "templates"

# the layout, in 1080 px wide units
PAD = 48                 # px inside the panel, left and right
HEAD_H = 150             # px: the kicker, the title and the running count
GAP = 20                 # px between the head, the photo and the diagram
PHOTO_SHARE = 0.46       # of the height left for the photo and the diagram, at most, the photo's
PHOTO_DIM = 0.62         # the photo darker, so its dots read over the nebula
PHOTO_DOT, HR_DOT = 0.75, 2.3           # px: a dot's radius on the photo, on the diagram (the card's)
PHOTO_ALPHA, HR_ALPHA = 0.5, 0.62       # and how much it covers (the card's 0.62 on the diagram): thousands of
                                        # stars on a small photo would hide it

# the timeline, in seconds
START = 0.8              # the empty diagram, before the first star
FILL = 11.0              # the stars coming in, the nearest first (log of the distance, gliding)
MARKS_AT = 0.7           # after the last star, the first ring
MARK_GAP = 1.4           # between one ring and the next
LABEL_IN, LABEL_FADE = 0.3, 0.4         # a ring's name, after the ring starts
DIM_DOTS = 0.72          # the dots fade to this while the rings come in, so the rings stand out
DIM_PHOTO_DOTS = 0.4     # and the photo's further, so its own stars and the rings show
SUN_AFTER = 0.3          # after the last ring
REGIONS_AFTER = 1.1      # after the Sun, the first kind of star named
REGION_GAP = 0.5
FADE = 0.5               # the Sun and the names fade in over this
END_HOLD = 3.4           # on the finished diagram
FLASH = 0.45             # s a star flashes as it lands
FLASHES = 120            # more stars than this flashing at once share the light of this many: no white blob


def seconds(marks: int = 3, regions: int = 2) -> float:
    """How long the video runs."""
    return _timeline(marks, regions)["end"]


def _timeline(marks: int, regions: int) -> dict:
    m0 = START + FILL + MARKS_AT
    sun = m0 + max(marks - 1, 0) * MARK_GAP + tr.RING_DRAW + SUN_AFTER
    r0 = sun + REGIONS_AFTER
    end = r0 + max(regions - 1, 0) * REGION_GAP + FADE + END_HOLD
    return {"marks": [m0 + i * MARK_GAP for i in range(marks)], "sun": sun,
            "regions": [r0 + i * REGION_GAP for i in range(regions)], "end": end, "dim": m0}


def layout(fmt: str, photo: tuple[int, int]) -> dict:
    """Where everything goes, in 1080 px wide units: the panel, the head, the photo (fitted, its whole picture) and
    the diagram under it, the footer; the text kept inside the format's safe area."""
    from .make import FORMATS, SAFE, safe_bottom

    W, H = FORMATS[fmt]
    inset = GLASS_DESIGN["inset"]
    top_safe, bottom_safe = SAFE[fmt][0], safe_bottom(fmt)
    panel_top, panel_bottom = max(inset, top_safe - 34), H - max(inset, bottom_safe - 30)
    x, w = inset + PAD, W - 2 * (inset + PAD)
    head_top = panel_top + 34
    photo_top = head_top + HEAD_H + GAP
    by_top = panel_bottom - 26 - 36
    plot_bottom = by_top - 12
    box_h = (plot_bottom - photo_top - GAP) * PHOTO_SHARE
    a = photo[0] / photo[1]
    pw, ph = (box_h * a, box_h) if box_h * a <= w else (w, w / a)
    pw, ph = round(pw), round(ph)
    plot_top = photo_top + ph + GAP           # a wide photo leaves the diagram more room
    return {"W": W, "H": H, "panel_top": panel_top, "panel_h": panel_bottom - panel_top, "x": x, "w": w,
            "head_top": head_top, "count_top": head_top + 108, "by_top": by_top,
            "photo": {"x": round(x + (w - pw) / 2), "y": photo_top, "w": pw, "h": ph},
            "plot": {"x": x, "y": plot_top, "w": w, "h": plot_bottom - plot_top}}


# --- the stars --------------------------------------------------------------------------------------------------

def _nice(ly: float) -> float:
    """Two significant figures: 2,317 → 2,300."""
    if ly <= 0:
        return 0.0
    k = 10 ** (math.floor(math.log10(ly)) - 1)
    return round(ly / k) * k


def _arrivals(stars: list[list], points: list[list], farthest: float, fill: float = FILL) -> tuple[np.ndarray, callable]:
    """When each star of the diagram comes in (s, in points' order), and the distance reached at a time: the log
    of the distance runs from the nearest star to the farthest (stardist's 99th percentile), gliding; the few
    beyond come in at the end."""
    ly = np.array([max(stars[p[0]][2], 1.0) for p in points])
    lo, hi = math.log10(ly.min()), math.log10(max(farthest, ly.min() * 1.01))
    q = np.clip((np.log10(ly) - lo) / (hi - lo), 0.0, 1.0)
    grid = np.linspace(0.0, 1.0, 2001)
    eased = np.array([tr.glide(p) for p in grid])
    t = START + fill * np.interp(q, eased, grid)

    def reached(now: float) -> float:
        p = min(max((now - START) / fill, 0.0), 1.0)
        return 10 ** (lo + (hi - lo) * tr.glide(p))

    return t, reached


class DotLayer:
    """A panel's dots, drawn once: the colour (premultiplied by how much of the pixel a dot covers), the cover,
    and the time the pixel's first star comes in. Earlier stars on top, so a pixel is lit from its first star on."""

    def __init__(self, box: tuple[int, int, int, int], xs, ys, colors, times, r: float, alpha: float):
        x0, y0, x1, y1 = box
        self.box = box
        h, w = y1 - y0, x1 - x0
        col = np.zeros((h, w, 3), np.uint8)
        cover = np.zeros((h, w), np.uint8)
        when = np.full((h, w), np.inf, np.float32)
        S = 16
        rr, rt = max(1, round(r * S)), max(1, round(r + 0.5))
        for j in np.argsort(times)[::-1]:                  # the last to come in first, under the others
            cx, cy = xs[j] - x0, ys[j] - y0
            c = (round(cx * S), round(cy * S))
            cv2.circle(col, c, rr, colors[j], -1, cv2.LINE_AA, 4)
            cv2.circle(cover, c, rr, 255, -1, cv2.LINE_AA, 4)
            cv2.circle(when, (round(cx), round(cy)), rt, float(times[j]), -1, cv2.LINE_8)
        self.col = col.astype(np.float32) * alpha
        self.cover = cover.astype(np.float32) * (alpha / 255)
        self.when = when
        self.xs, self.ys = np.asarray(xs, np.float32) - x0, np.asarray(ys, np.float32) - y0
        self.colors = np.asarray(colors, np.float32)
        self.times = np.asarray(times, np.float32)
        self.r = r

    def lay(self, frame: np.ndarray, t: float, k=1.0) -> None:
        """k: how much the dots show, one number or one per column of the box."""
        x0, y0, x1, y1 = self.box
        roi = frame[y0:y1, x0:x1].astype(np.float32)
        on = (self.when <= t).astype(np.float32) * k
        roi = roi * (1 - self.cover * on)[..., None] + self.col * on[..., None]
        self._flash(roi, t)
        frame[y0:y1, x0:x1] = np.clip(roi + 0.5, 0, 255).astype(np.uint8)

    def _flash(self, roi: np.ndarray, t: float) -> None:
        flash(roi, self.xs, self.ys, self.colors, self.times, t, self.r)


def flash(roi: np.ndarray, xs, ys, colors, times, t: float, r: float, gain=None) -> None:
    """The stars that came in during the last FLASH seconds (xs, ys in roi px), a soft glow in their colour, fading;
    gain: how much each star flashes (None: all fully)."""
    new = np.nonzero((times <= t) & (times > t - FLASH))[0]
    if not len(new):
        return
    h, w = roi.shape[:2]
    sigma = r * 1.6 + 0.6
    R = max(1, math.ceil(sigma * 2.5))
    dy, dx = np.mgrid[-R:R + 1, -R:R + 1]
    kern = np.exp(-(dx * dx + dy * dy) / (2 * sigma * sigma)).ravel().astype(np.float32)
    dy, dx = dy.ravel(), dx.ravel()
    p = (t - times[new]) / FLASH
    amp = (1 - p) ** 2 * 0.9 * min(1.0, FLASHES / len(new))
    if gain is not None:
        amp = amp * np.asarray(gain)[new]
    yy = np.rint(ys[new]).astype(np.int32)[:, None] + dy[None, :]
    xx = np.rint(xs[new]).astype(np.int32)[:, None] + dx[None, :]
    ok = (yy >= 0) & (yy < h) & (xx >= 0) & (xx < w)
    wgt = (amp[:, None] * kern[None, :])[ok]
    idx = yy[ok] * w + xx[ok]
    flat = roi.reshape(-1, 3)                  # roi is a fresh float array: added to in place
    # towards white at the heart of the flash: its colour, lifted
    tone = (colors[new] * 0.6 + 255 * 0.4)[:, None, :].repeat(len(kern), axis=1)[ok]
    for ch in range(3):
        np.add.at(flat[:, ch], idx, wgt * tone[:, ch])


# --- the page, drawn once -----------------------------------------------------------------------------------------

def _shoot(html: str, size: tuple[int, int], scale: float, layers: list[tuple[str, int]]) -> tuple[np.ndarray, dict]:
    """The page as it stands (H×W×3), and each layer (the i-th element a CSS selector finds) alone on transparent,
    cropped to where it has pixels: {(selector, i): {"rgba": premultiplied h×w×4 float32, "x", "y"}}."""
    from playwright.sync_api import sync_playwright

    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        page_path = Path(tmp) / "hr.html"
        page_path.write_text(html, encoding="utf-8")
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": size[0], "height": size[1]}, device_scale_factor=scale)
            page.goto(page_path.as_uri(), wait_until="load")
            page.evaluate("document.fonts.ready")
            page.wait_for_timeout(150)
            clip = {"x": 0, "y": 0, "width": size[0], "height": size[1]}
            base = np.asarray(Image.open(io.BytesIO(page.screenshot(clip=clip))).convert("RGB")).copy()
            for sel, i in layers:
                page.evaluate("""([sel, i]) => {
                    document.documentElement.classList.add("layer");
                    document.querySelectorAll(".on").forEach((e) => e.classList.remove("on"));
                    document.querySelectorAll(sel)[i].classList.add("on");
                }""", [sel, i])
                png = page.screenshot(clip=clip, omit_background=True)
                a = np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"), np.float32) / 255
                ys, xs = np.nonzero(a[..., 3] > 0.002)
                if not len(ys):
                    continue
                y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
                a = a[y0:y1, x0:x1].copy()
                a[..., :3] *= a[..., 3:4]
                out[(sel, i)] = {"rgba": a, "x": int(x0), "y": int(y0)}
            browser.close()
    return base, out


def _lay(frame: np.ndarray, layer: dict | None, k: float) -> None:
    """A transparent layer over the frame at its place, faded by k."""
    if layer is None or k <= 0.003:
        return
    a, x, y = layer["rgba"], layer["x"], layer["y"]
    h, w = a.shape[:2]
    roi = frame[y:y + h, x:x + w].astype(np.float32) / 255
    out = roi * (1 - a[..., 3:4] * k) + a[..., :3] * k
    frame[y:y + h, x:x + w] = np.clip(out * 255 + 0.5, 0, 255).astype(np.uint8)


class Counter:
    """The running count, '4,512 stars, out to 2,300 light-years', the numbers brighter than the words; each text
    drawn once and kept (it changes a few times a second)."""

    def __init__(self, lang: str, scale: float):
        self.lang = lang
        path = FONT_DIR / "Inter-Medium.ttf"
        size = round(29 * scale)
        self.font = ImageFont.truetype(str(path), size) if path.exists() else ImageFont.load_default(size)
        self.cache: dict[str, dict] = {}

    def sprite(self, n: int, ly: float) -> dict:
        d = words.distance_words(_nice(ly), self.lang)
        text = i18n.gl("hrv_count_one" if n == 1 else "hrv_count", self.lang, n=f"{n:,}", d=d)
        if text in self.cache:
            return self.cache[text]
        # the numbers in ink, the rest in the cards' second ink
        num, dist = f"{n:,}", d.split(" ")[0]
        parts, rest = [], text
        for bright in (num, dist):
            i = rest.find(bright)
            if i < 0:
                continue
            parts += [(rest[:i], False), (bright, True)]
            rest = rest[i + len(bright):]
        parts.append((rest, False))
        width = round(sum(self.font.getlength(s) for s, _ in parts)) + 4
        asc, desc = self.font.getmetrics()
        img = Image.new("RGBA", (width, asc + desc + 4), (0, 0, 0, 0))
        dr = ImageDraw.Draw(img)
        x = 0.0
        for s, bright in parts:
            dr.text((x, 2), s, font=self.font, fill=(245, 246, 248, 255) if bright else (236, 239, 245, 190))
            x += self.font.getlength(s)
        a = np.asarray(img, np.float32) / 255
        a[..., :3] *= a[..., 3:4]
        self.cache[text] = sp = {"rgba": a, "asc": asc}
        return sp


# --- the render -----------------------------------------------------------------------------------------------------

def render_hr_video(key: str, file: str, fmt: str = "reel", lang: str = "en", draft: bool = False, fps: int = 60,
                    res: int = 1080, progress=None, cancelled=None, log=print, speed: float = 1.0) -> dict:
    """Render the HR video of one image. Returns {"video": Path, "cover": Path | None, "seconds", "frames"}."""
    from .make import DRAFT_SCALE, _facts, _ffmpeg_config, option_tags, video_name

    lang = i18n.norm_lang(lang)
    ffmpeg = find_ffmpeg(_ffmpeg_config())
    t0 = time.time()
    f = _facts(key, file)
    d = post._stardist(f, skipped := [])
    if not d:
        raise VideoError(skipped[0].split(": ", 1)[-1] if skipped else "No stars with a distance in this image.")
    from ..library import stardist
    points = stardist.hr_points(d["stars"])
    if len(points) < 50:
        raise VideoError("Too few stars with a colour and a distance from Gaia for an HR diagram.")
    session = post.session_for(f, {})
    ctx = cards_render._glass_context(session, None, lang, "hr")
    src: Image.Image = ctx["_src"]
    obj = ctx["obj"]
    gl = lambda k, **kw: i18n.gl(k, lang, **kw)      # noqa: E731

    L = layout(fmt, (d["width"], d["height"]))
    scale = DRAFT_SCALE if draft else res / 1080
    W, H = round(L["W"] * scale) // 2 * 2, round(L["H"] * scale) // 2 * 2
    s = W / L["W"]                                     # video px per layout px
    P, Q = L["photo"], L["plot"]

    # the marks: the nearest, the farthest and the brightest of the whole photo (the video shows all of it)
    seen = [(st[2], 0.0, 0.0, st[3], st[0], st[1], i) for i, st in enumerate(d["stars"])]
    marks = cards_render.hr_marks(d, points, seen, lang)
    svg = cards_render._hr_svg(points, marks, lang, Q["w"], Q["h"], with_dots=False)
    regions = svg.count('class="region"')
    tl = _timeline(len(marks), regions)

    # the page: the background as the cards have it, at the video's shape; the photo small, its whole picture
    bg = image.fit_cover(src, session.focus, session.zoom, (L["W"], L["H"]))
    inset = GLASS_DESIGN["inset"]
    tint = glass.glass_tint(bg, GLASS_DESIGN["bg_dim"], (inset, L["panel_top"], L["W"] - inset,
                                                        L["panel_top"] + L["panel_h"]))
    k_up = max(2.0, scale * 1.5)
    small = src.resize((round(P["w"] * k_up), round(P["h"] * k_up)), Image.Resampling.LANCZOS)
    page = dict(ctx, W=L["W"], H=L["H"], L=L, tint=tint, photo_uri=image.to_data_uri(bg),
                inset_uri=image.to_data_uri(small), photo_dim=PHOTO_DIM, hr_svg=svg,
                kicker=" · ".join(x for x in (gl("dist_kicker"), obj.id) if x), title=gl("hr_title"),
                footer_right=gl("hr_credit"))
    env = Environment(loader=FileSystemLoader([str(TEMPLATES), str(cards_render.TEMPLATE_DIR)]),
                      autoescape=select_autoescape(["html", "j2"]))
    html = env.get_template("hr.html.j2").render(**page)
    layer_keys = ([(".hr .mark", i) for i in range(len(marks))] + [(".hr .sunmk", 0)]
                  + [(".hr .region", i) for i in range(regions)])
    base, layers = _shoot(html, (L["W"], L["H"]), s, layer_keys)
    if base.shape[:2] != (H, W):
        base = np.asarray(Image.fromarray(base).resize((W, H), Image.Resampling.LANCZOS))

    # the dots: on the photo where the star is, on the diagram by its colour and true brightness
    inside, step = cards_render._hr_inside(points)
    drawn = inside[::step]
    times_all, reached = _arrivals(d["stars"], points, d.get("farthest") or max(st[2] for st in d["stars"]))
    t_of = {p[0]: t for p, t in zip(points, times_all)}
    times = np.array([t_of[p[0]] for p in drawn])
    colors = [fr.hex_rgb(cards_render.star_rgb(p[1])) for p in drawn]
    kx, ky = P["w"] / d["width"], P["h"] / d["height"]
    px = [(P["x"] + d["stars"][p[0]][0] * kx) * s for p in drawn]
    py = [(P["y"] + d["stars"][p[0]][1] * ky) * s for p in drawn]
    _, _, _, _, X, Y = cards_render.hr_scale(Q["w"], Q["h"])
    hx = [(Q["x"] + X(p[1])) * s for p in drawn]
    hy = [(Q["y"] + Y(p[2])) * s for p in drawn]
    box = lambda r: (round(r["x"] * s), round(r["y"] * s), round((r["x"] + r["w"]) * s), round((r["y"] + r["h"]) * s))  # noqa: E731
    # under a pixel wide (a draft) a dot still covers a whole pixel or two: lighter, so the photo looks the same
    on_photo = DotLayer(box(P), px, py, colors, times, PHOTO_DOT * s, PHOTO_ALPHA * min(1.0, s))
    on_plot = DotLayer(box(Q), hx, hy, colors, times, HR_DOT * s, HR_ALPHA)
    all_times = np.sort(times_all)
    counter = Counter(lang, s)
    count_y = (L["count_top"] + 4) * s

    rings = []
    for m in marks:
        cx = lambda v: min(max(v, cards_render.HR_X[0]), cards_render.HR_X[1])   # noqa: E731
        cy = lambda v: min(max(v, cards_render.HR_Y[0]), cards_render.HR_Y[1])   # noqa: E731
        rings.append({"photo": ((P["x"] + m["x"] * kx) * s, (P["y"] + m["y"] * ky) * s),
                      "plot": ((Q["x"] + X(cx(m["bp_rp"]))) * s, (Q["y"] + Y(cy(m["mg"]))) * s),
                      "color": fr.hex_rgb(m["color"])})
    log(f"HR video · {len(points):,} stars ({len(drawn):,} drawn) · {len(marks)} ringed · {tl['end']:.1f} s at "
        f"{fps} fps · {W}×{H} · ready in {time.time() - t0:.1f} s")

    def ease(x: float) -> float:
        return tr.smoother(min(max(x, 0.0), 1.0))

    def make(i: int) -> np.ndarray:
        t = i / fps * speed
        frame = base.copy()
        dim = ease((t - tl["dim"]) / 0.6)
        on_photo.lay(frame, t, 1 - (1 - DIM_PHOTO_DOTS) * dim)
        on_plot.lay(frame, t, 1 - (1 - DIM_DOTS) * dim)
        n = int(np.searchsorted(all_times, t, side="right"))
        sp = counter.sprite(n, reached(t))
        _lay(frame, {"rgba": sp["rgba"], "x": round(L["x"] * s), "y": round(count_y)}, 1.0)
        for j, (ring, at) in enumerate(zip(rings, tl["marks"])):
            draw = ease((t - at) / tr.RING_DRAW)
            if draw <= 0:
                continue
            fr.draw_ring(frame, *ring["photo"], 9 * s, ring["color"], 2.4 * s, draw)
            fr.draw_ring(frame, *ring["plot"], 12 * s, ring["color"], 3 * s, draw)
            _lay(frame, layers.get(layer_keys[j]), ease((t - at - LABEL_IN) / LABEL_FADE))
        _lay(frame, layers.get((".hr .sunmk", 0)), ease((t - tl["sun"]) / FADE))
        for j, at in enumerate(tl["regions"]):
            _lay(frame, layers.get(layer_keys[len(marks) + 1 + j]), ease((t - at) / FADE))
        return frame

    stem = f["stem"]
    out = post.POST_DIR / stem / video_name(stem, fmt, lang, draft, res, "hr", option_tags(fps, speed))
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
        Image.fromarray(make(total - 1)).save(cover)
    log(f"{out.name}: {total} frames in {time.time() - t1:.1f} s")
    return {"video": out, "cover": cover, "seconds": tl["end"] / speed, "frames": total}

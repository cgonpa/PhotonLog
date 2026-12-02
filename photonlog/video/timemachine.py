"""The time machine video: the photo's own stars set moving as Gaia measured them (library/motion.py), the years
counting at the top left.

Made for a Reel: moving by the second second, one trip out and one back, about 20 s. It opens on the finished photo
with only the watermark; the name and the diagram of motions at the top right come in (each star by how fast it
drifts east and north: a cluster's stars a tight gold clump), and the years run forward, the sky held still, the
cluster's stars flaring gold one after another as they set off: every star slides along its own straight line, a
short tail behind it (the cluster's gold), the cluster's together, leaving the nebula behind. A pause, the tails
fading out so the photo itself is the sky in so many years, while the camera closes in on the cluster where it now
is. Then it rides back to today with it: the cluster stays put while the other stars and the nebula slide back past
behind it (their tails as seen from the cluster), the camera easing out as it goes, until the cluster is back in its
place in the photo. The camera pulls out and everything fades away to the finished photo alone, as the video began:
the Reel loops. Without a cluster the way back is with the sky held still too.

The stars are cut out of the photo as for the 3-D fly (video/fly.py: <image>_starless.jpg is needed), so the first
frame is the photo exactly; a star Gaia has no motion for stays where it is, in the background.
"""

from __future__ import annotations

import math
import os
import time
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
from PIL import Image, ImageDraw

from ..cards import i18n, post, render as cards_render
from ..core.catalog import with_article
from . import frames as fr
from . import hr
from . import tour as tr
from .encode import Encoder, VideoError, find_ffmpeg
from .hrclean import COUNT_PX, CREDIT_PX, INK, INK_2, INK_3, M, NAME_PX, _backing, _font, lay, layout, text_sprite, u8
from .watermark import stamped, watermark

GOLD = (255, 206, 110)
FIELD = (170, 190, 230)
TAIL = 0.25              # a star's tail: the last quarter of its way,
TAIL_MAX = 70            # no longer than this (1080 px wide units): a near star's would cross the whole photo
FIELD_TAILS = 1500       # the field's brightest stars have one (thousands would hatch the sky over)
CORE_MIN = 60            # photo px: a galaxy's core, where the Gaia sources are its own (no motion), at least this
ZOOM, ZOOM_MAX = 1.35, 2.4   # how close the camera comes on the cluster to travel with it (closer, up to the
                             # second, where the cluster has travelled near the photo's edge: no sky past it shows)
FLASH_S, FLASH_SPREAD = 0.9, 0.6   # each of the cluster's stars flares this long as the years set off, one after
FLASH_R = 2.0, (5, 18)             # another over this long; its glow (1080 px units), and its core (its light over
FLASH_CORE = 60                    # this, of 255) this wide or less flares fully, this wide or more a quarter (a big
                                   # one is bright already)
WHEN_PX = 46             # the years, under the name

# the timeline, in seconds from the first frame
TITLE_AT, TITLE_IN = 0.3, 0.6
PANEL_AT, PANEL_IN = 0.8, 0.6   # the diagram of motions and the years ("Today")
GO = 2.0                 # the years set off, the cluster's stars flare and the line says how many travel together
FORWARD, HOLD, BACK = 6.0, 2.6, 3.6
CLOSE_IN, RIDE_BACK, PULL_OUT = 1.6, 5.0, 1.4   # with a cluster: the close-in (the end of the hold), the way back with it
CLEAN_AT, CLEAN_IN = 0.2, 0.6   # in a hold, the tails go (the photo alone, as the sky will be) and come back to rewind
END_HOLD, END_FADE, END_CLEAN = 0.6, 1.2, 1.6


def _timeline(cluster: bool) -> dict:
    t = GO
    back = RIDE_BACK if cluster else BACK
    out = {"go": t, "far": t + FORWARD, "back": t + FORWARD + HOLD, "today": t + FORWARD + HOLD + back}
    t = out["today"]
    if cluster:
        out.update(close=out["back"] - CLOSE_IN, pull=t)
        t += PULL_OUT
    out["outro"] = t + END_HOLD
    out["end"] = out["outro"] + END_FADE + END_CLEAN
    return out


def seconds(cluster: bool = True) -> float:
    return _timeline(cluster)["end"]


def _ease(x: float) -> float:
    return tr.smoother(min(max(x, 0.0), 1.0))


def _round_years(y: float, span: int) -> int:
    step = 100 if span <= 100_000 else 1000
    return int(round(y / step) * step)


def _glow(background: Image.Image, x: float, y: float, r: float):
    """Lift a globular cluster's glow (round x, y, radius r: photo px) out of the background: (the background less it,
    (a sprite of it as fly's: (levels, cx, cy), its x, its y)), or None for the sprite when it is off the photo. The
    glow is the light over the sky round it (the median of a ring at 1.3 to 1.6 r), faded out from 0.6 r to r."""
    bg = np.asarray(background, np.float32).copy()
    H, W = bg.shape[:2]
    e = int(1.6 * r) + 2
    x0, y0, x1, y1 = max(0, int(x) - e), max(0, int(y) - e), min(W, int(x) + e), min(H, int(y) + e)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return background, None
    reg = bg[y0:y1, x0:x1]
    yy, xx = np.mgrid[y0:y1, x0:x1]
    d = np.hypot(xx - x, yy - y)
    ring = (d > 1.3 * r) & (d < 1.6 * r)
    sky = np.median(reg[ring], axis=0) if ring.sum() > 50 else np.percentile(reg.reshape(-1, 3), 20, axis=0)
    m = np.clip((r - d) / (0.4 * r), 0, 1)
    m = m * m * (3 - 2 * m)
    glow = np.clip(reg - sky, 0, None) * m[..., None]
    reg -= glow
    levels = [glow]
    from .fly import LEVELS
    for _ in range(LEVELS - 1):
        g = levels[-1]
        if min(g.shape[:2]) < 2:
            break
        levels.append(cv2.resize(g, (max(1, g.shape[1] // 2), max(1, g.shape[0] // 2)), interpolation=cv2.INTER_AREA))
    out = Image.fromarray(np.clip(bg + 0.5, 0, 255).astype(np.uint8))
    return out, ((levels, x - x0, y - y0), x, y)


def render_time_video(key: str, file: str, fmt: str = "reel", lang: str = "en", draft: bool = False, fps: int = 60,
                      res: int = 1080, progress=None, cancelled=None, log=print, speed: float = 1.0,
                      clean: bool = True) -> dict:
    """Render the time machine video of one image (clean: the tails fade out in the pauses). Returns {"video": Path, "cover": Path | None, "seconds", "frames"}."""
    from ..library import crops, gaia, motion, platesolve
    from . import fly, gpu
    from .make import DRAFT_SCALE, _facts, _ffmpeg_config, option_tags, video_name

    lang = i18n.norm_lang(lang)
    gl = lambda k, **kw: i18n.gl(k, lang, **kw)      # noqa: E731
    ffmpeg = find_ffmpeg(_ffmpeg_config())
    t0 = time.time()
    f = _facts(key, file)
    if not f["starless"]:
        raise VideoError("The time machine moves the stars out of the photo: save the same image without its stars "
                         "beside it as <image>_starless.jpg.")
    d = post._stardist(f, skipped := [])
    if not d:
        raise VideoError(skipped[0].split(": ", 1)[-1] if skipped else "No stars with a distance in this image.")
    image = crops._frame_path(f["version"]["path"])
    sol = platesolve.load(image)
    mo = motion.of_image(image, sol, d)
    cl = mo["cluster"]
    span = int(mo["span"])
    session = post.session_for(f, {})
    ctx = cards_render._glass_context(session, None, lang, "hr")
    src: Image.Image = ctx["_src"]
    sw, sh = src.size
    try:
        rows = gaia.stars(sol, platesolve.image_path(sol).stem)
    except gaia.GaiaError as e:
        raise VideoError(str(e)) from e
    starless = cards_render._starless_photo(session, src.size)
    sprites, xs, ys, _, background, found, gi = fly._CUTS.get(src, starless, sol, rows, log)

    # each sprite's motion in photo px a year, and whether it is one of the cluster's (by the rule motion.members drew
    # up, its Gaia star's own numbers)
    kx, ky = sw / sol["width"], sh / sol["height"]
    vx, vy = np.zeros(len(xs)), np.zeros(len(xs))
    member = np.zeros(len(xs), bool)
    rough = np.zeros(len(xs), bool)              # a naked-eye member: Gaia's motion of it is rough, it goes with the cluster
    has = np.array([g >= 0 and rows[g][7] is not None and rows[g][8] is not None for g in gi], bool)
    if has.any():
        r = np.array([rows[g][:2] + rows[g][7:9] for g in gi[has]], np.float64)          # ra, dec, pmra, pmdec
        x0, y0 = platesolve.sky_to_image(sol, r[:, 0], r[:, 1])
        step = 1000.0 / 3.6e6
        x1, y1 = platesolve.sky_to_image(sol, r[:, 0] + r[:, 2] * step / np.cos(np.radians(r[:, 1])), r[:, 1] + r[:, 3] * step)
        vx[has], vy[has] = (x1 - x0) / 1000 * kx, (y1 - y0) / 1000 * ky
        if cl:
            for j, g in zip(np.nonzero(has)[0], gi[has]):
                row = rows[g]
                member[j] = motion.is_member(cl, xs[j] / kx, ys[j] / ky, row[3], row[7], row[8], row[2])
                rough[j] = member[j] and row[2] < motion.BRIGHT_G
    # the Gaia sources on a galaxy's core are its own clusters and knots, not stars of ours: they stay put
    from .make import _photo_size, candidates
    size = _photo_size(f)
    cands = candidates(f, size)
    kc = sw / size[0]
    for c in cands:
        if c["kind"] == "galaxy" and c["r"]:
            core = np.hypot(xs - c["x"] * kc, ys - c["y"] * kc) <= min(c["r"], max(0.25 * c["r"], CORE_MIN)) * kc
            vx[core], vy[core], has[core], member[core] = 0, 0, False, False
    cvx, cvy = (float(np.median(vx[member])), float(np.median(vy[member]))) if member.any() else (0.0, 0.0)
    vx[rough & member], vy[rough & member] = cvx, cvy
    if cl and member.sum() < motion.MIN_MEMBERS:
        cl = None                                # too few of its stars cut out of this photo to follow
        member[:] = False
    # a globular cluster's glow (its countless fainter stars, left in the starless copy) goes with it
    glob = next((c for c in cands if c["main"] and "Globular" in (c["type"] or "")), None) if cl and cl.get("main") else None
    if glob:
        background, glow = _glow(background, glob["x"] * kc, glob["y"] * kc, glob["r"] * kc)
        if glow:
            sprites = [*sprites, glow[0]]
            xs, ys = np.append(xs, glow[1]), np.append(ys, glow[2])
            vx, vy = np.append(vx, cvx), np.append(vy, cvy)
            has, member = np.append(has, False), np.append(member, False)
    flux = np.array([float(lv[0].sum()) for lv, _, _ in sprites])
    core_r = np.array([math.sqrt((lv[0].mean(axis=2) > FLASH_CORE).sum() / math.pi) for lv, _, _ in sprites])   # photo px
    tailed = member | (has & (flux >= (np.sort(flux[has & ~member])[-FIELD_TAILS] if (has & ~member).sum() > FIELD_TAILS else 0)))
    tl = _timeline(cl is not None)
    flash_at = tl["go"] + np.random.default_rng(7).random(len(xs)) * FLASH_SPREAD
    flash_gain = np.clip(1 - 0.75 * (core_r * 1080 / sw - FLASH_R[1][0]) / (FLASH_R[1][1] - FLASH_R[1][0]), 0.25, 1)

    L = layout(fmt)
    scale = DRAFT_SCALE if draft else res / 1080
    W, H = round(L["W"] * scale) // 2 * 2, round(L["H"] * scale) // 2 * 2
    s = W / L["W"]
    # the camera: the whole photo filling the video, then closer on the cluster's middle, travelling with it
    w0 = min(sw, sh * W / H)
    base = (sw / 2, sh / 2)
    mx, my = (float(np.median(xs[member])), float(np.median(ys[member]))) if cl else base

    def riding(y: float) -> tuple[float, float, float]:
        """The camera on the cluster's middle as it is in y years: ZOOM, closer where that would show past the
        photo's edge (up to ZOOM_MAX, then off its middle)."""
        x_, y_ = mx + cvx * y, my + cvy * y
        room = max(min(x_, sw - x_), 1.0), max(min(y_, sh - y_), 1.0)       # half the window it can have
        w = max(min(w0 / ZOOM, 2 * room[0], 2 * room[1] * W / H), w0 / ZOOM_MAX)
        h = w * H / W
        return min(max(x_, w / 2), sw - w / 2), min(max(y_, h / 2), sh - h / 2), w

    def years(t: float) -> float:
        if t < tl["go"]:
            return 0.0
        if t < tl["back"]:
            return span * _ease((t - tl["go"]) / FORWARD)
        if t < tl["today"]:
            return span * (1 - _ease((t - tl["back"]) / (tl["today"] - tl["back"])))
        return 0.0

    holds = [(tl["far"], tl["back"])]

    def marks(t: float) -> float:
        """How much of the tails shows: none in a hold, so the photo itself is the sky in so many years."""
        k = 1.0
        for a, b in holds if clean else []:
            k *= 1 - _ease((t - a - CLEAN_AT) / CLEAN_IN) * (1 - _ease((t - b) / CLEAN_IN))
        return k

    def camera(t: float) -> tuple[float, float, float, float]:
        """(cx, cy, w) in photo px, and how much it travels with the cluster (0 … 1)."""
        if not cl or t < tl["close"]:
            return base[0], base[1], w0, 0.0
        g = _ease((t - tl["close"]) / CLOSE_IN) * (1 - _ease((t - tl["pull"]) / PULL_OUT))
        rx, ry, rw = riding(years(t))
        return base[0] + (rx - base[0]) * g, base[1] + (ry - base[1]) * g, w0 + (rw - w0) * g, g

    times = np.arange(0, tl["end"] + 0.1, 0.1)
    canvas = fr.Canvas(background, (W, H), [camera(float(t))[:3] for t in times])
    splat = gpu.Splatter.make(sprites, fly.LEVELS, log) if len(xs) else None

    # the words: the name, the years under it, a line under them saying what is going on
    name = i18n.common_name(ctx["name"], lang)
    cl_name = i18n.common_name(cl.get("label") or cl["name"], lang) if cl else ""
    cl_words = (i18n.es_name(cl_name) if lang == "es" else with_article(cl_name)) if cl else ""
    name_sp = text_sprite([(name, "semibold", INK)], round(NAME_PX * s))
    when_cache: dict[int, dict] = {}

    def when_sprite(y: float) -> dict:
        n = _round_years(y, span)
        sp = when_cache.get(n)
        if sp is None:
            words_ = gl("tm_today") if n == 0 else gl("tm_future", n=f"{n:,}") if n > 0 else gl("tm_past", n=f"{-n:,}")
            if lang == "es":
                words_ = words_.replace(",", ".")
            if len(when_cache) > 400:
                when_cache.clear()
            when_cache[n] = sp = text_sprite([(words_, "semibold", INK)], round(WHEN_PX * s))
        return sp

    n_members = int(member.sum())
    captions = [(GO, gl("tm_together", n=f"{n_members:,}", name=cl_words) if cl else gl("tm_alone")),
                (tl["back"], gl("tm_back_with", name=cl_words) if cl else gl("tm_rewind"))]
    hx, hy, S = L["hr"]
    room = (hx - M - 16) * s                     # the words keep left of the diagram

    def cap_lines(text: str) -> list[dict]:
        """A caption on one line, or two where it would run under the diagram (broken after its colon, else at a
        space near the middle)."""
        one = text_sprite([(text, "medium", INK_2)], round(COUNT_PX * s))
        if one["w"] - 2 * one["pad"] <= room:
            return [one]
        cut = text.find(": ") + 1 or text.rfind(" ", 0, len(text) // 2 + 6)
        return [text_sprite([(part.strip(), "medium", INK_2)], round(COUNT_PX * s)) for part in (text[:cut], text[cut:])]

    cap_sp = [cap_lines(c) for _, c in captions]
    credit = text_sprite([(gl("tm_credit"), "regular", INK_3)], round(CREDIT_PX * s))
    y_when = (L["top"] + NAME_PX * 1.25) * s
    y_cap = y_when + WHEN_PX * 1.3 * s

    log(f"Time machine · {len(xs):,} stars cut out ({int(has.sum()):,} moving){f' · {cl_name}: {n_members:,} of its stars' if cl else ''} · "
        f"{span:,} years · {tl['end']:.1f} s at {fps} fps · {W}×{H} · ready in {time.time() - t0:.1f} s")

    def make(i: int) -> np.ndarray:
        t = i / fps * speed
        cx, cy, w, follow = camera(t)            # follow: how much it travels with the cluster
        y = years(t)
        k = W / w
        back = canvas.view((cx, cy, w))
        X = xs + vx * y
        Y = ys + vy * y
        px = (X - (cx - w / 2)) * k
        py = (Y - (cy - w * H / W / 2)) * k
        pad = 40
        show = (px > -pad) & (px < W + pad) & (py > -pad) & (py < H + pad)
        idx = np.nonzero(show)[0]
        scl = np.full(len(idx), k)
        gain = np.ones(len(idx))
        frame = None
        if splat is not None:
            try:
                frame = splat.frame(back, idx, px[idx], py[idx], scl, gain)
            except Exception:  # noqa: BLE001 - the card gave out: this frame on the CPU
                frame = None
        if frame is None:
            out = back.astype(np.float32)
            for j in idx:
                levels, scx, scy = sprites[j]
                fly._splat(out, levels, scx, scy, k, float(px[j]), float(py[j]), 1.0)
            frame = u8(out)
        # the tails, added on top
        k_marks = marks(t)
        k_tail = min(abs(y) / max(span * 0.04, 1), 1.0) * k_marks
        if k_tail > 0.01:
            over = np.zeros_like(frame)
            S16 = 16
            if k_tail > 0.01:
                # behind each star the last of its way: on the way out back to fewer years, on the way back on to
                # more; riding with the cluster, as seen from it (where the camera was then: the cluster's own
                # tails come to nothing, the others' streak back past it)
                yt = y * (1 - TAIL) if t < tl["back"] else min(span, y + TAIL * (span - y))
                dcx, dcy = 0.0, 0.0
                if follow > 0:
                    (ax0, ay0, _), (ax1, ay1, _) = riding(yt), riding(y)
                    dcx, dcy = follow * (ax0 - ax1), follow * (ay0 - ay1)
                ax_ = ((xs + vx * yt - (cx + dcx - w / 2)) * k)
                ay_ = ((ys + vy * yt - (cy + dcy - w * H / W / 2)) * k)
                tmax = TAIL_MAX * s
                for j in np.nonzero(show & tailed)[0]:
                    col = GOLD if member[j] else FIELD
                    dx, dy = ax_[j] - px[j], ay_[j] - py[j]
                    ln = math.hypot(dx, dy)
                    if ln > tmax:
                        dx, dy = dx * tmax / ln, dy * tmax / ln
                    cv2.line(over, (int((px[j] + dx) * S16), int((py[j] + dy) * S16)), (int(px[j] * S16), int(py[j] * S16)),
                             tuple(int(c * (0.55 if member[j] else 0.16) * k_tail) for c in col),
                             max(1, round(1.4 * s)), cv2.LINE_AA, 4)
            frame = cv2.add(frame, over)
        # the cluster's stars flaring as the years set off
        if cl and tl["go"] <= t < tl["go"] + FLASH_SPREAD + FLASH_S:
            on = np.nonzero(show & member)[0]
            ff = frame.astype(np.float32)
            stretch = FLASH_S / hr.FLASH                 # hr.flash's flare, slower
            hr.flash(ff, px[on], py[on], np.tile(np.float32(GOLD), (len(on), 1)), flash_at[on] / stretch, t / stretch,
                     FLASH_R[0] * s, flash_gain[on])
            frame = u8(ff)
        # the words and the diagram
        k_ui = _ease((t - PANEL_AT) / PANEL_IN) * (1 - _ease((t - tl["outro"]) / END_FADE))
        k_name = _ease((t - TITLE_AT) / TITLE_IN) * (1 - _ease((t - tl["outro"]) / END_FADE))
        lay(frame, name_sp, M * s - name_sp["pad"], L["top"] * s - name_sp["pad"], k_name)
        ws = when_sprite(y)
        lay(frame, ws, M * s - ws["pad"], y_when - ws["pad"], k_ui)
        for j, (at, _) in enumerate(captions):
            until = captions[j + 1][0] if j + 1 < len(captions) else math.inf
            kc = _ease((t - at) / 0.5) * (1 - _ease((t - until) / 0.3)) * (1 - _ease((t - tl["outro"]) / END_FADE))
            if j and t < until:                  # the one before goes out first
                kc *= _ease((t - at - 0.3) / 0.4)
            for n_, sp in enumerate(cap_sp[j]):
                lay(frame, sp, M * s - sp["pad"], y_cap + n_ * COUNT_PX * 1.25 * s - sp["pad"], kc)
        lay(frame, credit, (hx + S) * s - credit["w"] + credit["pad"], (hy + S + 8) * s - credit["pad"], k_ui)
        # the end: the finished photo alone, as the first frame
        k_end = _ease((t - tl["outro"] - END_FADE * 0.3) / END_FADE)
        if k_end > 0:
            frame = cv2.addWeighted(frame, 1 - k_end, _first(), k_end, 0)
        return frame

    first_cache: dict = {}

    def _first() -> np.ndarray:
        """The first frame (the photo exactly), once."""
        if "f" not in first_cache:
            first_cache["f"] = make_plain(0.0)
        return first_cache["f"]

    def make_plain(t: float) -> np.ndarray:
        cx, cy, w, _ = camera(t)
        k = W / w
        back = canvas.view((cx, cy, w))
        px = (xs - (cx - w / 2)) * k
        py = (ys - (cy - w * H / W / 2)) * k
        idx = np.nonzero((px > -40) & (px < W + 40) & (py > -40) & (py < H + 40))[0]
        if splat is not None:
            try:
                return splat.frame(back, idx, px[idx], py[idx], np.full(len(idx), k), np.ones(len(idx)))
            except Exception:  # noqa: BLE001
                pass
        out = back.astype(np.float32)
        for j in idx:
            levels, scx, scy = sprites[j]
            fly._splat(out, levels, scx, scy, k, float(px[j]), float(py[j]), 1.0)
        return u8(out)

    stem = f["stem"]
    out = post.POST_DIR / stem / video_name(stem, fmt, lang, draft, res, "time",
                                            option_tags(fps, speed, tmclean=clean))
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
        if splat:
            splat.release()
        raise
    enc.close()
    cover = None
    if not draft:
        cover = out.with_name(out.stem + "_cover.png")
        Image.fromarray(make_w(min(total - 1, int(tl["far"] / speed * fps)))).save(cover)   # the tails still on
    if splat:
        splat.release()
    log(f"{out.name}: {total} frames in {time.time() - t1:.1f} s")
    return {"video": out, "cover": cover, "seconds": tl["end"] / speed, "frames": total}

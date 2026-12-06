"""The asteroid video: a known asteroid the subs caught (library/asteroids.py), shown in the subs themselves.

It opens on the finished photo with only the watermark; the name comes in and the camera closes in on the patch of
sky the asteroid crossed that night, "Asteroid caught! while photographing …", its name, what it is, how big and how far coming in at the top left. The photo
then gives way to the subs, one after another, each set on the photo's stars (every sub has its own map of the sky,
from the star match), so the stars stand still and the asteroid creeps across, ringed in gold with a short line
behind it and the time of night counting. The stack keeps what stands still, so in the finished photo the asteroid is
at most a faint streak: when the subs end the photo comes back with its path drawn on it, the line then fading back
to let that streak show where there is one. Last the camera pulls out and the words fade away to the photo alone, as
the video began: a Reel loops.

Unless turned off (`solar`), the camera doesn't pull out there: the patch of sky with the path shrinks away into the
asteroid's ring for the Solar System part (video/solar.py), the ring becoming the asteroid on its orbit, with every
other one the image's subs caught and the line of sight from each to the Earth and on to the target. Then the camera
dives back into the ring, the patch of sky grows back out of it, and only then pulls out to the photo alone, so the
Reel still loops.

Under the path, how far it went while the subs were taken: the time from the first sub to the last, its speed round
the Sun (from the orbit, vis-viva at its distance from the Sun that night) and the km that makes.

The subs are shown as they are, in grey: a sliding mean of a few of them (as many as keep the asteroid a point: a few
minutes of light for a slow one), the same stretch for the whole night, so it reads as the raw night it is.
"""

from __future__ import annotations

import math
import os
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import cv2
import numpy as np

from ..cards import i18n, post, render as cards_render
from . import frames as fr
from . import solar
from . import tour as tr
from .encode import Encoder, VideoError, find_ffmpeg
from .hrclean import COUNT_PX, CREDIT_PX, INK, INK_2, INK_3, M, draw_line, layout, lay, text_sprite, u8
from .watermark import stamped, watermark

GOLD = (255, 206, 110)
GOLD_INK = (*GOLD, 255)
WINDOW_MIN = 240.0        # arcsec: the patch of sky the camera closes in on, at least this wide,
WINDOW_TRACK = 3.2        # and this many times the way the asteroid went that night
SUB_SCALE = 2.3           # arcsec a pixel of the subs, full resolution (2.9 µm at 260 mm); other optics: in proportion
MEAN_OF = (6, 32)         # subs in the sliding mean: as many as keep the asteroid within
MEAN_SMEAR = 1.5          # this many of the subs' pixels (a slow one gets more, a fast one fewer)
SMOOTH = 0.8              # px of the subs: a light blur, so the noise doesn't turn to blotches when enlarged
BLACK, WHITE = 1.0, 30.0  # the stretch: black this many times the noise over the sky (the grain mostly dark), white
GAMMA = 0.6               # this many times
RING_R, RING_W = 34.0, 2.2       # the ring round the asteroid, 1080 px wide units
LINE_REST = 0.25          # how bright the path stays once it has faded back, over the photo's own streak
TRAIL_W = 2.0
HEAD_PX = 58              # "Asteroid caught!", at the top
WHILE_PX = 38             # "while photographing the Pleiades", under it
NAME2_PX = 38             # the asteroid's name, under those
WHEN_PX = 40

# the timeline, in seconds from the first frame
# (paced for a Reel: the words within the first second, the camera closing in before the second)
TITLE_AT, TITLE_IN = 0.3, 0.6
ZOOM_AT, ZOOM_IN = 0.8, 2.8
INFO_AT, INFO_IN = 2.4, 0.7
SUBS_AT, SUBS_IN = 3.9, 0.9       # the photo giving way to the subs
SUBS = 5.6                         # the whole night
SUBS_HOLD = 0.6
BACK_IN = 0.9                      # the subs giving way to the photo with the path
PATH_HOLD = 2.6
OUT = 2.2                          # the camera pulling out
END_CLEAN = 1.2
WORDS_OFF = 0.7                    # with the Solar System part: the words fading before it, not to come back
RETURN_HOLD = 0.7                  # back on the path after it, before the camera pulls out
GM_KMS = 29.7847                   # km/s: the speed of a circular orbit 1 AU from the Sun (vis-viva's scale)


def _timeline(bodies: int = 0, mirrored: bool = False) -> dict:
    """bodies: the asteroids of the Solar System part (0: none, the video ends on the photo)."""
    t = {"subs": SUBS_AT, "play": SUBS_AT + SUBS_IN}
    t["played"] = t["play"] + SUBS
    t["back"] = t["played"] + SUBS_HOLD
    t["path"] = t["back"] + BACK_IN
    t["out"] = t["path"] + PATH_HOLD
    if bodies:                         # from the path into the Solar System and back, then the camera pulls out
        t["solar"] = t["out"]
        t["return"] = t["solar"] + solar.seconds(bodies, mirrored)
        t["out"] = t["return"] + RETURN_HOLD
    t["end"] = t["out"] + OUT + END_CLEAN
    return t


def seconds(bodies: int = 0, mirrored: bool = False) -> float:
    return _timeline(bodies, mirrored)["end"]


def _ease(x: float) -> float:
    return tr.smoother(min(max(x, 0.0), 1.0))


def _words(o: dict, lang: str) -> tuple[str, str, str]:
    """The asteroid's name, what it is and how big, how far."""
    gl = lambda k, **kw: i18n.gl(k, lang, **kw)       # noqa: E731
    name = f"({o['number']}) {o['name']}" if o.get("number") else o["name"]
    from ..library.asteroids import kind_of
    key = f"ast_{kind_of(o.get('class'))}"
    kind = gl(key if key in i18n.GLASS["en"] else "ast_")
    d = o.get("diameter_km")
    if d:
        km = f"{d:,.0f}" if d >= 10 else f"{d:.1f}"
        if lang == "es":
            km = km.replace(",", "X").replace(".", ",").replace("X", ".")
        what = gl("ast_size_about" if o.get("diameter_estimated") else "ast_size", kind=kind, km=km)
    else:
        what = kind
    mkm = o["dg_au"] * 149.5978707
    far = gl("ast_away", n=f"{mkm:,.0f}") if mkm >= 1 else gl("ast_away_km", n=f"{mkm * 1e6:,.0f}")
    if lang == "es":
        far = far.replace(",", ".")
    return name, what, far


def _speed(o: dict) -> float | None:
    """km/s round the Sun that night: vis-viva, from the orbit's size and its distance from the Sun; None without."""
    from ..library import orbits

    a, r = o.get("a_au") or (orbits.elements(o.get("number"), o["name"]).get("elements") or {}).get("a"), o.get("dh_au")
    if not a or not r or 2 / r <= 1 / a:
        return None
    return GM_KMS * math.sqrt(2 / r - 1 / a)


def _km(km: float, lang: str) -> str:
    """'193,000' / '193.000': three figures, the way a counter reads."""
    out = f"{float(f'{km:.3g}'):,.0f}"
    return out.replace(",", ".") if lang == "es" else out


def _moved(o: dict, mids: list[datetime], lang: str) -> str | None:
    """"2 h 18 min · 193,000 km · 23.2 km/s round the Sun": from the first sub to the last, how far it went round the
    Sun at that speed; None without it."""
    v = _speed(o)
    if v is None or len(mids) < 2:
        return None
    span = (mids[-1] - mids[0]).total_seconds()
    h, m = divmod(round(span / 60), 60)
    kms = f"{v:.1f}".replace(".", ",") if lang == "es" else f"{v:.1f}"
    return i18n.gl("ast_moved", lang, time=f"{h} h {m:02d} min" if h else f"{m} min", km=_km(v * span, lang), v=kms)


def _subs(kept: dict, o: dict, log) -> tuple[list, list[datetime], list[dict], float]:
    """The night's subs that got a map of the sky (in time order): their paths, mid-exposure times and maps, and
    arcsec a pixel of them at full resolution (2.3 on the S50 Pro, 3.7 on the S30 Pro)."""
    from datetime import date

    from ..library import asteroids
    from ..library.build import _resolve, load_config

    cfg = load_config()
    frames = asteroids.night_frames(kept["target"], date.fromisoformat(kept["night"]), _resolve(cfg["raw_dir"]),
                                    int(cfg["night_cutoff_hour"]))
    maps = kept.get("maps", {}).get("subs", {})
    use = [f for f in frames if f.path.name in maps and maps[f.path.name].get("zp") is not None]
    if len(use) < 2 * MEAN_OF[1]:
        raise VideoError(f"Only {len(use)} of {o['name']}'s subs are still on disk with a map of the sky: too few to show it.")
    return [f.path for f in use], [f.mid for f in use], [maps[f.path.name] for f in use], SUB_SCALE * use[0].scale / asteroids.SCALE


def _photo_to_tangent(sol: dict, kx: float, box: tuple[float, float, float, float], tangent) -> np.ndarray:
    """3x3: photo px -> the night's tangent plane (arcsec), fitted over a box of the photo (a TAN solve is affine
    to well under a pixel over a few arcminutes)."""
    from ..library import asteroids, platesolve

    x0, y0, x1, y1 = box
    gx, gy = np.meshgrid(np.linspace(x0, x1, 6), np.linspace(y0, y1, 6))
    ra, dec = platesolve.image_to_sky(sol, gx.ravel() / kx, gy.ravel() / kx)
    xi, eta = asteroids._tangent(ra, dec, *tangent)
    m = np.column_stack([gx.ravel(), gy.ravel(), np.ones(gx.size)])
    a, *_ = np.linalg.lstsq(m, np.column_stack([xi, eta]), rcond=None)
    return np.vstack([a.T, [0, 0, 1]])


def _cube(paths: list, maps: list[dict], grid_to_tangent: np.ndarray, size: tuple[int, int], cancelled, log) -> np.ndarray:
    """Each sub cut to the window and set on the photo's stars: n x h x w float32, its sky taken off and its light
    scaled to the night's middle (the zero points of the star match)."""
    from astropy.io import fits

    gw, gh = size
    zp0 = float(np.median([m["zp"] for m in maps]))
    corners = np.array([[0, 0, 1], [gw, 0, 1], [0, gh, 1], [gw, gh, 1]], float).T

    def one(k: int) -> np.ndarray:
        a = np.vstack([np.reshape(maps[k]["a"], (2, 3)), [0, 0, 1]])         # tangent -> binned sub px
        full = np.array([[2, 0, 0.5], [0, 2, 0.5], [0, 0, 1]]) @ a @ grid_to_tangent    # grid -> full-resolution px
        c = full @ corners
        x0, y0 = int(math.floor(c[0].min())) - 6, int(math.floor(c[1].min())) - 6
        x0, y0 = x0 - x0 % 2, y0 - y0 % 2                                   # a whole Bayer cell
        x1, y1 = int(math.ceil(c[0].max())) + 6, int(math.ceil(c[1].max())) + 6
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            # only the window's pixels read off the disk (unsigned 16-bit is stored signed, with BZERO)
            with fits.open(paths[k], memmap=True, do_not_scale_image_data=True) as h:
                d, hd = h[0].data, h[0].header
                H, W = d.shape
                raw = np.zeros((y1 - y0, x1 - x0), np.float32)
                sx0, sy0, sx1, sy1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
                if sx0 < sx1 and sy0 < sy1:
                    raw[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = (d[sy0:sy1, sx0:sx1] * float(hd.get("BSCALE", 1))
                                                                  + float(hd.get("BZERO", 0)))
        # each pixel with its 2x2 cell (one red, two greens, one blue): grey at full resolution, centred half a
        # pixel up and left of where it sits
        grey = cv2.blur(raw, (2, 2), anchor=(1, 1))
        shift = np.array([[1, 0, -x0 + 0.5], [0, 1, -y0 + 0.5], [0, 0, 1]])
        m = (shift @ full)[:2].astype(np.float32)
        out = cv2.warpAffine(grey, m, (gw, gh), flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
                             borderMode=cv2.BORDER_REPLICATE)
        out -= float(np.median(out))
        return out * 10 ** (0.4 * (zp0 - maps[k]["zp"]))

    out = np.empty((len(paths), gh, gw), np.float32)
    with ThreadPoolExecutor(max(2, min(8, (os.cpu_count() or 4) - 1))) as ex:
        for k, img in enumerate(ex.map(one, range(len(paths)))):
            out[k] = img
            if cancelled and cancelled():
                raise VideoError("Cancelled.")
    log(f"Asteroid · {len(paths)} subs cut to {gw}×{gh} px")
    return out


def render_asteroid_video(key: str, file: str, fmt: str = "reel", lang: str = "en", draft: bool = False, fps: int = 60,
                          res: int = 1080, progress=None, cancelled=None, log=print, speed: float = 1.0,
                          with_solar: bool = True) -> dict:
    """Render the asteroid video of one image, with the Solar System part at the end unless with_solar is False.
    Returns {"video": Path, "cover": Path | None, "seconds", "frames"}."""
    from ..library import asteroids, crops, platesolve
    from .make import DRAFT_SCALE, _facts, _ffmpeg_config, option_tags, video_name

    lang = i18n.norm_lang(lang)
    gl = lambda k, **kw: i18n.gl(k, lang, **kw)      # noqa: E731
    ffmpeg = find_ffmpeg(_ffmpeg_config())
    t0 = time.time()
    f = _facts(key, file)
    best = asteroids.best_of_image(f["version"]["path"])
    if best is None:
        raise VideoError("No asteroid seen in this image's subs: look for them first (Plate solving, Asteroids).")
    o, kept = best
    sol = platesolve.load(crops._frame_path(f["version"]["path"]))
    session = post.session_for(f, {})
    ctx = cards_render._glass_context(session, None, lang, "hr")
    src = ctx["_src"]
    sw, sh = src.size
    kx = sw / sol["width"]

    paths, mids, maps, sub_scale = _subs(kept, o, log)
    lat, lon = kept.get("site") or (0.0, 0.0)
    pts = [asteroids.position(o, t, lat, lon) for t in mids]
    bx, by = platesolve.sky_to_image(sol, [p[0] for p in pts], [p[1] for p in pts])
    body = np.column_stack([bx, by]) * kx                                   # photo px, sub by sub

    L = layout(fmt)
    scale = DRAFT_SCALE if draft else res / 1080
    W, H = round(L["W"] * scale) // 2 * 2, round(L["H"] * scale) // 2 * 2
    s = W / L["W"]
    # the window: the way it went, with sky round it, in the middle
    photo_scale = sol["scale_arcsec"] / kx                                  # arcsec a photo px
    span = float(np.hypot(*(body[-1] - body[0]))) * photo_scale
    ww = max(WINDOW_MIN, WINDOW_TRACK * span) / photo_scale
    ww = min(ww, sw, sh * W / H)
    wh = ww * H / W
    mid = (body[0] + body[-1]) / 2
    cx1 = min(max(float(mid[0]), ww / 2), sw - ww / 2)
    cy1 = min(max(float(mid[1]), wh / 2), sh - wh / 2)
    w0 = min(sw, sh * W / H)
    c0 = (sw / 2, sh / 2)
    found = solar.bodies(asteroids.seen_of_image(f["version"]["path"])) if with_solar else []
    tl = _timeline(len(found), bool(found) and solar.mirrored(sol))

    def camera(t: float) -> tuple[float, float, float]:
        g = _ease((t - ZOOM_AT) / ZOOM_IN) * (1 - _ease((t - tl["out"]) / OUT))
        w = w0 * (ww / w0) ** g                                           # an even pace in scale
        k = (w0 - w) / (w0 - ww) if w0 != ww else g                       # the window's middle comes in with it
        return c0[0] + (cx1 - c0[0]) * k, c0[1] + (cy1 - c0[1]) * k, w

    times = np.arange(0, tl["end"] + 0.1, 0.1)
    canvas = fr.Canvas(src, (W, H), [camera(float(t)) for t in times])

    # the subs on the window's grid (about the subs' own pixels), then a sliding mean of them
    gw = max(64, round(ww * photo_scale / sub_scale))
    gh = round(gw * H / W)
    grid_to_photo = np.array([[ww / gw, 0, cx1 - ww / 2], [0, wh / gh, cy1 - wh / 2], [0, 0, 1]])
    p2t = _photo_to_tangent(sol, kx, (cx1 - ww / 2, cy1 - wh / 2, cx1 + ww / 2, cy1 + wh / 2), kept["maps"]["tangent"])
    cube = _cube(paths, maps, p2t @ grid_to_photo, (gw, gh), cancelled, log)
    n = len(cube)
    csum = np.concatenate([np.zeros((1, gh, gw), np.float32), np.cumsum(cube, axis=0, dtype=np.float32)])
    step = float(np.hypot(*(body[-1] - body[0]))) / (ww / gw) / max(n - 1, 1)     # grid px it moves a sub
    mean_of = int(min(max(round(MEAN_SMEAR / max(step, 1e-6)), MEAN_OF[0]), MEAN_OF[1], n // 2))

    def mean(j: int) -> np.ndarray:
        a = max(0, min(j - mean_of // 2, n - mean_of))
        m = (csum[a + mean_of] - csum[a]) / mean_of
        return cv2.GaussianBlur(m, (0, 0), SMOOTH)

    # one stretch for the whole night, from the noise of a mean in the middle of it
    mid_mean = mean(n // 2)
    sky = float(np.median(mid_mean))
    noise = float(1.4826 * np.median(np.abs(mid_mean - sky)))
    lo, hi = sky + BLACK * noise, sky + WHITE * noise

    def subs_at(x: float) -> np.ndarray:
        """The sliding mean round sub x (fractional), stretched, at the video's size: uint8 RGB."""
        x = min(max(x, 0.0), n - 1.0)
        i = min(int(x), n - 2)
        frac = x - i
        m = mean(i) * (1 - frac) + mean(i + 1) * frac
        g = np.clip((m - lo) / (hi - lo), 0, 1) ** GAMMA
        g = cv2.resize(g, (W, H), interpolation=cv2.INTER_CUBIC)
        g8 = u8(np.clip(g, 0, 1) * 255)
        return cv2.cvtColor(g8, cv2.COLOR_GRAY2RGB)

    def to_video(p, cam) -> tuple[float, float]:
        cx, cy, w = cam
        k = W / w
        return (p[0] - (cx - w / 2)) * k, (p[1] - (cy - w * H / W / 2)) * k

    def sub_x(t: float) -> float:
        return (min(max(t - tl["play"], 0.0), SUBS) / SUBS) * (n - 1)

    def body_at(x: float) -> np.ndarray:
        i = min(int(x), n - 2)
        return body[i] + (body[i + 1] - body[i]) * (x - i)

    # the words
    name, what, far = _words(o, lang)
    def fit(text: str, weight: str, ink: tuple, px: float) -> dict:
        """A line no wider than the frame between its margins: a long one (in Spanish, say) set smaller."""
        sp = text_sprite([(text, weight, ink)], round(px * s))
        room = (L["W"] - 2 * M) * s
        if sp["w"] - 2 * sp["pad"] > room:
            sp = text_sprite([(text, weight, ink)], round(px * s * room / (sp["w"] - 2 * sp["pad"])))
        return sp

    title = fit(gl("ast_caught"), "semibold", INK, HEAD_PX)
    while_sp = fit(gl("ast_while", target=i18n.the_name(ctx["name"], lang)), "medium", INK, WHILE_PX)
    name_sp = fit(name, "semibold", GOLD_INK, NAME2_PX)
    what_sp = fit(what, "medium", INK_2, COUNT_PX)
    far_sp = fit(far, "medium", INK_2, COUNT_PX)
    cap_subs = fit(gl("ast_subs"), "medium", INK_3, COUNT_PX)
    cap_path = fit(gl("ast_path"), "medium", INK_3, COUNT_PX)
    moved = _moved(o, mids, lang)
    moved_sp = fit(moved, "medium", INK_2, COUNT_PX * 0.9) if moved else None
    tag = text_sprite([(name, "semibold", GOLD_INK)], round(26 * s))
    credit = text_sprite([(gl("ast_credit"), "regular", INK_3)], round(CREDIT_PX * s))
    local = [t.astimezone() for t in mids]
    clock_cache: dict[str, dict] = {}

    v_sun = _speed(o)

    def clock(x: float) -> dict:
        """The time of night of sub x, and how far it has gone round the Sun since the first ("04:21 · 98,400 km")."""
        j = min(int(round(x)), n - 1)
        txt = local[j].strftime("%H:%M")
        far_txt = f"  ·  {_km(v_sun * (mids[j] - mids[0]).total_seconds(), lang)} km" if v_sun else ""
        if (txt, far_txt) not in clock_cache:
            clock_cache[(txt, far_txt)] = text_sprite([(txt, "semibold", INK), (far_txt, "medium", INK_2)], round(WHEN_PX * s))
        return clock_cache[(txt, far_txt)]

    y_while = (L["top"] + HEAD_PX * 1.2) * s
    y_name = y_while + WHILE_PX * 1.6 * s
    y_what = y_name + NAME2_PX * 1.3 * s
    y_far = y_what + COUNT_PX * 1.25 * s
    y_clock = y_far + COUNT_PX * 1.5 * s
    y_cap = y_clock + WHEN_PX * 1.3 * s
    from .make import safe_bottom
    y_credit = (L["H"] - safe_bottom(fmt)) * s - CREDIT_PX * 1.6 * s
    scene = None

    log(f"Asteroid · {name} on {kept['night']} · {n} subs, a mean of {mean_of} · window {ww * photo_scale / 60:.1f}' · "
        f"{tl['end']:.1f} s at {fps} fps · {W}×{H}"
        f"{f' · then the Solar System, {len(found)} asteroid' + ('s' if len(found) > 1 else '') if found else ''}"
        f" · ready in {time.time() - t0:.1f} s")

    def marks(frame: np.ndarray, cam, upto: float, k_ring: float, k_trail: float, k_tag: float) -> None:
        """The way it went up to sub `upto` (a line, faded by k_trail) and a ring where it is then (k_ring)."""
        if k_trail > 0.01:
            m = int(upto)
            pts_v = [to_video(body[j], cam) for j in range(0, m + 1, max(1, n // 120))] + [to_video(body_at(upto), cam)]
            for a, b in zip(pts_v, pts_v[1:]):
                draw_line(frame, a, b, GOLD, TRAIL_W * s, 0.75 * k_trail)
        if k_ring > 0.01:
            x, y = to_video(body_at(upto), cam)
            over = np.zeros_like(frame)
            S16 = 16
            cv2.circle(over, (int(x * S16), int(y * S16)), round(RING_R * s * S16), tuple(int(c * k_ring) for c in GOLD),
                       max(1, round(RING_W * s)), cv2.LINE_AA, 4)
            frame[:] = cv2.add(frame, over)
            lay(frame, tag, x + RING_R * 1.1 * s - tag["pad"], y - RING_R * 1.1 * s - tag["h"] + tag["pad"], k_tag)

    def draw(t: float) -> np.ndarray:
        cam = camera(t)
        frame = np.ascontiguousarray(canvas.view(cam))
        x = sub_x(t)
        k_subs = _ease((t - tl["subs"]) / SUBS_IN) * (1 - _ease((t - tl["back"]) / BACK_IN))
        if k_subs > 0.003:
            frame = cv2.addWeighted(frame, 1 - k_subs, subs_at(x), k_subs, 0)
        # the ring while the subs play, the whole way once the photo is back
        k_out = 1 - _ease((t - tl["out"]) / (OUT * 0.6))
        if t >= tl["subs"]:
            playing = t < tl["back"] + BACK_IN * 0.5
            k_line = 1 - (1 - LINE_REST) * _ease((t - tl["path"] - 0.8) / 1.0)     # then fading back over the streak
            marks(frame, cam, x if playing else n - 1, k_subs if playing else 0.0,
                  (k_subs if playing else k_line) * k_out, k_subs if playing else 0.0)
            if not playing:                                               # where it was at the first sub and the last
                for p, r in ((body[0], 4.0), (body[-1], RING_R * 0.55)):
                    px, py = to_video(p, cam)
                    over = np.zeros_like(frame)
                    cv2.circle(over, (int(px * 16), int(py * 16)), round(r * s * 16), tuple(int(c * k_out) for c in GOLD),
                               -1 if r < 5 else max(1, round(RING_W * s)), cv2.LINE_AA, 4)
                    frame = cv2.add(frame, over)
        # the words (with the Solar System part, gone before it for good)
        k_end = 1 - _ease((t - tl["solar"] + WORDS_OFF) / WORDS_OFF) if found else 1 - _ease((t - tl["out"]) / OUT)
        k_title = _ease((t - TITLE_AT) / TITLE_IN) * k_end
        lay(frame, title, M * s - title["pad"], L["top"] * s - title["pad"], k_title)
        lay(frame, while_sp, M * s - while_sp["pad"], y_while - while_sp["pad"], k_title)
        k_info = _ease((t - INFO_AT) / INFO_IN) * k_end
        lay(frame, name_sp, M * s - name_sp["pad"], y_name - name_sp["pad"], k_info)
        lay(frame, what_sp, M * s - what_sp["pad"], y_what - what_sp["pad"], k_info)
        lay(frame, far_sp, M * s - far_sp["pad"], y_far - far_sp["pad"], k_info)
        if t >= tl["subs"]:
            ck = clock(x)
            lay(frame, ck, M * s - ck["pad"], y_clock - ck["pad"], k_subs if t < tl["back"] + BACK_IN else 0)
            lay(frame, cap_subs, M * s - cap_subs["pad"], y_cap - cap_subs["pad"], k_subs)
            k_path = _ease((t - tl["back"] - BACK_IN * 0.5) / 0.6) * k_end
            lay(frame, cap_path, M * s - cap_path["pad"], y_clock - cap_path["pad"], k_path)
            if moved_sp:
                lay(frame, moved_sp, M * s - moved_sp["pad"], y_cap - moved_sp["pad"], k_path)
        lay(frame, credit, M * s - credit["pad"], y_credit - credit["pad"], k_info * (k_end if found else 1))
        return frame

    # the Solar System part starts on the path as it is then: that view as a card in space, the ring where it ended
    if found:
        cam = camera(tl["solar"])

        def sky(x: float, y: float) -> tuple[float, float]:
            """The path view's px -> RA, Dec (degrees), through the photo and its plate solve."""
            cx, cy, w = cam
            k = W / w
            ra, dec = platesolve.image_to_sky(sol, (x / k + cx - w / 2) / kx, (y / k + cy - w * H / W / 2) / kx)
            return float(np.ravel(ra)[0]), float(np.ravel(dec)[0])

        pointing = platesolve.image_to_sky(sol, sol["width"] / 2, sol["height"] / 2)
        card = {"image": draw(tl["solar"] - 1e-3), "sky": sky, "ring": to_video(body[-1], cam),
                "first": to_video(body[0], cam), "jd": (asteroids.julian(mids[0]), asteroids.julian(mids[-1])),
                "dg": asteroids.geocentric(o, mids[-1])[2]}
        scene = solar.Scene(found, (float(np.ravel(pointing[0])[0]), float(np.ravel(pointing[1])[0])), ctx["name"],
                            getattr(ctx.get("obj"), "distance_ly", None), (W, H), s, L["top"] * s,
                            (L["H"] - safe_bottom(fmt)) * s, lang, card,
                            dive=next((k for k, b in enumerate(found) if b["name"] == name), 0))

    def make(i: int) -> np.ndarray:
        t = i / fps * speed
        if scene is not None and tl["solar"] <= t < tl["return"]:
            return scene.frame(t - tl["solar"])
        return draw(t)

    stem = f["stem"]
    out = post.POST_DIR / stem / video_name(stem, fmt, lang, draft, res, "asteroid",
                                                option_tags(fps, speed, solar=with_solar))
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
        Image.fromarray(make_w(min(total - 1, int((tl["play"] + SUBS * 0.6) / speed * fps)))).save(cover)
    log(f"{out.name}: {total} frames in {time.time() - t1:.1f} s")
    return {"video": out, "cover": cover, "seconds": tl["end"] / speed, "frames": total}

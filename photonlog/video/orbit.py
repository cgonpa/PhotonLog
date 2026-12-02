"""The 3-D orbit: Plate solving's *Look in 3D* (library/stars3d.py, web/static/stars3d.js) as a video, the camera
turning round the photo's stars on its own.

It opens on the finished photo. The camera backs away and starts to turn: the photo's sky fades off it (its nebula or
galaxy stays, flat, a light grid and its edge saying where the photo is; the faint stars with no Gaia distance, which
the cut leaves in the photo, cross to the starless copy with the sky, so the galaxy is left alone), and the stars, cut
out of the photo as for
the 3-D fly-in (video/fly.py), stand out in front of it, each at its own distance from Gaia, a light-year ruler along
the bottom of the cone from the Earth. Half a turn round them; then

- with a galaxy (millions of light-years beyond every star of ours, so the stars' depths were squeezed on a log scale
  to fit in front of it): everything goes to scale. The stars collapse into a dot at the Earth, the camera pulls far
  back, and the other galaxies of the frame (those Plate solving knows a distance for) slide out to theirs, each
  named, the ruler counting millions of light-years; on the way its numbers travel with the stars (the small ones into
  the Earth, the millions out of the target). It holds there, still turning; then everything comes back;
- otherwise the camera simply turns on round the stars.

It ends where it began, on the finished photo, the words gone: a Reel loops. The photo is crossfaded in for the first
and last moments, so those frames are the photo exactly.

The same orbit can follow the 3-D fly-in (make.render_video, `orbit`): it starts where the fly-in stops, close on the
target, the camera turning as it backs out through the stars, and it ends on the fly-in's first frame, so that video
loops too.

The geometry is the page's: the camera at the Earth looking down −z, the photo 1 unit wide at depth 1 (the target), a
star at depth u where its pixel is (photo px x → (x − w/2) / w · u). A star's sprite grows slower than true as the
camera comes close (fly.SIZE_POWER) and keeps the size it has in the photo when the camera is farther than the Earth;
a galaxy is always drawn at its true size, so at the photo's depth it fills its own hole in the photo exactly.
"""

from __future__ import annotations

import math
import os
import time
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

from ..cards import i18n, post, render as cards_render
from . import fly, gpu
from . import frames as fr
from . import tour as tr
from .encode import Encoder, VideoError, find_ffmpeg
from .hrclean import COUNT_PX, CREDIT_PX, INK, INK_2, INK_3, M, NAME_PX, lay, layout, text_sprite
from .watermark import stamped, watermark

GRID_RGB = (140, 153, 166)    # the light grid on the photo once turned, and its edge (as the page's)
GRID_A, EDGE_A = 0.14, 0.45
CELLS = 6                     # square cells, six across
RULER_RGB = (184, 192, 198)
RULER_A = 0.55
LABEL_PX, LABEL_BIG_PX = 22, 24   # the ruler's words, the Earth's and the target's (1080 px wide units)
COLLAPSE_SCALE = 0.3          # to scale, the stars piled up at the Earth: smaller and fainter, a knot of light
COLLAPSE_GAIN = 0.08
CROWD_FROM = 4000              # stars: past this many, the far ones shrink and dim (see _stars)
GAL_LABELS = 6                # galaxies named, to scale
GALAXY_BOOST = 2.5            # to scale, the far galaxies drawn this much bigger than true (else a few px each)
HOLD = 0.3                    # s on the photo before the camera moves (stand-alone)
OPEN = 4.5                    # s from the photo into the 3-D view: slow, the parallax first (see _timeline)
PACE = 0.75                   # the orbit after its opening runs at this share of the time its beats were laid out for
END_REST = 1.5                # s on the photo at the end
XFADE = 0.6                   # s: the photo (or the fly-in's frame) crossfaded in at each end
BLEND = 3.0                   # s: after the fly-in, from its camera onto the orbit's path


def has_scale_part(distance_ly: float | None) -> bool:
    """Whether the orbit takes everything to scale halfway: a galaxy, far beyond the stars (their depths squeezed)."""
    return bool(distance_ly) and distance_ly > fly.LINEAR_MAX_LY


def _timeline(scale: bool, after: bool) -> dict:
    """Keyframes [(s, value)] of the camera (yaw, pitch, its distance R and the point it turns round, as × their
    resting values: logs) and of the scene (turn: the photo's sky off, 0 … 1; uS: the photo's scale 0 … to scale 1),
    and the words' fades. With `after` there's no still opening: it starts where the fly-in stops."""
    a = 0.0 if after else HOLD
    # the opening, slow: first the camera drifts sideways, hardly backing off, the photo's sky still on, so the photo
    # comes apart (the near stars sliding over the far ones and the galaxy or nebula); only then does it pull back
    # and the sky fade, onto the orbit at o
    o = a + OPEN
    q = OPEN / 5.5                               # the opening's own beats, laid out for 5.5 s

    def p(x: float) -> float:                    # a beat of the orbit itself, laid out at its first pace
        return o + x * PACE
    opening = {"yaw": [(a, 0), (a + 2.5 * q, 0.22), (o, 0.7)], "R": [(a, "front"), (a + 2.5 * q, "front_out"), (o, "orbit")],
               "turn": [(a, 0), (a + 1.0 * q, 0), (a + 4.0 * q, 1)], "rulerA": [(a + 3.5 * q, 0), (o - 0.5 * q, 1)]}
    if scale:
        # to scale, the far view holds 6 s (8 × PACE), still turning (slowly, through the side view where the galaxies spread
        # out most); the way back is unhurried: the camera comes in first, then the stars come out of the dot
        k = {"yaw": [*opening["yaw"], (p(6.5), math.pi), (p(11), math.pi + 0.8), (p(19), math.pi + 2.3),
                     (p(23.5), 2 * math.pi - 0.45), (p(27.5), 2 * math.pi)],
             "pitch": [(a, 0), (p(1), 0.28), (p(6.5), 0.2), (p(11), 0.38), (p(19), 0.32), (p(23.5), 0.15),
                       (p(27.5), 0)],
             "R": [*opening["R"], (p(6.5), "orbit"), (p(11), "far"), (p(19), "far_in"), (p(23), "orbit"),
                   (p(27.5), "front")],
             "pivot": [(a, 0), (p(6.5), 0), (p(11), 1), (p(19), 1), (p(23), 0)],
             "uS": [(p(7.2), 0), (p(10.4), 1), (p(22), 1), (p(25.5), 0)],    # back once the camera is near again
             "turn": [*opening["turn"], (p(25.8), 1), (p(27.3), 0)],
             "rulerA": [*opening["rulerA"], (p(6.6), 1), (p(7.3), 0)],
             # while everything goes to scale (and back), the ruler whose marks travel with the stars (see _travel)
             "rulerT": [(p(6.6), 0), (p(7.3), 1), (p(10.0), 1), (p(10.8), 0),
                        (p(21.2), 0), (p(21.9), 1), (p(25.3), 1), (p(26.0), 0)],
             "rulerB": [(p(10.0), 0), (p(10.8), 1), (p(21.2), 1), (p(21.9), 0)],
             "subA": [(p(6.8), 1), (p(7.6), 0)],
             "subB": [(p(8.2), 0), (p(9.0), 1), (p(18.8), 1), (p(19.6), 0)],
             # with other galaxies: the dot's line while the stars collapse, then theirs, out among them
             "subB_short": [(p(8.2), 0), (p(9.0), 1), (p(12.0), 1), (p(12.6), 0)],
             "subC": [(p(12.8), 0), (p(13.6), 1), (p(18.8), 1), (p(19.6), 0)]}
        still = p(27.5)
    else:
        k = {"yaw": [*opening["yaw"], (p(11.5), 2 * math.pi - 0.4), (p(14), 2 * math.pi)],
             "pitch": [(a, 0), (p(2), 0.3), (p(7), 0.12), (p(11.5), 0.22), (p(14), 0)],
             "R": [*opening["R"], (p(11.5), "orbit"), (p(14), "front")],
             "pivot": [(a, 0)], "uS": [(a, 0)],
             "turn": [*opening["turn"], (p(12.3), 1), (p(13.8), 0)],
             "rulerA": [*opening["rulerA"], (p(12.0), 1), (p(12.8), 0)],
             "rulerB": [(a, 0)], "rulerT": [(a, 0)], "subA": [(a, 1)], "subB": [(a, 0)], "subB_short": [(a, 0)], "subC": [(a, 0)]}
        still = p(14)
    words_in = (0.5, 1.3) if after else (0.3, 1.1)
    k["words"] = [(words_in[0], 0), (words_in[1], 1), (still - 2.0, 1), (still - 1.0, 0)]
    return {"keys": k, "start": a, "orbit": o, "still": still, "end": still + END_REST}


def seconds(scale: bool = True, after: bool = False) -> float:
    return _timeline(scale, after)["end"]


class _Curve:
    """A smooth path through keyframes [(s, value)]: a monotone cubic (Fritsch–Carlson), flat at both ends and at
    every turn back, so nothing jolts or overshoots; held before the first and after the last."""

    def __init__(self, pts: list[tuple[float, float]]):
        self.t = np.array([p[0] for p in pts], float)
        self.v = np.array([p[1] for p in pts], float)
        n = len(pts)
        self.d = np.zeros(n)
        if n > 2:
            h = np.diff(self.t)
            delta = np.diff(self.v) / h
            for i in range(1, n - 1):
                if delta[i - 1] * delta[i] > 0:
                    w1, w2 = 2 * h[i] + h[i - 1], h[i] + 2 * h[i - 1]
                    self.d[i] = (w1 + w2) / (w1 / delta[i - 1] + w2 / delta[i])

    def __call__(self, x: float) -> float:
        t, v, d = self.t, self.v, self.d
        if x <= t[0]:
            return float(v[0])
        if x >= t[-1]:
            return float(v[-1])
        i = int(np.searchsorted(t, x, side="right")) - 1
        h = t[i + 1] - t[i]
        s = (x - t[i]) / h
        s2, s3 = s * s, s * s * s
        return float((2 * s3 - 3 * s2 + 1) * v[i] + (s3 - 2 * s2 + s) * h * d[i] + (-2 * s3 + 3 * s2) * v[i + 1]
                     + (s3 - s2) * h * d[i + 1])


class _Cam:
    """A pinhole camera at P looking at T (the world's y up), F px focal length, its middle at (cx, cy) on the frame."""

    def __init__(self, P: np.ndarray, T: np.ndarray, F: float, size: tuple[int, int], off=(0.0, 0.0)):
        f = T - P
        f = f / np.linalg.norm(f)
        r = np.cross(f, (0.0, 1.0, 0.0))
        r = r / np.linalg.norm(r) if np.linalg.norm(r) > 1e-9 else np.array([1.0, 0.0, 0.0])
        self.R = np.stack([r, np.cross(r, f), f])
        self.P, self.F = P, F
        self.cx, self.cy = size[0] / 2 + off[0], size[1] / 2 + off[1]

    def view(self, Q: np.ndarray) -> np.ndarray:
        """Points (…×3) in the camera's frame: right, up, depth (forward)."""
        return (Q - self.P) @ self.R.T

    def screen(self, c: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        z = np.where(np.abs(c[..., 2]) > 1e-12, c[..., 2], 1e-12)
        return self.cx + self.F * c[..., 0] / z, self.cy - self.F * c[..., 1] / z

    def point(self, Q) -> tuple[float, float, float] | None:
        """One point on the frame (x, y, depth), None behind the camera."""
        c = self.view(np.asarray(Q, float))
        if c[2] <= 1e-6:
            return None
        x, y = self.screen(c)
        return float(x), float(y), float(c[2])


def _smooth(e0: float, e1: float, x: np.ndarray) -> np.ndarray:
    k = np.clip((x - e0) / (e1 - e0), 0, 1)
    return k * k * (3 - 2 * k)


def _levels(p: np.ndarray) -> list[np.ndarray]:
    """A sprite at 1, ½, ¼, ⅛ (as fly._cut makes them)."""
    out = [np.ascontiguousarray(p, np.float32)]
    for _ in range(fly.LEVELS - 1):
        q = out[-1]
        if min(q.shape[:2]) < 2:
            break
        out.append(cv2.resize(q, (max(1, q.shape[1] // 2), max(1, q.shape[0] // 2)), interpolation=cv2.INTER_AREA))
    return out


def _clip_seg(a, b, W: int, H: int):
    """A segment on the frame cut to a box a frame round it (Liang–Barsky), so cv2 never meets a huge number."""
    x0, y0, x1, y1 = -W, -H, 2 * W, 2 * H
    dx, dy = b[0] - a[0], b[1] - a[1]
    lo, hi = 0.0, 1.0
    for p, q in ((-dx, a[0] - x0), (dx, x1 - a[0]), (-dy, a[1] - y0), (dy, y1 - a[1])):
        if abs(p) < 1e-12:
            if q < 0:
                return None
            continue
        r = q / p
        if p < 0:
            lo = max(lo, r)
        else:
            hi = min(hi, r)
        if lo > hi:
            return None
    return (a[0] + dx * lo, a[1] + dy * lo), (a[0] + dx * hi, a[1] + dy * hi)


class Orbit:
    def __init__(self, sprites: list, x: np.ndarray, y: np.ndarray, ly: np.ndarray, background, distance_ly: float | None,
                 galaxies: list[list], name: str, size: tuple[int, int], lang: str, F: float | None = None,
                 after: dict | None = None, starless=None, log=print):
        """sprites, x, y, ly, background: the stars cut out of the photo (fly._CUTS); galaxies: the frame's other
        galaxies with a distance, [[name, ly, x, y, r]] in photo px (stars3d._galaxies); size: the video's. F: the
        focal length in video px (None: the photo cut to fill the video). after: following the fly-in, its last
        camera {"P", "off"} and its first frame's middle "end_off" (see follow). starless: the photo's starless copy
        on its pixel grid: the background still holds the stars that have no Gaia distance (fainter ones), and as the
        photo's sky comes off the panel crosses to the starless copy, so the galaxy or nebula is left alone."""
        W, H = size
        bg = np.asarray(background, np.float32)
        Hp, Wp = bg.shape[:2]
        bare = np.asarray(starless.convert("RGB"), np.float32) if starless is not None else None
        if bare is not None and bare.shape != bg.shape:
            bare = None
        self.size, self.lang, self.name, self.log = size, i18n.norm_lang(lang), name, log
        self.Wp, self.Hp = Wp, Hp
        self.F = F or W * Wp / min(Wp, Hp * W / H)          # from the front: the photo cut to fill the video
        self.F_orbit = W * Wp / max(Wp, Hp * W / H)         # turning: the lens widens to the whole photo (a landscape
                                                            # photo in a Reel would be a sliver from the front)
        self.D = distance_ly
        self.scale = has_scale_part(distance_ly)
        tl = _timeline(self.scale, after is not None)
        self.tl = tl
        self.curves = {k: _Curve(v) for k, v in tl["keys"].items() if k != "R"}

        # the stars: where they point (their place at depth 1), their depths on the photo's scale and to scale
        self.n = len(x)
        self.dir = np.column_stack([(x - Wp / 2) / Wp, -(y - Hp / 2) / Wp])
        self.ly = np.asarray(ly, np.float64)
        self.u_photo, compressed = fly.depths(self.ly, distance_ly)
        self.u_true = np.maximum(self.ly, 1.0) / distance_ly if self.scale else self.u_photo
        self.sky = np.median(bg.reshape(-1, 3), axis=0)
        self.crowd = min(max(math.log10(max(self.n, 1) / CROWD_FROM), 0.0), 1.0)    # 0 … 1: how crowded the field

        # the other galaxies: a soft disc of the photo each, cut out of the photo behind and drawn on its own (with its
        # sky and without, for as the sky comes off), at depth 1 or, to scale, at its own distance
        self.gals = [g for g in galaxies if self.scale and g[1] > 0][:16]
        holes = np.ones((Hp, Wp), np.float32)
        gsprites = [], []
        for _, _, gx, gy, r in self.gals:
            R = r * 1.25
            x0, y0 = max(0, int(gx - R - 2)), max(0, int(gy - R - 2))
            x1, y1 = min(Wp, int(math.ceil(gx + R + 2))), min(Hp, int(math.ceil(gy + R + 2)))
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
            dist = np.hypot(xx - gx, yy - gy)
            keep = _smooth(r, R, dist)
            holes[y0:y1, x0:x1] *= keep
            a = (1 - keep)[..., None]
            patch = bg[y0:y1, x0:x1]
            gsprites[0].append((_levels(patch * a), gx - x0, gy - y0))
            solo = patch if bare is None else bare[y0:y1, x0:x1]       # its sky-off disc has no stars of ours on it
            gsprites[1].append((_levels(np.maximum(solo - self.sky, 0) * a), gx - x0, gy - y0))
        self.gdir = np.array([[(g[2] - Wp / 2) / Wp, -(g[3] - Hp / 2) / Wp] for g in self.gals]).reshape(-1, 2)
        self.gu = np.array([g[1] / distance_ly for g in self.gals]) if self.gals else np.zeros(0)
        self.sprites = list(sprites) + gsprites[0] + gsprites[1]

        # the photo less its stars (and less the galaxies drawn on their own), at 1, ½, ¼ … for a far view
        def pyramid(img: np.ndarray) -> list[np.ndarray]:
            tex = [np.clip(img * holes[..., None] + 0.5, 0, 255).astype(np.uint8)]
            while max(tex[-1].shape[:2]) > 256:
                t = tex[-1]
                tex.append(cv2.resize(t, (max(1, t.shape[1] // 2), max(1, t.shape[0] // 2)), interpolation=cv2.INTER_AREA))
            return tex

        self.tex = pyramid(bg)
        self.tex_bare = pyramid(bare) if bare is not None else None     # crossed to as the sky comes off (turn)
        hh = Hp / Wp / 2
        self.corners = np.array([[-0.5, hh, -1], [0.5, hh, -1], [0.5, -hh, -1], [-0.5, -hh, -1]], float)
        segs = [((-0.5 + i / CELLS, -hh, -1), (-0.5 + i / CELLS, hh, -1)) for i in range(1, CELLS)]
        j = 1
        while j / CELLS < 2 * hh - 1e-6:
            segs.append(((-0.5, -hh + j / CELLS, -1), (0.5, -hh + j / CELLS, -1)))
            j += 1
        self.grid = np.array(segs, float)
        self.edge = np.array([(self.corners[i], self.corners[(i + 1) % 4]) for i in range(4)], float)

        # the camera's resting places: how far it turns round the stars (all of them and the photo in view from the
        # side), and, to scale, round the middle of everything out to the farthest galaxy, far back
        tanw, tanh = W / 2 / self.F_orbit, H / 2 / self.F_orbit
        reach = max(1.0, float(np.percentile(self.u_photo, 95))) if self.n else 1.0
        self.pivot0 = 0.6 if compressed else 0.55
        ext = max(self.pivot0, reach - self.pivot0)
        R0 = 1.15 * max(ext / tanw, hh * reach / tanh, self.pivot0 * 1.6)
        far = max([1.0, *self.gu])
        self.pivot1 = max(self.pivot0, far / 2)
        R1 = max(1.3 * max(far / 2 / tanw, hh * far / tanh), 1.8 * R0)
        named = {"front": self.pivot0, "front_out": 1.15 * self.pivot0, "orbit": R0, "far": R1, "far_in": 0.82 * R1}
        self.curves["logR"] = _Curve([(t, math.log(named[v])) for t, v in tl["keys"]["R"]])
        self.curves["zoom"] = _Curve([(t, 0.0 if v in ("front", "front_out") else 1.0) for t, v in tl["keys"]["R"]])
        self.curves["logP"] = _Curve([(t, math.log(self.pivot0) + v * (math.log(self.pivot1) - math.log(self.pivot0)))
                                      for t, v in tl["keys"]["pivot"]])

        # after the fly-in: from its camera onto the path, and at the end onto its first frame's middle
        self.after = after
        if after:
            self.blend = _Curve([(0.0, 0.0), (BLEND, 1.0)])
            self.end_blend = _Curve([(tl["still"] - 3.0, 0.0), (tl["still"], 1.0)])

        # the ruler along the bottom edge of the cone: on the photo's scale (the stars' own marks) and to scale
        from ..library import stars3d
        self.low = -hh
        self.marks_a = stars3d._ruler(self.ly, self.u_photo, compressed, distance_ly) if self.n else []
        self.marks_b = []
        if self.scale:
            raw = far * distance_ly / 5
            p = 10 ** math.floor(math.log10(raw))
            step = min((m * p for m in (1, 2, 5, 10)), key=lambda v: abs(v - raw))
            t = step
            while t <= far * distance_ly * 1.001:
                self.marks_b.append([t, t / distance_ly])
                t += step
        self.marks_t = self._travel_marks(far) if self.scale and self.n else []
        self.s = W / 1080
        self._sprites: dict = {}
        self.labels_a = self._labels(False)
        self.labels_b = self._labels(True) if self.scale else []
        if self.marks_t:
            es = self.lang == "es"
            self.labels_t = [self._text("Tierra" if es else "Earth", LABEL_BIG_PX, "semibold", INK),
                             self._text(f"{self.name} · {self.ly_words(distance_ly)}", LABEL_BIG_PX, "semibold", INK),
                             *(self._text(self.ly_words(ly), LABEL_PX) for ly, _, _ in self.marks_t)]
        self.splat = gpu.Splatter.make(self.sprites, fly.LEVELS, log) if self.sprites else None
        log(f"3D orbit: {self.n:,} stars, {len(self.gals)} other galaxies · depths {'compressed' if compressed else 'to scale'}"
            + (" · then to scale" if self.scale else "") + f" · {tl['end']:.1f} s")

    # --- the words ---------------------------------------------------------------------------------------------------

    def _text(self, text: str, px: float, weight: str = "medium", ink=INK_2) -> dict:
        key = (text, px, weight)
        if key not in self._sprites:
            self._sprites[key] = text_sprite([(text, weight, ink)], round(px * self.s))
        return self._sprites[key]

    def ly_words(self, ly: float) -> str:
        es = self.lang == "es"
        if ly >= 1e6:
            n = ly / 1e6
            t = f"{n:.0f}" if n >= 10 or n == round(n) else f"{n:.1f}"
            if es:
                return f"{t.replace('.', ',')} {'millón' if t == '1' else 'millones'} de a. l."
            return f"{t} million ly"
        t = f"{round(ly):,}"
        return f"{t.replace(',', '.')} a. l." if es else f"{t} ly"

    def _travel_marks(self, far: float) -> list[tuple[float, float, float]]:
        """The travelling ruler's marks, [(light-years, depth on the photo's scale, depth to scale)]: each power of ten
        from the nearest stars out to the farthest galaxy. On the photo's scale a mark sits where fly.depths puts a star
        that far (its log scale, carried on past the stars to the target at 1); one beyond the target sits on it, as the
        galaxies do. Moved between the two as the stars are, a mark stays with the stars at its distance."""
        D = self.D
        lo_raw, hi = float(np.percentile(self.ly, 1)), float(np.percentile(self.ly, 99))
        lo = max(lo_raw, 1.0)
        span = math.log(max(hi / lo, 1.0001))
        # the star ruler's own marks first (it hands over to this one: the same words in the same places), then each
        # power of ten past them
        out = [(t, u, t / D) for t, u in self.marks_a if u > 0]
        last = max((t for t, _, _ in out), default=0.0)
        for k in range(int(math.floor(math.log10(lo))), int(math.floor(math.log10(far * D * 1.001))) + 1):
            t = 10.0 ** k
            if t <= last:
                continue
            if t <= hi:
                u0 = fly.LOG_NEAR + (fly.LOG_FAR - fly.LOG_NEAR) * math.log(max(t, 1.0) / lo) / span
            elif t < D and D > hi:
                u0 = fly.LOG_FAR + (1 - fly.LOG_FAR) * math.log(t / hi) / math.log(D / hi)
            else:
                u0 = 1.0
            if u0 >= 0.01:
                out.append((t, u0, t / D))
        return out

    def _travel(self, uS: float) -> tuple[list, float]:
        """The travelling marks where they are now, [(light-years, depth)], and how far the ruler reaches: the target or
        the farthest galaxy, whichever is farther now."""
        marks = [(ly, math.exp(math.log(u0) * (1 - uS) + math.log(u1) * uS)) for ly, u0, u1 in self.marks_t]
        reach = max(1.0, float(np.max(self.gu)) ** uS if len(self.gu) else 1.0, *(u for _, u in marks))
        return marks, reach

    def _travel_lines(self, marks: list, reach: float, uS: float) -> np.ndarray:
        segs = [((0, 0, 0), (0, self.low * reach, -reach))]
        for _, u in marks:
            segs.append(((0, self.low * u, -u), (0, self.low * u - 0.008 - 0.006 * u - 0.008 * reach * uS, -u)))
        return np.array(segs, float)

    def _lay_labels(self, out: np.ndarray, cam: _Cam, labels: list[dict], k: float) -> None:
        """The words, faded by k: as the view turns (or the marks travel), a word coming onto one before it in the list
        (the Earth, the target, the galaxies, then the marks) fades out while they overlap, and back as they part: no
        words printed over words."""
        shown: list[tuple] = []
        prev = None
        for lab in labels:
            b = self._box(cam, lab)
            if b is None:
                continue
            if lab.get("ghost") and prev is not None:   # starting where the one before it starts: the words they
                b = (prev[0], b[1], prev[0] + b[2] - b[0], b[3])   # share stay put, only the rest fades
            prev = b
            area = (b[2] - b[0]) * (b[3] - b[1])
            vis = 1.0
            for c in shown:
                ov = max(0.0, min(b[2], c[2]) - max(b[0], c[0])) * max(0.0, min(b[3], c[3]) - max(b[1], c[1]))
                vis *= 1 - min(ov / (0.15 * area), 1.0)
            if lab.get("ghost"):                 # a second wording of the one before it, crossfaded: never in the way
                vis = 1.0
            elif vis > 0.5:
                shown.append(b)
            sp = lab["sp"]
            lay(out, sp, b[0] + 6 * self.s - sp["pad"], b[1] + 3 * self.s - sp["pad"], k * vis * lab.get("k", 1.0))

    def _labels(self, to_scale: bool) -> list[dict]:
        """The ruler's words for one scale, [{sp, at (3-D), above}], the ones that would run into each other from the
        side left out: the Earth (to scale: our Milky Way, the stars piled up there), the target, the galaxies, then the
        round distances."""
        es = self.lang == "es"
        D = self.D
        target = self.name + (f" · {self.ly_words(D)}" if D else "")
        if not to_scale and self.scale:
            target += " (muy lejos: no a escala)" if es else " (far beyond: not to scale)"
        out = [{"sp": self._text(("Vía Láctea" if es else "Milky Way") if to_scale else ("Tierra" if es else "Earth"),
                                 LABEL_BIG_PX, "semibold", INK), "at": (0, 0, 0), "above": False},
               {"sp": self._text(target, LABEL_BIG_PX, "semibold", INK), "at": (0, self.low, -1), "above": False}]
        if to_scale:                             # the biggest few: more would crowd the view
            for (name, ly, *_), (dx, dy), u in sorted(zip(self.gals, self.gdir, self.gu), key=lambda g: -g[0][4])[:GAL_LABELS]:
                out.append({"sp": self._text(f"{name} · {self.ly_words(ly)}", LABEL_PX), "at": (dx * u, dy * u, -u),
                            "above": True})
        for ly, u in (self.marks_b if to_scale else self.marks_a):
            if abs(u - 1) > 0.04:
                out.append({"sp": self._text(self.ly_words(ly), LABEL_PX), "at": (0, self.low * u, -u), "above": False})
        # which of them fit, as seen from where the camera holds longest on this scale
        t_ref = (self.tl["orbit"] + 15.0) if to_scale else (self.tl["orbit"] + 3.0)
        cam = self.camera(t_ref)
        kept, boxes = [], []
        for lab in out:
            b = self._box(cam, lab)
            if b is None or any(b[0] < c[2] and c[0] < b[2] and b[1] < c[3] and c[1] < b[3] for c in boxes):
                continue
            boxes.append(b)
            kept.append(lab)
        return kept

    def _box(self, cam: _Cam, lab: dict):
        p = cam.point(lab["at"])
        if p is None:
            return None
        sp, s = lab["sp"], self.s
        w, h = sp["w"] - 2 * sp["pad"], sp["h"] - 2 * sp["pad"]
        x = min(max(p[0] - w / 2, 12 * s), self.size[0] - w - 12 * s)
        y = p[1] - h - 12 * s if lab["above"] else p[1] + 10 * s
        return x - 6 * s, y - 3 * s, x + w + 6 * s, y + h + 3 * s

    # --- the camera ---------------------------------------------------------------------------------------------------

    def camera(self, t: float) -> _Cam:
        c = self.curves
        yaw, pitch = c["yaw"](t), c["pitch"](t)
        R, pv = math.exp(c["logR"](t)), math.exp(c["logP"](t))
        cp = math.cos(pitch)
        P = np.array([R * cp * math.sin(yaw), R * math.sin(pitch), -pv + R * cp * math.cos(yaw)])
        T = np.array([0.0, 0.0, -pv])
        off = np.zeros(2)
        if self.after:
            e = self.blend(t)
            Ps = np.asarray(self.after["P"], float)
            P = Ps + (P - Ps) * e
            T = (Ps + np.array([0.0, 0.0, -1.0])) * (1 - e) + T * e
            off = np.asarray(self.after["off"], float) * (1 - e) + np.asarray(self.after["end_off"], float) * self.end_blend(t)
        F = math.exp(math.log(self.F) + (math.log(self.F_orbit) - math.log(self.F)) * c["zoom"](t))
        return _Cam(P, T, F, self.size, off)

    # --- a frame ------------------------------------------------------------------------------------------------------

    def frame(self, t: float) -> np.ndarray:
        """The scene at time t (no words at the top: see words)."""
        W, H = self.size
        cam = self.camera(t)
        c = self.curves
        turn, uS = c["turn"](t), c["uS"](t)
        out = self._plane(cam, turn)
        if turn > 0.003:
            self._lines(out, cam, [(self.grid, GRID_A * turn), (self.edge, EDGE_A * turn)], GRID_RGB)
        ra, rb = c["rulerA"](t), c["rulerB"](t)
        ka = ra * self._seen(cam, self.marks_a) if self.marks_a else 0.0
        kb = rb * self._seen(cam, self.marks_b) if self.marks_b else 0.0
        if ka > 0.003:
            self._lines(out, cam, [(self._ruler(self.marks_a, False), RULER_A * ka)], RULER_RGB)
        if kb > 0.003:
            self._lines(out, cam, [(self._ruler(self.marks_b, True), RULER_A * kb)], RULER_RGB)
        kt, labels_t = 0.0, []
        if self.marks_t and c["rulerT"](t) > 0.003:
            # the travelling ruler: its numbers ride with the stars, the small ones sliding into the Earth, the
            # millions coming out of the target with the galaxies (the big ones first in the list: the small ones,
            # piling up at the Earth, make way)
            marks, reach = self._travel(uS)
            kt = c["rulerT"](t) * self._seen(cam, marks + [(0, reach)])
            if kt > 0.003:
                self._lines(out, cam, [(self._travel_lines(marks, reach, uS), RULER_A * kt)], RULER_RGB)
                # the target's words: the star ruler's ("far beyond: not to scale") going over to the plain ones
                w = float(_smooth(0.0, 0.35, np.array(uS)))
                tgt = next((lab["sp"] for lab in self.labels_a if lab["at"] == (0, self.low, -1)), None)
                labels_t = [{"sp": self.labels_t[0], "at": (0, 0, 0), "above": False},
                            {"sp": self.labels_t[1], "at": (0, self.low, -1), "above": False}]
                if tgt and w < 0.997:
                    labels_t[1]["k"] = w
                    labels_t.append({"sp": tgt, "at": (0, self.low, -1), "above": False, "k": 1 - w, "ghost": True})
                labels_t += [{"sp": sp, "at": (0, self.low * u, -u), "above": False}
                             for sp, (_, u) in zip(self.labels_t[:1:-1], marks[::-1])]
        out = self._stars(out, cam, turn, uS)
        for labels, k in ((self.labels_a, ka), (self.labels_b, kb), (labels_t, kt)):
            if k > 0.003:
                self._lay_labels(out, cam, labels, k)
        return out

    def _seen(self, cam: _Cam, marks: list) -> float:
        """How much the ruler shows (0 … 1): seen end on, from the front or from behind, it is a point, and its words
        would pile up; they come in as the view turns."""
        reach = max(1.0, *(u for _, u in marks))
        a, b = cam.point((0, 0, 0)), cam.point((0, self.low * reach, -reach))
        if a is None or b is None:
            return 0.0 if b is None else 1.0
        k = math.hypot(a[0] - b[0], a[1] - b[1]) / self.size[0]
        return float(_smooth(0.18, 0.4, np.array(k)))

    def _ruler(self, marks: list, to_scale: bool) -> np.ndarray:
        reach = max(1.0, *(u for _, u in marks))
        tick = 0.008 * reach if to_scale else 0.0
        segs = [((0, 0, 0), (0, self.low * reach, -reach))]
        for _, u in marks:
            segs.append(((0, self.low * u, -u), (0, self.low * u - 0.008 - 0.006 * u - tick, -u)))
        return np.array(segs, float)

    def _plane(self, cam: _Cam, turn: float) -> np.ndarray:
        """The photo less its stars, seen from the camera (black round it), its sky taken off by `turn`."""
        W, H = self.size
        depth = cam.view(self.corners)[:, 2]
        if (depth <= 1e-4).all():
            return np.zeros((H, W, 3), np.uint8)
        # its scale on the frame (px per texture px at the middle): the level of the texture nearest it
        mid = cam.view(np.array([[0.0, 0.0, -1.0], [1.0 / self.Wp, 0.0, -1.0], [0.0, 1.0 / self.Wp, -1.0]]))
        if mid[0, 2] > 1e-4:
            xs, ys = cam.screen(mid)
            k = math.sqrt(abs((xs[1] - xs[0]) * (ys[2] - ys[0]) - (xs[2] - xs[0]) * (ys[1] - ys[0])))
        else:
            k = 1.0
        lv = 0
        while lv + 1 < len(self.tex) and k * 2 ** (lv + 1) <= 1.0:
            lv += 1
        tex = self.tex[lv]
        if self.tex_bare is not None and turn > 0.003:       # the faint stars with no distance go with the sky
            tex = cv2.addWeighted(tex, 1 - min(turn, 1.0), self.tex_bare[lv], min(turn, 1.0), 0)
        th, tw = tex.shape[:2]
        eu = np.array([1.0 / tw, 0, 0])
        ev = np.array([0, -(self.Hp / self.Wp) / th, 0])
        o = self.corners[0] - cam.P + 0.5 * eu + 0.5 * ev
        K = np.array([[cam.F, 0, cam.cx], [0, -cam.F, cam.cy], [0, 0, 1.0]])
        Hm = K @ cam.R @ np.column_stack([eu, ev, o])
        out = cv2.warpPerspective(tex, Hm, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        if (depth <= 1e-4).any():                # part of it behind the camera: only where the rays meet it in front
            inv = np.linalg.inv(Hm)[2]
            yy, xx = np.mgrid[0:H, 0:W]
            out[(inv[0] * xx + inv[1] * yy + inv[2]) <= 0] = 0
        if turn > 0.003:
            s = self.sky * turn
            out = cv2.subtract(out, np.full_like(out, 0) + np.round(s).astype(np.uint8))
        return out

    def _lines(self, out: np.ndarray, cam: _Cam, sets: list, rgb) -> None:
        """Thin lines added over the frame: [(segments n×2×3, strength)]."""
        W, H = self.size
        layer = np.zeros((H, W), np.uint8)
        top = max(a for _, a in sets)
        if top <= 0.003:
            return
        for segs, a in sets:
            v = round(255 * a / top)
            if v < 1:
                continue
            c = cam.view(segs.reshape(-1, 3)).reshape(-1, 2, 3)
            for p, q in c:
                if p[2] <= 1e-4 and q[2] <= 1e-4:
                    continue
                if p[2] <= 1e-4 or q[2] <= 1e-4:      # cut where it passes the camera
                    k = (1e-4 - p[2]) / (q[2] - p[2])
                    m = p + (q - p) * k
                    p, q = (m, q) if p[2] <= 1e-4 else (p, m)
                xs, ys = cam.screen(np.stack([p, q]))
                seg = _clip_seg((xs[0], ys[0]), (xs[1], ys[1]), W, H)
                if seg is None:
                    continue
                (x0, y0), (x1, y1) = seg
                cv2.line(layer, (round(x0 * 16), round(y0 * 16)), (round(x1 * 16), round(y1 * 16)), v,
                         max(1, round(self.s * 1.1)), cv2.LINE_AA, 4)
        add = layer[..., None].astype(np.float32) * (np.asarray(rgb, np.float32) * (top / 255))
        cv2.add(out, add.astype(np.uint8), dst=out)

    def _stars(self, out: np.ndarray, cam: _Cam, turn: float, uS: float) -> np.ndarray:
        W, H = self.size
        k0 = cam.F / self.Wp                     # video px per photo px, from the front
        idx, pxs, pys, scs, gns = [], [], [], [], []
        if self.n:
            u = np.exp(np.log(self.u_photo) * (1 - uS) + np.log(self.u_true) * uS)
            Q = np.column_stack([self.dir * u[:, None], -u])
            c = cam.view(Q)
            d = c[:, 2]
            ok = d > 1e-6
            d = np.where(ok, d, 1.0)
            m = u / d
            px, py = cam.screen(c)
            # piling up at the Earth they dim early, before they crowd into one blaze
            pile = float(_smooth(0.0, 0.3, np.array(uS)))
            # seen from farther than the Earth a star keeps its photo size; in a crowded field (tens of thousands of
            # the Milky Way's) they would pile into a white wedge at the Earth, so there they shrink and dim with it
            mm = np.minimum(m, 1.0)
            scale = (k0 * np.where(m >= 1, np.maximum(m, 1) ** fly.SIZE_POWER, mm ** (0.5 * self.crowd))
                     * (1 - (1 - COLLAPSE_SCALE) * pile))
            gain = (np.clip(m, 1, fly.GAIN_CAP) ** 0.25 * (1 - _smooth(fly.FADE_FROM, fly.FADE_TO, m))
                    * mm ** (0.3 * self.crowd) * (1 - (1 - COLLAPSE_GAIN) * pile)
                    * min(self.F / cam.F, 2.5))          # the lens widened: drawn smaller, each star's light back in part
            pad = 40 * np.maximum(scale, 1)
            show = ok & (gain > 0.004) & (px > -pad) & (px < W + pad) & (py > -pad) & (py < H + pad)
            i = np.nonzero(show)[0]
            idx.append(i)
            pxs.append(px[i])
            pys.append(py[i])
            scs.append(scale[i])
            gns.append(gain[i])
        g = len(self.gals)
        if g:
            u = np.exp(np.log(self.gu) * uS)
            c = cam.view(np.column_stack([self.gdir * u[:, None], -u]))
            d = c[:, 2]
            ok = d > 1e-6
            m = u / np.where(ok, d, 1.0)
            px, py = cam.screen(c)
            scale = k0 * m * (1 + (GALAXY_BOOST - 1) * uS)    # true size: at the photo's depth it fills its hole
            fade = 1 - _smooth(fly.FADE_FROM, fly.FADE_TO, m)
            for part, gain in ((0, (1 - turn) * fade), (1, turn * fade)):
                i = np.nonzero(ok & (gain > 0.004))[0]
                idx.append(self.n + part * g + i)
                pxs.append(px[i])
                pys.append(py[i])
                scs.append(scale[i])
                gns.append(gain[i])
        if not idx:
            return out
        idx, px, py, scale, gain = (np.concatenate(v) for v in (idx, pxs, pys, scs, gns))
        if self.splat:
            try:
                return self.splat.frame(out, idx, px, py, scale, gain)
            except Exception as e:               # the card gave out: the rest on the CPU
                self.splat = None
                self.log(f"3D orbit: the GPU stopped ({type(e).__name__}: {str(e)[:120]}), going on on the CPU")
        acc = out.astype(np.float32)
        for j, i in enumerate(idx):
            levels, cx, cy = self.sprites[i]
            fly._splat(acc, levels, cx, cy, float(scale[j]), float(px[j]), float(py[j]), float(gain[j]))
        return np.clip(acc + 0.5, 0, 255).astype(np.uint8)

    def release(self) -> None:
        if self.splat:
            self.splat.release()
            self.splat = None


def _words(o: Orbit, fmt: str, lang: str, show_name: bool):
    """The words at the top left (the name; how many stars, each at its own distance; to scale, that ours shrink to a
    dot, then, out among them, the galaxies behind the target and how far) and under them the credit for the
    distances: draw(frame, t)."""
    from ..cards import words as cards_words

    s = o.s
    L = layout(fmt)
    gl = lambda k, **kw: i18n.gl(k, lang, **kw)      # noqa: E731
    room = (L["W"] - 2 * M) * s

    def line(text: str, weight: str, ink, px: float) -> dict:
        sp = text_sprite([(text, weight, ink)], round(px * s))
        if sp["w"] - 2 * sp["pad"] > room:       # too long for the width (a long name, Spanish): a little smaller
            sp = text_sprite([(text, weight, ink)], round(px * s * room / (sp["w"] - 2 * sp["pad"])))
        return sp

    n = f"{o.n:,}".replace(",", "." if lang == "es" else ",")
    name_sp = line(o.name, "semibold", INK, NAME_PX) if show_name else None
    sub_a = line(gl("orb_stars", n=n), "medium", INK_2, COUNT_PX)
    sub_b = line(gl("orb_scale"), "medium", INK_2, COUNT_PX) if o.scale else None
    far = max((g[1] for g in o.gals), default=0)
    sub_c = line(gl("orb_gals", d=cards_words.distance_words(far, lang)), "medium", INK_2, COUNT_PX) if far else None
    credit = line(gl("fly_credit"), "regular", INK_3, CREDIT_PX)
    x = M * s
    y_name = L["top"] * s
    y_sub = (L["top"] + (NAME_PX * 1.25 if show_name else 0)) * s
    y_credit = y_sub + COUNT_PX * 1.35 * s
    c = o.curves

    def draw(frame: np.ndarray, t: float) -> None:
        k = c["words"](t)
        if k <= 0.003:
            return
        lay(frame, name_sp, x - (name_sp or {}).get("pad", 0), y_name - (name_sp or {}).get("pad", 0), k)
        lay(frame, sub_a, x - sub_a["pad"], y_sub - sub_a["pad"], k * c["subA"](t))
        if sub_b:                                # with other galaxies, the dot's line makes way for theirs
            lay(frame, sub_b, x - sub_b["pad"], y_sub - sub_b["pad"], k * c["subB_short" if sub_c else "subB"](t))
        if sub_c:
            lay(frame, sub_c, x - sub_c["pad"], y_sub - sub_c["pad"], k * c["subC"](t))
        lay(frame, credit, x - credit["pad"], y_credit - credit["pad"], k * c["turn"](t))

    return draw


def _mix(a: np.ndarray, b: np.ndarray, k: float) -> np.ndarray:
    """a → b by k (0 … 1)."""
    if k <= 0.002:
        return a
    if k >= 0.998:
        return np.array(b, copy=True)
    return cv2.addWeighted(a, 1 - k, b, k, 0)


def follow(flight, tour, galaxies: list[list], distance_ly: float | None, name: str, fmt: str, lang: str,
           first: np.ndarray, last: np.ndarray, log=print):
    """The orbit after the 3-D fly-in (make.render_video): from where its camera stops, ending on its first frame.
    first, last: the fly-in's first and last frames (no watermark). Returns (seconds, make(t) → frame, release)."""
    W, H = flight.size
    Wp, Hp = flight.background.size
    k0 = W / flight.whole_w
    (ax, ay), cx, cy = flight.a, Wp / 2, Hp / 2
    view, z, L = flight.camera(tour.duration)
    # the fly-in's camera in the page's frame (fly.py's lateral offsets are along its own axis, through a: a pinhole at
    # its depth, looking straight ahead, its middle shifted on the frame)
    P = ((L[0] + (ax - cx) * z) / Wp, -(L[1] + (ay - cy) * z) / Wp, -z)
    sx0 = W / 2 - (view[0] - ax - L[0]) * k0 / (1 - z)
    sy0 = H / 2 - (view[1] - ay - L[1]) * k0 / (1 - z)
    after = {"P": P, "off": (sx0 - (ax - cx) * k0 - W / 2, sy0 - (ay - cy) * k0 - H / 2),
             "end_off": (-(ax - cx) * k0, -(ay - cy) * k0)}
    o = Orbit(flight.sprites, flight.x, flight.y, flight.ly, flight.background, distance_ly, galaxies, name, (W, H), lang,
              F=Wp * k0, after=after, starless=flight.starless, log=log)
    words = _words(o, fmt, lang, show_name=False)
    tl = o.tl

    def make(t: float) -> np.ndarray:
        frame = o.frame(t)
        words(frame, t)
        frame = _mix(frame, first, tr.smoother((t - (tl["still"] - XFADE)) / XFADE))
        return _mix(last, frame, tr.smoother(t / XFADE))

    return tl["end"], make, o.release


def render_orbit_video(key: str, file: str, fmt: str = "reel", lang: str = "en", draft: bool = False, fps: int = 60,
                       res: int = 1080, progress=None, cancelled=None, log=print, speed: float = 1.0) -> dict:
    """Render the 3-D orbit of one image on its own. Returns {"video": Path, "cover": Path | None, "seconds", "frames"}."""
    from ..library import crops, gaia, platesolve, stars3d
    from .make import DRAFT_SCALE, FORMATS, _facts, _ffmpeg_config, option_tags, video_name

    lang = i18n.norm_lang(lang)
    ffmpeg = find_ffmpeg(_ffmpeg_config())
    t0 = time.time()
    f = _facts(key, file)
    if not f["starless"]:
        raise VideoError("The 3D orbit takes the stars out of the photo: save the same image without its stars beside "
                         "it as <image>_starless.jpg.")
    frame_path = crops._frame_path(f["version"]["path"])
    sol = platesolve.load(frame_path)
    session = post.session_for(f, {})
    ctx = cards_render._glass_context(session, None, lang, "hr")
    src = ctx["_src"]
    try:
        rows = gaia.stars(sol, platesolve.image_path(sol).stem)
    except gaia.GaiaError as e:
        raise VideoError(str(e)) from e
    starless = cards_render._starless_photo(session, src.size)
    sprites, xs, ys, ly, background, _, _ = fly._CUTS.get(src, starless, sol, rows, log)
    if not len(xs):
        raise VideoError("No stars with a Gaia distance were found in this photo.")
    distance = ctx["obj"].distance_ly
    galaxies = stars3d._galaxies(frame_path, src.size)[0] if has_scale_part(distance) else []

    scale = DRAFT_SCALE if draft else res / 1080
    W, H = round(FORMATS[fmt][0] * scale) // 2 * 2, round(FORMATS[fmt][1] * scale) // 2 * 2
    o = Orbit(sprites, xs, ys, ly, background, distance, galaxies, ctx["name"], (W, H), lang, starless=starless, log=log)
    words = _words(o, fmt, lang, show_name=True)
    tl = o.tl
    # the finished photo, cut to fill the video as the orbit's first frame sees it: crossfaded in at both ends
    sw, sh = src.size
    cam0 = (sw / 2, sh / 2, W * sw / o.F)
    photo = fr.Canvas(src, (W, H), [cam0]).view(cam0)

    def make(i: int) -> np.ndarray:
        t = i / fps * speed
        k = max(1 - tr.smoother((t - tl["start"]) / XFADE), tr.smoother((t - (tl["still"] - XFADE)) / XFADE))
        frame = np.array(photo, copy=True) if k >= 0.998 else _mix(o.frame(t), photo, k)
        words(frame, t)
        return frame

    log(f"3D orbit · {tl['end'] / speed:.1f} s at {fps} fps · {W}×{H} · ready in {time.time() - t0:.1f} s")
    stem = f["stem"]
    out = post.POST_DIR / stem / video_name(stem, fmt, lang, draft, res, "orbit", option_tags(fps, speed))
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
        o.release()
        raise
    enc.close()
    cover = None
    if not draft:
        from PIL import Image
        cover = out.with_name(out.stem + "_cover.png")
        Image.fromarray(make_w(min(total - 1, round((tl["orbit"] + 3.0) / speed * fps)))).save(cover)
    o.release()
    log(f"{out.name}: {total} frames in {time.time() - t1:.1f} s")
    return {"video": out, "cover": cover, "seconds": tl["end"] / speed, "frames": total}

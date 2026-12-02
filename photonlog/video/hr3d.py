"""The clean HR video's 3-D view of its stars (video/hrclean.py, `hr3d`): the same stars as the Look in 3D page and
the 3-D orbit (video/orbit.py), each at its own distance from Gaia in a cone from the Earth, lighting up as they land
on the photo and on the diagram, the nearest first. Two ways:

- "hist": in the histogram's panel, in place of its bars. The cone seen from the side, the Earth at the left as the
  histogram's 0, its depth opening out as the histogram's axis does (0 to the farthest star come in so far, linear:
  the near ones piled up at the Earth), turning a little to and fro so it reads as 3-D. The loupe's star is ringed in
  it, a line to it from the Earth (where the histogram had its dashed line);
- "window": the histogram as it is, and under it, in the loupe's place (free while the stars come in), a window that
  slides in from the left as the first star comes in and turns slowly round the cone while they fill it, from nearly
  our own view out to the side; it slides away again before the loupe needs its place. The target's own distance (a
  star cluster's, a nebula's) is marked in it once the stars reach it.

"off" leaves the video as it was. The cone is drawn wider than true (the photo is a degree or so across: true, it
would be a needle), as the page draws it, and squeezed to the panel's shape in "hist".
"""

from __future__ import annotations

import math

import cv2
import numpy as np

from ..cards import i18n
from . import frames as fr
from . import tour as tr
from .hrclean import HIST_TICK, HIST_TITLE, INK_2, INK_3, _backing, draw_line, lay, text_sprite, u8
from .orbit import GRID_RGB, RULER_RGB, _Cam

MODES = ("off", "hist", "window")
OPEN = {"hist": 0.55, "window": 0.4}    # the cone's width at its far end (its depth 1)
CAM_R = 2.4              # the camera's distance from the middle of the cone (its depth 1): a mild perspective
SWING, SWING_S = 0.24, 18.0             # hist: to and fro this far (rad) either side of the side view, in this many s
PITCH = 0.30             # rad: looked at a little from above
TURN = (-0.8, 0.45)      # window: from nearly behind the Earth (our own view) round to a little past the side
PITCH_WIN = (0.45, 0.24)
SLIDE = 0.7              # s the window takes to slide in or out
WIN_IN = 0.0             # the window in from the end of the opening (the first star comes in at hr.START)
GAIN, GLOW = 3.2, 5.0    # a star's core and its soft glow
ON, FLASH, FLASH_GAIN = 0.25, 0.6, 2.0  # a star's light switching on, and flaring as it comes in
GRID_A, RULER_A, TARGET_A = 0.22, 0.55, 0.45
CROWD, CROWD_MIN = 600, 0.12            # stars: past this many, their glow fainter (as the field), down to this
DENSE = 0.1              # stars per frame px²: crowded past this, their light no brighter (their mean colour)


def _ticks(span: float) -> list[float]:
    """Round distances along the ruler, as the histogram's axis has them: 2 to 4."""
    e = 10 ** math.floor(math.log10(span))
    step = next(m * e for m in (0.5, 1, 2, 5, 10) if span / (m * e) <= 3.5)
    return [step * j for j in range(1, int(span / step + 1e-4) + 1)]


class Cone:
    def __init__(self, mode: str, box: tuple[float, float], s: float, size: tuple[int, int], xs, ys, ly, colors,
                 times, gmag, reached, lang: str, target: tuple[str, float] | None = None,
                 life: tuple[float, float] | None = None):
        """box: the scene's (w, h) in frame px; s: frame px per 1080-wide unit; size: the frame's (W, H), the cone's
        shape; xs, ys: the stars in frame px; ly, colors (rgb), times (when each comes in, s), gmag (Gaia G);
        reached(t): the distance reached (the histogram's span); target: (name, ly) marked in the window; life: the
        window's (in, out) in s."""
        self.mode, self.s, self.lang = mode, s, i18n.norm_lang(lang)
        self.w, self.h = max(8, int(round(box[0]))), max(8, int(round(box[1])))
        W, H = size
        a = OPEN[mode]
        self.ah = H / W / 2 * a                  # the cone's half height at its far end
        self.dir = np.column_stack([(np.asarray(xs, np.float64) - W / 2) / W, -(np.asarray(ys, np.float64) - H / 2) / W]) * a
        self.ly = np.asarray(ly, np.float64)
        g = np.asarray([v if v is not None else np.nan for v in gmag], np.float64)
        ref = float(np.nanmedian(g)) if np.isfinite(g).any() else 15.0
        amp = np.clip(0.5 * 1.6 ** (ref - np.where(np.isfinite(g), g, ref)), 0.25, 3.0)
        self.col = np.asarray(colors, np.float32) * amp[:, None].astype(np.float32)
        # a crowded field (tens of thousands of the Milky Way's): their glows together would fog the cone
        self.crowd = min(max(math.sqrt(CROWD / max(len(self.ly), 1)), CROWD_MIN), 1.0)
        self.times = np.asarray(times, np.float32)
        self.reached = reached
        self.life = life or (0.0, math.inf)
        self.target = target
        self.far = np.array([[-a / 2, self.ah, -1], [a / 2, self.ah, -1], [a / 2, -self.ah, -1], [-a / 2, -self.ah, -1]])
        self.unit = i18n.gl("hrv_ly", self.lang)
        self._sp: dict = {}
        self.earth = self._text(i18n.gl("hrv_earth", self.lang))
        # in "hist" one fit for the whole video, every pose of the swing inside the panel (else it would breathe as it
        # swings); the window's view is fitted to each pose as it turns (a slow camera move)
        self.fixed = self._fit([(math.pi / 2 + SWING * math.sin(x), PITCH + 0.06 * math.sin(y))
                                for x in np.linspace(0, math.tau, 24) for y in (-math.pi / 2, math.pi / 2)]) \
            if mode == "hist" else None

    # --- the camera ---------------------------------------------------------------------------------------------------

    def pose(self, t: float) -> tuple[float, float]:
        """(yaw, pitch) at a time: yaw 0 behind the Earth looking out along the cone, π/2 from the side (the Earth
        at the left)."""
        if self.mode == "hist":
            return (math.pi / 2 + SWING * math.sin(math.tau * t / SWING_S),
                    PITCH + 0.06 * math.sin(math.tau * t / (SWING_S * 1.3)))
        t0, t1 = self.life
        p = tr.smoother(min(max((t - t0) / max(t1 - t0, 1e-3), 0.0), 1.0)) if math.isfinite(t1) else 0.0
        return math.pi / 2 + TURN[0] + (TURN[1] - TURN[0]) * p, PITCH_WIN[0] + (PITCH_WIN[1] - PITCH_WIN[0]) * p

    @staticmethod
    def _cam(yaw: float, pitch: float) -> _Cam:
        T = np.array([0.0, 0.0, -0.5])
        cp = math.cos(pitch)
        P = T + CAM_R * np.array([cp * math.sin(yaw), math.sin(pitch), cp * math.cos(yaw)])
        return _Cam(P, T, 1.0, (0, 0))

    def _fit(self, poses: list[tuple[float, float]]) -> tuple[float, float, float, float]:
        """(Fx, Fy, cx, cy): the cone's ends, seen from these poses, inside the panel, room left under it for the
        words; true proportions in the window, squeezed to the panel's shape in "hist"."""
        pts = np.vstack([[[0.0, 0.0, 0.0]], self.far])
        lo, hi = np.full(2, np.inf), np.full(2, -np.inf)
        for yaw, pitch in poses:
            c = self._cam(yaw, pitch).view(pts)
            q = np.column_stack([c[:, 0] / c[:, 2], c[:, 1] / c[:, 2]])
            lo, hi = np.minimum(lo, q.min(0)), np.maximum(hi, q.max(0))
        s = self.s
        top = (HIST_TICK + 14) if self.target and self.mode == "window" else 8     # the target's name over the cone
        ml, mr, mt, mb = 10 * s, 14 * s, top * s, (HIST_TICK + 12) * s
        Fx = (self.w - ml - mr) / max(hi[0] - lo[0], 1e-6)
        Fy = (self.h - mt - mb) / max(hi[1] - lo[1], 1e-6)
        if self.mode == "window":
            Fx = Fy = min(Fx, Fy)
        return (Fx, Fy, ml + (self.w - ml - mr - Fx * (hi[0] - lo[0])) / 2 - Fx * lo[0],
                mt + (self.h - mt - mb - Fy * (hi[1] - lo[1])) / 2 + Fy * hi[1])

    def view(self, t: float) -> tuple[_Cam, tuple]:
        """The camera at a time and how it is fitted to the panel (passed along, not kept: frames are made at once
        on several threads)."""
        yaw, pitch = self.pose(t)
        return self._cam(yaw, pitch), self.fixed or self._fit([(yaw, pitch)])

    @staticmethod
    def _project(view: tuple, Q) -> tuple[np.ndarray, np.ndarray]:
        cam, (Fx, Fy, cx, cy) = view
        c = cam.view(np.asarray(Q, np.float64).reshape(-1, 3))
        z = np.maximum(c[:, 2], 1e-6)
        return cx + Fx * c[:, 0] / z, cy - Fy * c[:, 1] / z

    # --- the words ----------------------------------------------------------------------------------------------------

    def _text(self, text: str, weight: str = "regular", px: float = HIST_TICK, ink=INK_3) -> dict:
        key = (text, weight, px)
        sp = self._sp.get(key)
        if sp is None:
            if len(self._sp) > 96:
                self._sp.clear()
            self._sp[key] = sp = text_sprite([(text, weight, ink)], round(px * self.s), shadow=False)
        return sp

    def _ly(self, v: float) -> str:
        t = f"{int(v):,}" if v >= 1 else f"{v:g}"
        return f"{t.replace(',', '.') if self.lang == 'es' else t} {self.unit}"

    # --- a frame ------------------------------------------------------------------------------------------------------

    def scene(self, t: float) -> tuple[np.ndarray, list, tuple, float]:
        """The light of the scene (h×w×3 float32, added over the panel), its words [(sprite, x, y, k)], the view and
        the span (ly at the cone's far end)."""
        s, w, h = self.s, self.w, self.h
        span = max(float(self.reached(t)), 10.0)
        view = self.view(t)
        out = np.zeros((h, w, 3), np.float32)

        # the lines: the cone's edges and its far end faint, the ruler along its bottom brighter, the target's frame
        lines = np.zeros((h, w), np.uint8)
        ruler = np.zeros((h, w), np.uint8)

        def seg(layer, p, q):
            (x0, x1), (y0, y1) = self._project(view, np.array([p, q]))
            cv2.line(layer, (round(x0 * 16), round(y0 * 16)), (round(x1 * 16), round(y1 * 16)), 255,
                     max(1, round(s * 1.1)), cv2.LINE_AA, 4)

        for c in self.far:
            seg(lines, (0, 0, 0), c)
        for j in range(4):
            seg(lines, self.far[j], self.far[(j + 1) % 4])
        seg(ruler, (0, 0, 0), (0, -self.ah, -1))
        words, boxes = [], []

        def word(sp, x, y, k=1.0):
            """A word at (x, y) (its text's top left) unless it would run off the panel or into one before it."""
            x = min(max(x, 0.0), w - sp["w"])
            box = (x - 4 * s, y, x + sp["w"] + 4 * s, y + sp["h"])
            if any(box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3] for b in boxes):
                return
            boxes.append(box)
            words.append((sp, x - sp["pad"], y - sp["pad"], k))

        (ex,), (ey,) = self._project(view, [(0, 0, 0)])
        word(self.earth, ex - self.earth["w"] / 2, ey + 6 * s)
        if self.target and self.mode == "window":     # the target's own distance, once the stars reach it
            name, D = self.target
            u = D / span
            k = min(max((1 - u) / 0.08, 0.0), 1.0)
            if k > 0.003:
                frame_ = np.zeros((h, w), np.uint8)
                rect = self.far * u
                for j in range(4):
                    seg(frame_, rect[j], rect[(j + 1) % 4])
                out += frame_[..., None].astype(np.float32) * (np.asarray(GRID_RGB, np.float32) * TARGET_A * k / 255)
                (x,), (y,) = self._project(view, [(0, self.ah * u, -u)])
                sp = self._text(f"{name} · {self._ly(D)}", "medium", HIST_TICK, INK_2)
                word(sp, x - sp["w"] / 2, y - sp["h"] - 2 * s, k)
        for v in _ticks(span):
            u = v / span
            seg(ruler, (0, -self.ah * u, -u), (0, -self.ah * u - 0.03, -u))
            (x,), (y,) = self._project(view, [(0, -self.ah * u - 0.03, -u)])
            sp = self._text(self._ly(v))
            word(sp, x - sp["w"] / 2, y + 3 * s)
        out += lines[..., None].astype(np.float32) * (np.asarray(GRID_RGB, np.float32) * GRID_A / 255)
        out += ruler[..., None].astype(np.float32) * (np.asarray(RULER_RGB, np.float32) * RULER_A / 255)

        # the stars come in so far, each a point of its colour with a soft glow, flaring as it comes in
        idx = np.nonzero(self.times <= t)[0]
        u = self.ly[idx] / span
        keep = u <= 1.0
        idx, u = idx[keep], u[keep]
        if len(idx):
            x, y = self._project(view, np.column_stack([self.dir[idx] * u[:, None], -u]))
            age = t - self.times[idx]
            wgt = np.clip(age / ON, 0, 1) * (1 + FLASH_GAIN * (1 - np.clip(age / FLASH, 0, 1)) ** 2)
            x0, y0 = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
            fx, fy = (x - x0).astype(np.float32), (y - y0).astype(np.float32)
            on = np.clip(age / ON, 0, 1)
            acc = np.zeros((3, h * w), np.float32)
            cnt = np.zeros(h * w, np.float32)
            for dx, dy, k in ((0, 0, (1 - fx) * (1 - fy)), (1, 0, fx * (1 - fy)), (0, 1, (1 - fx) * fy), (1, 1, fx * fy)):
                xx, yy = x0 + dx, y0 + dy
                ok = (xx >= 0) & (xx < w) & (yy >= 0) & (yy < h)
                flat = (yy * w + xx)[ok]
                kk = (k * wgt)[ok]
                for ch in range(3):
                    acc[ch] += np.bincount(flat, kk * self.col[idx[ok], ch], minlength=h * w)
                cnt += np.bincount(flat, (k * on)[ok], minlength=h * w)
            acc = acc.reshape(3, h, w).transpose(1, 2, 0)
            # where the stars crowd (piled up towards the Earth) their light is their mean colour, as bright as a
            # few of them, not a white blaze; a star coming in still flares over it
            sig = 0.6 * s + 0.2
            dens = cv2.GaussianBlur(cnt.reshape(h, w), (0, 0), 3.0 * s + 0.5)          # stars per frame px²
            cap = np.maximum(dens / DENSE, 1.0)[..., None]
            out += cv2.GaussianBlur(acc, (0, 0), sig) * GAIN / cap
            out += cv2.GaussianBlur(acc, (0, 0), 2.4 * s) * (GLOW * self.crowd ** 2) / cap
        return out, words, view, span

    def draw(self, frame: np.ndarray, t: float, x: float, y: float, k: float, rings=()) -> None:
        """The scene with its top left at (x, y) on the frame, added over what is there, faded by k; rings:
        [(star, alpha)], a ring round each of these stars (indices into xs …) and a line to it from the Earth."""
        if k <= 0.003:
            return
        light, words, view, span = self.scene(t)
        H, W = frame.shape[:2]
        xi, yi = int(round(x)), int(round(y))
        fx0, fy0, fx1, fy1 = max(0, xi), max(0, yi), min(W, xi + self.w), min(H, yi + self.h)
        if fx0 >= fx1 or fy0 >= fy1:
            return
        roi = frame[fy0:fy1, fx0:fx1].astype(np.float32)
        roi += light[fy0 - yi:fy1 - yi, fx0 - xi:fx1 - xi] * k
        frame[fy0:fy1, fx0:fx1] = u8(roi)
        for sp, wx, wy, kw in words:
            lay(frame, sp, xi + wx, yi + wy, k * kw)
        s = self.s
        (ex,), (ey,) = self._project(view, [(0, 0, 0)])
        for i, a in rings:
            u = self.ly[i] / span
            if a * k <= 0.003 or u > 1.0:
                continue
            (sx,), (sy,) = self._project(view, [(*(self.dir[i] * u), -u)])
            sx, sy = xi + sx, yi + sy
            p0 = (xi + ex, yi + ey)
            d = math.hypot(sx - p0[0], sy - p0[1])
            if d > 10 * s:
                draw_line(frame, p0, (sx - (sx - p0[0]) / d * 8 * s, sy - (sy - p0[1]) / d * 8 * s), (255, 255, 255),
                          1.2 * s, 0.6 * a * k)
            fr.draw_ring(frame, sx, sy, 6.5 * s, (255, 255, 255), 1.6 * s, 1.0, a * k)


class Window:
    """The "window" way: the cone on a panel of its own, sliding in from the left as the stars start coming in and
    away again before the loupe needs its place. box: (x, y, w, h) in 1080-wide units."""

    def __init__(self, box: tuple[float, float, float, float], s: float, lang: str, life: tuple[float, float], **cone):
        self.box, self.s, self.life = box, s, life
        x, y, w, h = box
        self.back = _backing(round(w * s), round(h * s), 18 * s, 0.5)
        self.title = text_sprite([(i18n.gl("hrv_3d", lang), "semibold", INK_2)], round(HIST_TITLE * s), shadow=False)
        self.top = HIST_TITLE + 22
        self.cone = Cone("window", ((w - 16) * s, (h - self.top - 4) * s), s, lang=lang, life=life, **cone)

    def draw(self, frame: np.ndarray, t: float, k: float) -> None:
        t0, t1 = self.life
        e_in = tr.smoother(min(max((t - t0) / SLIDE, 0.0), 1.0))
        e_out = tr.smoother(min(max((t - (t1 - SLIDE)) / SLIDE, 0.0), 1.0))
        k = k * e_in * (1 - e_out)
        if k <= 0.003:
            return
        s = self.s
        x, y, w, h = self.box
        dx = -(x + w + 24) * s * ((1 - e_in) + e_out)       # in from the left edge and back out to it
        x0, y0 = x * s + dx, y * s
        lay(frame, self.back, x0, y0, k)
        lay(frame, self.title, x0 + 14 * s - self.title["pad"], y0 + 10 * s - self.title["pad"], k)
        self.cone.draw(frame, t, x0 + 8 * s, y0 + self.top * s, k)

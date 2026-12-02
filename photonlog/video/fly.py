"""The 3-D fly-in: the camera flies from Earth towards the image's target, and each star of the photo hangs at
its own distance (Gaia's, photonlog.library.gaia), so the near ones grow and slide out of the frame as they
are passed, the far ones barely move, and the nebula or galaxy behind them comes closer.

The stars come out of your own photo: the photo minus its starless copy (<image>_starless.jpg) is their
light, cut into one sprite per star round each patch bright enough to be a star: the patch as it is and the
star's halo round it, smooth and soft-edged, so a bright star takes all its glow with it and leaves no ring.
The background is your photo less those sprites: where a star's core was it shows the starless copy, with the
photo's grain from beside it, so no flat disc is left either (a star Gaia has no distance for stays in it,
moving with the target). At the start every star sits where it is in the photo, so the first frame is your
photo exactly.

Depth: the target (the background) is at depth 1 and a star at its distance over the target's, when the
target is near enough for that to work (a nebula of the Milky Way: depths to scale, the camera really
flies past the stars nearer than where it stops). For a galaxy, millions of light-years beyond every star
of ours, the stars' depths are compressed: their distances on a log scale between LOG_NEAR and LOG_FAR of
the way, so they fly by in the first stretch and the galaxy comes on alone. The caption says so.

The fly-out ("flyout") is the same flight backwards: the camera starts close on the target, the stars nearer
than it behind it, and backs away to Earth; they come in from behind the camera, large and faint, and shrink
to their places, while the farther ones slide in from the edges as the view widens. It ends on your photo
exactly, cut to fill the video. entries() says when each star comes into the frame, for the histogram under it (video/make.py).

The geometry is a pinhole camera moving towards the target point: a point at the photo's pixel x (taken
from the start's centre a) and depth u sits laterally at (x - a)·u, and the camera, at depth z and laterally
at L, sees it at (x·u - L) / (u - z), scaled to video pixels as the whole photo is at the start.
"""

from __future__ import annotations

import hashlib
import json
import math
import threading

import cv2
import numpy as np
from PIL import Image

from ..library import platesolve
from . import frames as fr
from . import gpu
from . import tour as tr

THRESHOLD = 14            # of 255: a star's light (photo − starless), in grey, brighter than this
MIN_AREA = 3              # px: smaller patches are noise
MAX_AREA = 6000           # px: larger ones are the starless copy's leftovers of the nebula, not a star,
BIG_G, BIG_AREA = 7.5, 120_000    # unless a star this bright (G) is in it: a naked-eye star's glow is that big
GROW = 3                  # px past THRESHOLD a star's light is still taken as it is
HALO = 1.2                # its halo reaches GROW + this × its patch's radius past the patch, smoothed
FEATHER = 0.6             # and fades out over this much more (× that reach)
RING = 6                  # px past the halo: the glow under the star (a cluster's, a nebula's), its median
CORE_LO, CORE_HI = 15.0, 45.0   # of 255: a star's light brighter than these is taken as it is, not smoothed
GRAIN_MIN_R = 6.0         # px: a halo smaller than this leaves no smooth spot worth filling with grain
MATCH_PX = 2.5            # px: how far a Gaia star may be from a patch's centre (more for a big bright one)
LINEAR_MAX_LY = 60_000    # a target nearer than this: depths to scale; farther (a galaxy): compressed
LOG_NEAR, LOG_FAR = 0.08, 0.55
SIZE_POWER = 0.6          # a star's sprite grows as its magnification to this power: points stay points
GAIN_CAP = 6.0            # and brightens with it, a little (to the 0.25 power, up to this magnification)
FADE_FROM, FADE_TO = 14.0, 40.0   # as near as this (magnification), a star fades out before it fills the frame
LEVELS = 4                # each sprite at 1, ½, ¼, ⅛: a far view resamples the level near its own size


class Flight:
    @staticmethod
    def _cut(photo: Image.Image, starless: Image.Image, sol: dict, gaia: list[tuple]) -> tuple:
        """The stars cut out of the photo: (sprites [(levels, cx, cy)], their x, y and light-years, the background
        left, how many patches were found, each sprite's Gaia star: its index into gaia). The same for every video of
        the image: kept (_CUTS) for the next."""
        orig = np.asarray(photo.convert("RGB"))
        bare = np.asarray(starless.convert("RGB"))
        sh, sw = orig.shape[:2]
        light = cv2.subtract(orig, bare)
        gray = cv2.cvtColor(light, cv2.COLOR_RGB2GRAY)
        n, labels, stats, cents = cv2.connectedComponentsWithStats((gray > THRESHOLD).astype(np.uint8), connectivity=8)
        area = stats[:, cv2.CC_STAT_AREA]
        ok = (area >= MIN_AREA) & (area <= BIG_AREA)
        ok[0] = False

        # Gaia's stars on the photo, and each patch's: the brightest of them close enough to its centre
        dist = np.zeros(n, np.float64)
        match = np.full(n, -1, np.int64)
        if gaia:
            g = np.asarray([r[:4] for r in gaia], np.float64)          # ra, dec, G, light-years
            gx, gy = platesolve.sky_to_image(sol, g[:, 0], g[:, 1])
            gx, gy = gx * sw / sol["width"], gy * sh / sol["height"]
            cell = 8.0
            grid: dict[tuple[int, int], list[int]] = {}
            for j in np.nonzero((gx > -cell) & (gx < sw + cell) & (gy > -cell) & (gy < sh + cell))[0]:
                grid.setdefault((int(gx[j] // cell), int(gy[j] // cell)), []).append(int(j))
            for i in np.nonzero(ok)[0]:
                cx, cy = cents[i]
                r = max(MATCH_PX, 0.6 * math.sqrt(area[i] / math.pi))
                best = None
                for qx in range(int((cx - r) // cell), int((cx + r) // cell) + 1):
                    for qy in range(int((cy - r) // cell), int((cy + r) // cell) + 1):
                        for j in grid.get((qx, qy), ()):
                            if (gx[j] - cx) ** 2 + (gy[j] - cy) ** 2 <= r * r and (best is None or g[j, 2] < g[best, 2]):
                                best = j
                if best is not None and (area[i] <= MAX_AREA or g[best, 2] <= BIG_G):
                    dist[i], match[i] = g[best, 3], best
        stars = np.nonzero(ok & (dist > 0))[0]

        # each star's light, brightest first, out of what the brighter ones left: its core (the patch and GROW
        # round it, and wherever it is bright) as it is, and its halo as the median of each ring round it (smooth,
        # round, blind to the fainter stars in it), less the glow under it (the median just past the halo: a
        # cluster's or a nebula's, which the starless copy may have lost too). The background is what is left:
        # the photo's grain, its fainter stars and its glow stay where they are.
        diff = orig.astype(np.float32) - bare.astype(np.float32)
        res = diff.copy()
        gs = cv2.GaussianBlur(diff.mean(axis=2), (0, 0), 1.5)
        flux = np.bincount(labels.ravel(), weights=gray.ravel().astype(np.float64), minlength=n)
        cut = []
        for i in stars[np.argsort(-flux[stars])]:
            x, y, w, h = stats[i, :4]
            R = GROW + HALO * math.sqrt(area[i] / math.pi)
            Ro = R * (1 + FEATHER)
            e = int(math.ceil(Ro)) + RING
            x0, y0, x1, y1 = max(0, x - e), max(0, y - e), min(sw, x + w + e), min(sh, y + h + e)
            lab = labels[y0:y1, x0:x1]
            others = (lab > 0) & (lab != i)
            dm = cv2.distanceTransform((lab != i).astype(np.uint8), cv2.DIST_L2, 5)     # px from its patch
            rr = res[y0:y1, x0:x1]
            ring = (dm > Ro) & (dm <= Ro + RING) & ~others
            floor = np.maximum(np.median(rr[ring], axis=0), 0) if ring.sum() >= 8 else np.zeros(3, np.float32)
            bins = np.minimum(dm, Ro + 1).astype(np.int32)
            halo = np.clip(_ring_medians(bins, rr, ~others, int(Ro) + 2)[bins] - floor, 0, None)
            we = np.maximum(np.clip((GROW + 2 - dm) / 2, 0, 1),
                            np.clip((gs[y0:y1, x0:x1] - CORE_LO) / (CORE_HI - CORE_LO), 0, 1) * (dm <= R))
            we = (we * we * (3 - 2 * we) * ~others)[..., None]
            f = np.clip((Ro - dm) / (Ro - R), 0, 1)
            f = (f * f * (3 - 2 * f))[..., None]
            patch = np.clip(we * (rr - floor) + (1 - we) * halo, 0, None) * f
            rr -= patch
            cut.append((i, (x0, y0, x1, y1), patch, f * we, R))
        back = bare.astype(np.float32) + res

        # where a star's light was taken as it is, the starless copy shows, smooth: the photo's grain from beside
        # it goes there instead (clipped, so no faint star comes along), and comes off the star, so the first
        # frame is still the photo
        grain = back - cv2.GaussianBlur(back, (0, 0), 2.0)
        sig = 1.4826 * float(np.median(np.abs(grain))) + 1e-3
        grain = np.clip(grain, -2.5 * sig, 2.5 * sig)
        sprites, xs, ys, ds, gs = [], [], [], [], []
        for i, (x0, y0, x1, y1), patch, k, R in cut:
            if R > GRAIN_MIN_R:
                s = int(2 * R) + 8
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    gx0, gy0 = x0 + dx * s, y0 + dy * s
                    if 0 <= gx0 and 0 <= gy0 and gx0 + (x1 - x0) <= sw and gy0 + (y1 - y0) <= sh:
                        g = grain[gy0:gy0 + y1 - y0, gx0:gx0 + x1 - x0] * k
                        back[y0:y1, x0:x1] += g
                        patch = patch - g
                        break
            lum = np.clip(patch, 0, None).sum(axis=2)
            tot = float(lum.sum())
            if tot <= 0:
                continue
            py, px = np.indices(lum.shape)
            cx, cy = float((lum * px).sum() / tot), float((lum * py).sum() / tot)     # its light's centre, in the patch
            levels = [patch]
            for _ in range(LEVELS - 1):
                p = levels[-1]
                if min(p.shape[:2]) < 2:
                    break
                levels.append(cv2.resize(p, (max(1, p.shape[1] // 2), max(1, p.shape[0] // 2)), interpolation=cv2.INTER_AREA))
            sprites.append((levels, cx, cy))
            xs.append(x0 + cx)
            ys.append(y0 + cy)
            ds.append(dist[i])
            gs.append(match[i])
        background = Image.fromarray(np.clip(back + 0.5, 0, 255).astype(np.uint8))
        return sprites, np.array(xs), np.array(ys), np.array(ds), background, int(ok.sum()), np.array(gs, np.int64)

    def __init__(self, photo: Image.Image, starless: Image.Image, sol: dict, gaia: list[tuple], distance_ly: float | None,
                 tour: tr.Tour, size: tuple[int, int], log=print):
        self.sprites, self.x, self.y, d, self.background, found, _ = _CUTS.get(photo, starless, sol, gaia, log)
        self.starless = starless
        self.ly = d

        # depths: the target at 1
        self.u, self.compressed = depths(d, distance_ly)

        # the camera: from the whole photo (a) towards the target (b), as close as build_zoom says (the fly-out:
        # the same two views, flown from b back to a)
        move = next(s for s in tour.segments if s.kind == "move")
        (ax, ay, aw), (bx, by, bw) = move.a, move.b
        self.out = bw > aw
        if self.out:
            (ax, ay, aw), (bx, by, bw) = (bx, by, bw), (ax, ay, aw)
        self.a, self.b, self.whole_w = (ax, ay), (bx, by), aw
        self.ease = tr.EASES[move.ease]
        self.z_end = 1.0 - bw / aw
        self.t0, self.t1 = tour.zoom
        self.tour, self.size = tour, size
        self.canvas = fr.Canvas(self.background, size, [self.camera(t)[0] for t in np.linspace(0, tour.duration, 80)])
        self.depth_note = "compressed" if self.compressed else "to scale"
        log(f"3D: {len(self.x):,} stars at their Gaia distances (of {found:,} found, {len(gaia):,} from Gaia) · "
            f"depths {self.depth_note} · the target {aw / bw:.1f}× closer")
        self.gpu = gpu.Splatter.make(self.sprites, LEVELS, log) if len(self.x) else None
        self.log = log

    def camera(self, t: float) -> tuple[tuple[float, float, float], float, tuple[float, float]]:
        """At time t: the background's view (cx, cy, w) as the photo sees it, the camera's depth z and its
        lateral offset from the start (photo px)."""
        if self.out:                             # backing away to the whole photo, at rest on it at the end
            z = self.z_end * (1 - self.ease((t - self.t0) / (self.t1 - self.t0)))
        elif t <= self.t1:
            z = self.z_end * self.ease((t - self.t0) / (self.t1 - self.t0))
        else:                                    # resting on the target, still drifting a little closer
            back = self.tour.back
            end = back[0] if back else self.tour.duration
            z = self.z_end + (1 - self.z_end) * tr.PUSH * tr.smoother(min((t - self.t1) / max(end - self.t1, 1e-6), 1.0))
            if back and t > back[0]:             # then quickly away again, to the whole photo: the stars come back in
                z *= 1.0 - tr.smoother(min((t - back[0]) / (back[1] - back[0]), 1.0))
        f = min(z / self.z_end, 1.0) if self.z_end > 0 else 0.0
        L = ((self.b[0] - self.a[0]) * f, (self.b[1] - self.a[1]) * f)
        # from the filled first frame onto the target (build_zoom cuts it centred on the target as far as the
        # photo's edges allow: L is the drift left over); never slid back onto the photo
        view = self.tour._limit((self.a[0] + L[0], self.a[1] + L[1], self.whole_w * (1 - z)))
        return view, z, L

    def frame(self, t: float) -> np.ndarray:
        view, _, _ = self.camera(t)
        back = self.canvas.view(view)
        if not len(self.x):
            return np.array(back, copy=True)
        px, py, scale, _, gain, show = self._project(t)
        if self.gpu:
            try:
                return self.gpu.frame(back, np.nonzero(show)[0], px[show], py[show], scale[show], gain[show])
            except Exception as e:               # the card gave out mid-way (its memory?): the rest on the CPU
                self.gpu = None
                self.log(f"3D: the GPU stopped ({type(e).__name__}: {str(e)[:120]}), going on on the CPU")
        out = back.astype(np.float32)
        for i in np.nonzero(show)[0]:
            levels, cx, cy = self.sprites[i]
            _splat(out, levels, cx, cy, float(scale[i]), float(px[i]), float(py[i]), float(gain[i]))
        return np.clip(out + 0.5, 0, 255).astype(np.uint8)

    def release(self) -> None:
        """The video is made: the card's memory back."""
        if self.gpu:
            self.gpu.release()
            self.gpu = None

    def entries(self, step: float = 1 / 30) -> np.ndarray:
        """When each star comes into the frame (s; inf: never): its centre inside the video, faded in at least
        halfway. Going out, a star once in stays in."""
        W, H = self.size
        when = np.full(len(self.x), np.inf)
        for t in np.arange(0.0, self.tour.duration + step, step):
            px, py, _, alpha, _, show = self._project(float(t))
            inside = show & (alpha >= 0.5) & (px >= 0) & (px < W) & (py >= 0) & (py < H) & np.isinf(when)
            when[inside] = t
        return when

    def _project(self, t: float):
        """Where each star is at time t, in video px, and how it is drawn: (px, py, scale, alpha, gain, show)."""
        W, H = self.size
        view, z, L = self.camera(t)
        k0 = W / self.whole_w
        # (were the background's view slid back onto the photo near an edge, that is a turn of the camera: the same
        # shift for every star)
        sx0 = W / 2 - (view[0] - self.a[0] - L[0]) * k0 / (1 - z)
        sy0 = H / 2 - (view[1] - self.a[1] - L[1]) * k0 / (1 - z)
        u = self.u
        near = u > z + 1e-4
        m = np.where(near, u / np.where(near, u - z, 1.0), 0.0)
        px = sx0 + ((self.x - self.a[0]) * u - L[0]) / np.where(near, u - z, 1.0) * k0
        py = sy0 + ((self.y - self.a[1]) * u - L[1]) / np.where(near, u - z, 1.0) * k0
        scale = k0 * m ** SIZE_POWER
        alpha = 1.0 - np.clip((m - FADE_FROM) / (FADE_TO - FADE_FROM), 0.0, 1.0) ** 2
        gain = np.minimum(m, GAIN_CAP) ** 0.25 * alpha
        pad = 40 * np.maximum(scale, 1.0)
        show = near & (gain > 0.004) & (px > -pad) & (px < W + pad) & (py > -pad) & (py < H + pad)
        return px, py, scale, alpha, gain, show


def depths(d: np.ndarray, distance_ly: float | None) -> tuple[np.ndarray, bool]:
    """Each star's depth, the target at 1 (see Depth above), and whether they are compressed (a galaxy's field)."""
    compressed = not distance_ly or distance_ly > LINEAR_MAX_LY
    if not len(d):
        return d, compressed
    if compressed:
        lo, hi = np.percentile(d, 1), np.percentile(d, 99)
        span = math.log(max(hi / max(lo, 1.0), 1.0001))
        return LOG_NEAR + (LOG_FAR - LOG_NEAR) * np.clip(np.log(np.maximum(d, 1.0) / max(lo, 1.0)) / span, 0, 1), True
    return np.minimum(d / distance_ly, 4.0), False


class _Cuts:
    """The last image's stars cut out (Flight._cut), for its next video: the queue often makes several in a row (each
    language, each format) and the cut is the same, ~10 s of it. Known by what goes into it (the photo, the starless
    copy, the solve, Gaia's stars), so a re-saved image is cut again; let go of after KEEP_S unused (its sprites take
    hundreds of MB)."""
    KEEP_S = 600

    def __init__(self):
        self.lock = threading.Lock()
        self.key = self.value = self.timer = None

    def get(self, photo: Image.Image, starless: Image.Image, sol: dict, gaia: list[tuple], log=print) -> tuple:
        h = hashlib.blake2b(digest_size=16)
        for im in (photo, starless):
            h.update(repr((im.mode, im.size)).encode())
            h.update(np.ascontiguousarray(np.asarray(im)))
        h.update(json.dumps(sol, sort_keys=True, default=str).encode())
        h.update(np.asarray([r[:4] for r in gaia], np.float64).tobytes())
        key = h.hexdigest()
        with self.lock:
            value = self.value if key == self.key else None
        if value is None:
            value = Flight._cut(photo, starless, sol, gaia)
        else:
            log("3D: the stars as cut for the last video of this image")
        with self.lock:
            self.key, self.value = key, value
            if self.timer:
                self.timer.cancel()
            self.timer = threading.Timer(self.KEEP_S, self.clear)
            self.timer.daemon = True
            self.timer.start()
        return value

    def clear(self) -> None:
        with self.lock:
            self.key = self.value = None


_CUTS = _Cuts()


def _ring_medians(bins: np.ndarray, values: np.ndarray, use: np.ndarray, nbins: int) -> np.ndarray:
    """The median of each colour of values (h×w×3) over the pixels of each ring (bins: h×w, 0 … nbins − 1) that
    use, as np.median gives it (0 for an empty ring): one sort for all the rings, keyed by ring then value."""
    b = bins[use]
    v = values[use].astype(np.float64)
    prof = np.zeros((nbins, 3), np.float32)
    if not len(b):
        return prof
    s = np.sort(b[:, None] * 4096.0 + (v + 1024.0), axis=0) - (np.sort(b)[:, None] * 4096.0 + 1024.0)
    cnt = np.bincount(b, minlength=nbins)
    start = np.cumsum(cnt) - cnt
    k = np.nonzero(cnt)[0]
    prof[k] = (s[start[k] + (cnt[k] - 1) // 2] + s[start[k] + cnt[k] // 2]) / 2
    return prof


def _splat(out: np.ndarray, levels: list[np.ndarray], cx: float, cy: float, s: float, x: float, y: float,
           gain: float) -> None:
    """Add a star's sprite to the frame, its light's centre (cx, cy in the full-size sprite) at (x, y), s video
    px per photo px, from the level of the sprite nearest that size (sub-pixel placed, so a slow move glides)."""
    lv = 0
    while lv + 1 < len(levels) and s * 2 ** (lv + 1) <= 1.0:
        lv += 1
    p = levels[lv]
    f = 2 ** lv
    se = s * f                                   # video px per pixel of this level
    ccx, ccy = (cx + 0.5) / f - 0.5, (cy + 0.5) / f - 0.5
    h, w = p.shape[:2]
    ow, oh = int(math.ceil(w * se)) + 3, int(math.ceil(h * se)) + 3
    x0, y0 = int(math.floor(x - ccx * se)) - 1, int(math.floor(y - ccy * se)) - 1
    H, W = out.shape[:2]
    if x0 >= W or y0 >= H or x0 + ow <= 0 or y0 + oh <= 0:
        return
    M = np.float32([[se, 0, x - x0 - ccx * se], [0, se, y - y0 - ccy * se]])
    spr = cv2.warpAffine(p, M, (ow, oh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    fx0, fy0, fx1, fy1 = max(0, x0), max(0, y0), min(W, x0 + ow), min(H, y0 + oh)
    out[fy0:fy1, fx0:fx1] += spr[fy0 - y0:fy1 - y0, fx0 - x0:fx1 - x0] * gain

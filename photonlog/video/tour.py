"""The camera of a tour video: where it looks at every moment, and what is drawn over the photo then.

Nothing here touches pixels. A view is (cx, cy, w): the centre in full-resolution photo pixels and the
width of photo it shows (the height follows from the video's shape). The tour opens on the image's own
target one of two ways: close on it, pulling back to the whole photo ("pullback"), or on the whole photo,
diving into it ("dive"). Then it visits each stop (a ring drawn round it, its name tag), and comes back to
the whole photo with every ring and the title. Or no tour at all: one slow zoom into the target or out of it
("zoomin", "zoomout"; build_zoom), at a steady pace, ending on its name, with the stars faded out (or out and
back) on the way when there is a starless copy of the photo.

Between two views the camera follows van Wijk & Nuij's smooth zoom-and-pan path ("Smooth and efficient
zooming and panning", 2003; d3.interpolateZoom): a neighbour is a short hop across, a far one makes it
pull back just enough to see both and go in again. Zoom moves in log space, so every doubling takes as
long. A move from the whole photo straight in (its end already in sight) dives: quick at first, slower the
closer it gets, so the last stretch lingers on the stars; a move straight out to the whole photo is the same
played backwards. The opening pull-back is gentler than that: it lingers too, but builds up speed slowly and
eases into the whole photo, so the eye keeps its place. A hop from one stop to the next only glides.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

# never closer than 2 video px per photo px: deeper, a small galaxy is only mush
MAX_MAGNIFY = 2.0
# a dive into a star cluster goes on into its core: stars stay stars a little deeper than a galaxy's soft
# detail does (at 3× the denoising's worms show between them)
CLUSTER_MAGNIFY = 2.5
CLUSTER_FILL = 2.0       # the cluster's circle twice the frame's width: its core fills the frame
FILL = 0.40              # a stop's ring across this much of the width
MAIN_FILL = 0.95         # the opening close-up: the image's own target fills the frame (2× at most)
RHO = 1.25               # how far the camera pulls back on a long move (van Wijk's ρ; d3 uses √2)

INTRO_HOLD = 0.4         # s on the close-up before pulling back (still: the pull-back lingers anyway)
PULLBACK = 5.0           # s from the close-up to the whole photo
WHOLE_HOLD = 1.2         # s on the whole photo before the first stop
DIVE_HOLD = 1.0          # s on the whole photo before diving into the target
MAIN_HOLD = 2.2          # s on the target after the dive, drifting closer
DIVE_K = 3.2             # how fast a dive slows: its speed falls by e^-k from its peak to its end
DIVE_RAMP = 0.06         # the share of a dive spent getting up to speed
PULL_K, PULL_RAMP = 1.2, 0.3   # the opening pull-back's: a dive's shape, backwards and much softer (top speed
                               # 1.7× its average at 70% of the way, against a plain rise's 2.6× at 90%)
DIVE_MIN = 2.5           # a move dives when it zooms at least this much, its end in sight
# no tour at all: one slow zoom into the target, or out of it, and its name; "fly" is the zoom in made 3-D
# (the stars at their distances flying by, video/fly.py), "flyout" the zoom out made 3-D
ZOOMS = ("zoomin", "zoomout", "fly", "flyout")
OUTS = ("zoomout", "flyout")     # the slow zooms that start close and end on the whole photo
# the slow zooms that go in: they open on a filled frame and are already moving on the first one (a Reel is
# judged in its first second: no still, no whole photo small in a blurred margin)
ZOOMS_IN = ("zoomin", "fly")
# the slow zooms whose wide view is the photo cut to fill the video: those going in, and the fly-out (it ends on it)
FILLED = (*ZOOMS_IN, "flyout")
OPENINGS = ("pullback", "dive", *ZOOMS)
ZOOM_START = 1.0         # s still before a slow zoom out sets off (one going in is moving from the first frame)
ZOOM_SECONDS = 14.0      # s of the zoom itself
ZOOM_END = 4.5           # s after it, the name on
FLY_HOLD = 1.8           # the 3-D fly-in: s resting on the target, the name on, before the quick zoom out
FLY_BACK = 2.0           # s of that zoom out, back to the whole photo
FLY_REST = 1.4           # s resting on the photo at the end, to see it again
GLIDE_RAMP = 0.22        # the share of a slow zoom spent gathering speed (and as much losing it)
NAME_IN = 1.0            # s before a slow zoom comes to rest that its name starts fading in
WIDE_CENTRED = 1.3       # a slow zoom's wide view, fitted round the target, is at most this much wider than the whole view
FLY_MIN_ZOOM = 3.0       # the 3-D fly-in brings the target at least this much closer, unless told where to end
END_MIN_ZOOM = 1.5       # a slow zoom's end: at least this much closer than its start
END_MAX = 3.0            # and no closer than this many video px per photo px (1080 wide): past 2 it is soft
STARS = ("keep", "fade", "back")   # a slow zoom's stars: kept, faded out (the starless copy), or out and back
RING_DRAW = 0.55         # s for a ring to draw itself round
LABEL_IN = 0.35          # s after the ring starts, its tag fades in over LABEL_FADE
LABEL_FADE = 0.35
HOLD = 2.5               # s at a stop, by default
END_HOLD = 3.6           # s on the whole photo with the title
TITLE_FADE = 0.7
PUSH = 0.035             # how much closer the camera drifts during a hold, so it never stands still
VISITED_ALPHA = 0.32     # a ring once its stop is done


@dataclass
class Stop:
    key: str
    name: str
    line: str                     # "A spiral galaxy, 40 million light-years away"
    kind: str | None              # icon: galaxy, cluster, nebula, star
    x: float                      # photo px
    y: float
    r: float                      # photo px (0: a star, ringed by its brightness)
    mag: float | None = None
    hold: float = HOLD
    mode: str = "auto"            # auto | zoom | ring
    main: bool = False
    # filled in by build_tour
    view: tuple[float, float, float] | None = None
    arrive: float = 0.0
    leave: float = 0.0
    zoomed: bool = True           # False: too small to zoom to, the camera stops wider and rings it


@dataclass
class Segment:
    t0: float
    t1: float
    a: tuple[float, float, float]
    b: tuple[float, float, float]
    kind: str                     # "hold" (drifting closer) | "still" | "move"
    path: object = None
    free: bool = False            # the end: placed for the title, not held to the photo's edges
    ease: str = "smooth"          # a move's pace: smooth | dive (straight in) | rise (straight out)


@dataclass
class Tour:
    size: tuple[int, int]         # the video's width and height in px
    photo: tuple[int, int]        # the photo's
    whole: tuple[float, float, float]
    main: Stop | None
    stops: list[Stop]
    segments: list[Segment] = field(default_factory=list)
    duration: float = 0.0
    title_at: float = 0.0         # when the end title starts fading in
    end_at: float = 0.0           # when the camera is back on the whole photo
    max_w: float = 0.0            # the widest view: the whole photo inside the video
    zoom: tuple[float, float] | None = None    # a slow zoom's start and end (s); None for a tour
    back: tuple[float, float] | None = None    # the 3-D fly-in's quick zoom out at the end (s); None: none

    def starless(self, t: float, stars: str) -> float:
        """How far a slow zoom has crossed to the starless copy at t (0: all stars, 1: none): "fade" takes
        them away through the middle of the zoom, "back" takes them away and brings them back before it rests."""
        if stars not in ("fade", "back") or self.zoom is None:
            return 0.0
        t0, t1 = self.zoom
        p = (t - t0) / (t1 - t0)
        if stars == "fade":
            return smoother((p - 0.2) / 0.45)
        return smoother((p - 0.12) / 0.33) * (1.0 - smoother((p - 0.7) / 0.3))

    # --- the camera ---------------------------------------------------------------------------

    def camera(self, t: float) -> tuple[float, float, float]:
        seg = self.segments[-1]
        for s in self.segments:
            if t < s.t1:
                seg = s
                break
        p = min(max((t - seg.t0) / max(seg.t1 - seg.t0, 1e-9), 0.0), 1.0)
        clamp = self._limit if seg.free else self._clamp
        if seg.kind == "still":
            return clamp(seg.a)
        if seg.kind == "hold":
            cx, cy, w = seg.a
            return clamp((cx, cy, w * (1 - PUSH * smoother(p))))
        return clamp(seg.path(EASES[seg.ease](p)))

    def _limit(self, v: tuple[float, float, float]) -> tuple[float, float, float]:
        return v[0], v[1], min(v[2], self.max_w)

    def views(self, n: int = 24):
        """Every view the camera passes through, sampled: what the canvas has to cover."""
        for s in self.segments:
            for i in range(n + 1):
                yield self.camera(s.t0 + (s.t1 - s.t0) * i / n * 0.999999)

    def _clamp(self, v: tuple[float, float, float]) -> tuple[float, float, float]:
        """Keep a close view on the photo: no blurred margin shows unless the view is wider than the photo
        (continuous: at exactly the photo's width the only place left is its middle)."""
        cx, cy, w = v
        W, H = self.size
        sw, sh = self.photo
        w = min(w, self.max_w)                  # a long move pulls back no further than the whole photo
        h = w * H / W
        cx = _clamp_axis(cx, w, sw)
        cy = _clamp_axis(cy, h, sh)
        return cx, cy, w

    # --- what is drawn ----------------------------------------------------------------------------

    def overlays(self, t: float) -> dict:
        """The rings and tags at time t: rings [{stop, draw (0..1 of the circle), alpha}], tags [{stop,
        alpha}] and the title's alpha."""
        rings, tags = [], []
        ending = t >= self.end_at
        for s in self.stops:
            start = s.arrive - 0.12
            if t < start:
                continue
            draw = min(1.0, (t - start) / RING_DRAW)
            if t < s.leave:
                alpha = 1.0
            else:                                   # fading to a visited ring as the camera moves on
                alpha = 1.0 - (1.0 - VISITED_ALPHA) * smoother(min(1.0, (t - s.leave) / 0.6))
            if ending:                              # all of them back up for the last view
                alpha = max(alpha, VISITED_ALPHA + (0.85 - VISITED_ALPHA) * smoother(min(1.0, (t - self.end_at) / 0.6)))
            rings.append({"stop": s, "draw": draw, "alpha": alpha})
            tag_in = smoother(min(1.0, max(0.0, (t - start - LABEL_IN) / LABEL_FADE)))
            tag_out = smoother(min(1.0, max(0.0, (s.leave - t) / LABEL_FADE)))
            if tag_in * tag_out > 0:
                tags.append({"stop": s, "alpha": tag_in * tag_out})
        if ending and self.main is not None:
            a = smoother(min(1.0, (t - self.end_at) / 0.6)) * 0.95
            rings.append({"stop": self.main, "draw": smoother(min(1.0, (t - self.end_at) / RING_DRAW)), "alpha": a})
        title = smoother(min(1.0, max(0.0, (t - self.title_at) / TITLE_FADE)))
        if self.back:                               # the name leaves as the camera backs away: the photo, clear
            title *= 1.0 - smoother(min(1.0, max(0.0, (t - self.back[0]) / 0.7)))
        return {"rings": rings, "tags": tags, "title": title}


def _clamp_axis(c: float, view: float, side: float) -> float:
    if view <= side:
        return min(max(c, view / 2), side - view / 2)
    return side / 2


def smoother(p: float) -> float:
    """Ken Perlin's smootherstep: starts and stops with no jolt."""
    p = min(max(p, 0.0), 1.0)
    return p * p * p * (p * (p * 6 - 15) + 10)


def _dive_raw(p: float, k: float = DIVE_K, ramp: float = DIVE_RAMP) -> float:
    c = 1 / ramp
    ek = math.exp(-k)
    # the integral of speed (1 - e^-ct)(e^-kt - e^-k): up to speed in a blink, then slowing all the way to rest
    return (1 - math.exp(-k * p)) / k - (1 - math.exp(-(k + c) * p)) / (k + c) - ek * (p - (1 - math.exp(-c * p)) / c)


def dive(p: float) -> float:
    """A zoom straight in: quick at first, slower and slower the closer it gets, at rest at the end."""
    p = min(max(p, 0.0), 1.0)
    return _dive_raw(p) / _dive_raw(1.0)


def rise(p: float) -> float:
    """A zoom straight out: a dive backwards, lingering close before it speeds away."""
    return 1.0 - dive(1.0 - p)


def pull(p: float) -> float:
    """The opening pull-back: lingers close, gathers speed gradually, eases into the whole photo."""
    q = min(max(1.0 - p, 0.0), 1.0)
    return 1.0 - _dive_raw(q, PULL_K, PULL_RAMP) / _dive_raw(1.0, PULL_K, PULL_RAMP)


def glide(p: float, ramp: float = GLIDE_RAMP, ramp_in: float | None = None) -> float:
    """A slow zoom's pace: gathers speed gently, keeps it steady (the same every doubling) and comes to rest
    as gently: a cosine ramp at each end. ramp_in 0: already at its steady speed at the start."""
    p = min(max(p, 0.0), 1.0)
    ri = ramp if ramp_in is None else ramp_in

    def up(q, r):                                # the distance covered by q into a ramp r long of speed (1 - cos) / 2
        return q / 2 - r / (2 * math.pi) * math.sin(math.pi * q / r)
    if p < ri:
        d = up(p, ri)
    elif p > 1 - ramp:
        d = (1 - ri / 2 - ramp / 2) - up(1 - p, ramp)
    else:
        d = ri / 2 + (p - ri)
    return d / (1 - ri / 2 - ramp / 2)


def cruise(p: float) -> float:
    """A slow zoom that is moving on its first frame: a glide with no ramp up, coming to rest as gently."""
    return glide(p, ramp_in=0.0)


EASES = {"smooth": smoother, "dive": dive, "rise": rise, "pull": pull, "glide": glide, "cruise": cruise}


def move_ease(a: tuple[float, float, float], b: tuple[float, float, float]) -> str:
    """dive when b is well inside a's view (a zoom straight in), rise for the reverse, else smooth."""
    d = math.dist(a[:2], b[:2])
    if b[2] * DIVE_MIN <= a[2] and d < a[2] / 2:
        return "dive"
    if a[2] * DIVE_MIN <= b[2] and d < b[2] / 2:
        return "rise"
    return "smooth"


def zoom_path(a: tuple[float, float, float], b: tuple[float, float, float], rho: float = RHO):
    """van Wijk & Nuij's path from view a to view b: (f(s) for s in 0..1, its length S in log-zoom units)."""
    ux0, uy0, w0 = a
    ux1, uy1, w1 = b
    dx, dy = ux1 - ux0, uy1 - uy0
    d2 = dx * dx + dy * dy
    d1 = math.sqrt(d2)
    if d1 < 1e-6 * max(w0, w1):
        S = math.log(w1 / w0) / rho

        def f(s: float):
            return ux0 + s * dx, uy0 + s * dy, w0 * math.exp(rho * s * S)
        return f, abs(S)
    rho2, rho4 = rho * rho, rho ** 4
    b0 = (w1 * w1 - w0 * w0 + rho4 * d2) / (2 * w0 * rho2 * d1)
    b1 = (w1 * w1 - w0 * w0 - rho4 * d2) / (2 * w1 * rho2 * d1)
    r0 = math.log(math.sqrt(b0 * b0 + 1) - b0)
    r1 = math.log(math.sqrt(b1 * b1 + 1) - b1)
    S = (r1 - r0) / rho
    cosh_r0, sinh_r0 = math.cosh(r0), math.sinh(r0)

    def f(s: float):
        u = w0 / (rho2 * d1) * (cosh_r0 * math.tanh(rho * s * S + r0) - sinh_r0)
        return ux0 + u * dx, uy0 + u * dy, w0 * cosh_r0 / math.cosh(rho * s * S + r0)
    return f, abs(S)


def move_seconds(S: float) -> float:
    """How long a move of path length S takes: short hops quick, long pull-backs unhurried."""
    return min(3.6, max(1.4, 0.9 + 0.62 * S))


# --- views -------------------------------------------------------------------------------------

def whole_view(size: tuple[int, int], photo: tuple[int, int], cover_ok: float = 0.92) -> tuple[float, float, float]:
    """The whole photo: inside the video (a blurred copy round it), or filling it when that loses at most
    8% of the photo (M13's 0.55 tall frame in a 9:16 Reel)."""
    W, H = size
    sw, sh = photo
    contain = max(sw, sh * W / H)
    cover = min(sw, sh * W / H)
    shown = (cover * cover * H / W) / (sw * sh)         # the share of the photo a cover fit keeps
    return sw / 2, sh / 2, cover if shown >= cover_ok else contain


def stop_view(s: Stop, size: tuple[int, int], whole: tuple[float, float, float]) -> tuple[tuple[float, float, float], bool]:
    """Where the camera stops for s, and whether that is a zoom onto it (False: it is too small and is
    ringed from as close as the photo's pixels allow)."""
    W, _ = size
    w_min = W / MAX_MAGNIFY
    w_whole = whole[2]
    if s.main:
        # a target as big as the photo (the Pleiades, M31) opens on its middle, so there is still a pull-back
        want = min(2 * s.r / MAIN_FILL, w_whole * 0.42) if s.r else w_whole * 0.3
    elif not s.r:                                        # a star: what's round it matters more
        want = max(w_min * 1.6, w_whole * 0.32)
    elif s.mode == "ring":                               # ringed, with plenty of sky round it
        want = max(2 * s.r / 0.14, w_whole * 0.45)
    else:
        want = 2 * s.r / FILL
    w = min(max(want, w_min), w_whole)
    zoomed = s.mode != "ring" and bool(s.r) and want >= w_min
    if s.mode == "zoom" and s.r:
        zoomed = True
    return (s.x, s.y, w), zoomed


def dive_view(s: Stop, size: tuple[int, int], whole: tuple[float, float, float]) -> tuple[float, float, float]:
    """Where a dive into the image's own target ends: a star cluster's core, as deep as CLUSTER_MAGNIFY;
    anything else where the close-up opening would start."""
    if s.kind == "cluster" and s.r:
        W, _ = size
        return s.x, s.y, min(max(2 * s.r / CLUSTER_FILL, W / CLUSTER_MAGNIFY), whole[2])
    return stop_view(s, size, whole)[0]


def dive_seconds(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    """A dive's length by how many times it zooms: 4.5 s for 4×, 5.5 s for 9× (M13 into its core)."""
    return min(6.0, max(4.0, 2.6 + 0.9 * math.log2(max(a[2] / b[2], 1.0))))


# --- the order of the stops ------------------------------------------------------------------

def auto_order(start: tuple[float, float], stops: list[Stop]) -> list[Stop]:
    """Nearest first from the start, then 2-opt until no two legs cross: a path that doesn't zigzag."""
    left, path, at = list(stops), [], start
    while left:
        nxt = min(left, key=lambda s: (s.x - at[0]) ** 2 + (s.y - at[1]) ** 2)
        path.append(nxt)
        left.remove(nxt)
        at = (nxt.x, nxt.y)
    pts = [start] + [(s.x, s.y) for s in path]

    def d(i, j):
        return math.dist(pts[i], pts[j])
    better = True
    while better:
        better = False
        for i in range(0, len(pts) - 2):
            for j in range(i + 2, len(pts) - 1 + 1):
                # reverse pts[i+1..j]; the path is open at its end
                old = d(i, i + 1) + (d(j, j + 1) if j + 1 < len(pts) else 0)
                new = d(i, j) + (d(i + 1, j + 1) if j + 1 < len(pts) else 0)
                if new < old - 1e-6:
                    pts[i + 1:j + 1] = reversed(pts[i + 1:j + 1])
                    path[i:j] = reversed(path[i:j])
                    better = True
    return path


# --- the timeline ------------------------------------------------------------------------------

def build_tour(size: tuple[int, int], photo: tuple[int, int], main: Stop | None, stops: list[Stop],
               end_band: tuple[float, float] | None = None, opening: str = "pullback", end: float | None = None) -> Tour:
    """end_band: the video px (top, bottom) the rings must fit in at the end, above the title. opening:
    "pullback" starts close on the target and pulls back to the whole photo; "dive" starts on the whole
    photo and dives into the target, going on from there to the first stop; "zoomin" and "zoomout" are no
    tour (see build_zoom)."""
    if opening in ZOOMS:
        return build_zoom(size, photo, main, opening, end)
    whole = whole_view(size, photo)
    tour = Tour(size=size, photo=photo, whole=whole, main=main, stops=stops,
                max_w=whole_view(size, photo, cover_ok=2.0)[2])
    segs: list[Segment] = []
    t = 0.0

    def hold(v, secs, push=True):
        nonlocal t
        segs.append(Segment(t, t + secs, v, v, "hold" if push else "still"))
        t += secs
        return (v[0], v[1], v[2] * (1 - PUSH)) if push else v      # where the drift leaves the camera

    def move(a, b, secs=None, free=False, wide=False, ease=None):
        """wide: a move to or from the whole photo, which may dive or rise; ease: its pace, said outright."""
        nonlocal t
        a, b = tour._clamp(a), (b if free else tour._clamp(b))
        f, S = zoom_path(a, b)
        ease = ease or (move_ease(a, b) if wide else "smooth")
        # a dive's slow last stretch needs the time: a third longer than a glide of the same length
        secs = secs or (min(4.6, move_seconds(S) * 1.35) if ease != "smooth" else move_seconds(S))
        segs.append(Segment(t, t + secs, a, b, "move", f, free, ease))
        t += secs

    if main is not None:
        main.view, _ = stop_view(main, size, whole)
    if main is not None and opening == "dive":
        at = hold(whole, DIVE_HOLD, push=False)
        main.view = dive_view(main, size, whole)
        move(at, main.view, dive_seconds(at, tour._clamp(main.view)), wide=True)
        at = hold(tour._clamp(main.view), MAIN_HOLD)
    else:
        if main is not None:
            at = hold(tour._clamp(main.view), INTRO_HOLD, push=False)
            move(at, whole, PULLBACK, ease="pull")
        at = hold(whole, WHOLE_HOLD)
    for i, s in enumerate(stops):
        s.view, s.zoomed = stop_view(s, size, whole)
        move(at, s.view, wide=i == 0 and not (main is not None and opening == "dive"))
        s.arrive = t
        at = hold(tour._clamp(s.view), s.hold)
        s.leave = t
    # back to the whole photo, every ring in it and clear of the title
    end = end_view(tour, end_band) if end_band else whole
    move(at, end, free=bool(end_band), wide=True)
    tour.end_at = t
    tour.title_at = t + 0.25
    segs.append(Segment(t, t + END_HOLD, end, end, "hold", free=bool(end_band)))
    t += END_HOLD
    tour.max_w = max(tour.max_w, end[2])
    tour.segments, tour.duration = segs, t
    return tour


def fill_view(size: tuple[int, int], photo: tuple[int, int], at: tuple[float, float]) -> tuple[float, float, float]:
    """The photo cut to the video's shape, filling it (no blurred margin), as near centred on at as its edges allow."""
    W, H = size
    sw, sh = photo
    w = min(sw, sh * W / H)
    return _clamp_axis(at[0], w, sw), _clamp_axis(at[1], w * H / W, sh), w


def zoom_views(size: tuple[int, int], photo: tuple[int, int], main: Stop | None, opening: str = "zoomin",
               end: float | None = None) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """A slow zoom's wide and close views. The close one is centred on the target; the wide one too for a zoom
    out, while one going in starts on the photo cut to fill the video (fill_view), and the fly-out ends on it.
    end: how close it gets, as
    video px per photo px of the 1080 px wide video (1: the photo's own pixels, sharp; 2: each one twice as big,
    soft); None: as deep as a dive goes (the 3-D fly-in: the target at least FLY_MIN_ZOOM× closer than the whole
    photo)."""
    whole = whole_view(size, photo)
    if main is not None:
        main.view = dive_view(main, size, whole)
        cx, cy, w = main.view
    else:
        cx, cy, w = photo[0] / 2, photo[1] / 2, whole[2] * 0.3
    ex, ey = max(cx, photo[0] - cx), max(cy, photo[1] - cy)        # the photo's farthest edges from the target
    full = (cx, cy, min(whole_view(size, (2 * ex, 2 * ey))[2], whole[2] * WIDE_CENTRED))
    if end:
        w = size[0] / end
    elif opening in ("fly", "flyout"):
        w = max(min(w, full[2] / FLY_MIN_ZOOM), size[0] / CLUSTER_MAGNIFY)
    wide = fill_view(size, photo, (cx, cy)) if opening in FILLED else full
    return wide, (cx, cy, min(w, wide[2] / END_MIN_ZOOM))


def end_range(size: tuple[int, int], photo: tuple[int, int], main: Stop | None, opening: str = "zoomin") -> dict:
    """What a slow zoom's end may be (video px per photo px, 1080 wide): {min, max, default}."""
    wide, close = zoom_views(size, photo, main, opening)
    lo = size[0] / wide[2] * END_MIN_ZOOM
    return {"min": round(lo, 3), "max": round(max(END_MAX, lo), 3), "default": round(size[0] / close[2], 3)}


def build_zoom(size: tuple[int, int], photo: tuple[int, int], main: Stop | None, opening: str = "zoomin",
               end: float | None = None) -> Tour:
    """One slow zoom and nothing else: from the whole photo into the target ("zoomin", as deep as a dive goes,
    or as close as end says: see zoom_views), or out of it to the whole photo ("zoomout"), at a steady pace with
    soft ends; then it rests on the name (drifting on a little closer, when it went in). No stops, no rings.

    A zoom out ends centred on the target: its wide view is the whole photo fitted round the target instead of
    round its middle (a wider blurred margin on one side; at most WIDE_CENTRED times the plain whole view, past
    that the far edge is cut). Kept off the photo's edges, as a tour's views are, it would slide sideways as it
    widens: a lurch. A zoom in starts on the photo filling the video, moving from the first frame, and drifts
    onto the target as it closes in (one steady path, worked out once: no clamping on the way); the 3-D fly-out
    is that path backwards, ending on the photo filling the video."""
    whole = whole_view(size, photo)
    tour = Tour(size=size, photo=photo, whole=whole, main=main, stops=[],
                max_w=whole_view(size, photo, cover_ok=2.0)[2])
    wide, close = zoom_views(size, photo, main, opening, end)
    tour.max_w = max(tour.max_w, wide[2])
    a, b = (close, wide) if opening in OUTS else (wide, close)
    f, _ = zoom_path(a, b)
    going_in = opening in ZOOMS_IN
    t0 = 0.0 if going_in else ZOOM_START
    t1 = t0 + ZOOM_SECONDS
    tour.segments = [*([] if going_in else [Segment(0.0, t0, a, a, "still", free=True)]),
                     Segment(t0, t1, a, b, "move", f, free=True, ease="cruise" if going_in else "glide"),
                     Segment(t1, t1 + ZOOM_END, b, b, "still" if opening in OUTS else "hold", free=True)]
    tour.zoom = (t0, t1)
    tour.title_at = t1 - NAME_IN
    tour.duration = t1 + ZOOM_END
    if opening == "fly":                       # the 3-D fly-in ends on a quick zoom out, to see the photo again
        tb0 = t1 + FLY_HOLD
        tour.back = (tb0, tb0 + FLY_BACK)
        tour.segments = [*tour.segments[:-1], Segment(t1, tb0, b, b, "hold", free=True),
                         Segment(tb0, tour.back[1] + FLY_REST, wide, wide, "still", free=True)]
        tour.duration = tour.back[1] + FLY_REST
    tour.end_at = tour.duration + 1.0          # never: the end's rings are a tour's
    return tour


def without_back(tour: Tour) -> None:
    """The 3-D fly-in without its quick zoom out at the end: it stops resting on the target, the name on, for the 3-D
    orbit (video/orbit.py) to back out of it."""
    if tour.back:
        tour.duration = tour.back[0]
        tour.back = None
        tour.segments = tour.segments[:-1]
        tour.end_at = tour.duration + 1.0


def end_view(tour: Tour, band: tuple[float, float]) -> tuple[float, float, float]:
    """The last view: as much of the photo as the whole view shows, moved (and made smaller if it must)
    so every ring sits between band's top and bottom, above the title."""
    W, H = tour.size
    sw, sh = tour.photo
    top, bottom = band
    pad = 0.04 * W
    # (a target filling the photo gets no ring, so it doesn't need to fit)
    big = tour.main is not None and 2 * tour.main.r > 0.5 * tour.whole[2]
    pts = [s for s in [None if big else tour.main, *tour.stops] if s is not None]
    if not pts:
        return tour.whole
    rr = [max(s.r * 1.15, 0.0) for s in pts]
    bx0, bx1 = min(s.x - r for s, r in zip(pts, rr)), max(s.x + r for s, r in zip(pts, rr))
    by0, by1 = min(s.y - r for s, r in zip(pts, rr)), max(s.y + r for s, r in zip(pts, rr))
    k = W / tour.whole[2]
    k = min(k, (W - 2 * pad) / max(bx1 - bx0, 1.0), (bottom - top - 2 * pad) / max(by1 - by0, 1.0))
    w = W / k
    # the photo where the whole view has it, then slid just enough for the rings to land in the band
    cx, cy = tour._clamp((sw / 2, sh / 2, w))[:2] if w <= tour.max_w else (sw / 2, sh / 2)
    lo = by1 - (bottom - pad - H / 2) / k            # the least cy that keeps the lowest ring above the band's foot
    hi = by0 - (top + pad - H / 2) / k               # the most that keeps the highest one under its top
    cy = min(max(cy, lo), hi) if lo <= hi else (lo + hi) / 2
    lo_x, hi_x = bx1 - (W - pad - W / 2) / k, bx0 - (pad - W / 2) / k
    cx = min(max(cx, lo_x), hi_x) if lo_x <= hi_x else (lo_x + hi_x) / 2
    return cx, cy, w

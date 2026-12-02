"""The asteroid video's last part (video/asteroid.py): where the asteroids of the photo were in the Solar System.

It starts on the video's last view of the photo, the patch of sky round the asteroid's path with its gold ring at
the end, as a card in space: square to the line of sight, at the asteroid's distance, as wide as the patch is there
(about as far as the asteroid went in those hours). Seen face on it is the frame exactly. Over it the asteroid's real
way round the Sun from the first sub to the last (JPL's orbit) draws itself in gold, ending on the ring: not along the
line on the photo, which is how it moved as seen from the Earth, itself going round the Sun at 30 km/s (near
opposition the Earth overtakes it and it seems to go backwards). A photo stacked mirrored is the sky as seen from
behind: the camera starts behind the card then, and first swings half round it to the Earth's side (and back behind
it at the end), where the photo reads mirrored, as the sky is. Then the camera backs away, a true 3-D camera: first
the card turns about its middle till the ecliptic's north is up (a Seestar photo can be any way round), then the
camera rises above the planets' plane like a turntable's, the horizon level, the card going flat and fading, the orbit through the ring, until it looks down on it all from above, then
turns slowly round the Sun and dips lower and back (so the asteroid's orbit is seen tilted against the Earth's):
the planets' orbits out to Jupiter, the main belt (library/orbits.py: every asteroid brighter than
H 14, about 25,000) as a faint dust, and each asteroid the image's subs caught with its orbit in gold. Night by night,
a date counting from the first to the last and the Earth moving along its orbit, a gold line of sight joins each
asteroid, where it was the night the subs caught it (how far, in km and in light-minutes), and the Earth (from the
asteroid back to the Earth for the one the camera came from, from the Earth out for the others), then runs on,
dashed, towards the target, so much farther along the same line. Last the camera dives back into the ring and the
card comes back face on, the path view as it was.

The plane is seen from above at an angle, turned so the line of sight runs up the frame. An asteroid stands where the
subs saw it, SkyBoT's distance along the line from the Earth; its orbit (JPL's elements) passes through that point to
well under a pixel. The planets come from JPL's approximate elements (Standish), as in the Solar System view
(web/static/solar.js).
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta

import cv2
import numpy as np

from ..cards import i18n, words
from .hrclean import COUNT_PX, CREDIT_PX, INK, INK_2, INK_3, M, draw_line, lay, text_sprite, u8

D2R = math.pi / 180
OBL = 23.4392911 * D2R        # the obliquity of the ecliptic at J2000
J2000 = 2451545.0
GOLD = (255, 206, 110)
GOLD_INK = (*GOLD, 255)
EARTH_RGB = (111, 159, 196)
ORBIT_RGB = np.array((140, 153, 166), np.float32)
BELT_RGB = np.array((0.78, 0.80, 0.84), np.float32)
# [a, da, e, de, I, dI, L, dL, ϖ, dϖ, Ω, dΩ] at J2000 and per Julian century; colour, dot radius (1080 px wide units)
PLANETS = {
    "mercury": ((167, 162, 154), 4.0, [0.38709927, 0.00000037, 0.20563593, 0.00001906, 7.00497902, -0.00594749, 252.25032350, 149472.67411175, 77.45779628, 0.16047689, 48.33076593, -0.12534081]),
    "venus": ((217, 192, 138), 4.5, [0.72333566, 0.00000390, 0.00677672, -0.00004107, 3.39467605, -0.00078890, 181.97909950, 58517.81538729, 131.60246718, 0.00268329, 76.67984255, -0.27769418]),
    "earth": (EARTH_RGB, 7.0, [1.00000261, 0.00000562, 0.01671123, -0.00004392, -0.00001531, -0.01294668, 100.46457166, 35999.37244981, 102.93768193, 0.32327364, 0, 0]),
    "mars": ((196, 123, 85), 5.5, [1.52371034, 0.00001847, 0.09339410, 0.00007882, 1.84969142, -0.00813131, -4.55343205, 19140.30268499, -23.94362959, 0.44441088, 49.55953891, -0.29257343]),
    "jupiter": ((201, 167, 124), 9.0, [5.20288700, -0.00011607, 0.04838624, -0.00013253, 1.30439695, -0.00183714, 34.39644051, 3034.74612775, 14.72847983, 0.21252668, 100.47390909, 0.20469106]),
}
UP = 80               # degrees: the way up the frame the line of sight runs (90: straight up)
ELEV = 58             # degrees the plane is seen from above it (90: face on)
TAN = 0.05            # tan of half the camera's width of view: so narrow, the view from above is all but flat
TURN_BY = 0.7         # the camera's rise done by this share of the pull back,
ROLL_BY = 0.3         # and the card turned to the ecliptic's north up by this share, before most of the rise
FLIP_AT, FLIP_IN = 0.3, 1.6      # a mirrored photo: the swing round the card from behind it to the Earth's side
YAW, DIP = 40, 28     # degrees: from above, the camera goes this far round the Sun and this much lower, and back
DASH_ROOM = 140       # px at least between an asteroid and the words, for its dashed line to the target
S_MAX = 260           # px an AU at most (1080 px wide units), when everything is close to the Earth
BELT_GAIN = 340       # a belt asteroid's light (H 9 or brighter; fainter ones down to 0.45 of it)
DASH, GAP = 16, 10    # px of the dashed line to the target, and between the dashes
ARROW_ROOM = 150      # px under the words the dashes stop short of, the target's name between

# the timeline, in seconds from the part's start
ARC_AT, ARC_IN = 0.3, 1.2   # the real way round the Sun drawing itself over the card
PULL_AT = 2.2         # the camera backing away from the card and turning,
IN = 4.2              # this long, to the view from above
WORDS_AT, WORDS_IN = PULL_AT + IN * 0.55, 0.8
LINE_AT = PULL_AT + IN + 0.2     # the first night's line of sight
LINE_IN = 1.0         # a line growing from the Earth to the asteroid
DASH_IN = 0.9         # then on to the target
NEXT = 2.8            # s from one night's line to the next (the date and the Earth moving on between them)
HOLD = 3.4            # the view from above, turning
OUT = 2.5             # back to the card, face on


def seconds(n: int, mirrored: bool = False) -> float:
    """How long the part runs with n asteroids (a mirrored photo: the swing round the card there and back too)."""
    return _flip_time(mirrored) * 2 + LINE_AT + NEXT * (max(n, 1) - 1) + LINE_IN + DASH_IN + HOLD + OUT


def _flip_time(mirrored: bool) -> float:
    return FLIP_AT + FLIP_IN if mirrored else 0.0


def mirrored(sol: dict) -> bool:
    """Whether a plate-solved photo is the sky mirrored (stacked flipped): its right, up and the way it looks the
    wrong way round."""
    from ..library import platesolve

    w, h = sol["width"], sol["height"]

    def u(x, y):
        ra, dec = platesolve.image_to_sky(sol, x, y)
        return eq_to_ecl(float(np.ravel(ra)[0]), float(np.ravel(dec)[0]))
    return bool(np.cross(u(w, h / 2) - u(0, h / 2), u(w / 2, 0) - u(w / 2, h)) @ u(w / 2, h / 2) > 0)


def _ease(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


# --- orbits ---------------------------------------------------------------------------------------------------------

def _planet(q: list, jd: float) -> dict:
    T = (jd - J2000) / 36525
    at = lambda k: q[k] + q[k + 1] * T      # noqa: E731
    a, e, i, L, wbar, om = at(0), at(2), at(4), at(6), at(8), at(10)
    return {"a": a, "e": e, "i": i, "om": om, "w": wbar - om, "ma": L - wbar}


def _moved(el: dict, jd: float) -> dict:
    """JPL's elements at their epoch, moved on to jd (two-body motion)."""
    return {**el, "ma": el["ma"] + 0.9856076686 / el["a"] ** 1.5 * (jd - el["epoch"])}


def _ecc(M, e):
    M = np.mod(M + np.pi, 2 * np.pi) - np.pi
    E = M + e * np.sin(M)
    for _ in range(12):
        E = E - (E - e * np.sin(E) - M) / (1 - e * np.cos(E))
    return E


def _xyz(a, e, i, om, w, E) -> np.ndarray:
    """Heliocentric ecliptic x, y, z (AU) at eccentric anomaly E (arrays welcome): (..., 3)."""
    O, w, I = np.multiply(om, D2R), np.multiply(w, D2R), np.multiply(i, D2R)
    cO, sO, cw, sw, cI, sI = np.cos(O), np.sin(O), np.cos(w), np.sin(w), np.cos(I), np.sin(I)
    P = (cO * cw - sO * sw * cI, sO * cw + cO * sw * cI, sw * sI)
    Q = (-cO * sw - sO * cw * cI, -sO * sw + cO * cw * cI, cw * sI)
    xv, yv = a * (np.cos(E) - e), a * np.sqrt(1 - e * e) * np.sin(E)
    return np.stack([P[k] * xv + Q[k] * yv for k in range(3)], -1)


def _at(el: dict) -> np.ndarray:
    return _xyz(el["a"], el["e"], el["i"], el["om"], el["w"], _ecc(el["ma"] * D2R, el["e"]))


def _ring(el: dict, n: int = 720) -> np.ndarray:
    return _xyz(el["a"], el["e"], el["i"], el["om"], el["w"], np.linspace(0, 2 * np.pi, n))


def _earth(jd: float) -> np.ndarray:
    return _at(_planet(PLANETS["earth"][2], jd))


def eq_to_ecl(ra: float, dec: float) -> np.ndarray:
    """A unit vector (ecliptic) towards an equatorial RA/Dec (degrees)."""
    r, d = ra * D2R, dec * D2R
    x, y, z = math.cos(d) * math.cos(r), math.cos(d) * math.sin(r), math.sin(d)
    return np.array([x, y * math.cos(OBL) + z * math.sin(OBL), -y * math.sin(OBL) + z * math.cos(OBL)])


def bodies(seen: list[tuple[dict, dict]]) -> list[dict]:
    """The asteroids to show, from asteroids.seen_of_image: where each was (heliocentric, AU) at the middle of its
    night's subs, the Earth then, and its orbit's elements (None when JPL can't be asked)."""
    from ..library import asteroids, orbits

    out = []
    for o, kept in seen:
        mids = sorted(datetime.fromisoformat(f["mid"]) for f in kept["frames"])
        t = mids[len(mids) // 2]
        ra, dec, dg = asteroids.geocentric(o, t)
        jd = asteroids.julian(t)
        earth = _earth(jd)
        el = (orbits.elements(o.get("number"), o["name"]) or {}).get("elements")
        out.append({"name": f"({o['number']}) {o['name']}" if o.get("number") else o["name"],
                    "night": date.fromisoformat(kept["night"]), "jd": jd, "dg": dg, "earth": earth,
                    "pos": earth + dg * eq_to_ecl(ra, dec), "el": el})
    return sorted(out, key=lambda b: b["jd"])


# --- the scene ------------------------------------------------------------------------------------------------------

class Scene:
    """The part, frame by frame: frame(t) with t from its start.

    card: the view it starts from and ends on, the asteroid's path on the photo: {"image": the frame (uint8 RGB),
    "sky": video px -> (RA, Dec), "ring": (x, y) where the asteroid is at the last sub, "first": (x, y) at the first,
    "jd": (first sub, last sub), "dg": its distance from the Earth at the last sub (AU)}. dive: which of `found` that
    asteroid is."""

    def __init__(self, found: list[dict], pointing: tuple[float, float], target: str, distance_ly: float | None,
                 size: tuple[int, int], s: float, top: float, bottom: float, lang: str, card: dict, dive: int = 0):
        from ..library import orbits

        self.b, self.W, self.H, self.s, self.lang, self.dive = found, size[0], size[1], s, lang, dive
        gl = lambda k, **kw: i18n.gl(k, lang, **kw)      # noqa: E731
        n = len(found)
        self.u = eq_to_ecl(*pointing)
        self.spin = UP * D2R - math.atan2(self.u[1], self.u[0])
        self.jd0, self.jd1 = found[0]["jd"], found[-1]["jd"]
        self.lines = []                                        # (set with the card: later for a mirrored photo)
        self.n = n

        # the words, top to bottom
        head = gl("ast_caught") if n == 1 else gl(f"sol_caught_{n}") if n <= 3 else gl("sol_caught_n", n=n)
        self.head = self._fit(head, "semibold", INK, 58)
        self.while_ = self._fit(gl("ast_while", target=i18n.the_name(target, lang)), "medium", INK, 38)
        self.where = self._fit(gl("sol_where" if n == 1 else "sol_where_n"), "regular", INK_3, 32)
        self.y_head = top
        self.y_while = top + 58 * 1.2 * s
        self.y_where = self.y_while + 38 * 1.45 * s
        self.y_date = self.y_where + 32 * 1.6 * s
        self.dates: dict[date, dict] = {}
        words_bottom = self.y_date + COUNT_PX * 1.4 * s
        self.credit = [text_sprite([(gl(k), "regular", INK_3)], round(CREDIT_PX * s)) for k in ("sol_credit", "sol_credit2")]
        self.y_credit = bottom - CREDIT_PX * 2.9 * s
        self.dash_top = words_bottom + ARROW_ROOM * s

        # each asteroid's words; the last night's to the right of it, the others to the left
        self.tags = []
        for b in found:
            mkm = b["dg"] * 149.5978707
            far = gl("ast_away", n=f"{mkm:,.0f}") if mkm >= 1 else gl("ast_away_km", n=f"{mkm * 1e6:,.0f}")
            lsec = b["dg"] * 149.5978707e6 / 299792.458
            light = gl("sol_lmin", n=f"{lsec / 60:.0f}") if lsec >= 90 else gl("sol_lsec", n=f"{lsec:.0f}")
            seen = gl("sol_seen", date=f"{b['night'].day} {i18n.MONTHS_SHORT[i18n.norm_lang(lang)][b['night'].month - 1]}")
            if lang == "es":
                far = far.replace(",", ".")
            self.tags.append([text_sprite([(b["name"], "medium", GOLD_INK)], round(28 * s)),
                              text_sprite([(far, "regular", INK_2)], round(23 * s)),
                              text_sprite([(f"{light} · {seen}", "regular", INK_3)], round(22 * s))])
        self.to = [text_sprite([(gl("sol_to", target=i18n.the_name(target, lang)), "medium", INK)], round(26 * s))]
        if distance_ly:
            dist = words.distance_words(distance_ly, lang)
            self.to.append(text_sprite([(gl("sol_beyond" if n == 1 else "sol_beyond_n", dist=dist), "regular", INK_2)],
                                       round(22 * s)))
        self.names = {k: text_sprite([(gl(f"sol_{k}"), "medium" if k == "earth" else "regular",
                                       (*EARTH_RGB, 255) if k == "earth" else INK_3)], round((24 if k == "earth" else 22) * s))
                      for k in ("sun", "earth", "mars", "jupiter", "belt")}
        self.seen_from = text_sprite([(gl("sol_from_earth"), "medium", INK)], round(26 * s))
        self.real_way = text_sprite([(gl("sol_real_way"), "medium", GOLD_INK)], round(26 * s))

        # the card: the path view as a plane in space at the asteroid, square to the line of sight from the Earth then
        self.card = card
        W, H = self.W, self.H
        jd_first, jd_last = card["jd"]
        earth = _earth(jd_last)
        sky = lambda x, y: eq_to_ecl(*card["sky"](x, y))      # noqa: E731
        F0 = sky(W / 2, H / 2)
        r = sky(W, H / 2) - sky(0, H / 2)
        R0 = r - (r @ F0) * F0
        R0 /= np.linalg.norm(R0)
        up = sky(W / 2, 0) - sky(W / 2, H)
        U0 = up - (up @ F0) * F0 - (up @ R0) * R0
        U0 /= np.linalg.norm(U0)
        card_w = card["dg"] * np.linalg.norm(r)                # AU across, at the asteroid's distance
        centre = earth + card["dg"] * F0
        per_px = card_w / W
        self.on_card = lambda x, y: centre + R0 * (x - W / 2) * per_px + U0 * (H / 2 - y) * per_px   # noqa: E731
        self.corners = np.array([self.on_card(0, 0), self.on_card(W, 0), self.on_card(W, H), self.on_card(0, H)])
        ring = self.on_card(*card["ring"])
        b = self.b[dive]
        b["pos"], b["earth"] = ring, earth                     # where it was at the last sub, as the card has it
        # its real way round the Sun from the first sub to the last (JPL's orbit), ending where the card has it
        self.arc = None
        if b["el"]:
            q = np.array([_at(_moved(b["el"], j)) for j in np.linspace(jd_first, jd_last, 40)])
            self.arc = q - q[-1] + ring
        self.track_mid = self.on_card((card["first"][0] + card["ring"][0]) / 2, (card["first"][1] + card["ring"][1]) / 2)

        # the cameras: on the card (the frame exactly), and the view from above it all
        self.f = W / 2 / TAN
        self.D0 = card_w / (2 * TAN)
        self.P0 = centre
        self.mirror = np.cross(R0, U0) @ F0 > 0                 # a camera's rows here are left-handed; a mirrored photo not
        self.sky_axes = (R0, U0, F0)
        if self.mirror:                                        # from the Earth's side the photo's right is the sky's left
            R0 = -R0
        self.q0 = _quat(np.array([R0, U0, F0]))
        # the timeline, a mirrored photo's later by its swing round the card
        self.t0 = _flip_time(self.mirror)
        self.T = seconds(n, self.mirror)
        self.end = self.T - self.t0                            # back on the Earth's side of the card by then
        self.arc_at, self.pull_at = self.t0 + ARC_AT, self.t0 + PULL_AT
        self.words_at = self.t0 + WORDS_AT
        self.lines = [self.t0 + LINE_AT + NEXT * k for k in range(n)]
        # the same start as a turntable camera's: which way it looks (azimuth, elevation) and how far the photo is
        # turned against the ecliptic's north (roll)
        self.az0, self.el0 = math.atan2(F0[1], F0[0]), math.asin(max(-1.0, min(1.0, F0[2])))
        Rl, Ul = _level(F0)
        self.roll0 = math.atan2(-(U0 @ Rl), U0 @ Ul)
        Rf, Uf, _ = self._from_above(0.0)

        # the view from above: fitted round the Sun, the Earth's places, the asteroids and a little of the way on
        pts = [np.zeros(3)] + [b["earth"] for b in found] + [b["pos"] for b in found] + [b["pos"] + 0.35 * self.u for b in found]
        a = np.linspace(0, 2 * np.pi, 48)
        pts += list(np.column_stack([np.cos(a), np.sin(a), np.zeros_like(a)]))        # the Earth's orbit, roughly
        p = self._unit(np.array(pts))
        rocks = self._unit(np.array([b["pos"] for b in found]))
        x0, x1 = M * 1.5 * s, W - M * 1.5 * s
        y0, y1 = self.dash_top + 40 * s, self.y_credit - 40 * s
        for _ in range(6):                                     # lower, smaller, till the asteroids have room above
            S = min((x1 - x0) / max(np.ptp(p[:, 0]), 1e-6), (y1 - y0) / max(np.ptp(p[:, 1]), 1e-6), S_MAX * s)
            sun = np.array([(x0 + x1) / 2 - (p[:, 0].min() + p[:, 0].max()) / 2 * S,
                            (y0 + y1) / 2 - (p[:, 1].min() + p[:, 1].max()) / 2 * S])
            short = self.dash_top + DASH_ROOM * s - (sun[1] + rocks[:, 1].min() * S)
            if short <= 1:
                break
            y0 += short
        self.Df = self.f / S                                   # so the plane through the Sun is S px an AU
        self.Pf = Rf * (W / 2 - sun[0]) / S - Uf * (H / 2 - sun[1]) / S

        # what doesn't move (much): the orbits, the belt's elements, a few faint stars behind
        self.rings = {k: _ring(_planet(q, self.jd0)) for k, (_, _, q) in PLANETS.items()}
        self.gold = [_ring(_moved(b["el"], b["jd"])) if b["el"] else None for b in found]
        rows = np.array(orbits.belt()["rows"], np.float64) if self._belt_ok() else np.zeros((0, 8))
        self.belt = rows.T if len(rows) else None
        self.belt_w = (np.clip(1.0 - (rows[:, 7] - 9) / 8, 0.45, 1.0) * BELT_GAIN).astype(np.float32) if len(rows) else None
        rng = np.random.default_rng(7)
        self.stars = np.zeros((H, W, 3), np.uint8)
        self.stars[:] = (6, 8, 11)
        for _ in range(round(900 * W * H / (1080 * 1920))):
            x, y = rng.uniform(0, W), rng.uniform(0, H)
            v = rng.uniform(10, 55) * rng.uniform(0.2, 1) ** 2
            cv2.circle(self.stars, (int(x * 16), int(y * 16)), round(16 * s), (v, v, v * 1.05), -1, cv2.LINE_AA, 4)
        self.belt_cache: dict[float, np.ndarray] = {}

    @staticmethod
    def _belt_ok() -> bool:
        from ..library import orbits
        return orbits.BELT_PATH.exists()

    def _fit(self, text: str, weight: str, ink: tuple, px: float) -> dict:
        """A line no wider than the frame between its margins: a long one (in Spanish, say) set smaller."""
        s = self.s
        sp = text_sprite([(text, weight, ink)], round(px * s))
        room = self.W - 2 * M * s
        if sp["w"] - 2 * sp["pad"] > room:
            sp = text_sprite([(text, weight, ink)], round(px * s * room / (sp["w"] - 2 * sp["pad"])))
        return sp

    def _unit(self, p: np.ndarray) -> np.ndarray:
        """Ecliptic AU -> the view from above, AU: x to the right, y down the frame (turned, the plane tilted)."""
        p = np.atleast_2d(p)
        c, sn = math.cos(self.spin), math.sin(self.spin)
        x = p[:, 0] * c - p[:, 1] * sn
        y = p[:, 0] * sn + p[:, 1] * c
        up = y * math.sin(ELEV * D2R) + p[:, 2] * math.cos(ELEV * D2R)
        return np.column_stack([x, -up])

    def _room(self, p: np.ndarray, d: np.ndarray) -> float:
        """px from p along d (a unit vector, frame px) before the dashes would leave the frame or reach the words."""
        s = self.s
        box = ((M * s, self.W - M * s), (self.dash_top, self.y_credit - 30 * s))
        room = 2000.0 * s
        for k in (0, 1):
            lo, hi = box[k]
            if d[k] > 1e-6:
                room = min(room, (hi - p[k]) / d[k])
            elif d[k] < -1e-6:
                room = min(room, (lo - p[k]) / d[k])
        return max(0.0, room - 28 * s)

    # -- the moment ---------------------------------------------------------------------------------------------------

    def _jd(self, t: float) -> float:
        """The date shown at t: each night's while its line draws itself, then on to the next night's."""
        if len(self.b) == 1:
            return self.jd0
        xs = [x for at in self.lines for x in (at, at + LINE_IN + DASH_IN)]
        return float(np.interp(t, xs, [b["jd"] for b in self.b for _ in (0, 1)]))

    def _pull(self, t: float) -> float:
        """0 on the card, 1 at the view from above: out after the arc, back in at the end."""
        return _ease((t - self.pull_at) / IN) * (1 - _ease((t - (self.end - OUT)) / OUT))

    def _from_above(self, wave: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """The view from above as (right, up, forward), turned round the Sun and lowered by wave (0: as fitted, 1: the
        most)."""
        sp, el = self.spin + YAW * D2R * wave, (ELEV - DIP * wave) * D2R
        c, sn = math.cos(sp), math.sin(sp)
        R = np.array([c, -sn, 0.0])
        U = np.array([sn * math.sin(el), c * math.sin(el), math.cos(el)])
        return R, U, -np.cross(R, U)

    def _wave(self, t: float) -> float:
        """How far round the view from above has turned at t: from rest once there, out and back, to rest before the
        way back."""
        a, b = self.pull_at + IN, self.end - OUT
        x = min(max((t - a) / (b - a), 0.0), 1.0)
        return 0.5 - 0.5 * math.cos(2 * math.pi * x)

    def _swing(self, t: float) -> float:
        """A mirrored photo: 0 behind the card (where the photo reads as it is), 1 on the Earth's side; else 1."""
        if not self.mirror:
            return 1.0
        return _ease((t - FLIP_AT) / FLIP_IN) * (1 - _ease((t - (self.T - FLIP_IN - 0.05)) / FLIP_IN))

    def _camera(self, c: float, t: float):
        """(position, right, up, forward) at pull c: the distance growing evenly in scale, the turn done early, the
        point looked at going over from the card to the middle of the view as the camera backs off; from above, turning
        slowly round that middle."""
        D = self.D0 * (self.Df / self.D0) ** c
        turn = _ease(c / TURN_BY)
        wave = self._wave(t)
        swing = self._swing(t)
        if swing < 1:                                          # a mirrored photo: round the card from behind it
            Rs, Us, Fs = self.sky_axes
            a = math.pi * swing
            F = -Fs * math.cos(a) + Rs * math.sin(a)
            R = Rs * math.cos(a) + Fs * math.sin(a)
            return self.P0 - F * self.D0, R, Us, F, 0.0, self.D0
        if True:                                               # the card turned first, then a level rise
            _, _, Ff = self._from_above(wave)
            az1, el1 = math.atan2(Ff[1], Ff[0]), math.asin(max(-1.0, min(1.0, Ff[2])))
            daz = (az1 - self.az0 + math.pi) % (2 * math.pi) - math.pi
            az, el = self.az0 + daz * turn, self.el0 + (el1 - self.el0) * turn
            F = np.array([math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)])
            Rl, Ul = _level(F)
            roll = self.roll0 * (1 - _ease(c / ROLL_BY))
            R, U = math.cos(roll) * Rl + math.sin(roll) * Ul, -math.sin(roll) * Rl + math.cos(roll) * Ul
        w = (D - self.D0) / (self.Df - self.D0)
        P = self.P0 + (self.Pf - self.P0) * w
        return P - F * D, R, U, F, turn, D

    def frame(self, t: float) -> np.ndarray:
        s, W, H = self.s, self.W, self.H
        c = self._pull(t)
        if self._swing(t) <= 1e-6 if self.mirror else c <= 1e-6 and not self.arc_at <= t < self.pull_at + 0.6:
            return self.card["image"].copy()                  # on the card, nothing over it: the path view itself
        C, R, U, F, turn, D = self._camera(c, t)
        f = self.f
        near = D * 1e-3

        def proj(P: np.ndarray) -> np.ndarray:
            """Ecliptic AU -> frame px (n x 2), NaN behind the camera."""
            rel = np.atleast_2d(P) - C
            z = rel @ F
            out = np.column_stack([W / 2 + f * (rel @ R) / np.maximum(z, near), H / 2 - f * (rel @ U) / np.maximum(z, near)])
            out[z <= near] = np.nan
            return out

        to = lambda p: proj(p)[0]      # noqa: E731
        ok = lambda p: np.all(np.isfinite(p)) and -4 * W < p[0] < 5 * W and -4 * H < p[1] < 5 * H   # noqa: E731
        jd = self._jd(t)
        k_scene = _ease((c - 0.05) / 0.35)
        k_card = 1 - _ease((turn - 0.25) / 0.35)
        frame = self.stars.copy()
        glow = np.zeros((H, W), np.float32)

        # the belt, as a dust
        if self.belt is not None and k_scene > 0.003:
            key = round(jd, 1)
            P = self.belt_cache.get(key)
            if P is None:
                a, e, i, om, w, ma, ep, _ = self.belt
                P = _xyz(a, e, i, om, w, _ecc((ma + 0.9856076686 / a ** 1.5 * (jd - ep)) * D2R, e))
                self.belt_cache[key] = P
            xy = proj(P)
            inside = np.isfinite(xy[:, 0]) & (xy[:, 0] >= 0) & (xy[:, 0] < W - 1) & (xy[:, 1] >= 0) & (xy[:, 1] < H - 1)
            xs, ys = xy[inside, 0], xy[inside, 1]
            ws = self.belt_w[inside] * (s ** 2) / max(1.0, (self.Df / D) ** 0.5)
            x0, y0 = xs.astype(np.int32), ys.astype(np.int32)
            fx, fy = xs - x0, ys - y0
            idx = y0 * W + x0
            acc = np.zeros(H * W, np.float32)
            for d, kk in ((0, (1 - fx) * (1 - fy)), (1, fx * (1 - fy)), (W, (1 - fx) * fy), (W + 1, fx * fy)):
                acc += np.bincount(idx + d, ws * kk, minlength=H * W)[: H * W].astype(np.float32)
            glow += cv2.GaussianBlur(acc.reshape(H, W), (0, 0), 0.6 * s)

        layer = np.zeros((H, W, 3), np.uint8)

        def poly(pts: np.ndarray, rgb, alpha: float, width: float = 1.6, on=None) -> None:
            """A line through world points, broken where it goes behind the camera."""
            if alpha <= 0.003:
                return
            q = proj(pts)
            good = np.isfinite(q[:, 0])
            q = np.clip(np.nan_to_num(q) * 16, -2 ** 30, 2 ** 30).astype(np.int32)
            runs, cur = [], []
            for k in range(len(q)):
                if good[k]:
                    cur.append(q[k])
                elif cur:
                    runs.append(cur)
                    cur = []
            if cur:
                runs.append(cur)
            runs = [np.array(r).reshape(-1, 1, 2) for r in runs if len(r) > 1]
            if runs:
                cv2.polylines(layer if on is None else on, runs, False, tuple(float(v) * alpha for v in rgb),
                              max(1, round(width * s)), cv2.LINE_AA, 4)

        def dot(p, r: float, rgb, alpha: float = 1.0) -> None:
            if alpha > 0.003 and ok(p) and -50 < p[0] < W + 50 and -50 < p[1] < H + 50:
                cv2.circle(layer, (int(p[0] * 16), int(p[1] * 16)), max(1, round(r * s * 16)),
                           tuple(float(v) * alpha for v in rgb), -1, cv2.LINE_AA, 4)

        for k, ring in self.rings.items():
            poly(ring, ORBIT_RGB, (0.55 if k == "earth" else 0.32) * k_scene)
        for k, ring in enumerate(self.gold):
            if ring is not None:
                poly(ring, GOLD, (0.42 * k_scene if k != self.dive else 0.42 * max(k_scene, 1 - k_card)), 1.8)
        place = {}
        for k, (rgb, r, q) in PLANETS.items():
            place[k] = to(_at(_planet(q, jd)))
            if k != "earth":
                dot(place[k], r, rgb, k_scene)
        # the Earth's way from the first night to now
        if jd > self.jd0 + 0.05:
            poly(np.array([_earth(j) for j in np.linspace(self.jd0, jd, 32)]), EARTH_RGB, 0.9, 2.4)
        # the Sun's glow, then everything on the stars
        sun = to(np.zeros(3))
        sun_g = np.zeros((H, W), np.float32)
        if ok(sun):
            cv2.circle(sun_g, (int(sun[0] * 16), int(sun[1] * 16)), round(29 * s * 16), 1.0, -1, cv2.LINE_AA, 4)
            sun_g = cv2.GaussianBlur(sun_g, (0, 0), 14 * s) * (0.55 * 255 * k_scene)
        frame = u8(frame.astype(np.float32) + glow[..., None] * (BELT_RGB * k_scene)
                   + sun_g[..., None] * np.array((1.0, 0.93, 0.77), np.float32) + layer.astype(np.float32))
        if ok(sun):
            cv2.circle(frame, (int(sun[0] * 16), int(sun[1] * 16)), round(9 * s * 16),
                       tuple(v * k_scene + b * (1 - k_scene) for v, b in zip((255, 236, 196), (6, 8, 11))), -1, cv2.LINE_AA, 4)

        # the lines of sight, night by night
        last = None
        tips: dict[int, tuple] = {}                           # where each one's dashes have got to, and their way
        rings_over = []                                       # (where, how bright, tag): over the card, at the end
        for k, b in enumerate(self.b):
            g_line = _ease((t - self.lines[k]) / LINE_IN)
            here = k == self.dive                           # the one the camera came from: its ring there all along
            if g_line <= 0 and not here:
                continue
            if g_line > 0:
                last = k
            later = k + 1 < len(self.b) and t > self.lines[k + 1]
            alpha = (0.6 if later else 1.0) * (1 - _ease((t - (self.end - OUT)) / (OUT * 0.5)))
            if here:                                        # its ring stays on until the dive back into it
                alpha = max(alpha, 1 - _ease((t - (self.end - OUT * 0.3)) / (OUT * 0.3)))
            e2, p2 = to(b["earth"]), to(b["pos"])
            if not ok(p2):
                continue
            if later and ok(e2):                            # the Earth on that night
                cv2.circle(frame, (int(e2[0] * 16), int(e2[1] * 16)), round(5 * s * 16),
                           tuple(v * 0.7 for v in EARTH_RGB), -1, cv2.LINE_AA, 4)
            # dashed on towards the target, once the line is there
            g_dash = _ease((t - self.lines[k] - LINE_IN) / DASH_IN)
            if g_dash > 0:
                d = to(b["pos"] + 0.05 * self.u) - p2
                if ok(d) and np.linalg.norm(d) > 1e-6:
                    d /= np.linalg.norm(d)
                    room = self._room(p2, d)
                    if k == last or last is None:
                        tips[k] = (p2 + d * (room * g_dash + 28 * s), d)
                    L = 0.0
                    while L + DASH * s <= room * g_dash:
                        draw_line(frame, p2 + d * (L + 28 * s), p2 + d * (L + 28 * s + DASH * s), INK[:3], 1.6 * s,
                                  (0.55 if not later else 0.35) * alpha)
                        L += (DASH + GAP) * s
            if g_line > 0 and ok(e2):
                a0, a1 = (p2, e2) if here else (e2, p2)
                draw_line(frame, a0, a0 + (a1 - a0) * g_line, GOLD, 2.6 * s, alpha)
            if g_line >= 1 or here:
                k_on = ((1 - k_card) if here else _ease((t - self.lines[k] - LINE_IN) / 0.4)) * alpha
                rings_over.append((p2, k_on, k))

        # the Earth now
        e_now = to(_earth(jd))
        if ok(e_now):
            cv2.circle(frame, (int(e_now[0] * 16), int(e_now[1] * 16)), round(7 * s * 16),
                       tuple(v * k_scene + b * (1 - k_scene) for v, b in zip(EARTH_RGB, (6, 8, 11))), -1, cv2.LINE_AA, 4)

        # the card over it all, going flat as the camera turns away from it
        if k_card > 0.003:
            q = proj(self.corners)
            if np.all(np.isfinite(q)):
                src = np.float32([[0, 0], [W, 0], [W, H], [0, H]])
                m = cv2.getPerspectiveTransform(src, np.float32(q))
                warped = cv2.warpPerspective(self.card["image"], m, (W, H), flags=cv2.INTER_LINEAR,
                                             borderMode=cv2.BORDER_CONSTANT, borderValue=0)
                cover = cv2.warpPerspective(np.full((H, W), 255, np.uint8), m, (W, H), flags=cv2.INTER_LINEAR)
                a = (cover.astype(np.float32) / 255 * k_card)[..., None]
                frame = u8(frame * (1 - a) + warped * a)

        # its real way round the Sun in those hours, drawing itself from the first sub's place to the ring
        k_arc = _ease((t - self.arc_at) / ARC_IN) if t < self.T / 2 else 0.0
        k_arc_words = _ease((t - self.arc_at - 0.5) / 0.6) * (1 - _ease((turn - 0.15) / 0.25)) if t < self.T / 2 else 0.0
        if self.arc is not None and k_arc > 0.003:
            fade = 1 - _ease((turn - 0.55) / 0.3)
            upto = max(2, round(len(self.arc) * k_arc))
            over = np.zeros_like(frame)
            poly(self.arc[:upto], GOLD, fade, 3.0, on=over)
            frame = cv2.add(frame, over)
            if k_arc_words > 0.003:
                pm, am = to(self.track_mid), to(self.arc[len(self.arc) // 2])
                if ok(pm) and ok(am):
                    left_photo = pm[0] <= am[0]
                    for sp, p, left in ((self.seen_from, pm, left_photo), (self.real_way, am, not left_photo)):
                        w = sp["w"] - 2 * sp["pad"]
                        x = p[0] - 30 * s - w if left else p[0] + 30 * s
                        x = min(max(x, M * s), W - M * s - w)
                        lay(frame, sp, x - sp["pad"], p[1] - sp["h"] / 2, k_arc_words)

        # the asteroids' rings and words, over everything
        for p2, k_on, k in rings_over:
            if k_on <= 0.003:
                continue
            cv2.circle(frame, (int(p2[0] * 16), int(p2[1] * 16)), round(4.5 * s * 16),
                       tuple(v * k_on + f0 * (1 - k_on) for v, f0 in zip(GOLD, (6, 8, 11))), -1, cv2.LINE_AA, 4)
            ring = np.zeros_like(frame)
            cv2.circle(ring, (int(p2[0] * 16), int(p2[1] * 16)), round(16 * s * 16),
                       tuple(v * k_on for v in GOLD), max(1, round(2.2 * s)), cv2.LINE_AA, 4)
            frame = cv2.add(frame, ring)
            tag = self.tags[k]
            wide = max(sp["w"] - 2 * sp["pad"] for sp in tag)
            right = k == len(self.b) - 1 and p2[0] + 28 * s + wide <= W - M * s
            y = p2[1] - (20 if right else 50) * s
            for sp in tag:
                x = p2[0] + 28 * s if right else p2[0] - 28 * s - (sp["w"] - 2 * sp["pad"])
                lay(frame, sp, x - sp["pad"], y - sp["pad"], k_on)
                y += sp["h"] - 2 * sp["pad"] + 6 * s

        # the names of things
        k_words = _ease((t - self.words_at) / WORDS_IN) * (1 - _ease((t - (self.end - OUT)) / (OUT * 0.4)))
        if k_words > 0.003:
            def name(key: str, p, dx: float, dy: float, right: bool = False) -> None:
                sp = self.names[key]
                if ok(p) and -100 < p[0] < W + 100 and -100 < p[1] < H + 100:
                    x = p[0] + dx * s - ((sp["w"] - 2 * sp["pad"]) if right else 0)
                    lay(frame, sp, x - sp["pad"], p[1] + dy * s - sp["pad"], k_words)
            name("sun", sun, -14, 16, True)
            name("earth", e_now, -16, 6, True)
            name("mars", place["mars"], 12, -30)
            name("jupiter", place["jupiter"], 14, -12)
            flat = np.array([R[0], R[1], 0.0]) / max(np.hypot(R[0], R[1]), 1e-9)
            belt = to(-2.75 * flat)
            if ok(belt):
                name("belt", (max(M * s, belt[0]), belt[1]), 0, 0)
            for sp, y in ((self.head, self.y_head), (self.while_, self.y_while), (self.where, self.y_where)):
                lay(frame, sp, M * s - sp["pad"], y - sp["pad"], k_words)
            day = self.b[0]["night"] + timedelta(days=round(jd - self.jd0))
            if day not in self.dates:
                self.dates[day] = text_sprite([(i18n.date_words(day, self.lang), "medium", GOLD_INK)], round(34 * s))
            sp = self.dates[day]
            lay(frame, sp, M * s - sp["pad"], self.y_date - sp["pad"], k_words)
            for sp, y in zip(self.credit, (self.y_credit, self.y_credit + CREDIT_PX * 1.35 * s)):
                lay(frame, sp, M * s - sp["pad"], y - sp["pad"], k_words)
            if last is not None and last in tips:              # the target's name where the last dashes have got to
                k_to = _ease((t - self.lines[0] - LINE_IN - DASH_IN * 0.6) / 0.6) * k_words
                tip, d = tips[last]
                tall = sum(sp["h"] - 2 * sp["pad"] + 8 * s for sp in self.to)
                y = tip[1] - tall - 14 * s if d[1] < -0.3 else tip[1] + 14 * s
                for sp in self.to:
                    w = sp["w"] - 2 * sp["pad"]
                    x = tip[0] - w / 2 if abs(d[0]) < 0.5 else tip[0] - w if d[0] > 0 else tip[0]
                    x = min(max(x, M * s), W - M * s - w)
                    lay(frame, sp, x - sp["pad"], y - sp["pad"], k_to)
                    y += sp["h"] - 2 * sp["pad"] + 8 * s
        return frame


# --- turning the camera ---------------------------------------------------------------------------------------------

def _level(F: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(right, up) of a camera looking along F with the ecliptic's north up (its horizon level)."""
    U = np.array([0.0, 0.0, 1.0]) - F[2] * F
    n = np.linalg.norm(U)
    U = U / n if n > 1e-9 else np.array([1.0, 0.0, 0.0])
    return np.cross(F, U), U


def _quat(m: np.ndarray) -> np.ndarray:
    """A camera's rows (right, up, forward) as a unit quaternion (w, x, y, z), its forward flipped to make it a rotation
    (right x up is backwards here: x right, y up the frame, z into it)."""
    m = m.copy()
    if np.linalg.det(m) < 0:
        m[2] = -m[2]
    tr = m[0, 0] + m[1, 1] + m[2, 2]
    if tr > 0:
        k = 2 * math.sqrt(tr + 1)
        q = [k / 4, (m[2, 1] - m[1, 2]) / k, (m[0, 2] - m[2, 0]) / k, (m[1, 0] - m[0, 1]) / k]
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        k = 2 * math.sqrt(1 + m[0, 0] - m[1, 1] - m[2, 2])
        q = [(m[2, 1] - m[1, 2]) / k, k / 4, (m[0, 1] + m[1, 0]) / k, (m[0, 2] + m[2, 0]) / k]
    elif m[1, 1] > m[2, 2]:
        k = 2 * math.sqrt(1 + m[1, 1] - m[0, 0] - m[2, 2])
        q = [(m[0, 2] - m[2, 0]) / k, (m[0, 1] + m[1, 0]) / k, k / 4, (m[1, 2] + m[2, 1]) / k]
    else:
        k = 2 * math.sqrt(1 + m[2, 2] - m[0, 0] - m[1, 1])
        q = [(m[1, 0] - m[0, 1]) / k, (m[0, 2] + m[2, 0]) / k, (m[1, 2] + m[2, 1]) / k, k / 4]
    q = np.array(q)
    return q / np.linalg.norm(q)


def _mat(q: np.ndarray) -> np.ndarray:
    """The rows (right, up, forward) back from a quaternion, forward flipped back as _quat flipped it."""
    w, x, y, z = q
    m = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    m[2] = -m[2]
    return m


def _slerp(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
    d = float(a @ b)
    if d < 0:
        b, d = -b, -d
    if d > 0.9995:
        q = a + (b - a) * t
        return q / np.linalg.norm(q)
    th = math.acos(d)
    return (math.sin((1 - t) * th) * a + math.sin(t * th) * b) / math.sin(th)

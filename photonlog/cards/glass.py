"""Option 3 · "Glass" cards — frosted panels laid over your own photo.

Option 1 shows everything the data has. Here the photo is never replaced: every card
keeps it underneath, and the information sits on see-through panels on top. The UI itself is
white ink only; the single accent colour is sampled from the photo (photo_accent), so a
red nebula gets a warm accent and a blue galaxy a cool one.

This module holds the helpers and the two drawings — the sky dome (the object's real
path across the sky that night) and the altitude-through-the-night chart. The page
layout lives in templates/glass_*.html.j2.
"""

from __future__ import annotations

import colorsys
import math
import re
from dataclasses import dataclass
from datetime import datetime

import numpy as np
from PIL import Image

from . import i18n, words
from .config import CARD_HEIGHT, CARD_WIDTH, DESIGN, GLASS_DESIGN as G
from ..core.ephem import NightTrack
from .subs import SubMarks

SANS = f"'{G['font_sans']}', 'Segoe UI', system-ui, sans-serif"
WHITE = "#FFFFFF"


# --- colour --------------------------------------------------------------------------

def photo_accent(img: Image.Image) -> str:
    """The photo's dominant colour, lifted to a light pastel that reads on dark glass.

    Only the brightest quarter of the frame counts (the object and the bright stars, not the
    background sky with its colour cast), weighted by saturation × brightness so the coloured
    structure — Hα red, galaxy blue, a warm core — dominates. Falls back to warm starlight
    for photos without a clear hue (grey galaxies, star clusters)."""
    small = img.convert("RGB").resize((120, 150), Image.Resampling.BILINEAR)
    hsv = np.asarray(small.convert("HSV"), dtype=np.float32) / 255.0
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    bright = v >= max(0.12, float(np.percentile(v, 75)))
    w = s * v * (bright & (s > 0.08))
    if w.mean() < 0.003:
        return G["accent_fallback"]
    bins = 36
    hist, _ = np.histogram(h, bins=bins, range=(0, 1), weights=w)
    smooth = hist + 0.5 * (np.roll(hist, 1) + np.roll(hist, -1))
    k = int(np.argmax(smooth))
    centre = (k + 0.5) / bins
    d = ((h - centre + 0.5) % 1.0) - 0.5                 # signed hue distance, wraps at red
    near = (np.abs(d) < 1.5 / bins) & (w > 0)
    hue = (centre + float(np.average(d[near], weights=w[near]))) % 1.0
    # strongly coloured photos get a richer accent, but even a pale blue galaxy needs enough
    # colour that the accent stands apart from the white lines it sits next to
    strength = float(np.average(s[w > 0], weights=w[w > 0]))
    sat = min(0.85, max(0.58, strength * 1.6))
    r, g, b = colorsys.hls_to_rgb(hue, 0.72, sat)
    return f"#{round(r * 255):02X}{round(g * 255):02X}{round(b * 255):02X}"


def glass_tint(photo: Image.Image, dim: float, box: tuple[int, int, int, int] | None = None,
               target: float = 70.0) -> float:
    """Opacity of the dark tint on a panel, from how bright the blurred photo behind it gets.

    Through the frosted glass the photo is a soft glow; the tint only has to darken its
    brightest parts (95th percentile, after the background dimming) to about `target`/255
    so white text stays readable. Dark galaxy frames get thin, very see-through glass;
    a bright nebula filling the frame gets more."""
    region = photo.crop(box) if box else photo
    soft = region.convert("L").resize((max(1, region.width // 40), max(1, region.height // 40)),
                                      Image.Resampling.BOX)
    p95 = float(np.percentile(np.asarray(soft, dtype=np.float32), 95)) * dim
    alpha = 1.0 - target / max(p95, 1.0)
    return round(min(0.72, max(0.24, alpha)), 2)


def svg_design(accent: str) -> dict:
    """Option 1's drawings (galactic radar, 3-D view, Milky Way map) in glass colours: the keys of
    config.DESIGN, with white ink, the photo's accent for the object (Hα's job there) and Inter
    instead of the mono face. Label knock-outs are a soft dark halo rather than the solid ground."""
    return {**DESIGN,
            "bg": "rgba(10, 12, 18, 0.55)",
            "halpha": accent,
            "oiii": G["ink_2"],
            "text": G["ink"],
            "text_secondary": G["ink_2"],
            "text_muted": G["ink_3"],
            "description": G["ink_2"],
            "grid": "rgba(255, 255, 255, 0.13)",
            "horizon": "rgba(255, 255, 255, 0.34)",
            "font_mono": "Inter Glass"}


# --- words ---------------------------------------------------------------------------

def exposure_parts(exposure: str | None) -> tuple[tuple[int, float] | None, str]:
    """'310 × 10s · IRCUT' → ((310, 10.0), 'IRCUT'). The second part is whatever follows the
    frame count (filter / gear), '' when there is nothing."""
    frames = words.parse_frames(exposure)
    if not exposure:
        return frames, ""
    rest = words.FRAMES_RE.sub("", exposure) if frames else exposure
    parts = [p.strip() for p in re.split(r"[·|,;]", rest) if p.strip()]
    return frames, " · ".join(parts)


def filter_words(text: str, lang: str = "en") -> str:
    """The Seestar writes FILTER = 'IRCUT' or 'LP'; say what they are. Anything else as typed."""
    key = re.sub(r"[^a-z]", "", text.lower())
    if key == "ircut":
        return i18n.gl("filter_ircut", lang)
    if key in ("lp", "lpfilter", "duoband", "dualband"):
        return i18n.gl("filter_lp", lang)
    return text


def integration_words(minutes: float, lang: str = "en") -> str:
    m = max(1, round(minutes))
    if m < 60:
        return i18n.gl("minutes", lang, m=m)
    h, mm = divmod(m, 60)
    return i18n.gl("hours", lang, h=h) if mm == 0 else i18n.gl("hours_min", lang, h=h, m=mm)


def integration_stat(minutes: float) -> tuple[str, str]:
    """(big number, unit) for the integration tile: '52', 'min' below an hour, then decimal
    hours the way astrophotographers quote them — '1.3', 'h' · '19.3', 'h'."""
    if minutes < 59.5:
        return f"{max(1, round(minutes))}", "min"
    hours = f"{minutes / 60:.1f}"
    return (hours[:-2] if hours.endswith(".0") else hours), "h"


# --- SVG helpers ------------------------------------------------------------------------

def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _text(x: float, y: float, s: str, size: float = 20, fill: str | None = None, anchor: str = "start",
          weight: int = 400, extra: str = "") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{SANS}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill or G["ink_2"]}" text-anchor="{anchor}" {extra}>{_esc(s)}</text>')


def _path(points: list[tuple[float, float]]) -> str:
    return "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in points)


def _runs(flags: list[bool]) -> list[tuple[int, int, bool]]:
    """Consecutive runs of equal flags as (start, end inclusive, flag); neighbouring runs share
    their boundary sample so the drawn segments join up."""
    runs, i = [], 0
    while i < len(flags):
        j = i
        while j + 1 < len(flags) and flags[j + 1] == flags[i]:
            j += 1
        runs.append((i, min(j + 1, len(flags) - 1), flags[i]))
        i = j + 1
    return runs


# --- full Moons wide, drawn (the cover) ----------------------------------------------------

def build_moons_svg(ratio: float, accent: str, d: float = 24.0, max_w: float = 250.0) -> str:
    """How wide the object looks next to the full Moon, as Moons: whole discs in a row and the last one
    cut to what is left (3.5 is three and a half), its missing part dashed. Smaller than the Moon: the
    Moon dashed, the object inside it at scale in the accent (M13, 2/3 of it)."""
    moon = ('<defs><radialGradient id="moonfill" cx="38%" cy="34%" r="72%"><stop offset="0" stop-color="#FFFFFF"/>'
            '<stop offset="1" stop-color="#AEB5C4"/></radialGradient></defs>')
    dash = 'fill="none" stroke="#FFFFFF" stroke-opacity="0.45" stroke-width="1.2" stroke-dasharray="3 3"'
    if ratio < 0.95:
        D = d * 1.4
        r = max(1.5, ratio * D / 2)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{D + 2:.0f}" height="{D + 2:.0f}" '
                f'viewBox="-1 -1 {D + 2:.1f} {D + 2:.1f}"><circle cx="{D / 2:.1f}" cy="{D / 2:.1f}" '
                f'r="{D / 2:.1f}" {dash}/><circle cx="{D / 2:.1f}" cy="{D / 2:.1f}" r="{r:.1f}" fill="{accent}"/></svg>')
    whole, part = int(ratio), ratio - int(ratio)
    if part > 0.92:
        whole, part = whole + 1, 0.0
    elif part < 0.08:
        part = 0.0
    d = min(d, max_w / (ratio + 0.14 * whole))       # a very wide object: smaller Moons, same row
    gap = d * 0.14
    out = [moon]
    for i in range(whole + (1 if part else 0)):
        cx = i * (d + gap) + d / 2
        if i < whole:
            out.append(f'<circle cx="{cx:.1f}" cy="{d / 2:.1f}" r="{d / 2:.1f}" fill="url(#moonfill)"/>')
        else:
            x0 = cx - d / 2
            out.append(f'<clipPath id="moonpart"><rect x="{x0:.1f}" y="0" width="{part * d:.1f}" height="{d:.1f}"/></clipPath>'
                       f'<circle cx="{cx:.1f}" cy="{d / 2:.1f}" r="{d / 2 - 0.6:.1f}" {dash}/>'
                       f'<circle cx="{cx:.1f}" cy="{d / 2:.1f}" r="{d / 2:.1f}" fill="url(#moonfill)" clip-path="url(#moonpart)"/>')
    w = (whole + (1 if part else 0)) * (d + gap) - gap
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="{d:.0f}" viewBox="0 0 {w:.1f} {d:.1f}">'
            + "".join(out) + "</svg>")


# --- the sky dome: the object's real path over your site that night ----------------------

@dataclass
class DomeGeometry:
    w: int = 380
    radius: float = 160.0
    tilt_deg: float = 22.0          # camera height above the horizon plane
    view_az_deg: float | None = None   # where the camera stands (0 = N, 90 = E); None = best_view_az
    top_room: float = 30.0          # above the dome, for the altitude label

    def centre(self) -> tuple[float, float]:
        return self.w / 2, self.radius + self.top_room

    @property
    def h(self) -> int:
        """Down to the compass letter in front of the horizon, plus its descent."""
        return round(self.radius + self.top_room + self.radius * math.sin(math.radians(self.tilt_deg)) * 1.13 + 16)


def _dome_projector(geom: DomeGeometry, view_az: float):
    """Orthographic projection of the sky hemisphere seen from outside, slightly from above,
    by a camera standing at azimuth `view_az`. Returns P(alt°, az°, r=1) → (x, y, depth);
    depth > 0 is the far half of the dome."""
    e = math.radians(geom.tilt_deg)
    look = math.radians(view_az + 180)
    fE, fN = math.sin(look), math.cos(look)          # horizontal forward
    rE, rN = math.cos(look), -math.sin(look)         # screen right (forward turned 90° clockwise)
    cx, cy = geom.centre()
    R = geom.radius

    def P(alt: float, az: float, r: float = 1.0) -> tuple[float, float, float]:
        a, z = math.radians(alt), math.radians(az)
        E, N, U = math.cos(a) * math.sin(z) * r, math.cos(a) * math.cos(z) * r, math.sin(a) * r
        sx = E * rE + N * rN
        fh = E * fE + N * fN
        sy = fh * math.sin(e) + U * math.cos(e)
        depth = fh * math.cos(e) - U * math.sin(e)
        return cx + R * sx, cy - R * sy, depth

    return P


def _split_depth(pts: list[tuple[float, float, float]]) -> tuple[list[str], list[str]]:
    """Paths for the near (depth ≤ 0) and far parts of a projected polyline."""
    near, far = [], []
    for i0, i1, back in _runs([p[2] > 0 for p in pts]):
        seg = [(x, y) for x, y, _ in pts[i0:i1 + 1]]
        if len(seg) > 1:
            (far if back else near).append(_path(seg))
    return near, far


def _shooting(track: NightTrack) -> list[bool]:
    if track.session_start and track.session_end:
        return [track.session_start <= t <= track.session_end for t in track.times]
    return [False] * len(track.times)


def dark_mask(track: NightTrack) -> np.ndarray:
    """Samples when the sky was dark enough to image (Sun below −6°), or the camera was
    shooting anyway; the whole track when there is no such time (midsummer far north)."""
    mask = (track.sun_alt < -6.0) | np.array(_shooting(track), dtype=bool)
    return mask if mask.any() else np.ones_like(mask, dtype=bool)


def night_peak(track: NightTrack) -> tuple[float, datetime]:
    """The object's highest point while it was dark. The track runs 17:00–09:00, so its plain
    maximum can fall in daylight (M13 in September culminates before sunset)."""
    i = int(np.argmax(np.where(dark_mask(track), track.obj_alt, -999.0)))
    return float(track.obj_alt[i]), track.times[i]


def best_view_az(track: NightTrack, geom: DomeGeometry) -> float:
    """Walk the camera around the dome and keep the spot where the drawn path is easiest to
    read: the imaging stretch long on screen and across the face of the dome — not squashed
    end-on, not running along the rim where it merges with the outline, and not through the
    middle where the site is named — then the rest of the path, preferring the near half."""
    up = (track.obj_alt > 0) & dark_mask(track)
    shoot = _shooting(track)
    cx, cy = geom.centre()
    R = geom.radius
    best, best_score = 180.0, -1.0
    for view in range(0, 360, 10):
        P = _dome_projector(geom, view)
        pts = [P(float(a), float(z)) for a, z in zip(track.obj_alt, track.obj_az)]
        score = 0.0
        for i in range(1, len(pts)):
            if not (up[i] and up[i - 1]):
                continue
            (x0, y0, _), (x1, y1, d1) = pts[i - 1], pts[i]
            mx, my = (x0 + x1) / 2, (y0 + y1) / 2
            seg = math.hypot(x1 - x0, y1 - y0)
            rim = math.hypot(mx - cx, my - cy) / R      # 0 centre … 1 outline
            k = (1.0 if d1 <= 0 else 0.5) * max(0.0, 1.0 - rim ** 4)
            if abs(mx - cx) < R * 0.5 and abs(my - cy) < 36:
                k *= 0.3
            score += seg * k * (1.0 if shoot[i] and shoot[i - 1] else 0.2)
        # a daily path is a circle: seen edge-on it collapses into a straight stroke, so reward
        # views where it still bows away from the chord between its ends
        vis = [(x, y) for (x, y, _), u in zip(pts, up) if u]
        if len(vis) > 2:
            (ax, ay), (bx, by) = vis[0], vis[-1]
            chord = math.hypot(bx - ax, by - ay) or 1.0
            sag = max(abs((bx - ax) * (ay - y) - (ax - x) * (by - ay)) / chord for x, y in vis)
            score *= 0.35 + 0.65 * min(1.0, sag / (0.3 * R))
        if score > best_score + 1e-6:
            best, best_score = float(view), score
    return best


def build_dome_svg(track: NightTrack, site_name: str, accent: str, geom: DomeGeometry | None = None,
                   lang: str = "en") -> tuple[str, bool]:
    """A wire-frame sky dome over the site: horizon, 30° and 60° rings, the meridian, the
    compass points, and the object's real altitude/azimuth track through the dark hours of that
    night — thin while it was up, in the accent colour while the camera was shooting, with its
    highest point. Returns (svg, whether the site name fit inside the dome)."""
    geom = geom or DomeGeometry()
    view_az = geom.view_az_deg if geom.view_az_deg is not None else best_view_az(track, geom)
    P = _dome_projector(geom, view_az)
    cx, cy = geom.centre()
    R = geom.radius
    w, h = geom.w, geom.h
    faint, back_k = 0.22, 0.45
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" class="dome">',
           '<defs>'
           '<radialGradient id="dm-ground" cx="50%" cy="50%" r="50%">'
           '<stop offset="0" stop-color="#FFFFFF" stop-opacity="0.10"/>'
           '<stop offset="1" stop-color="#FFFFFF" stop-opacity="0.015"/></radialGradient>'
           '<radialGradient id="dm-shell" cx="50%" cy="100%" r="100%">'
           '<stop offset="0" stop-color="#FFFFFF" stop-opacity="0.00"/>'
           '<stop offset="0.85" stop-color="#FFFFFF" stop-opacity="0.035"/>'
           '<stop offset="1" stop-color="#FFFFFF" stop-opacity="0.07"/></radialGradient>'
           '<filter id="dm-glow" x="-30%" y="-30%" width="160%" height="160%">'
           '<feGaussianBlur stdDeviation="3.2"/></filter>'
           '</defs>']

    # glass shell and ground
    ry = R * math.sin(math.radians(geom.tilt_deg))
    out.append(f'<path d="M{cx - R:.1f} {cy:.1f} A{R:.1f} {R:.1f} 0 0 1 {cx + R:.1f} {cy:.1f} '
               f'A{R:.1f} {ry:.1f} 0 0 1 {cx - R:.1f} {cy:.1f} Z" fill="url(#dm-shell)"/>')
    out.append(f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{R:.1f}" ry="{ry:.1f}" fill="url(#dm-ground)"/>')
    out.append(f'<path d="M{cx - R:.1f} {cy:.1f} A{R:.1f} {R:.1f} 0 0 1 {cx + R:.1f} {cy:.1f}" fill="none" '
               f'stroke="{WHITE}" stroke-opacity="0.30" stroke-width="1.2"/>')

    def wire(pts, opacity, width=1.0, dash=""):
        near, far = _split_depth(pts)
        d = f' stroke-dasharray="{dash}"' if dash else ""
        for p in far:
            out.append(f'<path d="{p}" fill="none" stroke="{WHITE}" stroke-opacity="{opacity * back_k:.3f}" '
                       f'stroke-width="{width}"{d} stroke-linecap="round"/>')
        for p in near:
            out.append(f'<path d="{p}" fill="none" stroke="{WHITE}" stroke-opacity="{opacity:.3f}" '
                       f'stroke-width="{width}"{d} stroke-linecap="round"/>')

    # horizon, altitude rings, meridian and prime vertical
    wire([P(0, az) for az in range(0, 361, 3)], 0.55, 1.3)
    for alt in (30, 60):
        wire([P(alt, az) for az in range(0, 361, 3)], faint, 1.0, "1 5")
    wire([P(a, 0) for a in range(0, 91, 3)] + [P(a, 180) for a in range(90, -1, -3)], faint, 1.0)
    wire([P(a, 90) for a in range(0, 91, 3)] + [P(a, 270) for a in range(90, -1, -3)], faint * 0.7, 1.0)

    # compass points just outside the horizon (Spanish: O for oeste)
    for az, key in ((0, "N"), (90, "E"), (180, "S"), (270, "W")):
        x, y, depth = P(0, az, 1.13)
        label = "O" if key == "W" and i18n.norm_lang(lang) == "es" else key
        out.append(_text(x, y + 6, label, 17, G["ink_3"], "middle", 500,
                         extra=f'opacity="{1.0 if depth <= 0 else 0.6}"'))

    # where the track and its highest point will go, so the site name can stay clear of both
    up = (track.obj_alt > 0) & dark_mask(track)
    pts = [P(float(a), float(z)) for a, z in zip(track.obj_alt, track.obj_az)]
    peak = None
    if up.any():
        i_max = int(np.argmax(np.where(up, track.obj_alt, -999.0)))
        mx, my, _ = pts[i_max]
        right = mx < cx + R * 0.55
        lx = mx + (16 if right else -16)
        box = (min(mx - 12, lx - (0 if right else 50)), my - 32, max(mx + 12, lx + (50 if right else 0)), my + 12)
        peak = (i_max, mx, my, right, lx, box)

    # the observer, named below (or above) the dot unless something else is already there
    half_w = len(site_name) * 17 * 0.29 + 10
    out.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3" fill="{WHITE}" opacity="0.85"/>')
    site_shown = False
    for base in (cy + 24, cy - 12):
        x0, x1, y0, y1 = cx - half_w, cx + half_w, base - 22, base + 8
        hits_path = any(u and x0 < x < x1 and y0 < y < y1 for (x, y, _), u in zip(pts, up))
        hits_peak = peak is not None and not (peak[5][2] < x0 or peak[5][0] > x1 or
                                              peak[5][3] < y0 or peak[5][1] > y1)
        if not (hits_path or hits_peak):
            out.append(_text(cx, base, site_name, 17, G["ink_2"], "middle", 450))
            site_shown = True
            break

    # the object's track while above the horizon in the dark
    if peak is not None:
        shooting = _shooting(track)
        for i0, i1, is_up in _runs(list(up)):
            if not is_up:
                continue
            seg_pts, seg_shoot = pts[i0:i1 + 1], shooting[i0:i1 + 1]
            for j0, j1, sh in _runs(seg_shoot):
                piece = seg_pts[j0:j1 + 1]
                near, far = _split_depth(piece)
                for p, k in [(p, back_k) for p in far] + [(p, 1.0) for p in near]:
                    if sh:
                        out.append(f'<path d="{p}" fill="none" stroke="{accent}" stroke-width="5" '
                                   f'stroke-opacity="{0.55 * k:.2f}" filter="url(#dm-glow)" stroke-linecap="round"/>')
                        out.append(f'<path d="{p}" fill="none" stroke="{accent}" stroke-width="3" '
                                   f'stroke-opacity="{k:.2f}" stroke-linecap="round"/>')
                    else:
                        out.append(f'<path d="{p}" fill="none" stroke="{WHITE}" stroke-width="1.6" '
                                   f'stroke-opacity="{0.62 * k:.2f}" stroke-linecap="round"/>')
        i_max, mx, my, right, lx, _ = peak
        out.append(f'<circle cx="{mx:.1f}" cy="{my:.1f}" r="11" fill="none" stroke="{WHITE}" stroke-opacity="0.35"/>')
        out.append(f'<circle cx="{mx:.1f}" cy="{my:.1f}" r="4.5" fill="{WHITE}"/>')
        out.append(_text(lx, my - 10, f"{track.obj_alt[i_max]:.0f}°", 22, G["ink"], "start" if right else "end", 500))
    out.append("</svg>")
    return "".join(out), site_shown


# --- altitude through the night ----------------------------------------------------------

def build_night_svg(track: NightTrack, accent: str, obj_label: str, moon_pct: int, lang: str = "en",
                    w: int = 896, h: int = 300, subs: SubMarks | None = None) -> str:
    """The object's height above the horizon from dusk to dawn. The night itself is the
    darker middle (sunlit and twilight hours lighter), the imaging window a soft band with
    the curve drawn in the accent colour inside it, the Moon as a dotted line when it was up.
    With the night's subs, a tick for each under the curve (used in the accent, graded out
    faint) and their counts beside the imaging label."""
    left, right, top, bottom = 50, 8, 40, 40
    pw, ph = w - left - right, h - top - bottom
    night = np.where(track.sun_alt < -0.8)[0]
    if len(night):
        t0 = max(0.0, float(track.hours[night[0]]) - 0.6)
        t1 = min(track.span_hours, float(track.hours[night[-1]]) + 0.6)
    else:                                   # midsummer far north: no real night, show it all
        t0, t1 = 0.0, track.span_hours
    if track.session_start and track.session_end:
        s0 = (track.session_start - track.start).total_seconds() / 3600
        s1 = (track.session_end - track.start).total_seconds() / 3600
        t0, t1 = max(0.0, min(t0, s0 - 0.3)), min(track.span_hours, max(t1, s1 + 0.3))

    def X(hours: float) -> float:
        return left + (hours - t0) / (t1 - t0) * pw

    def Y(alt: float) -> float:
        return top + ph - max(-4.0, min(90.0, alt)) / 90.0 * ph

    sel = (track.hours >= t0 - 1e-6) & (track.hours <= t1 + 1e-6)
    hrs, alt, sun, moon = track.hours[sel], track.obj_alt[sel], track.sun_alt[sel], track.moon_alt[sel]
    times = [t for t, k in zip(track.times, sel) if k]

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" class="night">', '<defs>']
    # sky brightness as a horizontal gradient: lighter in sunlight and twilight, clear at full dark
    stops = []
    for i in range(0, len(hrs), 3):
        light = min(1.0, max(0.0, (float(sun[i]) + 18.0) / 18.0))
        stops.append(f'<stop offset="{(hrs[i] - t0) / (t1 - t0):.4f}" stop-color="#FFFFFF" '
                     f'stop-opacity="{0.015 + 0.10 * light ** 1.4:.3f}"/>')
    out.append(f'<linearGradient id="nt-sky" x1="0" x2="1" y1="0" y2="0">{"".join(stops)}</linearGradient>')
    out.append(f'<clipPath id="nt-plot"><rect x="{left}" y="{top - 6}" width="{pw}" height="{ph + 6}"/></clipPath>')
    out.append('<filter id="nt-glow" x="-10%" y="-40%" width="120%" height="180%">'
               '<feGaussianBlur stdDeviation="4"/></filter>')
    out.append(f'<linearGradient id="nt-fill" x1="0" x2="0" y1="0" y2="1">'
               f'<stop offset="0" stop-color="{accent}" stop-opacity="0.34"/>'
               f'<stop offset="1" stop-color="{accent}" stop-opacity="0.02"/></linearGradient>')
    out.append('</defs>')
    out.append(f'<rect x="{left}" y="{top}" width="{pw}" height="{ph}" rx="10" fill="url(#nt-sky)"/>')

    # altitude grid
    for a in (30, 60, 90):
        out.append(f'<line x1="{left}" y1="{Y(a):.1f}" x2="{left + pw}" y2="{Y(a):.1f}" stroke="{WHITE}" '
                   f'stroke-opacity="0.16" stroke-dasharray="1 6" stroke-linecap="round"/>')
        out.append(_text(left - 12, Y(a) + 6, f"{a}°", 17, G["ink_3"], "end"))
    out.append(f'<line x1="{left}" y1="{Y(0):.1f}" x2="{left + pw}" y2="{Y(0):.1f}" stroke="{WHITE}" '
               f'stroke-opacity="0.38" stroke-width="1.2"/>')
    out.append(_text(left - 12, Y(0) + 6, "0°", 17, G["ink_3"], "end"))

    # imaging window
    shoot = [False] * len(times)
    if track.session_start and track.session_end:
        xa, xb = X(s0), X(s1)
        out.append(f'<rect x="{xa:.1f}" y="{top}" width="{max(2.0, xb - xa):.1f}" height="{ph}" '
                   f'fill="{accent}" fill-opacity="0.07"/>')
        for xv in (xa, xb):
            out.append(f'<line x1="{xv:.1f}" y1="{top}" x2="{xv:.1f}" y2="{top + ph}" stroke="{accent}" '
                       f'stroke-opacity="0.45" stroke-width="1" stroke-dasharray="2 4"/>')
        label = f'{i18n.gl("imaging", lang).upper()}  {track.session_start:%H:%M} – {track.session_end:%H:%M}'
        lw = len(label) * 16 * 0.62
        lx = min(max((xa + xb) / 2, left + lw / 2), left + pw - lw / 2)
        if subs is not None:            # one row: the label over the window, the counts on its open side
            lw += len(label) * 1.6
            row_w = lw + 28 + _sub_legend_w(subs, lang)
            if (xa + xb) / 2 <= left + pw / 2:
                x0 = min(max((xa + xb) / 2 - lw / 2, left), left + pw - row_w)
                lx, legend_x = x0 + lw / 2, x0 + lw + 28
            else:
                x1 = max(min((xa + xb) / 2 + lw / 2, left + pw), left + row_w)
                lx, legend_x = x1 - lw / 2, x1 - row_w
        out.append(_text(lx, top - 14, label, 16, accent, "middle", 600, extra='letter-spacing="1.6"'))
        shoot = [track.session_start <= t <= track.session_end for t in times]

    # Moon — only when it climbs high enough to matter; a sliver just over the horizon at
    # dusk would only clutter the corner where the object's curve starts
    moon_up = moon > 0
    if float(moon.max()) > 5.0:
        for i0, i1, is_up in _runs(list(moon_up)):
            if is_up and i1 > i0:
                pts = [(X(float(hrs[i])), Y(float(moon[i]))) for i in range(i0, i1 + 1)]
                out.append(f'<path d="{_path(pts)}" fill="none" stroke="{WHITE}" stroke-opacity="0.40" '
                           f'stroke-width="1.6" stroke-dasharray="0.5 7" stroke-linecap="round" '
                           f'clip-path="url(#nt-plot)"/>')
        k = int(np.argmax(np.where(moon_up, moon, -99)))
        mx, my = X(float(hrs[k])), Y(float(moon[k]))
        obj_y = Y(float(alt[k]))
        anchor = "end" if mx > left + pw - 120 else "start"
        for ly in (my - 10, my + 24):          # above the Moon's peak, else below it
            if abs(ly - 6 - obj_y) > 20 and top + 14 < ly < top + ph - 4:
                out.append(_text(mx + (-10 if anchor == "end" else 10), ly,
                                 f'{i18n.gl("moon", lang)} {moon_pct}%', 16, G["ink_3"], anchor, 500))
                break

    # the object: thin all night, accent while imaging
    pts = [(X(float(hh)), Y(float(a))) for hh, a in zip(hrs, alt)]
    out.append(f'<path d="{_path(pts)}" fill="none" stroke="{WHITE}" stroke-opacity="0.62" stroke-width="1.8" '
               f'stroke-linejoin="round" clip-path="url(#nt-plot)"/>')
    for i0, i1, sh in _runs(shoot):
        if sh and i1 > i0:
            seg = pts[i0:i1 + 1]
            p = _path(seg)
            out.append(f'<path d="{p} L{seg[-1][0]:.1f} {Y(0):.1f} L{seg[0][0]:.1f} {Y(0):.1f} Z" '
                       f'fill="url(#nt-fill)" clip-path="url(#nt-plot)"/>')
            out.append(f'<path d="{p}" fill="none" stroke="{accent}" stroke-width="7" stroke-opacity="0.5" '
                       f'filter="url(#nt-glow)" clip-path="url(#nt-plot)"/>')
            out.append(f'<path d="{p}" fill="none" stroke="{accent}" stroke-width="3.5" stroke-linecap="round" '
                       f'clip-path="url(#nt-plot)"/>')
    if subs is not None:
        if not (track.session_start and track.session_end):
            legend_x = left
        out.append(_sub_ticks(subs, accent, lambda hh: X(hh), lambda hh: Y(float(np.interp(hh, track.hours, track.obj_alt))),
                              track.start, t0, t1))
        out.append(_sub_legend(subs, accent, legend_x, top - 14, lang))
    k = int(np.argmax(np.where(dark_mask(track)[sel], alt, -999.0)))   # highest while dark
    if alt[k] > 0:
        kx, ky = pts[k]
        out.append(f'<circle cx="{kx:.1f}" cy="{ky:.1f}" r="4.5" fill="{WHITE}"/>')
        anchor = "end" if kx > left + pw - 150 else "start"
        out.append(_text(kx + (-12 if anchor == "end" else 12), ky - 12,
                         f'{obj_label} · {alt[k]:.0f}° · {times[k]:%H:%M}', 17, G["ink"], anchor, 500))

    # hour ticks
    step = 2 if (t1 - t0) > 7 else 1
    for t in times:
        if t.minute == 0 and t.hour % step == 0:
            x = X((t - track.start).total_seconds() / 3600)
            if left + 18 < x < left + pw - 18:
                out.append(f'<line x1="{x:.1f}" y1="{top + ph}" x2="{x:.1f}" y2="{top + ph + 6}" stroke="{WHITE}" '
                           f'stroke-opacity="0.35"/>')
                out.append(_text(x, top + ph + 30, f"{t:%H:%M}", 17, G["ink_3"], "middle"))
    out.append("</svg>")
    return "".join(out)



SUB_TICK = 9, 9                 # px: gap under the curve, tick length
SUB_LEGEND_PX = 15


def _sub_ink(accent: str) -> dict[str, tuple[str, float]]:
    """Colour and opacity of a sub's tick: used in the accent, the rest white ink, fainter the less it counts."""
    return {"u": (accent, 0.7), "s": (WHITE, 0.85), "g": (WHITE, 0.4), "-": (WHITE, 0.22)}


def _sub_ticks(subs: SubMarks, accent: str, X, Y, start: datetime, t0: float, t1: float) -> str:
    gap, length = SUB_TICK
    ink = _sub_ink(accent)
    out = ['<g stroke-width="1.3" clip-path="url(#nt-plot)">']
    for t, c in zip(subs.times, subs.use):
        hh = (t - start).total_seconds() / 3600
        if t0 <= hh <= t1:
            x, y = X(hh), Y(hh)
            colour, op = ink.get(c, ink["-"])
            out.append(f'<line x1="{x:.1f}" y1="{y + gap:.1f}" x2="{x:.1f}" y2="{y + gap + length:.1f}" '
                       f'stroke="{colour}" stroke-opacity="{op}"/>')
    out.append("</g>")
    return "".join(out)


def _sub_legend_w(subs: SubMarks, lang: str) -> float:
    items, tail = subs.legend(lang)
    return sum(10 + _text_w(s, SUB_LEGEND_PX) + 18 for _, s in items) - 18 +         (10 + _text_w(tail, SUB_LEGEND_PX) if tail else 0)


def _sub_legend(subs: SubMarks, accent: str, x: float, y: float, lang: str) -> str:
    """'▎218 used  ▎107 graded out', each count after a tick of its colour."""
    items, tail = subs.legend(lang)
    ink = _sub_ink(accent)
    out = []
    for c, s in items:
        colour, op = ink[c]
        out.append(f'<line x1="{x + 1:.1f}" y1="{y - 12:.1f}" x2="{x + 1:.1f}" y2="{y + 1:.1f}" stroke="{colour}" '
                   f'stroke-opacity="{max(op, 0.5)}" stroke-width="2.5"/>')
        out.append(_text(x + 10, y, s, SUB_LEGEND_PX, G["ink_2"], "start", 500))
        x += 10 + _text_w(s, SUB_LEGEND_PX) + 18
    if tail:
        out.append(_text(x - 8, y, tail, SUB_LEGEND_PX, G["ink_3"], "start", 500))
    return "".join(out)


# --- What's in this frame: rings and name tags over the photo ---------------------------------

TAG_H = 44                      # px, a name tag's height
TAG_NAME_PX, TAG_DIST_PX = 22, 19
TAG_PAD, TAG_GAP = 18, 10       # inside a tag: padding left and right, gap between name and distance
# where a tag may sit around its ring, best first (degrees, y down: -40 is up and to the right)
TAG_ANGLES = (0, -40, 40, 180, -140, 140, -90, 90, -20, 20, -160, 160, -65, 65, -115, 115)
TAG_REACH = (22, 56, 104, 160)  # px from the ring to the tag, nearest first


def _text_w(s: str, px: float) -> float:
    """Rough width of Inter text: capitals and digits are wide, spaces narrow."""
    em = sum(0.68 if c.isupper() else 0.62 if c.isdigit() else 0.28 if c in " .,'’·" else 0.55 for c in s)
    return em * px


TAG_ICON = 22                   # px, the icon at a tag's start
# what each kind of object looks like on its tag, drawn in currentColor (white, the accent for the main one)
TAG_ICONS = {
    # a four-pointed sparkle, like a bright star's diffraction spikes
    "star": '<path d="M11 1.5 12.5 9.5 20.5 11 12.5 12.5 11 20.5 9.5 12.5 1.5 11 9.5 9.5Z" fill="currentColor"/>'
            '<circle cx="11" cy="11" r="2.4" fill="currentColor"/>',
    # a spiral seen at an angle: a tilted disc, a fainter inner ring and a bright core
    "galaxy": '<g transform="rotate(-28 11 11)" fill="none" stroke="currentColor">'
              '<ellipse cx="11" cy="11" rx="9.5" ry="4" stroke-width="1.5"/>'
              '<ellipse cx="11" cy="11" rx="5.2" ry="2.1" stroke-width="1.2" opacity="0.6"/></g>'
              '<circle cx="11" cy="11" r="2.2" fill="currentColor"/>',
    # a ball of stars
    "cluster": '<g fill="currentColor"><circle cx="11" cy="11" r="2.2"/><circle cx="6" cy="8" r="1.4"/>'
               '<circle cx="15.5" cy="7" r="1.5"/><circle cx="7" cy="15" r="1.3"/><circle cx="15" cy="15.5" r="1.4"/>'
               '<circle cx="11" cy="4" r="1.1"/><circle cx="3.5" cy="12" r="1"/><circle cx="18.5" cy="11.5" r="1"/>'
               '<circle cx="11" cy="18.5" r="1"/></g>',
    # a soft cloud
    "nebula": '<path d="M5 15.5c-2.6 0-3.8-3.2-1.6-4.7C3 7.4 6.6 5.6 9 7.4 10.2 4 15.6 4.4 16 8.6c3 .2 3.6 4.4 1.2 5.8'
              '-.6 1-1.6 1.4-2.8 1.1H5Z" fill="currentColor" opacity="0.85"/>',
}


def tag_width(name: str, detail: str | None, icon: bool = False) -> float:
    return (2 * TAG_PAD + _text_w(name, TAG_NAME_PX) + (TAG_GAP + _text_w(detail, TAG_DIST_PX) if detail else 0)
            + (TAG_ICON + TAG_GAP - 4 if icon else 0))


def _circle_hits_rect(cx, cy, r, x0, y0, x1, y1) -> bool:
    nx, ny = min(max(cx, x0), x1), min(max(cy, y0), y1)
    return (nx - cx) ** 2 + (ny - cy) ** 2 < r * r


def place_tags(rings: list[dict], area: tuple[float, float, float, float], margin: float = 8) -> list[dict | None]:
    """A spot for each ring's name tag: beside its ring, inside `area`, clear of the other tags and as clear
    as it can be of the other rings. rings: {cx, cy, r, w} (w: the tag's width) in card px, the most
    important first. Returns, per ring, {x0, y0, x1, y1, ax, ay, lx, ly, side} or None when nothing fits:
    the tag's box, where the leader meets it, where it leaves the ring, and which way the tag grows."""
    ax0, ay0, ax1, ay1 = area
    placed: list[tuple[float, float, float, float]] = []
    leaders: list[tuple[float, float, float, float]] = []
    out: list[dict | None] = []
    for ring in rings:
        best = None
        for li, reach in enumerate(TAG_REACH):
            for ai, deg in enumerate(TAG_ANGLES):
                c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
                ax, ay = ring["cx"] + (ring["r"] + reach) * c, ring["cy"] + (ring["r"] + reach) * s
                lx, ly = ring["cx"] + ring["r"] * c, ring["cy"] + ring["r"] * s
                w = ring["w"]
                x0 = ax if c > 0.3 else ax - w if c < -0.3 else ax - w / 2
                y0 = ay - TAG_H if s < -0.3 else ay if s > 0.3 else ay - TAG_H / 2
                x1, y1 = x0 + w, y0 + TAG_H
                if x0 < ax0 or y0 < ay0 or x1 > ax1 or y1 > ay1:
                    continue
                if any(x0 < p[2] + margin and x1 > p[0] - margin and y0 < p[3] + margin and y1 > p[1] - margin
                       for p in placed):
                    continue
                leader = (lx, ly, ax, ay)
                hits = sum(_circle_hits_rect(o["cx"], o["cy"], o["r"] + 4, x0, y0, x1, y1) for o in rings)
                # a leader across another leader, through another tag or ring, or a tag over a leader: hard to read
                tangles = (sum(_segments_cross(leader, q) for q in leaders)
                           + sum(_segment_hits_rect(leader, p) for p in placed)
                           + sum(_segment_hits_rect(q, (x0, y0, x1, y1)) for q in leaders)
                           + sum(_segment_hits_circle(leader, o) for o in rings if o is not ring))
                score = hits * 40 + tangles * 50 + li * 6 + ai * 1.5
                if best is None or score < best[0]:
                    side = "left" if c > 0.3 else "right" if c < -0.3 else "center"
                    best = (score, {"x0": x0, "y0": y0, "x1": x1, "y1": y1, "ax": ax, "ay": ay, "side": side,
                                    "lx": lx, "ly": ly})
            if best is not None and best[0] < 40:      # clear of everything: no need to reach further
                break
        if best:
            b = best[1]
            placed.append((b["x0"], b["y0"], b["x1"], b["y1"]))
            leaders.append((b["lx"], b["ly"], b["ax"], b["ay"]))
        out.append(best[1] if best else None)
    return out


def _segments_cross(a: tuple, b: tuple) -> bool:
    def turn(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    p1, p2, p3, p4 = a[:2], a[2:], b[:2], b[2:]
    return turn(p1, p2, p3) * turn(p1, p2, p4) < 0 and turn(p3, p4, p1) * turn(p3, p4, p2) < 0


def _segment_points(seg: tuple, n: int = 12):
    x0, y0, x1, y1 = seg
    return [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n) for i in range(1, n)]     # the ends excluded


def _segment_hits_rect(seg: tuple, rect: tuple) -> bool:
    return any(rect[0] < x < rect[2] and rect[1] < y < rect[3] for x, y in _segment_points(seg))


def _segment_hits_circle(seg: tuple, ring: dict) -> bool:
    return any((x - ring["cx"]) ** 2 + (y - ring["cy"]) ** 2 < ring["r"] ** 2 for x, y in _segment_points(seg))


def frame_window(size: tuple[int, int], labels: list[dict], area: tuple[float, float, float, float],
                 room: float = 70, card: tuple[int, int] = (CARD_WIDTH, CARD_HEIGHT)) -> tuple[float, float, float]:
    """How to lay the photo on the frame card so every picked ring lands in `area` (with `room` round them
    for the tags): (card px per photo px, photo x and y at the card's top left corner).

    Never closer than the plain cover fit. When the objects spread further than the card's shape allows,
    the photo gets smaller than the card (down to the whole of it inside `area`) and frame_photo fills the
    rest with a blurred copy."""
    sw, sh = size
    W, H = card
    # an object bigger than the photo (M31 in a Seestar frame) only needs its middle on the card
    rs = [min(float(o.get("r") or 0) * sw, 0.1 * min(sw, sh)) for o in labels]
    bx0 = min(o["x"] * sw - r for o, r in zip(labels, rs))
    bx1 = max(o["x"] * sw + r for o, r in zip(labels, rs))
    by0 = min(o["y"] * sh - r for o, r in zip(labels, rs))
    by1 = max(o["y"] * sh + r for o, r in zip(labels, rs))
    a0, a1, a2, a3 = area
    f0, f1, f2, f3 = a0 + room, a1 + room, a2 - room, a3 - room
    fit = min((f2 - f0) / max(bx1 - bx0, 1.0), (f3 - f1) / max(by1 - by0, 1.0))
    cover = max(W / sw, H / sh)
    least = min((a2 - a0) / sw, (a3 - a1) / sh)              # the whole photo inside the area
    xs, ys = [o["x"] * sw for o in labels], [o["y"] * sh for o in labels]

    def slide(k: float) -> tuple[float, float] | None:
        """Where the photo sits at scale k: the objects centred in the area, moved as little as it takes for
        every ring centre to land at least 24 px in from the card's sides and 20 px inside the area, and for
        the photo to cover the card (or, smaller than it, to stay whole on it). None when it can't."""
        out = []
        for pos, side, view, lo, hi, want in ((xs, sw, W / k, 24, W - 24, (bx0 + bx1) / 2 - (f0 + f2) / 2 / k),
                                              (ys, sh, H / k, a1 + 20, a3 - 20, (by0 + by1) / 2 - (f1 + f3) / 2 / k)):
            first = max(max(p - hi / k for p in pos), min(0.0, side - view))
            last = min(min(p - lo / k for p in pos), max(0.0, side - view))
            if first > last:
                return None
            out.append(min(max(want, first), last))
        return out[0], out[1]

    # a hair short of filling the card: fill it if that works (no thin blurred edges); else as close as the
    # objects allow, smaller step by step until every ring is in
    k = max(min(fit, cover), least)
    if k >= 0.85 * cover and (at := slide(cover)):
        return cover, *at
    while k > least and not slide(k):
        k = max(k * 0.97, least)
    at = slide(k) or (min(0.0, sw - W / k) / 2, min(0.0, sh - H / k) / 2)
    return k, *at


def frame_photo(src: Image.Image, k: float, ox: float, oy: float,
                card: tuple[int, int] = (CARD_WIDTH, CARD_HEIGHT)) -> Image.Image:
    """The photo at k card px per photo px with (ox, oy) at the top left corner; where it doesn't reach the
    card's edges, a blurred, darker copy of itself fills in, with a soft seam."""
    from PIL import ImageDraw, ImageEnhance, ImageFilter

    W, H = card
    sw, sh = src.size
    px, py = round(-ox * k), round(-oy * k)
    fg = src.resize((max(1, round(sw * k)), max(1, round(sh * k))), Image.Resampling.LANCZOS)
    if px <= 0 and py <= 0 and px + fg.width >= W and py + fg.height >= H:
        return fg.crop((-px, -py, -px + W, -py + H))
    scale = max(W / sw, H / sh)
    bw, bh = round(sw * scale), round(sh * scale)
    bg = src.resize((bw, bh), Image.Resampling.BILINEAR).crop(((bw - W) // 2, (bh - H) // 2, (bw - W) // 2 + W,
                                                                 (bh - H) // 2 + H))
    bg = ImageEnhance.Brightness(bg.filter(ImageFilter.GaussianBlur(24))).enhance(0.75)
    mask = Image.new("L", fg.size, 0)
    # feather only the edges that show on the card
    ImageDraw.Draw(mask).rectangle((24 if px > 0 else -40, 24 if py > 0 else -40,
                                    fg.width - (25 if px + fg.width < W else -40),
                                    fg.height - (25 if py + fg.height < H else -40)), fill=255)
    bg.paste(fg, (px, py), mask.filter(ImageFilter.GaussianBlur(12)))
    return bg

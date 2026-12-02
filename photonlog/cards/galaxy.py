"""Galactic position: real l, b and 3-D position from astropy, drawn as a
top-down polar "radar" (angle = galactic longitude, radius = log distance)."""

from __future__ import annotations

import math
from dataclasses import dataclass

import astropy.units as u
from astropy.coordinates import Galactocentric, SkyCoord

from . import i18n
from .config import DESIGN, GC_DISTANCE_KPC, GC_DISTANCE_LY
from ..core.catalog import ObjectInfo, format_distance

MW_DISC_RADIUS_LY = 50_000       # roughly where "inside the Milky Way" stops making sense


def ring_label(v: float, lang: str = "en") -> str:
    return format_distance(v, lang) if v >= 1e6 else f"{v:,.0f} {'al' if lang == 'es' else 'ly'}"


@dataclass(frozen=True)
class GalacticPosition:
    l_deg: float
    b_deg: float
    distance_ly: float
    r_gc_ly: float          # distance from the Galactic Center
    z_ly: float             # height above (+) / below (−) the galactic plane
    inside_mw: bool
    x_ly: float = 0.0       # Galactocentric x (Sun → GC direction is +x, the Sun sits at x ≈ −26,500 ly)
    y_ly: float = 0.0       # Galactocentric y (toward l = 90°, the direction of galactic rotation)

    @property
    def l_label(self) -> str:
        return f"{self.l_deg:.2f}°"

    @property
    def b_label(self) -> str:
        sign = "+" if self.b_deg >= 0 else "−"
        return f"{sign}{abs(self.b_deg):.2f}°"

    @property
    def z_label(self) -> str:
        return z_label(self, "en")


def z_label(pos: "GalacticPosition", lang: str = "en") -> str:
    if not pos.inside_mw:
        return i18n.t("outside_mw_disc", lang)
    key = "above_the_plane" if pos.z_ly >= 0 else "below_the_plane"
    return f"{format_distance(abs(pos.z_ly), lang)} {i18n.t(key, lang)}"


def galactic_position(obj: ObjectInfo) -> GalacticPosition:
    """l, b from RA/Dec; 3-D position needs a distance (raise if missing)."""
    if not obj.distance_ly:
        raise ValueError(f"{obj.id} has no distance; the galactic position card needs one.")
    c = SkyCoord(ra=obj.ra_deg * u.deg, dec=obj.dec_deg * u.deg, distance=obj.distance_ly * u.lyr, frame="icrs")
    gal = c.galactic
    gc = c.transform_to(Galactocentric(galcen_distance=GC_DISTANCE_KPC * u.kpc))
    x, y, z = (gc.x.to(u.lyr).value, gc.y.to(u.lyr).value, gc.z.to(u.lyr).value)
    return GalacticPosition(
        l_deg=float(gal.l.deg), b_deg=float(gal.b.deg), distance_ly=float(obj.distance_ly),
        r_gc_ly=float(math.sqrt(x * x + y * y + z * z)), z_ly=float(z),
        inside_mw=float(obj.distance_ly) < MW_DISC_RADIUS_LY,
        x_ly=float(x), y_ly=float(y),
    )


@dataclass(frozen=True)
class RadarGeometry:
    cx: int = 540
    cy: int = 770
    radius: int = 390
    r0_ly: float = 10.0     # the Sun sits at the centre; 10 ly is the innermost plotted distance


def build_radar_svg(obj: ObjectInfo, pos: GalacticPosition, geom: RadarGeometry = RadarGeometry(),
                    lang: str = "en", d: dict = DESIGN) -> str:
    """`d` is the palette and font (Option 1's DESIGN, or glass.svg_design for the glass cards)."""
    g = geom
    mono = f"'{d['font_mono']}', 'Cascadia Mono', Consolas, monospace"

    # radial scale: log10, from r0 at the centre to r_max at the outer ring
    r_max = max(1e5, 10 ** math.ceil(math.log10(pos.distance_ly * 1.3)))
    lo, hi = math.log10(g.r0_ly), math.log10(r_max)

    def r_of(dist_ly: float) -> float:
        return max(0.0, (math.log10(dist_ly) - lo) / (hi - lo)) * g.radius

    def xy(l_deg: float, r: float) -> tuple[float, float]:
        # l = 0° (Galactic Center) straight up; l increases counter-clockwise (view from the north galactic pole)
        a = math.radians(l_deg)
        return g.cx - r * math.sin(a), g.cy - r * math.cos(a)

    W, H = 1080, 1350
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
             f'font-family="{mono}" class="radar">']

    # rings: decades solid, 5× dotted; labels along the l = 210° radial. The 5× rings are
    # only labelled when a decade is wide enough for two labels not to collide.
    label_l = 210.0
    px_per_decade = g.radius / (hi - lo)
    label_fives = px_per_decade >= 85
    for dec in range(2, int(math.log10(r_max)) + 1):
        for k, dash in ((1, ""), (5, ' stroke-dasharray="2 6"')):
            v = k * 10 ** dec
            if v > r_max or v < g.r0_ly:
                continue
            r = r_of(v)
            parts.append(f'<circle cx="{g.cx}" cy="{g.cy}" r="{r:.1f}" fill="none" stroke="{d["grid"]}" '
                         f'stroke-width="{1.5 if k == 1 else 1}"{dash}/>')
            if k == 1 or label_fives:
                lx, ly = xy(label_l, r)
                parts.append(f'<text x="{lx + 6:.1f}" y="{ly - 4:.1f}" font-size="13" fill="{d["text_muted"]}" '
                             f'paint-order="stroke" stroke="{d["bg"]}" stroke-width="6">{ring_label(v, lang)}</text>')
    # outer ring and radials every 30°, ticks every 10°
    parts.append(f'<circle cx="{g.cx}" cy="{g.cy}" r="{g.radius}" fill="none" stroke="{d["horizon"]}" stroke-width="1.5"/>')
    for l_deg in range(0, 360, 10):
        x1, y1 = xy(l_deg, g.radius)
        if l_deg % 30 == 0:
            parts.append(f'<line x1="{g.cx}" y1="{g.cy}" x2="{x1:.1f}" y2="{y1:.1f}" stroke="{d["grid"]}" stroke-width="1.5"/>')
            tx, ty = xy(l_deg, g.radius + 26)
            parts.append(f'<text x="{tx:.1f}" y="{ty + 5:.1f}" font-size="14" fill="{d["text_muted"]}" '
                         f'text-anchor="middle">{l_deg}°</text>')
        else:
            x0, y0 = xy(l_deg, g.radius - 6)
            parts.append(f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" stroke="{d["horizon"]}" stroke-width="1"/>')

    # Galactic Center distance ring (dashed) and the GC itself at l = 0
    r_gc = r_of(GC_DISTANCE_LY)
    parts.append(f'<circle cx="{g.cx}" cy="{g.cy}" r="{r_gc:.1f}" fill="none" stroke="{d["horizon"]}" '
                 f'stroke-width="1.5" stroke-dasharray="6 6"/>')
    gx, gy = xy(0, r_gc)
    parts.append(f'<g stroke="{d["text"]}" stroke-width="1.5"><line x1="{gx - 12:.1f}" y1="{gy:.1f}" x2="{gx + 12:.1f}" y2="{gy:.1f}"/>'
                 f'<line x1="{gx:.1f}" y1="{gy - 12:.1f}" x2="{gx:.1f}" y2="{gy + 12:.1f}"/>'
                 f'<circle cx="{gx:.1f}" cy="{gy:.1f}" r="6" fill="none"/></g>')
    parts.append(f'<text x="{gx + 18:.1f}" y="{gy + 5:.1f}" font-size="14" letter-spacing="1" fill="{d["text"]}" '
                 f'paint-order="stroke" stroke="{d["bg"]}" stroke-width="6">{i18n.t("galactic_center", lang)} · {format_distance(GC_DISTANCE_LY, lang)}</text>')

    # the Sun
    parts.append(f'<circle cx="{g.cx}" cy="{g.cy}" r="5" fill="{d["text"]}"/>')
    parts.append(f'<text x="{g.cx + 12}" y="{g.cy + 18}" font-size="14" letter-spacing="1" fill="{d["text"]}">{i18n.t("sun_label", lang)}</text>')

    # the object: dashed Hα radial from the Sun, marker, label on the outward side
    r_obj = r_of(pos.distance_ly)
    ox, oy = xy(pos.l_deg, r_obj)
    parts.append(f'<line x1="{g.cx}" y1="{g.cy}" x2="{ox:.1f}" y2="{oy:.1f}" stroke="{d["halpha"]}" '
                 f'stroke-width="1.5" stroke-dasharray="4 6" opacity="0.7"/>')
    parts.append(f'<circle cx="{ox:.1f}" cy="{oy:.1f}" r="8" fill="{d["halpha"]}"/>')
    parts.append(f'<circle cx="{ox:.1f}" cy="{oy:.1f}" r="15" fill="none" stroke="{d["halpha"]}" stroke-width="1.5" opacity="0.6"/>')

    # label placement, in order of preference: outward horizontal side (away from the Sun),
    # centred above/below the marker, then the inward side — first one that stays on the card
    label = f"{obj.id} · l {pos.l_label} · b {pos.b_label}"
    w = len(label) * 16 * 0.6
    gauge_w = 40
    fits_right = ox + 30 + w + gauge_w + 20 < W - 40
    fits_left = ox - 30 - w - gauge_w - 20 > 44
    fits_centre = ox - w / 2 - 10 > 44 and ox + w / 2 + gauge_w + 20 < W - 40
    outward_right = ox >= g.cx
    if outward_right and fits_right:
        mode = "right"
    elif not outward_right and fits_left:
        mode = "left"
    elif fits_centre:
        mode = "below" if oy >= g.cy else "above"
    else:
        mode = "right" if fits_right else "left"

    if mode in ("right", "left"):
        sgn = 1 if mode == "right" else -1
        tx = ox + sgn * 30
        anchor = "start" if mode == "right" else "end"
        ty = oy - 6 if oy < g.cy else oy + 12
        parts.append(f'<line x1="{ox + sgn * 16:.1f}" y1="{oy:.1f}" x2="{ox + sgn * 26:.1f}" y2="{oy:.1f}" '
                     f'stroke="{d["halpha"]}" stroke-width="1.5"/>')
        gauge_x = tx + sgn * (w + 22)
    else:
        tx, anchor = ox, "middle"
        ty = oy + 54 if mode == "below" else oy - 38
        y0, y1 = (oy + 16, oy + 34) if mode == "below" else (oy - 16, oy - 34)
        parts.append(f'<line x1="{ox:.1f}" y1="{y0:.1f}" x2="{ox:.1f}" y2="{y1:.1f}" stroke="{d["halpha"]}" stroke-width="1.5"/>')
        gauge_x = ox + w / 2 + 22
    parts.append(f'<text x="{tx:.1f}" y="{ty:.1f}" font-size="16" letter-spacing="1" fill="{d["halpha"]}" text-anchor="{anchor}" '
                 f'paint-order="stroke" stroke="{d["bg"]}" stroke-width="6">{label}</text>')

    # galactic latitude gauge next to the label: a bubble level, +b up, −b down
    gauge_y = ty - 6
    off = -pos.b_deg / 90 * 22
    parts.append(f'<g stroke="{d["horizon"]}" stroke-width="1.5">'
                 f'<line x1="{gauge_x:.1f}" y1="{gauge_y - 24:.1f}" x2="{gauge_x:.1f}" y2="{gauge_y + 24:.1f}"/>'
                 f'<line x1="{gauge_x - 6:.1f}" y1="{gauge_y:.1f}" x2="{gauge_x + 6:.1f}" y2="{gauge_y:.1f}"/></g>')
    parts.append(f'<circle cx="{gauge_x:.1f}" cy="{gauge_y + off:.1f}" r="4.5" fill="{d["oiii"]}"/>')
    parts.append(f'<text x="{gauge_x:.1f}" y="{gauge_y + 40:.1f}" font-size="12" fill="{d["oiii"]}" text-anchor="middle">b</text>')

    parts.append("</svg>")
    return "".join(parts)

"""The Milky Way to scale with the Galactic Center in the middle: a 100,000 ly disc
with its thickness and bulge, the Sun 26,500 ly out on its orbit, and the object at
its real Galactocentric x, y, z — linear scale, unlike the two Sun-centred cards.

Below the oblique disc sits a second panel: for objects inside the galaxy an edge-on
view (height above the plane read as a plain vertical offset), for galaxies a
zoomed-out linear ruler from the Milky Way to the object, both drawn to size."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from . import i18n
from .config import DESIGN, GC_DISTANCE_LY
from .galaxy import GalacticPosition, ring_label, z_label
from .galaxy3d import View
from ..core.catalog import ObjectInfo, format_distance

MW_RADIUS_LY = 50_000            # stellar disc, ≈ 100,000 ly across
MW_HALF_THICKNESS_LY = 1_000     # thin disc, ± ~300 pc
BULGE_RADIUS_LY = 5_000
BULGE_HEIGHT_LY = 2_500
SUN_Z_LY = 68                    # astropy's default z_sun (20.8 pc)
MAP_LIMIT_LY = 1.25 * MW_RADIUS_LY   # objects farther out in the plane than this are drawn as a direction arrow
MAP_HEIGHT_LY = 40_000               # … or higher above / below it than this


@dataclass(frozen=True)
class MapGeometry:
    cx: int = 540
    cy: int = 600
    radius: int = 370          # px for MW_RADIUS_LY
    tilt_deg: float = 38.0     # camera elevation above the plane, on the Sun's side of the GC
    azimuth_deg: float = 25.0  # camera turned this far off the Sun–GC line, so the edge-on view separates the two
    strip_top: int = 876       # divider above the second panel
    strip_mid: int = 1050      # default baseline (galactic plane / distance line) of the second panel
    strip_inner: int = 914     # first usable row below the panel's kicker
    strip_bottom: int = 1192   # last usable row above the readouts


def disc_diameters(distance_ly: float) -> str:
    """'25×' — how many Milky Way diameters (100,000 ly) away an object is."""
    n = distance_ly / (2 * MW_RADIUS_LY)
    return f"{n:.0f}×" if n >= 10 else f"{n:.1f}×"


def physical_size_ly(obj: ObjectInfo) -> float | None:
    """Major axis in light-years from the catalog's angular size and distance."""
    if not obj.size_arcmin or not obj.distance_ly:
        return None
    major = re.split(r"\s*[x×]\s*", str(obj.size_arcmin))[0]
    try:
        return float(obj.distance_ly) * math.radians(float(major) / 60)
    except ValueError:
        return None


def _nice_step(span: float) -> float:
    """Largest 1/2/5 × 10ⁿ step that gives at least two ticks across `span`."""
    best = 10 ** math.floor(math.log10(span))
    for step in (best * 5, best * 2, best, best / 2, best / 5):
        if span / step >= 2:
            return step
    return best / 5


def _text(d: dict, x: float, y: float, s: str, size: int = 13, fill: str | None = None, anchor: str = "start",
          spacing: float = 0, opacity: float = 1.0) -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" letter-spacing="{spacing}" fill="{fill or d["text_muted"]}" '
            f'text-anchor="{anchor}" opacity="{opacity}" paint-order="stroke" stroke="{d["bg"]}" stroke-width="6">{s}</text>')


def _place_label(ox: float, oy: float, label: str, cx: float, cy: float, W: int, px: int = 16,
                 prefer: str | None = None) -> tuple[float, float, str, str]:
    """(x, y, anchor, mode): outward horizontal side first, then centred above/below, then inward."""
    w = len(label) * (px * 0.6 + 1)                               # JetBrains Mono advance + 1 px letter-spacing
    fits_right = ox + 30 + w + 20 < W - 40
    fits_left = ox - 30 - w - 20 > 44
    fits_centre = ox - w / 2 - 10 > 44 and ox + w / 2 + 20 < W - 40
    outward_right = ox >= cx if prefer is None else prefer == "right"
    if outward_right and fits_right:
        mode = "right"
    elif not outward_right and fits_left:
        mode = "left"
    elif fits_centre and prefer is None:
        mode = "below" if oy >= cy else "above"
    else:
        mode = "right" if fits_right else "left"
    if mode == "right":
        return ox + 30, (oy - 6 if oy < cy else oy + 12), "start", mode
    if mode == "left":
        return ox - 30, (oy - 6 if oy < cy else oy + 12), "end", mode
    return ox, (oy + 54 if mode == "below" else oy - 38), "middle", mode


def build_map_svg(obj: ObjectInfo, pos: GalacticPosition, geom: MapGeometry = MapGeometry(),
                  lang: str = "en", d: dict = DESIGN) -> str:
    """`d` is the palette and font (Option 1's DESIGN, or glass.svg_design for the glass cards)."""
    g = geom
    v = View(g)                  # same camera as the 3-D card: GC side is "up", l = 90° is left
    R = g.radius
    k = R / MW_RADIUS_LY         # px per light-year
    mono = f"'{d['font_mono']}', 'Cascadia Mono', Consolas, monospace"

    def px(x_ly: float, y_ly: float, z_ly: float) -> tuple[float, float, float]:
        return x_ly * k, y_ly * k, z_ly * k

    def ellipse(r_ly: float, z_ly: float, style: str) -> str:
        r = r_ly * k
        return (f'<ellipse cx="{g.cx}" cy="{g.cy - z_ly * k * v.ct:.1f}" rx="{r:.1f}" ry="{r * v.st:.1f}" {style}/>')

    W, H = 1080, 1350
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
             f'font-family="{mono}" class="radar">',
             '<defs>'
             f'<radialGradient id="disc"><stop offset="0" stop-color="{d["text"]}" stop-opacity="0.30"/>'
             f'<stop offset="0.3" stop-color="{d["text"]}" stop-opacity="0.12"/>'
             f'<stop offset="0.7" stop-color="{d["text"]}" stop-opacity="0.06"/>'
             f'<stop offset="1" stop-color="{d["text"]}" stop-opacity="0.025"/></radialGradient>'
             f'<radialGradient id="bulge"><stop offset="0" stop-color="{d["text"]}" stop-opacity="0.5"/>'
             f'<stop offset="1" stop-color="{d["text"]}" stop-opacity="0"/></radialGradient>'
             f'<linearGradient id="edge"><stop offset="0" stop-color="{d["text"]}" stop-opacity="0.04"/>'
             f'<stop offset="0.5" stop-color="{d["text"]}" stop-opacity="0.35"/>'
             f'<stop offset="1" stop-color="{d["text"]}" stop-opacity="0.04"/></linearGradient>'
             f'<radialGradient id="other"><stop offset="0" stop-color="{d["halpha"]}" stop-opacity="0.55"/>'
             f'<stop offset="1" stop-color="{d["halpha"]}" stop-opacity="0"/></radialGradient>'
             '</defs>']

    # --- the disc as a thin slab: underside, front wall between the two rims, lit top surface ---
    ry = R * v.st
    dz = MW_HALF_THICKNESS_LY * k * v.ct
    top, bot = g.cy - dz, g.cy + dz
    parts.append(ellipse(MW_RADIUS_LY, -MW_HALF_THICKNESS_LY,
                         f'fill="{d["text"]}" fill-opacity="0.04" stroke="{d["horizon"]}" stroke-width="1" opacity="0.7"'))
    parts.append(f'<path d="M{g.cx + R},{top:.1f} A{R},{ry:.1f} 0 0 1 {g.cx - R},{top:.1f} L{g.cx - R},{bot:.1f} '
                 f'A{R},{ry:.1f} 0 0 0 {g.cx + R},{bot:.1f} Z" fill="{d["text"]}" fill-opacity="0.09"/>')
    parts.append(ellipse(MW_RADIUS_LY, MW_HALF_THICKNESS_LY, f'fill="url(#disc)" stroke="{d["horizon"]}" stroke-width="1.5"'))

    # rings every 10,000 ly from the GC on the mid-plane, labelled down-right; the Sun's orbit dashed
    for r_ly in (10_000, 20_000, 30_000, 40_000):
        parts.append(ellipse(r_ly, 0, f'fill="none" stroke="{d["horizon"]}" stroke-width="1" opacity="0.45"'))
    parts.append(ellipse(GC_DISTANCE_LY, 0, f'fill="none" stroke="{d["horizon"]}" stroke-width="1.5" stroke-dasharray="6 6"'))
    for r_ly in (10_000, 20_000, 30_000, 40_000, 50_000):
        a = math.radians(-140)                                 # down-right, clear of the GC label and the Sun
        lx, ly = v.project(px(r_ly * math.cos(a), r_ly * math.sin(a), 0))
        parts.append(_text(d, lx + 6, ly - 3, ring_label(r_ly, lang)))

    # the bulge: an oblate spheroid, projected as a soft ellipse
    a_px, c_px = BULGE_RADIUS_LY * k, BULGE_HEIGHT_LY * k
    parts.append(f'<ellipse cx="{g.cx}" cy="{g.cy}" rx="{a_px:.1f}" '
                 f'ry="{math.hypot(a_px * v.st, c_px * v.ct):.1f}" fill="url(#bulge)"/>')

    # --- Galactic Center and the Sun ---
    parts.append(f'<g stroke="{d["text"]}" stroke-width="1.5"><line x1="{g.cx - 12}" y1="{g.cy}" x2="{g.cx + 12}" y2="{g.cy}"/>'
                 f'<line x1="{g.cx}" y1="{g.cy - 12}" x2="{g.cx}" y2="{g.cy + 12}"/>'
                 f'<circle cx="{g.cx}" cy="{g.cy}" r="6" fill="none"/></g>')
    parts.append(_text(d, g.cx + 18, g.cy + 5, i18n.t("galactic_center", lang), 14, d["text"], spacing=1))
    sun3 = px(-GC_DISTANCE_LY, 0.0, SUN_Z_LY)
    sx, sy = v.project(sun3)

    # --- the object: at its real place when it is on the map, otherwise a direction arrow off it ---
    on_map = math.hypot(pos.x_ly, pos.y_ly) <= MAP_LIMIT_LY and abs(pos.z_ly) <= MAP_HEIGHT_LY
    if on_map:
        label = f"{obj.id} · {obj.distance_label} {i18n.t('from_the_sun', lang)}"
        p3 = px(pos.x_ly, pos.y_ly, pos.z_ly)
        ox, oy = v.project(p3)
        fx, fy = v.project((p3[0], p3[1], 0.0))
        sun_dx, sun_anchor = (-14, "end") if ox >= sx else (14, "start")
        near_sun = math.hypot(ox - sx, oy - sy) < 26                # nearby nebulae sit on the Sun at this scale
        if abs(oy - fy) >= 3:
            parts.append(f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{fx:.1f}" y2="{fy:.1f}" stroke="{d["halpha"]}" '
                         f'stroke-width="1.5" stroke-dasharray="2 5" opacity="0.4"/>')
            parts.append(f'<circle cx="{fx:.1f}" cy="{fy:.1f}" r="4" fill="none" stroke="{d["halpha"]}" stroke-width="1.5" opacity="0.8"/>')
            parts.append(f'<line x1="{fx:.1f}" y1="{fy:.1f}" x2="{ox:.1f}" y2="{oy:.1f}" stroke="{d["halpha"]}" stroke-width="1.5" opacity="0.9"/>')
        parts.append(f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ox:.1f}" y2="{oy:.1f}" stroke="{d["halpha"]}" '
                     f'stroke-width="1.5" stroke-dasharray="4 6" opacity="0.7"/>')
        _gc_triangle(parts, pos, (ox, oy), (fx, fy), g, lang, d)
        r_dot, r_halo = (6, 12) if near_sun else (8, 15)
        parts.append(f'<circle cx="{ox:.1f}" cy="{oy:.1f}" r="{r_dot}" fill="{d["halpha"]}"/>')
        parts.append(f'<circle cx="{ox:.1f}" cy="{oy:.1f}" r="{r_halo}" fill="none" stroke="{d["halpha"]}" stroke-width="1.5" opacity="0.6"/>')
        tx, ty, anchor, mode = _place_label(ox, oy, label, g.cx, g.cy, W)
    else:
        label = f"{obj.id} · {obj.distance_label} · {i18n.t('off_the_map', lang)}"
        # unit direction Sun → object, projected; the arrow runs from the Sun to the edge of the map area
        dx, dy, dzz = pos.x_ly + GC_DISTANCE_LY, pos.y_ly, pos.z_ly - SUN_Z_LY
        n = math.sqrt(dx * dx + dy * dy + dzz * dzz)
        ex, ey = v.project((sun3[0] + dx / n * 1000, sun3[1] + dy / n * 1000, sun3[2] + dzz / n * 1000))
        vx, vy = ex - sx, ey - sy
        vn = math.hypot(vx, vy)
        if vn < 1.0:                                           # looking straight down the line of sight
            vx, vy, vn = 0.0, -1.0, 1.0
        vx, vy = vx / vn, vy / vn
        x0, x1, y0, y1 = 100.0, W - 100.0, 380.0, g.strip_top - 26.0
        t = min(t for t in ((x0 - sx) / vx if vx < 0 else (x1 - sx) / vx if vx > 0 else math.inf,
                            (y0 - sy) / vy if vy < 0 else (y1 - sy) / vy if vy > 0 else math.inf))
        ox, oy = sx + vx * t, sy + vy * t
        sun_dx, sun_anchor = (-14, "end") if vx >= 0 else (14, "start")
        parts.append(f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ox:.1f}" y2="{oy:.1f}" stroke="{d["halpha"]}" '
                     f'stroke-width="1.5" stroke-dasharray="4 6" opacity="0.8"/>')
        nx, ny = -vy, vx
        parts.append(f'<path d="M{ox:.1f},{oy:.1f} L{ox - vx * 18 + nx * 7:.1f},{oy - vy * 18 + ny * 7:.1f} '
                     f'L{ox - vx * 18 - nx * 7:.1f},{oy - vy * 18 - ny * 7:.1f} Z" fill="{d["halpha"]}"/>')
        tx, ty, anchor, mode = _place_label(ox, oy, label, g.cx, g.cy, W, prefer="right" if vx >= 0 else "left")
        ty = oy + 5

    parts.append(f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="5" fill="{d["text"]}"/>')
    parts.append(_text(d, sx + sun_dx, sy + 5, i18n.t("sun_label", lang), 14, d["text"], sun_anchor, spacing=1))

    if mode in ("right", "left"):
        sgn = 1 if mode == "right" else -1
        parts.append(f'<line x1="{ox + sgn * 16:.1f}" y1="{oy:.1f}" x2="{ox + sgn * 26:.1f}" y2="{oy:.1f}" '
                     f'stroke="{d["halpha"]}" stroke-width="1.5"/>')
    else:
        sgn = 1
        ya, yb = (oy + 16, oy + 34) if mode == "below" else (oy - 16, oy - 34)
        parts.append(f'<line x1="{ox:.1f}" y1="{ya:.1f}" x2="{ox:.1f}" y2="{yb:.1f}" stroke="{d["halpha"]}" stroke-width="1.5"/>')
    parts.append(_text(d, tx, ty, label, 16, d["halpha"], anchor, spacing=1))

    # height tag on the stem, slid along it until it clears the GALACTIC CENTER row
    if on_map and abs(oy - fy) >= 44:
        side = 1 if ox >= g.cx else -1                            # away from the GC, clear of the triangle's labels
        tag = z_label(pos, lang)
        tag_w = len(tag) * 13 * 0.6
        tx0 = ox + side * 14
        tag_x0, tag_x1 = (tx0, tx0 + tag_w) if side > 0 else (tx0 - tag_w, tx0)
        gc_x0, gc_x1 = g.cx - 12, g.cx + 18 + len(i18n.t("galactic_center", lang)) * 14 * 0.6
        zy = (oy + fy) / 2
        for frac in (0.5, 0.3, 0.7, 0.15, 0.85):
            zy = fy + (oy - fy) * frac
            if not (tag_x0 < gc_x1 and tag_x1 > gc_x0 and abs(zy - g.cy) < 18):
                break
        parts.append(_text(d, tx0, zy + 5, tag, 13, d["halpha"], "start" if side > 0 else "end", opacity=0.85))

    # --- second panel ---
    parts.append(f'<line x1="70" y1="{g.strip_top}" x2="{W - 64}" y2="{g.strip_top}" stroke="{d["grid"]}" stroke-width="1"/>')
    if on_map:
        _edge_on_strip(parts, obj, pos, g, v, k, (ox, oy + r_halo + 4), lang, d)
    else:
        _zoom_out_strip(parts, obj, pos, g, lang, d)

    parts.append("</svg>")
    return "".join(parts)


def _gc_triangle(parts: list[str], pos: GalacticPosition, obj_xy: tuple[float, float], foot_xy: tuple[float, float],
                 g: MapGeometry, lang: str = "en", d: dict = DESIGN) -> None:
    """The headline's GC distance drawn as what it is: from the Galactic Center a solid line along the disc to the
    point under (or over) the object, the stem up or down to it, and the dashed straight line, each labelled."""
    (ox, oy), (fx, fy) = obj_xy, foot_xy
    cx, cy = float(g.cx), float(g.cy)

    def label(a: tuple[float, float], b: tuple[float, float], away: tuple[float, float], s: str) -> None:
        """`s` beside segment a → b on the side away from `away`; b is the object end, kept clear of its halo."""
        seg = math.hypot(b[0] - a[0], b[1] - a[1])
        half_w = len(s) * 13 * 0.28
        t = 1 - max(0.5, min((half_w + 26) / seg, 0.75)) if seg > 0 else 0.5    # share of the way from a to b
        mx, my = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        nx, ny = -(b[1] - a[1]), b[0] - a[0]
        n = math.hypot(nx, ny) or 1.0
        nx, ny = nx / n, ny / n
        if (away[0] - mx) * nx + (away[1] - my) * ny > 0:      # the side away from the third corner
            nx, ny = -nx, -ny
        anchor = "middle" if abs(nx) < 0.5 else ("start" if nx > 0 else "end")
        parts.append(_text(d, mx + nx * 12, my + ny * 12 + 4 + (ny > 0.5) * 6, s, 13, d["text"], anchor, opacity=0.9))

    in_disc, r_gc = format_distance(math.hypot(pos.x_ly, pos.y_ly), lang), format_distance(pos.r_gc_ly, lang)
    flat = abs(oy - fy) < 12 or in_disc == r_gc                   # close to the plane: the two lines are one
    if math.hypot(ox - cx, oy - cy) < 70:                         # too close to the center to say anything
        return
    if not flat:
        parts.append(f'<line x1="{cx}" y1="{cy}" x2="{fx:.1f}" y2="{fy:.1f}" stroke="{d["text"]}" '
                     f'stroke-width="1.5" opacity="0.55"/>')
        if math.hypot(fx - cx, fy - cy) >= 70:
            label((cx, cy), (fx, fy), (ox, oy), i18n.t("along_the_disc_tag", lang, d=in_disc))
    parts.append(f'<line x1="{cx}" y1="{cy}" x2="{ox:.1f}" y2="{oy:.1f}" stroke="{d["text"]}" '
                 f'stroke-width="1.5" stroke-dasharray="7 5" opacity="0.75"/>')
    label((cx, cy), (ox, oy), (fx, fy) if not flat else (cx + 300, cy + 300),   # flat: up-left, clear of the ring labels
          i18n.t("straight_line_tag", lang, d=r_gc))


def _kicker(parts: list[str], g: MapGeometry, title: str, note: str, d: dict = DESIGN) -> None:
    parts.append(_text(d, 70, g.strip_top + 30, title, 13, d["oiii"], spacing=2.5))
    parts.append(_text(d, 70 + len(title) * (13 * 0.6 + 2.5) + 18, g.strip_top + 30, note, 13, d["text_secondary"]))


def _edge_on_strip(parts: list[str], obj: ObjectInfo, pos: GalacticPosition, g: MapGeometry, v: View, k: float,
                   guide_from: tuple[float, float], lang: str = "en", d: dict = DESIGN) -> None:
    """The map's own camera lowered to the plane: same azimuth, tilt 0, same scale — so the object sits on the
    same vertical line as in the map above (a dotted guide joins the two) and its height above the plane is a
    plain vertical offset. The baseline slides down or up to make room for tall stems; only if that is not
    enough does the strip shrink, and then the guide is dropped and the kicker says so."""
    cx = g.cx
    up_room = g.strip_mid - g.strip_inner - 14
    down_room = g.strip_bottom - g.strip_mid - 14
    h = pos.z_ly * k                                              # stem height in map pixels, + up
    y0, ks = g.strip_mid, k
    if h > up_room:
        y0 = g.strip_bottom - 14
    elif -h > down_room:
        y0 = g.strip_inner + 14
    if abs(h) > g.strip_bottom - g.strip_inner - 28:              # taller than the whole panel
        y0, ks = g.strip_mid, (g.strip_mid - g.strip_inner - 14) / abs(pos.z_ly)
    aligned = ks == k
    _kicker(parts, g, i18n.t("edge_on_view", lang), i18n.t("edge_on_note", lang)
            + (i18n.t("reduced_to_fit", lang) if not aligned else ""), d)
    if aligned:
        parts.append(f'<line x1="{guide_from[0]:.1f}" y1="{guide_from[1]:.1f}" x2="{guide_from[0]:.1f}" '
                     f'y2="{y0 - pos.z_ly * ks - 18:.1f}" stroke="{d["halpha"]}" stroke-width="1" '
                     f'stroke-dasharray="2 6" opacity="0.4"/>')

    R = MW_RADIUS_LY * ks
    parts.append(f'<line x1="100" y1="{y0}" x2="{1080 - 100}" y2="{y0}" stroke="{d["horizon"]}" stroke-width="1" '
                 f'stroke-dasharray="2 6" opacity="0.6"/>')
    parts.append(f'<ellipse cx="{cx}" cy="{y0}" rx="{R:.1f}" ry="{max(3.0, MW_HALF_THICKNESS_LY * ks):.1f}" '
                 f'fill="url(#edge)" stroke="{d["horizon"]}" stroke-width="1"/>')
    parts.append(f'<ellipse cx="{cx}" cy="{y0}" rx="{BULGE_RADIUS_LY * ks:.1f}" ry="{BULGE_HEIGHT_LY * ks:.1f}" fill="url(#bulge)"/>')

    # height ruler at the right: ticks every 10 kly (coarser when the strip is reduced), as far as there is room
    step = 10_000 if 10_000 * ks >= 34 else 20_000 if 20_000 * ks >= 34 else 50_000
    n_up = int((y0 - g.strip_inner) / (step * ks))
    n_down = int((g.strip_bottom - y0) / (step * ks))
    rx = 1080 - 92
    parts.append(f'<line x1="{rx}" y1="{y0 - n_up * step * ks:.1f}" x2="{rx}" y2="{y0 + n_down * step * ks:.1f}" '
                 f'stroke="{d["horizon"]}" stroke-width="1"/>')
    for i in range(-n_down, n_up + 1):
        ty = y0 - i * step * ks
        parts.append(f'<line x1="{rx - 5}" y1="{ty:.1f}" x2="{rx + 5}" y2="{ty:.1f}" stroke="{d["horizon"]}" stroke-width="1"/>')
        label = "0" if i == 0 else f"{'+' if i > 0 else '−'}{format_distance(abs(i) * step, lang)}"
        parts.append(_text(d, rx - 12, ty + 4, label, 12, anchor="end"))

    # GC, Sun, object — horizontal positions from the map's camera (turned, then projected at tilt 0)
    def sx_of(x_ly: float, y_ly: float) -> float:
        return cx - v.turn((x_ly, y_ly, 0.0))[1] * ks

    labels_y = y0 + 34 if y0 + 34 <= g.strip_bottom else y0 - 26
    parts.append(f'<g stroke="{d["text"]}" stroke-width="1.5"><line x1="{cx - 9}" y1="{y0}" x2="{cx + 9}" y2="{y0}"/>'
                 f'<line x1="{cx}" y1="{y0 - 9}" x2="{cx}" y2="{y0 + 9}"/><circle cx="{cx}" cy="{y0}" r="4.5" fill="none"/></g>')
    parts.append(_text(d, cx + 14, labels_y, i18n.t("galactic_center", lang), 12, d["text"], spacing=1))
    sx, sy = sx_of(-GC_DISTANCE_LY, 0.0), y0 - SUN_Z_LY * ks
    ox, oy = sx_of(pos.x_ly, pos.y_ly), y0 - pos.z_ly * ks
    if abs(oy - y0) >= 3:
        parts.append(f'<line x1="{ox:.1f}" y1="{y0}" x2="{ox:.1f}" y2="{oy:.1f}" stroke="{d["halpha"]}" stroke-width="1.5" opacity="0.9"/>')
        parts.append(f'<circle cx="{ox:.1f}" cy="{y0}" r="4" fill="none" stroke="{d["halpha"]}" stroke-width="1.5" opacity="0.8"/>')
    parts.append(f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ox:.1f}" y2="{oy:.1f}" stroke="{d["halpha"]}" '
                 f'stroke-width="1.5" stroke-dasharray="4 6" opacity="0.7"/>')
    near_sun = math.hypot(ox - sx, oy - sy) < 20
    r_dot, r_halo = (5, 10) if near_sun else (7, 13)
    parts.append(f'<circle cx="{ox:.1f}" cy="{oy:.1f}" r="{r_dot}" fill="{d["halpha"]}"/>')
    parts.append(f'<circle cx="{ox:.1f}" cy="{oy:.1f}" r="{r_halo}" fill="none" stroke="{d["halpha"]}" stroke-width="1.5" opacity="0.6"/>')
    parts.append(f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="4.5" fill="{d["text"]}"/>')
    parts.append(_text(d, sx, labels_y, i18n.t("sun_label", lang), 12, d["text"], "middle", spacing=1))

    label = f"{obj.id} · {z_label(pos, lang)}"
    left = ox < cx                                                # label away from the GC, unless it runs off the card
    w = len(label) * (14 * 0.6 + 1)
    if left and ox - 22 - w < 70:
        left = False
    elif not left and ox + 22 + w > 1080 - 100:
        left = True
    ty = oy + 5 if abs(oy - y0) >= 12 else y0 - 14                # in-plane objects: label just above the plane line
    parts.append(_text(d, ox + (-22 if left else 22), ty, label, 14, d["halpha"], "end" if left else "start", spacing=1))


def _zoom_out_strip(parts: list[str], obj: ObjectInfo, pos: GalacticPosition, g: MapGeometry,
                    lang: str = "en", d: dict = DESIGN) -> None:
    """Linear ruler from the Milky Way to the object, both drawn to size where they are big enough."""
    y0 = g.strip_mid - 24
    x0, x1 = 150.0, 930.0
    dist = pos.distance_ly
    kz = (x1 - x0) / dist
    _kicker(parts, g, i18n.t("zoomed_out", lang), i18n.t("zoomed_out_note", lang, id=obj.id), d)

    parts.append(f'<line x1="{x0}" y1="{y0}" x2="{x1}" y2="{y0}" stroke="{d["halpha"]}" stroke-width="1.5" '
                 f'stroke-dasharray="4 6" opacity="0.7"/>')
    step = _nice_step(dist)
    t = step
    while t < dist * 0.97:
        tx = x0 + t * kz
        parts.append(f'<line x1="{tx:.1f}" y1="{y0 - 6}" x2="{tx:.1f}" y2="{y0 + 6}" stroke="{d["horizon"]}" stroke-width="1"/>')
        parts.append(_text(d, tx, y0 + 26, format_distance(t, lang), 12, anchor="middle"))
        t += step
    parts.append(_text(d, (x0 + x1) / 2, y0 - 40,
                       i18n.t("mw_diameters_caption", lang, dist=obj.distance_label, n=disc_diameters(dist)),
                       14, d["text"], "middle", spacing=1))

    # the Milky Way, edge-on, to size (just a dot when it would be smaller than a few pixels)
    r_mw = MW_RADIUS_LY * kz
    if r_mw >= 4:
        parts.append(f'<ellipse cx="{x0}" cy="{y0}" rx="{r_mw:.1f}" ry="{max(1.5, MW_HALF_THICKNESS_LY * kz):.1f}" '
                     f'fill="url(#edge)" stroke="{d["horizon"]}" stroke-width="1"/>')
        parts.append(f'<ellipse cx="{x0}" cy="{y0}" rx="{max(2.0, BULGE_RADIUS_LY * kz):.1f}" '
                     f'ry="{max(1.5, BULGE_HEIGHT_LY * kz):.1f}" fill="url(#bulge)"/>')
    parts.append(f'<circle cx="{x0}" cy="{y0}" r="3.5" fill="{d["text"]}"/>')
    parts.append(_text(d, x0, y0 + 58, i18n.t("milky_way_label", lang), 12, d["text"], "middle", spacing=1))
    parts.append(_text(d, x0, y0 + 76, i18n.t("mw_across", lang), 12, anchor="middle"))

    # the object, to size from its catalog angular size
    size = physical_size_ly(obj)
    if "galax" in (obj.type or "").lower() and size:
        # edge-on like the Milky Way, with the Milky Way's proportions, so the two sizes compare directly
        r_g = size / 2 * kz
        parts.append(f'<defs><linearGradient id="edge-obj"><stop offset="0" stop-color="{d["halpha"]}" stop-opacity="0.04"/>'
                     f'<stop offset="0.5" stop-color="{d["halpha"]}" stop-opacity="0.5"/>'
                     f'<stop offset="1" stop-color="{d["halpha"]}" stop-opacity="0.04"/></linearGradient></defs>')
        parts.append(f'<ellipse cx="{x1}" cy="{y0}" rx="{max(2.0, r_g):.1f}" '
                     f'ry="{max(1.5, r_g * MW_HALF_THICKNESS_LY / MW_RADIUS_LY):.1f}" fill="url(#edge-obj)" '
                     f'stroke="{d["halpha"]}" stroke-opacity="0.6" stroke-width="1"/>')
        parts.append(f'<ellipse cx="{x1}" cy="{y0}" rx="{max(2.0, r_g * BULGE_RADIUS_LY / MW_RADIUS_LY):.1f}" '
                     f'ry="{max(1.5, r_g * BULGE_HEIGHT_LY / MW_RADIUS_LY):.1f}" fill="url(#other)"/>')
        parts.append(f'<circle cx="{x1}" cy="{y0}" r="2" fill="{d["halpha"]}"/>')
    else:
        r_obj = max(5.0, size / 2 * kz) if size else 5.0
        parts.append(f'<circle cx="{x1}" cy="{y0}" r="{r_obj * 1.6:.1f}" fill="url(#other)"/>')
        parts.append(f'<circle cx="{x1}" cy="{y0}" r="{r_obj:.1f}" fill="{d["halpha"]}" opacity="0.35"/>')
        parts.append(f'<circle cx="{x1}" cy="{y0}" r="4" fill="{d["halpha"]}"/>')
    parts.append(_text(d, x1, y0 + 58, obj.id, 14, d["halpha"], "middle", spacing=1))
    if size:
        parts.append(_text(d, x1, y0 + 76, i18n.t("approx_across", lang, size=format_distance(size, lang)), 12, anchor="middle"))

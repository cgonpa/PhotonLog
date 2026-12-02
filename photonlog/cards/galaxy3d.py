"""Galactic position in 3-D: the same real l, b and log distance as the radar, but
seen obliquely — the galactic plane as a tilted disc, the sky around it as a wire
sphere, the object lifted off the disc by its galactic latitude."""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import i18n
from .config import DESIGN, GC_DISTANCE_LY
from .galaxy import GalacticPosition, ring_label
from ..core.catalog import ObjectInfo, format_distance


@dataclass(frozen=True)
class SphereGeometry:
    cx: int = 540
    cy: int = 790
    radius: int = 370          # sphere radius in px = the outermost distance ring
    tilt_deg: float = 32.0     # camera elevation above the galactic plane (90° would be the radar)
    r0_ly: float = 10.0        # the Sun sits at the centre; 10 ly is the innermost plotted distance


class View:
    """Orthographic camera on the l = 180° side of the Sun, `tilt` above the plane, looking at the Sun.
    Galactic x points to l = 0 (GC, away from the viewer), y to l = 90° (screen left), z to the NGP (up),
    so at tilt = 90° this is exactly the top-down radar. A geometry may also carry `azimuth_deg`, which
    turns the camera that far around the pole (positive: what was straight ahead drifts to the left)."""

    def __init__(self, g: SphereGeometry):
        self.g = g
        t = math.radians(g.tilt_deg)
        self.st, self.ct = math.sin(t), math.cos(t)
        a = math.radians(getattr(g, "azimuth_deg", 0.0))
        self.sa, self.ca = math.sin(a), math.cos(a)

    def turn(self, p: tuple[float, float, float]) -> tuple[float, float, float]:
        x, y, z = p
        return x * self.ca + y * self.sa, -x * self.sa + y * self.ca, z

    @staticmethod
    def point(l_deg: float, b_deg: float, r: float) -> tuple[float, float, float]:
        a, e = math.radians(l_deg), math.radians(b_deg)
        return r * math.cos(e) * math.cos(a), r * math.cos(e) * math.sin(a), r * math.sin(e)

    def project(self, p: tuple[float, float, float]) -> tuple[float, float]:
        x, y, z = self.turn(p)
        return self.g.cx - y, self.g.cy - (x * self.st + z * self.ct)

    def facing(self, p: tuple[float, float, float]) -> bool:
        x, _, z = self.turn(p)
        return -x * self.ct + z * self.st >= 0

    def split(self, pts: list[tuple[float, float, float]]) -> tuple[list[list], list[list]]:
        """Project a 3-D polyline and split it into (front, back) runs by hemisphere."""
        front: list[list] = []
        back: list[list] = []
        run: list[tuple[float, float]] = []
        run_vis: bool | None = None
        for p in pts:
            vis = self.facing(p)
            sp = self.project(p)
            if run_vis is not None and vis != run_vis:
                run.append(sp)                  # share the crossing point so the two runs meet
                (front if run_vis else back).append(run)
                run = []
            run.append(sp)
            run_vis = vis
        if run:
            (front if run_vis else back).append(run)
        return front, back


def path_d(pts: list[tuple[float, float]]) -> str:
    return "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)


def build_sphere_svg(obj: ObjectInfo, pos: GalacticPosition, geom: SphereGeometry = SphereGeometry(),
                     lang: str = "en", d: dict = DESIGN) -> str:
    """`d` is the palette and font (Option 1's DESIGN, or glass.svg_design for the glass cards)."""
    g = geom
    v = View(g)
    R = g.radius
    mono = f"'{d['font_mono']}', 'Cascadia Mono', Consolas, monospace"

    # radial scale: log10, from r0 at the centre to r_max at the sphere (same rule as the radar)
    r_max = max(1e5, 10 ** math.ceil(math.log10(pos.distance_ly * 1.3)))
    lo, hi = math.log10(g.r0_ly), math.log10(r_max)

    def r_of(dist_ly: float) -> float:
        return max(0.0, (math.log10(dist_ly) - lo) / (hi - lo)) * R

    def on_plane(l_deg: float, r: float) -> tuple[float, float]:
        return v.project(v.point(l_deg, 0.0, r))

    W, H = 1080, 1350
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
             f'font-family="{mono}" class="radar">',
             '<defs><radialGradient id="dome" cx="50%" cy="38%" r="60%">'
             f'<stop offset="0" stop-color="{d["text"]}" stop-opacity="0.05"/>'
             f'<stop offset="1" stop-color="{d["text"]}" stop-opacity="0"/></radialGradient></defs>']

    # --- the sky sphere: glassy fill, silhouette, and a wire grid split into back (dashed) and front ---
    parts.append(f'<circle cx="{g.cx}" cy="{g.cy}" r="{R}" fill="url(#dome)"/>')
    parts.append(f'<circle cx="{g.cx}" cy="{g.cy}" r="{R}" fill="none" stroke="{d["horizon"]}" stroke-width="1.5" opacity="0.9"/>')
    wires: list[list[tuple[float, float, float]]] = []
    for b in (-60, -30, 30, 60):                               # small circles of galactic latitude
        wires.append([v.point(t, b, R) for t in range(0, 361, 3)])
    for l in (30, 90, 150):                                    # great circles through the poles (l and l + 180°)
        wires.append([(R * math.cos(math.radians(t)) * math.cos(math.radians(l)),
                       R * math.cos(math.radians(t)) * math.sin(math.radians(l)),
                       R * math.sin(math.radians(t))) for t in range(0, 361, 3)])
    front_wires: list[str] = []
    for w in wires:
        front, back = v.split(w)
        for run in back:
            parts.append(f'<path d="{path_d(run)}" fill="none" stroke="{d["horizon"]}" stroke-width="1" '
                         f'stroke-dasharray="2 6" opacity="0.35"/>')
        front_wires += [f'<path d="{path_d(run)}" fill="none" stroke="{d["horizon"]}" stroke-width="1" opacity="0.55"/>'
                        for run in front]

    # --- below the plane: the south pole axis (drawn before the disc so it reads as "under" it) ---
    sx, sy = v.project((0.0, 0.0, -R))
    parts.append(f'<line x1="{g.cx}" y1="{g.cy}" x2="{sx:.1f}" y2="{sy:.1f}" stroke="{d["horizon"]}" '
                 f'stroke-width="1" stroke-dasharray="3 6" opacity="0.6"/>')
    parts.append(f'<text x="{sx:.1f}" y="{sy + 22:.1f}" font-size="13" letter-spacing="1.5" fill="{d["text_muted"]}" '
                 f'text-anchor="middle">SGP</text>')

    # --- the galactic plane: translucent disc with the log-distance rings and the 30° radials ---
    ry = R * v.st
    parts.append(f'<ellipse cx="{g.cx}" cy="{g.cy}" rx="{R}" ry="{ry:.1f}" fill="{d["oiii"]}" opacity="0.06"/>')
    label_l = 222.0                                            # between the 210° and 240° radials
    a = math.radians(label_l)
    foreshorten = math.hypot(math.sin(a), math.cos(a) * v.st)  # screen px per plane px along that radial
    label_fives = R / (hi - lo) * foreshorten >= 85
    ring_labels: list[str] = []
    for dec in range(2, int(math.log10(r_max)) + 1):
        for k, dash in ((1, ""), (5, ' stroke-dasharray="2 6"')):
            val = k * 10 ** dec
            if val > r_max or val < g.r0_ly:
                continue
            r = r_of(val)
            parts.append(f'<ellipse cx="{g.cx}" cy="{g.cy}" rx="{r:.1f}" ry="{r * v.st:.1f}" fill="none" '
                         f'stroke="{d["grid"]}" stroke-width="{1.5 if k == 1 else 1}"{dash}/>')
            if k == 1 or label_fives:
                lx, ly = on_plane(label_l, r)
                ring_labels.append(f'<text x="{lx + 6:.1f}" y="{ly - 3:.1f}" font-size="13" fill="{d["text_muted"]}" '
                                   f'paint-order="stroke" stroke="{d["bg"]}" stroke-width="6">{ring_label(val, lang)}</text>')
    for l_deg in range(0, 360, 30):
        x1, y1 = on_plane(l_deg, R)
        parts.append(f'<line x1="{g.cx}" y1="{g.cy}" x2="{x1:.1f}" y2="{y1:.1f}" stroke="{d["grid"]}" stroke-width="1.5"/>')
    r_gc = r_of(GC_DISTANCE_LY)
    parts.append(f'<ellipse cx="{g.cx}" cy="{g.cy}" rx="{r_gc:.1f}" ry="{r_gc * v.st:.1f}" fill="none" '
                 f'stroke="{d["horizon"]}" stroke-width="1.5" stroke-dasharray="6 6"/>')
    parts.append(f'<ellipse cx="{g.cx}" cy="{g.cy}" rx="{R}" ry="{ry:.1f}" fill="none" stroke="{d["horizon"]}" stroke-width="1.5"/>')
    parts += ring_labels
    for l_deg in range(0, 360, 30):
        tx, ty = on_plane(l_deg, R + 28)
        parts.append(f'<text x="{tx:.1f}" y="{ty + 5:.1f}" font-size="14" fill="{d["text_muted"]}" text-anchor="middle" '
                     f'paint-order="stroke" stroke="{d["bg"]}" stroke-width="6">{l_deg}°</text>')

    # --- front half of the sphere grid, then the north pole axis ---
    parts += front_wires
    nx, ny = v.project((0.0, 0.0, R))
    parts.append(f'<line x1="{g.cx}" y1="{g.cy}" x2="{nx:.1f}" y2="{ny:.1f}" stroke="{d["horizon"]}" stroke-width="1" opacity="0.8"/>')
    parts.append(f'<text x="{nx:.1f}" y="{ny - 12:.1f}" font-size="13" letter-spacing="1.5" fill="{d["text_muted"]}" '
                 f'text-anchor="middle">NGP</text>')

    # --- Galactic Center on the far side of the disc, and the Sun ---
    gx, gy = on_plane(0, r_gc)
    parts.append(f'<g stroke="{d["text"]}" stroke-width="1.5"><line x1="{gx - 12:.1f}" y1="{gy:.1f}" x2="{gx + 12:.1f}" y2="{gy:.1f}"/>'
                 f'<line x1="{gx:.1f}" y1="{gy - 12:.1f}" x2="{gx:.1f}" y2="{gy + 12:.1f}"/>'
                 f'<circle cx="{gx:.1f}" cy="{gy:.1f}" r="6" fill="none"/></g>')
    parts.append(f'<text x="{gx + 18:.1f}" y="{gy + 5:.1f}" font-size="14" letter-spacing="1" fill="{d["text"]}" '
                 f'paint-order="stroke" stroke="{d["bg"]}" stroke-width="6">{i18n.t("galactic_center", lang)} · {format_distance(GC_DISTANCE_LY, lang)}</text>')
    object_left = 0 < pos.l_deg < 180                          # l in (0, 180°) lands left of the Sun on screen
    parts.append(f'<circle cx="{g.cx}" cy="{g.cy}" r="5" fill="{d["text"]}"/>')
    # the l arc sweeps counter-clockwise from the top and the ring labels sit down-right, so the free
    # corner is up-right while the object is on the left and down-left once it has swept past 180°
    sun_dx, sun_dy, sun_anchor = (14, -10, "start") if object_left else (-14, 22, "end")
    parts.append(f'<text x="{g.cx + sun_dx}" y="{g.cy + sun_dy}" font-size="14" letter-spacing="1" fill="{d["text"]}" '
                 f'text-anchor="{sun_anchor}" paint-order="stroke" stroke="{d["bg"]}" stroke-width="6">{i18n.t("sun_label", lang)}</text>')

    # --- angle arcs at the Sun: l swept on the plane from the GC direction, b lifted off the plane ---
    if pos.l_deg >= 6:
        arc = [v.project(v.point(t, 0.0, 100)) for t in [x * 2 for x in range(int(pos.l_deg / 2) + 1)] + [pos.l_deg]]
        parts.append(f'<path d="{path_d(arc)}" fill="none" stroke="{d["oiii"]}" stroke-width="1.5" opacity="0.9"/>')
        mx, my = v.project(v.point(pos.l_deg / 2, 0.0, 118))
        parts.append(f'<text x="{mx:.1f}" y="{my + 5:.1f}" font-size="14" fill="{d["oiii"]}" text-anchor="middle" '
                     f'paint-order="stroke" stroke="{d["bg"]}" stroke-width="6">l</text>')
    if abs(pos.b_deg) >= 6:
        step = 2 if pos.b_deg > 0 else -2
        ts = [x * step for x in range(int(abs(pos.b_deg) / 2) + 1)] + [pos.b_deg]
        arc = [v.project(v.point(pos.l_deg, t, 44)) for t in ts]
        parts.append(f'<path d="{path_d(arc)}" fill="none" stroke="{d["oiii"]}" stroke-width="1.5" opacity="0.9"/>')
        mx, my = v.project(v.point(pos.l_deg, pos.b_deg / 2, 60))
        parts.append(f'<text x="{mx:.1f}" y="{my + 5:.1f}" font-size="14" fill="{d["oiii"]}" text-anchor="middle" '
                     f'paint-order="stroke" stroke="{d["bg"]}" stroke-width="6">b</text>')

    # --- the object's latitude drawn on the sphere: a dotted small circle at b, labelled at the rim ---
    front, _ = v.split([v.point(t, pos.b_deg, R) for t in range(0, 361, 3)])
    for run in front:
        parts.append(f'<path d="{path_d(run)}" fill="none" stroke="{d["oiii"]}" stroke-width="1.5" '
                     f'stroke-dasharray="1 5" opacity="0.7"/>')
    # label it outside the silhouette on the side away from the object, with a leader when the circle is small
    rim_l, rim_anchor, sgn_rim = (270, "start", 1) if object_left else (90, "end", -1)
    bx, by = v.project(v.point(rim_l, pos.b_deg, R))
    lx = g.cx + sgn_rim * (R + 16)
    ly = by if abs(by - g.cy) > 20 else (g.cy - 22 if pos.b_deg >= 0 else g.cy + 26)
    if abs(lx - bx) > 24:
        parts.append(f'<line x1="{bx:.1f}" y1="{by:.1f}" x2="{lx - sgn_rim * 6:.1f}" y2="{by:.1f}" stroke="{d["oiii"]}" '
                     f'stroke-width="1" stroke-dasharray="1 5" opacity="0.5"/>')
    parts.append(f'<text x="{lx:.1f}" y="{ly + 5:.1f}" font-size="14" letter-spacing="1" fill="{d["oiii"]}" '
                 f'text-anchor="{rim_anchor}" paint-order="stroke" stroke="{d["bg"]}" stroke-width="6">b {pos.b_label}</text>')

    # --- the object: foot point on the plane, vertical stem, ray from the Sun, marker, label ---
    r_obj = r_of(pos.distance_ly)
    p3 = v.point(pos.l_deg, pos.b_deg, r_obj)
    ox, oy = v.project(p3)
    fx, fy = v.project((p3[0], p3[1], 0.0))
    qx, qy = v.project(v.point(pos.l_deg, pos.b_deg, R))
    parts.append(f'<line x1="{g.cx}" y1="{g.cy}" x2="{fx:.1f}" y2="{fy:.1f}" stroke="{d["halpha"]}" '
                 f'stroke-width="1.5" stroke-dasharray="2 5" opacity="0.45"/>')
    parts.append(f'<circle cx="{fx:.1f}" cy="{fy:.1f}" r="4" fill="none" stroke="{d["halpha"]}" stroke-width="1.5" opacity="0.8"/>')
    parts.append(f'<line x1="{fx:.1f}" y1="{fy:.1f}" x2="{ox:.1f}" y2="{oy:.1f}" stroke="{d["halpha"]}" stroke-width="1.5" opacity="0.9"/>')
    parts.append(f'<line x1="{g.cx}" y1="{g.cy}" x2="{ox:.1f}" y2="{oy:.1f}" stroke="{d["halpha"]}" '
                 f'stroke-width="1.5" stroke-dasharray="4 6" opacity="0.7"/>')
    parts.append(f'<line x1="{ox:.1f}" y1="{oy:.1f}" x2="{qx:.1f}" y2="{qy:.1f}" stroke="{d["halpha"]}" '
                 f'stroke-width="1" stroke-dasharray="4 6" opacity="0.3"/>')
    parts.append(f'<circle cx="{qx:.1f}" cy="{qy:.1f}" r="3" fill="{d["halpha"]}" opacity="0.6"/>')
    parts.append(f'<circle cx="{ox:.1f}" cy="{oy:.1f}" r="8" fill="{d["halpha"]}"/>')
    parts.append(f'<circle cx="{ox:.1f}" cy="{oy:.1f}" r="15" fill="none" stroke="{d["halpha"]}" stroke-width="1.5" opacity="0.6"/>')

    # label placement, in order of preference: outward horizontal side (away from the Sun),
    # centred above/below the marker, then the inward side — first one that stays on the card
    label = f"{obj.id} · l {pos.l_label} · b {pos.b_label}"
    w = len(label) * 16 * 0.6
    fits_right = ox + 30 + w + 20 < W - 40
    fits_left = ox - 30 - w - 20 > 44
    fits_centre = ox - w / 2 - 10 > 44 and ox + w / 2 + 20 < W - 40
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
    else:
        sgn = 1
        tx, anchor = ox, "middle"
        ty = oy + 54 if mode == "below" else oy - 38
        y0, y1 = (oy + 16, oy + 34) if mode == "below" else (oy - 16, oy - 34)
        parts.append(f'<line x1="{ox:.1f}" y1="{y0:.1f}" x2="{ox:.1f}" y2="{y1:.1f}" stroke="{d["halpha"]}" stroke-width="1.5"/>')
    parts.append(f'<text x="{tx:.1f}" y="{ty:.1f}" font-size="16" letter-spacing="1" fill="{d["halpha"]}" text-anchor="{anchor}" '
                 f'paint-order="stroke" stroke="{d["bg"]}" stroke-width="6">{label}</text>')

    # height tag on the stem (only when the stem is long enough to carry it and z means something)
    if pos.inside_mw and abs(oy - fy) >= 44:
        sign = "+" if pos.z_ly >= 0 else "−"
        side = -sgn if mode in ("right", "left") else 1
        tag = f"z {sign}{format_distance(abs(pos.z_ly), lang)}"
        tag_w = len(tag) * 13 * 0.6
        tx0 = ox + side * 14
        tag_x0, tag_x1 = (tx0, tx0 + tag_w) if side > 0 else (tx0 - tag_w, tx0)
        gc_x0, gc_x1 = gx - 12, gx + 18 + len(f'{i18n.t("galactic_center", lang)} · {format_distance(GC_DISTANCE_LY, lang)}') * 14 * 0.6
        zy = (oy + fy) / 2
        for frac in (0.5, 0.3, 0.7, 0.15, 0.85):
            zy = fy + (oy - fy) * frac
            if not (tag_x0 < gc_x1 and tag_x1 > gc_x0 and abs(zy - gy) < 18):
                break
        parts.append(f'<text x="{tx0:.1f}" y="{zy + 5:.1f}" font-size="13" fill="{d["halpha"]}" '
                     f'text-anchor="{"start" if side > 0 else "end"}" opacity="0.85" '
                     f'paint-order="stroke" stroke="{d["bg"]}" stroke-width="6">{tag}</text>')

    parts.append("</svg>")
    return "".join(parts)

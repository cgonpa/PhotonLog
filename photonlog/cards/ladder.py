"""Distance ladder: the object's distance on a log ruler against fixed anchors.

Because 1 light-year of distance is 1 year of light travel, the ruler is the
same axis as the "when that light left" timeline, just read the other way.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import i18n
from .config import DESIGN, GC_DISTANCE_LY
from ..core.catalog import ObjectInfo

AU_LY = 1.0 / 63241.077          # light-years per astronomical unit
KM_LY = 1.0 / 9.4607e12

# Voyager 1 keeps going at ~3.6 AU per year; update the pair below now and then.
VOYAGER1_AU = 172.0
VOYAGER1_ASOF = "2026-09"


@dataclass(frozen=True)
class Anchor:
    key: str
    name: str
    distance_ly: float
    distance_label: str
    note: str = ""


ANCHORS: list[Anchor] = [
    Anchor("moon", "MOON", 384_400 * KM_LY, "384,400 km"),
    Anchor("sun", "SUN", 1.0 * AU_LY, "1 AU"),
    Anchor("voyager1", "VOYAGER 1", VOYAGER1_AU * AU_LY, f"≈ {VOYAGER1_AU:.0f} AU", f"approx., {VOYAGER1_ASOF}"),
    Anchor("proxima", "PROXIMA CENTAURI", 4.246, "4.24 ly"),
    Anchor("gc", "GALACTIC CENTER", GC_DISTANCE_LY, f"{GC_DISTANCE_LY:,} ly"),
    Anchor("m31", "ANDROMEDA GALAXY", 2.537e6, "2.54 Mly"),
]


def anchor_label(a: Anchor, lang: str = "en") -> str:
    """The anchor's distance as printed, in the card's language ('4.24 ly' → '4.24 al', '1 AU' → '1 UA')."""
    if i18n.norm_lang(lang) != "es":
        return a.distance_label
    return a.distance_label.replace(" Mly", " M al").replace(" ly", " al").replace(" AU", " UA")


def light_time_label(ly: float, lang: str = "en") -> str:
    """How long light takes to cover `ly` light-years, in the most readable unit."""
    u = lambda kind: i18n.duration_unit(kind, lang)
    seconds = ly * 365.25 * 86400
    if seconds < 90:
        return f"{seconds:.1f} {u('s')}"
    if seconds < 5400:
        return f"{seconds / 60:.1f} {u('min')}"
    if seconds < 86400 * 2:
        return f"{seconds / 3600:.1f} {u('h')}"
    if ly < 1:
        return f"{ly * 365.25:.0f} {u('days')}"
    if ly < 100:
        return f"{ly:.1f} {u('years')}"
    if ly < 1e6:
        return f"{ly:,.0f} {u('years')}"
    if ly < 1e9:
        s = f"{ly / 1e6:.2f}".rstrip("0").rstrip(".")
        return f"{s} {u('million_years')}"
    s = f"{ly / 1e9:.2f}".rstrip("0").rstrip(".")
    return f"{s} {u('billion_years')}"


def usable_anchors(obj_id: str = "") -> list[Anchor]:
    """All anchors except one that *is* the object (Andromeda for M31)."""
    return [a for a in ANCHORS if not (a.key == "m31" and obj_id.upper().replace(" ", "") in ("M31", "NGC224"))]


def select_anchors(distance_ly: float, obj_id: str = "") -> list[Anchor]:
    """3–4 anchors that frame the object: the two nearest below it and the nearest
    above; if the object sits at an end of the list, take the next ones on the
    other side."""
    usable = usable_anchors(obj_id)
    below = [a for a in usable if a.distance_ly < distance_ly]
    above = [a for a in usable if a.distance_ly > distance_ly]
    chosen = below[-2:] + above[:1]
    if len(chosen) < 3:
        if not above:
            chosen = below[-3:]
        elif not below:
            chosen = above[:3]
        else:
            chosen = below[-2:] + above[:2]
    return sorted(chosen, key=lambda a: a.distance_ly)


@dataclass(frozen=True)
class RulerGeometry:
    left: int = 70
    right: int = 1016
    bar_y: int = 74
    height: int = 156
    label_px: int = 15
    sub_px: int = 14


def _clamp_center(x: float, width: float, lo: float, hi: float) -> tuple[float, str]:
    """Return (anchor x, text-anchor) so a `width`-wide label centred on x stays inside [lo, hi]."""
    if x - width / 2 < lo:
        return lo, "start"
    if x + width / 2 > hi:
        return hi, "end"
    return x, "middle"


def build_ruler_svg(obj: ObjectInfo, anchors: list[Anchor], geom: RulerGeometry = RulerGeometry(),
                    kicker: str | None = None, lang: str = "en") -> str:
    d = DESIGN
    g = geom
    if kicker is None:
        kicker = i18n.t("ladder_kicker", lang)
    mono = f"'{d['font_mono']}', 'Cascadia Mono', Consolas, monospace"
    dist = float(obj.distance_ly)
    values = [a.distance_ly for a in anchors] + [dist]
    lo = math.log10(min(values)) - 0.35
    hi = math.log10(max(values)) + 0.35
    span_px = g.right - g.left

    def x_of(v: float) -> float:
        return g.left + (math.log10(v) - lo) / (hi - lo) * span_px

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="{g.height}" '
             f'viewBox="0 0 1080 {g.height}" font-family="{mono}" class="ruler">']
    if kicker:
        parts.append(f'<text x="{g.left}" y="16" font-size="14" letter-spacing="1.5" fill="{d["oiii"]}">{kicker}</text>')

    # bar with decade ticks
    parts.append(f'<line x1="{g.left}" y1="{g.bar_y}" x2="{g.right}" y2="{g.bar_y}" stroke="{d["horizon"]}" stroke-width="2"/>')
    for dec in range(math.ceil(lo), math.floor(hi) + 1):
        x = x_of(10 ** dec)
        parts.append(f'<line x1="{x:.1f}" y1="{g.bar_y - 7}" x2="{x:.1f}" y2="{g.bar_y + 7}" stroke="{d["horizon"]}" stroke-width="1.5"/>')
        for k in (2, 5):
            v = k * 10 ** dec
            if lo <= math.log10(v) <= hi:
                xk = x_of(v)
                parts.append(f'<line x1="{xk:.1f}" y1="{g.bar_y - 4}" x2="{xk:.1f}" y2="{g.bar_y + 4}" stroke="{d["horizon"]}" stroke-width="1"/>')

    # anchors below the bar, pushed apart if two would overlap
    placed: list[dict] = []
    for a in anchors:
        x = x_of(a.distance_ly)
        line1 = i18n.anchor_name(a.key, a.name, lang)
        line2 = f"{anchor_label(a, lang)} · {light_time_label(a.distance_ly, lang)}"
        w = max(len(line1) * g.label_px, len(line2) * g.sub_px) * 0.6 + 8
        placed.append({"x": x, "tx": x, "w": w, "l1": line1, "l2": line2, "note": a.note})
    for i in range(1, len(placed)):
        prev, cur = placed[i - 1], placed[i]
        min_x = prev["tx"] + prev["w"] / 2 + cur["w"] / 2 + 10
        if cur["tx"] < min_x:
            cur["tx"] = min_x
    for i in range(len(placed) - 1, -1, -1):
        cur = placed[i]
        if cur["tx"] + cur["w"] / 2 > g.right:
            cur["tx"] = g.right - cur["w"] / 2
        if i > 0:
            prev = placed[i - 1]
            max_prev = cur["tx"] - cur["w"] / 2 - prev["w"] / 2 - 10
            if prev["tx"] > max_prev:
                prev["tx"] = max_prev
    for p in placed:
        p["tx"] = max(p["tx"], g.left + p["w"] / 2)
        x, tx = p["x"], p["tx"]
        parts.append(f'<line x1="{x:.1f}" y1="{g.bar_y}" x2="{x:.1f}" y2="{g.bar_y + 16}" stroke="{d["text"]}" stroke-width="2.5"/>')
        if abs(tx - x) > 2:
            parts.append(f'<line x1="{x:.1f}" y1="{g.bar_y + 16}" x2="{tx:.1f}" y2="{g.bar_y + 28}" stroke="{d["text_muted"]}" stroke-width="1"/>')
        parts.append(f'<text x="{tx:.1f}" y="{g.bar_y + 46}" font-size="{g.label_px}" letter-spacing="1.2" fill="{d["text"]}" '
                     f'text-anchor="middle">{p["l1"]}</text>')
        parts.append(f'<text x="{tx:.1f}" y="{g.bar_y + 66}" font-size="{g.sub_px}" fill="{d["text_muted"]}" '
                     f'text-anchor="middle">{p["l2"]}</text>')

    # the object above the bar
    xo = x_of(dist)
    label = f"{obj.id} · {obj.distance_label} · {i18n.t('light_time_prefix', lang)} {light_time_label(dist, lang)}"
    w = len(label) * 16 * 0.6
    tx, anchor = _clamp_center(xo, w, g.left, g.right)
    parts.append(f'<line x1="{xo:.1f}" y1="{g.bar_y - 22}" x2="{xo:.1f}" y2="{g.bar_y}" stroke="{d["halpha"]}" stroke-width="3"/>')
    parts.append(f'<circle cx="{xo:.1f}" cy="{g.bar_y}" r="7" fill="{d["halpha"]}"/>')
    parts.append(f'<circle cx="{xo:.1f}" cy="{g.bar_y}" r="12" fill="none" stroke="{d["halpha"]}" stroke-width="1.5" opacity="0.55"/>')
    parts.append(f'<text x="{tx:.1f}" y="{g.bar_y - 30}" font-size="16" letter-spacing="1.2" fill="{d["halpha"]}" '
                 f'text-anchor="{anchor}">{label}</text>')
    parts.append("</svg>")
    return "".join(parts)


def ladder_rows(obj: ObjectInfo, anchors: list[Anchor], lang: str = "en") -> list[dict]:
    """Table rows for the standalone ladder card: anchors plus the object, nearest first."""
    dist = float(obj.distance_ly)
    rows = [{"name": i18n.anchor_name(a.key, a.name, lang), "distance": anchor_label(a, lang),
             "time": light_time_label(a.distance_ly, lang),
             "ratio": _ratio_label(dist / a.distance_ly, lang), "note": a.note, "is_object": False,
             "d": a.distance_ly} for a in anchors]
    rows.append({"name": f"{obj.id} · {obj.common_name.upper()}", "distance": obj.distance_label,
                 "time": light_time_label(dist, lang), "ratio": "—", "note": "", "is_object": True, "d": dist})
    return sorted(rows, key=lambda r: r["d"])


def _ratio_label(r: float, lang: str = "en") -> str:
    """'×96 closer' / '×12 farther' relative to the object."""
    if r >= 1:
        v, word = r, i18n.closer_farther(True, lang)          # the anchor is r times closer than the object
    else:
        v, word = 1 / r, i18n.closer_farther(False, lang)
    if v < 10:
        s = f"{v:.1f}"
    elif v < 1e6:
        mag = 10 ** (math.floor(math.log10(v)) - 2)        # three significant figures
        s = f"{round(v / mag) * mag:,.0f}"
    elif v < 1e9:
        s = f"{v / 1e6:.3g} {i18n.tick_magnitude_word('million', lang)}"
    elif v < 1e12:
        s = f"{v / 1e9:.3g} {i18n.tick_magnitude_word('billion', lang)}"
    else:
        trillion = "billones" if i18n.norm_lang(lang) == "es" else "trillion"
        s = f"{v / 1e12:.3g} {trillion}"
    return f"×{s} {word}"

"""Turn a NightTrack into the oscilloscope-style SVG used on the card.

The whole plot is emitted as one inline <svg> so the HTML template only has to
place it. Geometry is in CSS pixels of the 1080×1350 card.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .config import DESIGN
from .subs import SubMarks
from ..core.ephem import NightTrack

ALT_MIN, ALT_MAX = -20.0, 90.0   # y-axis range; horizon sits above the bottom edge


@dataclass(frozen=True)
class TraceGeometry:
    width: int = 396
    height: int = 200          # plot area
    top: int = 28              # room for the label row above the plot
    bottom_pad: int = 30       # room for hour ticks below
    legend: int = 22           # room for the subs' counts under the hour ticks, when there are subs

    @property
    def svg_height(self) -> int:
        return self.top + self.height + self.bottom_pad

    def x(self, frac: float) -> float:
        return round(frac * self.width, 2)

    def y(self, alt: float) -> float:
        alt = min(ALT_MAX, max(ALT_MIN, alt))
        return round(self.top + (ALT_MAX - alt) / (ALT_MAX - ALT_MIN) * self.height, 2)


def _runs(labels: np.ndarray) -> list[tuple[int, int, int]]:
    """Contiguous runs of equal labels → (label, i_start, i_end_inclusive)."""
    out = []
    start = 0
    for i in range(1, len(labels) + 1):
        if i == len(labels) or labels[i] != labels[start]:
            out.append((int(labels[start]), start, i - 1))
            start = i
    return out


def _path(xs, ys) -> str:
    return "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in zip(xs, ys))


def build_trace_svg(track: NightTrack, geom: TraceGeometry = TraceGeometry(), lang: str = "en",
                    subs: SubMarks | None = None) -> str:
    """With the night's subs, a tick for each under the object's trace (used in OIII, graded out muted,
    skipped in Hα) and their counts on a line under the hour ticks."""
    d = DESIGN
    g = geom
    mono = f"'{d['font_mono']}', 'Cascadia Mono', Consolas, monospace"
    n = len(track.hours)
    fracs = track.hours / track.span_hours
    xs = [g.x(f) for f in fracs]
    plot_top, plot_bottom = g.top, g.top + g.height
    y_h = g.y(0.0)

    svg_h = g.svg_height + (g.legend if subs is not None else 0)

    parts: list[str] = []
    parts.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{g.width}" height="{svg_h}" '
        f'viewBox="0 0 {g.width} {svg_h}" font-family="{mono}" class="trace">'
    )
    parts.append(
        f'<defs><clipPath id="above"><rect x="0" y="{plot_top}" width="{g.width}" height="{y_h - plot_top}"/></clipPath>'
        f'<clipPath id="below"><rect x="0" y="{y_h}" width="{g.width}" height="{plot_bottom - y_h}"/></clipPath></defs>'
    )

    # sky-brightness bands (day / civil / nautical / astronomical twilight)
    sun = track.sun_alt
    cls = np.select([sun > 0, sun > -6, sun > -12, sun > -18], [4, 3, 2, 1], default=0)
    opac = {4: 0.11, 3: 0.075, 2: 0.045, 1: 0.022, 0: 0.0}
    for label, i0, i1 in _runs(cls):
        if opac[label] == 0:
            continue
        x0 = xs[i0]
        x1 = xs[min(i1 + 1, n - 1)]
        parts.append(f'<rect x="{x0}" y="{plot_top}" width="{max(0.5, x1 - x0):.1f}" height="{g.height}" '
                     f'fill="{d["text"]}" opacity="{opac[label]}"/>')

    # grid
    grid = [f'<g stroke="{d["grid"]}" stroke-width="1.5">']
    for frac, _ in track.hour_ticks(3):
        grid.append(f'<line x1="{g.x(frac)}" y1="{plot_top}" x2="{g.x(frac)}" y2="{plot_bottom}"/>')
    grid.append(f'<line x1="0" y1="{plot_top}" x2="{g.width}" y2="{plot_top}"/>')
    grid.append(f'<line x1="0" y1="{plot_bottom}" x2="{g.width}" y2="{plot_bottom}"/>')
    for alt in (30, 60):
        grid.append(f'<line x1="0" y1="{g.y(alt)}" x2="{g.width}" y2="{g.y(alt)}"/>')
    grid.append(f'<line x1="0" y1="{plot_top}" x2="0" y2="{plot_bottom}"/>')
    grid.append(f'<line x1="{g.width}" y1="{plot_top}" x2="{g.width}" y2="{plot_bottom}"/>')
    grid.append("</g>")
    parts.extend(grid)
    parts.append(f'<line x1="0" y1="{y_h}" x2="{g.width}" y2="{y_h}" stroke="{d["horizon"]}" '
                 f'stroke-width="1.5" stroke-dasharray="6 6"/>')

    # session window
    if track.session_start and track.session_end:
        x0, x1 = g.x(track.frac(track.session_start)), g.x(track.frac(track.session_end))
        parts.append(f'<rect x="{x0}" y="{plot_top}" width="{max(1.0, x1 - x0):.1f}" height="{g.height}" '
                     f'fill="{d["halpha"]}" opacity="0.10"/>')
        parts.append(f'<g stroke="{d["halpha"]}" stroke-width="1.5" opacity="0.9">'
                     f'<line x1="{x0}" y1="{plot_top}" x2="{x0}" y2="{plot_bottom}"/>'
                     f'<line x1="{x1}" y1="{plot_top}" x2="{x1}" y2="{plot_bottom}"/></g>')

    # moon (dim dashed), only where it is above the horizon
    moon_up = track.moon_alt > 0
    if moon_up.any():
        for label, i0, i1 in _runs(moon_up.astype(int)):
            if not label:
                continue
            seg_x = xs[i0:i1 + 1]
            seg_y = [g.y(a) for a in track.moon_alt[i0:i1 + 1]]
            if len(seg_x) > 1:
                parts.append(f'<path d="{_path(seg_x, seg_y)}" fill="none" stroke="{d["text_muted"]}" '
                             f'stroke-width="1.5" stroke-dasharray="3 5" opacity="0.7"/>')

    # object trace: full opacity above horizon, dim below
    ys = [g.y(a) for a in track.obj_alt]
    path = _path(xs, ys)
    parts.append(f'<path d="{path}" fill="none" stroke="{d["oiii"]}" stroke-width="3" '
                 f'stroke-linejoin="round" clip-path="url(#above)"/>')
    parts.append(f'<path d="{path}" fill="none" stroke="{d["oiii"]}" stroke-width="2" '
                 f'opacity="0.25" clip-path="url(#below)"/>')

    # the subs: a tick each, just under the trace
    if subs is not None:
        ink = {"u": (d["oiii"], 0.9), "g": (d["text_muted"], 0.8), "s": (d["halpha"], 0.9), "-": (d["text_muted"], 0.5)}
        ticks = ['<g stroke-width="1" clip-path="url(#above)">']
        for t, c in zip(subs.times, subs.use):
            h = (t - track.start).total_seconds() / 3600
            if 0 <= h <= track.span_hours:
                x, y = g.x(h / track.span_hours), g.y(float(np.interp(h, track.hours, track.obj_alt)))
                colour, op = ink.get(c, ink["-"])
                ticks.append(f'<line x1="{x}" y1="{y + 6:.1f}" x2="{x}" y2="{y + 13:.1f}" stroke="{colour}" '
                             f'stroke-opacity="{op}"/>')
        ticks.append("</g>")
        parts.extend(ticks)
        # the counts, each after a tick of its colour (JetBrains Mono: 0.6 em a character)
        items, tail = subs.legend(lang)
        lx, ly, px = 0.0, svg_h - 4, 13
        for c, s in items:
            colour, op = ink[c]
            parts.append(f'<line x1="{lx + 1:.1f}" y1="{ly - 10}" x2="{lx + 1:.1f}" y2="{ly + 1}" stroke="{colour}" '
                         f'stroke-width="2" stroke-opacity="{op}"/>')
            parts.append(f'<text x="{lx + 8:.1f}" y="{ly}" font-size="{px}" fill="{d["text_secondary"]}">{s}</text>')
            lx += 8 + len(s) * px * 0.6 + 14
        if tail:
            parts.append(f'<text x="{lx - 6:.1f}" y="{ly}" font-size="{px}" fill="{d["text_muted"]}">{tail}</text>')

    # capture marker
    if track.capture_time is not None and track.capture_alt is not None:
        cx, cy = g.x(track.frac(track.capture_time)), g.y(track.capture_alt)
        parts.append(f'<circle cx="{cx}" cy="{cy}" r="7" fill="{d["halpha"]}"/>')
        parts.append(f'<circle cx="{cx}" cy="{cy}" r="12" fill="none" stroke="{d["halpha"]}" '
                     f'stroke-width="1.5" opacity="0.5"/>')

    # labels
    max_word = "MÁX" if lang == "es" else "MAX"
    parts.append(f'<text x="0" y="16" font-size="16" fill="{d["oiii"]}" letter-spacing="1">ALT °</text>')
    max_label = f"{max_word} {track.max_alt:.0f}° · {track.max_time.strftime('%H:%M')}"
    parts.append(f'<text x="{g.width}" y="16" font-size="18" fill="{d["text"]}" text-anchor="end">{max_label}</text>')
    parts.append(f'<text x="4" y="{g.y(0) - 5}" font-size="12" fill="{d["horizon"]}">0°</text>')
    parts.append(f'<text x="4" y="{g.y(60) - 5}" font-size="12" fill="{d["horizon"]}">60°</text>')

    tick_y = plot_bottom + 22
    ticks = track.hour_ticks(3)
    for i, (frac, label) in enumerate(ticks):
        anchor = "start" if i == 0 and frac < 0.02 else ("end" if frac > 0.98 else "middle")
        parts.append(f'<text x="{g.x(frac)}" y="{tick_y}" font-size="16" fill="{d["text_muted"]}" '
                     f'text-anchor="{anchor}">{label}</text>')

    if track.capture_time is not None and track.capture_alt is not None:
        cx, cy = g.x(track.frac(track.capture_time)), g.y(track.capture_alt)
        cap = f"{track.capture_time.strftime('%H:%M')} · {track.capture_alt:.0f}°"
        # annotate the marker; flip to the left side when close to the right edge
        if cx < g.width * 0.62:
            tx, anchor = cx + 18, "start"
        else:
            tx, anchor = cx - 18, "end"
        ty = cy + 5 if cy > plot_top + 40 else cy + 26
        parts.append(f'<text x="{tx}" y="{ty}" font-size="15" fill="{d["halpha"]}" text-anchor="{anchor}" '
                     f'paint-order="stroke" stroke="{d["bg"]}" stroke-width="4" stroke-opacity="0.85">{cap}</text>')

    parts.append("</svg>")
    return "".join(parts)

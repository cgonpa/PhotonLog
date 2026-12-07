"""'When that light left' — light-travel time, milestone selection and the
logarithmic timeline SVG.

Light-travel time is taken as the distance in light-years (fine for anything a
Seestar can photograph; cosmological corrections only matter at hundreds of Mly).
"""

from __future__ import annotations

import json
import math
import textwrap
from dataclasses import dataclass
from pathlib import Path

from . import i18n
from .config import DATA_DIR, DESIGN

LY_KM = 9.4607e12
EARTH_AGE = 4.54e9

_SUP = str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")


# --- formatting ----------------------------------------------------------

def sig(x: float) -> str:
    """Up to three significant figures, trailing zeros trimmed: 2.54, 11.8, 47, 300."""
    if x < 10:
        s = f"{x:.2f}"
    elif x < 100:
        s = f"{x:.1f}"
    else:
        return f"{x:,.0f}"
    return s.rstrip("0").rstrip(".")


def human_years(t: float, lang: str = "en") -> tuple[str, str | None]:
    """(number, unit word) → ('2.54', 'MILLION'), ('22,200', None)."""
    if t < 1e6:
        return f"{t:,.0f}", None
    if t < 1e9:
        return sig(t / 1e6), i18n.unit_word("million", lang)
    return sig(t / 1e9), i18n.unit_word("billion", lang)


def years_phrase(t: float, upper: bool = False, lang: str = "en") -> str:
    magnitude = "million" if 1e6 <= t < 1e9 else ("billion" if t >= 1e9 else None)
    n, _ = human_years(t, lang)
    s = i18n.years_phrase_words(n, magnitude, lang)
    return s.upper() if upper else s


def calendar_label(t: float, ref_year: int, lang: str = "en") -> str:
    """When the light left, as a calendar year: 'the year 682', '20,200 BCE', '≈ 2,530,000 BCE'."""
    bce_word = i18n.bce_word(lang)
    year0 = ref_year - t
    if t < 10_000:
        year0 = round(year0)
        return i18n.the_year(year0, lang) if year0 >= 1 else f"{1 - year0:,} {bce_word}"
    bce = t - ref_year
    mag = 10 ** (math.floor(math.log10(bce)) - 2)
    bce = round(bce / mag) * mag
    if bce >= 1e9:
        word = i18n.tick_magnitude_word("billion", lang)
        return f"≈ {sig(bce / 1e9)} {word} {bce_word}"
    if bce >= 1e7:
        word = i18n.tick_magnitude_word("million", lang)
        return f"≈ {sig(bce / 1e6)} {word} {bce_word}"
    return f"≈ {bce:,.0f} {bce_word}"


def km_label(ly: float) -> str:
    km = ly * LY_KM
    exp = int(math.floor(math.log10(km)))
    mant = km / 10 ** exp
    return f"{mant:.2f} × 10{str(exp).translate(_SUP)} km"


# --- milestones ----------------------------------------------------------

@dataclass(frozen=True)
class Milestone:
    years_ago: float
    label: str
    text: str
    year: int | None = None      # CE; negative means BCE (-3200 → 3200 BCE)
    key: bool = False            # preferred when several milestones could fill the context slot

    def when(self, lang: str = "en") -> str:
        if self.year is not None:
            if self.year > 0:
                return f"{self.year}"
            return f"{-self.year:,} {i18n.bce_word(lang)}"
        phrase = years_phrase(self.years_ago, upper=True, lang=lang)
        return f"HACE ≈ {phrase}" if i18n.norm_lang(lang) == "es" else f"≈ {phrase} AGO"


def _milestones(path: Path) -> list[dict]:
    """The milestones of data/milestones.json, with yours from data/milestones.local.json (git ignores it) on top:
    one of yours with the same year (or years_ago) replaces that one, `"instead_of": {"year": 1206}` drops another,
    and the rest are added. E.g. your town's founding instead of a world event of about the same time."""
    raw = json.loads(path.read_text(encoding="utf-8"))["milestones"]
    local = path.with_name(path.stem + ".local.json")
    if not local.is_file():
        return raw
    key = lambda m: ("year", m["year"]) if "year" in m else ("years_ago", m.get("years_ago"))   # noqa: E731
    mine = json.loads(local.read_text(encoding="utf-8")).get("milestones") or []
    drop = {key(m) for m in mine} | {key(m["instead_of"]) for m in mine if isinstance(m.get("instead_of"), dict)}
    return [m for m in raw if key(m) not in drop] + [{k: v for k, v in m.items() if k != "instead_of"} for m in mine]


def load_milestones(ref_year: int, path: Path | None = None, lang: str = "en") -> list[Milestone]:
    raw = _milestones(path or DATA_DIR / "milestones.json")
    es = i18n.norm_lang(lang) == "es"
    out = []
    for m in raw:
        label = m.get("label_es", m["label"]) if es else m["label"]
        text = m.get("text_es", m["text"]) if es else m["text"]
        if "year" in m:
            out.append(Milestone(years_ago=float(ref_year - m["year"]), label=label, text=text,
                                 year=int(m["year"]), key=bool(m.get("key", False))))
        else:
            out.append(Milestone(years_ago=float(m["years_ago"]), label=label, text=text,
                                 key=bool(m.get("key", False))))
    return sorted(out, key=lambda m: m.years_ago)


def select_milestones(t: float, milestones: list[Milestone], count: int = 3) -> list[Milestone]:
    """Pick the closest younger and closest older milestone around t, plus one
    context step (a clearly different scale), oldest first. For the context step
    a milestone flagged `key` wins over the merely closest candidate."""
    younger = [m for m in milestones if 0 < m.years_ago < t]
    older = [m for m in milestones if m.years_ago > t]
    chosen: list[Milestone] = []
    if younger:
        chosen.append(younger[-1])
    if older:
        chosen.append(older[0])
    if len(chosen) < count:
        # context: a step well below the younger pick, else well above the older pick
        y_ref = chosen[0].years_ago if younger else t
        ctx = [m for m in younger if m.years_ago <= y_ref / 3]
        if ctx:
            chosen.append(_prefer_key(ctx)[-1])
        else:
            o_ref = older[0].years_ago if older else t
            ctx = [m for m in older if m.years_ago >= o_ref * 3]
            if ctx:
                chosen.append(_prefer_key(ctx)[0])
    return sorted(chosen, key=lambda m: -m.years_ago)[:count]


def _prefer_key(candidates: list[Milestone]) -> list[Milestone]:
    """Narrow to the `key` milestones if any are among the candidates."""
    keyed = [m for m in candidates if m.key]
    return keyed or candidates


def select_trip(t: float, milestones: list[Milestone], count: int = 2) -> list[Milestone]:
    """What happened on Earth while the light was on its way, oldest first: the first milestone after it
    left, then one a clearly different scale later (a `key` one if there is)."""
    younger = [m for m in milestones if 0 < m.years_ago < t]
    if not younger:
        return []
    first = younger[-1]
    later = [m for m in younger if m.years_ago <= first.years_ago / 3]
    return ([first] + ([_prefer_key(later)[-1]] if later else []))[:count]


def era_at(t: float, ref_year: int, lang: str = "en", path: Path | None = None) -> str | None:
    """What was going on on Earth t years before ref_year (data/eras.json): the shortest era that holds
    it, so 1582 is the Renaissance rather than the Middle Ages."""
    path = path or DATA_DIR / "eras.json"
    if not path.exists():
        return None
    es = i18n.norm_lang(lang) == "es"
    best = None
    for e in json.loads(path.read_text(encoding="utf-8"))["eras"]:
        older, younger = ((ref_year - e["years"][0], ref_year - e["years"][1]) if "years" in e
                          else (float(e["years_ago"][0]), float(e["years_ago"][1])))
        if younger <= t <= older and (best is None or older - younger < best[0]):
            best = (older - younger, e.get("text_es", e["text"]) if es else e["text"])
    return best[1] if best else None


# --- timeline SVG --------------------------------------------------------

@dataclass(frozen=True)
class TimelineGeometry:
    width: int = 1080
    axis_x: int = 250
    right: int = 1016
    axis_top: int = 40
    axis_bottom: int = 760
    now_y: int = 812
    text_x: int = 336
    wrap: int = 56          # characters per line for the 24 px sans sentence
    line_h: int = 30
    gap: int = 22

    @property
    def height(self) -> int:
        return self.now_y + 70


def _wrap(text: str, width: int) -> list[str]:
    return textwrap.wrap(text, width=width) or [""]


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_timeline_svg(t_light: float, obj_id: str, ref_year: int, now_line: str, now_sub: str,
                       milestones: list[Milestone], depart_sub: str,
                       geom: TimelineGeometry = TimelineGeometry(), lang: str = "en") -> str:
    d = DESIGN
    g = geom
    mono = f"'{d['font_mono']}', 'Cascadia Mono', Consolas, monospace"
    sans = f"'{d['font_sans']}', 'Segoe UI', system-ui, sans-serif"

    # log axis range in decades
    t_max = max([t_light] + [m.years_ago for m in milestones])
    t_min = min([t_light] + [m.years_ago for m in milestones])
    # The axis covers just the range the chosen events need (at least 1.5 decades),
    # so the entries spread out instead of crowding one end of a 100-years-to-now scale.
    lo = math.log10(t_min * 0.45)
    hi = math.log10(t_max * 1.35)
    if hi - lo < 1.5:
        pad = (1.5 - (hi - lo)) / 2
        lo, hi = lo - pad, hi + pad
    span = g.axis_bottom - g.axis_top

    def y_of(t: float) -> float:
        return g.axis_bottom - (math.log10(t) - lo) / (hi - lo) * span

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{g.width}" height="{g.height}" '
             f'viewBox="0 0 {g.width} {g.height}" class="timeline">']
    parts.append(f'<text x="{g.right}" y="{g.axis_top - 16}" font-family="{mono}" font-size="14" '
                 f'letter-spacing="1.5" fill="{d["oiii"]}" text-anchor="end">{i18n.t("log_scale_years_ago", lang)}</text>')

    # grid: one hairline per decade, minor ticks in between, 2× and 5× labelled
    def tick_label(v: float, unit: bool) -> str:
        if v < 1e6:
            base = f"{v:,.0f}"
            return base + (f" {i18n.duration_unit('years', lang)}" if unit else "")
        if v < 1e9:
            return i18n.scaled_number_label(v / 1e6, "million", lang, with_years=unit)
        return i18n.scaled_number_label(v / 1e9, "billion", lang, with_years=unit)

    for dec in range(math.floor(lo), math.ceil(hi) + 1):
        if lo <= dec <= hi:
            y = y_of(10 ** dec)
            parts.append(f'<line x1="{g.axis_x}" y1="{y:.1f}" x2="{g.right}" y2="{y:.1f}" stroke="{d["grid"]}" stroke-width="1.5"/>')
            parts.append(f'<text x="{g.axis_x - 22}" y="{y + 5:.1f}" font-family="{mono}" font-size="15" '
                         f'fill="{d["text_muted"]}" text-anchor="end">{tick_label(10 ** dec, True)}</text>')
        for k in range(2, 10):
            v = k * 10 ** dec
            if not (lo <= math.log10(v) <= hi):
                continue
            yk = y_of(v)
            parts.append(f'<line x1="{g.axis_x - 4}" y1="{yk:.1f}" x2="{g.axis_x + 4}" y2="{yk:.1f}" '
                         f'stroke="{d["horizon"]}" stroke-width="1"/>')
            if k in (2, 5):
                parts.append(f'<text x="{g.axis_x - 22}" y="{yk + 4:.1f}" font-family="{mono}" font-size="13" '
                             f'fill="{d["horizon"]}" text-anchor="end">{tick_label(v, False)}</text>')
    parts.append(f'<line x1="{g.axis_x}" y1="{g.axis_top}" x2="{g.axis_x}" y2="{g.axis_bottom}" '
                 f'stroke="{d["horizon"]}" stroke-width="2"/>')
    # axis break between the log scale and "now"
    by = g.axis_bottom + 14
    parts.append(f'<line x1="{g.axis_x}" y1="{g.axis_bottom}" x2="{g.axis_x}" y2="{by}" stroke="{d["horizon"]}" stroke-width="2"/>')
    parts.append(f'<path d="M{g.axis_x - 8} {by + 10} l16 -8 M{g.axis_x - 8} {by + 18} l16 -8" fill="none" '
                 f'stroke="{d["horizon"]}" stroke-width="2"/>')
    parts.append(f'<line x1="{g.axis_x}" y1="{by + 20}" x2="{g.axis_x}" y2="{g.now_y}" stroke="{d["horizon"]}" stroke-width="2"/>')
    parts.append(f'<text x="{g.axis_x - 22}" y="{g.now_y + 5}" font-family="{mono}" font-size="15" '
                 f'fill="{d["text"]}" text-anchor="end">{i18n.t("now", lang)}</text>')

    # entries: milestones + departure, laid out top→bottom with collision pushing
    entries = []
    for m in milestones:
        lines = _wrap(m.text, g.wrap)
        entries.append({"kind": "m", "y": y_of(m.years_ago), "head": f"{m.when(lang)} · {m.label}",
                        "lines": lines, "h": 30 + g.line_h * len(lines)})
    dep_lines = _wrap(depart_sub, g.wrap)
    depart_phrase = (f"HACE {years_phrase(t_light, upper=True, lang=lang)}" if i18n.norm_lang(lang) == "es"
                     else f"{years_phrase(t_light, upper=True, lang=lang)} AGO")
    entries.append({"kind": "d", "y": y_of(t_light), "head": i18n.t("light_leaves", lang, id=obj_id, phrase=depart_phrase),
                    "lines": dep_lines, "h": 34 + g.line_h * len(dep_lines)})
    entries.sort(key=lambda e: e["y"])
    for e in entries:
        e["a"] = e["y"] + 6                      # baseline of the first line
    for i in range(1, len(entries)):
        prev, cur = entries[i - 1], entries[i]
        cur["a"] = max(cur["a"], prev["a"] + prev["h"] + g.gap)
    # if the stack overflows the bottom of the axis, push it back up in order
    limit = g.axis_bottom + 8
    last = entries[-1]
    overflow = (last["a"] + last["h"] - 17) - limit
    if overflow > 0:
        last["a"] -= overflow
    for i in range(len(entries) - 2, -1, -1):
        e, nxt = entries[i], entries[i + 1]
        e["a"] = min(e["a"], nxt["a"] - e["h"] - g.gap)

    # text knocks the grid out behind itself
    knock = f'paint-order="stroke" stroke="{d["bg"]}" stroke-width="8" stroke-linejoin="round"'
    for e in entries:
        colour = d["halpha"] if e["kind"] == "d" else d["oiii"]
        y, a = e["y"], e["a"]
        # spectral-line style tick across the axis
        half = 16 if e["kind"] == "d" else 9
        parts.append(f'<line x1="{g.axis_x - half}" y1="{y:.1f}" x2="{g.axis_x + half}" y2="{y:.1f}" '
                     f'stroke="{colour}" stroke-width="{4 if e["kind"] == "d" else 3}"/>')
        if e["kind"] == "d":
            parts.append(f'<circle cx="{g.axis_x}" cy="{y:.1f}" r="13" fill="none" stroke="{colour}" stroke-width="1.5" opacity="0.6"/>')
        # leader
        if abs(a - 6 - y) > 3:
            parts.append(f'<path d="M{g.axis_x + half + 2} {y:.1f} H{g.axis_x + 44} L{g.axis_x + 70} {a - 6:.1f} '
                         f'H{g.text_x - 10}" fill="none" stroke="{colour}" stroke-width="1.5" opacity="0.7"/>')
        else:
            parts.append(f'<line x1="{g.axis_x + half + 2}" y1="{y:.1f}" x2="{g.text_x - 10}" y2="{y:.1f}" '
                         f'stroke="{colour}" stroke-width="1.5" opacity="0.7"/>')
        head_size = 20 if e["kind"] == "d" else 17
        parts.append(f'<text x="{g.text_x}" y="{a:.1f}" font-family="{mono}" font-size="{head_size}" '
                     f'letter-spacing="1.5" fill="{colour}" {knock}>{_esc(e["head"])}</text>')
        body_colour = d["text"] if e["kind"] == "d" else d["description"]
        ty = a + (34 if e["kind"] == "d" else 30)
        tspans = "".join(f'<tspan x="{g.text_x}" dy="{0 if i == 0 else g.line_h}">{_esc(l)}</tspan>'
                         for i, l in enumerate(e["lines"]))
        parts.append(f'<text x="{g.text_x}" y="{ty:.1f}" font-family="{sans}" font-size="24" fill="{body_colour}" {knock}>{tspans}</text>')

    # now
    parts.append(f'<line x1="{g.axis_x - 9}" y1="{g.now_y}" x2="{g.axis_x + 9}" y2="{g.now_y}" stroke="{d["text"]}" stroke-width="3"/>')
    parts.append(f'<line x1="{g.axis_x + 11}" y1="{g.now_y}" x2="{g.text_x - 10}" y2="{g.now_y}" stroke="{d["text"]}" stroke-width="1.5" opacity="0.7"/>')
    parts.append(f'<text x="{g.text_x}" y="{g.now_y + 6}" font-family="{mono}" font-size="17" letter-spacing="1.5" fill="{d["text"]}">{_esc(now_line)}</text>')
    parts.append(f'<text x="{g.text_x}" y="{g.now_y + 36}" font-family="{sans}" font-size="24" fill="{d["description"]}">{_esc(now_sub)}</text>')
    parts.append("</svg>")
    return "".join(parts)

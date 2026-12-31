"""Compose the card: session → context → HTML (Jinja2) → PNG (Playwright)."""

from __future__ import annotations

import math
import threading
import warnings
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from ..core import ephem, telescopes
from . import galaxy, galaxy3d, glass, i18n, image, ladder, light, milkyway, subs, trace, words
from .config import (BASE_HEIGHT, CARD_HEIGHT, CARD_WIDTH, DESIGN, FONT_DIR, GLASS_DESIGN, OUTPUT_DIR, PANEL_TOP,
                     SAMPLES_DIR, SUB_TICKS_ON_CARDS, TEMPLATE_DIR, card_size, load_locations)
from ..core.catalog import Catalog, ObjectInfo, format_distance, resolve, with_article
from .session import Session


@dataclass
class RenderResult:
    png_path: Path
    html_path: Path | None
    obj: ObjectInfo
    notes: list[str]
    card: str = "object"
    track: ephem.NightTrack | None = None            # object card only
    contrast: image.PanelContrast | None = None      # object card only
    photo_path: Path | None = None                   # object card only
    milestones: list[light.Milestone] | None = None  # light card only
    anchors: list[ladder.Anchor] | None = None       # ladder (or merged light card)
    position: galaxy.GalacticPosition | None = None  # galaxy card only
    summary: str = ""                                # one-line description (glass cards)


# roughly what fits in the description column at 22 px / 3 lines and 20 px / 4 lines
DESC_SHORT_MAX = 120
DESC_LONG_MAX = 185


# JetBrains Mono advance width is exactly 0.6 em, so header widths can be predicted.
MONO_EM = 0.6
PANEL_INNER_WIDTH = CARD_WIDTH - 70 - 64
HEAD_GAP = 24
TITLE_GAP = 22


def fit_header(obj_id: str, name: str, meta_lines: list[str], meta_px: int = 18) -> dict:
    """Pick font sizes so `ID NAME` and the right-aligned meta block share one row.
    Falls back to stacking the name under the id when even the smallest sizes overflow."""
    meta_w = max(len(l) for l in meta_lines) * meta_px * MONO_EM
    avail = PANEL_INNER_WIDTH - meta_w - HEAD_GAP
    for cat_px, name_px in ((66, 36), (60, 32), (56, 28), (50, 26), (46, 22)):
        w = len(obj_id) * cat_px * MONO_EM + TITLE_GAP + len(name) * name_px * MONO_EM
        if w <= avail:
            return {"cat_px": cat_px, "name_px": name_px, "stacked": False}
    return {"cat_px": 60 if len(obj_id) <= 8 else 50, "name_px": 24, "stacked": True}


def _font_url(name: str) -> str:
    p = FONT_DIR / name
    return p.resolve().as_uri() if p.exists() else ""


def _axis_y(nm: float, h: int = CARD_HEIGHT) -> int:
    lo, hi = DESIGN["spectrum_min_nm"], DESIGN["spectrum_max_nm"]
    return round((nm - lo) / (hi - lo) * h)


def _axis(h: int) -> dict:
    """Where the two lines sit on the wavelength axis down the card's left edge."""
    return {"oiii_y": _axis_y(DESIGN["line_oiii_nm"], h), "halpha_y": _axis_y(DESIGN["line_halpha_nm"], h)}


def _card_h(session: Session) -> tuple[int, int]:
    """The card's height for the session's shape, and how much taller that is than the 1350 px the layouts were
    drawn on: what sits low on the card moves down by it, what sits in the middle by half of it."""
    h = card_size(session.aspect)[1]
    return h, h - BASE_HEIGHT


def _sub_marks(session: Session, track: ephem.NightTrack, notes: list[str]):
    """The night's subs for the ticks under the altitude curve, or None: off for the cards (config.SUB_TICKS_ON_CARDS)."""
    return subs.night_subs(session, track.tz, notes.append) if SUB_TICKS_ON_CARDS else None


def build_context(session: Session, catalog: Catalog | None = None, lang: str = "en") -> tuple[dict, RenderResult]:
    notes: list[str] = []
    H, dy = _card_h(session)
    lang = i18n.norm_lang(lang)
    L = i18n.UI[lang]
    locations = load_locations()
    site = locations.get(session.location)
    obj = i18n.localize_object(resolve(session.object, session.overrides, online=session.online, catalog=catalog), lang)

    try:
        photo_path = session.resolve_photo()
    except FileNotFoundError as e:
        photo_path = image.make_placeholder(SAMPLES_DIR / "placeholder_m31.jpg")
        notes.append(f"{e}. Using synthetic placeholder {photo_path}.")

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        track = ephem.compute_night(obj, site, session.date, site.timezone or locations.timezone,
                                    session.session_start, session.session_end, session.capture_time)

    moon_label = f"{L['moon']} {track.moon_illum * 100:.0f}%" if (track.moon_alt > 0).any() else None
    meta_lines = [
        f"{session.date:%Y-%m-%d} · {site.place(lang).upper()}",
        " · ".join(x for x in (session.exposure, f"BORTLE {site.bortle}", moon_label) if x),
    ]
    head = fit_header(obj.id, obj.common_name, meta_lines)

    description = session.description_es if (lang == "es" and session.description_es) else session.description
    # Long narratives and stacked headers get a slightly taller panel; long text drops to 20 px / 4 lines.
    desc_len = len(description)
    desc_long = desc_len > DESC_SHORT_MAX
    panel_top = PANEL_TOP + dy - (20 if desc_long else 0) - (24 if head["stacked"] else 0)
    if desc_len > DESC_LONG_MAX:
        notes.append(f"description has {desc_len} characters; about {DESC_LONG_MAX} fit, the rest is cut with '…'. "
                     f"Keep the long story for the Instagram caption.")

    photo = image.fit_cover(photo_path, session.focus, session.zoom, (CARD_WIDTH, H))
    contrast = image.probe_luminance(photo, (0, panel_top, CARD_WIDTH, H))

    ctx = {
        "W": CARD_WIDTH, "H": H, "d": DESIGN, "panel_top": panel_top, "lang": lang, "L": L,
        "desc_long": desc_long, "head": head, "meta_lines": meta_lines, "description": description,
        "obj": obj, "site": site, "session": session,
        "date_label": session.date.strftime("%Y-%m-%d"),
        "moon_label": moon_label,
        "photo_uri": image.to_data_uri(photo),
        "contrast": contrast,
        "desc_color": DESIGN["description_bright"] if contrast.bright else DESIGN["description"],
        "axis": _axis(H),
        "trace_svg": trace.build_trace_svg(track, lang=lang, subs=_sub_marks(session, track, notes)),
        "fonts": _fonts(),
    }
    if not ctx["fonts"]["mono_regular"] or not ctx["fonts"]["sans_regular"]:
        notes.append("Fonts missing in assets/fonts — run `python scripts/fetch_fonts.py`; using system fallbacks.")
    result = RenderResult(png_path=Path(), html_path=None, obj=obj, notes=notes, card="object",
                          track=track, contrast=contrast, photo_path=Path(photo_path))
    return ctx, result


def _fonts() -> dict:
    return {
        "mono_regular": _font_url("JetBrainsMono-Regular.ttf"),
        "mono_medium": _font_url("JetBrainsMono-Medium.ttf"),
        "mono_bold": _font_url("JetBrainsMono-Bold.ttf"),
        "sans_regular": _font_url("Inter-Regular.ttf"),
        "sans_medium": _font_url("Inter-Medium.ttf"),
        "sans_semibold": _font_url("Inter-SemiBold.ttf"),
        "sans_variable": _font_url("InterVariable.ttf"),
    }


def build_light_context(session: Session, catalog: Catalog | None = None, lang: str = "en") -> tuple[dict, RenderResult]:
    """Context for the 'when that light left' card (no photo)."""
    notes: list[str] = []
    H, dy = _card_h(session)
    lang = i18n.norm_lang(lang)
    L = i18n.UI[lang]
    locations = load_locations()
    site = locations.get(session.location)
    obj = i18n.localize_object(resolve(session.object, session.overrides, online=session.online, catalog=catalog), lang)
    if not obj.distance_ly:
        raise ValueError(f"{obj.id} has no distance in the catalog; add distance_ly (light-years) via overrides.")

    t = float(obj.distance_ly)
    ref_year = session.date.year
    picks = light.select_milestones(t, light.load_milestones(ref_year, lang=lang))
    big_number, big_unit = light.human_years(t, lang)
    calendar = light.calendar_label(t, ref_year, lang)
    km = light.km_label(t)
    phrase = light.years_phrase(t, lang=lang)
    ago = i18n.t("ago_about", lang, phrase=phrase) if t >= 10_000 else i18n.t("ago_plain", lang, phrase=phrase)
    date_words = i18n.date_words(session.date, lang)

    custom_lead = (session.light_text_es if lang == "es" else session.light_text) or None
    if custom_lead:
        lead_text = custom_lead
    elif lang == "es":
        lead_text = i18n.t("light_lead", lang, name=obj.common_name, ago=ago, km=km, site=site.place(lang),
                           date=date_words)
    else:
        lead_text = i18n.t("light_lead", lang, name=with_article(obj.common_name), ago=ago, km=km,
                           site=site.place(lang), date=date_words)
    depart_sub = i18n.t("depart_sub", lang, calendar=calendar, km=km)
    now_line = i18n.t("now_line", lang, date=f"{session.date:%Y-%m-%d}")
    name, wide = _scope(session, lang)
    now_sub = i18n.t("now_sub_wide" if wide else "now_sub", lang, scope=name, site=site.place(lang))

    # Distance ladder merged in: a horizontal log ruler between the header and a shorter timeline.
    anchors = None
    ruler_svg = None
    ruler_top = 0
    timeline_top = 390
    geom = light.TimelineGeometry()
    if session.ladder == "merged":
        anchors = ladder.select_anchors(t, obj.id)
        ruler_svg = ladder.build_ruler_svg(obj, anchors, lang=lang)
        ruler_top = 404
        timeline_top = 556
        geom = light.TimelineGeometry(axis_bottom=592, now_y=642)

    timeline_svg = light.build_timeline_svg(t, obj.id, ref_year, now_line, now_sub, picks, depart_sub, geom=geom,
                                            lang=lang)
    big_len = len(big_number) + (len(big_unit) + 1 if big_unit else 0)
    ctx = {
        "W": CARD_WIDTH, "H": H, "d": DESIGN, "lang": lang, "L": L,
        "obj": obj, "site": site, "session": session,
        "date_label": session.date.strftime("%Y-%m-%d"),
        "big_number": big_number, "big_unit": big_unit, "big_px": 92 if big_len <= 12 else 76,
        "calendar": calendar, "km": km, "lead_text": lead_text,
        "footer_note": i18n.t("milestone_dates_approx", lang),
        "older_than_earth": t > light.EARTH_AGE,
        "timeline_svg": timeline_svg, "timeline_top": timeline_top + dy // 2,
        "ruler_svg": ruler_svg, "ruler_top": ruler_top + dy // 2,
        "axis": _axis(H),
        "fonts": _fonts(),
    }
    if not ctx["fonts"]["mono_regular"] or not ctx["fonts"]["sans_regular"]:
        notes.append("Fonts missing in assets/fonts — run `python scripts/fetch_fonts.py`; using system fallbacks.")
    result = RenderResult(png_path=Path(), html_path=None, obj=obj, notes=notes, card="light",
                          milestones=picks, anchors=anchors)
    return ctx, result


def build_ladder_context(session: Session, catalog: Catalog | None = None, lang: str = "en") -> tuple[dict, RenderResult]:
    """Context for the standalone distance-ladder card."""
    notes: list[str] = []
    H, dy = _card_h(session)
    lang = i18n.norm_lang(lang)
    L = i18n.UI[lang]
    locations = load_locations()
    site = locations.get(session.location)
    obj = i18n.localize_object(resolve(session.object, session.overrides, online=session.online, catalog=catalog), lang)
    if not obj.distance_ly:
        raise ValueError(f"{obj.id} has no distance in the catalog; the distance ladder needs one (overrides: distance_ly).")

    t = float(obj.distance_ly)
    anchors = ladder.select_anchors(t, obj.id)
    big_number, big_unit = light.human_years(t, lang)
    big_len = len(big_number) + (len(big_unit) + 1 if big_unit else 0)
    lead_text = i18n.t("ladder_lead", lang, id=obj.id)
    geom = ladder.RulerGeometry(bar_y=96, height=200, label_px=17, sub_px=15)
    ctx = {
        "W": CARD_WIDTH, "H": H, "d": DESIGN, "page_title": i18n.t("page_title_ladder", lang),
        "lang": lang, "L": L,
        "obj": obj, "site": site, "session": session,
        "date_label": session.date.strftime("%Y-%m-%d"),
        "big_number": big_number, "big_unit": big_unit, "big_px": 92 if big_len <= 12 else 76,
        "km": light.km_label(t), "light_time": ladder.light_time_label(t, lang), "lead_text": lead_text,
        "ruler_svg": ladder.build_ruler_svg(obj, anchors, geom, kicker=i18n.t("ladder_standalone_kicker", lang),
                                            lang=lang),
        "ruler_top": 400 + dy // 2, "table_top": 660 + dy // 2, "vs_label": i18n.t("vs", lang, id=obj.id),
        "footer_text": i18n.t("ladder_footer", lang, asof=ladder.VOYAGER1_ASOF),
        "rows": ladder.ladder_rows(obj, ladder.usable_anchors(obj.id), lang), "voyager_asof": ladder.VOYAGER1_ASOF,
        "axis": _axis(H),
        "fonts": _fonts(),
    }
    result = RenderResult(png_path=Path(), html_path=None, obj=obj, notes=notes, card="ladder", anchors=anchors)
    return ctx, result


def build_galaxy_context(session: Session, catalog: Catalog | None = None, lang: str = "en",
                              d: dict = DESIGN, geom: galaxy.RadarGeometry | None = None) -> tuple[dict, RenderResult]:
    """Context for the galactic-position radar card."""
    notes: list[str] = []
    H, dy = _card_h(session)
    lang = i18n.norm_lang(lang)
    L = i18n.UI[lang]
    locations = load_locations()
    site = locations.get(session.location)
    obj = i18n.localize_object(resolve(session.object, session.overrides, online=session.online, catalog=catalog), lang)
    pos = galaxy.galactic_position(obj)          # raises ValueError without a distance
    from ..core.catalog import format_distance
    ctx = {
        "W": CARD_WIDTH, "H": H, "d": DESIGN, "page_title": i18n.t("page_title_galaxy", lang),
        "lang": lang, "L": L,
        "obj": obj, "site": site, "session": session, "pos": pos,
        "date_label": session.date.strftime("%Y-%m-%d"),
        "big_px": 64,
        "r_gc_label": format_distance(pos.r_gc_ly, lang),
        "z_label": galaxy.z_label(pos, lang),
        "caption": i18n.t("galaxy_caption", lang),
        "footer_text": i18n.t("galaxy_footer", lang),
        "radar_svg": galaxy.build_radar_svg(obj, pos, geom or galaxy.RadarGeometry(cy=790, radius=370), lang=lang, d=d),
        "readouts_top": 1208 + dy, "radar_top": dy // 2,
        "axis": _axis(H),
        "fonts": _fonts(),
    }
    result = RenderResult(png_path=Path(), html_path=None, obj=obj, notes=notes, card="galaxy", position=pos)
    return ctx, result


def build_galaxy3d_context(session: Session, catalog: Catalog | None = None, lang: str = "en",
                                d: dict = DESIGN) -> tuple[dict, RenderResult]:
    """Context for the oblique 3-D galactic-position card (tilted disc + sky sphere)."""
    notes: list[str] = []
    H, dy = _card_h(session)
    lang = i18n.norm_lang(lang)
    L = i18n.UI[lang]
    locations = load_locations()
    site = locations.get(session.location)
    obj = i18n.localize_object(resolve(session.object, session.overrides, online=session.online, catalog=catalog), lang)
    pos = galaxy.galactic_position(obj)          # raises ValueError without a distance
    from ..core.catalog import format_distance
    geom = galaxy3d.SphereGeometry(cy=790, radius=370)
    # second big number: the height above/below the plane inside the Milky Way, the distance otherwise
    if pos.inside_mw:
        big2 = ("z", f"{'+' if pos.z_ly >= 0 else '−'}{format_distance(abs(pos.z_ly), lang)}")
    else:
        big2 = ("d", obj.distance_label)
    ctx = {
        "W": CARD_WIDTH, "H": H, "d": DESIGN, "page_title": i18n.t("page_title_galaxy3d", lang),
        "lang": lang, "L": L,
        "obj": obj, "site": site, "session": session, "pos": pos,
        "date_label": session.date.strftime("%Y-%m-%d"),
        "big_px": 64, "big2_key": big2[0], "big2_value": big2[1],
        "r_gc_label": format_distance(pos.r_gc_ly, lang),
        "z_label": galaxy.z_label(pos, lang),
        "tilt_deg": f"{geom.tilt_deg:.0f}",
        "caption": i18n.t("galaxy3d_caption", lang),
        "footer_text": i18n.t("galaxy3d_footer", lang, tilt=f"{geom.tilt_deg:.0f}"),
        "radar_svg": galaxy3d.build_sphere_svg(obj, pos, geom, lang=lang, d=d),
        "readouts_top": 1208 + dy, "radar_top": dy // 2,
        "axis": _axis(H),
        "fonts": _fonts(),
    }
    result = RenderResult(png_path=Path(), html_path=None, obj=obj, notes=notes, card="galaxy3d", position=pos)
    return ctx, result


def build_milkyway_context(session: Session, catalog: Catalog | None = None, lang: str = "en",
                                d: dict = DESIGN) -> tuple[dict, RenderResult]:
    """Context for the to-scale Milky Way map (Galactic Center in the middle, linear distances)."""
    notes: list[str] = []
    H, dy = _card_h(session)
    lang = i18n.norm_lang(lang)
    L = i18n.UI[lang]
    locations = load_locations()
    site = locations.get(session.location)
    obj = i18n.localize_object(resolve(session.object, session.overrides, online=session.online, catalog=catalog), lang)
    pos = galaxy.galactic_position(obj)          # raises ValueError without a distance
    from ..core.catalog import format_distance
    geom = milkyway.MapGeometry()
    r_gc = format_distance(pos.r_gc_ly, lang)
    in_disc = format_distance(math.hypot(pos.x_ly, pos.y_ly), lang)      # the GC distance's leg along the disc
    if pos.inside_mw:
        # the distance you photographed across, and how far off the disc; the GC distance is drawn as a triangle
        big = ("", obj.distance_label, "", format_distance(abs(pos.z_ly), lang))
        big_notes = (i18n.t("from_the_sun", lang), i18n.t("below_the_plane" if pos.z_ly < 0 else "above_the_plane", lang))
        big_px = 64
        caption = i18n.t("milkyway_caption_inside", lang, id=obj.id, a=in_disc, r=r_gc,
                         z=format_distance(abs(pos.z_ly), lang),
                         stem=i18n.t("stem_down" if pos.z_ly < 0 else "stem_up", lang))
        sub = i18n.t("gc_straight_sub", lang, d=r_gc)
    else:
        big = ("d", obj.distance_label, "≈",
              f"{milkyway.disc_diameters(pos.distance_ly)[:-1]} {i18n.t('milky_ways_unit', lang)}")
        big_notes = ("", "")
        big_px = 56
        caption = i18n.t("milkyway_caption_outside", lang, id=obj.id,
                         n=milkyway.disc_diameters(pos.distance_ly)[:-1])
        sub = f"{obj.distance_label} {i18n.t('from_the_sun', lang)} · l {pos.l_label} · b {pos.b_label}"
    ctx = {
        "W": CARD_WIDTH, "H": H, "d": DESIGN, "page_title": i18n.t("page_title_milkyway", lang),
        "lang": lang, "L": L,
        "obj": obj, "site": site, "session": session, "pos": pos,
        "date_label": session.date.strftime("%Y-%m-%d"),
        "big_px": big_px, "big1_key": big[0], "big1_value": big[1], "big2_key": big[2], "big2_value": big[3],
        "big1_note": big_notes[0], "big2_note": big_notes[1], "sub": sub,
        "r_gc_label": r_gc, "in_disc_label": in_disc,
        "z_label": galaxy.z_label(pos, lang),
        "tilt_deg": f"{geom.tilt_deg:.0f}",
        "caption": caption,
        "footer_text": i18n.t("milkyway_footer", lang, tilt=f"{geom.tilt_deg:.0f}"),
        "radar_svg": milkyway.build_map_svg(obj, pos, geom, lang=lang, d=d),
        "readouts_top": 1208 + dy, "radar_top": dy // 2,
        "axis": _axis(H),
        "fonts": _fonts(),
    }
    result = RenderResult(png_path=Path(), html_path=None, obj=obj, notes=notes, card="milkyway", position=pos)
    return ctx, result


# --- Option 3 · "glass" design ---------------------------------------------------------
# The photo stays underneath every card; frosted panels carry the name and key facts on the
# cover, and the night it was taken (see glass.py). Same catalog, same astropy numbers.

GLASS_COVER_FACT_ROOM = 70       # how much taller the panel gets with a two-line fact under the "what it is" line
GLASS_COVER_STRIP_TOP = 850     # roughly where the cover's one panel starts (name, line, facts with the Moons row)
GLASS_DOME_W = 400               # the sky dome on the imaging-session card, next to the numbers
GLASS_SIDE = (464, 288)          # beside the dome: the 2 × 2 number tiles (px)
GLASS_GAP = 16
GLASS_READOUTS_TOP = 1174        # the readout row on the glass galactic cards


def _glass_context(session: Session, catalog: Catalog | None, lang: str, page_title: str) -> dict:
    """What every glass card shares: object, site, fonts, the photo (and its accent colour)."""
    lang = i18n.norm_lang(lang)
    H, dy = _card_h(session)
    site = load_locations().get(session.location)
    raw = resolve(session.object, session.overrides, online=session.online, catalog=catalog)
    obj = i18n.localize_object(raw, lang)
    fonts = _fonts()
    notes = []
    if not fonts["sans_variable"]:
        notes.append("InterVariable.ttf missing in assets/fonts — run `python scripts/fetch_fonts.py`; "
                     "the light title weights fall back to Inter Regular.")
    try:
        photo_path = session.resolve_photo()
    except FileNotFoundError as e:
        photo_path = image.make_placeholder(SAMPLES_DIR / "placeholder_m31.jpg")
        notes.append(f"{e}. Using synthetic placeholder {photo_path}.")
    src = image.load_photo(photo_path)
    photo = image.fit_cover(src, session.focus, session.zoom, (CARD_WIDTH, H))
    name = words.display_name(obj)
    inset = GLASS_DESIGN["inset"]
    tint = glass.glass_tint(photo, GLASS_DESIGN["bg_dim"], (inset, inset, CARD_WIDTH - inset, H - inset))
    return {
        "W": CARD_WIDTH, "H": H, "dy": dy, "g": GLASS_DESIGN, "lang": lang, "fonts": fonts,
        "obj": obj, "site": site, "session": session, "name": name,
        "page_title": page_title, "accent": glass.photo_accent(photo), "tint": tint,
        "photo_uri": image.to_data_uri(photo),
        "footer_left": i18n.gl("footer", lang, site=site.place(lang), date=_dates_line(session, lang)),
        "footer_right": scope_name(session, lang),
        "_raw": raw, "_src": src, "_photo": photo, "_photo_path": Path(photo_path), "_notes": notes,
    }


def _dates_line(session: Session, lang: str) -> str:
    """'11 September 2026', or the first to the last night of a stack that spans several."""
    if len(session.nights) > 1:
        return i18n.date_range_short(session.nights[0], session.nights[-1], lang)
    return i18n.date_words(session.date, lang)


def _glass_result(ctx: dict, card: str, summary: str, **extra) -> RenderResult:
    for k in ("_raw", "_src", "_photo"):
        ctx.pop(k, None)
    return RenderResult(png_path=Path(), html_path=None, obj=ctx["obj"], notes=ctx.pop("_notes"), card=card,
                        summary=summary, photo_path=ctx.pop("_photo_path"), **extra)


def _glass_night(ctx: dict, session: Session) -> ephem.NightTrack:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return ephem.compute_night(ctx["_raw"], ctx["site"], session.date, ctx["site"].timezone or load_locations().timezone,
                                   session.session_start, session.session_end, session.capture_time)


def build_glass_cover_context(session: Session, catalog: Catalog | None = None,
                              lang: str = "en") -> tuple[dict, RenderResult]:
    """Your photo, untouched, with one frosted panel along the bottom: the name, what it is, and a few
    numbers in plain words — real size (a galaxy's against the Milky Way), how many full Moons wide it looks."""
    ctx = _glass_context(session, catalog, lang, "cover")
    obj, lang = ctx["obj"], ctx["lang"]
    gl = lambda key, **kw: i18n.gl(key, lang, **kw)      # noqa: E731
    const = obj.constellation.upper() if obj.constellation else ""
    kicker = " · ".join(x for x in ((obj.id if ctx["name"] != obj.id else ""), const) if x)
    kind = words.kind_phrase(obj.type, lang)
    if kind and obj.distance_ly:
        line = gl("cover_line", kind=kind, dist=words.distance_words(obj.distance_ly, lang))
    else:
        line = f"{kind}." if kind else ""

    facts = []
    size_ly = words.real_size_ly(obj)
    if size_ly:
        n = words.real_size_number(size_ly)
        facts.append({"v": n, "k": gl("fact_size_1" if n == "1" else "fact_size")})
        if "galaxy" in ctx["_raw"].type.lower():       # the same size against ours, under the number
            v, how = words.milky_ways(size_ly)
            facts[-1]["sub"] = gl("fact_mw_times" if how == "times" else "fact_mw_pct", v=v)
    moons = words.moons_wide(obj)
    if moons:
        facts.append({"v": moons[0], "k": gl({"many": "fact_moons", "one": "fact_moon_1", "part": "fact_moon_part"}[moons[1]]),
                      "svg": glass.build_moons_svg(words.parse_size(obj)[0] / words.MOON_ARCMIN, ctx["accent"])})
    if obj.magnitude is not None:
        facts.append({"v": obj.magnitude_label, "k": gl("fact_mag")})

    fact = words.fun_fact(obj.id, lang)

    inset = GLASS_DESIGN["inset"]
    strip = (inset, GLASS_COVER_STRIP_TOP + ctx["dy"] - (GLASS_COVER_FACT_ROOM if fact else 0), CARD_WIDTH - inset,
             ctx["H"])
    contrast = image.probe_luminance(ctx["_photo"], strip)
    ctx.update(kicker=kicker, line=line, fact=fact, facts=facts,
               tint_bottom=glass.glass_tint(ctx["_photo"], 1.0, strip, target=60.0))
    summary = (f"{obj.id} · glass cover · {line} · " + " · ".join(f"{f['v']} {f['k'].lower()}" + (f" ({f['sub']})" if f.get("sub") else "") for f in facts)
               + f" · accent {ctx['accent']}")
    return ctx, _glass_result(ctx, "glass_cover", summary, contrast=contrast)


def build_glass_session_context(session: Session, catalog: Catalog | None = None,
                                lang: str = "en") -> tuple[dict, RenderResult]:
    """The night it was taken: the object's height through the night with the imaging
    window, the big numbers beside its path across the sky, and how it was captured."""
    ctx = _glass_context(session, catalog, lang, "session")
    obj, site, lang = ctx["obj"], ctx["site"], ctx["lang"]
    gl = lambda key, **kw: i18n.gl(key, lang, **kw)      # noqa: E731
    track = _glass_night(ctx, session)
    place = site.place(lang).replace(" ", " ")    # "Bavaria, Germany" on one line where a label wraps

    frames, gear = glass.exposure_parts(session.exposure)       # (count, "10") or, mixed, (count, "10/20")
    minutes = session.integration_min or (frames[0] * float(frames[1]) / 60 if frames and "/" not in frames[1] else None)
    total = glass.integration_words(minutes, lang) if minutes else None
    # each fact once: the lead says when, the chart shows the imaging window, the big numbers the subs,
    # the integration, the highest point and the Moon, the table where and with what.
    # A stack of several nights: the totals are the stack's, the curve and the dome its main night's
    many = len(session.nights) > 1
    lead = gl("session_sub_nights", k=len(session.nights),
              dates=i18n.date_range_short(session.nights[0], session.nights[-1], lang)) if many \
        else gl("session_sub_night", date=i18n.date_short(session.date, lang))

    pct = round(track.moon_illum * 100)
    peak_alt, _ = glass.night_peak(track)

    geom = glass.DomeGeometry(w=GLASS_DOME_W, radius=150.0, top_room=30.0)
    dome_svg, site_in_dome = glass.build_dome_svg(track, place, ctx["accent"], geom, lang)
    dome_caption = gl("dome_caption") if site_in_dome else gl("dome_caption_site", site=place)

    rows_left = [(gl("location"), place),
                 (gl("sky"), f"Bortle {site.bortle} · {words.bortle_words(site.bortle, lang)}")]
    rows_right = [(gl("telescope"), scope_name(session, lang)),
                  (gl("filter"), glass.filter_words(gear, lang) if gear else None)]
    stats = []
    if minutes:
        num, unit = glass.integration_stat(minutes)
        stats.append({"v": num, "unit": unit, "k": gl("stat_integration")})
    if frames:
        stats.append({"v": f"{frames[0]:,}", "unit": "", "k": gl("stat_subs_of", sec=frames[1])})
    stats.append({"v": f"{peak_alt:.0f}°", "unit": "", "k": gl("stat_peak")})
    stats.append({"v": f"{pct}%", "unit": "", "k": gl("stat_moon")})
    rows_full = [(gl("software"), session.software)] if session.software else []

    def keep(rows):
        return [{"k": k, "v": v} for k, v in rows if v]

    # when that light left: from leaving the object (and what was going on on Earth then) to reaching the
    # scope, with what happened on Earth on the way; recent light is told in calendar years (and how long ago in the heading), old light in
    # years ago (and the distance it crossed in the heading)
    trip, trip_meta, near = [], "", True
    t = float(obj.distance_ly or 0)
    if t >= 1:
        ref = session.date.year
        near = t < 10_000

        def when(years_ago: float, year: int | None = None) -> dict:
            """The number big, its words small under it: 1582 · 44 / BCE · 2.54 / million years ago."""
            if year is not None:
                return {"n": f"{year}"} if year > 0 else {"n": f"{-year:,}", "unit": gl("trip_bce")}
            n, _ = light.human_years(years_ago, lang)
            magnitude = "million" if 1e6 <= years_ago < 1e9 else ("billion" if years_ago >= 1e9 else None)
            return {"n": n, "unit": gl("trip_ago_unit", unit=i18n.years_phrase_words("", magnitude, lang).strip())}

        year0 = round(ref - t)                  # astronomical: year 0 is 1 BCE, the milestones' -1
        trip = [{"kind": "leave", "what": gl("trip_leaves", id=obj.id), "era": light.era_at(t, ref, lang),
                 **when(t, (year0 if year0 >= 1 else year0 - 1) if near else None)}]
        trip += [{"kind": "", "what": m.label, **when(m.years_ago, m.year)}
                 for m in light.select_trip(t, light.load_milestones(ref, lang=lang))]
        trip.append({"kind": "now", "what": gl("trip_arrives"), **when(0, ref)})
        trip_meta = gl("trip_ago", phrase=light.years_phrase(t, lang=lang)) if near \
            else gl("trip_km", km=light.km_label(t))

    kicker = " · ".join(x for x in (obj.id, ctx["name"] if ctx["name"] != obj.id else "") if x)
    ctx.update(
        kicker=kicker, title=gl("session_title"), lead=lead,
        # the light strip takes room from the chart; old light (a line more per stop) a little more
        night_svg=glass.build_night_svg(track, ctx["accent"], obj.id, pct, lang,
                                        h=((250 if near else 215) if trip else 300) + ctx["dy"] // 2,
                                        subs=_sub_marks(session, track, ctx["_notes"])),
        chart_caption=gl("chart_caption_of", date=i18n.date_short(session.date, lang).rsplit(" ", 1)[0],
                         k=len(session.nights)) if many else gl("chart_caption"),
        stats=stats,
        trip=trip, trip_label=gl("trip_title"), trip_meta=trip_meta,
        captured_label=gl("captured"),
        rows_left=keep(rows_left), rows_right=keep(rows_right), rows_full=keep(rows_full),
        side_w=GLASS_SIDE[0], side_h=GLASS_SIDE[1], gap=GLASS_GAP,
        dome_svg=dome_svg, dome_w=geom.w, dome_caption=dome_caption,
    )
    summary = (f"{obj.id} · glass session · " + (f"{frames[0]} × {frames[1]} s" if frames else "no frame count")
               + (f" · {total}" if total else ""))
    return ctx, _glass_result(ctx, "glass_session", summary, track=track)


GLASS_FRAME_STRIP_TOP = 1060     # roughly where the strip with the sentence starts on the frame card


def _label_kind(o: dict) -> str | None:
    """A frame label's icon: its kind, or (a session written before kinds) what its type says."""
    if o.get("kind"):
        return o["kind"]
    return "galaxy" if "galax" in (o.get("type") or "").lower() else None


def _frame_sentence(labels: list[dict], main: dict | None, lang: str, stars: int | None = None) -> str:
    """'13 galaxies besides NGC 7331, the farthest 392 million light-years away.' A group counts its members.
    With the stars Siril found: '5,034 stars of our own Milky Way, and behind them NGC 7331 and 12 more
    galaxies, the farthest 392 million light-years away.' Stars with a name only make the sentence when
    nothing beyond them is named: '1,940 stars of our own Milky Way, 6 of them with a name; the nearest
    342 light-years away.'"""
    gl = lambda key, **kw: i18n.gl(key, lang, **kw)      # noqa: E731
    named = [o for o in labels if _label_kind(o) == "star"]
    others = [o for o in labels if not o.get("main") and _label_kind(o) != "star"]
    n = sum(int(o.get("count") or 1) for o in others)
    if not n:
        if not named:
            return ""
        k = len(named)
        head = gl("frame_named_of" if k > 1 else "frame_named_of_one", stars=gl("frame_stars", stars=f"{stars:,}"), k=k) \
            if stars else gl("frame_named" if k > 1 else "frame_named_one", k=k)
        near = min((o["distance_ly"] for o in named if o.get("distance_ly")), default=None)
        if not near:
            return f"{head}."
        return gl("frame_near" if k > 1 else "frame_far_one", head=head, dist=words.distance_words(near, lang))
    kinds = {_label_kind(o) for o in others}
    galaxies = kinds == {"galaxy"}
    # what they are, when they're all one kind: galaxies, star clusters, nebulae; else objects
    kind = next(iter(kinds)) if len(kinds) == 1 and kinds <= {"galaxy", "cluster", "nebula"} else "object"
    what = gl(f"frame_{kind}" if n == 1 else
              f"frame_{ {'galaxy': 'galaxies', 'cluster': 'clusters', 'nebula': 'nebulae'}.get(kind, 'objects') }")
    far_key = "frame_far" if kind in ("galaxy", "nebula") else "frame_far_obj"     # la más / el más lejano
    local = i18n.common_name(main["name"], lang) if main else ""
    if stars:
        sp = gl("frame_stars", stars=f"{stars:,}")
        # Spanish: 'la Galaxia de Andrómeda', 'alrededor del Cúmulo de Hércules' (the strings leave out the "de")
        name = (i18n.es_name(local) if lang == "es" else with_article(local)) if main else ""
        if not galaxies:
            head = gl("frame_stars_others", stars=sp, n=f"{n:,}", what=what)
        elif main and "galax" in (main.get("type") or "").lower():
            head = gl("frame_stars_behind_main", stars=sp, main=name, n=f"{n:,}", what=what)
        else:
            head = gl("frame_stars_behind", stars=sp, n=f"{n:,}", what=what,
                      around=gl("frame_around", main=i18n.es_name(local, de=True) if lang == "es" else name) if main else "")
    elif main:
        head = gl("frame_besides", n=f"{n:,}", what=what, main=i18n.es_name(local, de=True) if lang == "es" else local)
    else:
        head = gl("frame_in", n=f"{n:,}", what=what)
    far = max((o["distance_ly"] for o in others if o.get("distance_ly")), default=None)
    if not far:
        return f"{head}."
    dist = words.distance_words(far, lang)
    return gl("frame_far_one" if n == 1 else far_key, head=head, dist=dist)


def build_glass_frame_context(session: Session, catalog: Catalog | None = None,
                              lang: str = "en") -> tuple[dict, RenderResult]:
    """What's in this frame: the whole photo with a ring round each plate-solved object you picked and a
    frosted tag with its name and distance, and one sentence along the bottom."""
    if not session.frame_labels:
        raise ValueError("no plate-solved objects picked for it (plate-solve the image, then pick them in the Cards panel)")
    from dataclasses import replace

    ctx = _glass_context(replace(session, zoom=1.0), catalog, lang, "frame")
    lang, src = ctx["lang"], ctx["_src"]
    sw, sh = src.size
    inset = GLASS_DESIGN["inset"]
    card = (CARD_WIDTH, ctx["H"])
    area = (inset - 14, inset - 14, CARD_WIDTH - inset + 14, GLASS_FRAME_STRIP_TOP + ctx["dy"] - 18)
    k, ox, oy = glass.frame_window(src.size, session.frame_labels, area, card=card)
    ctx["photo_uri"] = image.to_data_uri(glass.frame_photo(src, k, ox, oy, card))

    rings, off = [], []
    for o in session.frame_labels:
        cx, cy = (o["x"] * sw - ox) * k, (o["y"] * sh - oy) * k
        kind = _label_kind(o)
        if kind == "star":                         # a star has no size: the brighter, the wider its glow
            r = 12.0 + min(max(6.0 - float(o.get("mag") or 6), 0.0), 5.0) * 3
        else:
            r = max(float(o.get("r") or 0) * sw * k * 1.15, 13.0)
        if not (area[0] <= cx <= area[2] and area[1] <= cy <= area[3]):
            off.append(o["name"])
            continue
        big = r > 0.3 * CARD_WIDTH                 # wider than the card: a dot in its middle, no ring
        dist = format_distance(o["distance_ly"], lang) if o.get("distance_ly") else None
        # a star says what kind it is too: "orange giant · 210 ly"
        detail = " · ".join(x for x in (words.star_kind(o.get("sp"), lang), dist) if x) if kind == "star" else dist
        icon = glass.TAG_ICONS.get(kind or "")
        rings.append({"cx": cx, "cy": cy, "r": 44.0 if big else r, "big": big, "kind": kind, "icon": icon,
                      "w": glass.tag_width(o["name"], detail, bool(icon)),
                      "name": o["name"], "dist": detail, "main": bool(o.get("main"))})
    spots = glass.place_tags(rings, area)
    tags = []
    for ring, spot in zip(rings, spots):
        if spot is None:
            off.append(ring["name"])
            continue
        x = {"left": f"left:{spot['x0']:.0f}px", "right": f"right:{CARD_WIDTH - spot['x1']:.0f}px",
             "center": f"left:{(spot['x0'] + spot['x1']) / 2:.0f}px;transform:translateX(-50%)"}[spot["side"]]
        lx, ly = spot["lx"], spot["ly"]
        if ring["big"]:                            # the leader starts by the dot
            f = 9 / ring["r"]
            lx, ly = ring["cx"] + (lx - ring["cx"]) * f, ring["cy"] + (ly - ring["cy"]) * f
        tags.append({**ring, "style": f"{x};top:{spot['y0']:.0f}px", "lx": lx, "ly": ly,
                     "ax": spot["ax"], "ay": spot["ay"]})
    shown = [o for o in session.frame_labels if o["name"] not in off]
    main = next((o for o in shown if o.get("main")), None)
    notes = ctx["_notes"]
    if off:
        notes.append(f"No room on the card for {', '.join(off)} (outside the crop, under the panel, or crowded out).")
    obj = ctx["obj"]
    ctx.update(kicker=i18n.gl("frame_title", lang), line=_frame_sentence(shown, main, lang, session.frame_stars), tags=tags, tag_h=glass.TAG_H,
               tint_bottom=glass.glass_tint(ctx["_photo"], 1.0, (inset, GLASS_FRAME_STRIP_TOP + ctx["dy"],
                                                                  CARD_WIDTH - inset, ctx["H"]), target=60.0))
    summary = f"{obj.id} · glass frame · {len(tags)} named · {ctx['line']}"
    return ctx, _glass_result(ctx, "glass_frame", summary)


GLASS_STARLESS_STRIP_TOP = 1010   # roughly where the starless card's panel starts (no facts row: lower than the cover's)


def _starless_photo(session: Session, size: tuple[int, int]):
    """The starless copy of the photo, on the photo's own pixel grid (a copy saved at another size is scaled to it)."""
    from PIL import Image

    img = image.load_photo(session._resolve(session.starless))
    return img if img.size == size else img.resize(size, Image.Resampling.LANCZOS)


def build_glass_starless_context(session: Session, catalog: Catalog | None = None,
                                 lang: str = "en") -> tuple[dict, RenderResult]:
    """The cover's crop of the same photo with the stars taken out (<image>_starless.jpg): next to the cover in
    the carousel, a swipe takes the stars away. One frosted panel along the bottom says what's missing."""
    if not session.starless:
        raise ValueError("no starless copy of the photo (save it as <image>_starless.jpg beside the image)")
    ctx = _glass_context(session, catalog, lang, "starless")
    obj, lang = ctx["obj"], ctx["lang"]
    gl = lambda key, **kw: i18n.gl(key, lang, **kw)      # noqa: E731
    photo = image.fit_cover(_starless_photo(session, ctx["_src"].size), session.focus, session.zoom, (CARD_WIDTH, ctx["H"]))
    ctx["photo_uri"] = image.to_data_uri(photo)
    typ = ctx["_raw"].type.lower()
    line = gl("starless_line_n", n=f"{session.frame_stars:,}") if session.frame_stars else gl("starless_line")
    left = "starless_galaxy" if "galax" in typ else "starless_nebula" if ("nebula" in typ or "remnant" in typ) else None
    if left:
        line += " " + gl(left)
    inset = GLASS_DESIGN["inset"]
    strip = (inset, GLASS_STARLESS_STRIP_TOP + ctx["dy"], CARD_WIDTH - inset, ctx["H"])
    ctx.update(kicker=" · ".join(x for x in (gl("starless_kicker"), obj.id if ctx["name"] != obj.id else "") if x),
               line=line, tint_bottom=glass.glass_tint(photo, 1.0, strip, target=60.0))
    return ctx, _glass_result(ctx, "glass_starless", f"{obj.id} · glass starless · {line}")


COMPARE_MIRROR_M = {"hst": 2.4, "phat": 2.4, "jwst": 6.5, "jwstepo": 6.5}     # their mirror, across


def _scope(session, lang: str) -> tuple[str, bool]:
    """The telescope as the scan named it from the subs ("Seestar S30 Pro"), else the default telescope's name, without
    the scan's English mark for the wide-angle camera; and whether the photo is that camera's."""
    from ..library.build import WIDE_CAMERA
    name = session.telescope or ""
    wide = name.endswith(WIDE_CAMERA)
    return (name[:-len(WIDE_CAMERA)] if wide else name) or telescopes.default().name, wide


def scope_name(session, lang: str) -> str:
    """The telescope for a card's footer and rows: "Seestar S30 Pro", or "Seestar S50 Pro · wide-angle camera"
    in the card's language for a wide-angle camera."""
    name, wide = _scope(session, lang)
    return i18n.gl("wide_camera", lang, scope=name) if wide else name


def aperture_mm(session) -> int | None:
    """The lens across, from the session's telescope profile (30 mm on an S30 Pro), else the default telescope's;
    None for a wide-angle camera, whose lens size the files don't give."""
    name, wide = _scope(session, "en")
    if wide:
        return None
    t = telescopes.find(name) or telescopes.default()
    return round(t.aperture_mm)
COMPARE_PICS = (276, 1194)       # px: where the two pictures sit, between the heading and the credit
COMPARE_GAP = 16
COMPARE_SLACK = 1.35             # a picture's panel may be this much wider than the picture (its top and bottom cut)
COMPARE_LONG = 2000              # px: the long side a picture is kept at, at most


def build_glass_compare_context(session: Session, catalog: Catalog | None = None,
                                lang: str = "en") -> tuple[dict, RenderResult]:
    """Your telescope against Hubble (or Webb): the same patch of sky, star for star, your photo above and theirs below,
    at the same scale and turn (survey.compare_for_version), with their credit along the bottom."""
    from PIL import Image, ImageOps

    c = session.compare
    if not c:
        raise ValueError("neither Hubble nor Webb has a picture of this field")
    ctx = _glass_context(session, catalog, lang, "compare")
    obj, lang = ctx["obj"], ctx["lang"]
    gl = lambda key, **kw: i18n.gl(key, lang, **kw)      # noqa: E731

    def load(path: str, box) -> Image.Image:
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im)
            im = (im.crop(tuple(box)) if box else im).convert("RGB")
        im.thumbnail((COMPARE_LONG, COMPARE_LONG), Image.Resampling.LANCZOS)
        return im

    mine, theirs = load(c["mine"], c.get("box")), load(c["theirs"], None)
    # both panels the same size, so both pictures (the same field) are cut the same way
    aspect = theirs.width / theirs.height
    avail_w = CARD_WIDTH - 2 * GLASS_DESIGN["inset"]
    h = (COMPARE_PICS[1] + ctx["dy"] - COMPARE_PICS[0] - COMPARE_GAP) / 2      # a taller card: taller pictures
    w = min(avail_w, h * aspect * COMPARE_SLACK)
    if w / h > aspect * COMPARE_SLACK * 1.0001:          # never cut more than the slack off a wide picture's sides
        h = w / (aspect * COMPARE_SLACK)
    scope = c["survey"]
    m = COMPARE_MIRROR_M.get(c["source"], 2.4)
    m_text = f"{m:g}".replace(".", ",") if lang == "es" else f"{m:g}"
    minutes = session.integration_min
    mm = aperture_mm(session)
    short = _scope(session, lang)[0]                       # "Dwarf mini", without its wide-angle camera's words
    mine_label = ((gl("compare_mine", mine=scope_name(session, lang), mm=mm) if mm else scope_name(session, lang))
                  + (f" · {glass.integration_words(minutes, lang)}" if minutes else ""))
    ctx.update(
        kicker=" · ".join(x for x in (gl("compare_kicker", mine=short, scope=scope), obj.id if ctx["name"] != obj.id else "") if x),
        line=(gl("compare_line", mine=short, scope=scope, m=m_text, mm=mm, x=round(m * 1000 / mm)) if mm
              else gl("compare_line_wide", scope=scope, m=m_text)),
        pics=[{"uri": image.to_data_uri(mine), "label": mine_label, "mine": True},
              {"uri": image.to_data_uri(theirs), "label": gl("compare_theirs", scope=scope, m=m_text), "mine": False}],
        pic_w=round(w), pic_h=round(h), pics_top=COMPARE_PICS[0], gap=COMPARE_GAP,
        credit=gl("compare_credit", scope=scope, credit=c["credit"]),
    )
    ctx["_notes"].append(f"{scope}'s picture is theirs: the card carries their credit. {c['terms']}")
    return ctx, _glass_result(ctx, "glass_compare", f"{obj.id} · glass compare · {scope} · {c['credit']}")


# the stars card's one thin strip along the bottom, so the stars of the whole photo show above it: the number and a
# small histogram side by side, the footer under them
STARS_STRIP_H = 184             # px, the strip's height
STARS_COUNT_W = 240             # px, the number and its words
STARS_HIST_GAP = 30             # px between them and the histogram
STARS_HIST_W = CARD_WIDTH - 2 * GLASS_DESIGN["inset"] - 68 - STARS_COUNT_W - STARS_HIST_GAP


def _stars_strip_top(H: int) -> int:
    """Where the stars card's strip starts."""
    return H - GLASS_DESIGN["inset"] - STARS_STRIP_H


DIST_STOPS = ((0.0, (255, 168, 96)), (0.5, (242, 238, 230)), (1.0, (118, 168, 255)))     # as the page's layer


def dist_color(ly: float) -> str:
    """A star's colour by its distance, as on the Plate solving layer: 100 ly warm, ~1,800 white, 30,000 blue."""
    t = min(max((math.log10(max(ly, 1.0)) - 2) / 2.5, 0.0), 1.0)
    (t0, a), (t1, b) = (DIST_STOPS[0], DIST_STOPS[1]) if t <= 0.5 else (DIST_STOPS[1], DIST_STOPS[2])
    f = (t - t0) / (t1 - t0)
    return "#" + "".join(f"{round(x + (y - x) * f):02x}" for x, y in zip(a, b))


def _sig3(n: float) -> str:
    return f"{int(float(f'{n:.3g}')):,}"


def _dist_histogram_svg(h: dict, lang: str, marks: list[dict] = (), target: tuple[str, float, str] | None = None,
                        w: float = STARS_HIST_W, ht: float = 58) -> str:
    """The stars' distances as bars on a log scale, each coloured as its stars are; ticks at 100, 1,000 … ly.
    marks: the stars ringed on the photo ({ly, color}), a small ring on the axis each in its colour (their words
    are on the photo); target: (its id, its distance in ly, the distance in words), a dashed line where it is, or
    an arrow at the right edge when it is farther than every star."""
    counts, lo, dex = h["counts"], h["lo"], h["dex"]
    n, top = len(counts), max(max(h["counts"]), 1)
    bw = w / max(n, 1)
    x_of = lambda ly: (math.log10(max(ly, 1.0)) - lo) / dex * bw      # noqa: E731
    room = 20 if target else 0                  # headroom over the tallest bar for the target's name
    bars = "".join(f'<rect x="{i * bw + 1:.1f}" y="{ht - c / top * (ht - room):.1f}" width="{bw - 2:.1f}" '
                   f'height="{c / top * (ht - room):.1f}" rx="2" fill="{dist_color(10 ** (lo + (i + 0.5) * dex))}"/>'
                   for i, c in enumerate(counts))
    ring_svg = [f'<circle cx="{min(max(x_of(m["ly"]), 7.0), w - 7):.1f}" cy="{ht + 9}" r="6" fill="none" '
                f'stroke="{m["color"]}" stroke-width="2.5"/>' for m in marks]
    unit = "a.l." if lang == "es" else "ly"
    ticks = "".join(f'<line x1="{(k - lo) / dex * bw:.1f}" x2="{(k - lo) / dex * bw:.1f}" y1="{ht + 2}" y2="{ht + 6}"/>'
                    f'<text x="{(k - lo) / dex * bw:.1f}" y="{ht + 32}">{10 ** k:,} {unit}</text>'
                    for k in range(math.ceil(lo), math.floor(lo + n * dex) + 1))
    obj = ""
    if target:
        name, ly, words_ = target
        x = x_of(ly)
        if x <= w:          # inside the scale: a dashed line, its name at the top
            anchor, tx = ("end", x - 8) if x > w * 0.7 else ("start", x + 8)
            obj = (f'<line class="obj-under" x1="{x:.1f}" x2="{x:.1f}" y1="0" y2="{ht}"/>'
                   f'<line class="obj" x1="{x:.1f}" x2="{x:.1f}" y1="0" y2="{ht}"/>'
                   f'<text class="obj" x="{tx:.1f}" y="10" text-anchor="{anchor}">{name}</text>')
        else:               # beyond every star (a galaxy): an arrow off the right edge
            obj = f'<text class="obj" x="{w}" y="10" text-anchor="end">{name} → {words_}</text>'
    height = ht + 36
    return (f'<svg class="hist" viewBox="0 -14 {w} {height + 14}" width="{w}" height="{height + 14}">{bars}{obj}'
            f'<g class="ax"><line x1="0" x2="{w}" y1="{ht + 1}" y2="{ht + 1}"/>{ticks}</g>{"".join(ring_svg)}</svg>')


def _place_tag(cx: float, cy: float, w: float, h: float, taken: list[tuple[float, float, float, float]],
               inset: float, bottom: float) -> tuple[float, float]:
    """Where a star's tag goes: beside its ring (right, then left), level with it first, then further up or down
    step by step; the first spot on the card above the panel and clear of the other tags and rings, else the one
    that covers the least of them."""
    def overlap(x0, y0):
        return sum(max(0.0, min(x0 + w, b) - max(x0, a)) * max(0.0, min(y0 + h, e) - max(y0, c)) for a, c, b, e in taken)

    level = cy - h / 2 + 12
    mid = min(max(cx - w / 2, inset), CARD_WIDTH - inset - w)      # under or over the ring, centred on it
    spots = []
    for dy in [0] + [s * k for k in range(24, 361, 24) for s in (1, -1)]:
        for x in (cx + 40, cx - 40 - w):
            x0, y0 = x, min(max(level + dy, inset), bottom - h)
            if inset <= x0 and x0 + w <= CARD_WIDTH - inset and abs(y0 + h / 2 - cy) < h / 2 + 150:
                spots.append((x0, y0))
        if dy == 0:
            spots += [(mid, y) for y in (cy + 40, cy - 40 - h) if inset <= y and y + h <= bottom]
    if not spots:
        return min(max(cx + 40, inset), CARD_WIDTH - inset - w), min(max(level, inset), bottom - h)
    return min(spots, key=lambda p: (overlap(*p) > 0, overlap(*p), spots.index(p)))


def _seen_stars(d: dict, size: tuple[int, int], session: Session) -> list[tuple]:
    """The stars the cover's crop shows above the stars card's strip, their ring clear of it: (light-years, card x,
    card y, Gaia G, photo x, photo y, index into d["stars"]). size: the photo's, which may differ from the solve's."""
    H, _ = _card_h(session)
    l, t, r, b = image.crop_box(size, session.focus, session.zoom, (CARD_WIDTH, H))
    k = CARD_WIDTH / (r - l)
    sx, sy = size[0] / d["width"], size[1] / d["height"]
    inset = GLASS_DESIGN["inset"]
    seen = []
    for i, (x, y, ly, g, *_) in enumerate(d["stars"]):
        cx, cy = (x * sx - l) * k, (y * sy - t) * k
        if inset + 30 <= cx <= CARD_WIDTH - inset - 30 and inset + 30 <= cy <= _stars_strip_top(H) - 40:
            seen.append((ly, cx, cy, g, x, y, i))
    return seen


def _star_picks(seen: list[tuple], d: dict) -> list[tuple[tuple, list[str]]]:
    """The nearest, the farthest (no farther than the 99th percentile's) and the brightest of the stars seen, one
    entry a star with the words for what it is: the brightest may be the nearest too."""
    near = min(seen)
    far = max((s for s in seen if s[0] <= d["farthest"]), default=max(seen))
    bright = min(seen, key=lambda s: s[3])
    picks: list[tuple[tuple, list[str]]] = []
    for s, label in ((near, "dist_nearest"), (far, "dist_farthest"), (bright, "dist_brightest")):
        for p in picks:
            if p[0] is s:
                p[1].append(label)
                break
        else:
            picks.append((s, [label]))
    return picks


def build_glass_stars_context(session: Session, catalog: Catalog | None = None,
                              lang: str = "en") -> tuple[dict, RenderResult]:
    """The stars in this photo: the cover's crop with the nearest, the farthest and the brightest star it shows
    ringed and told (how far, when their light left), and along the bottom one thin strip: how many stars Gaia
    measured and a small histogram of their distances coloured as the Plate solving layer."""
    d = session.stardist
    if not d or not d.get("stars"):
        raise ValueError("no stars with a distance (plate-solve the image; Gaia must reach its field)")
    ctx = _glass_context(session, catalog, lang, "stars")
    obj, lang, src = ctx["obj"], ctx["lang"], ctx["_src"]
    gl = lambda key, **kw: i18n.gl(key, lang, **kw)      # noqa: E731
    year = session.date.year

    def when(ly: float) -> tuple[str, bool]:             # (words, whether it is a calendar year)
        y = round(year - ly)
        return (str(y), True) if ly < 1500 and y > 0 else (_sig3(ly), False)

    inset = GLASS_DESIGN["inset"]
    seen = _seen_stars(d, src.size, session)

    def num(v: float) -> str:
        s = f"{v:.1f}"
        return s.replace(".", ",") if lang == "es" else s

    def where(ly: float) -> str:
        """Under a star's distance: when its light left, while that is a year on the calendar; else (the years
        ago would only repeat the light-years) where it is against the target, in front of it or behind it."""
        w, cal = when(ly)
        if cal:
            return gl("dist_left", y=w)
        if obj.distance_ly and ly > obj.distance_ly:
            return gl("dist_behind", id=obj.id, x=num(ly / obj.distance_ly).removesuffix(",0").removesuffix(".0"))
        if obj.distance_ly:
            return gl("dist_front", id=obj.id)
        return gl("dist_left_ago", n=w)

    def name_of(s) -> str | None:              # a star with a name Plate solving kept, within a few px of it
        return next((n["name"] for n in d.get("named") or [] if math.hypot(n["x"] - s[4], n["y"] - s[5]) < 8), None)

    rings = []
    for s, labels in _star_picks(seen, d) if seen else []:     # the extremes the card shows, above its strip
        ly, cx, cy, g = s[:4]
        label = " · ".join(gl(x) if i == 0 else gl(x)[0].lower() + gl(x)[1:] for i, x in enumerate(labels))
        subs = [where(ly)]
        if "dist_brightest" in labels:                 # its magnitude, and its name when it has one
            subs = [x for x in (name_of(s), gl("dist_mag", m=num(g))) if x] + ([] if labels == ["dist_brightest"] else subs)
        rings.append({"cx": cx, "cy": cy, "ly": ly, "color": dist_color(ly), "label": label,
                      "dist": words.distance_words(ly, lang), "left": " · ".join(subs)})
    count = f"{d['measured']:,}"
    hist_svg = _dist_histogram_svg(d["histogram"], lang, rings,
                                   (obj.id, obj.distance_ly, words.distance_words(obj.distance_ly, lang))
                                   if obj.distance_ly else None)
    strip_top = _stars_strip_top(ctx["H"])
    boxes: list[tuple[float, float, float, float]] = [(r["cx"] - 30, r["cy"] - 30, r["cx"] + 30, r["cy"] + 30) for r in rings]
    for r in rings:
        # the tag's size, about (its text measured by character, as the template sets it)
        w = 36 + max(len(r["label"]) * 11.2, len(r["dist"]) * 13.0, len(r["left"]) * 8.6)
        h = 88
        x0, y0 = _place_tag(r["cx"], r["cy"], w, h, boxes, inset, strip_top - 14)
        boxes.append((x0, y0, x0 + w, y0 + h))
        r["style"] = f"left:{x0:.0f}px;top:{y0:.0f}px"
    strip = (inset, strip_top, CARD_WIDTH - inset, ctx["H"])
    ctx.update(count=count, count_label=gl("dist_count"), hist_svg=hist_svg, rings=rings, footer_right=gl("dist_credit"),
               strip_h=STARS_STRIP_H, count_w=STARS_COUNT_W, hist_gap=STARS_HIST_GAP, _strip_top=strip_top,
               tint_bottom=glass.glass_tint(ctx["_photo"], 1.0, strip, target=60.0))
    summary = f"{obj.id} · glass stars · {d['measured']} of {d['found']} · {len(rings)} ringed"
    return ctx, _glass_result(ctx, "glass_stars", summary)


# --- the HR diagram: the stars of the photo by colour and true brightness ---------------------------------------

# a star's colour by Gaia's BP−RP, blue hot stars to orange-red cool ones: stronger than an eye would see them, so
# the blues and the reds stay apart for a colour-blind eye too (the same scale as the Plate solving layer, app.js)
STAR_RGB = ((-0.4, (64, 112, 255)), (0.0, (98, 145, 255)), (0.4, (170, 196, 255)), (0.8, (255, 244, 226)),
            (1.2, (255, 204, 128)), (1.8, (255, 156, 64)), (2.6, (255, 108, 40)), (3.6, (238, 66, 34)))
HR_X = (-0.5, 3.5)          # BP−RP across the plot
HR_Y = (-5.5, 14.0)         # absolute magnitude, bright at the top
HR_TEMPS = ((0.0, "10,000 K"), (0.73, "6,000 K"), (1.75, "4,000 K"), (3.0, "3,000 K"))   # about, for dwarfs
SUN_BP_RP, SUN_MG = 0.82, 4.67
HR_MAX_DOTS = 22000         # more than this many stars: an even sample of them (the picture is the same)


def star_rgb(bp_rp: float) -> str:
    stops = STAR_RGB
    c = min(max(bp_rp, stops[0][0]), stops[-1][0])
    for (x0, a), (x1, b) in zip(stops, stops[1:]):
        if c <= x1:
            f = (c - x0) / (x1 - x0)
            return "#" + "".join(f"{round(p + (q - p) * f):02x}" for p, q in zip(a, b))
    return "#{:02x}{:02x}{:02x}".format(*stops[-1][1])


def _hr_inside(points: list[list]) -> tuple[list[list], int]:
    """The stars inside the diagram's frame, and the step of the even sample of them that is drawn."""
    inside = [p for p in points if HR_X[0] <= p[1] <= HR_X[1] and HR_Y[0] <= p[2] <= HR_Y[1]]
    return inside, max(1, math.ceil(len(inside) / HR_MAX_DOTS))


def _text_box(x: float, y: float, text: str, size: float, anchor: str = "start", em: float = 0.56) -> tuple:
    """About where an SVG text of `size` px sits (x0, y0, x1, y1), with (x, y) its anchor on the baseline."""
    w = len(text) * size * em
    x0 = x - (w if anchor == "end" else w / 2 if anchor == "middle" else 0)
    return x0, y - size * 0.78, x0 + w, y + size * 0.22


def _hits(a: tuple, b: tuple, pad: float = 4) -> float:
    """How much two boxes overlap (0 when they are `pad` px apart or more)."""
    dx = min(a[2], b[2]) - max(a[0], b[0]) + pad
    dy = min(a[3], b[3]) - max(a[1], b[1]) + pad
    return dx * dy if dx > 0 and dy > 0 else 0


def hr_scale(w: float, h: float):
    """The HR diagram's plot inside its w × h SVG: (left, top, width, height, X, Y), X(BP−RP) and Y(M_G) in SVG px."""
    left, right, top, bottom = 96, 18, 12, 70
    pw, ph = w - left - right, h - top - bottom
    X = lambda c: left + (c - HR_X[0]) / (HR_X[1] - HR_X[0]) * pw      # noqa: E731
    Y = lambda m: top + (m - HR_Y[0]) / (HR_Y[1] - HR_Y[0]) * ph       # noqa: E731
    return left, top, pw, ph, X, Y


def _hr_svg(points: list[list], marks: list[dict], lang: str, w: float = 904, h: float = 880,
            with_dots: bool = True) -> str:
    """The HR diagram: each star a dot in its own colour, BP−RP across (hot to cool) and the absolute magnitude up
    (in the Sun's light, 10,000× to 1/100), the Sun, the main sequence, the giants and the white dwarfs named, and
    the stars ringed on the photo ({bp_rp, mg, color, label}) ringed here too. Without dots for the HR video
    (video/hr.py), which draws them itself and brings in the Sun, each name and each ring by its group."""
    gl = lambda key, **kw: i18n.gl(key, lang, **kw)      # noqa: E731
    left, top, pw, ph, X, Y = hr_scale(w, h)
    inside, step = _hr_inside(points)
    dots = "".join(f'<circle cx="{X(c):.1f}" cy="{Y(m):.1f}" r="2.3" fill="{star_rgb(c)}"/>'
                   for _, c, m, _ in inside[::step]) if with_dots else ""
    # the light against the Sun's, up the left; the temperature, about, along the bottom
    yt = "".join(f'<line x1="{left - 8}" x2="{left}" y1="{Y(m):.1f}" y2="{Y(m):.1f}"/><text x="{left - 14}" y="{Y(m) + 6:.1f}" '
                 f'text-anchor="end">{t}</text>'
                 for m, t in ((SUN_MG - 2.5 * math.log10(L), lab) for L, lab in
                              ((1e4, "10,000×"), (1e2, "100×"), (1, "1×"), (1e-2, "1/100"))) if HR_Y[0] <= m <= HR_Y[1])
    xt = "".join(f'<line x1="{X(c):.1f}" x2="{X(c):.1f}" y1="{top + ph}" y2="{top + ph + 8}"/>'
                 f'<text x="{X(c):.1f}" y="{top + ph + 30}" text-anchor="middle">{t}</text>' for c, t in HR_TEMPS)
    axes = (f'<g class="ax"><rect x="{left}" y="{top}" width="{pw}" height="{ph}"/>{yt}{xt}'
            f'<text class="t" x="{left}" y="{h - 6}">← {gl("hr_hot")}</text>'
            f'<text class="t" x="{left + pw}" y="{h - 6}" text-anchor="end">{gl("hr_cool")} →</text>'
            f'<text class="t" transform="translate(22 {top + ph / 2}) rotate(-90)" text-anchor="middle">{gl("hr_light")}</text></g>')
    # what the names and tags must keep clear of: the rings, the Sun and its name, and each other
    sx, sy = X(SUN_BP_RP), Y(SUN_MG)
    at = [(X(min(max(m["bp_rp"], HR_X[0]), HR_X[1])), Y(min(max(m["mg"], HR_Y[0]), HR_Y[1]))) for m in marks]
    rings_box = [(x - 14, y - 14, x + 14, y + 14) for x, y in at]
    taken = [*rings_box, (sx - 11, sy - 11, sx + 11, sy + 11), _text_box(sx - 16, sy + 6, gl("hr_sun"), 19, "end")]
    clash = lambda boxes: sum(_hits(b, o) for b in boxes for o in taken)      # noqa: E731
    # where the kinds of star are: the main sequence named along its slant (from about M 1 at BP−RP 0.2 to M 10 at
    # 2.6), a little under it, slid along it to where no ring is; the giants above the red clump
    ang = math.atan2(Y(10) - Y(1), X(2.6) - X(0.2))
    ms_name, half = gl("hr_main"), len(gl("hr_main")) * 22 * 0.64 / 2
    best = None
    for c in (1.75, 1.55, 1.95, 1.35, 2.15, 1.15):
        mx, my = X(c), Y(1 + (c - 0.2) * 9 / 2.4 + 0.8)
        # the rotated name as a row of small boxes along its baseline, raised half a letter
        boxes = [(bx - 8, by - 8, bx + 8, by + 8) for t in range(-int(half), int(half) + 1, 14)
                 for bx, by in [(mx + t * math.cos(ang) + 9 * math.sin(ang), my + t * math.sin(ang) - 9 * math.cos(ang))]]
        score = clash(boxes)
        if best is None or score < best[0]:
            best = (score, mx, my, boxes)
        if not score:
            break
    _, mx, my, boxes = best
    taken += boxes
    regions = (f'<g class="region"><text class="rg" transform="translate({mx:.1f} {my:.1f}) '
               f'rotate({math.degrees(ang):.1f})" text-anchor="middle">{ms_name}</text></g>')
    best = None
    for gx, gy in ((X(2.0), Y(-2.4)), (X(2.35), Y(-2.4)), (X(1.65), Y(-2.4)), (X(2.0), Y(-3.6)), (X(2.6), Y(-3.6))):
        box = _text_box(gx, gy, gl("hr_giants"), 22, "middle", 0.64)
        score = clash([box])
        if best is None or score < best[0]:
            best = (score, gx, gy, box)
        if not score:
            break
    _, gx, gy, box = best
    taken.append(box)
    regions += (f'<g class="region"><text class="rg" x="{gx:.1f}" y="{gy:.1f}" text-anchor="middle">'
                f'{gl("hr_giants")}</text></g>')
    # the white dwarfs named only where the photo has some: faint and hot, well under the main sequence
    if sum(1 for _, c, m, _ in inside if c < 0.9 and m > 10 + 2.5 * c) >= 3:
        regions += (f'<g class="region"><text class="rg" x="{X(0.35):.1f}" y="{Y(12.6):.1f}" text-anchor="middle">'
                    f'{gl("hr_dwarfs")}</text></g>')
        taken.append(_text_box(X(0.35), Y(12.6), gl("hr_dwarfs"), 22, "middle", 0.64))
    sun = (f'<g class="sunmk"><circle class="sun" cx="{sx:.1f}" cy="{sy:.1f}" r="9"/>'
           f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="2.6" fill="#fff"/>'
           f'<text class="sun" x="{sx - 16:.1f}" y="{sy + 6:.1f}" text-anchor="end">{gl("hr_sun")}</text></g>')
    # each ringed star's tag beside it, on the side with room first, else above or below: the first place clear
    # of everything above and of the tags already placed, inside the frame
    rings = ""
    for m, (x, y) in zip(marks, at):
        near, far = ("end", x - 18), ("start", x + 18)
        if x <= left + pw * 0.62:
            near, far = far, near
        spots = [(*near, y + 6), (*far, y + 6), (*near, y - 16), (*far, y - 16), (*near, y + 28), (*far, y + 28),
                 ("middle", x, y - 22), ("middle", x, y + 38)]
        best = None
        for anchor, tx, ty in spots:
            box = _text_box(tx, ty, m["label"], 18, anchor)
            out = max(0, left + 4 - box[0]) + max(0, box[2] - (left + pw - 4)) + max(0, top + 4 - box[1]) \
                + max(0, box[3] - (top + ph - 4))
            score = clash([box]) + out * 1000
            if best is None or score < best[0]:
                best = (score, anchor, tx, ty, box)
            if not score:
                break
        _, anchor, tx, ty, box = best
        taken.append(box)
        rings += (f'<g class="mark"><circle cx="{x:.1f}" cy="{y:.1f}" r="12" fill="none" stroke="{m["color"]}" '
                  f'stroke-width="3"/><text class="mk" x="{tx:.1f}" y="{ty:.1f}" text-anchor="{anchor}" '
                  f'fill="{m["color"]}">{m["label"]}</text></g>')
    return (f'<svg class="hr" viewBox="0 0 {w} {h}" width="{w}" height="{h}" preserveAspectRatio="xMidYMax meet">'
            f'{axes}<g class="dots">{dots}</g>{regions}{sun}{rings}</svg>')


HR_INSET_BOX = (260, 300)          # px: the HR card's photo, beside the heading, at its widest and tallest
HR_GAP = 24                        # px between the photo and the heading


def _hr_inset(src, d: dict, points: list[list], marks: list[dict]) -> dict:
    """The photo small, its stars as the diagram's dots (the same colour, the same sample) and the three ringed
    stars ringed in their places: {uri, svg, w, h}. No plate-solve circles."""
    from PIL import Image, ImageEnhance

    a = src.width / src.height
    bw, bh = HR_INSET_BOX
    w, h = (bh * a, bh) if bh * a <= bw else (bw, bw / a)
    small = src.resize((round(w * 2), round(h * 2)), Image.Resampling.LANCZOS)
    small = ImageEnhance.Brightness(small).enhance(0.8)
    kx, ky = w / d["width"], h / d["height"]
    stars = d["stars"]
    inside, step = _hr_inside(points)
    dots = "".join(f'<circle cx="{stars[i][0] * kx:.1f}" cy="{stars[i][1] * ky:.1f}" r="0.6" fill="{star_rgb(c)}"/>'
                   for i, c, _, _ in inside[::step])
    rings = "".join(f'<circle cx="{m["x"] * kx:.1f}" cy="{m["y"] * ky:.1f}" r="7" fill="none" stroke="{m["color"]}" '
                    f'stroke-width="2"/>' for m in marks)
    svg = f'<svg viewBox="0 0 {w:.1f} {h:.1f}" width="{w:.0f}" height="{h:.0f}"><g class="dots">{dots}</g>{rings}</svg>'
    return {"uri": image.to_data_uri(small), "svg": svg, "w": round(w), "h": round(h)}


def hr_marks(d: dict, points: list[list], seen: list[tuple], lang: str) -> list[dict]:
    """The nearest, the farthest and the brightest of the stars seen (_seen_stars' tuples) that are on the diagram:
    [{bp_rp, mg, color, x, y (photo px of the solve), label, i (index into d["stars"])}]."""
    by_index = {p[0]: p for p in points}
    marks = []
    for s, labels in (_star_picks(seen, d) if seen else []):
        p = by_index.get(s[6])
        if p:
            # only each part's first letter lowered: "la más brillante desde la Tierra" keeps its capital
            words_ = [i18n.gl(x, lang) for x in labels]
            label = " · ".join(w if i == 0 and lang != "en" else w[0].lower() + w[1:] for i, w in enumerate(words_))
            marks.append({"bp_rp": p[1], "mg": p[2], "color": dist_color(s[0]), "x": s[4], "y": s[5], "i": s[6],
                          "label": label})
    return marks


def build_glass_hr_context(session: Session, catalog: Catalog | None = None,
                           lang: str = "en") -> tuple[dict, RenderResult]:
    """What kind of stars they are: the stars of the photo on a Hertzsprung–Russell diagram, from Gaia's colours
    and distances (library/stardist.hr_points), the nearest, the farthest and the brightest of the stars card
    ringed, over the photo blurred."""
    from ..library import stardist

    d = session.stardist
    points = stardist.hr_points(d["stars"]) if d and d.get("stars") else []
    if len(points) < 50:
        raise ValueError("too few stars with a colour and a distance from Gaia for an HR diagram")
    ctx = _glass_context(session, catalog, lang, "hr")
    obj, lang = ctx["obj"], ctx["lang"]
    gl = lambda key, **kw: i18n.gl(key, lang, **kw)      # noqa: E731
    marks = hr_marks(d, points, _seen_stars(d, ctx["_src"].size, session), lang)
    dusty = sum(1 for p in points if p[3])
    # the photo beside the heading, a corner the white dwarfs (bottom left) never reach; the plot a little shorter
    inset = _hr_inset(ctx["_src"], d, points, marks)
    w = CARD_WIDTH - 2 * GLASS_DESIGN["inset"] - 96            # the panel's inside, between its paddings
    h = ctx["H"] - 530
    ctx.update(kicker=" · ".join(x for x in (gl("dist_kicker"), obj.id) if x), title=gl("hr_title"),
               line=gl("hr_line", n=f"{len(points):,}"), hr_svg=_hr_svg(points, marks, lang, w, h),
               dust=gl("hr_dust", k=f"{dusty:,}") if dusty else "", footer_right=gl("hr_credit"),
               inset=inset, inset_label=gl("hr_photo"), gap=HR_GAP)
    return ctx, _glass_result(ctx, "glass_hr", f"{obj.id} · glass HR · {len(points)} stars, {dusty} dust-corrected")


def build_glass_galactic_context(session: Session, catalog: Catalog | None = None, lang: str = "en",
                                 card: str = "galaxy") -> tuple[dict, RenderResult]:
    """Option 1's galactic cards (radar, 3-D view, Milky Way to scale) on glass: the same numbers and
    drawing from galaxy.py / galaxy3d.py / milkyway.py, in white ink with the photo's accent for the
    object, over your blurred photo."""
    ctx = _glass_context(session, catalog, lang, card)
    lang = ctx["lang"]
    build = {"galaxy": build_galaxy_context, "galaxy3d": build_galaxy3d_context,
             "milkyway": build_milkyway_context}[card]
    extra = {"geom": galaxy.RadarGeometry(cy=772, radius=356)} if card == "galaxy" else {}   # clear of the readouts
    tech, tech_result = build(session, catalog, lang, d=glass.svg_design(ctx["accent"]), **extra)
    L, obj, pos = tech["L"], tech["obj"], tech["pos"]
    dist, z = obj.distance_label, tech["z_label"]
    if card == "galaxy":
        kicker, bigs = L["galactic_position"], [("l", pos.l_label, False), ("b", pos.b_label, False)]
        sub = f"{obj.common_name.upper()} · {dist} {L['from_the_sun']} · {tech['r_gc_label']} {L['from_the_gc']}"
    elif card == "galaxy3d":
        kicker = L["galactic_position_3d"]
        bigs = [("b", pos.b_label, False), (tech["big2_key"], tech["big2_value"], True)]
        sub = f"{obj.common_name.upper()} · l {pos.l_label} · {dist} {L['from_the_sun']}"
    else:
        kicker = L["galactic_position_scale"]
        bigs = [(tech["big1_key"], tech["big1_value"], True, tech["big1_note"]),
                (tech["big2_key"], tech["big2_value"], False, tech["big2_note"])]
        sub = f"{obj.common_name.upper()} · {tech['sub']}"
    if card == "milkyway" and pos.inside_mw:
        # the GC triangle: along the disc, off it, straight line — then the Sun's own distance
        readouts = [(L["gc_along_disc_label"], tech["in_disc_label"], False), (L["height_vs_plane"], z, True),
                    (L["gc_straight_label"], tech["r_gc_label"], False), (L["from_the_sun_label"], dist, False)]
        cols = "1.2fr 1.4fr 1.2fr 1fr"
    elif card == "milkyway":
        readouts = [(L["from_the_gc_label"], tech["r_gc_label"], False), (L["height_vs_plane"], z, True),
                    (L["from_the_sun_label"], dist, False), (L["galactic_l_b"], f"{pos.l_label} · {pos.b_label}", True)]
        cols = "1fr 1.7fr 1fr 1.3fr"
    else:
        readouts = [(L["galactic_longitude"], f"l {pos.l_label}", False), (L["galactic_latitude"], f"b {pos.b_label}", False),
                    (L["from_the_sun_label"], dist, False), (L["height_vs_plane"], z, True)]
        cols = "1fr 1fr 1fr 1.5fr"
    ctx.update(
        kicker=kicker, bigs=[{"k": b[0], "v": b[1], "obj": b[2], "note": b[3] if len(b) > 3 else ""} for b in bigs],
        big_px=min(76, tech["big_px"] + 12), sub=sub, caption=tech["caption"],
        drawing_svg=tech["radar_svg"], readouts=[{"k": k, "v": v, "small": sm} for k, v, sm in readouts],
        readout_cols=cols, readouts_top=GLASS_READOUTS_TOP + ctx["dy"], radar_top=tech["radar_top"],
        footer_text=tech["footer_text"], footer_right=ctx["footer_left"],
    )
    ctx["_notes"] += tech_result.notes
    summary = f"{obj.id} · glass {card} · l {pos.l_label} · b {pos.b_label} · {dist} · accent {ctx['accent']}"
    return ctx, _glass_result(ctx, f"glass_{card}", summary, position=pos)


def build_glass_galaxy_context(session: Session, catalog: Catalog | None = None, lang: str = "en"):
    return build_glass_galactic_context(session, catalog, lang, "galaxy")


def build_glass_galaxy3d_context(session: Session, catalog: Catalog | None = None, lang: str = "en"):
    return build_glass_galactic_context(session, catalog, lang, "galaxy3d")


def build_glass_milkyway_context(session: Session, catalog: Catalog | None = None, lang: str = "en"):
    return build_glass_galactic_context(session, catalog, lang, "milkyway")


def render_html(ctx: dict, template_name: str = "object_card.html.j2") -> str:
    env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)),
                      autoescape=select_autoescape(["html", "j2"]))
    return env.get_template(template_name).render(**ctx)


def html_to_png(html: str, png_path: Path, html_path: Path | None = None, scale: int = 1,
                size: tuple[int, int] = (CARD_WIDTH, CARD_HEIGHT)) -> Path:
    """Render the HTML with headless Chromium at the card's size in CSS px (1080×1440, or 1080×1350 for 4:5).

    `scale` is a device-pixel-ratio multiplier: Chromium re-rasterizes the same layout (text, SVG,
    photo) at scale× the pixel density, so scale=3 yields a 3240×4050 PNG for printing or close
    inspection while scale=1 stays at the native Instagram feed resolution.
    """
    png_path = Path(png_path)
    png_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_html = html_path or png_path.with_suffix(".html")
    tmp_html.write_text(html, encoding="utf-8")

    def shoot(browser) -> None:
        page = browser.new_page(viewport={"width": size[0], "height": size[1]}, device_scale_factor=scale)
        try:
            page.goto(tmp_html.resolve().as_uri(), wait_until="load")
            page.evaluate("document.fonts.ready")
            page.wait_for_timeout(150)
            page.screenshot(path=str(png_path), clip={"x": 0, "y": 0, "width": size[0], "height": size[1]})
        finally:
            page.close()

    if getattr(_shared, "browser", None):
        shoot(_shared.browser)
    else:
        with one_browser():
            shoot(_shared.browser)

    if html_path is None:
        tmp_html.unlink(missing_ok=True)
    return png_path


_shared = threading.local()


@contextmanager
def one_browser():
    """The cards rendered inside share one Chromium (each page in its own context, as a new browser's would be):
    it takes ~0.45 s to start, a third of a card's time. Nested: the outer one's. Not round a Universe card,
    which starts its own (with WebGL), and Playwright can't run two in one thread."""
    if getattr(_shared, "browser", None):
        yield
        return
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        _shared.browser = p.chromium.launch()
        try:
            yield
        finally:
            browser, _shared.browser = _shared.browser, None
            browser.close()


CARDS = {
    "object": (build_context, "object_card.html.j2", ""),
    "light": (build_light_context, "light_card.html.j2", "_light"),
    "ladder": (build_ladder_context, "ladder_card.html.j2", "_ladder"),
    "galaxy": (build_galaxy_context, "galaxy_card.html.j2", "_galaxy"),
    "galaxy3d": (build_galaxy3d_context, "galaxy3d_card.html.j2", "_galaxy3d"),
    "milkyway": (build_milkyway_context, "milkyway_card.html.j2", "_milkyway"),
    # Option 3 · glass
    "glass_cover": (build_glass_cover_context, "glass_cover.html.j2", "_glass_cover"),
    "glass_session": (build_glass_session_context, "glass_session.html.j2", "_glass_session"),
    "glass_frame": (build_glass_frame_context, "glass_frame.html.j2", "_glass_frame"),
    "glass_starless": (build_glass_starless_context, "glass_starless.html.j2", "_glass_starless"),
    "glass_compare": (build_glass_compare_context, "glass_compare.html.j2", "_glass_compare"),
    "glass_stars": (build_glass_stars_context, "glass_stars.html.j2", "_glass_stars"),
    "glass_hr": (build_glass_hr_context, "glass_hr.html.j2", "_glass_hr"),
    "glass_galaxy":(build_glass_galaxy_context, "glass_galactic.html.j2", "_glass_galaxy"),
    "glass_galaxy3d": (build_glass_galaxy3d_context, "glass_galactic.html.j2", "_glass_galaxy3d"),
    "glass_milkyway": (build_glass_milkyway_context, "glass_galactic.html.j2", "_glass_milkyway"),
}

# Option 1 (the technical cards) and Option 3 (frosted glass over the photo).
DESIGNS = {
    "classic": ("object", "light", "ladder", "galaxy", "galaxy3d", "milkyway"),
    "glass": ("glass_cover", "glass_starless", "glass_frame", "glass_stars", "glass_hr", "glass_compare", "glass_session",
              "glass_galaxy", "glass_galaxy3d", "glass_milkyway"),
}


def cards_for(session: Session, selection: str, design: str = "classic") -> list[str]:
    """Expand a CLI/app selection into concrete cards, honouring the session's ladder mode."""
    if design == "glass":
        if selection == "all":
            have = {"glass_frame": session.frame_labels, "glass_starless": session.starless,
                    "glass_compare": session.compare, "glass_stars": session.stardist, "glass_hr": session.stardist}
            return [c for c in DESIGNS["glass"] if have.get(c, True)]
        if selection == "both":
            return ["glass_cover", "glass_session"]
        return [selection]
    if selection == "all":
        cards = ["object", "light", "galaxy", "galaxy3d", "milkyway"]
        if session.ladder == "separate":
            cards.insert(2, "ladder")
        return cards
    if selection == "both":
        return ["object", "light"]
    return [selection]


def default_output_name(session: Session, obj: ObjectInfo, card: str = "object", scale: int = 1,
                        lang: str = "en") -> str:
    slug = obj.id.lower().replace(" ", "")
    res_suffix = "_highres" if scale != 1 else ""
    lang_suffix = "_es" if i18n.norm_lang(lang) == "es" else ""
    return f"{session.date.isoformat()}_{slug}{CARDS[card][2]}{lang_suffix}{res_suffix}.png"


def render_card(session: Session, card: str = "object", out_png: Path | None = None, keep_html: bool = False,
                catalog: Catalog | None = None, scale: int = 1, lang: str = "en") -> RenderResult:
    if card not in CARDS:
        raise KeyError(f"unknown card '{card}'; choose from {', '.join(CARDS)}")
    build, template, _ = CARDS[card]
    ctx, result = build(session, catalog=catalog, lang=lang)
    out_png = Path(out_png) if out_png else OUTPUT_DIR / default_output_name(session, result.obj, card, scale, lang)
    html = render_html(ctx, template)
    html_path = out_png.with_suffix(".html") if keep_html else None
    html_to_png(html, out_png, html_path, scale=scale, size=(ctx["W"], ctx["H"]))
    result.png_path = out_png
    result.html_path = html_path
    return result


def render_session(session: Session, out_png: Path | None = None, keep_html: bool = False,
                   catalog: Catalog | None = None) -> RenderResult:
    """The object data card over the photo (kept for backwards compatibility)."""
    return render_card(session, "object", out_png, keep_html, catalog)

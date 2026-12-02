"""Card sizes and design tokens. Paths and observing sites live in photonlog.core and are
re-exported here for the card modules."""

from __future__ import annotations

from pathlib import Path

from ..core.paths import CONFIG_DIR, DATA_DIR, FONT_DIR, OUTPUT_DIR, ROOT, SAMPLES_DIR, SESSIONS_DIR  # noqa: F401
from ..core.sites import Locations, Site, load_locations  # noqa: F401

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"

# Instagram's portrait shapes: 3:4 (1080 × 1440) since 2025, the default; 4:5 (1080 × 1350) the one before, kept as
# a choice in the Cards panel (Session.aspect).
CARD_SIZES = {"3:4": (1080, 1440), "4:5": (1080, 1350)}
CARD_ASPECT = "3:4"
CARD_WIDTH, CARD_HEIGHT = CARD_SIZES[CARD_ASPECT]
# the height the templates' px were laid out against: a taller card moves what sits low on it down by the
# difference (or half of it, for what sits in the middle)
BASE_HEIGHT = 1350


def card_size(aspect: str | None) -> tuple[int, int]:
    """(width, height) of a card of this shape; an unknown one is the default."""
    return CARD_SIZES.get(aspect or CARD_ASPECT, CARD_SIZES[CARD_ASPECT])


# Device-pixel-ratio multiplier for the "higher resolution" export (print / close inspection).
# Same 1080×1440 layout, re-rasterized at 3×: 3240×4320 px.
HIGH_RES_SCALE = 3

# Direction A · "Spectrograph strip". Two chromatic colours only: the two lines
# the Seestar's dual-band filter lets through.
DESIGN = {
    "bg": "#050608",
    "photo_bg": "#0b0d12",
    "halpha": "#FF3B2F",       # Hα 656 nm
    "oiii": "#35E0C4",         # OIII 501 nm
    "text": "#E8E6E1",
    "text_secondary": "#8a8f99",
    "text_muted": "#6b7078",
    "description": "#b8bcc4",
    "description_bright": "#d6d9de",
    "grid": "#1e222b",
    "horizon": "#4a505c",
    "axis_strip": "#14171d",
    "font_mono": "JetBrains Mono",
    "font_sans": "Inter",
    # wavelength axis on the left edge: 400–700 nm mapped onto the card height
    "spectrum_min_nm": 400,
    "spectrum_max_nm": 700,
    "line_oiii_nm": 500.7,
    "line_halpha_nm": 656.3,
}

# Option 3 · "Glass". Your photo stays underneath every card; the information sits on
# frosted, see-through panels laid over it. White ink only: the one accent colour is
# taken from the photo itself (see glass.photo_accent), so the cards never add colours
# the picture doesn't have.
GLASS_DESIGN = {
    "ink": "#F5F6F8",                        # titles, values
    "ink_2": "rgba(236, 239, 245, 0.74)",    # body text
    "ink_3": "rgba(236, 239, 245, 0.50)",    # labels, captions
    "line": "rgba(255, 255, 255, 0.16)",     # rules, panel border
    "dots": "rgba(255, 255, 255, 0.30)",     # dotted leaders
    "glass_rgb": "14, 16, 24",               # panel tint; its opacity follows the photo (glass.glass_tint)
    "glass_blur": 34,                        # px, backdrop blur of the panels
    "bg_blur": 2,                            # px, slight softening of the photo around the panels
    "bg_dim": 0.82,                          # brightness of the photo around the panels
    "accent_fallback": "#EFC88F",            # warm starlight when the photo has no clear colour
    "font_sans": "Inter",
    "inset": 40,                             # gap between the card edge and the panel
    "pad": 52,                               # padding inside the panel
}

# The frosted panel occupies the lower third of the card (on a 1350 px one; a taller card adds the difference).
PANEL_TOP = 900

# Per-sub ticks (used / graded out / skipped) under the altitude curve of the night charts.
# OFF ON PURPOSE: on the Instagram cards the clean chart reads better, the ticks only add clutter.
# The lookup (cards/subs.py) and the drawing (glass.build_night_svg, trace.build_trace_svg) are kept for
# later; set this to True to bring them back. The Universe view and the targets library are the place for them.
SUB_TICKS_ON_CARDS = False

# Sun – Galactic Center distance (≈ 8.12 kpc); used by the ladder anchor and the radar frame.
GC_DISTANCE_KPC = 8.122
GC_DISTANCE_LY = 26_500

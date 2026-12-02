"""Plain-language wording for the glass cards: names, kinds of object and numbers in words.

Every number still comes from the catalog and the astropy calculations; this module only
decides how to say it ("2.5 million light-years", "A spiral galaxy", "Light-polluted town sky").
"""

from __future__ import annotations

import math
import re
from functools import lru_cache

import yaml

from . import i18n
from ..core.catalog import ObjectInfo
from ..core.paths import DATA_DIR

FACTS_PATH = DATA_DIR / "facts.yaml"


# --- what kind of thing is it ------------------------------------------------

def display_name(obj: ObjectInfo) -> str:
    """The name to headline with: the common name, unless it is only a catalog label."""
    name = obj.common_name.strip()
    if not name or name.replace(" ", "").lower() == obj.id.replace(" ", "").lower() or name.startswith("Messier "):
        return obj.id
    return name


def kind_phrase(type_local: str, lang: str = "en") -> str:
    """'A spiral galaxy' / 'An open cluster' / 'Galaxia espiral' / 'Cúmulo globular' (Spanish has no article)."""
    t = type_local.strip()
    if not t:
        return ""
    first = t.split()[0]
    if i18n.norm_lang(lang) == "es":
        return t[0].upper() + t[1:]
    if first not in ("Seyfert", "Wolf-Rayet"):
        t = t[0].lower() + t[1:]
    art = "An" if t[0].lower() in "aeiou" else "A"
    return f"{art} {t}"


@lru_cache(maxsize=1)
def _facts() -> dict:
    if not FACTS_PATH.exists():
        return {}
    return yaml.safe_load(FACTS_PATH.read_text(encoding="utf-8")) or {}


def fun_fact(obj_id: str, lang: str = "en") -> str:
    """The one interesting sentence about an object from data/facts.yaml, or '' (Spanish falls back to English)."""
    entry = _facts().get(obj_id) or {}
    return str(entry.get(i18n.norm_lang(lang)) or entry.get("en") or "").strip()


# --- numbers in words ------------------------------------------------------------

def _short(x: float) -> str:
    """2.537 → '2.5', 11.8 → '12', 27 → '27' (two significant figures below 10)."""
    if x < 10:
        s = f"{x:.1f}"
        return s[:-2] if s.endswith(".0") else s
    return f"{round(x):,}"


def _round_sig(x: float, n: int = 3) -> float:
    if x <= 0:
        return 0.0
    return round(x, -int(math.floor(math.log10(x))) + (n - 1))


def _count(x: float) -> str:
    """1,344 → '1,344'; 22,237 → '22,200'; 130,733 → '131,000'."""
    if x < 10_000:
        return f"{round(x):,}"
    return f"{int(_round_sig(x, 3)):,}"


def distance_words(ly: float, lang: str = "en") -> str:
    """'2.5 million light-years', '1,344 light-years' / '2.5 millones de años luz'."""
    es = i18n.norm_lang(lang) == "es"
    if ly >= 1e9:
        n = _short(ly / 1e9)
        return f"{n} mil millones de años luz" if es else f"{n} billion light-years"
    if ly >= 1e6:
        n = _short(ly / 1e6)
        if es:
            return f"{n} millón de años luz" if n == "1" else f"{n} millones de años luz"
        return f"{n} million light-years"
    return f"{_count(ly)} años luz" if es else f"{_count(ly)} light-years"


# --- size in the sky and in reality ------------------------------------------------

def parse_size(obj: ObjectInfo) -> tuple[float, float] | None:
    """(major, minor) angular size in arcmin, or None."""
    if not obj.size_arcmin:
        return None
    parts = [p for p in re.split(r"\s*[x×]\s*", str(obj.size_arcmin)) if p]
    try:
        a = float(parts[0])
        b = float(parts[1]) if len(parts) > 1 else a
    except (ValueError, IndexError):
        return None
    return max(a, b), min(a, b)


def real_size_ly(obj: ObjectInfo) -> float | None:
    size = parse_size(obj)
    if size is None or not obj.distance_ly:
        return None
    return float(obj.distance_ly) * math.radians(size[0] / 60)


def real_size_number(ly: float) -> str:
    if ly < 10:
        return f"{ly:.1f}".rstrip("0").rstrip(".") or "0"
    return f"{int(_round_sig(ly, 3)):,}"      # sizes are rough: 6,302 → 6,300


MOON_ARCMIN = 31.0           # apparent diameter of the full Moon
MW_DIAMETER_LY = 100_000


def moons_wide(obj: ObjectInfo) -> tuple[str, str] | None:
    """How wide it looks next to the full Moon: ('5.7', 'many'), ('1', 'one') or, for small
    things, ('1/22', 'part') — the second part picks the label."""
    size = parse_size(obj)
    if size is None:
        return None
    r = size[0] / MOON_ARCMIN
    if r >= 0.95:
        n = _short(r)
        return n, ("one" if n == "1" else "many")
    # the nearest simple fraction: 3/4, 2/3, then 1/2, 1/3 … 1/N (M13 is 2/3, M57 1/22)
    fractions = [(3, 4), (2, 3)] + [(1, n) for n in range(2, max(3, round(1 / r) + 2))]
    a, b = min(fractions, key=lambda f: abs(math.log(f[0] / f[1] / r)))
    return f"{a}/{b}", "part"


def milky_ways(ly: float) -> tuple[str, str]:
    """Real size against the Milky Way's 100,000 ly: ('1.3×', 'times') or ('58%', 'pct')."""
    x = ly / MW_DIAMETER_LY
    if x >= 0.95:
        return f"{_short(x)}×", "times"
    return f"{_round_sig(x * 100, 2):g}%", "pct"


# --- how the photo was made ---------------------------------------------------------

# the count may carry a thousands separator: "1,200 × 10 s", "1.200 x 10s", "1 200 × 10 s"
FRAMES_RE = re.compile(r"(\d{1,3}(?:[,.'  ]\d{3})+|\d+)\s*[×xX*]\s*(\d+(?:[.,]\d+)?(?:\s*/\s*\d+(?:[.,]\d+)?)*)\s*s(?:ec)?\b")


def parse_frames(exposure: str | None) -> tuple[int, str] | None:
    """'150 × 10 s · Hα/OIII' → (150, '10'); '1,200 × 10 s' → (1200, '10'); a stack of 10 s and 20 s
    subs, '667 × 10/20 s' → (667, '10/20')."""
    if not exposure:
        return None
    m = FRAMES_RE.search(exposure)
    if not m:
        return None
    secs = [f"{float(x.replace(',', '.')):g}" for x in m.group(2).split("/")]
    return int(re.sub(r"\D", "", m.group(1))), "/".join(secs)


# --- what kind of star -------------------------------------------------------------

STAR_COLOURS = {  # spectral class -> colour, (English, Spanish: the feminine, for estrella/gigante/enana)
    "O": ("blue", "azul"), "B": ("blue-white", "blanco-azulada"), "A": ("white", "blanca"),
    "F": ("yellow-white", "blanco-amarilla"), "G": ("yellow", "amarilla"), "K": ("orange", "naranja"),
    "M": ("red", "roja"),
}
STAR_SIZES = {"I": ("supergiant", "supergigante"), "II": ("giant", "gigante"), "III": ("giant", "gigante"),
              "IV": ("subgiant", "subgigante"), "V": ("dwarf", "enana")}


def star_kind(sp: str | None, lang: str = "en") -> str:
    """'K0III' -> 'orange giant' / 'gigante naranja'; 'F0Ia' -> 'yellow-white supergiant'; 'B8V' -> 'blue-white
    star' (a hot main-sequence star isn't a dwarf in plain words, only G, K and M ones are); '' -> 'star'."""
    es = i18n.norm_lang(lang) == "es"
    m = re.match(r"^\s*([OBAFGKM])[\d.]*\s*(?:(I{1,3}|IV|V)(?![IV]))?", sp or "")
    if not m:
        return "estrella" if es else "star"
    colour = STAR_COLOURS[m[1]][es]
    size = m[2] or ""
    if size == "V" and m[1] not in "GKM" or size not in STAR_SIZES:
        noun = "estrella" if es else "star"
    else:
        noun = STAR_SIZES[size][es]
    return f"{noun} {colour}" if es else f"{colour} {noun}"


def bortle_words(bortle: int, lang: str = "en") -> str:
    table = i18n.BORTLE_WORDS[i18n.norm_lang(lang)]
    return table.get(int(bortle), table[5])

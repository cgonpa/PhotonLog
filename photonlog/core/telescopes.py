"""Telescope profiles: each scope's optics in one place, for plate solving, sub scales and the cards.

A profile is keyed by the model the subs' TELESCOP keyword names, its serial number stripped ("S50 Pro_8a9c47f8"
-> "S50 Pro"), matched without regard to case, spaces or underscores ("DWARF mini" is "Dwarf_Mini"). The Seestars
and the DWARFLAB Dwarfs are built in; config/telescopes.yaml (made from telescopes.example.yaml on the first
start) adds a scope or changes any field of one (a field left out keeps the built-in value):

    telescopes:
      S50 Pro: {focal_mm: 266}                       # what your solves measure, say
      My Scope: {name: My 80 mm refractor, aperture_mm: 80, focal_mm: 480, pixel_um: 3.76, sensor_px: [4176, 6248]}
      DWARF 3: {wide_focal_mm: 6.7}                  # its wide-angle camera, once a header says it

A wide-angle camera (wide_focal_mm, wide_pixel_um, wide_sensor_px) is optional. A file is from it when its WIDECAM
is 1 (the Seestars), its CAMERA says WIDE (the Dwarfs), or, with neither, its FOCALLEN is under 50 mm; pages name it
"<scope> · wide-angle camera". A file with no TELESCOP is matched on its CREATOR ("ZWO Seestar S50 Pro").

It is a file of its own, beside library.yaml, because it describes the equipment, not a library: it holds no paths,
so it can be shared, and Settings can write it whole (add_profile) without touching a hand-edited library.yaml.

The older `telescope_names` in library.yaml (model -> name) still names a scope whose profile gives no name of its own, and
`default_telescope` (a name or a model) is the profile used when a file says nothing: Moon and Sun photos, subs
without FOCALLEN or XPIXSZ, sessions from before the scan read TELESCOP.
"""

from __future__ import annotations

import math
import re
import sys
from dataclasses import dataclass, replace

import yaml

from . import safewrite
from .paths import CONFIG_DIR

TELESCOPES_PATH = CONFIG_DIR / "telescopes.yaml"

ARCSEC_PER_RAD = 206264.8
WIDE_ANGLE_BELOW_MM = 50        # a FOCALLEN under this is a wide-angle camera, not the telescope (no WIDECAM, CAMERA)


@dataclass(frozen=True)
class Telescope:
    model: str                  # TELESCOP without its serial number: "S50 Pro"
    name: str                   # as cards and pages say it: "Seestar S50 Pro"
    aperture_mm: float
    focal_mm: float             # as the subs' FOCALLEN says it
    pixel_um: float             # the sensor's pixel (XPIXSZ)
    sensor_px: tuple[int, int]  # short side, long side, before drizzle
    maker: str = ""             # a built-in scope's maker; a plate solve tries the default's maker's scopes only
    # the wide-angle camera beside the telescope, where the scope has one and its optics are known (0 if not)
    wide_focal_mm: float = 0
    wide_pixel_um: float = 0
    wide_sensor_px: tuple[int, int] = (0, 0)

    @property
    def short_side(self) -> int:
        return min(self.sensor_px)

    def scale(self, pixel_um: float | None = None) -> float:
        """Arcsec per sensor pixel (or per pixel of the size given, e.g. a drizzled one)."""
        return (pixel_um or self.pixel_um) / (self.focal_mm * 1000) * ARCSEC_PER_RAD

    @property
    def has_wide(self) -> bool:
        return bool(self.wide_focal_mm and self.wide_pixel_um and min(self.wide_sensor_px))

    def fov_deg(self, wide: bool = False) -> tuple[float, float] | None:
        """The field of view, short side by long side in degrees, of the telescope or its wide-angle camera."""
        focal, pixel, px = ((self.wide_focal_mm, self.wide_pixel_um, self.wide_sensor_px) if wide
                            else (self.focal_mm, self.pixel_um, self.sensor_px))
        if not (focal and pixel and min(px)):
            return None
        side = lambda n: math.degrees(2 * math.atan(n * pixel / 1000 / (2 * focal)))   # noqa: E731
        return side(min(px)), side(max(px))


# Seestars from ZWO's specifications; the S50 Pro's (both cameras) and the S30 Pro's as their subs' headers say them too.
# Dwarfs from DWARFLAB's pages (the telescope is its telephoto camera): Dwarf 3 IMX678 and Dwarf mini IMX662 pixels from its file naming
# rules (help.dwarflab.com), apertures and focal lengths from its product and setup pages; Dwarf II's 100 mm and
# 1.45 um as its subs' headers say them. Their TELESCOP keys are best guesses until a real header confirms them
# ("DWARF mini" has been seen; "DWARFII" is what other tools look for).
BUILTIN = {
    "S50 Pro": Telescope("S50 Pro", "Seestar S50 Pro", 50, 260, 2.9, (2160, 3840), "ZWO",
                         6, 1.6, (2160, 3840)),         # wide-angle: FOCALLEN 6, XPIXSZ 1.6 in its subs (WIDECAM 1)
    "S50": Telescope("S50", "Seestar S50", 50, 250, 2.9, (1080, 1920), "ZWO"),
    "S30 Pro": Telescope("S30 Pro", "Seestar S30 Pro", 30, 160, 2.9, (2160, 3840), "ZWO"),
    "S30": Telescope("S30", "Seestar S30", 30, 150, 2.9, (1080, 1920), "ZWO"),
    "DWARF 3": Telescope("DWARF 3", "Dwarf 3", 35, 150, 2.0, (2160, 3840), "DWARFLAB",
                         0, 2.9, (1080, 1920)),         # wide-angle IMX307; its focal length not yet seen in a header
    "DWARF mini": Telescope("DWARF mini", "Dwarf mini", 30, 150, 2.9, (1080, 1920), "DWARFLAB",
                            7, 2.9, (1080, 1920)),      # wide-angle OS02K10, 7 mm as its subs' FOCALLEN says
    "DWARFII": Telescope("DWARFII", "Dwarf II", 24, 100, 1.45, (2160, 3840), "DWARFLAB"),
}
# Other ways a TELESCOP may spell a built-in model, as _key() writes them
_ALIASES = {"dwarf2": "dwarfii", "dwarfiii": "dwarf3"}
FALLBACK = "S50 Pro"            # the scope PhotonLog was made with, when nothing else says
# How faint a night's stack shows, for the stars and asteroids looked up for an image: about G/V 18 for the S50's
# 50 mm, and 5 log10 of the aperture ratio fainter or brighter for another scope (the light gathered goes with the
# lens's area): 16.9 for a 30 mm Seestar S30 or Dwarf mini, 16.4 for the Dwarf II's 24 mm, 19.0 for an 80 mm.
LIMIT_AT_50MM = 18.0

_FIELDS = ("name", "aperture_mm", "focal_mm", "pixel_um", "sensor_px", "wide_focal_mm", "wide_pixel_um", "wide_sensor_px")
_NEEDED = ("aperture_mm", "focal_mm", "pixel_um", "sensor_px")
_SERIAL_RE = re.compile(r"_[0-9a-fA-F]{6,}$")
_CREATOR_RE = re.compile(r"^(?:ZWO\s+)?(?:Seestar\s+)?", re.I)   # "ZWO Seestar S50 Pro" -> "S50 Pro"
_WIDE_SUFFIX = " · wide-angle camera"


def model_of(telescop: str | None) -> str:
    """"S50 Pro_8a9c47f8" -> "S50 Pro"."""
    return _SERIAL_RE.sub("", str(telescop or "").strip())


def header_model(header: dict | None) -> str:
    """The model a file's header names: its TELESCOP without the serial number, else its CREATOR without the
    maker's words ("ZWO Seestar S50 Pro" -> "S50 Pro"); "" when it names neither."""
    h = header or {}
    model = model_of(h.get("TELESCOP"))
    if model:
        return model
    creator = str(h.get("CREATOR") or "").strip()
    return _CREATOR_RE.sub("", creator).strip() if creator else ""


def _key(model: str) -> str:
    """How models are matched: "DWARF 3", "Dwarf3" and "DWARF_3" -> "dwarf3"."""
    k = re.sub(r"[^0-9a-z]", "", str(model).casefold())
    return _ALIASES.get(k, k)


def lookup(model: str | None, every: dict[str, Telescope]) -> Telescope | None:
    """The profile of a model however its TELESCOP spells it."""
    if not model:
        return None
    if (t := every.get(model)) is not None:
        return t
    k = _key(model)
    return next((t for m, t in every.items() if _key(m) == k), None)


def _read_config() -> dict:
    path = CONFIG_DIR / "library.yaml"
    return (yaml.safe_load(safewrite.read_text(path)) or {}) if path.exists() else {}


_mine_cache: tuple[float, dict, str] | None = None
_warned: set[str] = set()


def _warn(message: str) -> None:
    """Say a telescopes.yaml problem once (on the console the page runs from); Settings lists it too."""
    if message not in _warned:
        _warned.add(message)
        print(f"PhotonLog: {message} (left out until it's fixed)", file=sys.stderr)


def _read_mine() -> tuple[dict, str]:
    """telescopes.yaml's profiles by model as written there, and why the file couldn't be read ("" if it could)."""
    global _mine_cache
    try:
        mtime = TELESCOPES_PATH.stat().st_mtime
    except OSError:
        return {}, ""
    if _mine_cache is None or _mine_cache[0] != mtime:
        try:
            data = yaml.safe_load(safewrite.read_text(TELESCOPES_PATH)) or {}
            got = data.get("telescopes") if isinstance(data, dict) else None
            if got is not None and not isinstance(got, dict):
                raise ValueError("telescopes: should list each scope by its model")
            _mine_cache = (mtime, dict(got or {}), "")
        except (yaml.YAMLError, ValueError, OSError) as err:
            _mine_cache = (mtime, {}, f"config/telescopes.yaml can't be read: {str(err).splitlines()[0]}")
    return dict(_mine_cache[1]), _mine_cache[2]


def read_mine() -> dict:
    """telescopes.yaml's profiles, by model as written there ({} without the file, or if it can't be read);
    read again when it changes."""
    return _read_mine()[0]


def _profile(model: str, given, base: Telescope | None, names: dict) -> Telescope:
    """One telescopes.yaml entry over its built-in profile (`base`, if any); ValueError says what is wrong with it."""
    if given is None:
        given = {}
    if not isinstance(given, dict):
        raise ValueError(f"{model} in config/telescopes.yaml should give its fields, such as {{focal_mm: 480}}")
    unknown = set(given) - set(_FIELDS)
    if unknown:
        raise ValueError(f"{model} in config/telescopes.yaml has {', '.join(sorted(map(str, unknown)))}; "
                         f"a profile has {', '.join(_FIELDS)}")
    if base is not None:
        base = replace(base, maker="") if base.maker and set(given) & {"focal_mm", "pixel_um", "sensor_px"} else base
    else:
        missing = [f for f in _NEEDED if given.get(f) is None]
        if missing:
            raise ValueError(f"{model} in config/telescopes.yaml needs {', '.join(missing)}")
        base = Telescope(model, str(names.get(model, model)), 0, 0, 0, (0, 0))
    fields = {k: v for k, v in given.items() if v is not None}
    try:
        for k in ("sensor_px", "wide_sensor_px"):
            if k in fields:
                if not isinstance(fields[k], (list, tuple)) or len(fields[k]) != 2:
                    raise ValueError
                fields[k] = tuple(sorted(int(v) for v in fields[k]))
        for k in ("aperture_mm", "focal_mm", "pixel_um", "wide_focal_mm", "wide_pixel_um"):
            if k in fields:
                fields[k] = float(fields[k])
    except (TypeError, ValueError):
        raise ValueError(f"{model} in config/telescopes.yaml: its sizes must be numbers, and a sensor two of them "
                         "([1080, 1920])") from None
    if "name" in fields:
        fields["name"] = str(fields["name"])
    t = replace(base, **fields)
    if min(t.focal_mm, t.pixel_um) <= 0:
        raise ValueError(f"{model} in config/telescopes.yaml: its focal_mm and pixel_um must be more than 0")
    return t


def _build(cfg: dict | None, mine: dict | None) -> tuple[dict[str, Telescope], dict[str, str]]:
    cfg = _read_config() if cfg is None else cfg
    unread = ""
    if mine is None:
        mine, unread = _read_mine()
    names = cfg.get("telescope_names") or {}
    out = {m: replace(t, name=str(names.get(m, t.name))) for m, t in BUILTIN.items()}
    bad = {"": unread} if unread else {}
    for model, given in mine.items():
        model = next((m for m in out if _key(m) == _key(str(model))), str(model))    # "Dwarf 3:" changes DWARF 3
        try:
            out[model] = _profile(model, given, out.get(model), names)
        except ValueError as err:
            bad[model] = str(err)
    for message in bad.values():
        _warn(message)
    return out, bad


def profiles(cfg: dict | None = None, mine: dict | None = None) -> dict[str, Telescope]:
    """Every profile by model: the built-in ones with telescopes.yaml's (`mine`) and library.yaml's telescope_names
    over them. A telescopes.yaml entry that can't be used (a misspelled field, a missing size) is left out, with a
    warning, so one typo doesn't stop the library; problems() says what is wrong, for Settings."""
    return _build(cfg, mine)[0]


def problems(cfg: dict | None = None, mine: dict | None = None) -> dict[str, str]:
    """The telescopes.yaml entries profiles() leaves out, by model, with what is wrong ("" for the whole file)."""
    return _build(cfg, mine)[1]


def find(name_or_model: str | None, cfg: dict | None = None) -> Telescope | None:
    """The profile a TELESCOP value, a model or a shown name ("Seestar S30 Pro · wide-angle camera") belongs to."""
    if not name_or_model:
        return None
    key = str(name_or_model).removesuffix(_WIDE_SUFFIX).strip()
    every = profiles(cfg)
    if (t := lookup(model_of(key), every)) is not None:
        return t
    low = key.casefold()
    return next((t for t in every.values() if t.name.casefold() == low), None)


def default(cfg: dict | None = None) -> Telescope:
    """The profile for files that don't say: default_telescope's, else the S50 Pro's."""
    cfg = _read_config() if cfg is None else cfg
    return find(cfg.get("default_telescope"), cfg) or profiles(cfg)[FALLBACK]


def limit_mag(t: Telescope | None) -> float:
    """The faintest magnitude a night's stack through `t` shows (LIMIT_AT_50MM scaled by aperture), to 0.1."""
    if t is None or not t.aperture_mm or t.aperture_mm <= 0:
        return LIMIT_AT_50MM
    return round(min(21.0, max(14.0, LIMIT_AT_50MM + 5 * math.log10(t.aperture_mm / 50))), 1)


def is_wide(header: dict | None) -> bool:
    """Whether a file comes from the scope's wide-angle camera: a Seestar says WIDECAM = 1, a Dwarf CAMERA = 'WIDE';
    a file with neither only shows it in its short FOCALLEN."""
    h = header or {}
    widecam = h.get("WIDECAM")
    if widecam is not None and str(widecam).strip() != "":
        try:
            return int(float(widecam)) == 1
        except (TypeError, ValueError):
            pass
    camera = str(h.get("CAMERA") or "").strip().upper()
    if camera:
        return camera == "WIDE"
    focal = h.get("FOCALLEN")
    try:
        return bool(focal) and float(focal) < WIDE_ANGLE_BELOW_MM
    except (TypeError, ValueError):
        return False


def display_name(header: dict | None, cfg: dict | None = None) -> str | None:
    """The telescope as pages and cards name it, from a FITS header (TELESCOP or CREATOR; WIDECAM, CAMERA, FOCALLEN)."""
    cfg = _read_config() if cfg is None else cfg
    model = header_model(header)
    if not model:
        return cfg.get("default_telescope")
    t = lookup(model, profiles(cfg))
    name = t.name if t else str((cfg.get("telescope_names") or {}).get(model, model))
    if is_wide(header):
        name += _WIDE_SUFFIX
    return name


def camera(name: str | None, cfg: dict | None = None) -> Telescope | None:
    """The optics a picture went through, from the name a session gives its telescope: the scope's profile, or for
    "<scope> · wide-angle camera" its wide-angle camera's focal length, pixel and sensor (None where they're unknown)."""
    t = find(name, cfg)
    if t is None or not str(name).endswith(_WIDE_SUFFIX):
        return t
    if not t.has_wide:
        return None
    return replace(t, name=t.name + _WIDE_SUFFIX, focal_mm=t.wide_focal_mm, pixel_um=t.wide_pixel_um,
                   sensor_px=t.wide_sensor_px)


def solve_order(cfg: dict | None = None, tolerance: float = 0.1, first: Telescope | None = None) -> list[Telescope]:
    """The profiles a plate solve tries: `first` (the telescope the target's nights were taken with, as the scan
    read it), then the default, then the rest; one of each focal length and pixel (within `tolerance`, which the
    solver's own search covers: the S50's 250 mm is the S50 Pro's 260). Of the built-in scopes only those of the
    first's and the default's makers are tried (a Seestar library never waits on Dwarf focal lengths); a scope
    telescopes.yaml adds or changes is always tried."""
    main = default(cfg)
    first = first or main
    makers = {first.maker, main.maker} - {""}
    out: list[Telescope] = []
    for t in (first, main, *profiles(cfg).values()):
        if t.maker and makers and t.maker not in makers:
            continue
        if not any(abs(t.focal_mm / o.focal_mm - 1) <= tolerance and abs(t.pixel_um / o.pixel_um - 1) <= tolerance
                   for o in out):
            out.append(t)
    return out

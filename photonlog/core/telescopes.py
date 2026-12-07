"""Telescope profiles: each scope's optics in one place, for plate solving, sub scales and the cards.

A profile is keyed by the model the subs' TELESCOP keyword names, its serial number stripped ("S50 Pro_8a9c47f8"
-> "S50 Pro"). The Seestars are built in; `telescopes:` in config/library.yaml adds a scope or changes any field
of one (a field left out keeps the built-in value):

    telescopes:
      S50 Pro: {focal_mm: 266}                       # what your solves measure, say
      Dwarf 3: {name: DWARFLAB Dwarf 3, aperture_mm: 35, focal_mm: 150, pixel_um: 2.0, sensor_px: [2160, 3840]}

The older `telescope_names` (model -> name) still names a scope whose profile gives no name of its own, and
`default_telescope` (a name or a model) is the profile used when a file says nothing: Moon and Sun photos, subs
without FOCALLEN or XPIXSZ, sessions from before the scan read TELESCOP.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

import yaml

from .paths import CONFIG_DIR

ARCSEC_PER_RAD = 206264.8
WIDE_ANGLE_BELOW_MM = 50        # a FOCALLEN under this is the Seestar's wide-angle camera, not the telescope


@dataclass(frozen=True)
class Telescope:
    model: str                  # TELESCOP without its serial number: "S50 Pro"
    name: str                   # as cards and pages say it: "Seestar S50 Pro"
    aperture_mm: float
    focal_mm: float             # as the subs' FOCALLEN says it
    pixel_um: float             # the sensor's pixel (XPIXSZ)
    sensor_px: tuple[int, int]  # short side, long side, before drizzle

    @property
    def short_side(self) -> int:
        return min(self.sensor_px)

    def scale(self, pixel_um: float | None = None) -> float:
        """Arcsec per sensor pixel (or per pixel of the size given, e.g. a drizzled one)."""
        return (pixel_um or self.pixel_um) / (self.focal_mm * 1000) * ARCSEC_PER_RAD


# From ZWO's specifications; the S50 Pro's and the S30 Pro's as their subs' headers say them too.
BUILTIN = {
    "S50 Pro": Telescope("S50 Pro", "Seestar S50 Pro", 50, 260, 2.9, (2160, 3840)),
    "S50": Telescope("S50", "Seestar S50", 50, 250, 2.9, (1080, 1920)),
    "S30 Pro": Telescope("S30 Pro", "Seestar S30 Pro", 30, 160, 2.9, (2160, 3840)),
    "S30": Telescope("S30", "Seestar S30", 30, 150, 2.9, (1080, 1920)),
}
FALLBACK = "S50 Pro"            # the scope PhotonLog was made with, when nothing else says

_FIELDS = ("name", "aperture_mm", "focal_mm", "pixel_um", "sensor_px")
_SERIAL_RE = re.compile(r"_[0-9a-fA-F]{6,}$")
_WIDE_SUFFIX = " · wide-angle camera"


def model_of(telescop: str | None) -> str:
    """"S50 Pro_8a9c47f8" -> "S50 Pro"."""
    return _SERIAL_RE.sub("", str(telescop or "").strip())


def _read_config() -> dict:
    path = CONFIG_DIR / "library.yaml"
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path.exists() else {}


def profiles(cfg: dict | None = None) -> dict[str, Telescope]:
    """Every profile by model: the built-in ones with library.yaml's telescopes and telescope_names over them."""
    cfg = _read_config() if cfg is None else cfg
    names = cfg.get("telescope_names") or {}
    out = {m: replace(t, name=str(names.get(m, t.name))) for m, t in BUILTIN.items()}
    for model, given in (cfg.get("telescopes") or {}).items():
        model, given = str(model), given or {}
        unknown = set(given) - set(_FIELDS)
        if unknown:
            raise ValueError(f"telescopes: {model} in config/library.yaml has {', '.join(sorted(unknown))}; "
                             f"a profile has {', '.join(_FIELDS)}")
        base = out.get(model)
        if base is None:
            missing = [f for f in _FIELDS if f != "name" and f not in given]
            if missing:
                raise ValueError(f"telescopes: {model} in config/library.yaml needs {', '.join(missing)}")
            base = Telescope(model, str(names.get(model, model)), 0, 0, 0, (0, 0))
        fields = {k: v for k, v in given.items() if v is not None}
        if "sensor_px" in fields:
            fields["sensor_px"] = tuple(int(v) for v in fields["sensor_px"])
        for k in ("aperture_mm", "focal_mm", "pixel_um"):
            if k in fields:
                fields[k] = float(fields[k])
        out[model] = replace(base, **fields)
    return out


def find(name_or_model: str | None, cfg: dict | None = None) -> Telescope | None:
    """The profile a TELESCOP value, a model or a shown name ("Seestar S30 Pro · wide-angle camera") belongs to."""
    if not name_or_model:
        return None
    key = str(name_or_model).removesuffix(_WIDE_SUFFIX).strip()
    every = profiles(cfg)
    if (t := every.get(model_of(key))) is not None:
        return t
    low = key.casefold()
    return next((t for t in every.values() if t.name.casefold() == low), None)


def default(cfg: dict | None = None) -> Telescope:
    """The profile for files that don't say: default_telescope's, else the S50 Pro's."""
    cfg = _read_config() if cfg is None else cfg
    return find(cfg.get("default_telescope"), cfg) or profiles(cfg)[FALLBACK]


def display_name(header: dict | None, cfg: dict | None = None) -> str | None:
    """The telescope as pages and cards name it, from a FITS header (TELESCOP, FOCALLEN)."""
    cfg = _read_config() if cfg is None else cfg
    model = model_of((header or {}).get("TELESCOP"))
    if not model:
        return cfg.get("default_telescope")
    t = profiles(cfg).get(model)
    name = t.name if t else str((cfg.get("telescope_names") or {}).get(model, model))
    focal = (header or {}).get("FOCALLEN")
    if focal and float(focal) < WIDE_ANGLE_BELOW_MM:
        name += _WIDE_SUFFIX
    return name


def solve_order(cfg: dict | None = None, tolerance: float = 0.1) -> list[Telescope]:
    """The profiles a plate solve tries, the default first; one of each focal length and pixel (within `tolerance`,
    which the solver's own search covers: the S50's 250 mm is the S50 Pro's 260)."""
    first = default(cfg)
    out: list[Telescope] = []
    for t in (first, *profiles(cfg).values()):
        if not any(abs(t.focal_mm / o.focal_mm - 1) <= tolerance and abs(t.pixel_um / o.pixel_um - 1) <= tolerance
                   for o in out):
            out.append(t)
    return out

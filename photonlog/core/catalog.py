"""Deep-sky object catalog: local JSON table with an optional Simbad fallback."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, replace
from pathlib import Path

from .paths import DATA_DIR


@dataclass(frozen=True)
class ObjectInfo:
    id: str
    common_name: str
    type: str
    constellation: str
    ra_deg: float
    dec_deg: float
    distance_ly: float | None
    size_arcmin: str | None
    magnitude: float | None
    aliases: tuple[str, ...] = ()
    lang: str = "en"        # display language, set by i18n.localize_object

    # --- display helpers -------------------------------------------------
    @property
    def ra_hms(self) -> str:
        h = self.ra_deg / 15.0
        hh = int(h)
        m = (h - hh) * 60
        mm = int(m)
        ss = (m - mm) * 60
        return f"{hh:02d}h{mm:02d}m{ss:02.0f}s"

    @property
    def dec_dms(self) -> str:
        sign = "+" if self.dec_deg >= 0 else "−"
        d = abs(self.dec_deg)
        dd = int(d)
        m = (d - dd) * 60
        mm = int(m)
        ss = (m - mm) * 60
        return f"{sign}{dd:02d}°{mm:02d}′{ss:02.0f}″"

    @property
    def distance_label(self) -> str:
        return format_distance(self.distance_ly, self.lang)

    @property
    def size_label(self) -> str:
        if not self.size_arcmin:
            return "—"
        parts = re.split(r"\s*[x×]\s*", str(self.size_arcmin))
        return " × ".join(f"{p}′" for p in parts if p)

    @property
    def magnitude_label(self) -> str:
        return "—" if self.magnitude is None else f"{self.magnitude:.1f}"


def _sig(x: float) -> str:
    """Three significant figures, trailing zeros trimmed: 2.54, 11.8, 47."""
    s = f"{x:.2f}" if x < 10 else (f"{x:.1f}" if x < 100 else f"{x:.0f}")
    return s.rstrip("0").rstrip(".") if "." in s else s


def format_distance(ly: float | None, lang: str = "en") -> str:
    """'2.54 Mly' / '22.2 kly' / '1,344 ly'; in Spanish the unit is always 'al' (años luz):
    '2.54 M al', '22,200 al', '1,344 al'."""
    if ly is None:
        return "—"
    if lang == "es":
        if ly >= 1e9:
            return f"{_sig(ly / 1e9)} mil M al"
        if ly >= 1e6:
            return f"{_sig(ly / 1e6)} M al"
        if ly >= 10000:         # whole numbers read better than "mil": 22,200 al, as in the captions
            return f"{round(ly, 2 - int(math.floor(math.log10(ly)))):,.0f} al"
        return f"{ly:,.0f} al"
    if ly >= 1e9:
        return f"{_sig(ly / 1e9)} Gly"
    if ly >= 1e6:
        return f"{_sig(ly / 1e6)} Mly"
    if ly >= 10000:
        return f"{_sig(ly / 1000)} kly"
    return f"{ly:,.0f} ly"


_NOUNS = ("galaxy", "nebula", "cluster", "pleiades", "remnant", "companion", "member", "triplet")


def with_article(name: str) -> str:
    """'the Andromeda Galaxy', 'the Pleiades' — but 'Cetus A', 'Messier 106', "Bode's Galaxy"."""
    lower = name.lower()
    if "'" in name or not any(w in lower for w in _NOUNS):
        return name
    return f"the {name}"


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


class Catalog:
    def __init__(self, path: Path | None = None):
        self.path = path or DATA_DIR / "objects.json"
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        if path is None:            # and what SIMBAD told a scan about targets it didn't have (core/objtypes.py)
            from .objtypes import found_objects
            ids = {_norm(o["id"]) for o in raw["objects"]}
            raw["objects"] = [*raw["objects"], *(o for o in found_objects() if _norm(o["id"]) not in ids)]
        self.objects: list[ObjectInfo] = [
            ObjectInfo(
                id=o["id"],
                common_name=o.get("common_name", o["id"]),
                type=o.get("type", ""),
                constellation=o.get("constellation", ""),
                ra_deg=float(o["ra_deg"]),
                dec_deg=float(o["dec_deg"]),
                distance_ly=o.get("distance_ly"),
                size_arcmin=o.get("size_arcmin"),
                magnitude=o.get("magnitude"),
                aliases=tuple(o.get("aliases", [])),
            )
            for o in raw["objects"]
        ]
        self._index: dict[str, ObjectInfo] = {}
        for o in self.objects:
            for key in (o.id, o.common_name, *o.aliases):
                self._index.setdefault(_norm(key), o)

    def find(self, name: str) -> ObjectInfo | None:
        return self._index.get(_norm(name))

    def ids(self) -> list[str]:
        return [o.id for o in self.objects]

    def labels(self) -> list[str]:
        return [f"{o.id} — {o.common_name}" for o in self.objects]


def resolve(name: str, overrides: dict | None = None, online: bool = False,
            catalog: Catalog | None = None) -> ObjectInfo:
    """Look the object up locally (or on Simbad with online=True) and apply overrides.

    Overrides use ObjectInfo field names: common_name, type, constellation,
    ra_deg, dec_deg, distance_ly, size_arcmin, magnitude.
    """
    catalog = catalog or Catalog()
    obj = catalog.find(name)
    if obj is None and online:
        obj = simbad_lookup(name)
    if obj is None:
        # Allow fully manual objects when the session provides coordinates.
        ov = overrides or {}
        if "ra_deg" in ov and "dec_deg" in ov:
            obj = ObjectInfo(
                id=name, common_name=ov.get("common_name", name), type=ov.get("type", ""),
                constellation=ov.get("constellation", ""), ra_deg=float(ov["ra_deg"]),
                dec_deg=float(ov["dec_deg"]), distance_ly=ov.get("distance_ly"),
                size_arcmin=ov.get("size_arcmin"), magnitude=ov.get("magnitude"),
            )
        else:
            raise KeyError(
                f"'{name}' is not in data/objects.json. Add it there, pass --online for a "
                f"Simbad lookup, or give ra_deg/dec_deg in the session file."
            )
    if overrides:
        valid = {k: v for k, v in overrides.items()
                 if k in ObjectInfo.__dataclass_fields__ and v is not None}
        obj = replace(obj, **valid)
    return obj


def simbad_lookup(name: str) -> ObjectInfo | None:
    """Resolve a name through Simbad. Distances are not provided by Simbad in a
    usable form for nearby nebulae, so distance_ly stays None unless overridden."""
    try:
        from astroquery.simbad import Simbad  # type: ignore
    except ImportError as e:  # pragma: no cover - optional dependency
        raise RuntimeError("astroquery is not installed: python -m pip install astroquery") from e
    s = Simbad()
    s.add_votable_fields("otype", "flux(V)", "dim")
    table = s.query_object(name)
    if table is None or len(table) == 0:
        return None
    row = table[0]
    from astropy.coordinates import SkyCoord
    import astropy.units as u

    ra_key = "ra" if "ra" in table.colnames else "RA"
    dec_key = "dec" if "dec" in table.colnames else "DEC"
    coord = SkyCoord(row[ra_key], row[dec_key], unit=(u.hourangle, u.deg)) \
        if isinstance(row[ra_key], str) else SkyCoord(row[ra_key], row[dec_key], unit="deg")
    mag = None
    for k in ("FLUX_V", "V"):
        if k in table.colnames and row[k] is not None:
            try:
                mag = float(row[k])
            except (TypeError, ValueError):
                pass
    size = None
    if "GALDIM_MAJAXIS" in table.colnames and row["GALDIM_MAJAXIS"]:
        try:
            size = f"{float(row['GALDIM_MAJAXIS']):.1f}×{float(row['GALDIM_MINAXIS']):.1f}"
        except (TypeError, ValueError):
            pass
    otype = str(row["OTYPE"]) if "OTYPE" in table.colnames else ""
    return ObjectInfo(
        id=name.upper(), common_name=name, type=otype, constellation="",
        ra_deg=float(coord.ra.deg), dec_deg=float(coord.dec.deg),
        distance_ly=None, size_arcmin=size, magnitude=mag,
    )

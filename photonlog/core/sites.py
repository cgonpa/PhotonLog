"""Observing sites from config/locations.yaml."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from . import skyglow
from .paths import CONFIG_DIR


@dataclass(frozen=True)
class Site:
    key: str
    name: str
    label: str
    lat: float
    lon: float
    elevation: float
    bortle: int
    note: str = ""
    region: str = ""      # broad, public-safe place (e.g. "Bavaria, Germany"): what the cards show
    region_es: str = ""   # the same in Spanish (e.g. "Baviera, Alemania")
    timezone: str = ""    # the clock its nights are named by (site_zone, else the file's)

    def place(self, lang: str = "en") -> str:
        """Where the cards say the photo was taken: the region, never the site's name or coordinates."""
        return (self.region_es if lang == "es" else "") or self.region or self.name


@dataclass(frozen=True)
class Locations:
    timezone: str
    sites: dict[str, Site]

    def get(self, key: str) -> Site:
        k = key.strip().lower().replace(" ", "_").replace("-", "_")
        if k in self.sites:
            return self.sites[k]
        for s in self.sites.values():
            if s.name.lower() == key.strip().lower():
                return s
        raise KeyError(f"Unknown location '{key}'. Known: {', '.join(self.sites)}")


@lru_cache(maxsize=512)
def zone_at(lat: float, lon: float) -> str:
    """The time zone at a position, from tzfpy's map of the zones (offline); "" without it."""
    try:
        from tzfpy import get_tz
        name = get_tz(lon, lat)
        ZoneInfo(name)
        return name
    except Exception:  # noqa: BLE001 - not installed, no zone there, or one this computer doesn't know
        return ""


@lru_cache(maxsize=512)
def _same_clock(a: str, b: str) -> bool:
    """Whether two zones have told the same time these last years (Detroit and New York)."""
    try:
        za, zb, y = ZoneInfo(a), ZoneInfo(b), date.today().year
    except Exception:  # noqa: BLE001 - not a time zone
        return False
    return all(datetime(yy, m, 15, 12, tzinfo=za).utcoffset() == datetime(yy, m, 15, 12, tzinfo=zb).utcoffset()
               for yy in range(y - 5, y + 1) for m in range(1, 13))


def site_zone(site: dict, default: str) -> str:
    """The time zone of a site of locations.yaml (or of any {"lat", "lon"}) when its clock isn't default's, the file's:
    the `timezone` it is given there, else the one at its position. "" when it is the file's, or can't be told."""
    name = str(site.get("timezone") or "")
    if not name and site.get("lat") is not None and site.get("lon") is not None:
        name = zone_at(float(site["lat"]), float(site["lon"]))
    return "" if not name or name == default or _same_clock(name, default) else name


def load_locations(path: Path | None = None) -> Locations:
    path = path or CONFIG_DIR / "locations.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    tz = raw.get("timezone", "Europe/Berlin")
    sites = {
        key: Site(
            key=key,
            name=s["name"],
            label=s.get("label", s["name"]).upper(),
            lat=float(s["lat"]),
            lon=float(s["lon"]),
            elevation=float(s.get("elevation", 0)),
            bortle=skyglow.bortle_for(s, online=False)[0] or 0,     # typed, else Clear Outside's cached guess
            note=s.get("note", ""),
            region=s.get("region", ""),
            region_es=s.get("region_es", ""),
            timezone=site_zone(s, tz) or tz,
        )
        for key, s in raw["sites"].items()
    }
    return Locations(timezone=tz, sites=sites)

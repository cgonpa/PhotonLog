"""Observing sites from config/locations.yaml."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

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


def load_locations(path: Path | None = None) -> Locations:
    path = path or CONFIG_DIR / "locations.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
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
        )
        for key, s in raw["sites"].items()
    }
    return Locations(timezone=raw.get("timezone", "Europe/Berlin"), sites=sites)

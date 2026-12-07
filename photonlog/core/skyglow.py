"""How dark a site's sky is, looked up when you don't say: the Bortle class Clear Outside estimates for the spot.

A Bortle number typed for a site in config/locations.yaml always wins. A site without one gets Clear Outside's
best guess (https://clearoutside.com, First Light Optics: an estimate from satellite light-pollution data, with its
sky quality in mag/arcsec²), fetched once and kept in cache/skyglow.json. `bortle_lookup: false` in
config/library.yaml turns the lookup off (sites without a number then have none).
"""

from __future__ import annotations

import html
import json
import re
import urllib.request

from .paths import CACHE_DIR

SOURCE = "Clear Outside"
CACHE_PATH = CACHE_DIR / "skyglow.json"
_URL = "https://clearoutside.com/forecast/{lat:.2f}/{lon:.2f}"
_SKY_RE = re.compile(r"Est\. Sky Quality:.*?([\d.]+)\D*?Magnitude.*?Class\s*(\d)\D*?Bortle", re.S)


def _key(lat: float, lon: float) -> str:
    return f"{float(lat):.2f},{float(lon):.2f}"        # Clear Outside's own grid: 0.01°, about a kilometre


def _load() -> dict:
    try:
        return json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def enabled(cfg: dict | None = None) -> bool:
    """bortle_lookup in config/library.yaml (on unless it says false)."""
    if cfg is None:
        import yaml

        path = CACHE_DIR.parent / "config" / "library.yaml"
        try:
            cfg = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path.exists() else {}
        except (OSError, ValueError):
            cfg = {}
    return bool(cfg.get("bortle_lookup", True))


def cached(lat: float, lon: float) -> dict | None:
    """The estimate already looked up for this spot, without going online."""
    return _load().get(_key(lat, lon))


def parse(page: str) -> dict | None:
    """{"bortle": 6, "sqm": 18.98} from a Clear Outside forecast page, or None."""
    m = _SKY_RE.search(re.sub(r"<[^>]+>", " ", html.unescape(page)))
    if not m:
        return None
    bortle = int(m[2])
    return {"bortle": bortle, "sqm": float(m[1])} if 1 <= bortle <= 9 else None


def lookup(lat: float, lon: float, timeout: float = 20) -> dict | None:
    """Clear Outside's estimate for a spot: {"bortle", "sqm", "source", "url"}, from the cache when it has it.
    None when the site can't be reached or its page has no estimate (the site is then left without one)."""
    if (hit := cached(lat, lon)) is not None:
        return hit
    url = _URL.format(lat=float(lat), lon=float(lon))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "photonlog"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            found = parse(r.read().decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001 - offline, or the page changed: no guess, never a failed scan
        return None
    if found is None:
        return None
    found.update(source=SOURCE, url=url)
    data = _load()
    data[_key(lat, lon)] = found
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_text(json.dumps(data, indent=1), encoding="utf-8")
    return found


def bortle_for(site: dict, cfg: dict | None = None, online: bool = True) -> tuple[int | None, str]:
    """A site's Bortle number and where it came from: ("6", "typed") as config/locations.yaml says it, else
    Clear Outside's estimate (looked up when `online`, else only if already cached), else (None, "")."""
    if site.get("bortle") not in (None, ""):
        return int(site["bortle"]), "typed"
    if not enabled(cfg) or site.get("lat") is None or site.get("lon") is None:
        return None, ""
    est = lookup(site["lat"], site["lon"]) if online else cached(site["lat"], site["lon"])
    return (est["bortle"], f"{SOURCE} estimate, SQM {est['sqm']:.2f}") if est else (None, "")

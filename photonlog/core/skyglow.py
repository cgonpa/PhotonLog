"""How dark a site's sky is, looked up when you don't say: the Bortle class Clear Outside estimates for the spot.

A Bortle number typed for a site in config/locations.yaml always wins. A site without one gets Clear Outside's
best guess (https://clearoutside.com, First Light Optics: an estimate from satellite light-pollution data, with its
sky quality in mag/arcsec²), fetched once and kept in cache/skyglow.json.

Looking a spot up sends its position to clearoutside.com, so it happens only when asked: Settings' "Look up online"
button, or `bortle_lookup: true` in config/library.yaml (off by default), which then looks up the sites you have
named, never places the scan found that are no site yet. A lookup that fails is remembered and not tried again for
RETRY_FAILED_DAYS, unless you press the button.
"""

from __future__ import annotations

import html
import json
import re
import threading
import time
import urllib.request

from . import safewrite
from .paths import CACHE_DIR, CONFIG_DIR

SOURCE = "Clear Outside"
CACHE_PATH = CACHE_DIR / "skyglow.json"
_URL = "https://clearoutside.com/forecast/{lat:.2f}/{lon:.2f}"
TIMEOUT = 6                     # seconds; a slow or captive network must not hold up Settings or a scan
RETRY_FAILED_DAYS = 7
_SKY_RE = re.compile(r"Est\. Sky Quality:.*?([\d.]+)\D*?Magnitude.*?Class\s*(\d)\D*?Bortle", re.S)


def _key(lat: float, lon: float) -> str:
    return f"{float(lat):.2f},{float(lon):.2f}"        # Clear Outside's own grid: 0.01°, about a kilometre


def _load() -> dict:
    try:
        return json.loads(safewrite.read_text(CACHE_PATH))
    except (OSError, ValueError):
        return {}


_lock = threading.Lock()        # two look-ups at once (two sites, or a scan and a button) each keep their answer


def _put(key: str, value: dict) -> None:
    """One spot's answer into the cache: read, add, written whole (core/safewrite.py), one at a time."""
    with _lock:
        data = _load()
        data[key] = value
        safewrite.write_text(CACHE_PATH, json.dumps(data, indent=1))


def enabled(cfg: dict | None = None) -> bool:
    """bortle_lookup in config/library.yaml (off unless it says true)."""
    if cfg is None:
        import yaml

        path = CONFIG_DIR / "library.yaml"
        try:
            cfg = (yaml.safe_load(safewrite.read_text(path)) or {}) if path.exists() else {}
        except (OSError, ValueError):
            cfg = {}
    return bool(cfg.get("bortle_lookup", False))


def cached(lat: float, lon: float) -> dict | None:
    """The estimate already looked up for this spot, without going online (None if it never was, or failed)."""
    hit = _load().get(_key(lat, lon))
    return hit if hit and "bortle" in hit else None


def parse(page: str) -> dict | None:
    """{"bortle": 6, "sqm": 18.98} from a Clear Outside forecast page, or None."""
    m = _SKY_RE.search(re.sub(r"<[^>]+>", " ", html.unescape(page)))
    if not m:
        return None
    bortle = int(m[2])
    return {"bortle": bortle, "sqm": float(m[1])} if 1 <= bortle <= 9 else None


def lookup(lat: float, lon: float, timeout: float = TIMEOUT, retry: bool = False) -> dict | None:
    """Clear Outside's estimate for a spot: {"bortle", "sqm", "source", "url"}, from the cache when it has it.
    None when the site can't be reached or its page has no estimate. A failure is kept ({"failed": time}) and
    not tried again for RETRY_FAILED_DAYS, unless `retry` (the user pressed "Look up online")."""
    if (hit := cached(lat, lon)) is not None:
        return hit
    data = _load()
    failed = (data.get(_key(lat, lon)) or {}).get("failed")
    if failed and not retry and time.time() - failed < RETRY_FAILED_DAYS * 86400:
        return None
    url = _URL.format(lat=float(lat), lon=float(lon))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "photonlog"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            found = parse(r.read().decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001 - offline, or the page changed: no guess, never a failed scan
        found = None
    if found is None:
        _put(_key(lat, lon), {"failed": time.time()})
        return None
    found.update(source=SOURCE, url=url)
    _put(_key(lat, lon), found)
    return found


def bortle_for(site: dict, cfg: dict | None = None, online: bool = True) -> tuple[int | None, str]:
    """A site's Bortle number and where it came from: ("6", "typed") as config/locations.yaml says it, else
    Clear Outside's estimate (from the cache; looked up only when `online` and bortle_lookup is on), else (None, "")."""
    if site.get("bortle") not in (None, ""):
        return int(site["bortle"]), "typed"
    if site.get("lat") is None or site.get("lon") is None:
        return None, ""
    est = lookup(site["lat"], site["lon"]) if online and enabled(cfg) else cached(site["lat"], site["lon"])
    return (est["bortle"], f"{SOURCE} estimate, SQM {est['sqm']:.2f}") if est else (None, "")

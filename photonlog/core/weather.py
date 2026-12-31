"""The weather on your nights: clouds, temperature, humidity, dew point and wind, from Open-Meteo, on request only.

Nothing is asked until *Look up weather* is pressed in a target's Sessions. Then, per site, one request asks
Open-Meteo (https://open-meteo.com, free, no account) for the hours of those nights. What is sent is the site's
position rounded to 0.1° (about 10 km, the size of a weather model's grid square anyway) and the dates, nothing
else. A night older than a week comes from its historical archive (ERA5 reanalysis), a recent one from its forecast
service's record of the past days. The hours are kept in cache/weather.json, so a night is asked about once and a
rescan never goes online.

Each session then gets a summary over its window (library/build.py): mean cloud cover, the lowest and highest
temperature, the highest humidity, the dew point at the moment the air came closest to it, and the strongest wind.
Values are metric (°C, km/h); the page shows °F and mph where the browser's language is US English.
"""

from __future__ import annotations

import json
import threading
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

from . import safewrite
from .paths import CACHE_DIR

SOURCE = "Open-Meteo"
CACHE_PATH = CACHE_DIR / "weather.json"
TIMEOUT = 10                    # seconds
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive?"
RECENT_URL = "https://api.open-meteo.com/v1/forecast?"
RECENT_DAYS = 7                 # newer than this: the archive may not have it yet
VARS = ("cloud_cover", "temperature_2m", "relative_humidity_2m", "dew_point_2m", "wind_speed_10m")
DEW_RISK_C = 3.0                # air this close to its dew point: optics fog without a heater
_AGENT = "PhotonLog (https://github.com/cgonpa/PhotonLog)"
_lock = threading.Lock()


def spot(lat: float, lon: float, tz: str = "") -> str:
    """The cache's key for a place. tz: the site's own time zone, if it has one (the hours kept are local ones)."""
    return f"{float(lat):.1f},{float(lon):.1f}" + (f",{tz}" if tz else "")


def load() -> dict:
    """{spot: {"YYYY-MM-DD": {var: [24 hourly values, local time]}}}."""
    try:
        return json.loads(safewrite.read_text(CACHE_PATH))
    except (OSError, ValueError):
        return {}


def _fetch(url: str, lat: float, lon: float, first: date, last: date, tz: str) -> dict[str, dict]:
    q = urllib.parse.urlencode({"latitude": f"{lat:.1f}", "longitude": f"{lon:.1f}", "start_date": first.isoformat(),
                                "end_date": last.isoformat(), "hourly": ",".join(VARS), "timezone": tz})
    req = urllib.request.Request(url + q, headers={"User-Agent": _AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        hourly = json.loads(r.read().decode("utf-8")).get("hourly") or {}
    days: dict[str, dict] = {}
    for i, stamp in enumerate(hourly.get("time") or []):
        day, hour = stamp[:10], int(stamp[11:13])
        d = days.setdefault(day, {v: [None] * 24 for v in VARS})
        for v in VARS:
            d[v][hour] = (hourly.get(v) or [None] * (i + 1))[i]
    # a day with a gap (the archive's last days) is not kept: asked again next time
    return {day: d for day, d in days.items() if all(x is not None for v in VARS for x in d[v])}


def fetch(lat: float, lon: float, days: set[date], tz: str, today: date | None = None, own: str = "") -> tuple[int, int]:
    """Ask for the days not in the cache yet, on the clock of tz (own: the site's own zone, used instead); returns (days now known, days still missing). Raises OSError offline."""
    today = today or date.today()
    tz, key = own or tz, spot(lat, lon, own)
    cached = load().get(key, {})
    want = sorted(d for d in days if d.isoformat() not in cached and d <= today)
    got: dict[str, dict] = {}
    old = [d for d in want if (today - d).days > RECENT_DAYS]
    new = [d for d in want if (today - d).days <= RECENT_DAYS]
    if old:
        got.update(_fetch(ARCHIVE_URL, lat, lon, old[0], old[-1], tz))
    if new:
        got.update(_fetch(RECENT_URL, lat, lon, new[0], new[-1], tz))
    got = {k: v for k, v in got.items() if date.fromisoformat(k) in days}
    if got:
        with _lock:
            data = load()
            data.setdefault(key, {}).update(got)
            safewrite.write_text(CACHE_PATH, json.dumps(data, separators=(",", ":")))
    missing = [d for d in want if d.isoformat() not in got]
    return len(days) - len(missing), len(missing)


def days_for(start: datetime | None, end: datetime | None, night: date) -> set[date]:
    """The calendar days a session's window touches (a night runs past midnight)."""
    s, e = start or end, end or start
    if s is None:
        return {night, night + timedelta(days=1)}
    return {s.date() + timedelta(days=i) for i in range((e.date() - s.date()).days + 1)}


def summary(cache: dict, lat: float, lon: float, start: datetime | None, end: datetime | None, own: str = "") -> dict | None:
    """The session's weather over its window (local, naive times), or None when the cache lacks any of its hours."""
    if start is None and end is None:
        return None
    s, e = start or end, end or start
    hours, t = [], s.replace(minute=0, second=0, microsecond=0)
    if s.minute >= 30 and e > s:
        t += timedelta(hours=1)
    while t <= e or not hours:
        hours.append(t)
        t += timedelta(hours=1)
    days = cache.get(spot(lat, lon, own)) or {}
    rows = []
    for h in hours:
        d = days.get(h.date().isoformat())
        if not d:
            return None
        rows.append({v: d[v][h.hour] for v in VARS})
    closest = min(rows, key=lambda r: r["temperature_2m"] - r["dew_point_2m"])
    spread = closest["temperature_2m"] - closest["dew_point_2m"]
    return {
        "cloud": round(sum(r["cloud_cover"] for r in rows) / len(rows)),
        "temp_min": round(min(r["temperature_2m"] for r in rows), 1),
        "temp_max": round(max(r["temperature_2m"] for r in rows), 1),
        "humidity": round(max(r["relative_humidity_2m"] for r in rows)),
        "dew_point": round(closest["dew_point_2m"], 1),
        "spread": round(spread, 1),
        "dew_risk": spread <= DEW_RISK_C,
        "wind": round(max(r["wind_speed_10m"] for r in rows)),
        "hours": len(rows),
    }

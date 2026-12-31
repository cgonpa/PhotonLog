"""The Moon during each session: how much of it was lit, how far it was from the target and how long it was up.

Worked out offline (astropy's built-in ephemeris), for every session of a scan at once. A session's start and end
are read on the clock of its site (sites.site_zone, else locations.yaml's), as the Sessions table shows them. Without a target position
there is no distance; without a site or GPS position, no time above the horizon.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import numpy as np

from .sites import site_zone

STEPS = 13              # points along each session's window for the time the Moon was up
NO_WINDOW_HOUR = 23     # a night with no times at all: the Moon at 23:00 local


@dataclass
class Ask:
    night: date
    start: datetime | None          # naive local times, as the scan reads them
    end: datetime | None
    ra: float | None                # the target, degrees
    dec: float | None
    lat: float | None               # where the scope was
    lon: float | None
    tz: str = ""                    # the time zone there, when it isn't locations.yaml's


def phase_name(illum: float, waxing: bool) -> str:
    if illum < 0.03:
        return "New Moon"
    if illum > 0.97:
        return "Full Moon"
    if 0.47 <= illum <= 0.53:
        return "First quarter" if waxing else "Last quarter"
    return f"{'Waxing' if waxing else 'Waning'} {'crescent' if illum < 0.5 else 'gibbous'}"


def _zone(name: str, default: ZoneInfo) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - not a time zone
        return default


def _window(a: Ask, tz: ZoneInfo) -> tuple[datetime, datetime]:
    start, end = a.start or a.end, a.end or a.start
    if start is None:
        start = end = datetime.combine(a.night, time(NO_WINDOW_HOUR))
    return start.replace(tzinfo=tz), end.replace(tzinfo=tz)


def for_sessions(asks: list[Ask], tz_name: str) -> list[dict | None]:
    """One dict per ask: illum (0..100 %), phase, waxing, sep (degrees from the target or None), up_minutes and
    window_minutes (None without a position), alt (degrees, mid-session). None where astropy can't work it out."""
    if not asks:
        return []
    try:
        import astropy.units as u
        from astropy.coordinates import GeocentricTrueEcliptic, SkyCoord, get_body, get_sun
        from astropy.time import Time
        from astropy.utils import iers
    except ImportError:
        return [None] * len(asks)
    iers.conf.auto_download = False     # as core/ephem.py: no IERS downloads; the error (<1") doesn't matter here
    iers.conf.auto_max_age = None
    tz = _zone(tz_name, ZoneInfo("UTC"))        # an unknown name: read the times as UTC
    windows = [_window(a, _zone(a.tz, tz) if a.tz else tz) for a in asks]
    utc = ZoneInfo("UTC")
    t_mid = Time([(s + (e - s) / 2).astimezone(utc) for s, e in windows])
    try:
        moon = get_body("moon", t_mid)      # geocentric: the parallax (< 1°) doesn't matter for these numbers
        sun = get_sun(t_mid)
    except Exception:  # noqa: BLE001
        return [None] * len(asks)
    elong = sun.separation(moon).rad
    illum = (1 - np.cos(elong)) / 2
    lon_m = moon.transform_to(GeocentricTrueEcliptic(equinox=t_mid)).lon.deg
    lon_s = sun.transform_to(GeocentricTrueEcliptic(equinox=t_mid)).lon.deg
    waxing = ((lon_m - lon_s) % 360) < 180

    # the target's distance (GCRS RA/Dec read as ICRS: < 1')
    moon_radec = SkyCoord(ra=moon.ra, dec=moon.dec, frame="icrs")
    has_pos = np.array([a.ra is not None and a.dec is not None for a in asks])
    target = SkyCoord(ra=[a.ra if a.ra is not None else 0.0 for a in asks] * u.deg,
                      dec=[a.dec if a.dec is not None else 0.0 for a in asks] * u.deg, frame="icrs")
    sep = target.separation(moon_radec).deg

    # the Moon's altitude at STEPS points of each window, from its mid-session RA/Dec and the local sidereal time
    # (it moves half a degree an hour: plenty for "up or down")
    has_site = np.array([a.lat is not None and a.lon is not None for a in asks])
    alt = None
    if has_site.any():
        f = np.linspace(0.0, 1.0, STEPS)
        t = Time([(s + (e - s) * x).astimezone(utc) for s, e in windows for x in f]).reshape(len(asks), STEPS)
        lat = np.radians([a.lat or 0.0 for a in asks])[:, None]
        lon = np.array([a.lon or 0.0 for a in asks])[:, None]
        lst = (t.sidereal_time("mean", "greenwich").deg + lon) % 360
        ha = np.radians(lst - moon.ra.deg[:, None])
        dec = moon.dec.rad[:, None]
        alt = np.degrees(np.arcsin(np.sin(lat) * np.sin(dec) + np.cos(lat) * np.cos(dec) * np.cos(ha)))
    mid = STEPS // 2

    out: list[dict | None] = []
    for i, a in enumerate(asks):
        row = {"illum": round(float(illum[i]) * 100), "waxing": bool(waxing[i]),
               "phase": phase_name(float(illum[i]), bool(waxing[i])),
               "sep": round(float(sep[i])) if has_pos[i] else None,
               "up_minutes": None, "window_minutes": None, "alt": None}
        if has_site[i] and alt is not None:
            s, e = windows[i]
            minutes = max(0.0, (e - s).total_seconds() / 60)
            row["window_minutes"] = round(minutes)
            row["up_minutes"] = round(minutes * float(np.mean(alt[i] > 0))) if minutes else (None if alt[i, mid] > 0 else 0)
            row["alt"] = round(float(alt[i, mid]))
        out.append(row)
    return out


def _naive(iso: str | None) -> datetime | None:
    return datetime.fromisoformat(iso).replace(tzinfo=None) if iso else None


def ask_for(row: dict, target: dict, sites: dict, tz_name: str = "") -> Ask:
    """The question for one session of cache/data.json (built by library/build.py)."""
    site = sites.get(row.get("site") or "") or {}
    lat, lon = (site.get("lat"), site.get("lon")) if site.get("lat") is not None else tuple(row.get("gps") or (None, None))
    there = {"lat": lat, "lon": lon, "timezone": site.get("timezone")}
    return Ask(night=date.fromisoformat(row["date"]), start=_naive(row.get("start")), end=_naive(row.get("end")),
               ra=target.get("ra"), dec=target.get("dec"),
               lat=float(lat) if lat is not None else None, lon=float(lon) if lon is not None else None,
               tz=site_zone(there, tz_name))


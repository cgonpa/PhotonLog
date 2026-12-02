"""Altitude tracks for the object, Sun and Moon over one night (astropy)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import astropy.units as u
from astropy.coordinates import AltAz, EarthLocation, SkyCoord, get_body, get_sun
from astropy.time import Time
from astropy.utils import iers

from .sites import Site
from .catalog import ObjectInfo

# Work offline: skip IERS-A downloads. The resulting error (<1") is irrelevant here.
iers.conf.auto_download = False
iers.conf.auto_max_age = None

NIGHT_START_HOUR = 17   # local time on the session date
NIGHT_END_HOUR = 9      # local time on the following morning
STEP_MINUTES = 5


@dataclass
class NightTrack:
    tz: ZoneInfo
    start: datetime                    # local, tz-aware
    end: datetime
    times: list[datetime]              # local, tz-aware
    hours: np.ndarray                  # hours since `start`
    obj_alt: np.ndarray                # degrees
    obj_az: np.ndarray
    sun_alt: np.ndarray
    moon_alt: np.ndarray
    moon_illum: float                  # 0..1 at mid-night
    max_alt: float
    max_time: datetime
    session_start: datetime | None = None
    session_end: datetime | None = None
    capture_time: datetime | None = None
    capture_alt: float | None = None
    extra: dict = field(default_factory=dict)

    @property
    def span_hours(self) -> float:
        return (self.end - self.start).total_seconds() / 3600.0

    def frac(self, t: datetime) -> float:
        """Position of a local datetime along the night, 0..1 (clamped)."""
        x = (t - self.start).total_seconds() / 3600.0 / self.span_hours
        return float(min(1.0, max(0.0, x)))

    def alt_at(self, t: datetime) -> float:
        h = (t - self.start).total_seconds() / 3600.0
        return float(np.interp(h, self.hours, self.obj_alt))

    def hour_ticks(self, every: int = 3) -> list[tuple[float, str]]:
        """(fraction along the night, 'HHh') for whole hours divisible by `every`."""
        ticks = []
        t = self.start.replace(minute=0, second=0, microsecond=0)
        if t < self.start:
            t += timedelta(hours=1)
        while t <= self.end:
            if t.hour % every == 0:
                ticks.append((self.frac(t), f"{t.hour:02d}h"))
            t += timedelta(hours=1)
        return ticks


def _local(d: date, hhmm: str | time, tz: ZoneInfo, night_start: datetime) -> datetime:
    """Combine a session date with a local HH:MM; times before the night start
    (e.g. 00:40) are interpreted as the following morning."""
    if isinstance(hhmm, str):
        hh, mm = (int(x) for x in hhmm.split(":")[:2])
        t = time(hh, mm)
    else:
        t = hhmm
    dt = datetime.combine(d, t, tzinfo=tz)
    if dt < night_start:
        dt += timedelta(days=1)
    return dt


def compute_night(obj: ObjectInfo, site: Site, session_date: date, tz_name: str = "Europe/Berlin",
                  session_start: str | None = None, session_end: str | None = None,
                  capture_time: str | None = None) -> NightTrack:
    tz = ZoneInfo(tz_name)
    start = datetime.combine(session_date, time(NIGHT_START_HOUR), tzinfo=tz)
    end = datetime.combine(session_date + timedelta(days=1), time(NIGHT_END_HOUR), tzinfo=tz)

    n = int((end - start).total_seconds() // (STEP_MINUTES * 60)) + 1
    times = [start + timedelta(minutes=STEP_MINUTES * i) for i in range(n)]
    hours = np.array([(t - start).total_seconds() / 3600.0 for t in times])
    t_astropy = Time([t.astimezone(ZoneInfo("UTC")) for t in times])

    location = EarthLocation(lat=site.lat * u.deg, lon=site.lon * u.deg, height=site.elevation * u.m)
    frame = AltAz(obstime=t_astropy, location=location)

    target = SkyCoord(ra=obj.ra_deg * u.deg, dec=obj.dec_deg * u.deg, frame="icrs")
    obj_altaz = target.transform_to(frame)
    sun = get_sun(t_astropy).transform_to(frame)
    moon_icrs = get_body("moon", t_astropy, location)
    moon = moon_icrs.transform_to(frame)

    # Illuminated fraction from Sun–Moon elongation at the middle of the night.
    mid = n // 2
    sun_topo = get_body("sun", t_astropy[mid], location)
    elong = sun_topo.separation(moon_icrs[mid]).rad
    moon_illum = float((1 - np.cos(elong)) / 2)

    obj_alt = np.asarray(obj_altaz.alt.deg, dtype=float)
    i_max = int(np.argmax(obj_alt))

    track = NightTrack(
        tz=tz, start=start, end=end, times=times, hours=hours,
        obj_alt=obj_alt, obj_az=np.asarray(obj_altaz.az.deg, dtype=float),
        sun_alt=np.asarray(sun.alt.deg, dtype=float),
        moon_alt=np.asarray(moon.alt.deg, dtype=float),
        moon_illum=moon_illum, max_alt=float(obj_alt[i_max]), max_time=times[i_max],
    )

    if session_start:
        track.session_start = _local(session_date, session_start, tz, start)
    if session_end:
        track.session_end = _local(session_date, session_end, tz, start)
        if track.session_start and track.session_end < track.session_start:
            track.session_end += timedelta(days=1)
    if capture_time:
        track.capture_time = _local(session_date, capture_time, tz, start)
    elif track.session_start and track.session_end:
        track.capture_time = track.session_start + (track.session_end - track.session_start) / 2
    else:
        track.capture_time = track.max_time
    track.capture_alt = track.alt_at(track.capture_time)
    return track

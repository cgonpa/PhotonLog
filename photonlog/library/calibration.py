"""Calibration frames for a night: the masters a Dwarf keeps, matched to the night, and the ones you shot yourself.

A DWARFLAB Dwarf keeps its calibration in a CALI_FRAME folder beside its runs:

    CALI_FRAME/dark/cam_0/dark_exp_30.000000_gain_80_bin_1_23C_stack_20.fits   a master dark it made: 30 s, gain 80,
                                                                               sensor at 23 °C, 20 darks averaged
    CALI_FRAME/bias/cam_0/bias_gain_2_bin_1.fits                               the factory bias master
    CALI_FRAME/flat/cam_0/flat_gain_2_bin_1_ir_1.fits                          a factory flat (one per filter position)

cam_0 is the telescope camera, cam_1 the wide-angle one. The masters' own headers hold nothing but the image size, so
the names are all there is, and nothing records which master the scope applied to a run: a night is matched by its
exposure, gain and sensor temperature, a best guess the page says it is. Factory files carry a placeholder date
(31 Dec 2037).

The frames you shot yourself (darks, flats, bias, dark-flats: how many) go in config/calibration.yaml by target
name and night, like notes. The page writes it; you can edit it by hand too (then press Rescan).
"""

from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import yaml

from ..core import safewrite
from ..core.paths import CONFIG_DIR
from .scan import norm

CAL_PATH = CONFIG_DIR / "calibration.yaml"
KINDS = ("darks", "flats", "bias", "dark_flats")
MAX_COUNT = 10000
HEADER = """\
# Calibration frames you shot yourself, per target and night (YYYY-MM-DD): how many darks, flats, bias and dark_flats.
# The page writes this file; you can edit it by hand too (then press Rescan). A Dwarf's own masters are found by the scan.
"""
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DARK_RE = re.compile(r"^dark_exp_(?P<exp>\d+(?:\.\d+)?)_gain_(?P<gain>\d+)_bin_(?P<bin>\d+)_(?P<temp>-?\d+)C_stack_(?P<n>\d+)\.fits?$", re.I)
BIAS_RE = re.compile(r"^bias_gain_(?P<gain>\d+)_bin_(?P<bin>\d+)\.fits?$", re.I)
FLAT_RE = re.compile(r"^flat_gain_(?P<gain>\d+)_bin_(?P<bin>\d+)(?:_ir_(?P<ir>\d+))?\.fits?$", re.I)
FACTORY_YEAR = 2037         # a factory master's placeholder date
NEAR_C = 2                  # a dark this many °C from the night's range still counts, when none is inside it

_lock = threading.Lock()


@dataclass
class Master:
    kind: str                   # "dark" | "bias" | "flat"
    cam: int                    # 0 telescope, 1 wide-angle
    file: str
    made: date | None           # None: a factory master
    exp: float | None = None
    gain: int | None = None
    temp: int | None = None
    n: int | None = None        # frames averaged into a dark

    def json(self) -> dict:
        out = {"file": self.file, "made": self.made.isoformat() if self.made else None}
        if self.kind == "dark":
            out.update(exp=self.exp, gain=self.gain, temp=self.temp, n=self.n)
        return out


def load_masters(raw_dir: Path) -> list[Master]:
    """Every master in the Dwarf's CALI_FRAME folder (any case) directly under raw_dir."""
    try:
        cali = next((Path(e.path) for e in os.scandir(raw_dir) if e.is_dir() and e.name.lower() == "cali_frame"), None)
    except OSError:
        return []
    if cali is None:
        return []
    out = []
    for root, _dirs, files in os.walk(cali):
        cam = next((int(p[4:]) for p in reversed(Path(root).parts) if re.fullmatch(r"cam_\d+", p, re.I)), 0)
        for name in files:
            path = Path(root) / name
            try:
                when = datetime.fromtimestamp(path.stat().st_mtime).date()
            except (OSError, ValueError, OverflowError):
                when = None
            made = None if when is None or when.year >= FACTORY_YEAR else when
            if (m := DARK_RE.match(name)):
                out.append(Master("dark", cam, name, made, float(m["exp"]), int(m["gain"]), int(m["temp"]), int(m["n"])))
            elif BIAS_RE.match(name):
                out.append(Master("bias", cam, name, made))
            elif FLAT_RE.match(name):
                out.append(Master("flat", cam, name, made))
    return out


def for_session(row: dict, masters: list[Master]) -> dict:
    """The Dwarf masters that fit one session: per exposure, the darks at its exposure and gain whose temperature is in
    the night's range (else the nearest within NEAR_C), and the camera's bias and flats."""
    if not masters or "dwarf" not in str(row.get("telescope") or "").lower():
        return {}
    cam = 1 if row.get("camera") == "WIDE" else 0
    mine = [m for m in masters if m.cam == cam]
    darks = []
    for e in row.get("exposures") or []:
        if e.get("exp") is None or e.get("gain") is None:
            continue
        same = [m for m in mine if m.kind == "dark" and abs((m.exp or 0) - e["exp"]) < 0.01 and m.gain == e["gain"]]
        lo, hi = e.get("temps") or row.get("sensor_temp") or (None, None)
        if lo is None:
            fit = []
        else:
            fit = [m for m in same if lo <= m.temp <= hi]
            if not fit and same:
                gap = min(max(lo - m.temp, m.temp - hi) for m in same)
                fit = [m for m in same if max(lo - m.temp, m.temp - hi) == gap] if gap <= NEAR_C else []
        by_temp: dict[int, Master] = {}                 # two masters at one temperature: the one of more darks
        for m in fit:
            if m.temp not in by_temp or ((m.n or 0), m.made or date.min) > ((by_temp[m.temp].n or 0), by_temp[m.temp].made or date.min):
                by_temp[m.temp] = m
        darks.append({"exp": e["exp"], "gain": e["gain"], "temps": [lo, hi] if lo is not None else None,
                      "masters": [m.json() for m in sorted(by_temp.values(), key=lambda m: m.temp)]})
    bias = [m.json() for m in mine if m.kind == "bias"]
    flats = [m.json() for m in mine if m.kind == "flat"]
    if not (any(d["masters"] for d in darks) or bias or flats):
        return {}
    return {"darks": darks, "bias": bias, "flats": flats}


def load(path: Path = CAL_PATH) -> dict[str, dict[str, dict[str, int]]]:
    """{target name: {day: {darks, flats, bias, dark_flats}}} with only whole counts above 0."""
    if not path.exists():
        return {}
    try:
        raw = yaml.safe_load(safewrite.read_text(path)) or {}
    except yaml.YAMLError:
        return {}
    out: dict = {}
    for target, nights in (raw.get("nights") or {}).items():
        if isinstance(nights, dict):
            clean = {str(d): c for d, v in nights.items() if (c := _counts(v))}
            if clean:
                out[str(target)] = clean
    return out


def _counts(v) -> dict[str, int]:
    if not isinstance(v, dict):
        return {}
    out = {}
    for k in KINDS:
        try:
            n = int(v.get(k) or 0)
        except (TypeError, ValueError):
            continue
        if 0 < n <= MAX_COUNT:
            out[k] = n
    return out


def _keys(target: dict) -> set[str]:
    return {target["key"], norm(target.get("id") or ""), norm(target.get("name") or "")} - {""}


def for_target(cal: dict, target: dict) -> dict[str, dict[str, int]]:
    out: dict = {}
    for name, nights in cal.items():
        if norm(name) in _keys(target):
            out.update(nights)
    return out


def save(target: dict, day: str, counts: dict, path: Path = CAL_PATH) -> dict[str, int]:
    """Set (or, all empty, remove) one night's own calibration counts; the others stay as they are."""
    if not DAY_RE.match(day):
        raise ValueError("A night is YYYY-MM-DD.")
    entry = _counts(counts)
    with _lock:
        cal = load(path)
        for n in [n for n in cal if norm(n) in _keys(target)]:
            cal[n].pop(day, None)
            if not cal[n]:
                del cal[n]
        if entry:
            cal.setdefault(target["name"], {})[day] = entry
        body = {t: dict(sorted(e.items())) for t, e in sorted(cal.items(), key=lambda kv: kv[0].lower())}
        text = HEADER + ("\n" + yaml.safe_dump({"nights": body}, allow_unicode=True, sort_keys=False,
                                               default_flow_style=False, width=1000) if body else "")
        safewrite.write_text(path, text, newline="\n")
    return entry

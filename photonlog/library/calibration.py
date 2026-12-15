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
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

DARK_RE = re.compile(r"^dark_exp_(?P<exp>\d+(?:\.\d+)?)_gain_(?P<gain>\d+)_bin_(?P<bin>\d+)_(?P<temp>-?\d+)C_stack_(?P<n>\d+)\.fits?$", re.I)
BIAS_RE = re.compile(r"^bias_gain_(?P<gain>\d+)_bin_(?P<bin>\d+)\.fits?$", re.I)
FLAT_RE = re.compile(r"^flat_gain_(?P<gain>\d+)_bin_(?P<bin>\d+)(?:_ir_(?P<ir>\d+))?\.fits?$", re.I)
FACTORY_YEAR = 2037         # a factory master's placeholder date
NEAR_C = 2                  # a dark this many °C from the night's range still counts, when none is inside it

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


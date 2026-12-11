"""How many hours you want on a target: its card and window show how far along you are ("3.2 of 8 h").

config/goals.yaml keeps them by target name (matched like folder names: "NGC 7331", "ngc7331", "NGC_7331"). The
target window's *Set a goal* writes it; you can edit the file by hand too (then press Rescan). Git ignores it.
"""

from __future__ import annotations

import math
import re
import threading
from pathlib import Path

import yaml

from ..core import safewrite
from ..core.paths import CONFIG_DIR
from .scan import norm

GOALS_PATH = CONFIG_DIR / "goals.yaml"
MAX_HOURS = 1000
HEADER = """\
# The hours you want on each target, by target name. The target window's "Set a goal" writes this file;
# you can edit it by hand too (then press Rescan).
"""

_lock = threading.Lock()


def _hours(v) -> float | None:
    try:
        h = round(float(v), 1)
    except (TypeError, ValueError):
        return None
    return h if 0 < h <= MAX_HOURS else None


def load(path: Path = GOALS_PATH) -> dict[str, float]:
    """Target name as written in the file -> hours."""
    if not path.exists():
        return {}
    try:
        raw = yaml.safe_load(safewrite.read_text(path)) or {}
    except yaml.YAMLError:
        return {}
    if not isinstance(raw, dict):
        return {}
    return {str(k): h for k, v in raw.items() if (h := _hours(v)) is not None}


def _keys(target: dict) -> set[str]:
    return {target["key"], norm(target.get("id") or ""), norm(target.get("name") or "")} - {""}


def for_target(goals: dict[str, float], target: dict) -> float | None:
    keys = _keys(target)
    return next((h for name, h in goals.items() if norm(name) in keys), None)


def save(target: dict, hours, path: Path = GOALS_PATH) -> float | None:
    """Set one target's goal (nothing, 0 or a bad number removes it); the others stay as they are."""
    h = _hours(hours)
    with _lock:
        goals = load(path)
        for k in [k for k in goals if norm(k) in _keys(target)]:
            del goals[k]
        if h is not None:
            goals[target["name"]] = h
        body = yaml.safe_dump(dict(sorted(goals.items(), key=lambda kv: kv[0].lower())), allow_unicode=True,
                              sort_keys=False, default_flow_style=False) if goals else ""
        safewrite.write_text(path, HEADER + ("\n" + body if body else ""), newline="\n")
    return h


# ---------- a suggested goal: a rule of thumb, never set for you ----------
# Hours a 50 mm smart scope under a Bortle 4 sky needs for a pleasing picture of a typical object of each kind (the
# numbers astrophotographers trade for small scopes), then: fainter or brighter than typical for its size, a smaller
# or larger lens (in theory time goes with the lens area; in practice people ask less of a small lens, so here
# with its diameter), and a brighter sky (much less so through a dual-band filter, which
# shuts most of it out). A starting point, rounded, and the page says so.
BASE_HOURS = (                      # (words in the catalog's type, hours), first match wins: the gas before any
    ("dark", 12.0), ("molecular cloud", 12.0), ("planetary", 2.0), ("supernova", 5.0),   # cluster in it
    ("reflection", 5.0), ("emission", 3.0), ("h ii", 3.0), ("nebula", 3.0), ("galaxy", 3.0),
    ("globular", 2.0), ("open cluster", 1.0), ("cluster", 1.0), ("association", 1.0),
)
TYPICAL_SB = 22.0                   # mag/arcsec² over the object's ellipse, where the base hours hold
NICE = (1, 1.5, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 40, 50)


def _size_arcmin(label: str | None) -> tuple[float, float] | None:
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", label or "")]
    if not nums:
        return None
    if "″" in (label or "") or '"' in (label or ""):
        nums = [n / 60 for n in nums]
    return nums[0], nums[1] if len(nums) > 1 else nums[0]


def suggest(info: dict, aperture_mm: float | None, bortle: int | None, dual_band: bool) -> dict | None:
    """{hours, why} for a target, or None for what has no rule (stars, the Solar System, wide fields)."""
    detail = (info.get("detail") or "").lower()
    base = next((h for words, h in BASE_HOURS if words in detail), None)
    if base is None:
        return None
    why = [(info.get("category") or detail).lower()]
    hours = base
    size = _size_arcmin(info.get("size"))
    try:
        mag = float(info.get("magnitude"))
    except (TypeError, ValueError):
        mag = None
    if mag is not None and size:
        sb = mag + 2.5 * math.log10(math.pi / 4 * size[0] * size[1] * 3600)
        f = min(3.0, max(0.5, 2 ** ((sb - TYPICAL_SB) / 2)))
        hours *= f
        if f >= 1.4:
            why[0] += ", faint for its size"
        elif f <= 0.7:
            why[0] += ", bright for its size"
    if aperture_mm and aperture_mm > 0:
        hours *= min(4.0, max(0.25, 50 / aperture_mm))
        why.append(f"{aperture_mm:g} mm lens")
    dual_band = dual_band and any(w in detail for w in ("emission", "h ii", "planetary", "supernova", "nebula")) \
        and not any(w in detail for w in ("reflection", "dark", "galaxy"))     # it passes glowing gas only
    if bortle:
        hours *= (1.05 if dual_band else 1.15) ** (int(bortle) - 4)
        why.append(f"Bortle {bortle}" + (" with a dual-band filter" if dual_band else ""))
    hours = min(NICE, key=lambda n: abs(math.log(n) - math.log(max(0.5, hours))))
    text = " · ".join(why)
    return {"hours": hours, "why": text[:1].upper() + text[1:]}

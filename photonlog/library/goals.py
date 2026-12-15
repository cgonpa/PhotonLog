"""How many hours you want on a target: its card and window show how far along you are ("3.2 of 8 h").

config/goals.yaml keeps them by target name (matched like folder names: "NGC 7331", "ngc7331", "NGC_7331"). The
target window's *Set a goal* writes it; you can edit the file by hand too (then press Rescan). Git ignores it.
"""

from __future__ import annotations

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


# ---------- a typical range: a rule of thumb, never set for you (a beta, to be tuned against real nights) ----------
# Hours a 50 mm smart scope under a Bortle 4 sky typically needs for a pleasing picture of each kind of object, as a
# range (a single number would look more precise than it can be). Then: the lens (time goes with 50 mm over its
# diameter) and the sky, by the kind of light. Broadband light (galaxies, reflection and dark nebulae, and glowing
# gas shot without a dual-band filter) loses the most to a brighter sky; glowing gas through a dual-band filter
# little, as the filter shuts most of the sky out; star clusters least.
KINDS = (       # (words in the catalog's type, (low, high) hours, light, said as), first match wins: the gas before
    ("dark", (8, 15), "broadband", "a dark nebula"),                     # any cluster in it
    ("molecular cloud", (8, 15), "broadband", "a dark nebula"),
    ("reflection", (3, 6), "broadband", "a reflection nebula"),
    ("supernova", (3, 6), "gas", "a supernova remnant"),
    ("planetary", (2, 4), "gas", "a planetary nebula"),
    ("emission", (2, 4), "gas", "an emission nebula"), ("h ii", (2, 4), "gas", "an emission nebula"),
    ("nebula", (2, 4), "gas", "an emission nebula"),
    ("galaxy", (2, 4), "broadband", "a galaxy"),
    ("globular", (1, 2), "stars", "a globular cluster"), ("open cluster", (0.5, 1), "stars", "an open cluster"),
    ("cluster", (0.5, 1), "stars", "a star cluster"), ("association", (0.5, 1), "stars", "a star association"),
)
PER_BORTLE_STEP = {"broadband": 1.5, "dual-band": 1.15, "stars": 1.1}      # times the hours per step above 4
BASE_BORTLE = 4
BASE_APERTURE = 50


def _round(h: float) -> float:
    """Half hours below 2 h, whole hours below 20 h, fives above."""
    if h < 2:
        return max(0.5, round(h * 2) / 2)
    return float(round(h)) if h < 20 else float(round(h / 5) * 5)


def light_of(info: dict, dual_band: bool) -> str | None:
    """How a target's light meets the sky: "broadband", "dual-band" (glowing gas through the filter) or "stars"."""
    detail = (info.get("detail") or "").lower()
    kind = next((k for k in KINDS if k[0] in detail), None)
    if kind is None:
        return None
    return "dual-band" if kind[2] == "gas" and dual_band else "broadband" if kind[2] == "gas" else kind[2]


def suggest(info: dict, aperture_mm: float | None, bortle: int | None, dual_band: bool) -> dict | None:
    """{low, high, why} for a target, or None for what has no rule (stars, the Solar System, wide fields).

    dual_band: the target was shot mostly through a dual-band filter (the FILTER its subs carry)."""
    detail = (info.get("detail") or "").lower()
    kind = next((k for k in KINDS if k[0] in detail), None)
    if kind is None:
        return None
    light = light_of(info, dual_band)
    f = 1.0
    lens = aperture_mm if aperture_mm and aperture_mm > 0 else BASE_APERTURE
    f *= min(4.0, max(0.25, BASE_APERTURE / lens))
    sky = int(bortle) if bortle else BASE_BORTLE
    f *= PER_BORTLE_STEP[light] ** (sky - BASE_BORTLE)
    low, high = _round(kind[1][0] * f), _round(kind[1][1] * f)
    if high <= low:
        high = _round(low * 2)
    filt = {"dual-band": ", dual-band filter", "broadband": ", no filter" if kind[2] == "gas" else ""}
    sky_said = f"Bortle {sky}" if bortle else f"Bortle {sky} (assumed: set your sky in Settings)"
    why = f"Typical for {lens:g} mm, {sky_said}{filt.get(light, '')}, on {kind[3]}"
    return {"low": low, "high": high, "why": why,
            "kind": (info.get("category") or detail).strip()}


def sky_bortle(cfg: dict) -> int | None:
    """Your sky as Settings says it (library.yaml's sky_bortle, 1 to 9), else None."""
    try:
        b = int(cfg.get("sky_bortle"))
    except (TypeError, ValueError):
        return None
    return b if 1 <= b <= 9 else None


def suggest_for(target: dict, cfg: dict) -> dict | None:
    """The range for a target from what build put in its goal_basis: the Bortle of your sky in Settings, else that of
    the site it was shot from most."""
    basis = target.get("goal_basis") or {}
    mine = sky_bortle(cfg)
    return suggest(target, basis.get("aperture_mm"), mine or basis.get("site_bortle"), bool(basis.get("dual_band")))

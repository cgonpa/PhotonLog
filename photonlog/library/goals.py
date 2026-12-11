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

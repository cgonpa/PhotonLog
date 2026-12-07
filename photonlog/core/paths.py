"""Where everything lives, relative to the project folder (the one holding `photonlog/`)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "output"
CACHE_DIR = ROOT / "cache"              # scan results and downscaled previews (generated)
FONT_DIR = ROOT / "assets" / "fonts"
SESSIONS_DIR = ROOT / "sessions"
SAMPLES_DIR = ROOT / "samples"


def _first_start() -> None:
    """Your settings (config/library.yaml, locations.yaml …) are yours alone: git ignores them, and the first start
    makes each one from its config/<name>.example.yaml. A file that exists is never touched."""
    import shutil
    for example in CONFIG_DIR.glob("*.example.yaml"):
        mine = example.with_name(example.name.replace(".example.yaml", ".yaml"))
        if not mine.exists():
            shutil.copyfile(example, mine)


_first_start()


def resolve(p: str | Path) -> Path:
    """A path from a config file: absolute as given, relative to the project folder otherwise."""
    path = Path(p).expanduser()
    return path if path.is_absolute() else (ROOT / path).resolve()


# --- a library from another computer ---------------------------------------------------------
# path_map in config/library.yaml: where folders that the stored paths name (in config/crops.yaml, the plate
# solutions in data/solves/, the folders above) are on this computer. Applied whenever a stored path is read,
# so the same library can be opened from Windows and from a Mac or Linux machine. Empty: paths as they are.

_WINDOWS = re.compile(r"^([A-Za-z]:/|//)")      # a drive letter or a network share: Windows doesn't mind case
_map: dict = {"mtime": None, "pairs": []}


def _norm(p: str) -> str:
    s = str(p).replace("\\", "/")
    return s if len(s) < 2 or not s.endswith("/") or re.fullmatch(r"[A-Za-z]:/|/", s) else s.rstrip("/")


def path_map() -> list[tuple[str, str]]:
    """config/library.yaml's path_map as (from, to) pairs, longest from first; read again when the file changes."""
    import yaml

    cfg = CONFIG_DIR / "library.yaml"
    try:
        mtime = cfg.stat().st_mtime_ns
    except OSError:
        return []
    if mtime != _map["mtime"]:
        try:
            rows = (yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}).get("path_map") or []
        except (OSError, yaml.YAMLError):
            rows = []
        pairs = [(_norm(r["from"]), _norm(r["to"])) for r in rows
                 if isinstance(r, dict) and r.get("from") and r.get("to") is not None]
        _map.update(mtime=mtime, pairs=sorted(pairs, key=lambda fr: -len(fr[0])))
    return _map["pairs"]


def remap(p: str | Path, pairs: list[tuple[str, str]] | None = None) -> str:
    """A stored path as it is on this computer: the longest path_map entry it starts with swapped for its
    to. Backslashes count as slashes; a drive letter or share (D:/, //NAS) is matched without regard to case.
    No entry matches (or no path_map): the path as it was given."""
    pairs = path_map() if pairs is None else pairs
    if not pairs:
        return str(p)
    s = _norm(p)
    for old, new in pairs:
        head = s[:len(old)]
        if (head == old or (_WINDOWS.match(old) and head.lower() == old.lower())) and \
                (len(s) == len(old) or s[len(old)] == "/" or old.endswith("/")):
            rest = s[len(old):].lstrip("/")
            return f"{new.rstrip('/')}/{rest}" if rest else new
    return str(p)

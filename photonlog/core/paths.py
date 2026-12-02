"""Where everything lives, relative to the project folder (the one holding `photonlog/`)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "output"
CACHE_DIR = ROOT / "cache"              # scan results and downscaled previews (generated)
FONT_DIR = ROOT / "assets" / "fonts"
SESSIONS_DIR = ROOT / "sessions"
SAMPLES_DIR = ROOT / "samples"


def resolve(p: str | Path) -> Path:
    """A path from a config file: absolute as given, relative to the project folder otherwise."""
    path = Path(p).expanduser()
    return path if path.is_absolute() else (ROOT / path).resolve()

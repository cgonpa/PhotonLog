"""What differs between Windows, macOS and Linux, in one place: deleting with undo, showing a folder, where Siril
keeps its settings. On Windows each one does what PhotonLog always did."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


TRASH = "Recycle Bin" if sys.platform == "win32" else "Trash"   # what move_to_trash's place is called, on the pages


def move_to_trash(path: Path) -> None:
    """To the Recycle Bin on Windows (core/recycle.py), the Trash elsewhere (send2trash): a slip can be undone.
    Raises OSError when the file is still there afterwards (open in a player, say)."""
    if sys.platform == "win32":
        from .recycle import to_recycle_bin
        to_recycle_bin(path)
        return
    try:
        from send2trash import send2trash
    except ImportError as e:
        raise OSError("Deleting needs send2trash: pip install -r requirements.txt") from e
    try:
        send2trash(str(path))
    except OSError as e:
        raise OSError(f"Could not move {path.name} to the Trash ({e}).") from e
    if path.exists():
        raise OSError(f"Could not move {path.name} to the Trash. Is it open in a player?")


def open_folder(folder: Path) -> None:
    """Show a folder in Explorer, the Finder or the Linux desktop's file manager."""
    if hasattr(os, "startfile"):
        os.startfile(folder)  # noqa: S606 - a folder under output/, opened on the user's own machine
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(folder)])
    else:
        subprocess.Popen(["xdg-open", str(folder)])


def siril_settings_dir(configured: str | Path | None = None) -> Path:
    """The folder of the Siril window's own settings (config*.ini): the one configured, else %LOCALAPPDATA%\\siril
    on Windows, ~/Library/Application Support/org.siril.Siril/siril on macOS, ~/.config/siril on Linux."""
    if configured:
        return Path(configured).expanduser()
    if os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "siril"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "org.siril.Siril" / "siril"
    return Path.home() / ".config" / "siril"

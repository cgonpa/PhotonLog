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


NETWORK_FS = {"nfs", "nfs4", "cifs", "smb3", "smbfs", "afpfs", "webdav", "fuse.sshfs", "9p"}


def _mounts() -> list[tuple[str, str]]:
    """(mount point, filesystem type) of every mounted volume, on a Mac or Linux."""
    if sys.platform == "darwin":
        try:
            out = subprocess.run(["mount"], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        rows = []
        for line in out.splitlines():          # "//me@nas/astro on /Volumes/astro (smbfs, nodev, …)"
            if " on " in line and " (" in line:
                rest = line.split(" on ", 1)[1]
                point, kind = rest.rsplit(" (", 1)
                rows.append((point, kind.split(",")[0].strip(")")))
        return rows
    try:
        with open("/proc/mounts", encoding="utf-8") as f:
            return [(parts[1].replace("\\040", " "), parts[2]) for parts in (line.split() for line in f) if len(parts) > 2]
    except OSError:
        return []


def is_network(path: Path) -> bool:
    """Whether path is on a network share (SMB, NFS …): the Recycle Bin and the Trash don't cover those, and a
    file "deleted" there is gone. On Windows a UNC path or a mapped network drive."""
    if sys.platform == "win32":
        p = str(path)
        if p.startswith(("\\\\", "//")):
            return True
        import ctypes
        drive = os.path.splitdrive(os.path.abspath(p))[0] + "\\"
        return ctypes.windll.kernel32.GetDriveTypeW(drive) == 4          # DRIVE_REMOTE
    p = str(Path(path).resolve())
    best = max(((point, kind) for point, kind in _mounts()
                if p == point or p.startswith(point.rstrip("/") + "/")), key=lambda m: len(m[0]), default=None)
    return bool(best and best[1].lower() in NETWORK_FS)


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

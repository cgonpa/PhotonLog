"""Writing the settings files so they are never half-written, and one change at a time.

The settings (config/library.yaml, locations.yaml, telescopes.yaml) are written from more than one place: Settings'
Save, the Phone popover's Share button. Each reads the file, changes its part and writes it back; two at once could
lose one change, and a write cut short (a crash, a full disk) left a file PhotonLog can't start with. Now a write
goes to a temporary file beside it that then replaces it in one step, and the read-change-write holds CONFIG_LOCK.
"""

from __future__ import annotations

import os
import tempfile
import threading
import time
from pathlib import Path

# held while a settings file is read, changed and written back (re-entrant: Save writes three files under it)
CONFIG_LOCK = threading.RLock()


def write_text(path: Path, text: str, newline: str | None = None) -> None:
    """path's new text, all or nothing: written to a temporary file in the same folder, flushed to disk, then put in
    its place (os.replace). On Windows a reader holding the file open for a moment can make the swap fail: it is
    tried again for a second before giving up."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(10):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.1)
    finally:
        Path(tmp).unlink(missing_ok=True)


def read_text(path: Path) -> str:
    """path's text. While write_text swaps a file in, Windows refuses to open it for that moment (PermissionError):
    tried again for a second, so a page asking for the settings at that instant gets the new file, not an error."""
    for attempt in range(10):
        try:
            return Path(path).read_text(encoding="utf-8")
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(0.1)
    raise AssertionError("unreachable")

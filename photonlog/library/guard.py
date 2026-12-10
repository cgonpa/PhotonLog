"""A folder that held your files at the last scan and now holds none: a drive or share that isn't connected.

An unplugged USB drive, a NAS that is asleep or a share that didn't mount looks like a missing or empty folder,
and a scan of it would find no nights and no images: the page would lose them, and the previews made for them
would be deleted as no longer needed. So each scan writes down how many things it found in each folder
(cache/data.json's meta.folders), and the next one stops before changing anything when a folder that held
something now holds nothing. The last scan, its previews and the page stay as they were.

A folder taken out of Settings, or pointed somewhere else, is not checked: only the same folder, found empty.
To scan anyway (you really did empty it): python -m photonlog build --allow-missing.
"""

from __future__ import annotations

import json
from pathlib import Path


class MissingFolders(Exception):
    """Folders that held files at the last scan and are missing or empty now."""

    def __init__(self, gone: list[tuple[str, int]]):
        self.gone = gone
        lines = "\n".join(f"  {p} ({'not there' if not Path(p).exists() else 'empty'}; {n} found last time)"
                          for p, n in gone)
        super().__init__(
            "Not scanned: these folders held your files at the last scan and hold none now. Is a drive or a "
            f"network share not connected?\n{lines}\n"
            "Connect it and scan again; the last scan and its previews are kept until then. If you emptied or "
            "removed a folder on purpose, take it out in Settings, or run python -m photonlog build --allow-missing.")


def under(path: Path, folder: Path) -> bool:
    try:
        path.relative_to(folder)
        return True
    except ValueError:
        return False


def previous(data_path: Path) -> dict[str, int]:
    """What the last scan found in each folder (nothing known for a scan made before this check existed)."""
    try:
        return dict(json.loads(data_path.read_text(encoding="utf-8")).get("meta", {}).get("folders") or {})
    except (OSError, ValueError, AttributeError):
        return {}


def note(data_path: Path, folder: Path, count: int) -> None:
    """Write down what a folder holds now, after PhotonLog itself emptied it (archive moved its nights out), so the
    next scan doesn't take it for a drive that isn't connected."""
    try:
        data = json.loads(data_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    folders = data.setdefault("meta", {}).setdefault("folders", {})
    if str(folder) in folders:
        folders[str(folder)] = count
        tmp = data_path.with_suffix(".part")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(data_path)


def check(found: dict[str, int], before: dict[str, int]) -> None:
    """Raise MissingFolders for each folder scanned both times that went from something to nothing."""
    gone = [(p, before[p]) for p, n in found.items() if not n and before.get(p)]
    if gone:
        raise MissingFolders(gone)

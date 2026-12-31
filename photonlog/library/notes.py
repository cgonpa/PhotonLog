"""Your own notes and ratings: a few words and 1 to 5 stars for a night of a target (a session) and for a picture.

They live in config/notes.yaml, by target name and then by night (YYYY-MM-DD) or by the picture's file name, so
they survive a rescan, a moved library and renamed folders that still name the same target. The page writes them;
you can edit the file by hand too (then press Rescan). Like the rest of config/, git ignores it.
"""

from __future__ import annotations

import re
import threading
from pathlib import Path

import yaml

from ..core import safewrite
from ..core.paths import CONFIG_DIR
from .scan import norm

NOTES_PATH = CONFIG_DIR / "notes.yaml"
MAX_NOTE = 2000         # characters of one note
HEADER = """\
# Your notes and ratings (1-5 stars): per target, for a night (YYYY-MM-DD) and for a picture (its file name).
# The page writes this file when you edit a note; you can edit it by hand too (then press Rescan).
"""
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
KINDS = ("nights", "images")

_lock = threading.Lock()


def load(path: Path = NOTES_PATH) -> dict[str, dict[str, dict[str, dict]]]:
    """{"nights": {target name: {day: {note, rating}}}, "images": {target name: {file: {note, rating}}}}."""
    out: dict = {k: {} for k in KINDS}
    if not path.exists():
        return out
    try:
        raw = yaml.safe_load(safewrite.read_text(path)) or {}
    except yaml.YAMLError:
        return out
    for kind in KINDS:
        for target, entries in (raw.get(kind) or {}).items():
            if isinstance(entries, dict):
                clean = {str(k): e for k, v in entries.items() if (e := _entry(v))}
                if clean:
                    out[kind][str(target)] = clean
    return out


def _entry(v) -> dict | None:
    """One note as the page uses it, or None for an empty or broken one."""
    if isinstance(v, str):
        v = {"note": v}
    if not isinstance(v, dict):
        return None
    note = str(v.get("note") or "").strip()[:MAX_NOTE]
    try:
        rating = int(v.get("rating") or 0)
    except (TypeError, ValueError):
        rating = 0
    rating = rating if 1 <= rating <= 5 else 0
    if not note and not rating:
        return None
    return {"note": note, "rating": rating}


def for_target(notes: dict, kind: str, target: dict) -> dict[str, dict]:
    """A target's notes of one kind, its name matched like folder names ("NGC 7331", "ngc7331", "NGC_7331")."""
    keys = {target["key"], norm(target.get("id") or ""), norm(target.get("name") or "")} - {""}
    out: dict[str, dict] = {}
    for name, entries in notes[kind].items():
        if norm(name) in keys:
            out.update(entries)
    return out


def dump(notes: dict) -> str:
    """notes.yaml's text for notes as load() gives them."""
    body = {k: {t: dict(sorted(e.items())) for t, e in sorted(v.items(), key=lambda kv: kv[0].lower())}
            for k, v in notes.items() if v}
    return HEADER + ("\n" + yaml.safe_dump(body, allow_unicode=True, sort_keys=False, default_flow_style=False,
                                           width=1000) if body else "")


def merge(mine: dict, theirs: dict) -> tuple[dict, int, int]:
    """Two libraries' notes together: theirs added to mine, a target's name matched as folder names are. For the
    same night or picture mine stays, and theirs fills in only what mine lacks (the words or the stars). Returns
    the notes, how many of theirs were taken, and how many differ from mine and weren't."""
    out = {k: {t: {i: dict(e) for i, e in v.items()} for t, v in mine[k].items()} for k in KINDS}
    taken = kept = 0
    for kind in KINDS:
        for target, entries in theirs[kind].items():
            names = [n for n in out[kind] if norm(n) == norm(target)]
            for item, e in entries.items():
                name = next((n for n in names if item in out[kind][n]), None)
                if name is None:
                    out[kind].setdefault(names[0] if names else target, {})[item] = dict(e)
                    taken += 1
                    continue
                own = out[kind][name][item]
                full = {"note": own["note"] or e["note"], "rating": own["rating"] or e["rating"]}
                taken += full != own
                kept += any(e[k] and e[k] != full[k] for k in full)
                out[kind][name][item] = full
    return out, taken, kept


def save(target: dict, kind: str, item: str, note: str, rating: int, path: Path = NOTES_PATH) -> dict | None:
    """Set (or, empty, remove) one note; the others stay as they are. Returns the note as kept."""
    if kind not in KINDS:
        raise ValueError(f"kind is one of {', '.join(KINDS)}")
    if kind == "nights" and not DAY_RE.match(item):
        raise ValueError("A night is YYYY-MM-DD.")
    if kind == "images" and (not item or "/" in item or "\\" in item):
        raise ValueError("A picture is named by its file name.")
    entry = _entry({"note": note, "rating": rating})
    with _lock:
        notes = load(path)
        keys = {target["key"], norm(target.get("id") or ""), norm(target.get("name") or "")} - {""}
        names = [n for n in notes[kind] if norm(n) in keys]
        for n in names:                             # one entry per item, under the target's name
            notes[kind][n].pop(item, None)
            if not notes[kind][n]:
                del notes[kind][n]
        if entry:
            notes[kind].setdefault(target["name"], {})[item] = entry
        safewrite.write_text(path, dump(notes), newline="\n")
    return entry

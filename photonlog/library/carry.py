"""Bring a library made on another computer (or in another PhotonLog folder) into this one: its settings, plate
solutions, card sessions, made cards and videos, and caches, so nothing has to be solved, looked up or picked again.

    python -m photonlog import --from D:/PhotonLog --map "D:/Astro=/Volumes/Astro" --dry-run
    python -m photonlog import --from /Volumes/Old/PhotonLog --map "D:/Astro=/Volumes/Astro"

The paths the library stores (its folders in library.yaml, each plate solution's image, crops.yaml's frames, the
card sessions' photos) stay as they were written; --map adds to path_map in library.yaml, which translates them
whenever they are read (core/paths.remap). library.yaml is merged: this install's, with the other's values.
telescopes.yaml too: this install's, with the other's profiles; and notes.yaml: the other's notes and ratings
added to this install's, which stay where both have one. The untouched originals of pictures turned for good
(data/unrotated/, named after where the picture is) are renamed for where it is here. The settings' examples (*.example.yaml) are the
program's and aren't copied. Every file this replaces is first copied to backups/import-<time>/. Settings
(From another computer) does the same from the page: it looks first, and asks where each folder that isn't
found is on this computer.
Stacking sets are not copied: their hard links don't survive a copy, make them again here.
"""

from __future__ import annotations

import argparse
import filecmp
import hashlib
import json
import os
import re
import shutil
import sys
import threading
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import yaml

from ..core import safewrite
from ..core.paths import _WINDOWS, CONFIG_DIR, ROOT, _norm, remap

BACKUPS_DIR = ROOT / "backups"
# what a library is, beside the program: (folder, what in it) relative to the PhotonLog folder
CARRIED = (
    ("config", "*.yaml"),                # settings, crops, versions, heroes, wishlist, sites, video favourites
    ("data/solves", "**/*"),             # plate solutions and SIMBAD's answers
    ("data", "renames.csv"),             # what `names --undo` puts back
    ("sessions", "**/*"),                # each image's last card render
    ("output", "**/*"),                  # the cards and videos made
    ("cache", "**/*"),                   # the scan, Gaia, surveys, asteroids, light curves … (cache/media: previews)
)
REGENERATED = ("cache/media", "cache/phone")    # previews, made again on the next scan: --no-media leaves them
LIBRARY_KEYS = ("raw_dir", "stacking_dir")
UNROTATED = Path("data/unrotated")              # originals of turned pictures (library/rotate.py): see originals()
MERGED_FILES = ("library.yaml", "telescopes.yaml", "notes.yaml")    # in config/: merged into this install's, not copied over it
PROGRAM_SESSIONS = ("example_m13.yaml", "test_bright_ngc7000.yaml")   # the program's own examples, not the library's


class CarryError(RuntimeError):
    pass


def parse_map(items: list[str]) -> list[dict]:
    """--map "FROM=TO" (the first = splits: Windows paths have none of their own) as path_map entries."""
    out = []
    for it in items:
        old, sep, new = it.partition("=")
        if not sep or not old.strip() or not new.strip():
            raise CarryError(f'--map wants "FROM=TO", e.g. "D:/Astro=/Volumes/Astro" (got {it!r})')
        out.append({"from": old.strip(), "to": new.strip()})
    return out


def _files(src: Path, no_media: bool) -> list[Path]:
    """The library's files under src, as paths relative to it."""
    out = set()
    for folder, pattern in CARRIED:
        base = src / folder
        if not base.is_dir():
            continue
        for p in base.glob(pattern):
            rel = p.relative_to(src)
            if not p.is_file() or p.name in (".DS_Store", ".gitkeep") or "__pycache__" in rel.parts:
                continue
            if folder == "config" and (p.name.endswith(".example.yaml") or p.name in MERGED_FILES):
                continue                # the examples are the program's; library.yaml and the like are merged
            if folder == "sessions" and p.name in PROGRAM_SESSIONS:
                continue
            if no_media and any(rel.as_posix().startswith(r + "/") for r in REGENERATED):
                continue
            out.add(rel)
    return sorted(out)


def _merged_map(old: list | None, new: list[dict]) -> list[dict]:
    """The library's own path_map and --map's entries (--map wins for the same from)."""
    keep = {_norm(e["from"]).lower(): e for e in old or [] if isinstance(e, dict) and e.get("from")}
    keep.update({_norm(e["from"]).lower(): e for e in new})
    return list(keep.values())


def _map_block(entries: list[dict]) -> str:
    q = lambda s: "'" + str(s).replace("'", "''") + "'"       # noqa: E731
    return "path_map:\n" + "".join(f"  - from: {q(e['from'])}\n    to: {q(e['to'])}\n" for e in entries) \
        if entries else "path_map: []\n"


def with_map(text: str, entries: list[dict]) -> str:
    """library.yaml's text with path_map set to entries, the rest of the file (its comments) as it was."""
    from ..web.setup import _set_key
    return _set_key(text, "path_map", _map_block(entries))


MERGED_KEYS = ("telescope_names", "filter_names", "targets")    # lists of names: this install's entries and the other's


def _key_block(key: str, value, old_line: str | None) -> str:
    """One top-level key of library.yaml as text, a scalar keeping the comment its line had here."""
    if isinstance(value, dict):
        return yaml.safe_dump({key: value}, allow_unicode=True, sort_keys=False, default_flow_style=None, width=120)
    if isinstance(value, list) and key == "processed_dirs":
        q = lambda s: "'" + str(s).replace("'", "''") + "'"       # noqa: E731
        return f"{key}:\n" + "".join(f"  - {q(d)}\n" for d in value)
    line = yaml.safe_dump({key: value}, allow_unicode=True, default_flow_style=True, width=1000).strip()[1:-1].strip()
    comment = re.search(r"\s+#.*$", old_line or "")
    return (f"{line:<35} {comment.group(0).strip()}" if comment else line) + "\n"


def _flow(v) -> str:
    return yaml.safe_dump(v, allow_unicode=True, sort_keys=False, default_flow_style=True, width=1000).strip().removesuffix("\n...")


def _merge_names(text: str, key: str, mine: dict, theirs: dict) -> str:
    """A list of names (telescope_names, targets …) with the other library's entries: a changed one in its own line,
    keeping the line's alignment, a new one added at the end of the list."""
    block = re.search(rf"^{re.escape(key)}:.*\n(?:[ \t]+.*\n)*", text, re.M)
    if block is None:
        return text
    lines = block.group(0)
    for k, v in theirs.items():
        if mine.get(k, object()) == v:
            continue
        name = _flow(k)
        old = re.search(rf"^  {re.escape(name)}:([ \t]*)\S.*$", lines, re.M)
        if old:
            lines = lines[:old.start()] + f"  {name}:{old.group(1) or ' '}{_flow(v)}" + lines[old.end():]
        else:
            lines += f"  {name}: {_flow(v)}\n"
    return text[:block.start()] + lines + text[block.end():]


def merged_library(here: str, there: str, maps: list[dict]) -> tuple[str, list[str], list[dict]]:
    """This install's library.yaml (its comments, and the settings a newer PhotonLog added) with the other
    library's values: the keys it sets in place of this one's, its names added to this one's, path_map the
    two together with --map's. Returns the text, the keys taken from the other, and path_map."""
    from ..web.setup import _set_key
    mine, theirs = yaml.safe_load(here) or {}, yaml.safe_load(there) or {}
    entries = _merged_map(mine.get("path_map"), _merged_map(theirs.get("path_map"), maps))
    taken = []
    for key, value in theirs.items():
        if key == "path_map":
            continue
        if key in MERGED_KEYS and isinstance(value, dict) and isinstance(mine.get(key), dict):
            if any(mine[key].get(k, object()) != v for k, v in value.items()):
                here = _merge_names(here, key, mine[key], value)
                taken.append(key)
            continue
        if key == "astrobin_filters" and isinstance(value, dict) and isinstance(mine.get(key), dict):
            value = {**mine[key], **value}
        if mine.get(key, object()) == value:
            continue
        old = re.search(rf"^{re.escape(key)}:.*$", here, re.M)
        here = _set_key(here, key, _key_block(key, value, old and old.group(0)))
        taken.append(key)
    return with_map(here, entries), taken, entries


# --- what still doesn't resolve ------------------------------------------------------------

def stored_paths(root: Path) -> list[tuple[str, str]]:
    """Every path a library at root stores, as (where it is kept, the path as written)."""
    out = []
    lib = root / "config" / "library.yaml"
    cfg = (yaml.safe_load(lib.read_text(encoding="utf-8")) or {}) if lib.exists() else {}
    for k in LIBRARY_KEYS:
        if cfg.get(k):
            out.append((f"library.yaml {k}", str(cfg[k])))
    out += [("library.yaml processed_dirs", str(d)) for d in cfg.get("processed_dirs") or []]
    crops = root / "config" / "crops.yaml"
    for name, e in ((yaml.safe_load(crops.read_text(encoding="utf-8")) or {}) if crops.exists() else {}).items():
        if isinstance(e, dict) and e.get("frame"):
            out.append((f"crops.yaml {name}", str(e["frame"])))
    for p in sorted((root / "data" / "solves").glob("*.json")):
        if p.name.startswith("_"):
            continue
        try:
            image = json.loads(p.read_text(encoding="utf-8")).get("image")
        except (OSError, ValueError):
            continue
        if image:
            out.append((f"data/solves/{p.name}", str(image)))
    for p in sorted((root / UNROTATED).glob("*.json")):
        if (image := _turned(p)):
            out.append((f"{UNROTATED.as_posix()}/{p.name}", image))
    for p in sorted((root / "sessions").glob("*.yaml")):
        if p.name in PROGRAM_SESSIONS:
            continue
        try:
            s = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            continue
        out += [(f"sessions/{p.name} {k}", str(s[k])) for k in ("photo", "starless") if s.get(k)]
    return out


def _here(p: str, pairs: list[tuple[str, str]], where: str = "") -> Path:
    """Where a stored path leads here: a card session's relative photo from sessions/ first, as the cards read it."""
    path = Path(remap(p, pairs)).expanduser()
    if path.is_absolute():
        return path
    if where.startswith("sessions/") and (ROOT / "sessions" / path).exists():
        return (ROOT / "sessions" / path).resolve()
    return (ROOT / path).resolve()


def _case_only(path: Path) -> Path | None:
    """The file or folder whose name differs from path only in case (Windows doesn't mind, macOS and Linux may)."""
    parts = path.parts
    cur = Path(parts[0])
    for part in parts[1:]:
        nxt = cur / part
        if not nxt.exists():
            try:
                nxt = next((c for c in cur.iterdir() if c.name.lower() == part.lower()), None)
            except OSError:
                return None
            if nxt is None:
                return None
        cur = nxt
    return cur if cur != path else None


def unresolved(root: Path, pairs: list[tuple[str, str]]) -> dict:
    """The stored paths of a library at root that don't lead to a file on this computer: by folder (as stored),
    those found only with other upper/lower case, and how many there are in all."""
    paths = stored_paths(root)
    missing: dict[str, list[str]] = defaultdict(list)
    case = []
    for where, p in paths:
        here = _here(p, pairs, where)
        if here.exists():
            continue
        other = _case_only(here)
        if other is not None:
            case.append({"where": where, "stored": str(here), "on_disk": str(other)})
            continue
        missing[_norm(p).rsplit("/", 1)[0] if "/" in _norm(p) else _norm(p)].append(where)
    folders = [{"folder": folder, "count": len(rows), "examples": rows[:3],
                "windows": bool(_WINDOWS.match(remap(folder, pairs))) and sys.platform != "win32",
                "looked_in": str(_here(folder, pairs))} for folder, rows in sorted(missing.items())]
    return {"paths": len(paths), "missing": folders, "case": case,
            "found": len(paths) - sum(len(r) for r in missing.values()) - len(case)}


def check(root: Path, pairs: list[tuple[str, str]], log=print) -> int:
    """Say which stored paths don't lead to a file on this computer, by folder; returns how many."""
    u = unresolved(root, pairs)
    not_found = sum(f["count"] for f in u["missing"])
    log(f"{u['paths']} stored paths: {u['found']} found here"
        + (f", {len(u['case'])} only with other upper/lower case" if u["case"] else "")
        + (f", {not_found} not found" if not_found else ""))
    for f in u["missing"]:
        log(f"\n  not found: {f['count']} under {f['folder']}")
        log("    a Windows drive or share: nothing here has that name until it is mapped" if f["windows"]
            else f"    looked in {f['looked_in']}")
        for where in f["examples"]:
            log(f"    ({where})")
        if f["count"] > 3:
            log(f"    … and {f['count'] - 3} more")
    for c in u["case"][:10]:
        log(f"\n  case differs ({c['where']}):\n    stored  {c['stored']}\n    on disk {c['on_disk']}")
    if u["missing"]:
        log('\n  Add a --map "FROM=TO" for each folder above (FROM as stored, TO where it is here), '
            "or move the files there.")
    return not_found + len(u["case"])


# --- the import ----------------------------------------------------------------------------

def merged_telescopes(here: str, there: str) -> tuple[str, list[str]]:
    """This install's telescopes.yaml (its comments) with the other's profiles: those not here added, those that
    differ taken. Returns the text and the models taken."""
    from ..web.setup import _set_key
    mine = (yaml.safe_load(here) or {}).get("telescopes") or {} if here else {}
    theirs = (yaml.safe_load(there) or {}).get("telescopes") or {}
    taken = [k for k, v in theirs.items() if mine.get(k) != v]
    if not taken:
        return here, []
    block = yaml.safe_dump({"telescopes": {**mine, **theirs}}, allow_unicode=True, sort_keys=False,
                           default_flow_style=None, width=120)
    return _set_key(here, "telescopes", block) if here else block, taken


def _read(path: Path) -> str:
    return safewrite.read_text(path) if path.exists() else ""


def merged_notes(here: Path, there: Path) -> tuple[str, int, int]:
    """This install's notes.yaml with the other's notes added: the text, how many were taken, and how many differ
    from this install's note for the same night or picture, which stays."""
    from . import notes
    for p in (here, there):                 # notes.load reads a broken file as no notes: they'd be lost unsaid
        try:
            if not isinstance(yaml.safe_load(_read(p)) or {}, dict):
                raise CarryError(f"{p} isn't a notes file PhotonLog can read. Fix or move it, then try again.")
        except yaml.YAMLError as e:
            raise CarryError(f"{p} can't be read ({e}). Fix or move it, then try again.") from None
    merged, taken, kept = notes.merge(notes.load(here), notes.load(there))
    return notes.dump(merged), taken, kept


def _turned(meta: Path) -> str | None:
    """The picture an original in data/unrotated/ belongs to, as its .json has it."""
    try:
        image = json.loads(meta.read_text(encoding="utf-8")).get("path")
    except (OSError, ValueError, AttributeError):
        return None
    return str(image) if image else None


def originals(src: Path, pairs: list[tuple[str, str]]) -> list[dict]:
    """The originals of turned pictures to bring: [{file, to, meta, path}], the file and its .json at src, its name
    here and the picture's path here. rotate.py finds an original by its picture's full path, so its name changes
    with the path. One whose folder isn't mapped yet keeps its name (mapping it and importing again puts that
    right); one this install has for the same picture is left alone, since it goes with the picture as it is here."""
    from .rotate import _backup
    out = []
    for meta in sorted((src / UNROTATED).glob("*.json")):
        file, stored = meta.with_suffix(""), _turned(meta)
        if not stored or not file.is_file():
            continue
        path = Path(remap(stored, pairs)).expanduser()
        if path.is_absolute():
            path = path.resolve()
            to = UNROTATED / _backup(path)[0].name
        else:
            path, to = None, UNROTATED / file.name
        if not (ROOT / to.with_name(to.name + ".json")).exists():
            out.append({"file": file, "to": to, "meta": meta, "path": str(path) if path else stored})
    return out


def _copy(src: Path, dst: Path) -> None:
    """Copy src over dst in one step (a file cut short never takes dst's place), keeping its time."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(f".{hashlib.sha1(dst.name.encode()).hexdigest()[:12]}.part")
    try:
        shutil.copy2(src, part)
        os.replace(part, dst)
    finally:
        part.unlink(missing_ok=True)


def _same(a: Path, b: Path) -> bool:
    """b is already a copy of a, byte for byte."""
    try:
        return b.is_file() and a.stat().st_size == b.stat().st_size and filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


def look(src: Path, maps: list[dict], no_media: bool = False) -> dict:
    """What bringing the library at src in would do, changing nothing: the files and how many replace files here,
    the settings it would take, path_map, and the stored paths that still lead nowhere (looked up with the merged
    path_map, at src)."""
    src = Path(src).expanduser().resolve()
    if src == ROOT:
        raise CarryError("That is this PhotonLog folder: pick the other one.")
    lib = src / "config" / "library.yaml"
    if not lib.exists():
        raise CarryError(f"No config/library.yaml in {src}: pick the PhotonLog folder itself (the one with "
                         "config/, data/ and cache/ inside).")
    files = [f for f in _files(src, no_media) if not _same(src / f, ROOT / f)]     # identical ones needn't come
    text, taken, entries = merged_library(_read(CONFIG_DIR / "library.yaml"), _read(lib), maps)
    _, models = merged_telescopes(_read(CONFIG_DIR / "telescopes.yaml"), _read(src / "config" / "telescopes.yaml"))
    _, notes_taken, notes_kept = merged_notes(CONFIG_DIR / "notes.yaml", src / "config" / "notes.yaml")
    pairs = sorted(((_norm(e["from"]), _norm(e["to"])) for e in entries), key=lambda fr: -len(fr[0]))
    by_top: dict[str, int] = defaultdict(int)
    for f in files:
        by_top["/".join(f.parts[:2]) if f.parts[0] in ("data", "cache") else f.parts[0]] += 1
    turned = originals(src, pairs)
    if turned:
        by_top[UNROTATED.as_posix()] = len(turned)
    return {"src": src, "maps": maps, "files": files, "originals": turned,
            "bytes": sum((src / f).stat().st_size for f in files) + sum(o["file"].stat().st_size for o in turned),
            "replaced": [f for f in files if (ROOT / f).exists()], "groups": dict(sorted(by_top.items())),
            "taken": taken, "models": models, "notes": notes_taken, "notes_kept": notes_kept, "path_map": entries,
            "pairs": pairs, "unresolved": unresolved(src, pairs), "shifted": shifted_times(src, pairs)}


def summary(L: dict) -> dict:
    """look()'s answer for the page (no file lists)."""
    return {"src": str(L["src"]), "files": len(L["files"]) + len(L["originals"]), "notes": L["notes"],
            "notes_kept": L["notes_kept"], "bytes": L["bytes"], "replaced": len(L["replaced"]),
            "groups": L["groups"], "taken": L["taken"], "models": L["models"], "path_map": L["path_map"],
            "unresolved": L["unresolved"], "shifted": L["shifted"]}


def bring(L: dict, log=print) -> dict:
    """Copy what look() found, with a backup of every file it replaces, and merge the settings and notes: read
    again now, not as look() found them, with nothing else writing them meanwhile."""
    from . import notes
    src = L["src"]
    backup = BACKUPS_DIR / f"import-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    replaced = 0

    def keep(f: Path) -> None:
        nonlocal replaced
        if (ROOT / f).exists():
            (backup / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / f, backup / f)
            replaced += 1

    def write(name: str, text: str) -> None:
        if (CONFIG_DIR / name).exists() and _read(CONFIG_DIR / name) == text:
            return
        keep(Path("config") / name)
        safewrite.write_text(CONFIG_DIR / name, text, newline="\n")

    with safewrite.CONFIG_LOCK:                  # Settings' Save and the Phone popover wait
        for f in L["files"]:
            if f.parts[0] == "config":
                keep(f)
                _copy(src / f, ROOT / f)
        write("library.yaml", merged_library(_read(CONFIG_DIR / "library.yaml"),
                                             _read(src / "config" / "library.yaml"), L["maps"])[0])
        scopes, models = merged_telescopes(_read(CONFIG_DIR / "telescopes.yaml"),
                                           _read(src / "config" / "telescopes.yaml"))
        if models:
            write("telescopes.yaml", scopes)
    with notes._lock:
        text, taken, _ = merged_notes(notes.NOTES_PATH, src / "config" / "notes.yaml")
        if taken:
            write("notes.yaml", text)
    for i, f in enumerate(L["files"], 1):
        if f.parts[0] != "config":
            keep(f)
            _copy(src / f, ROOT / f)
        if i % 500 == 0:
            log(f"  {i} of {len(L['files'])} files")
    for o in L["originals"]:                     # the picture's original, then the .json that says it is there
        _copy(o["file"], ROOT / o["to"])
        meta = {**json.loads(o["meta"].read_text(encoding="utf-8")), "path": o["path"]}
        safewrite.write_text(ROOT / o["to"].with_name(o["to"].name + ".json"), json.dumps(meta))
    n = len(L["files"]) + len(L["originals"])
    log(f"Copied {n} files" + (f"; the {replaced} files replaced are in "
                               f"{backup.relative_to(ROOT).as_posix()}/" if replaced else ""))
    return {"files": n, "backup": backup.relative_to(ROOT).as_posix() if replaced else None,
            "unresolved": unresolved(ROOT, L["pairs"])}


def run(src: Path, maps: list[dict], dry_run: bool = False, no_media: bool = False, log=print) -> int:
    L = look(src, maps, no_media)
    log(f"{'Would copy' if dry_run else 'Copying'} {len(L['files']) + len(L['originals'])} files ({L['bytes'] / 1e6:.1f} MB) from {L['src']}"
        + (f"; {len(L['replaced'])} replace files here" if L["replaced"] else ""))
    for top, n in L["groups"].items():
        log(f"  {top}: {n}")
    if no_media:
        log("  (previews left out: the next scan makes them)")
    log("library.yaml: this install's, with the other's " + (", ".join(L["taken"]) if L["taken"] else "(nothing differs)"))
    if L["models"]:
        log("telescopes.yaml: this install's, with the other's " + ", ".join(L["models"]))
    if L["notes"] or L["notes_kept"]:
        log(f"notes.yaml: this install's, with {L['notes']} of the other's added"
            + (f"; {L['notes_kept']} differ from this install's, which stay" if L["notes_kept"] else ""))
    log("path_map: " + ("; ".join(f"{e['from']} -> {e['to']}" for e in L["path_map"]) if L["path_map"] else "none"))
    if not dry_run:
        bring(L, log)
    log("")
    missing = check(L["src"] if dry_run else ROOT, L["pairs"], log)
    if L["shifted"]:
        log(f"\n  {L['shifted']} plate-solved images look moved to another time zone (same size, a time whole hours "
            "off): PhotonLog will say they changed since the solve. Solve them again if their crops look off.")
    log("\nStacking sets are not copied (their hard links don't survive a copy): make them again in a target's "
        "Sessions.")
    log("Next: python -m photonlog build (or Rescan on the page)." if not dry_run else
        "\nNothing changed (--dry-run).")
    return missing


def shifted_times(root: Path, pairs: list[tuple[str, str]]) -> int:
    """Plate solutions whose image has the same size but a time that differs by whole hours: a copy to a computer
    in another time zone (the solution keeps local time). PhotonLog would call them changed since the solve."""
    shifted = 0
    for p in (root / "data" / "solves").glob("*.json"):
        if p.name.startswith("_"):
            continue
        try:
            sol = json.loads(p.read_text(encoding="utf-8"))
            img = _here(sol["image"], pairs)
            st = img.stat()
        except (OSError, ValueError, KeyError):
            continue
        then = datetime.fromisoformat(sol["file"]["modified"])
        diff = (datetime.fromtimestamp(st.st_mtime).replace(microsecond=0) - then).total_seconds()
        if st.st_size == sol["file"]["bytes"] and diff and abs(diff) % 3600 < 2:
            shifted += 1
    return shifted


# --- from the page: Settings' "From another computer" ---------------------------------------

_job: dict = {"running": False, "log": []}


def job_status() -> dict:
    return {**_job, "log": _job["log"][-300:]}


def from_page(body: dict, lock: threading.Lock, rescan) -> dict:
    """look: what bringing it in would do (at once). bring: do it in the background, holding lock (no scan
    meanwhile), then rescan; the page asks job_status() how far it got."""
    maps = [{"from": str(m["from"]).strip(), "to": str(m["to"]).strip()} for m in body.get("maps") or []
            if str(m.get("from") or "").strip() and str(m.get("to") or "").strip()]
    if not str(body.get("from") or "").strip():
        raise CarryError("Pick the other PhotonLog folder first.")
    L = look(Path(str(body["from"]).strip()), maps, bool(body.get("no_media")))
    if body.get("action") != "bring":
        return {"ok": True, **summary(L)}
    if _job["running"]:
        raise CarryError("An import is already running.")
    if not lock.acquire(blocking=False):
        raise CarryError("A scan or a plate solve is running; try again when it's done.")
    _job.update(running=True, log=[], result=None, error=None)

    def work() -> None:
        log = _job["log"].append
        try:
            log(f"Bringing in {L['src']}: {len(L['files']) + len(L['originals'])} files ({L['bytes'] / 1e6:.1f} MB)")
            _job["result"] = bring(L, log)
            log("Scanning…")
            rescan(log)
            log("Done.")
        except Exception as e:  # noqa: BLE001 - said on the page
            _job["error"] = str(e)
            log(f"Stopped: {e}")
        finally:
            _job["running"] = False
            lock.release()

    threading.Thread(target=work, daemon=True).start()
    return {"ok": True, "job": job_status()}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m photonlog import", description=__doc__.split("\n\n")[0])
    ap.add_argument("--from", dest="src", required=True, type=Path, help="the other PhotonLog folder")
    ap.add_argument("--map", action="append", default=[], metavar="FROM=TO",
                    help='a folder as the library stores it = where it is here, e.g. "D:/Astro=/Volumes/Astro" '
                         "(again for each folder)")
    ap.add_argument("--dry-run", action="store_true", help="say what would happen; change nothing")
    ap.add_argument("--no-media", action="store_true", help="leave the previews (cache/media) behind")
    args = ap.parse_args(argv)
    try:
        run(args.src, parse_map(args.map), args.dry_run, args.no_media)
    except CarryError as e:
        print(e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

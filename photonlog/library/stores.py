"""Where your files live: the scope (a source), raw_dir (your working copy) and archive_dir (nights kept elsewhere).

    python -m photonlog stores                        each place: connected or not, free space, what's waiting
    python -m photonlog ingest                        copy the nights not copied yet off the scope into raw_dir
    python -m photonlog ingest --since 2026-11-01 --target "M 31" --dry-run
    python -m photonlog archive --before 2026-06-01   move older nights from raw_dir to archive_dir
    python -m photonlog recall --target "M 31"        copy a target's archived nights back into raw_dir
    python -m photonlog stores --empty-trash          delete what archive put aside on a network share

A source is the scope's own folder, read where it is reachable (sources: in config/library.yaml, each with a
list of paths tried in order: over USB first, then its Wi-Fi share, or a card reader). Ingest copies the files
the scan recognises (subs, onboard stacks, photos, videos, with their _thn thumbnails; a Dwarf's run folders
whole) into raw_dir, in the
same folders as on the scope, so a scan reads them as if you had copied them by hand. It never writes to the
scope and never deletes anything, here or there; files on the scope stay until you delete them there.

Each file is copied to a temporary name, read back and compared with what was read from the scope (SHA-256),
and only then given its name: a copy cut short (the Wi-Fi dropped, the cable came out) is never taken for a
whole file, and running ingest again carries on where it stopped. A file already in raw_dir with the same size
is skipped; one with a different size is left alone and listed. Every file copied is logged, with its
checksum, in data/moves.csv.

Archive moves nights you're done with to archive_dir (a bigger, slower drive, or the NAS), in the same folders, and
the scan reads both: the page keeps every night, marked as archived. Each file is copied and checked as ingest does;
a file the archive already has is compared byte for byte. Only then is the original put aside, never deleted: into
raw_dir/.photonlog-trash/, which goes to the Recycle Bin or the Trash in one piece on a disk of this computer; on a
network share (which they don't cover) it stays there until stores --empty-trash. --keep copies and keeps the
originals. A night in a stacking set isn't archived until the set is removed. Recall copies archived nights back
into raw_dir to stack them again; the archive keeps its copy.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import os
import shutil
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from ..core.paths import DATA_DIR
from .scan import DWARF_DIR_RE, scan_raw

MOVES_LOG = DATA_DIR / "moves.csv"
TRASH_DIR = ".photonlog-trash"     # in raw_dir: what archive moved out, until the Recycle Bin, Trash or empty-trash
MOVES_FIELDS = ("time", "action", "file", "from", "to", "bytes", "sha256")
CHUNK = 4 << 20


class StoreError(Exception):
    pass


# --- copying, checked ---------------------------------------------------------------------------

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def copy_checked(src: Path, dst: Path) -> str:
    """Copy src to dst through dst.part: hash what is read, write it to disk (fsync), read the copy back and hash
    it again, and give it its name only when the two agree. Returns the SHA-256. A copy that fails leaves no dst."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    h = hashlib.sha256()
    try:
        with open(src, "rb") as fi, open(part, "wb") as fo:
            while chunk := fi.read(CHUNK):
                h.update(chunk)
                fo.write(chunk)
            fo.flush()
            os.fsync(fo.fileno())
        digest = h.hexdigest()
        if part.stat().st_size != src.stat().st_size or sha256(part) != digest:
            raise StoreError(f"{dst.name}: the copy doesn't match the original (read again: a loose cable or a "
                             "share that dropped?). Nothing was kept; run it again.")
        shutil.copystat(src, part)            # the scope's time on the file, as a copy by hand keeps it
        part.replace(dst)
        return digest
    finally:
        part.unlink(missing_ok=True)


def log_moves(rows: list[dict]) -> None:
    """Append to data/moves.csv: when, ingest / archive / recall, the file (relative to its store), from, to, size,
    checksum."""
    if not rows:
        return
    MOVES_LOG.parent.mkdir(parents=True, exist_ok=True)
    new = not MOVES_LOG.exists()
    with open(MOVES_LOG, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=MOVES_FIELDS)
        if new:
            w.writeheader()
        w.writerows(rows)


# --- what a folder of the scope's holds -----------------------------------------------------------

@dataclass
class Unit:
    """Files that go together: one sub, stack, photo or video (its .fit and .jpg), or a Dwarf's run folder."""
    target: str                 # the target's folder name, as the scan names it
    night: date
    files: list[Path] = field(default_factory=list)       # relative to the folder they are in


def units(root: Path, cutoff_hour: int) -> list[Unit]:
    """What the scan recognises in root, as units to copy. A Dwarf's run folder is one unit, with everything in it
    (shotsInfo.json says how many frames its stack holds; its Thumbnail folder goes along)."""
    out: list[Unit] = []
    dwarf_runs: dict[str, Unit] = {}
    for t in scan_raw(root).values():
        for item in t.items.values():
            night = (item.ts - timedelta(hours=cutoff_hour)).date()
            paths = [p.relative_to(root) for p in item.files.values()]
            run = paths[0].parts[0] if paths else ""
            if DWARF_DIR_RE.match(run):
                u = dwarf_runs.get(run)
                if u is None:
                    u = dwarf_runs[run] = Unit(t.folder, night)
                    u.files = sorted(p.relative_to(root) for p in (root / run).rglob("*")
                                     if p.is_file() and not p.name.startswith("."))
                u.night = min(u.night, night)
                continue
            thumbs = {p.with_name(p.stem + "_thn.jpg") for p in paths}     # the scope app's small copies go along
            out.append(Unit(t.folder, night, sorted(paths + [p for p in thumbs if (root / p).is_file()])))
    return out + list(dwarf_runs.values())


# --- sources --------------------------------------------------------------------------------------

@dataclass
class Source:
    name: str
    paths: list[str]
    found: Path | None = None   # the first path that is there and holds the scope's folders


def _resolve(p: str) -> Path:
    from .build import _resolve as resolve
    return resolve(p)


def sources(cfg: dict) -> list[Source]:
    """The sources in library.yaml, each with the first of its paths that is connected and looks like the scope's
    folder (target folders the scan recognises). A path that is there but holds none is passed over."""
    out = []
    for i, s in enumerate(cfg.get("sources") or []):
        if isinstance(s, str):
            s = {"paths": [s]}
        paths = [str(p) for p in (s.get("paths") or ([s["path"]] if s.get("path") else []))]
        src = Source(str(s.get("name") or f"source {i + 1}"), paths)
        for p in paths:
            path = _resolve(p)
            try:
                if path.is_dir() and scan_raw(path):
                    src.found = path
                    break
            except OSError:          # a share that went away mid-look
                continue
        out.append(src)
    return out


def free_space(path: Path) -> int | None:
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return None


def size_text(n: float) -> str:
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1000
    return ""


# --- ingest ---------------------------------------------------------------------------------------

@dataclass
class Plan:
    copy: list[tuple[Path, Path, str]] = field(default_factory=list)     # (from, to, relative name)
    have: int = 0                                                       # already in raw_dir
    differ: list[str] = field(default_factory=list)                     # in raw_dir with another size: left alone
    nights: dict[tuple[str, date], int] = field(default_factory=dict)   # (target, night) -> files to copy

    @property
    def bytes(self) -> int:
        return sum(a.stat().st_size for a, _, _ in self.copy)


def recorded_sums(action: str = "ingest") -> dict[str, str]:
    """The checksum each file had when ingest copied it off the scope (or archive moved it), as data/moves.csv
    last says, by its relative name."""
    try:
        with open(MOVES_LOG, newline="", encoding="utf-8") as f:
            return {r["file"]: r["sha256"] for r in csv.DictReader(f) if r.get("action") == action and r.get("sha256")}
    except OSError:
        return {}


def plan_ingest(src: Path, dest: Path, cutoff_hour: int, since: date | None = None, target: str | None = None,
                elsewhere: list[Path] = (), only: list[Path] | None = None) -> Plan:
    """What ingest would copy from src into dest. A file counts as had when dest, or one of the elsewhere folders
    (where nights are archived), holds it with the same size. only: just those files (relative to src)."""
    from .scan import norm

    plan, wanted = Plan(), set(only) if only is not None else None
    for u in units(src, cutoff_hour):
        if since and u.night < since or target and norm(u.target) != norm(target):
            continue
        for rel in u.files:
            if wanted is not None and rel not in wanted:
                continue
            a = src / rel
            size = a.stat().st_size
            had = [d / rel for d in (dest, *elsewhere) if (d / rel).is_file()]
            if any(h.stat().st_size == size for h in had):
                plan.have += 1
            elif had:
                plan.differ.append(rel.as_posix())
            else:
                plan.copy.append((a, dest / rel, rel.as_posix()))
                plan.nights[(u.target, u.night)] = plan.nights.get((u.target, u.night), 0) + 1
    return plan


def ingest(src: Path, dest: Path, cutoff_hour: int, since: date | None = None, target: str | None = None,
           dry_run: bool = False, log=print, elsewhere: list[Path] = (), only: list[Path] | None = None,
           action: str = "ingest") -> dict:
    if not dest.is_dir():
        raise StoreError(f"raw_dir isn't there: {dest}. Connect its drive, or set raw_dir in Settings.")
    plan = plan_ingest(src, dest, cutoff_hour, since, target, elsewhere, only)
    total = plan.bytes
    for (t, night), n in sorted(plan.nights.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        log(f"  {night.isoformat()}  {t}: {n} files")
    log(f"{'would copy' if dry_run else 'copying'} {len(plan.copy)} files ({size_text(total)}) from {src} to {dest}"
        + (f"; {plan.have} already there" if plan.have else ""))
    for rel in plan.differ:
        log(f"  left alone: {rel} is in raw_dir with another size (edited there? rename one to keep both)")
    if dry_run or not plan.copy:
        return {"files": len(plan.copy), "bytes": total, "have": plan.have, "differ": plan.differ, "dry_run": dry_run}
    free = free_space(dest)
    if free is not None and free < total:
        raise StoreError(f"Not enough room in {dest}: {size_text(total)} to copy, {size_text(free)} free.")
    done, rows, failed, changed = 0, [], [], []
    was = recorded_sums("archive") if action == "recall" else {}
    try:
        for i, (a, b, rel) in enumerate(plan.copy, 1):
            try:
                digest = copy_checked(a, b)
            except (OSError, StoreError) as e:
                failed.append(f"{rel}: {e}")
                log(f"  not copied: {rel}: {e}")
                if not a.exists() or not dest.is_dir():      # the scope or the drive went away: stop here
                    break
                continue
            if was.get(rel) and was[rel] != digest:       # the archive's copy isn't what was archived: say so
                changed.append(rel)
                log(f"  warning: {rel} is not the file that was archived (changed or damaged in the archive since)")
            rows.append({"time": datetime.now().isoformat(timespec="seconds"), "action": action, "file": rel,
                         "from": str(src), "to": str(dest), "bytes": b.stat().st_size, "sha256": digest})
            done += 1
            if i % 50 == 0:
                log(f"  {i} of {len(plan.copy)}")
    finally:
        log_moves(rows)
    log(f"copied {done} files, each checked" + (f"; {len(failed)} not copied (run ingest again)" if failed else ""))
    return {"files": done, "bytes": sum(r["bytes"] for r in rows), "have": plan.have, "differ": plan.differ,
            "failed": failed, "changed": changed, "dry_run": False}


# --- archive and recall --------------------------------------------------------------------------

def pick(root: Path, cutoff_hour: int, before: date | None = None, since: date | None = None,
         target: str | None = None, nights: list[date] | None = None) -> list[Unit]:
    """The units in root of those nights and that target."""
    from .scan import norm

    return [u for u in units(root, cutoff_hour)
            if (not before or u.night < before) and (not since or u.night >= since)
            and (not target or norm(u.target) == norm(target)) and (not nights or u.night in nights)]


def _in_sets(raw_dir: Path, stacking_dir: Path | None, cutoff_hour: int) -> set[tuple[str, date]]:
    """(target key, night) of every night a stacking set holds subs of."""
    if not stacking_dir or not stacking_dir.is_dir():
        return set()
    from .stackset import list_sets

    return {(s.target, n) for s in list_sets(stacking_dir, scan_raw(raw_dir), cutoff_hour) for n in s.nights}


def put_aside(files: list[Path], root: Path, stamp: str, log=print) -> str:
    """Move files (inside root) to root/.photonlog-trash/<stamp>/, keeping their folders (a rename: no copying);
    then, on a disk of this computer, that folder to the Recycle Bin or the Trash. Empty folders left behind go.
    Says where they went."""
    from ..core.platform import TRASH, is_network, move_to_trash

    aside = root / TRASH_DIR / stamp
    for f in files:
        to = aside / f.relative_to(root)
        to.parent.mkdir(parents=True, exist_ok=True)
        f.replace(to)
    for d in sorted({f.parent for f in files}, key=lambda d: -len(d.parts)):
        while d != root and d.is_dir() and not any(d.iterdir()):
            d.rmdir()
            d = d.parent
    if is_network(root):
        return f"{aside} (a network share: the {TRASH} doesn't cover it; python -m photonlog stores --empty-trash)"
    try:
        move_to_trash(aside)
    except OSError as e:
        log(f"  could not move {aside} to the {TRASH} ({e}); it stays there")
        return str(aside)
    if not any((root / TRASH_DIR).iterdir()):
        (root / TRASH_DIR).rmdir()
    return f"the {TRASH}"


def archive(raw_dir: Path, archive_dir: Path, cutoff_hour: int, before: date | None = None, target: str | None = None,
            nights: list[date] | None = None, keep: bool = False, dry_run: bool = False, log=print,
            stacking_dir: Path | None = None) -> dict:
    from .scan import norm

    if not (before or target or nights):
        raise StoreError("Say which nights to archive: --before DATE, --target NAME or --nights DATE …")
    for name, d in (("raw_dir", raw_dir), ("archive_dir", archive_dir)):
        if not d.is_dir():
            raise StoreError(f"{name} isn't there: {d}. Connect its drive (or set {name} in config/library.yaml).")
    chosen = pick(raw_dir, cutoff_hour, before, None, target, nights)
    held = _in_sets(raw_dir, stacking_dir, cutoff_hour)
    blocked = sorted({(u.target, u.night) for u in chosen if (norm(u.target), u.night) in held})
    chosen = [u for u in chosen if (u.target, u.night) not in blocked]
    for t, n in blocked:
        log(f"  not archived: {t} {n.isoformat()} is in a stacking set (remove the set first)")
    files = [rel for u in chosen for rel in u.files]
    total = sum((raw_dir / rel).stat().st_size for rel in files)
    by_night: dict[tuple[str, date], int] = {}
    for u in chosen:
        by_night[(u.target, u.night)] = by_night.get((u.target, u.night), 0) + len(u.files)
    for (t, n), k in sorted(by_night.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        log(f"  {n.isoformat()}  {t}: {k} files")
    log(f"{'would archive' if dry_run else 'archiving'} {len(files)} files ({size_text(total)}) of {len(by_night)} "
        f"night{'s' * (len(by_night) != 1)} to {archive_dir}" + (", keeping the originals" if keep else ""))
    if dry_run or not files:
        return {"files": len(files), "bytes": total, "nights": len(by_night), "blocked": len(blocked), "dry_run": dry_run}
    need = sum((raw_dir / rel).stat().st_size for rel in files if not (archive_dir / rel).is_file())
    free = free_space(archive_dir)
    if free is not None and free < need:
        raise StoreError(f"Not enough room in {archive_dir}: {size_text(need)} to copy, {size_text(free)} free.")

    sums, stamp = recorded_sums(), datetime.now().strftime("archive-%Y%m%d-%H%M%S")
    safe, rows, failed = [], [], []
    try:
        for rel in files:
            a, b = raw_dir / rel, archive_dir / rel
            try:
                if b.is_file() and b.stat().st_size == a.stat().st_size and (digest := sha256(a)) == sha256(b):
                    pass                              # the archive has it already, byte for byte
                elif b.exists():
                    failed.append(f"{rel.as_posix()}: the archive has a different file of that name; both left as they are")
                    continue
                else:
                    digest = copy_checked(a, b)
            except (OSError, StoreError) as e:
                failed.append(f"{rel.as_posix()}: {e}")
                if not archive_dir.is_dir():            # the archive drive went away: stop here
                    break
                continue
            if (was := sums.get(rel.as_posix())) and was != digest:
                log(f"  note: {rel.as_posix()} changed since it was copied off the scope; archived as it is now")
            safe.append(a)
            rows.append({"time": datetime.now().isoformat(timespec="seconds"), "action": "archive",
                         "file": rel.as_posix(), "from": str(raw_dir), "to": str(archive_dir),
                         "bytes": b.stat().st_size, "sha256": digest})
    finally:
        log_moves(rows)
    for f in failed:
        log(f"  not archived: {f}")
    where = None
    if safe and not keep:
        where = put_aside(safe, raw_dir, stamp, log)
        from .build import DATA_PATH
        from .guard import note
        note(DATA_PATH, raw_dir, len(scan_raw(raw_dir)))     # an emptied raw_dir is expected now, not a lost drive
        log(f"archived {len(safe)} files, each checked; the originals went to {where}")
    else:
        log(f"copied {len(safe)} files to the archive, each checked")
    return {"files": len(safe), "bytes": sum(r["bytes"] for r in rows), "nights": len(by_night),
            "blocked": len(blocked), "failed": failed, "aside": where, "dry_run": False}


def recall(archive_dir: Path, raw_dir: Path, cutoff_hour: int, target: str | None = None, nights: list[date] | None = None,
           since: date | None = None, before: date | None = None, dry_run: bool = False, log=print) -> dict:
    """Copy archived nights back into raw_dir (to stack them again, say); the archive keeps its copy."""
    if not (target or nights or since or before):
        raise StoreError("Say which nights to bring back: --target NAME, --nights DATE …, --since or --before DATE")
    if not archive_dir.is_dir():
        raise StoreError(f"archive_dir isn't there: {archive_dir}. Connect its drive.")
    chosen = pick(archive_dir, cutoff_hour, before, since, target, nights)
    if not chosen:
        raise StoreError("No archived nights match that.")
    r = ingest(archive_dir, raw_dir, cutoff_hour, dry_run=dry_run, log=log,
               only=[rel for u in chosen for rel in u.files], action="recall")
    return r


# --- the command ----------------------------------------------------------------------------------

def archive_dir(cfg: dict) -> Path | None:
    return _resolve(cfg["archive_dir"]) if cfg.get("archive_dir") else None


def folder_size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) if path.is_dir() else 0


def overview(cfg: dict) -> dict:
    """Each place: where it is, connected or not, free space; for a connected source, how much is new."""
    raw, arch = _resolve(cfg["raw_dir"]), archive_dir(cfg)
    place = lambda p: {"path": str(p), "connected": p.is_dir(), "free": free_space(p) if p.is_dir() else None}  # noqa: E731
    out = {"raw": place(raw), "archive": place(arch) if arch else None, "aside": folder_size(raw / TRASH_DIR),
           "aside_path": str(raw / TRASH_DIR), "sources": []}
    for s in sources(cfg):
        row = {"name": s.name, "paths": s.paths, "found": str(s.found) if s.found else None}
        if s.found and raw.is_dir():
            p = plan_ingest(s.found, raw, int(cfg["night_cutoff_hour"]), elsewhere=[arch] if arch and arch.is_dir() else [])
            row.update(files=len(p.copy), bytes=p.bytes, nights=len({n for _, n in p.nights}))
        out["sources"].append(row)
    return out


def status(cfg: dict) -> list[str]:
    o = overview(cfg)
    place = lambda d: f"{d['path']}: " + (f"{size_text(d['free'] or 0)} free" if d["connected"] else "not connected")  # noqa: E731
    lines = [f"raw_dir: {place(o['raw'])}"] + ([f"archive_dir: {place(o['archive'])}"] if o["archive"] else [])
    if o["aside"]:
        lines.append(f"put aside by archive, in {o['aside_path']}: {size_text(o['aside'])} (stores --empty-trash)")
    for s in o["sources"]:
        if not s["found"]:
            lines.append(f"{s['name']}: not connected (looked in {', '.join(s['paths']) or 'no paths given'})")
        elif "files" in s:
            k = s["nights"]
            lines.append(f"{s['name']}: connected at {s['found']}; " + (
                f"{s['files']} files ({size_text(s['bytes'])}) not copied yet, {k} night{'s' * (k != 1)}"
                if s["files"] else "everything copied"))
        else:
            lines.append(f"{s['name']}: connected at {s['found']}")
    return lines


# --- from the page: one job at a time, in the background ----------------------------------------

_job: dict = {"running": False, "log": []}
_job_guard = threading.Lock()


def job_status() -> dict:
    return {**_job, "log": _job["log"][-300:]}


def start_job(action: str, body: dict, lock: threading.Lock, rescan) -> dict:
    """Ingest, archive or recall as the page asked, in a thread of its own, holding lock (no scan meanwhile); then
    rescan. The page asks job_status() how far it got."""
    cfg = _cfg()
    raw, arch, cutoff = _resolve(cfg["raw_dir"]), archive_dir(cfg), int(cfg["night_cutoff_hour"])
    day = lambda k: date.fromisoformat(body[k]) if body.get(k) else None      # noqa: E731
    if action == "ingest":
        name, src = pick_source(cfg, body.get("source"), None)
        run = lambda log: ingest(src, raw, cutoff, day("since"), body.get("target"), log=log,   # noqa: E731
                                 elsewhere=[arch] if arch else [], dry_run=bool(body.get("dry_run")))
    elif action in ("archive", "recall"):
        if arch is None:
            raise StoreError("Set archive_dir in config/library.yaml first: the folder older nights go to.")
        if action == "archive":
            run = lambda log: archive(raw, arch, cutoff, day("before"), body.get("target"), log=log,     # noqa: E731
                                      stacking_dir=_resolve(cfg["stacking_dir"]), dry_run=bool(body.get("dry_run")))
        else:
            run = lambda log: recall(arch, raw, cutoff, body.get("target"), before=day("before"), log=log,  # noqa: E731
                                     dry_run=bool(body.get("dry_run")))
    elif action == "sort":
        from .loose import sort_in
        if not str(body.get("from") or "").strip():
            raise StoreError("Pick the folder of loose files first.")
        run = lambda log: sort_in(Path(str(body["from"]).strip()), raw, cutoff, body.get("tz") or None,  # noqa: E731
                                  elsewhere=[arch] if arch else [], dry_run=bool(body.get("dry_run")), log=log)
    else:
        raise StoreError(f"Unknown action: {action}")
    if body.get("dry_run"):                     # a preview: quick, answered at once
        lines: list[str] = []
        return {"ok": True, "result": run(lines.append), "log": lines}
    with _job_guard:
        if _job["running"]:
            raise StoreError("A copy is already running.")
        if not lock.acquire(blocking=False):
            raise StoreError("A scan or a plate solve is running; try again when it's done.")
        _job.update(running=True, action=action, log=[], result=None, error=None, started=time.time())

    def work() -> None:
        log = _job["log"].append
        try:
            _job["result"] = run(log)
            log("scanning again…")
            rescan(log)
        except Exception as e:  # noqa: BLE001 - said on the page
            _job["error"] = str(e)
            log(str(e))
        finally:
            _job["running"] = False
            lock.release()

    threading.Thread(target=work, daemon=True).start()
    return {"ok": True, "job": job_status()}


def _cfg() -> dict:
    from .build import load_config
    return load_config()


def empty_trash(raw: Path, yes: bool = False, log=print) -> int:
    """Delete, for good, what archive put aside in raw_dir/.photonlog-trash (every file in it is in the archive,
    checked)."""
    aside = raw / TRASH_DIR
    size = folder_size(aside)
    if not size:
        log(f"nothing put aside in {aside}")
        return 0
    log(f"{aside}: {size_text(size)}, files archive moved out (each one is in the archive, checked)")
    if not yes and input("Delete them for good? [y/N] ").strip().lower() not in ("y", "yes"):
        log("kept")
        return 0
    shutil.rmtree(aside)
    log(f"deleted; {size_text(size)} freed")
    return size


def pick_source(cfg: dict, name: str | None, path: str | None) -> tuple[str, Path]:
    if path:
        p = Path(path).expanduser()
        if not p.is_dir():
            raise StoreError(f"Not a folder: {p}")
        return str(p), p
    found = sources(cfg)
    if not found:
        raise StoreError("No sources in config/library.yaml (sources:), and no --from FOLDER given.")
    if name:
        found = [s for s in found if s.name.lower() == name.lower()]
        if not found:
            raise StoreError(f"No source called {name} in config/library.yaml.")
    connected = [s for s in found if s.found]
    if not connected:
        raise StoreError("Not connected: " + "; ".join(f"{s.name} (looked in {', '.join(s.paths)})" for s in found))
    return connected[0].name, connected[0].found


def main(argv: list[str] | None = None, command: str = "ingest") -> int:
    from .build import load_config

    ap = argparse.ArgumentParser(prog=f"python -m photonlog {command}", description=__doc__.split("\n\n")[0])
    when = lambda s: date.fromisoformat(s)        # noqa: E731
    if command == "ingest":
        ap.add_argument("--source", help="the source's name in library.yaml (default: the first one connected)")
        ap.add_argument("--from", dest="path", metavar="FOLDER", help="the scope's folder, if it isn't in library.yaml")
        ap.add_argument("--since", type=when, help="only nights from this evening on (YYYY-MM-DD)")
    if command in ("archive", "recall"):
        ap.add_argument("--before", type=when, help="nights before this evening (YYYY-MM-DD)")
        ap.add_argument("--nights", nargs="+", type=when, help="these evenings (YYYY-MM-DD)")
    if command == "recall":
        ap.add_argument("--since", type=when, help="nights from this evening on (YYYY-MM-DD)")
    if command == "archive":
        ap.add_argument("--keep", action="store_true", help="copy to the archive and keep the originals")
    if command in ("ingest", "archive", "recall"):
        ap.add_argument("--target", help="only this target")
        ap.add_argument("--dry-run", action="store_true", help="list what would be done; change nothing")
    if command == "stores":
        ap.add_argument("--empty-trash", action="store_true", help="delete what archive put aside on a network share")
        ap.add_argument("--yes", action="store_true", help="with --empty-trash: don't ask")
    args = ap.parse_args(argv)
    cfg = load_config()
    raw, arch, cutoff = _resolve(cfg["raw_dir"]), archive_dir(cfg), int(cfg["night_cutoff_hour"])
    try:
        if command == "stores":
            if args.empty_trash:
                empty_trash(raw, args.yes)
            else:
                print("\n".join(status(cfg)))
            return 0
        if command in ("archive", "recall") and arch is None:
            raise StoreError("Set archive_dir in config/library.yaml: the folder (another drive, the NAS) older nights go to.")
        if command == "ingest":
            name, src = pick_source(cfg, args.source, args.path)
            print(f"{name}: {src}")
            ingest(src, raw, cutoff, args.since, args.target, args.dry_run, elsewhere=[arch] if arch else [])
        elif command == "archive":
            archive(raw, arch, cutoff, args.before, args.target, args.nights, args.keep, args.dry_run,
                    stacking_dir=_resolve(cfg["stacking_dir"]))
        else:
            recall(arch, raw, cutoff, args.target, args.nights, args.since, args.before, args.dry_run)
    except StoreError as e:
        print(e)
        return 1
    if not args.dry_run:
        print("Rescan (or python -m photonlog build) to see it on the page.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

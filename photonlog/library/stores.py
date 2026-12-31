"""Where your files live and how new nights get there: the scope (a source), raw_dir (your working copy).

    python -m photonlog stores                        each place: connected or not, free space, what's waiting
    python -m photonlog ingest                        copy the nights not copied yet off the scope into raw_dir
    python -m photonlog ingest --since 2026-11-01 --target "M 31" --dry-run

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
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import os
import shutil
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from ..core.paths import DATA_DIR
from .scan import DWARF_DIR_RE, scan_raw

MOVES_LOG = DATA_DIR / "moves.csv"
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


def plan_ingest(src: Path, dest: Path, cutoff_hour: int, since: date | None = None, target: str | None = None,
                elsewhere: list[Path] = ()) -> Plan:
    """What ingest would copy from src into dest. A file counts as had when dest, or one of the elsewhere folders
    (where nights are archived), holds it with the same size."""
    from .scan import norm

    plan = Plan()
    for u in units(src, cutoff_hour):
        if since and u.night < since or target and norm(u.target) != norm(target):
            continue
        for rel in u.files:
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
           dry_run: bool = False, log=print, elsewhere: list[Path] = ()) -> dict:
    if not dest.is_dir():
        raise StoreError(f"raw_dir isn't there: {dest}. Connect its drive, or set raw_dir in Settings.")
    plan = plan_ingest(src, dest, cutoff_hour, since, target, elsewhere)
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
    done, rows, failed = 0, [], []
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
            rows.append({"time": datetime.now().isoformat(timespec="seconds"), "action": "ingest", "file": rel,
                         "from": str(src), "to": str(dest), "bytes": b.stat().st_size, "sha256": digest})
            done += 1
            if i % 50 == 0:
                log(f"  {i} of {len(plan.copy)}")
    finally:
        log_moves(rows)
    log(f"copied {done} files, each checked" + (f"; {len(failed)} not copied (run ingest again)" if failed else ""))
    return {"files": done, "bytes": sum(r["bytes"] for r in rows), "have": plan.have, "differ": plan.differ,
            "failed": failed, "dry_run": False}


# --- the command ----------------------------------------------------------------------------------

def status(cfg: dict) -> list[str]:
    """Each place: where it is, connected or not, free space; for a connected source, how much is new."""
    raw = _resolve(cfg["raw_dir"])
    lines = [f"raw_dir   {raw}: " + (f"{size_text(free_space(raw) or 0)} free" if raw.is_dir() else "not connected")]
    for s in sources(cfg):
        if s.found is None:
            lines.append(f"{s.name}: not connected (looked in {', '.join(s.paths) or 'no paths given'})")
            continue
        p = plan_ingest(s.found, raw, int(cfg["night_cutoff_hour"]))
        lines.append(f"{s.name}: connected at {s.found}; "
                     + (f"{len(p.copy)} files ({size_text(p.bytes)}) not copied yet, {(k := len({n for _, n in p.nights}))} night{'s' * (k != 1)}"
                        if p.copy else "everything copied"))
    return lines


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
    if command == "ingest":
        ap.add_argument("--source", help="the source's name in library.yaml (default: the first one connected)")
        ap.add_argument("--from", dest="path", metavar="FOLDER", help="the scope's folder, if it isn't in library.yaml")
        ap.add_argument("--since", type=date.fromisoformat, help="only nights from this evening on (YYYY-MM-DD)")
        ap.add_argument("--target", help="only this target")
        ap.add_argument("--dry-run", action="store_true", help="list what would be copied; copy nothing")
    args = ap.parse_args(argv)
    cfg = load_config()
    try:
        if command == "stores":
            print("\n".join(status(cfg)))
            return 0
        name, src = pick_source(cfg, args.source, args.path)
        print(f"{name}: {src}")
        ingest(src, _resolve(cfg["raw_dir"]), int(cfg["night_cutoff_hour"]), args.since, args.target, args.dry_run)
    except StoreError as e:
        print(e)
        return 1
    if not args.dry_run:
        print("Rescan (or python -m photonlog build) to see the new nights.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

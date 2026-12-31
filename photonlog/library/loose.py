"""Bring in loose files: subs and stacks kept some other way (renamed, in folders by date, all in one place), sorted
into raw_dir the way the scope writes them, so the scan takes them as ordinary nights.

    python -m photonlog sort --from ~/Astro/old-subs --dry-run     what would go where; nothing is copied
    python -m photonlog sort --from ~/Astro/old-subs --tz Europe/Madrid

Every folder under the one given is looked through. A file still named as the scope named it (Light_…, Stacked_…,
a Dwarf's sub) keeps its name and goes to its target's folder. Any other FITS file is placed by its header, which
the scope (and most capture programs: ASIAIR, N.I.N.A.) writes whatever the file is called: OBJECT is the target
(none there: the folder its lights/ folder is in), DATE-OBS the time, EXPTIME and FILTER the exposure group, STACKCNT
an onboard stack. It is given the name the Seestar would have given it, in local time: this computer's time zone, or
--tz for nights shot elsewhere. A .jpg beside it (the same name but for the extension) and its _thn.jpg go along. Dwarf subs out of their run folder are
put back into one (a run per target, exposure and night; the run's stack count is lost with its shotsInfo.json).

Files are copied, never moved: the folder you sort from is left as it is. Each copy is checked as ingest checks it
(read back, SHA-256) and logged in data/moves.csv. A file you already have, in raw_dir or archive_dir, under the
same name or another, is skipped. What a program worked on (Siril's pp_ and r_pp_ files, a finished stack, a starless
version) isn't a sub or the scope's stack, though its header still names the target and the night: it is left out.
So are calibration frames (dark, flat, bias), images with no header to go by (a .jpg alone, renamed) and files that
aren't images from a scope. All stay where they are, and are listed.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import warnings
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .scan import (BARE_RE, DWARF_DIR_RE, DWARF_STACK_RE, DWARF_SUB_RE, LIGHT_RE, STACK_RE, SUNMOON_RE, _dwarf_ts,
                   _parse_ts)
from .stores import (TRASH_DIR, StoreError, copy_checked, free_space, log_moves, sha256, size_text)

FITS_EXT = {".fit", ".fits", ".fts"}
IMAGE_EXT = FITS_EXT | {".jpg", ".jpeg", ".mp4"}
CALIBRATION = ("dark", "flat", "bias", "offset")
# a calibration frame by its name, for one whose header doesn't say (the Seestar's MasterDark_…)
CALIBRATION_RE = re.compile(r"^(master[ _-]*)?(dark|flat|bias|offset)(s|flats?)?(?![a-z])", re.I)
# programs that work on images, as they sign a header (PROGRAM, SWCREATE, SOFTWARE, CREATOR)
EDITORS = re.compile(r"siril|pixinsight|graxpert|astropixel|deepskystacker|astap|starnet|photoshop|gimp|stackingwizard", re.I)
DSO_RE = re.compile(r"^DSO_Stacked_", re.I)      # the Seestar app's own later stack, beside the scope's Stacked_…
NAME_TS = re.compile(r"(\d{8}-\d{6})")
# a target's name as a folder name: no characters a file system refuses
UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


@dataclass
class Placed:
    """One file to copy: where it is, and where it goes in raw_dir (relative)."""
    src: Path
    rel: Path
    target: str
    night: date
    kind: str                   # "sub" | "stack" | "photo" | "video" | "run" (a Dwarf run's other files)
    how: str                    # "name" (kept the scope's name) | "header" (named from its FITS header)
    ts: datetime | None = None
    main: bool = False          # the file a sub, stack, photo or video is counted by (not its .jpg or thumbnail)


@dataclass
class Sorting:
    placed: list[Placed] = field(default_factory=list)
    have: list[Placed] = field(default_factory=list)             # already in raw_dir or archive_dir
    differ: list[Placed] = field(default_factory=list)           # its name is taken there by another file
    calibration: list[Path] = field(default_factory=list)
    unplaced: list[tuple[Path, str]] = field(default_factory=list)   # (file, why)
    other: Counter = field(default_factory=Counter)              # extension -> files that aren't scope images

    @property
    def bytes(self) -> int:
        return sum(p.src.stat().st_size for p in self.placed)


def _safe(name: str) -> str:
    return UNSAFE.sub("-", str(name)).strip(" .-") or "Unnamed target"


def _exp(x: float) -> str:
    return f"{float(x):.1f}"


def _header(path: Path) -> dict | None:
    from astropy.io import fits

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            h = fits.getheader(path)
    except Exception:  # noqa: BLE001 - damaged or not FITS: not placed
        return None
    return {k: h.get(k) for k in ("OBJECT", "DATE-OBS", "EXPTIME", "EXPOSURE", "FILTER", "STACKCNT", "IMAGETYP",
                                "BITPIX", "PROGRAM", "SWCREATE", "SOFTWARE", "CREATOR")}


def _utc(s: str) -> datetime | None:
    """DATE-OBS (UTC, as FITS says it is when it doesn't say otherwise) as an aware time."""
    try:
        d = datetime.fromisoformat(str(s).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _zone(tz: str | None):
    if not tz:
        return None                         # this computer's
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise StoreError(f"Not a time zone: {tz} (a name like Europe/Madrid or America/New_York).") from None


WORKED_ON = "worked on by a program (Siril, GraXpert…): not a sub as the scope took it"


def _from_header(path: Path, zone) -> tuple[str | None, dict]:
    """What a FITS header says the file is: (why it can't be placed, or None), and its name and folder parts."""
    h = _header(path)
    if h is None:
        return "not a FITS file that could be read", {}
    kind = str(h.get("IMAGETYP") or "light").strip().lower()
    if any(c in kind for c in CALIBRATION):
        return "calibration", {}
    if "light" not in kind:
        return f"IMAGETYP {h.get('IMAGETYP')}: not a light frame", {}
    if any(EDITORS.search(str(h.get(k) or "")) for k in ("PROGRAM", "SWCREATE", "SOFTWARE", "CREATOR")) \
            or (h.get("BITPIX") or 0) < 0:          # cameras write whole numbers; decimals come from a program
        return WORKED_ON, {}
    if DSO_RE.match(path.name):
        return "a stack made later in the Seestar app (DSO_Stacked_…), not one the scope made that night", {}
    obj = str(h.get("OBJECT") or "").strip()
    if not obj and CALIBRATION_RE.match(path.name):
        return "calibration", {}
    if not obj and h.get("IMAGETYP"):       # a wide-angle shot of no target: M 31/lights/2026-10-17/x.fit says it
        up = path.parts[:-1]
        at = next((i for i in range(len(up) - 1, 1, -1) if up[i].lower() in ("lights", "light")), None)
        obj = up[at - 1] if at else ""
    if not obj:
        return "no OBJECT in its header: the target isn't known", {}
    when = _utc(h["DATE-OBS"]) if h.get("DATE-OBS") else None
    if when is None:
        return "no DATE-OBS in its header: the night isn't known", {}
    exp = h.get("EXPTIME") if h.get("EXPTIME") is not None else h.get("EXPOSURE")
    try:
        exp = float(exp)
    except (TypeError, ValueError):
        return "no EXPTIME in its header", {}
    n = h.get("STACKCNT")
    try:
        n = int(n) if n not in (None, "") else None
    except (TypeError, ValueError):
        n = None
    # the scope names a file when it's written: at the end of the exposure, in local time
    local = (when + timedelta(seconds=exp)).astimezone(zone).replace(tzinfo=None, microsecond=0)
    filt = _safe(str(h.get("FILTER") or "").strip().replace("_", "-")) if h.get("FILTER") else "None"
    return None, {"obj": _safe(obj), "ts": local, "exp": exp, "filt": filt, "n": n}


def _seestar(obj: str, kind: str, mosaic: bool = False) -> str:
    folder = f"{obj}_mosaic" if mosaic else obj
    return f"{folder}_sub" if kind == "sub" else folder


def _night(ts: datetime, cutoff_hour: int) -> date:
    return (ts - timedelta(hours=cutoff_hour)).date()


def _groups(src: Path) -> tuple[list[tuple[Path, list[Path]]], list[Path], Counter]:
    """The files under src, by folder and stem: (the main file, the files that go with it: its .jpg, its _thn.jpg),
    the Dwarf run folders found whole, and how many other files there are of each extension."""
    out, runs, other = [], [], Counter()
    for folder, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != TRASH_DIR)
        here = Path(folder)
        if DWARF_DIR_RE.match(here.name):
            runs.append(here)
            dirs[:] = []                    # whole, as it is
            continue
        stems: dict[str, list[Path]] = defaultdict(list)
        for f in sorted(files):
            p = here / f
            if f.startswith("."):
                continue
            ext = p.suffix.lower()
            if ext not in IMAGE_EXT:
                other[ext or "(none)"] += 1
                continue
            stem = p.stem[:-4] if p.stem.lower().endswith("_thn") else p.stem
            stems[stem].append(p)
        for stem, ps in stems.items():
            # the FITS file leads (its header knows), else the full-size .jpg, else the video
            ps.sort(key=lambda p: (p.suffix.lower() not in FITS_EXT, p.stem.lower().endswith("_thn"), p.name))
            out.append((ps[0], ps))
    return out, runs, other


def _renamed(p: Path, old_stem: str, new_stem: str) -> str:
    """p's name with its stem old_stem given as new_stem (Light_x.fit, x.jpg, x_thn.jpg follow along)."""
    rest = p.name[len(old_stem):]
    if p.suffix.lower() in FITS_EXT:
        rest = rest[: -len(p.suffix)] + ".fit"          # the scan reads .fit and .fits; .fts becomes .fit
    return new_stem + rest


def plan(src: Path, cutoff_hour: int, tz: str | None = None) -> Sorting:
    """Where each file under src would go in raw_dir; nothing copied, nothing compared with raw_dir yet."""
    if not src.is_dir():
        raise StoreError(f"Not a folder: {src}")
    zone = _zone(tz)
    s = Sorting()
    groups, runs, s.other = _groups(src)
    dwarf_loose: dict[tuple, list[tuple[Path, datetime, str]]] = defaultdict(list)

    for run in runs:                        # a Dwarf run folder found whole: copied whole, under its own name
        m = DWARF_DIR_RE.match(run.name)
        ts = datetime.strptime(m["ts"][:19], "%Y-%m-%d-%H-%M-%S")
        obj = (m["obj"] or "").strip() or "Unnamed target"
        for f in sorted(run.rglob("*")):
            if f.is_file() and not f.name.startswith("."):
                kind = ("stack" if DWARF_STACK_RE.match(f.name) else "sub" if f.parent == run and DWARF_SUB_RE.match(f.name)
                        and not f.name.lower().startswith("failed_") else "run")
                s.placed.append(Placed(f, Path(run.name) / f.relative_to(run), obj, _night(ts, cutoff_hour), kind,
                                       "name", ts, main=kind != "run" and f.suffix.lower() in FITS_EXT))

    bare_jpgs: list[list[Path]] = []        # wide-angle .jpgs alone in their folder: their .fit may be in another
    for main, files in groups:
        name, place = main.name, None
        if (m := LIGHT_RE.match(name)) or (m := STACK_RE.match(name)):
            kind = "sub" if name.lower().startswith("light_") else "stack"
            ts = _parse_ts(m["ts"])
            obj = m["obj"]
            mosaic = bool(re.match(r"^(Light|Stacked_\d+)_mosaic_", name, re.I))
            place = (_seestar(obj, kind, mosaic), None, obj, ts, kind, "name")
        elif (m := SUNMOON_RE.match(name)):
            body = re.search(r"-([A-Za-z]+)", name[len(m["d"]) + 8:])
            what = (body[1] if body else "Lunar").capitalize()
            kind = "video" if m["ext"].lower() == "mp4" else "photo"
            ts = datetime.strptime(f"{m['d']}-{m['t']}", "%Y-%m-%d-%H%M%S")
            place = (f"{what}_{kind}", None, what, ts, kind, "name")
        elif (m := DWARF_SUB_RE.match(name)) or (m := DWARF_STACK_RE.match(name)):
            ts = _dwarf_ts(m["ts"])
            obj = (m["obj"] or "").strip()
            cam = "TELE" if m["filt"] else "WIDE"
            key = (obj or ("Unnamed target" if cam == "TELE" else "Wide field"), cam, m["exp"], m["gain"],
                   _night(ts, cutoff_hour))
            dwarf_loose[key].extend((f, ts, f is main) for f in files)
            continue
        elif main.suffix.lower() in FITS_EXT:
            why, h = _from_header(main, zone)
            if why == "calibration":
                s.calibration.extend(files)
                continue
            if why:
                s.unplaced.append((main, why))
                continue
            kind = "stack" if h["n"] else "sub"
            if BARE_RE.match(name):          # the wide-angle camera's: its folder by the object, the name kept
                place = (_seestar(h["obj"], kind), None, h["obj"], h["ts"], kind, "name")
            else:
                stem = (f"Stacked_{h['n']}_" if kind == "stack" else "Light_") + \
                       f"{h['obj']}_{_exp(h['exp'])}s_{h['filt']}_{h['ts']:%Y%m%d-%H%M%S}"
                place = (_seestar(h["obj"], kind), stem, h["obj"], h["ts"], kind, "header")
        elif BARE_RE.match(name):
            bare_jpgs.append(files)
            continue
        else:
            s.unplaced.append((main, "renamed, and no FITS header to go by" if main.suffix.lower() != ".mp4"
                               else "a video not named as the scope names it"))
            continue
        folder, stem, obj, ts, kind, how = place
        old = main.stem
        for f in files:
            new = _renamed(f, old, stem) if stem else f.name
            s.placed.append(Placed(f, Path(folder) / new, obj, _night(ts, cutoff_hour), kind, how, ts, main=f is main))

    # previews kept in a folder of their own (jpeg/, beside lights/): with their .fit, and not counted as subs again
    leads = defaultdict(list)
    for p in s.placed:
        if p.main and p.src.suffix.lower() in FITS_EXT:
            leads[p.src.stem.lower()].append(p)
    for files in bare_jpgs:
        found = leads.get(files[0].stem.lower().removesuffix("_thn"), [])
        if len(found) != 1:
            s.unplaced.append((files[0], "a .jpg named by its time only, with no .fit of that name: its target isn't known"))
            continue
        p = found[0]
        s.placed.extend(Placed(f, p.rel.parent / f.name, p.target, p.night, p.kind, "name", p.ts) for f in files)
    fits = {p.rel.with_suffix("") for p in s.placed if p.main and p.src.suffix.lower() in FITS_EXT}
    for p in s.placed:
        if p.main and p.src.suffix.lower() not in FITS_EXT and p.rel.with_suffix("") in fits:
            p.main = False

    for (obj, cam, exp, gain, night), found in dwarf_loose.items():   # each back into a run folder of its own
        first = min(ts for _, ts, _ in found)
        run = (f"DWARF_RAW_{cam}_{obj + '_' if obj not in ('Unnamed target', 'Wide field') else ''}EXP_{exp}_GAIN_{gain}_"
               f"{first:%Y-%m-%d-%H-%M-%S}-{first.microsecond // 1000:03d}")
        for f, ts, lead in found:
            kind = "stack" if f.name.lower().startswith("stacked") else "sub"
            s.placed.append(Placed(f, Path(run) / f.name, obj, night, kind, "name", ts, main=lead))
    return s


NEAR_MINUTES = 20        # how far a header's time and the one in the scope's file name can be apart


def _near(dest: Path, p: Placed, minutes: int = NEAR_MINUTES) -> list[Path]:
    """Files in dest's folder for p that could be p under another name: same extension, a time in their name
    within minutes of p's."""
    folder = (dest / p.rel).parent
    if not folder.is_dir() or p.ts is None:
        return []
    out = []
    for f in folder.iterdir():
        m = NAME_TS.search(f.name)
        if f.suffix.lower() != (dest / p.rel).suffix.lower() or not m:
            continue
        try:
            if abs((_parse_ts(m[1]) - p.ts).total_seconds()) <= minutes * 60:
                out.append(f)
        except ValueError:
            continue
    return out


def compare(s: Sorting, stores: list[Path]) -> Sorting:
    """Take out what raw_dir or archive_dir (stores) already has: the same name and size; or, for a file named
    from its header, the same bytes under the scope's own name (a time a little apart). The same file found twice
    under the folder sorted from goes once. A name taken by another file is listed, not copied."""
    sums: dict[Path, str] = {}

    def digest(p: Path) -> str:
        if p not in sums:
            sums[p] = sha256(p)
        return sums[p]

    keep, seen = [], {}
    named: dict[Path, list[Placed]] = defaultdict(list)     # the files kept under a scope's name, by folder
    for p in s.placed:
        if p.how == "name" and p.main and p.ts:
            named[p.rel.parent].append(p)
    for p in s.placed:
        size = p.src.stat().st_size
        if p.how == "header" and p.ts and any(
                abs((o.ts - p.ts).total_seconds()) <= 26 * 3600 and o.src.suffix.lower() == p.src.suffix.lower()
                and o.src.stat().st_size == size and digest(o.src) == digest(p.src) for o in named[p.rel.parent]):
            s.have.append(p)                # a renamed copy of one that comes along under its own name (in any time zone)
            continue
        if p.rel in seen:                   # two files under src want one name
            other = seen[p.rel]
            (s.have if other.src.stat().st_size == size and digest(other.src) == digest(p.src) else s.differ).append(p)
            continue
        seen[p.rel] = p
        same = [d / p.rel for d in stores if (d / p.rel).is_file()]
        if any(f.stat().st_size == size for f in same):
            s.have.append(p)
            continue
        if same:
            s.differ.append(p)
            continue
        if p.how == "header" and any(f.stat().st_size == size and digest(f) == digest(p.src)
                                     for d in stores for f in _near(d, p)):
            s.have.append(p)
            continue
        keep.append(p)
    s.placed = keep
    return s


def nights(placed: list[Placed]) -> list[dict]:
    """The nights it brings, for the page and the log: target, night, subs, stacks, others; by header or by name."""
    by: dict[tuple[str, date], Counter] = defaultdict(Counter)
    for p in placed:
        c = by[(p.target, p.night)]
        if p.main:
            c[p.kind] += 1
            c["by_header"] += p.how == "header"
    return [{"target": t, "night": n.isoformat(), "subs": c["sub"], "stacks": c["stack"],
             "photos": c["photo"] + c["video"], "by_header": c["by_header"]}
            for (t, n), c in sorted(by.items(), key=lambda kv: (kv[0][1], kv[0][0].lower()))]


def sort_in(src: Path, raw: Path, cutoff_hour: int, tz: str | None = None, elsewhere: list[Path] = (),
            dry_run: bool = False, log=print) -> dict:
    """Copy the scope's files found anywhere under src into raw_dir, sorted as the scope sorts them."""
    if not raw.is_dir():
        raise StoreError(f"raw_dir isn't there: {raw}. Connect its drive, or set raw_dir in Settings.")
    src = src.expanduser().resolve()
    if src == raw.resolve() or raw.resolve() in src.parents or src in raw.resolve().parents:
        raise StoreError("That folder is your telescope's folder, or holds it: pick a folder outside it.")
    s = compare(plan(src, cutoff_hour, tz), [raw, *elsewhere])
    total = s.bytes
    ns = nights(s.placed)
    for n in ns:
        bits = [f"{n['subs']} subs" if n["subs"] else "", f"{n['stacks']} stacks" if n["stacks"] else "",
                f"{n['photos']} photos" if n["photos"] else ""]
        log(f"  {n['night']}  {n['target']}: {', '.join(b for b in bits if b) or 'files'}"
            + (f" ({n['by_header']} named from their header)" if n["by_header"] else ""))
    log(f"{'would copy' if dry_run else 'copying'} {len(s.placed)} files ({size_text(total)}) from {src} into {raw}"
        + (f"; {len(s.have)} you have already" if s.have else ""))
    if s.differ:
        log(f"  {len(s.differ)} left out: the name is taken in your folders by another file, e.g. {s.differ[0].rel.as_posix()}")
    if s.calibration:
        log(f"  {len(s.calibration)} calibration frames (dark, flat, bias) left out")
    whys = Counter(why for _, why in s.unplaced)
    for why, n in whys.most_common():
        eg = next(p for p, w in s.unplaced if w == why)
        log(f"  {n} not placed: {why} (e.g. {eg.relative_to(src).as_posix()})")
    if s.other:
        log("  not images from a scope, left: " + ", ".join(f"{n} {e}" for e, n in s.other.most_common(6)))
    result = {"src": str(src), "files": len(s.placed), "bytes": total, "have": len(s.have), "differ": len(s.differ),
              "calibration": len(s.calibration), "nights": ns,
              "unplaced": [{"why": w, "count": n, "example": next(p for p, x in s.unplaced if x == w).relative_to(src).as_posix()}
                           for w, n in whys.most_common()],
              "other": dict(s.other.most_common(8)), "dry_run": dry_run}
    if dry_run or not s.placed:
        return result
    free = free_space(raw)
    if free is not None and free < total:
        raise StoreError(f"Not enough room in {raw}: {size_text(total)} to copy, {size_text(free)} free.")
    rows, failed = [], []
    try:
        for i, p in enumerate(s.placed, 1):
            dst = raw / p.rel
            try:
                digest = copy_checked(p.src, dst)
            except (OSError, StoreError) as e:
                failed.append(f"{p.rel.as_posix()}: {e}")
                log(f"  not copied: {p.src}: {e}")
                if not raw.is_dir():
                    break
                continue
            rows.append({"time": datetime.now().isoformat(timespec="seconds"), "action": "sort",
                         "file": p.rel.as_posix(), "from": str(p.src), "to": str(raw), "bytes": dst.stat().st_size,
                         "sha256": digest})
            if i % 50 == 0:
                log(f"  {i} of {len(s.placed)}")
    finally:
        log_moves(rows)
    log(f"copied {len(rows)} files, each checked; the folder sorted from is as it was"
        + (f"; {len(failed)} not copied (run it again)" if failed else ""))
    return {**result, "files": len(rows), "bytes": sum(r["bytes"] for r in rows), "failed": failed}


def main(argv: list[str] | None = None) -> int:
    from .build import _resolve, load_config
    from .stores import archive_dir

    ap = argparse.ArgumentParser(prog="python -m photonlog sort", description=__doc__.split("\n\n")[0])
    ap.add_argument("--from", dest="src", required=True, metavar="FOLDER", help="the folder of loose files")
    ap.add_argument("--tz", help="the time zone the nights were shot in (e.g. Europe/Madrid; default: this computer's)")
    ap.add_argument("--dry-run", action="store_true", help="say what would go where; copy nothing")
    args = ap.parse_args(argv)
    cfg = load_config()
    raw, arch = _resolve(cfg["raw_dir"]), archive_dir(cfg)
    try:
        sort_in(Path(args.src), raw, int(cfg["night_cutoff_hour"]), args.tz, [arch] if arch else [], args.dry_run)
    except StoreError as e:
        print(e)
        return 1
    if not args.dry_run:
        print("Rescan (or python -m photonlog build) to see it on the page.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

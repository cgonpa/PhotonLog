"""Turn the Seestar's own folders into targets and observing nights.

Everything except the observing site comes from file names, which the Seestar writes as

    <object>_sub/Light_<object>_<exp>s_<filter>_<YYYYMMDD-HHMMSS>.fit     one sub-exposure
    <object>/Stacked_<N>_<object>_<exp>s_<filter>_<YYYYMMDD-HHMMSS>.fit   onboard live stack of N subs
    MilkyWay/<YYYYMMDD-HHMMSS>.fit, MilkyWay_sub/<YYYYMMDD-HHMMSS>.jpg    wide-angle camera
    Lunar_photo/<YYYY-MM-DD-HHMMSS>-Lunar.jpg, Solar_video/…-Solar.mp4      Moon and Sun

with "mosaic_" in front of the object for mosaics and timestamps in local time. A DWARFLAB Dwarf's Astronomy
folder has one folder per run instead:

    DWARF_RAW_<TELE|WIDE>_<object>_EXP_<exp>_GAIN_<gain>_<YYYY-MM-DD-HH-MM-SS-mmm>/
        <object>_<exp>s<gain>_<filter>_<YYYYMMDD-HHMMSSmmm>_<temp>C.fits     one sub (no filter on the wide-angle camera)
        failed_<…>.fits                                                     a sub the scope's stacking rejected
        stacked-16_<object>_<exp>s<gain>_<filter>_<YYYYMMDD-HHMMSSmmm>.fits  the run's onboard stack; stacked.jpg shows it

the object left out when the run had no target, and timestamps the end of each exposure, in local time as the
Seestar's are. Its CALI_FRAME, DWARF_DARK, Solving_Failed, RESTACKED and STARTRAILS folders are not observing runs.
A sub counts once whether its .fit, its .jpg or both are on disk. Subs are not always saved (or get deleted),
so a night's frame count is the larger of the subs on disk and what the onboard stacks say they
contain. One FITS header per night is read for the GPS position, telescope and focal length.
"""

from __future__ import annotations

import math
import os
import re
import warnings
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

_TS = r"(?P<ts>\d{8}-\d{6})"
_EXP_FILTER = r"(?P<exp>\d+(?:\.\d+)?)s_(?P<filt>[^_]+)"
LIGHT_RE = re.compile(rf"^Light_(?:mosaic_)?(?P<obj>.+?)_{_EXP_FILTER}_{_TS}\.(?P<ext>fits?|jpg)$", re.I)
STACK_RE = re.compile(rf"^Stacked_(?P<n>\d+)_(?:mosaic_)?(?P<obj>.+?)_{_EXP_FILTER}_{_TS}\.(?P<ext>fits?|jpg)$", re.I)
BARE_RE = re.compile(rf"^{_TS}\.(?P<ext>fits?|jpg)$", re.I)
SUNMOON_RE = re.compile(r"^(?P<d>\d{4}-\d{2}-\d{2})-(?P<t>\d{6})-[A-Za-z]+[^.]*\.(?P<ext>jpg|mp4)$", re.I)
# "M 31_sub", "Lunar_photo"; anything after the suffix is a note added by hand ("NGC 7331_sub_secondnight")
FOLDER_SUFFIX_RE = re.compile(r"_(sub|photo|video)(?:_.*)?$", re.I)

# DWARFLAB
_DTS = r"(?P<ts>\d{8}-\d{9})"
_DEXP = r"(?P<exp>\d+(?:\.\d+)?)s(?P<gain>\d+)_(?:(?P<filt>[A-Za-z0-9]*)_)?"
DWARF_DIR_RE = re.compile(r"^DWARF_RAW_(?P<cam>TELE|WIDE)_(?:(?P<obj>.*?)_)?EXP_(?P<exp>\d+(?:\.\d+)?)_GAIN_(?P<gain>\d+)_"
                          r"(?P<ts>\d{4}(?:-\d{2}){5}-\d{3})$", re.I)
DWARF_SUB_RE = re.compile(rf"^(?:(?P<obj>.+?)_)??{_DEXP}{_DTS}_(?P<temp>-?\d+)C\.(?P<ext>fits?|jpg)$", re.I)
DWARF_STACK_RE = re.compile(rf"^stacked-16_(?:(?P<obj>.+?)_)??{_DEXP}_?{_DTS}\.(?P<ext>fits?)$", re.I)
DWARF_OTHER_DIRS = {"cali_frame", "dwarf_dark", "solving_failed", "restacked", "startrails"}
DWARF_NO_TARGET = {"TELE": "Unnamed target", "WIDE": "Wide field"}

HEADER_KEYS = ("SITELAT", "SITELONG", "TELESCOP", "CREATOR", "CAMERA", "WIDECAM", "FOCALLEN", "EXPTIME", "STACKCNT", "FILTER", "RA", "DEC",
               "GAIN", "EQMODE", "CCD-TEMP", "DET-TEMP", "CAMERA")


def norm(s: str) -> str:
    """Key used to match folders, catalog ids and file names: 'M 31', 'm31', 'M_31' -> 'm31'."""
    return re.sub(r"[^a-z0-9]", "", s.lower())


@dataclass
class Item:
    """One sub, onboard stack, photo or video; .fit and .jpg of the same stem are one item."""
    kind: str                   # "sub" | "stack" | "photo" | "video"
    ts: datetime                # local time from the file name
    exp: float | None           # seconds per sub
    filt: str | None            # FILTER code as written by the scope (IRCUT, LP)
    n: int | None = None        # frames in an onboard stack
    gain: int | None = None     # sensor gain: in a Dwarf's file names; a Seestar's comes from the night's header
    temps: tuple[int, int] | None = None   # sensor °C: a Dwarf sub's file name; a Dwarf run's shotsInfo.json (stack)
    files: dict[str, Path] = field(default_factory=dict)   # "fit" / "jpg" / "mp4" -> path


@dataclass
class RawTarget:
    key: str
    folder: str                 # base folder name as the Seestar wrote it ("M 31", "IC 1805")
    mosaic: bool = False
    items: dict[tuple[str, str], Item] = field(default_factory=dict)


@dataclass
class Group:
    """A night's frames at one exposure length through one filter."""
    exp: float | None
    filt: str | None
    frames: int
    subs: int                   # subs found on disk
    stacked: int                # frames the onboard stacks report
    gain: int | None = None     # sensor gain (GAIN)
    temps: tuple[int, int] | None = None   # sensor temperature, lowest and highest °C, where the files say


@dataclass
class Night:
    target: str
    night: date
    groups: list[Group]
    start: datetime | None
    end: datetime | None
    photos: int
    videos: int
    best_image: Path | None     # the night's largest onboard stack (or first photo) as a .jpg
    best_frames: int | None
    best_seconds: float
    header: dict | None
    sub_files: list[tuple[datetime, str, float | None]] = field(default_factory=list)   # (time, "Light_….fit", exp)

    @property
    def frames(self) -> int:
        return sum(g.frames for g in self.groups) or self.photos

    @property
    def seconds(self) -> float:
        return sum(g.frames * g.exp for g in self.groups if g.exp)


def _parse_ts(s: str) -> datetime:
    return datetime.strptime(s, "%Y%m%d-%H%M%S")


def _ext(e: str) -> str:
    e = e.lower()
    return "fit" if e.startswith("fit") else e


def _classify(t: RawTarget, entry: os.DirEntry, in_sub_folder: bool) -> None:
    name = entry.name
    if (m := LIGHT_RE.match(name)):
        item = Item("sub", _parse_ts(m["ts"]), float(m["exp"]), m["filt"])
    elif (m := STACK_RE.match(name)):
        item = Item("stack", _parse_ts(m["ts"]), float(m["exp"]), m["filt"], n=int(m["n"]))
    elif (m := BARE_RE.match(name)):
        # wide-angle camera: exposure, filter and stack size only live in the FITS header
        item = Item("sub" if in_sub_folder else "stack", _parse_ts(m["ts"]), None, None)
    elif (m := SUNMOON_RE.match(name)):
        ts = datetime.strptime(f"{m['d']}-{m['t']}", "%Y-%m-%d-%H%M%S")
        item = Item("video" if m["ext"].lower() == "mp4" else "photo", ts, None, None)
    else:
        return
    stem = name.rsplit(".", 1)[0]
    item = t.items.setdefault((item.kind, stem), item)
    item.files[_ext(m["ext"])] = Path(entry.path)


def _dwarf_ts(s: str) -> datetime:
    """"20261204-234950931" -> 2026-12-04 23:49:50.931."""
    return _parse_ts(s[:15]) + timedelta(milliseconds=int(s[15:]))


def _dwarf_stack_count(folder: str, fit: Path | None) -> int | None:
    """Frames in a Dwarf run's onboard stack: shotsInfo.json's shotsStacked, else the stack's STACKCNT."""
    import json

    try:
        with open(os.path.join(folder, "shotsInfo.json"), encoding="utf-8") as f:
            n = json.load(f).get("shotsStacked")
        if n:
            return int(n)
    except (OSError, ValueError, TypeError):
        pass
    h = read_header(fit) if fit else None
    return int(h["STACKCNT"]) if h and h.get("STACKCNT") else None


def _dwarf_run_temps(folder: str) -> tuple[int, int] | None:
    """A Dwarf run's sensor temperature, lowest and highest °C: shotsInfo.json's minTemp and maxTemp."""
    import json

    try:
        with open(os.path.join(folder, "shotsInfo.json"), encoding="utf-8") as f:
            j = json.load(f)
        return int(j["minTemp"]), int(j["maxTemp"])
    except (OSError, ValueError, TypeError, KeyError):
        return None


def _span(temps) -> tuple[int, int] | None:
    """The lowest and highest of some (low, high) pairs, or None."""
    temps = [t for t in temps if t]
    return (min(t[0] for t in temps), max(t[1] for t in temps)) if temps else None


def _scan_dwarf(targets: dict[str, RawTarget], entry: os.DirEntry, m: re.Match) -> None:
    """One Dwarf run folder: its subs (not the ones its stacking rejected) and its onboard stack."""
    base = (m["obj"] or "").strip() or DWARF_NO_TARGET[m["cam"].upper()]
    t = targets.setdefault(norm(base), RawTarget(key=norm(base), folder=base))
    stack, stack_jpg = None, None
    for f in os.scandir(entry.path):         # its Thumbnail folder holds small copies of the subs: not needed
        if not f.is_file():
            continue
        name = f.name
        if name.lower() == "stacked.jpg":
            stack_jpg = Path(f.path)
        elif (s := DWARF_STACK_RE.match(name)):
            stack = Item("stack", _dwarf_ts(s["ts"]), float(s["exp"]), s["filt"] or None, files={"fit": Path(f.path)},
                         gain=int(s["gain"]))
        elif not name.lower().startswith("failed_") and (s := DWARF_SUB_RE.match(name)):
            stem = name.rsplit(".", 1)[0]
            item = t.items.setdefault(("sub", stem), Item("sub", _dwarf_ts(s["ts"]), float(s["exp"]), s["filt"] or None,
                                                                      gain=int(s["gain"]), temps=(int(s["temp"]),) * 2))
            item.files[_ext(s["ext"])] = Path(f.path)
    if stack or stack_jpg:
        if stack is None:                   # a stack shown but not saved as FITS: the run's own name and time
            stack = Item("stack", datetime.strptime(m["ts"][:19], "%Y-%m-%d-%H-%M-%S"), float(m["exp"]), None,
                         gain=int(m["gain"]))
        if stack_jpg:
            stack.files["jpg"] = stack_jpg
        stack.n = _dwarf_stack_count(entry.path, stack.files.get("fit"))
        stack.temps = _dwarf_run_temps(entry.path)
        t.items[("stack", entry.name)] = stack


def scan_raw(raw_dir: Path) -> dict[str, RawTarget]:
    """Group every recognised file under raw_dir by target (folder name minus _sub/_photo/…; a Dwarf run's object)."""
    targets: dict[str, RawTarget] = {}
    for entry in sorted(os.scandir(raw_dir), key=lambda e: e.name.lower()):
        if not entry.is_dir():
            continue
        if (m := DWARF_DIR_RE.match(entry.name)):
            _scan_dwarf(targets, entry, m)
            continue
        if entry.name.lower() in DWARF_OTHER_DIRS:
            continue
        base = FOLDER_SUFFIX_RE.sub("", entry.name)
        mosaic = bool(re.search(r"_mosaic$", base, re.I))
        base = re.sub(r"_mosaic$", "", base, flags=re.I).strip()
        t = targets.setdefault(norm(base), RawTarget(key=norm(base), folder=base))
        t.mosaic |= mosaic
        suffix = FOLDER_SUFFIX_RE.search(entry.name)
        in_sub = bool(suffix) and suffix[1].lower() == "sub"
        for f in os.scandir(entry.path):
            if f.is_file() and "_thn." not in f.name.lower():
                _classify(t, f, in_sub)
    return {k: t for k, t in targets.items() if t.items}


def read_header(path: Path) -> dict | None:
    from astropy.io import fits

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            h = fits.getheader(path)
    except Exception:  # noqa: BLE001 - a damaged file just has no header
        return None
    return {k: h.get(k) for k in HEADER_KEYS}


def _fill_from_headers(t: RawTarget) -> None:
    """Wide-angle files have no exposure/filter/count in their names: take them from the header."""
    missing = [i for i in t.items.values() if i.kind in ("sub", "stack") and i.exp is None]
    if not missing:
        return
    with_fit = [i for i in t.items.values() if "fit" in i.files]
    ref = read_header(with_fit[0].files["fit"]) if with_fit else None
    for i in missing:
        h = read_header(i.files["fit"]) if (i.kind == "stack" and "fit" in i.files) else ref
        if h:
            i.exp = float(h["EXPTIME"]) if h.get("EXPTIME") else None
            i.filt = str(h["FILTER"]).strip() if h.get("FILTER") else None
            i.gain = int(h["GAIN"]) if h.get("GAIN") is not None else None
            if i.kind == "stack" and h.get("STACKCNT"):
                i.n = int(h["STACKCNT"])


def stacked_frames(stacks: list[Item]) -> int:
    """Frames covered by one night's onboard stacks at a single exposure and filter.

    Saving again during a run writes a second, larger stack. A stack whose count grew no faster
    than subs could have arrived therefore continues the previous one; a count that dropped, or
    a long pause, means a new run whose frames add up.
    """
    total, prev = 0, None
    for s in sorted((s for s in stacks if s.n), key=lambda s: s.ts):
        if prev and s.n > prev.n and \
                (s.ts - prev.ts).total_seconds() <= (s.n - prev.n) * (s.exp or 10) * 3 + 300:
            total += s.n - prev.n
        else:
            total += s.n
        prev = s
    return total


def nights_for(t: RawTarget, cutoff_hour: int) -> list[Night]:
    _fill_from_headers(t)
    by_night: dict[date, list[Item]] = defaultdict(list)
    sub_files: dict[date, list[tuple[datetime, str, float | None]]] = defaultdict(list)
    for (kind, stem), it in t.items.items():
        night = (it.ts - timedelta(hours=cutoff_hour)).date()
        by_night[night].append(it)
        if kind == "sub":
            sub_files[night].append((it.ts, it.files["fit"].name if "fit" in it.files else stem + ".fit", it.exp))

    nights = []
    for night, items in sorted(by_night.items()):
        buckets: dict[tuple, dict[str, list[Item]]] = defaultdict(lambda: {"sub": [], "stack": []})
        for it in items:
            if it.kind in ("sub", "stack"):
                buckets[(it.exp, it.filt, it.gain)][it.kind].append(it)
        groups = []
        for (exp, filt, gain), b in buckets.items():
            subs, stacked = len(b["sub"]), stacked_frames(b["stack"])
            # the subs' own temperatures, else what the run's shotsInfo.json says
            temps = _span(i.temps for i in b["sub"]) or _span(i.temps for i in b["stack"])
            groups.append(Group(exp, filt, max(subs, stacked), subs, stacked, gain, temps))
        groups.sort(key=lambda g: -g.frames)

        subs = sorted((i for i in items if i.kind == "sub"), key=lambda i: i.ts)
        stacks = [i for i in items if i.kind == "stack"]
        media = sorted((i for i in items if i.kind in ("photo", "video")), key=lambda i: i.ts)
        if subs:
            start = subs[0].ts - timedelta(seconds=subs[0].exp or 0)
        else:
            start = media[0].ts if media else None
        end = max((i.ts for i in items), default=None)

        best_image, best_frames, best_seconds = None, None, 0.0
        shown = [s for s in stacks if "jpg" in s.files]
        if shown:
            best = max(shown, key=lambda s: (s.n or 0, s.ts))
            best_image, best_frames, best_seconds = best.files["jpg"], best.n, (best.n or 0) * (best.exp or 0)
        elif (photos := [i for i in media if "jpg" in i.files]):
            best_image = photos[0].files["jpg"]

        header_from = [i.files["fit"] for i in subs if "fit" in i.files] or \
            [s.files["fit"] for s in sorted(stacks, key=lambda s: s.ts) if "fit" in s.files]
        header = night_header(header_from)
        if not header or header.get("SITELAT") is None or header.get("SITELONG") is None:
            # a Dwarf writes no position into its FITS files, only into its stacked.jpg (when Location is on in
            # the DWARFLAB app): the night's latest stack that has one
            for s in sorted(shown, key=lambda s: s.ts, reverse=True):
                if (where := jpg_position(s.files["jpg"])):
                    header = {**(header or dict.fromkeys(HEADER_KEYS)), "SITELAT": where[0], "SITELONG": where[1]}
                    break
        head_temp = next((header.get(k) for k in ("DET-TEMP", "CCD-TEMP") if header and header.get(k) is not None), None)
        if head_temp is not None:                          # no temperature in the names: the night's header
            try:
                for g in groups:
                    g.temps = g.temps or (round(float(head_temp)),) * 2
            except (TypeError, ValueError):
                pass
        if header and header.get("GAIN") is not None:     # a Seestar names no gain in its files: the header's
            for g in groups:
                if g.gain is None:
                    g.gain = int(header["GAIN"])
        nights.append(Night(
            target=t.key, night=night, groups=groups, start=start, end=end,
            photos=sum(1 for i in media if i.kind == "photo"),
            videos=sum(1 for i in media if i.kind == "video"),
            best_image=best_image, best_frames=best_frames, best_seconds=best_seconds,
            header=header,
            sub_files=sorted(sub_files[night]),
        ))
    return nights


def jpg_position(path: Path) -> tuple[float, float] | None:
    """(lat, lon) from a JPEG's EXIF GPS block, or None (no GPS, damaged, or 0, 0)."""
    from PIL import Image

    try:
        with Image.open(path) as im:
            gps = im.getexif().get_ifd(0x8825)
        def deg(v, ref) -> float:
            d = float(v[0]) + float(v[1]) / 60 + float(v[2]) / 3600
            return -d if str(ref).upper() in ("S", "W") else d
        lat, lon = deg(gps[2], gps.get(1, "N")), deg(gps[4], gps.get(3, "E"))
    except Exception:  # noqa: BLE001 - no GPS block, or one that doesn't read: no position
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None
    return round(lat, 5), round(lon, 5)


def night_header(paths: list[Path], samples: int = 7) -> dict | None:
    """One header for the night, with the GPS position most of the night's files agree on.

    The position the scope writes is not stable within a run: the first subs can still carry the
    previous site, and it can jump halfway through. So a few evenly spaced files vote.
    """
    if not paths:
        return None
    k = min(samples, len(paths))
    picks = dict.fromkeys(paths[round(i * (len(paths) - 1) / max(1, k - 1))] for i in range(k))
    headers = [h for h in map(read_header, picks) if h]
    if not headers:
        return None

    def pos(h: dict) -> tuple[float, float] | None:
        if h.get("SITELAT") is None or h.get("SITELONG") is None:
            return None
        return round(float(h["SITELAT"]), 2), round(float(h["SITELONG"]), 2)

    votes = Counter(p for h in headers if (p := pos(h)))
    if not votes:
        return headers[-1]
    last_seen = {pos(h): i for i, h in enumerate(headers)}
    best = max(votes, key=lambda p: (votes[p], last_seen[p]))     # a tie goes to the later fix
    return next(h for h in reversed(headers) if pos(h) == best)


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def nearest_site(lat: float, lon: float, sites: dict[str, dict], radius_km: float) -> str | None:
    best = min(sites.items(), key=lambda kv: distance_km(lat, lon, kv[1]["lat"], kv[1]["lon"]), default=None)
    if best and distance_km(lat, lon, best[1]["lat"], best[1]["lon"]) <= radius_km:
        return best[0]
    return None


# --- processed (finished) images ----------------------------------------------------------

CATALOG_RE = re.compile(r"(?<![a-z0-9])(messier|m|ngc|ic|sh2|ldn|lbn|vdb|arp|abell)[\s_-]*(\d+)(?!\d)", re.I)


@dataclass
class Processed:
    path: Path
    target: str
    when: datetime              # file modification time: when that version was made


def match_target(text: str, keys: set[str], names: list[tuple[str, str]]) -> str | None:
    """Target key for a file or folder name: a catalog id anywhere in it, else a name prefix."""
    for m in CATALOG_RE.finditer(text):
        prefix = "m" if m[1].lower() == "messier" else m[1].lower()
        if (key := prefix + m[2].lstrip("0")) in keys:
            return key
    flat = norm(text)
    for name_key, key in names:          # longest first, so "ngc7331" wins over "ngc733"
        if flat.startswith(name_key):
            return key
    return None


def scan_processed(dirs: list[Path], exts: set[str], exclude_words: list[str],
                   keys: set[str], names: list[tuple[str, str]]) -> tuple[list[Processed], list[Path]]:
    found, unmatched = [], []
    for root in dirs:
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d.lower() != "cache"]
            folders = Path(dirpath).relative_to(root).parts
            for fn in filenames:
                p = Path(dirpath) / fn
                if p.suffix.lower() not in exts or "_thn." in fn.lower():
                    continue
                if any(w in fn.lower() for w in exclude_words):
                    continue
                key = match_target(p.stem, keys, names)
                for folder in reversed(folders):
                    key = key or match_target(folder, keys, names)
                if key is None:
                    unmatched.append(p)
                    continue
                found.append(Processed(p, key, datetime.fromtimestamp(p.stat().st_mtime)))
    return found, unmatched

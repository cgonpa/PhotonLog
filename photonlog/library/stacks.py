"""Stacks: which subs went into each stacked image, night by night.

StackingWizard writes `<stack>_receipts.txt` next to every stack it saves: one `[ok]` line per frame
it put on the canvas (plus the anchor frame), one `[skip]` line per frame it could not register.
Subs on disk in neither list were graded out by the wizard's mood before registration. Siril keeps
the same story in `<seq>_conversion.txt` (raw file -> sequence number), `<seq>.seq` (selected or
not) and the master's STACKCNT; its inputs can be raw subs, the Seestar's onboard stacks or another
Siril stack. Both become a Stack with its frames, integration and nights, which the scan uses to say
what is *in* each processed image rather than what had been captured by then.

Integration is the sum of each used sub's exposure. The FITS LIVETIME is not used: StackingWizard
writes NCOMBINE x one exposure (wrong for mixed 10 s + 20 s stacks) and Siril counts an onboard stack
without LIVETIME as a single exposure.

    python -m photonlog stacks                    every stack, night by night
    python -m photonlog stacks --csv frames.csv   plus one row per sub and StackingWizard stack
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import warnings
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from .scan import DWARF_SUB_RE, _dwarf_ts

SUB_RE = re.compile(r"^Light_(?:mosaic_)?(?P<obj>.+?)_(?P<exp>\d+(?:\.\d+)?)s_(?P<filt>[^_]+)_(?P<ts>\d{8}-\d{6})\.fits?$", re.I)
ONBOARD_RE = re.compile(r"^Stacked_(?P<n>\d+)_(?:mosaic_)?(?P<obj>.+?)_(?P<exp>\d+(?:\.\d+)?)s_(?P<filt>[^_]+)_"
                        r"(?P<ts>\d{8}-\d{6})\.fits?$", re.I)
SIRIL_MASTER_RE = re.compile(r"^r_(?P<seq>.+?)stacked\.fits?$", re.I)
SEQ_MEMBER_RE = re.compile(r"_\d{5}\.fits?$", re.I)

MOOD_RE = re.compile(r"^mood: (.+?) · (\d+) of (\d+) frames kept")    # a word, or "Manually Configure (lines)"
MANUAL_RE = re.compile(r"^Manually Configure \((.*)\)$")
# a sub ("Light_….fit", a Dwarf's "IC 1848_30s60_HO_….fits") or, in a stack of stacks, a stack or "tonight's stack"
OK_RE = re.compile(r"^\[ok\] (.+?\.fits?|tonight's stack): (.*?)\s+\(\d\d:\d\d:\d\d\)$")
SKIP_RE = re.compile(r"^\[skip\] (.+?\.fits?)(?=[:\s]|$)")
ANCHOR_RE = re.compile(r"^\[(?:ref\]|canvas\] anchored on) (.+?\.fits?)(?=[:\s]|$)")
TONIGHT = "tonight's stack"     # a stack of stacks' name for the night stacked just before it, in the same receipt
SAVED_RE = re.compile(r"^autosaved: (.*?)\s+\(\d\d:\d\d:\d\d\)$")
RMS_RE = re.compile(r"(\d+\.\d+)px")
CONVERSION_RE = re.compile(r"^'(?P<src>.+)' -> '(?P<dst>.+?_(?P<i>\d+)\.fits?)'$")
SIRIL_STACKING_RE = re.compile(r"(\w+ stacking with .*?filter (?:all|[A-Za-z]+ [<>]=? [\d.]+))")


def sub_info(name: str) -> tuple[str, float, datetime] | None:
    """A sub's object, exposure and local time from its file name: the Seestar's `Light_<object>_<exp>s_<filter>_
    <YYYYMMDD-HHMMSS>.fit` or a Dwarf's `<object>_<exp>s<gain>_<filter>_<YYYYMMDD-HHMMSSmmm>_<temp>C.fits` (with
    `failed_` in front when the scope's own stacking rejected it). None for anything else (a stack, a .jpg)."""
    if (m := SUB_RE.match(name)):
        return m["obj"], float(m["exp"]), datetime.strptime(m["ts"], "%Y%m%d-%H%M%S")
    if (m := DWARF_SUB_RE.match(re.sub(r"^failed_", "", name, flags=re.I))) and m["ext"].lower() != "jpg":
        return (m["obj"] or "").strip(), float(m["exp"]), _dwarf_ts(m["ts"])
    return None


def night_of(ts: str | datetime, cutoff_hour: int) -> date:
    t = datetime.strptime(ts, "%Y%m%d-%H%M%S") if isinstance(ts, str) else ts
    return (t - timedelta(hours=cutoff_hour)).date()


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


@dataclass
class NightUse:
    frames: int = 0             # subs of that night in the stack
    seconds: float = 0.0
    graded_out: int = 0         # StackingWizard: dropped by the mood before registration
    skipped: int = 0            # StackingWizard: graded in, but could not be registered
    on_disk: int = 0            # StackingWizard: subs of that night (same exposures) on disk


@dataclass
class Stack:
    key: str                    # file name without extension: what config/versions.yaml and names refer to
    target: str                 # target key (folder name normalised: "NGC 7331" -> "ngc7331")
    tool: str                   # "StackingWizard" or "Siril"
    path: Path | None           # the stacked FITS, if it is still on disk
    made: datetime              # when the stack was saved
    frames: int
    seconds: float
    nights: dict[date, NightUse]
    exact: bool                 # frames per night known sub by sub (False: estimated)
    detail: str = ""
    aliases: list[str] = field(default_factory=list)    # later files holding the same stack (Siril)
    used: set[str] = field(default_factory=set)         # StackingWizard: sub file names on the canvas
    skipped: set[str] = field(default_factory=set)
    registration: dict[str, float] = field(default_factory=dict)
    rejected: str | None = None     # in a rejected/ folder: why (its <stack>_why.txt, "" if none); None if not

    @property
    def nights_used(self) -> list[date]:
        return sorted(d for d, u in self.nights.items() if u.frames)

    @property
    def label(self) -> str:
        return f"{self.frames}f" if self.tool == "StackingWizard" else f"Siril {self.frames}"

    def json(self) -> dict:
        return {
            "key": self.key, "label": self.label, "tool": self.tool, "detail": self.detail,
            "made": self.made.date().isoformat(), "file": self.path.name if self.path else None,
            "frames": self.frames, "hours": round(self.seconds / 3600, 3), "exact": self.exact,
            "aliases": self.aliases, "rejected": self.rejected,
            "nights": [{"date": d.isoformat(), "frames": u.frames, "hours": round(u.seconds / 3600, 3),
                        "graded_out": u.graded_out, "skipped": u.skipped, "on_disk": u.on_disk}
                       for d, u in sorted(self.nights.items())],
        }


@dataclass
class Sub:
    target: str
    night: date
    exp: float
    filt: str


def rejected_reason(files: list[Path], key: str) -> str | None:
    """A stack moved (with its receipt) into a folder named `rejected` stays on record but is not used:
    no image is guessed to come from it. Why is the text of `<stack>_why.txt` beside it ("" without one).
    None when none of the stack's files sits in such a folder."""
    for f in files:
        if any(x.lower() == "rejected" for x in f.parent.parts):
            why = f.parent / f"{key}_why.txt"
            return why.read_text(encoding="utf-8", errors="replace").strip() if why.is_file() else ""
    return None


def subs_index(raw: dict, cutoff_hour: int) -> dict[str, Sub]:
    """Every sub of the raw scan by file name ("Light_….fit"), whether its .fit is still there or not."""
    out = {}
    for t in raw.values():
        for (kind, stem), item in t.items.items():
            if kind == "sub" and item.exp:
                out[item.files["fit"].name if "fit" in item.files else stem + ".fit"] = Sub(t.key, night_of(item.ts, cutoff_hour), item.exp, item.filt or "")
    return out


# --- StackingWizard ---------------------------------------------------------------------------

def parse_receipt(path: Path) -> list[dict]:
    """One dict per stack the receipt saved. A run stopped by hand saves nothing and is dropped;
    a night split by exposure (`OSC 20s` then `OSC 10s`) saves two stacks under one mood line. A stack of stacks
    (`combined 6 stacks`) lays stacks instead of subs: their names are its `members`, "tonight's stack" being the
    one this receipt saved just before. `last` marks the receipt's last stack, the one the receipt is named after."""
    runs, cur = [], None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if (m := MOOD_RE.match(line)):
            cur = {"mood": m[1], "kept": int(m[2]), "of": int(m[3]), "ok": {}, "skip": set(), "anchor": None}
        elif cur is None:
            continue
        elif line.startswith("stopped by you"):
            cur = None
        elif (m := OK_RE.match(line)):
            rms = RMS_RE.search(m[2])
            cur["ok"][m[1]] = float(rms[1]) if rms else None
        elif (m := SKIP_RE.match(line)):
            cur["skip"].add(m[1])
        elif (m := ANCHOR_RE.match(line)):
            cur["anchor"] = m[1]
        elif (m := SAVED_RE.match(line)):
            info = {f: i for f in [*cur["ok"], cur["anchor"]] if f and (i := sub_info(f))}
            used = {f for f in cur["ok"] if f in info}
            exps = {info[f][1] for f in used}
            # in a split night the shared anchor "rides in its own stack" (its own exposure)
            anchor = cur["anchor"]
            if anchor in info and (not exps or info[anchor][1] in exps):
                used.add(anchor)
            before = runs[-1]["stack"] if runs and runs[-1]["receipt"] == path else None
            members = sorted({before if f == TONIGHT else f for f in [*cur["ok"], anchor]
                              if f and f not in info and (f != TONIGHT or before)})
            runs.append(dict(cur, used=used, members=members if not used else [],
                             stack=Path(m[1].replace("\\", "/")).name, receipt=path, last=False))
            cur = dict(cur, ok={}, skip=set(), anchor=None)
    if runs:
        runs[-1]["last"] = True
    return runs


def _receipt_stack(receipt: Path) -> list[Path]:
    """The stack a receipt is named after (`X_receipts.txt` beside `X.fits`): where a stack renamed together with its
    receipt is found."""
    stem = receipt.name[:-len("_receipts.txt")] if receipt.name.lower().endswith("_receipts.txt") else None
    return [receipt.with_name(stem + ext) for ext in (".fits", ".fit")] if stem else []


def _stack_file(name: str, copies: list[dict], raw_dir: Path | None) -> Path | None:
    """The stack itself: under the name its receipt saved it, next to a receipt (a copy outside the raw folder first);
    else the stack a receipt holding it last is named after (renamed, receipt and all)."""
    places = [c["receipt"].parent / name for c in copies]
    places.sort(key=lambda p: raw_dir is not None and raw_dir in p.parents)
    places += [p for c in copies if c["last"] for p in _receipt_stack(c["receipt"])]
    return next((p for p in places if p.exists()), None)


def wizard_stacks(dirs: list[Path], subs: dict[str, Sub], cutoff_hour: int, raw_dir: Path | None = None) -> list[Stack]:
    runs: dict[str, list[dict]] = defaultdict(list)
    for d in dirs:
        if d.is_dir():
            for receipt in sorted(d.rglob("*_receipts.txt")):
                for run in parse_receipt(receipt):
                    runs[run["stack"]].append(run)      # the same receipt often sits in Raw and PROCESSED

    out, by_file, combined = [], {}, []
    for name, copies in runs.items():
        run = copies[0]
        if not run["used"] and any(c["members"] for c in copies):
            combined.append((name, next(c for c in copies if c["members"]), copies))
            continue
        used, skip = run["used"], run["skip"]
        parsed = {f: i for f in used | skip if (i := sub_info(f))}
        if not any(f in parsed for f in used):
            continue
        objs = Counter(_norm(parsed[f][0]) for f in used if f in parsed)
        target = objs.most_common(1)[0][0]
        exps = {parsed[f][1] for f in used if f in parsed}

        nights: dict[date, NightUse] = defaultdict(NightUse)
        for f in used:
            if f in parsed:
                u = nights[night_of(parsed[f][2], cutoff_hour)]
                u.frames += 1
                u.seconds += parsed[f][1]
        for f, s in subs.items():
            if s.target != target or s.exp not in exps:
                continue
            u = nights[s.night]
            u.on_disk += 1
            if f in skip:
                u.skipped += 1
            elif f not in used:
                u.graded_out += 1

        path = _stack_file(name, copies, raw_dir)
        key = path.stem if path else Path(name).stem
        made = datetime.fromtimestamp((path or run["receipt"]).stat().st_mtime)
        drizzle = re.search(r"drizzle(\d+)x", name, re.I)
        manual = MANUAL_RE.match(run["mood"])
        mood = f"manual lines: {manual[1]}" if manual else f"{run['mood']} mood"
        detail = " · ".join(x for x in (f"drizzle {drizzle[1]}×" if drizzle else "", mood) if x)
        st = Stack(
            key=key, target=target, tool="StackingWizard", path=path, made=made,
            frames=sum(u.frames for u in nights.values()), seconds=sum(u.seconds for u in nights.values()),
            nights=dict(nights), exact=True, detail=detail, used=set(used), skipped=set(skip),
            registration={f: v for f, v in run["ok"].items() if v is not None and f in used},
            rejected=rejected_reason([c["receipt"] for c in copies], key),
        )
        out.append(st)
        by_file[name.lower()] = st
        if path:
            by_file[path.name.lower()] = st

    # stacks of stacks: the nights and subs of the stacks they laid together
    for name, run, copies in combined:
        parts = [by_file[m.lower()] for m in run["members"] if m.lower() in by_file]
        if not parts:
            continue
        nights = defaultdict(NightUse)
        for part in parts:
            for d, u in part.nights.items():
                if not u.frames:            # the part's other nights: what it graded out there is no one's
                    continue
                n = nights[d]
                n.frames += u.frames
                n.seconds += u.seconds
                n.graded_out += u.graded_out
                n.skipped += u.skipped
                n.on_disk = max(n.on_disk, u.on_disk)
        path = _stack_file(name, copies, raw_dir)
        key = path.stem if path else Path(name).stem
        target = Counter(p.target for p in parts).most_common(1)[0][0]
        out.append(Stack(
            key=key, target=target, tool="StackingWizard", path=path,
            made=datetime.fromtimestamp((path or run["receipt"]).stat().st_mtime),
            frames=sum(u.frames for u in nights.values()), seconds=sum(u.seconds for u in nights.values()),
            nights=dict(nights), exact=len(parts) == len(run["members"]) and all(p.exact for p in parts),
            detail=f"{len(parts)} stacks combined", used=set().union(*(p.used for p in parts)),
            skipped=set().union(*(p.skipped for p in parts)),
            registration={f: v for p in parts for f, v in p.registration.items()},
            rejected=rejected_reason([c["receipt"] for c in copies], key),
        ))
    return out


# --- Siril ------------------------------------------------------------------------------------

def _header(path: Path) -> dict | None:
    from astropy.io import fits

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            h = fits.getheader(path)
    except Exception:  # noqa: BLE001 - a damaged or foreign file is simply not a stack
        return None
    history = "".join(str(x) for x in h.get("HISTORY", []))
    m = SIRIL_STACKING_RE.search(history)
    return {"STACKCNT": h.get("STACKCNT"), "EXPTIME": h.get("EXPTIME"), "WZNSUBS": h.get("WZNSUBS"),
            "OBJECT": h.get("OBJECT"), "stacking": m[1] if m else None}


def _selected(folder: Path, seq: str) -> set[int] | None:
    """Indices selected in the sequence (and in its registered copy, when there is one)."""
    sel = None
    for name in (f"{seq}.seq", f"r_{seq}.seq"):
        p = folder / name
        if not p.exists():
            continue
        flags = {}
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split()
            if len(parts) >= 3 and parts[0] == "I":
                flags[int(parts[1])] = parts[2] == "1"
        on = {i for i, v in flags.items() if v}
        sel = on if sel is None else sel & on
    return sel


def _contributions(folder: Path, seq: str, cutoff_hour: int, seen: set[str]) -> list[tuple[str, date, int, float]] | None:
    """(object, night, frames, seconds) for every selected input of a Siril sequence, or None
    without a conversion file. Inputs that are Siril stacks themselves are followed."""
    conv = folder / f"{seq}conversion.txt"
    if not conv.exists() or seq in seen:
        return None
    seen = seen | {seq}
    selected = _selected(folder, seq)
    out = []
    for line in conv.read_text(encoding="utf-8", errors="replace").splitlines():
        m = CONVERSION_RE.match(line.strip())
        if not m or (selected is not None and int(m["i"]) not in selected):
            continue
        src = Path(m["src"].replace("\\", "/"))
        if (sub := sub_info(src.name)):
            out.append((sub[0], night_of(sub[2], cutoff_hour), 1, sub[1]))
        elif (s := ONBOARD_RE.match(src.name)):
            n = int(s["n"])
            out.append((s["obj"], night_of(s["ts"], cutoff_hour), n, n * float(s["exp"])))
        elif (s := SIRIL_MASTER_RE.match(src.name)):
            out.extend(_contributions(folder, s["seq"], cutoff_hour, seen) or [])
    return out


def siril_stacks(dirs: list[Path], cutoff_hour: int, target_of: Callable[[Path], str | None],
                 subs_per_night: dict[str, Counter]) -> list[Stack]:
    masters = []        # (path, header): every Siril stack and every later file holding one
    for d in dirs:
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*.fit*")):
            if p.suffix.lower() not in (".fit", ".fits") or "cache" in (x.lower() for x in p.parts):
                continue
            if SEQ_MEMBER_RE.search(p.name) or ONBOARD_RE.match(p.name) or "wizardstack" in p.name.lower():
                continue
            h = _header(p)
            if h and h["STACKCNT"] and not h["WZNSUBS"] and h["stacking"]:
                masters.append((p, h))

    # files of one folder with the same frame count and stacking line are one stack: the r_*stacked
    # master and what was made from it (*_preAstroWizard.fit, *_PCC_LINEAR.fit, …)
    groups: dict[tuple, list[tuple[Path, dict]]] = defaultdict(list)
    for p, h in masters:
        groups[(p.parent, int(h["STACKCNT"]), h["stacking"])].append((p, h))

    out = []
    for (folder, count, stacking), files in groups.items():
        files.sort(key=lambda ph: (not SIRIL_MASTER_RE.match(ph[0].name), ph[0].stat().st_mtime))
        path, h = files[0]
        made = datetime.fromtimestamp(min(p.stat().st_mtime for p, _ in files))
        exp = float(h["EXPTIME"] or 0)
        m = SIRIL_MASTER_RE.match(path.name)
        contrib = _contributions(folder, m["seq"], cutoff_hour, set()) if m else None

        nights: dict[date, NightUse] = defaultdict(NightUse)
        if contrib:
            target = _norm(Counter(c[0] for c in contrib).most_common(1)[0][0])
            for _, night, n, secs in contrib:
                nights[night].frames += n
                nights[night].seconds += secs
            found = sum(u.frames for u in nights.values())
            exact = found == count
            if not exact and found:         # a filter at stacking time (FWHM < …): scale the nights
                for u in nights.values():
                    u.seconds *= count / found
                    u.frames = round(u.frames * count / found)
        else:
            target = target_of(path) or _norm(str(h["OBJECT"] or ""))
            exact = False
            # no record of the inputs: share the frames out over the subs captured by then
            before = {n: k for n, k in subs_per_night.get(target, Counter()).items() if n <= made.date()}
            total = sum(before.values())
            for night, k in before.items():
                nights[night].frames = round(count * k / total)
                nights[night].seconds = count * exp * k / total

        filt = re.search(r"filter (.+)$", stacking)
        weighting = re.search(r"weighting from ([\w ]+?)(?:,|$)", stacking)
        detail = " · ".join(x for x in (
            f"weighted by {weighting[1]}" if weighting else "",
            f"filter {filt[1]}" if filt and filt[1] != "all" else "") if x)
        out.append(Stack(
            key=path.stem, target=target, tool="Siril", path=path, made=made,
            frames=count, seconds=count * exp if not contrib else sum(u.seconds for u in nights.values()),
            nights=dict(nights), exact=exact, detail=detail, aliases=[p.stem for p, _ in files[1:]],
            rejected=rejected_reason([p for p, _ in files], path.stem),
        ))
    return out


def find_stacks(raw_dir: Path, processed_dirs: list[Path], raw: dict, cutoff_hour: int,
                target_of: Callable[[Path], str | None], stacking_dir: Path | None = None) -> list[Stack]:
    """StackingWizard stacks from receipts in the raw, stacking-set and processed folders (the wizard
    saves next to the subs it stacked), Siril stacks from the processed folders."""
    subs = subs_index(raw, cutoff_hour)
    per_night: dict[str, Counter] = defaultdict(Counter)
    for x in subs.values():
        per_night[x.target][x.night] += 1
    receipt_dirs = [raw_dir, *([stacking_dir] if stacking_dir else []), *processed_dirs]
    stacks = wizard_stacks(receipt_dirs, subs, cutoff_hour, raw_dir)
    stacks += siril_stacks(processed_dirs, cutoff_hour, target_of, per_night)
    return sorted(stacks, key=lambda s: (s.target, s.made))


# --- report -----------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    from .build import _resolve, load_config
    from .scan import scan_raw

    ap = argparse.ArgumentParser(prog="python -m photonlog stacks", description=__doc__.split("\n\n")[0])
    ap.add_argument("--csv", type=Path, help="also write one row per sub and StackingWizard stack to this file")
    args = ap.parse_args(argv)

    cfg = load_config()
    raw_dir = _resolve(cfg["raw_dir"])
    cutoff = int(cfg["night_cutoff_hour"])
    raw = scan_raw(raw_dir) if raw_dir.is_dir() else {}
    stacks = find_stacks(raw_dir, [_resolve(p) for p in cfg["processed_dirs"]], raw, cutoff, lambda p: None,
                         _resolve(cfg["stacking_dir"]))
    subs = subs_index(raw, cutoff)

    rows = []
    for s in stacks:
        where = s.path.parent.name if s.path else "stack file not on disk"
        print(f"\n{s.key}   [{s.tool}{', ' + s.detail if s.detail else ''}; {where}]")
        print(f"  {s.frames} frames, {s.seconds / 3600:.2f} h of light, {len(s.nights_used)} night(s)"
              + ("" if s.exact else "  (nights estimated)") + (f"; also {', '.join(s.aliases)}" if s.aliases else ""))
        if s.rejected is not None:
            print(f"  rejected{': ' + s.rejected if s.rejected else ''}")
        if s.tool == "StackingWizard":
            print(f"  {'night':<11} {'on disk':>7} {'used':>5} {'graded out':>10} {'skipped':>7}")
        for d, u in sorted(s.nights.items()):
            if s.tool == "StackingWizard":
                print(f"  {d.isoformat():<11} {u.on_disk:>7} {u.frames:>5} {u.graded_out:>10} {u.skipped:>7}"
                      f"   ({100 * u.frames / max(u.on_disk, 1):.0f}% used)")
            else:
                print(f"  {d.isoformat():<11} {u.frames:>5} frames, {u.seconds / 3600:.2f} h")
        exps = {subs[f].exp for f in s.used if f in subs}
        for f in sorted(s.used | s.skipped | {f for f, x in subs.items() if x.target == s.target}):
            x = subs.get(f)
            if s.tool != "StackingWizard" or x is None or x.night not in s.nights or x.exp not in exps:
                continue
            state = "used" if f in s.used else "skipped" if f in s.skipped else "graded out"
            rows.append({"stack": s.key, "night": x.night.isoformat(), "file": f, "exposure_s": x.exp,
                         "filter": x.filt, "status": state, "registration_px": s.registration.get(f)})

    if args.csv:
        with args.csv.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["stack", "night", "file", "exposure_s", "filter", "status", "registration_px"])
            w.writeheader()
            w.writerows(rows)
        print(f"\nwrote {len(rows)} rows to {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

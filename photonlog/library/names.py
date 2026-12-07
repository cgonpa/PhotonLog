"""Names for processed images that say which stack they came from: <ID>[_<Nickname>]_<stack>[_<variant>]_v<N>.

    NGC7331_SuperNova_304f_v1.jpg        M45_Pleiades_487f_v2.jpg        NGC281_PacmanNebula_667f_v1_starless.jpg

ID is the catalog id without spaces, the nickname is what is left of your own name once the tool
words are taken out (FINAL, AstroWizard, RC-Astro, improved, firstNight …), the stack is its frame
count plus "f" (two stacks: 218f+304f), the variant one of starless, starsonly, labelled, zoomed or orb (the
scrying-orb video), and N counts the processing rounds of that stack in date order. Files that share
a name (the JPG, its TIFF, a plate-solved copy) are renamed together; stacks and their receipts are
never renamed.

    python -m photonlog names            the proposed names (nothing is changed)
    python -m photonlog names --apply    rename, keeping config/crops.yaml, config/versions.yaml and
                                         data/solves/ in step; logged in data/renames.csv
    python -m photonlog names --undo     put the last --apply back
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from ..core.paths import CONFIG_DIR, DATA_DIR, remap
from . import lineage

RENAMES_LOG = DATA_DIR / "renames.csv"
CROPS_PATH = CONFIG_DIR / "crops.yaml"
SOLVES_DIR = DATA_DIR / "solves"
LEADER_EXTS = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".mp4")
FOLLOWER_EXTS = (".fit", ".fits")          # plate-solved copies of a finished image; stacks are skipped below
TOOL_WORDS = {"final", "astrowizard", "rcastro", "rctools", "improved", "darker", "drizzle2x", "drizzle", "wizardstack",
              "firstnight", "secondnight", "thirdnight", "1monthafter", "gimp", "processed", "8bit",
              "16bit", "nonlinear", "linear", "moresubs", "mosaic", "scrying", "preastrowizard", "osc"}
VARIANTS = {"starless": "starless", "nostars": "starless", "labelled": "labelled", "labeled": "labelled",
            "annotations": "labelled", "annotated": "labelled", "zoomed": "zoomed", "orb": "orb", "instagram": "insta",
            "insta": "insta", "starsonly": "starsonly"}


@dataclass
class Group:
    stem: str
    files: list[Path]
    leader: Path
    target: str
    made: datetime
    stacks: list = field(default_factory=list)
    how: str = "none"
    nickname: str = ""
    variant: str = ""
    version: int = 0
    new_stem: str | None = None
    note: str = ""


def _tokens(stem: str) -> list[str]:
    return [t for t in re.split(r"[_\s]+", stem) if t]


def _classify(k: str) -> tuple[str, str]:
    """("tool" | "variant" | "keep", variant) for one lower-case word. Tool words glued to the front or back
    are taken off first, so "astrowizardannotations" is the labelled variant and "v2moresubs" a tool word."""
    if re.fullmatch(r"\d+f?|v\d+|m|ngc|ic|sh2|(m|ngc|ic|sh2)\d+", k):
        return "tool", ""
    rest, changed = k, True
    while changed and rest:
        changed = False
        for w in sorted(TOOL_WORDS, key=len, reverse=True):
            if rest.startswith(w) or rest.endswith(w):
                rest = rest[len(w):] if rest.startswith(w) else rest[: -len(w)]
                changed = True
                break
        if (m := re.match(r"v\d+", rest)):
            rest, changed = rest[m.end():], True
    if not rest:
        return "tool", ""
    if rest in VARIANTS:
        return "variant", VARIANTS[rest]
    return ("keep", "") if rest == k else ("tool", "")


def _split(stem: str, ids: set[str]) -> tuple[str, str]:
    """(nickname, variant) from a file name: the words that are neither catalog ids, tool words nor numbers."""
    nick, variant = [], ""
    for tok in _tokens(stem):
        k = re.sub(r"[^a-z0-9]", "", tok.lower())
        kind, v = ("tool", "") if k in ids else _classify(k)
        if kind == "variant":
            variant = variant or v
        elif kind == "keep":
            nick.append(tok[0].upper() + tok[1:])
    return "".join(nick), variant


def plan(log=print) -> tuple[list[Group], list[tuple[Path, Path]]]:
    """Every processed image group with its proposed name, and the copies left alone."""
    from ..core.catalog import Catalog
    from .build import _resolve, describe, load_config
    from .platesolve import load as load_solution
    from .scan import match_target, norm, scan_raw
    from .stacks import find_stacks

    cfg = load_config()
    raw_dir = _resolve(cfg["raw_dir"])
    raw = scan_raw(raw_dir) if raw_dir.is_dir() else {}
    try:
        catalog = Catalog()
    except Exception:  # noqa: BLE001
        catalog = None
    infos = {k: describe(t, catalog, cfg["targets"]) for k, t in raw.items()}
    names = sorted({(norm(n), k) for k, i in infos.items() for n in (i["name"], i["id"], *i["aliases"]) if norm(n)},
                   key=lambda nk: -len(nk[0]))
    keys = set(infos)
    processed = [_resolve(d) for d in cfg["processed_dirs"]]
    stacks = find_stacks(raw_dir, processed, raw, int(cfg["night_cutoff_hour"]),
                         lambda p: match_target(p.stem, keys, names) or match_target(p.parent.name, keys, names),
                         _resolve(cfg["stacking_dir"]))
    protected = {s.key.lower() for s in stacks} | {a.lower() for s in stacks for a in s.aliases}
    confirmed = lineage.load()

    by_stem: dict[str, list[Path]] = defaultdict(list)
    for root in processed:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d.lower() != "cache" and not d.startswith(".")]
            for fn in filenames:
                p = Path(dirpath) / fn
                if p.suffix.lower() in LEADER_EXTS + FOLLOWER_EXTS and "_thn." not in fn.lower():
                    by_stem[p.stem.lower()].append(p)

    groups = []
    for stem, files in by_stem.items():
        leaders = sorted((p for p in files if p.suffix.lower() in LEADER_EXTS),
                         key=lambda p: LEADER_EXTS.index(p.suffix.lower()))
        if not leaders or stem in protected or stem.startswith(("stacked_", "light_")):
            continue
        lead = leaders[0]
        key = match_target(lead.stem, keys, names)
        for folder in reversed(lead.parent.parts):
            key = key or match_target(folder, keys, names)
        if key is None:
            continue
        g = Group(lead.stem, sorted(files), lead, key, datetime.fromtimestamp(lead.stat().st_mtime))
        ids = {norm(infos[key]["id"])}         # the common name (Pleiades, Heart Nebula) stays as the nickname
        g.nickname, g.variant = _split(lead.stem, ids)
        if lead.suffix.lower() == ".mp4":
            g.variant = "orb"
        g.stacks, g.how = lineage.resolve(lead, g.made, [s for s in stacks if s.target == key], confirmed)
        groups.append(g)

    # copies with identical bytes keep their names: the kept one is renamed, the others listed
    images = [g.leader for g in groups if g.leader.suffix.lower() in (".jpg", ".jpeg", ".png")]
    dups = lineage.duplicates(images, prefer=lambda q: (load_solution(q) is None, q.stat().st_mtime))
    copies = {c: kept for kept, cs in dups.items() for c in cs}
    left_alone = [(c, kept) for c, kept in copies.items()]
    groups = [g for g in groups if g.leader not in copies]

    # version numbers: processing rounds of one stack in date order; a variant takes its base's number
    stack_id = lambda g: "+".join(f"{s.frames}f" for s in g.stacks)      # noqa: E731
    rounds: dict[tuple, list[Group]] = defaultdict(list)
    for g in groups:
        if not g.variant:
            rounds[(g.target, stack_id(g))].append(g)
    for rs in rounds.values():
        for i, g in enumerate(sorted(rs, key=lambda g: g.made), 1):
            g.version = i
    for g in groups:
        if g.variant:
            bases = sorted(rounds.get((g.target, stack_id(g)), []), key=lambda b: b.made)
            before = [b for b in bases if b.made <= g.made]
            base = (before[-1] if before else bases[0]) if bases else None
            g.version = base.version if base else 1
            g.nickname = g.nickname or (base.nickname if base else "")

    for g in groups:
        tid = re.sub(r"\s+", "", infos[g.target]["id"])
        parts = [tid, g.nickname, stack_id(g), g.variant, f"v{g.version}"]
        if g.variant:       # the variant goes after the version: M31_640f_v3_starless sorts next to M31_640f_v3
            parts = [tid, g.nickname, stack_id(g), f"v{g.version}", g.variant]
        g.new_stem = "_".join(x for x in parts if x)
        if g.how == "guess":
            g.note = "stack guessed"
        elif not g.stacks:
            g.note = "no stack known"

    # two groups may land on one name (two exports of one round): number them apart
    taken: dict[tuple[Path, str], Group] = {}
    for g in sorted(groups, key=lambda g: g.made):
        new = g.new_stem
        n = 2
        while any((f.parent, (new + f.suffix).lower()) in taken for f in g.files):
            new = f"{g.new_stem}-{n}"
            n += 1
        g.new_stem = new
        for f in g.files:
            taken[(f.parent, (new + f.suffix).lower())] = g
    return sorted(groups, key=lambda g: (g.target, g.made)), left_alone


def _renames(groups: list[Group]) -> list[tuple[Path, Path]]:
    return [(f, f.with_name(g.new_stem + f.suffix)) for g in groups if g.new_stem and g.new_stem != g.stem
            for f in g.files]


def _keep_in_step(pairs: list[tuple[Path, Path]]) -> None:
    """After renaming files: their plate solves, crop frames and confirmed stacks follow."""
    names = {old.name: new.name for old, new in pairs}
    for old, new in pairs:
        sol = SOLVES_DIR / f"{old.name}.json"
        if sol.exists():
            data = json.loads(sol.read_text(encoding="utf-8"))
            if isinstance(data.get("image"), str) and data["image"].endswith(old.name):
                data["image"] = data["image"][: -len(old.name)] + new.name
            (SOLVES_DIR / f"{new.name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n",
                                                         encoding="utf-8", newline="\n")   # as platesolve.save writes it
            sol.unlink()
    if CROPS_PATH.exists():
        text = CROPS_PATH.read_bytes().decode("utf-8")       # bytes: keep the file's own line endings
        for o, n in names.items():
            text = re.sub(rf"(?<=[/\\]){re.escape(o)}(?=\s*$)", n, text, flags=re.M)
        CROPS_PATH.write_bytes(text.encode("utf-8"))
    chosen = lineage.load()
    if any(o in chosen for o in names):
        lineage.save({names.get(k, k): v for k, v in chosen.items()})


def apply(groups: list[Group], log=print) -> int:
    pairs = _renames(groups)
    clash = [new for _, new in pairs if new.exists()]
    if clash:
        raise FileExistsError(f"{len(clash)} new name(s) already taken, e.g. {clash[0]}; nothing renamed")
    batch = datetime.now().isoformat(timespec="seconds")
    done = []
    try:
        for old, new in pairs:
            old.rename(new)
            done.append((old, new))
    finally:
        new_log = not RENAMES_LOG.exists()
        with RENAMES_LOG.open("a", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            if new_log:
                w.writerow(["batch", "folder", "old", "new"])
            for old, new in done:
                w.writerow([batch, str(old.parent), old.name, new.name])
        _keep_in_step(done)
    log(f"renamed {len(done)} files (logged in {RENAMES_LOG.name}; --undo puts them back)")
    return len(done)


def undo(log=print) -> int:
    if not RENAMES_LOG.exists():
        log("nothing to undo")
        return 0
    rows = list(csv.DictReader(RENAMES_LOG.open(encoding="utf-8")))
    if not rows:
        log("nothing to undo")
        return 0
    last = rows[-1]["batch"]
    back = [(Path(remap(r["folder"])) / r["new"], Path(remap(r["folder"])) / r["old"]) for r in rows if r["batch"] == last]
    done = []
    for cur, old in back:
        if cur.exists() and not old.exists():
            cur.rename(old)
            done.append((cur, old))
    _keep_in_step(done)
    keep = [r for r in rows if r["batch"] != last]
    with RENAMES_LOG.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["batch", "folder", "old", "new"])
        w.writeheader()
        w.writerows(keep)
    log(f"put back {len(done)} of {len(back)} files renamed on {last}")
    return len(done)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m photonlog names", description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="rename the files (otherwise only list the names)")
    ap.add_argument("--undo", action="store_true", help="put the last --apply back")
    args = ap.parse_args(argv)
    if args.undo:
        undo()
        return 0
    groups, left_alone = plan()
    current = None
    for g in groups:
        if g.target != current:
            current = g.target
            print(f"\n{g.target}")
        same = g.new_stem == g.stem
        exts = "/".join(sorted({f.suffix.lower().lstrip('.') for f in g.files}))
        print(f"  {g.stem:<58} {'(unchanged)' if same else '-> ' + g.new_stem}  [{exts}]"
              + (f"  ({g.note})" if g.note else ""))
    for c, kept in left_alone:
        print(f"\n  {c.name}: same bytes as {kept.name}; not renamed (delete it if you don't need it)")
    pairs = _renames(groups)
    if args.apply:
        apply(groups)
    else:
        print(f"\n{len(pairs)} files would be renamed. Nothing changed; run with --apply to rename.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

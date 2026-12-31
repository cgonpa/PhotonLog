"""Stacking sets: a folder of hard links to the subs of chosen nights, to point StackingWizard at.

The wizard stacks a whole folder. To stack only some nights of a target (the two NGC 7331 nights
that sit in different folders, or one night out of five), make a folder that holds just those subs
as hard links: no extra disk space, Raw_Seestar untouched, and the wizard's cache, sketch, stack and
receipt land in the set's folder instead of the raw one. The scan reads receipts there as well, so
the new stack shows up with its frames and nights like any other.

    python -m photonlog stackset NGC7331                                  every night of the target
    python -m photonlog stackset NGC7331 --nights 2026-09-11 2026-10-12
    python -m photonlog stackset NGC7331 --exposure 20 --dry-run          only list what would be linked
    python -m photonlog stackset --list                                   the sets and what is in them
    python -m photonlog stackset --remove "NGC 7331_2026-09-11+2026-10-12"

--remove deletes only the files that are hard links to a sub still in Raw_Seestar, and refuses while
the set holds a stack or a receipt (move them to PROCESSED first). Anything else in the folder (the
wizard's sketch, a cache left by a crash) is left there and listed; the folder goes once it is empty.

Hard links need stacking_dir on the same drive as Raw_Seestar, and most network shares (SMB) don't allow them.
stacking_links in config/library.yaml says what a set holds instead: hard (the default), symlink (links that
point at the subs: no extra space, but Windows needs Developer Mode for them) or copy (copies of the subs: works
anywhere, takes their space). --remove deletes a symlink only when it points at a sub in Raw_Seestar, and a copy
only when its bytes are the same as the sub's, which stays where it is.
"""

from __future__ import annotations

import argparse
import errno
import filecmp
import os
import shutil
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .scan import RawTarget, norm
from .stacks import SUB_RE, night_of


class StackSetError(Exception):
    pass


LINKS = ("hard", "symlink", "copy")      # stacking_links in library.yaml: what a set holds of each sub
# what a failed hard link says when the folder can't hold one there (another drive, a network share)
_NO_LINK = {errno.EXDEV, errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EACCES, errno.EMLINK}


def _place(src: Path, dst: Path, links: str) -> None:
    """Put the sub into the set: a hard link, a symbolic link to it, or a copy (to a temporary name first, so a
    copy cut short is never taken for a whole sub)."""
    if links == "symlink":
        os.symlink(src, dst)
    elif links == "copy":
        part = dst.with_name(dst.name + ".part")
        shutil.copy2(src, part)
        part.replace(dst)
    else:
        os.link(src, dst)


def _same_sub(p: Path, orig: Path, deep: bool = False) -> bool:
    """Whether p, in a set, is the sub orig: a hard or symbolic link to it, or a copy of it (same size; with deep,
    the same bytes too)."""
    if not orig.exists():
        return False
    if os.path.samefile(p, orig):
        return True
    if p.is_symlink():                   # a symlink to something else: not ours
        return False
    if p.stat().st_size != orig.stat().st_size:
        return False
    return filecmp.cmp(p, orig, shallow=False) if deep else True


def set_name(t: RawTarget, nights: list[date]) -> str:
    """'NGC 7331_2026-09-11+2026-10-12'; more than three nights: 'M 33_2026-09-11_to_2026-09-22_3 nights'."""
    when = "+".join(n.isoformat() for n in nights) if len(nights) <= 3 else \
        f"{nights[0].isoformat()}_to_{nights[-1].isoformat()}_{len(nights)} nights"
    return f"{t.folder}{'_mosaic' if t.mosaic else ''}_{when}"


def make_set(raw: dict[str, RawTarget], target: str, nights: list[date] | None, cutoff_hour: int, dest_root: Path,
             exposure: float | None = None, dry_run: bool = False, log=print, links: str = "hard") -> dict:
    if links not in LINKS:
        raise StackSetError(f"stacking_links in config/library.yaml is '{links}'; it can be {', '.join(LINKS)}.")
    t = raw.get(norm(target))
    if t is None:
        raise StackSetError(f"No subs of '{target}' in the raw folder. Known: {', '.join(x.folder for x in raw.values())}")
    subs = [i for i in t.items.values() if i.kind == "sub" and "fit" in i.files and (exposure is None or i.exp == exposure)]
    have = sorted({night_of(i.ts, cutoff_hour) for i in subs})
    want = sorted(set(nights)) if nights else have
    missing = [n for n in want if n not in have]
    if missing:
        raise StackSetError(f"No subs of {t.folder} on {', '.join(n.isoformat() for n in missing)}. "
                            f"Nights with subs: {', '.join(n.isoformat() for n in have)}")
    picked = sorted((i for i in subs if night_of(i.ts, cutoff_hour) in want), key=lambda i: i.ts)
    folder = dest_root / set_name(t, want)
    per_night: dict[str, int] = {}
    for i in picked:
        k = night_of(i.ts, cutoff_hour).isoformat()
        per_night[k] = per_night.get(k, 0) + 1

    linked = existing = 0
    if not dry_run:
        folder.mkdir(parents=True, exist_ok=True)
        for i in picked:
            src = i.files["fit"]
            dst = folder / src.name
            if dst.exists():
                existing += 1
                continue
            try:
                _place(src, dst, links)
            except OSError as e:
                if links == "hard" and e.errno in _NO_LINK:
                    raise StackSetError(
                        f"Could not hard-link {src.name} into {folder}: {e.strerror or e}. Hard links only work on the "
                        "same drive as Raw_Seestar, and most network shares (SMB) don't allow them. Set stacking_dir in "
                        "config/library.yaml to a folder on that drive, or set stacking_links to symlink or copy.") from e
                raise StackSetError(f"Could not {'copy' if links == 'copy' else 'link'} {src.name} into {folder}: "
                                    f"{e.strerror or e} (stacking_links: {links}).") from e
            linked += 1
    exps = sorted({i.exp for i in picked})
    verb = ("would copy" if dry_run else "copied") if links == "copy" else ("would link" if dry_run else "linked")
    log(f"{verb} {len(picked) - existing} subs"
        + (f" ({existing} were already there)" if existing else "") + f" into {folder}")
    for n, k in per_night.items():
        log(f"  {n}: {k} subs")
    if len(exps) > 1:
        log(f"  mixed exposures: {', '.join(f'{e:g} s' for e in exps)}. The wizard drizzles them onto one canvas; "
            f"a plain stack splits them by length. --exposure keeps one.")
    return {"folder": str(folder), "subs": len(picked), "linked": linked, "existing": existing,
            "nights": per_night, "exposures": exps, "dry_run": dry_run}


# --- what is in a set, and removing it ----------------------------------------------------------

def _is_stack_or_receipt(p: Path) -> bool:
    n = p.name.lower()
    return n.endswith("_receipts.txt") or "wizardstack" in n or p.suffix.lower() == ".fits"


@dataclass
class SetInfo:
    folder: Path
    target: str | None = None                                   # target key, from the linked subs
    links: list[Path] = field(default_factory=list)             # links to (or copies of) a sub still in Raw_Seestar
    nights: dict[date, int] = field(default_factory=dict)       # linked subs per night
    keep: list[Path] = field(default_factory=list)              # stacks and receipts: move them out first
    other: list[Path] = field(default_factory=list)             # anything else: never deleted by remove

    def json(self) -> dict:
        return {"name": self.folder.name, "folder": str(self.folder), "links": len(self.links),
                "nights": [{"date": d.isoformat(), "subs": k} for d, k in sorted(self.nights.items())],
                "keep": [p.name for p in self.keep], "other": [p.name + ("/" if p.is_dir() else "") for p in self.other]}


def raw_fits(raw: dict[str, RawTarget]) -> dict[str, tuple[str, Path]]:
    """Sub file name -> (target key, its .fit in Raw_Seestar)."""
    return {item.files["fit"].name: (t.key, item.files["fit"])
            for t in raw.values() for (kind, _), item in t.items.items() if kind == "sub" and "fit" in item.files}


def inspect_set(folder: Path, originals: dict[str, tuple[str, Path]], cutoff_hour: int) -> SetInfo:
    info = SetInfo(folder)
    targets: dict[str, int] = {}
    for p in sorted(folder.iterdir()):
        if p.is_dir():
            info.other.append(p)
        elif _is_stack_or_receipt(p):
            info.keep.append(p)
        elif (orig := originals.get(p.name)) and _same_sub(p, orig[1]):
            info.links.append(p)
            targets[orig[0]] = targets.get(orig[0], 0) + 1
            if (m := SUB_RE.match(p.name)):
                n = night_of(m["ts"], cutoff_hour)
                info.nights[n] = info.nights.get(n, 0) + 1
        else:
            info.other.append(p)      # not a link to (or copy of) a Raw_Seestar sub: maybe the only copy, never deleted
    info.target = max(targets, key=targets.get) if targets else None
    return info


def list_sets(dest_root: Path, raw: dict[str, RawTarget], cutoff_hour: int) -> list[SetInfo]:
    if not dest_root.is_dir():
        return []
    originals = raw_fits(raw)
    return [inspect_set(d, originals, cutoff_hour) for d in sorted(dest_root.iterdir()) if d.is_dir()]


def remove_set(folder: str | Path, dest_root: Path, raw: dict[str, RawTarget], cutoff_hour: int, log=print) -> dict:
    """Delete a set's links to Raw_Seestar subs. Refuses while a stack or receipt is inside."""
    root = dest_root.resolve()
    path = Path(folder)
    path = (path if path.is_absolute() else root / path).resolve()
    if path.parent != root or not path.is_dir():
        raise StackSetError(f"Not a stacking set: {path}. Sets are the folders directly inside {root}.")
    info = inspect_set(path, raw_fits(raw), cutoff_hour)
    if info.keep:
        raise StackSetError(f"{path.name} still holds {', '.join(p.name for p in info.keep)}. Move the stack and its "
                            f"receipt to PROCESSED (together) first; then the set can go.")
    originals = raw_fits(raw)
    removed, changed = 0, []
    for p in info.links:
        orig = originals[p.name][1]
        if _same_sub(p, orig, deep=True):     # checked again right before deleting, a copy byte for byte
            p.unlink()
            removed += 1
        else:
            changed.append(p)                 # a copy that is no longer the sub: maybe edited, so kept
    gone = not any(path.iterdir())
    if gone:
        path.rmdir()
    left = [p.name + ("/" if p.is_dir() else "") for p in info.other + changed]
    log(f"removed {removed} links from {path.name}" + ("; the folder is gone" if gone else
        f"; left in the folder (not links to Raw_Seestar subs, so not touched): {', '.join(left)}"))
    return {"name": path.name, "removed": removed, "folder_removed": gone, "left": left}


def main(argv: list[str] | None = None) -> int:
    from .build import _resolve, load_config
    from .scan import scan_raw

    ap = argparse.ArgumentParser(prog="python -m photonlog stackset", description=__doc__.split("\n\n")[0])
    ap.add_argument("target", nargs="?", help="target as in the raw folder: NGC7331, 'M 45', IC1805 …")
    ap.add_argument("--nights", nargs="+", type=date.fromisoformat, help="evening dates, YYYY-MM-DD (default: all)")
    ap.add_argument("--exposure", type=float, help="only subs of this length in seconds")
    ap.add_argument("--dry-run", action="store_true", help="only list what would be linked")
    ap.add_argument("--list", action="store_true", help="list the stacking sets and what is in them")
    ap.add_argument("--remove", metavar="SET", help="delete a set's links (folder name inside stacking_dir)")
    args = ap.parse_args(argv)

    cfg = load_config()
    raw_dir = _resolve(cfg["raw_dir"])
    raw = scan_raw(raw_dir) if raw_dir.is_dir() else {}
    cutoff, root = int(cfg["night_cutoff_hour"]), _resolve(cfg["stacking_dir"])
    try:
        if args.list:
            sets = list_sets(root, raw, cutoff)
            for s in sets:
                nights = ", ".join(f"{d.isoformat()} ({k})" for d, k in sorted(s.nights.items()))
                print(f"{s.folder.name}: {len(s.links)} links{' · ' + nights if nights else ''}")
                if s.keep:
                    print(f"  holds {', '.join(p.name for p in s.keep)}: move them to PROCESSED before removing")
                if s.other:
                    print(f"  also: {', '.join(p.name for p in s.other)}")
            if not sets:
                print(f"no stacking sets in {root}")
        elif args.remove:
            remove_set(args.remove, root, raw, cutoff)
        elif args.target:
            make_set(raw, args.target, args.nights, cutoff, root, args.exposure, args.dry_run,
                     links=str(cfg.get("stacking_links") or "hard"))
        else:
            ap.error("give a target to make a set, or --list / --remove SET")
    except StackSetError as e:
        print(e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Which stack each processed image was made from, and which images are the same file twice.

In this order:

1. config/versions.yaml, by file name: for an image whose name can't say it (edit it by hand);
2. a stack named in the file name: the stack's own name at its start (M33_preAstroWizard_v2_labelled),
   or `_304f` for the target's stack of 304 frames, `218f+304f` for two stacks;
3. a guess: the target's newest stack saved before the image was. Shown as a guess on the page.

Images with identical bytes are one version: the copy that was plate-solved (else the oldest) is kept
and the others are listed as other names of it.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from pathlib import Path

import yaml

from ..core.paths import CONFIG_DIR
from .stacks import Stack

VERSIONS_PATH = CONFIG_DIR / "versions.yaml"
FRAMES_TOKEN_RE = re.compile(r"^(\d+)f$", re.I)
HEADER = """\
# Which stack each processed image was made from, by file name. The scan reads this first; for
# an image not listed here it takes the stacks named in the file name (…_304f…, 218f+304f), and
# otherwise guesses the target's newest stack saved before the image (shown as a guess on the page).
#
# A value is a stack's file name without extension (r_M33_stacked, NGC_7331_drizzle2x_wizardstack_304f,
# or a later file of the same Siril stack such as M33_preAstroWizard), several of them joined with
# " + ", or "none" when the image doesn't come from a stack you still have.
# List them with: python -m photonlog stacks
"""


def load(path: Path = VERSIONS_PATH) -> dict[str, str]:
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {str(k): str(v) for k, v in raw.items() if v is not None}


def save(entries: dict[str, str], path: Path = VERSIONS_PATH) -> None:
    body = yaml.safe_dump(dict(sorted(entries.items(), key=lambda kv: kv[0].lower())), allow_unicode=True,
                          sort_keys=False, default_flow_style=False)
    path.write_text(HEADER + "\n" + body, encoding="utf-8", newline="\n")


def _by_name(stacks: list[Stack], name: str) -> Stack | None:
    n = name.strip().lower()
    return next((s for s in stacks if s.key.lower() == n or n in (a.lower() for a in s.aliases)), None)


def resolve(image: Path, made, stacks: list[Stack], confirmed: dict[str, str]) -> tuple[list[Stack], str]:
    """(stacks, how) for one processed image of a target; how is "confirmed", "name", "guess" or "none"."""
    if (choice := confirmed.get(image.name)):
        if choice.strip().lower() == "none":
            return [], "none"
        found = [_by_name(stacks, part) for part in choice.split("+")]
        if all(found):
            return found, "confirmed"
    stem = image.stem.lower()
    named = [(len(n), s) for s in stacks for n in (s.key, *s.aliases)
             if stem == n.lower() or stem.startswith(n.lower() + "_")]
    if named:       # the longest name wins: M33_preAstroWizard_v2_labelled is M33_preAstroWizard_v2's
        return [max(named, key=lambda ns: ns[0])[1]], "name"
    tokens = [int(m[1]) for tok in re.split(r"[_+\s-]+", image.stem) if (m := FRAMES_TOKEN_RE.match(tok))]
    if tokens:
        picked = []
        for n in tokens:
            same = ([s for s in stacks if s.frames == n and s.rejected is None]
                    or [s for s in stacks if s.frames == n])
            earlier = [s for s in same if s.made <= made] or same
            if not earlier:
                break
            picked.append(max(earlier, key=lambda s: s.made))
        else:
            return picked, "name"
    earlier = [s for s in stacks if s.made <= made and s.rejected is None]     # never guess a rejected one
    if earlier:
        return [max(earlier, key=lambda s: s.made)], "guess"
    return [], "none"


def _digest(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def duplicates(paths: list[Path], prefer) -> dict[Path, list[Path]]:
    """kept image -> the other names of the same bytes. `prefer(path)` sorts the copy to keep first."""
    by_size: dict[int, list[Path]] = defaultdict(list)
    for p in paths:
        by_size[p.stat().st_size].append(p)
    out = {}
    for same_size in by_size.values():
        if len(same_size) < 2:
            continue
        by_hash: dict[str, list[Path]] = defaultdict(list)
        for p in same_size:
            by_hash[_digest(p)].append(p)
        for group in by_hash.values():
            if len(group) > 1:
                group.sort(key=prefer)
                out[group[0]] = group[1:]
    return out

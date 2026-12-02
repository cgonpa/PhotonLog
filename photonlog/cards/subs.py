"""The subs of the card's night, for the ticks under the altitude curve.

The library build writes each night's subs into cache/data.json (session["subs"], see
library/build.py _sub_marks): their mid-exposure times and how the night's main StackingWizard stack
treated each one. A card tells the story of the stack its photo came from, so that stack is preferred:

- a StackingWizard stack: its own receipt (the night's main one is already in data.json; another one is
  read from the raw and stacking folders, a second or so);
- a Siril stack that took every sub of the night: all used;
- anything else (a Siril stack of some of them, an image without a known stack): the night's main
  StackingWizard stack, named in the legend so the counts aren't taken for the photo's.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo
from pathlib import Path

from ..core.paths import CACHE_DIR
from .session import Session

DATA_PATH = CACHE_DIR / "data.json"


@dataclass(frozen=True)
class SubMarks:
    times: list[datetime]       # mid-exposure, local and tz-aware
    use: str                    # one letter per sub: u used, g graded out, s skipped, - not offered
    stack: str | None = None    # the stack the marks are of, when it is not the photo's own

    def count(self, c: str) -> int:
        return self.use.count(c)

    def legend(self, lang: str = "en") -> tuple[list[tuple[str, str]], str | None]:
        """([(letter, '218 used'), (letter, '107 graded out'), …], 'in 218f' or None)."""
        from .i18n import gl

        keys = {"u": "subs_used", "g": "subs_graded", "s": "subs_skipped"}
        items = [(c, gl(k, lang, n=f"{self.count(c):,}")) for c, k in keys.items() if self.count(c)]
        if not items:                   # no StackingWizard stack that night: just the subs
            items = [("-", gl("subs_all", lang, n=f"{len(self.use):,}"))]
        return items, gl("subs_in", lang, stack=self.stack) if self.stack else None


def _rescan(owner: str, night, stack_key: str) -> dict | None:
    """_sub_marks of one night against one StackingWizard stack, from a fresh scan of the folders."""
    from ..library.build import _resolve, _sub_marks, load_config
    from ..library.scan import nights_for, scan_raw
    from ..library.stacks import subs_index, wizard_stacks

    cfg = load_config()
    raw_dir, cutoff = _resolve(cfg["raw_dir"]), int(cfg["night_cutoff_hour"])
    raw = scan_raw(raw_dir) if raw_dir.is_dir() else {}
    if owner not in raw:
        return None
    n = next((n for n in nights_for(raw[owner], cutoff) if n.night == night), None)
    dirs = [raw_dir, _resolve(cfg["stacking_dir"]), *(_resolve(d) for d in cfg["processed_dirs"])]
    st = next((s for s in wizard_stacks(dirs, subs_index(raw, cutoff), cutoff, raw_dir) if s.key == stack_key), None)
    return _sub_marks(n, [st]) if n and st else None


def _version(data: dict, photo: Path) -> tuple[dict, dict] | None:
    """(owner target, version) of the card's photo: the target whose nights and stacks these are."""
    hits = [(t, v) for t in data["targets"] for v in t["versions"]
            if v["file"] == photo.name and (not v.get("path") or Path(v["path"]).name == photo.name)]
    hits.sort(key=lambda tv: bool(tv[0].get("crop")))       # the image's own target before its crops
    if not hits:
        return None
    t, v = hits[0]
    if t.get("crop"):
        t = next((x for x in data["targets"] if x["key"] == t["crop"]["parent"]), t)
    return t, v


def night_subs(session: Session, tz: tzinfo, log=None) -> SubMarks | None:
    """The marks of the card's night, or None (no library scan, a photo it doesn't know, no subs that night)."""
    try:
        data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
        found = _version(data, session.resolve_photo())
    except (OSError, ValueError, KeyError):
        return None
    if found is None:
        return None
    owner, v = found
    day = session.date.isoformat()
    row = next((s for s in data["sessions"] if s["target"] == owner["key"] and s["date"] == day), None)
    subs = (row or {}).get("subs")
    if not subs or not subs.get("t"):
        return None

    # the photo's stack that holds the most subs of this night
    stacks = {s["key"]: s for s in owner.get("stacks") or []}
    mine = []
    for k in ((v.get("stack") or {}).get("keys") or []):
        st = stacks.get(k)
        n = next((x for x in (st or {}).get("nights", []) if x["date"] == day and x["frames"]), None)
        if n:
            mine.append((n["frames"], st))
    frames, st = max(mine, key=lambda fs: fs[0]) if mine else (0, None)

    use, other = subs["use"], subs.get("stack")         # the night's main StackingWizard stack, named
    if st and st["key"] == subs.get("stack_key"):
        other = None
    elif st and st["tool"] == "StackingWizard":
        try:
            fresh = _rescan(owner["key"], session.date, st["key"])
        except Exception as e:  # noqa: BLE001 - the ticks are a nicety; fall back to the night's main stack
            fresh = None
            if log:
                log(f"subs: could not read the {st['label']} stack ({e})")
        if fresh and len(fresh["use"]) == len(subs["t"]):
            use, other = fresh["use"], None
    elif st and st.get("exact") and frames >= len(subs["t"]):
        use, other = "u" * len(subs["t"]), None       # a Siril stack of every sub of the night
    midnight = datetime.combine(session.date, datetime.min.time())
    times = [(midnight + timedelta(seconds=t)).replace(tzinfo=tz) for t in subs["t"]]
    return SubMarks(times=times, use=use, stack=other)

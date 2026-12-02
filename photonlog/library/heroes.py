"""Which picture stands for a target: on its card, in the Universe view, and beside the sky survey.

By default the newest processed image (by when it was made), else the largest onboard stack. The ★ on
a version in the target window picks another one; config/heroes.yaml keeps that pick, by file name.
"""

from __future__ import annotations

import threading
from pathlib import Path

import yaml

from ..core.paths import CONFIG_DIR
from .scan import norm

HEROES_PATH = CONFIG_DIR / "heroes.yaml"
HEADER = """\
# The picture that stands for a target (its card, the Universe view, the sky-survey comparison), by
# file name. The ★ on a version in the target window writes this; you can edit it by hand too (then
# press Rescan). A target not listed here shows its newest processed image.
"""

_lock = threading.Lock()


def load(path: Path = HEROES_PATH) -> dict[str, str]:
    """Target name as written in the file -> the image's file name."""
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {str(k): str(v) for k, v in raw.items() if v}


def chosen(entries: dict[str, str], target: dict) -> str | None:
    """The file picked for a target, matched like folder names ("NGC 7331", "ngc7331", "NGC_7331")."""
    keys = {target["key"], norm(target.get("id") or ""), norm(target.get("name") or "")} - {""}
    return next((f for name, f in entries.items() if norm(name) in keys), None)


def pick(versions: list[dict], file: str | None) -> tuple[dict | None, bool]:
    """(the hero version, whether it was picked): the picked file while it is still there, else the
    newest processed image, else the onboard stack with the most frames."""
    if file and (v := next((v for v in versions if v.get("file") == file and v.get("card")), None)):
        return v, True
    newest = max((v for v in versions if v["kind"] == "final"), key=lambda v: v["made"], default=None)
    return newest or (max(versions, key=lambda v: (v["frames"] or 0, v["date"])) if versions else None), False


def hero_json(versions: list[dict], file: str | None) -> dict | None:
    v, picked = pick(versions, file)
    return {"card": v["card"], "large": v["large"], "file": v["file"], "picked": picked} if v else None


def save(target_name: str, file: str | None, path: Path = HEROES_PATH) -> None:
    """Set one target's pick (None goes back to the newest), keeping the others as they are."""
    with _lock:
        entries = load(path)
        for k in [k for k in entries if norm(k) == norm(target_name)]:
            del entries[k]
        if file:
            entries[target_name] = file
        body = yaml.safe_dump(dict(sorted(entries.items(), key=lambda kv: kv[0].lower())), allow_unicode=True,
                              sort_keys=False, default_flow_style=False) if entries else ""
        path.write_text(HEADER + "\n" + body, encoding="utf-8", newline="\n")

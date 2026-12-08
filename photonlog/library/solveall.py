"""Plate-solve every image that isn't yet, in one go (the *Solve all* button next to Rescan).

The version slider lines two images up through their plate solves, so each processed image, onboard stack and
photo of a target is wanted solved. A processed image is solved as its own Solve button does it (it may find the
target's frame and the crops of the frame); a stack or a photo only gets its solution, kept in data/solves/ like
the others, so nothing else on the page changes with it. Siril solves one at a time, a few seconds each; the page
asks how far it got. When it ends the library is scanned again, so the images show as solved.
"""

from __future__ import annotations

import json
import threading
import time
import traceback

from . import crops, platesolve
from .build import CACHE_DIR, DATA_PATH, load_config

KINDS = ("final", "stack", "photo")
FAILED_PATH = CACHE_DIR / "solve_failed.json"       # {image: its modified time}: Siril couldn't solve it, don't offer it again
_lock = threading.Lock()
_state: dict = {"running": False}


def _failed() -> dict[str, float]:
    try:
        return json.loads(FAILED_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _modified(path: str) -> float | None:
    try:
        return crops._frame_path(path).stat().st_mtime
    except OSError:
        return None


def pending(data: dict | None = None) -> list[dict]:
    """The images of the targets (not their crops) that have no plate solution yet and a sky position to start
    from (the Moon and the Sun have none), except those Siril already failed on while they are as they were."""
    data = data or json.loads(DATA_PATH.read_text(encoding="utf-8"))
    failed = _failed()
    out = []
    for t in data["targets"]:
        if t.get("crop") or t.get("ra") is None or t.get("dec") is None or t.get("category") == "Solar System":
            continue
        for v in t["versions"]:
            path = v.get("path") or v.get("image")
            if v["kind"] in KINDS and path and v.get("solved") is False and failed.get(path) != _modified(path):
                out.append({"key": t["key"], "file": v["file"], "path": path, "kind": v["kind"], "ra": t["ra"],
                            "dec": t["dec"], "target": t.get("catalog_id") or t["id"],
                            "telescope": platesolve.target_telescope(data, t["key"])})
    return out


def _remember(path: str) -> None:
    failed = _failed()
    failed[path] = _modified(path)
    FAILED_PATH.write_text(json.dumps(failed, indent=1), encoding="utf-8")


def status() -> dict:
    with _lock:
        return dict(_state, failed=list(_state.get("failed", [])))


def start(finish=None) -> dict:
    """Solve what is pending in a thread of its own; finish() runs after it (the rescan)."""
    with _lock:
        if _state.get("running"):
            raise ValueError("Plate solving is already going on.")
        items = pending()
        if not items:
            raise ValueError("Every image is plate-solved already.")
        _state.clear()
        _state.update(running=True, id=time.time(), total=len(items), done=0, current=None, failed=[], error=None,
                      phase="Solving")
    threading.Thread(target=_run, args=(items, finish), name="solve-all", daemon=True).start()
    return status()


def _run(items: list[dict], finish) -> None:
    cfg = load_config()
    siril = crops._siril(cfg)
    try:
        for it in items:
            with _lock:
                _state["current"] = it["file"]
            try:
                if it["kind"] == "final":
                    crops.solve_frame(it["key"], it["path"], log=print)
                else:
                    sol = platesolve.solve(crops._frame_path(it["path"]), it["ra"], it["dec"], siril, log=print,
                                           telescope=it.get("telescope"))
                    sol["target"] = it["target"]
                    platesolve.save(sol)
            except Exception as e:  # noqa: BLE001 - one image that won't solve doesn't stop the rest
                with _lock:
                    _state["failed"].append({"file": it["file"], "error": str(e)})
                if "catalogue server" in str(e):          # not the image's fault, and the others would fail the same way
                    with _lock:
                        _state["error"] = str(e)
                    break
                _remember(it["path"])
            with _lock:
                _state["done"] += 1
        with _lock:
            _state.update(phase="Scanning again", current=None)
        if finish:
            finish()
    except Exception as e:  # noqa: BLE001 - said on the page instead of lost in a thread
        traceback.print_exc()
        with _lock:
            _state["error"] = f"{type(e).__name__}: {e}"
    finally:
        with _lock:
            _state.update(running=False, phase="Done")

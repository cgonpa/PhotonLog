"""The page's video render: one at a time, in a thread of its own, its progress there to ask for.

Asked for while one renders, a video waits in a queue and starts on its own when the one before ends."""

from __future__ import annotations

import threading
import time
import traceback

from .encode import VideoError

_lock = threading.Lock()
_state: dict = {"running": False}
_last: dict | None = None    # the last render that ended, so the page hears of it even when the next one starts at once
_queue: list[dict] = []      # the renders asked for while one runs, in order
_batch = {"done": 0}        # the videos made since the queue was last empty: "video 3 of 7" counts across the requests
_cancel = threading.Event()


def status() -> dict:
    with _lock:
        s = dict(_state)
        s["queue"] = [{k: v for k, v in q.items() if k != "args"} for q in _queue]
        s["last"] = dict(_last) if _last else None
        if s.get("running"):
            s["overall_index"] = _batch["done"] + s["index"]
            s["overall_total"] = _batch["done"] + s["count"] + sum(q["count"] for q in _queue)
    if s.get("running") and s.get("frame") and s.get("started_frames"):
        # time left from the frames per second so far, over every video still to make
        rate = s["frame"] / max(time.time() - s["started_frames"], 1e-3)
        left = (s["total"] - s["frame"]) / max(rate, 1e-3) + s.get("later", 0) / max(rate, 1e-3)
        s["eta"] = round(left)
    s.pop("started_frames", None)
    return s


def start(key: str, file: str, stops: list[dict], fmts: list[str], langs: list[str], draft: bool,
          opening: str = "pullback", res: int = 1080, stars: str = "keep", fps: int | None = None,
          end: float | None = None, style: str = "", hrstars: str = "real", speed: float = 1.0,
          tmclean: bool = True, orbit: bool = False, hr3d: str | None = None, solar: bool = True) -> dict:
    """Render now, or after the ones already asked for when a render is going on. hr3d None: as last saved."""
    from .make import FORMATS

    fmts = [f for f in FORMATS if f in fmts] or ["reel"]
    langs = [l for l in ("en", "es") if l in langs] or ["en"]
    args = dict(key=key, file=file, stops=stops, fmts=fmts, langs=langs, draft=draft, opening=opening, res=res,
                stars=stars, fps=fps, end=end, style=style, hrstars=hrstars, speed=speed, tmclean=tmclean,
                orbit=orbit, hr3d=hr3d, solar=solar)
    with _lock:
        if _state.get("running"):
            _queue.append({"qid": time.time(), **_summary(args), "args": args})
            queued = True
        else:
            _batch["done"] = 0
            _begin(args)
            queued = False
    if not queued:
        _cancel.clear()
        threading.Thread(target=_run, args=(args,), name="tour-video", daemon=True).start()
    return status()


def _summary(a: dict) -> dict:
    """What the page says of a request, waiting or rendering: which image, which video, in what format."""
    return dict(key=a["key"], file=a["file"], draft=a["draft"], opening=a["opening"], orbit=a.get("orbit", False),
                fmts=a["fmts"], langs=a["langs"],
                res=a["res"], fps=a["fps"], speed=a["speed"], count=len(a["fmts"]) * len(a["langs"]))


def _begin(a: dict) -> None:
    """The state of a render about to start (under the lock)."""
    _state.clear()
    _state.update(running=True, id=time.time(), **_summary(a), phase="Getting ready…", done=[], index=0,
                  frame=0, total=0, error=None)


def _run(a: dict) -> None:
    """Render one request's videos, then the next one waiting, if any."""
    from .make import render_video

    global _last
    jobs = [(f, l) for f in a["fmts"] for l in a["langs"]]

    def progress(done, total):
        with _lock:
            if not _state.get("started_frames"):
                _state["started_frames"] = time.time()
            _state.update(frame=done, total=total, phase="Rendering")
            _state["later"] = total * (_state["count"] - _state["index"] - 1)

    try:
        for i, (fmt, lang) in enumerate(jobs):
            with _lock:
                _state.update(index=i, fmt=fmt, lang=lang, frame=0, total=0, phase="Getting ready…")
                _state.pop("started_frames", None)
            out = render_video(a["key"], a["file"], a["stops"], fmt, lang, a["draft"], a["fps"], progress=progress,
                               cancelled=_cancel.is_set, save=(i == 0), opening=a["opening"], res=a["res"],
                               stars=a["stars"], end=a["end"] or 0, style=a["style"], hrstars=a["hrstars"],
                               speed=a["speed"], tmclean=a.get("tmclean", True), orbit=a.get("orbit", False),
                               hr3d=a.get("hr3d"), solar=a.get("solar", True))
            with _lock:
                _state["done"].append({"name": out["video"].name, "seconds": round(out["seconds"], 1)})
    except VideoError as e:
        with _lock:
            _state["error"] = None if _cancel.is_set() else str(e)
    except Exception as e:  # noqa: BLE001 - said on the page instead of lost in a thread
        traceback.print_exc()
        with _lock:
            _state["error"] = f"{type(e).__name__}: {e}"
    finally:
        with _lock:
            _state.update(running=False, phase="Cancelled" if _cancel.is_set() else "Done")
            _state.pop("started_frames", None)
            _last = dict(_state, done=list(_state["done"]))
            _batch["done"] += len(_state["done"])
            nxt = _queue.pop(0)["args"] if _queue else None
            if nxt:
                _begin(nxt)
        if nxt:                                  # the next one waiting starts at once, in a thread of its own
            _cancel.clear()
            threading.Thread(target=_run, args=(nxt,), name="tour-video", daemon=True).start()


def cancel(qid: float | None = None, clear: bool = False) -> dict:
    """Stop the render going on (the next one waiting then starts), take one waiting out of the queue, or empty it."""
    if clear:
        with _lock:
            _queue.clear()
    elif qid is None:
        _cancel.set()
    else:
        with _lock:
            _queue[:] = [q for q in _queue if q["qid"] != qid]
    return status()

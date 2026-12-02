"""The page's cards render: one at a time, in a thread of its own, its progress there to ask for."""

from __future__ import annotations

import threading
import time
import traceback

from .post import PostError, render_post

_lock = threading.Lock()
_state: dict = {"running": False}


def status() -> dict:
    with _lock:
        return dict(_state)


def start(key: str, file: str, cards: list[str], langs: list[str], highres: bool, edits: dict,
          base_url: str | None = None) -> dict:
    with _lock:
        if _state.get("running"):
            raise PostError("Cards are already being rendered.")
        _state.clear()
        _state.update(running=True, id=time.time(), key=key, file=file, done=0,
                      total=len(cards) * max(len(langs), 1) * (2 if highres else 1), result=None, error=None)

    def log(line: str) -> None:
        print(line)
        with _lock:
            _state["done"] += 1

    def run():
        try:
            out = render_post(key, file, cards, langs, highres, edits, base_url=base_url, log=log)
            with _lock:
                _state["result"] = out
        except PostError as e:
            with _lock:
                _state["error"] = str(e)
        except Exception as e:  # noqa: BLE001 - said on the page instead of lost in a thread
            traceback.print_exc()
            with _lock:
                _state["error"] = f"{type(e).__name__}: {e}"
        finally:
            with _lock:
                _state["running"] = False

    threading.Thread(target=run, name="cards-render", daemon=True).start()
    return status()

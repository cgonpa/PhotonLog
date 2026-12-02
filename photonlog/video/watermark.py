"""The Instagram handle (`handle:` of config/library.yaml) as a faint watermark at the bottom left of every video,
from the first frame to the last, just inside the space Instagram keeps clear of its own buttons."""

from __future__ import annotations

import numpy as np

MARK_PX = 26             # the handle's size, 1080 px wide units
MARK_ALPHA = 0.45        # how much it shows (with its soft shadow): there, but not in the way
MARK_X = 48              # px from the left
RESERVE = 54             # px of the bottom the watermark takes: what over it (the end title) stays above


def watermark(fmt: str, size: tuple[int, int]) -> dict | None:
    """The watermark for a video of this format and size: {"sprite", "x", "y"}, None without a handle."""
    from .hrclean import text_sprite
    from .make import SAFE, _handle

    handle = _handle()
    if not handle:
        return None
    W, H = size
    u = W / 1080
    sp = text_sprite([(handle, "medium", (255, 255, 255, 255))], round(MARK_PX * u))
    x = MARK_X * u - sp["pad"]
    y = H - SAFE[fmt][1] * u - (sp["h"] - sp["pad"])
    return {"sprite": sp, "x": x, "y": y}


def stamped(make, mark: dict | None):
    """make(i) -> frame, with the watermark laid on each frame."""
    if mark is None:
        return make
    from .hrclean import lay

    def out(i: int) -> np.ndarray:
        frame = make(i)
        lay(frame, mark["sprite"], mark["x"], mark["y"], MARK_ALPHA)
        return frame
    return out

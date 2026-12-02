"""The 3-D fly's stars drawn on an NVIDIA card (CuPy), when there is one: the same sprites, levels and placing as
fly._splat, thousands of them a frame, which the CPU does one cv2.warpAffine at a time (a 20 s fly-out took ~6 min).

Every sprite level is copied to the card once. A frame sends the background (the canvas's view, uint8) and each
star's place, and one kernel adds them all: a thread per pixel of each star's footprint on the frame, sampling its
sprite bilinearly (as warpAffine's INTER_LINEAR with a black border) and adding it times the star's gain. The sum,
rounded and clipped, comes back as the frame. Without CuPy or the card (or if it fails), Splatter.make says None
and the fly stays on the CPU, frame for frame the same picture.
"""

from __future__ import annotations

import math
import threading

import numpy as np

_KERNEL = r"""
extern "C" __global__ void splat(const float* spr, const long long* off, const int* geo, const float* par,
                                 const long long* start, const int n, const long long total, float* out, const int W)
{
    long long t = (long long)blockIdx.x * blockDim.x + threadIdx.x;
    if (t >= total) return;
    int lo = 0, hi = n - 1;                      // the star whose footprint this pixel is in
    while (lo < hi) {
        int mid = (lo + hi + 1) >> 1;
        if (start[mid] <= t) lo = mid; else hi = mid - 1;
    }
    const int* g = geo + 5 * lo;                 // level w, h; footprint x0, y0, w
    const float* p = par + 6 * lo;               // star x, y; 1 / (video px per level px); centre cx, cy; gain
    int k = (int)(t - start[lo]);
    int X = g[2] + k % g[4], Y = g[3] + k / g[4];
    float sx = (X - p[0]) * p[2] + p[3], sy = (Y - p[1]) * p[2] + p[4];
    int ix = (int)floorf(sx), iy = (int)floorf(sy);
    float ax = sx - ix, ay = sy - iy;
    int w = g[0], h = g[1];
    const float* s = spr + off[lo];
    float r = 0.f, gr = 0.f, b = 0.f;
    for (int j = 0; j < 2; j++) {
        int yy = iy + j;
        if (yy < 0 || yy >= h) continue;
        float wy = j ? ay : 1.f - ay;
        for (int i = 0; i < 2; i++) {
            int xx = ix + i;
            if (xx < 0 || xx >= w) continue;
            float wt = wy * (i ? ax : 1.f - ax);
            const float* q = s + 3 * ((long long)yy * w + xx);
            r += wt * q[0]; gr += wt * q[1]; b += wt * q[2];
        }
    }
    if (r == 0.f && gr == 0.f && b == 0.f) return;
    float* o = out + 3 * ((long long)Y * W + X);
    atomicAdd(o, r * p[5]);
    atomicAdd(o + 1, gr * p[5]);
    atomicAdd(o + 2, b * p[5]);
}
"""


class Splatter:
    def __init__(self, cp, sprites: list[tuple[list[np.ndarray], float, float]], levels: int):
        self.cp = cp
        n = len(sprites)
        self.nlev = np.array([len(lv) for lv, _, _ in sprites], np.int64)
        self.cx = np.array([cx for _, cx, _ in sprites], np.float64)
        self.cy = np.array([cy for _, _, cy in sprites], np.float64)
        self.w = np.ones((n, levels), np.int64)
        self.h = np.ones((n, levels), np.int64)
        self.off = np.zeros((n, levels), np.int64)
        flat, at = [], 0
        for i, (lvs, _, _) in enumerate(sprites):
            for j, p in enumerate(lvs):
                p = np.ascontiguousarray(p, np.float32)
                self.h[i, j], self.w[i, j] = p.shape[:2]
                self.off[i, j] = at
                flat.append(p.ravel())
                at += p.size
        self.levels = levels
        self.sprites = cp.asarray(np.concatenate(flat) if flat else np.zeros(1, np.float32))
        self.kernel = cp.RawKernel(_KERNEL, "splat")
        self.lock = threading.Lock()             # one frame on the card at a time: each is a few ms there
        self.name = cp.cuda.runtime.getDeviceProperties(0)["name"].decode()
        self.mb = at * 4 / 2 ** 20

    @classmethod
    def make(cls, sprites, levels: int, log=print) -> "Splatter | None":
        """The card's splatter, warmed up (the kernel compiled), or None: no CuPy, no card, or it failed."""
        try:
            import cupy as cp

            if cp.cuda.runtime.getDeviceCount() < 1:
                return None
            sp = cls(cp, sprites, levels)
            sp.kernel.compile()
            sp.frame(np.zeros((8, 8, 3), np.uint8), np.zeros(0, np.int64), *(np.zeros(0),) * 4)
            log(f"3D: the stars drawn on the {sp.name} ({sp.mb:,.0f} MB of sprites)")
            return sp
        except Exception as e:                   # ImportError, no driver, out of memory, a compile error …
            log(f"3D: the stars drawn on the CPU (no GPU: {type(e).__name__}: {str(e)[:120]})")
            return None

    def release(self) -> None:
        """Give the card's memory back (CuPy keeps it for the next frame otherwise, and the page's server stays up)."""
        with self.lock:
            self.sprites = None
            self.cp.get_default_memory_pool().free_all_blocks()

    def frame(self, back: np.ndarray, idx: np.ndarray, px: np.ndarray, py: np.ndarray, scale: np.ndarray,
              gain: np.ndarray) -> np.ndarray:
        """back (H×W×3 uint8) with the stars idx added at (px, py), scale video px per photo px, times gain:
        what fly._splat does to each in turn, as H×W×3 uint8."""
        cp = self.cp
        H, W = back.shape[:2]
        # the level, size and footprint of each, as _splat works them out (vectorised)
        lv = np.zeros(len(idx), np.int64)
        nl = self.nlev[idx]
        for _ in range(self.levels - 1):
            lv += (lv + 1 < nl) & (scale * 2.0 ** (lv + 1) <= 1.0)
        f = 2.0 ** lv
        se = scale * f
        ccx, ccy = (self.cx[idx] + 0.5) / f - 0.5, (self.cy[idx] + 0.5) / f - 0.5
        w, h, off = self.w[idx, lv], self.h[idx, lv], self.off[idx, lv]
        x0 = np.floor(px - ccx * se).astype(np.int64) - 1
        y0 = np.floor(py - ccy * se).astype(np.int64) - 1
        x1 = x0 + np.ceil(w * se).astype(np.int64) + 3
        y1 = y0 + np.ceil(h * se).astype(np.int64) + 3
        fx0, fy0, fx1, fy1 = np.maximum(x0, 0), np.maximum(y0, 0), np.minimum(x1, W), np.minimum(y1, H)
        keep = (fx1 > fx0) & (fy1 > fy0)
        fw, fh = (fx1 - fx0)[keep], (fy1 - fy0)[keep]
        area = fw * fh
        start = np.cumsum(area) - area
        total = int(area.sum())
        geo = np.stack([w[keep], h[keep], fx0[keep], fy0[keep], fw], axis=1).astype(np.int32)
        par = np.stack([px[keep], py[keep], 1.0 / se[keep], ccx[keep], ccy[keep], gain[keep]], axis=1).astype(np.float32)
        with self.lock:
            out = cp.asarray(back).astype(cp.float32)
            if total:
                block = 256
                self.kernel((math.ceil(total / block),), (block,),
                            (self.sprites, cp.asarray(off[keep]), cp.asarray(geo), cp.asarray(par), cp.asarray(start),
                             np.int32(len(start)), np.int64(total), out, np.int32(W)))
            return cp.clip(out + 0.5, 0, 255).astype(cp.uint8).get()

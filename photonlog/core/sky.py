"""Galactic coordinates for the Universe view.

One fixed rotation takes J2000 RA/Dec to galactic l, b (the same frame astropy calls "galactic"),
so the page, the asset script and the catalog all agree without importing astropy.
"""

from __future__ import annotations

import math

# ICRS -> Galactic rotation matrix (Hipparcos definition, as used by astropy)
_EQ_TO_GAL = (
    (-0.0548755604162154, -0.8734370902348850, -0.4838350155487132),
    (+0.4941094278755837, -0.4448296299600112, +0.7469822444972189),
    (-0.8676661490190047, -0.1980763734312015, +0.4559837761750669),
)


def galactic(ra_deg: float, dec_deg: float) -> tuple[float, float]:
    """Galactic longitude (0–360°) and latitude (−90…90°) of a J2000 position."""
    a, d = math.radians(ra_deg), math.radians(dec_deg)
    v = (math.cos(d) * math.cos(a), math.cos(d) * math.sin(a), math.sin(d))
    x, y, z = (sum(m * c for m, c in zip(row, v)) for row in _EQ_TO_GAL)
    return math.degrees(math.atan2(y, x)) % 360.0, math.degrees(math.asin(max(-1.0, min(1.0, z))))

"""A place's position from its name: OpenStreetMap's Nominatim search, asked only when Settings' "Find" is pressed.

What is sent is the text typed into the box (a town, an address, a park), nothing else. Nominatim's usage policy
asks for an identifying User-Agent and no more than one request a second, which a button pressed by hand keeps to:
https://operations.osmfoundation.org/policies/nominatim/
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request

SOURCE = "OpenStreetMap"
TIMEOUT = 8                     # seconds
_URL = "https://nominatim.openstreetmap.org/search?"
_AGENT = "PhotonLog (https://github.com/cgonpa/PhotonLog)"
_TOWN = ("city", "town", "village", "hamlet", "suburb", "municipality", "county")


def region_of(address: dict) -> str:
    """A broad, public-safe place from Nominatim's address parts: "San Marcos, California, United States"."""
    town = next((address[k] for k in _TOWN if address.get(k)), "")
    parts = [town, address.get("state") or address.get("region") or "", address.get("country") or ""]
    return ", ".join(dict.fromkeys(p for p in parts if p))


def search(text: str, limit: int = 5) -> list[dict]:
    """Up to `limit` places for the text: [{"label", "lat", "lon", "region"}], best first. Raises OSError offline."""
    q = urllib.parse.urlencode({"q": text, "format": "jsonv2", "addressdetails": 1, "limit": limit})
    req = urllib.request.Request(_URL + q, headers={"User-Agent": _AGENT, "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        found = json.loads(r.read().decode("utf-8"))
    return [{"label": p.get("display_name") or "", "lat": round(float(p["lat"]), 4), "lon": round(float(p["lon"]), 4),
             "region": region_of(p.get("address") or {})} for p in found if p.get("lat") and p.get("lon")]

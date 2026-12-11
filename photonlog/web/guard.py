"""Two checks every request to PhotonLog's own servers goes through.

Where it comes from (CWE-352, CWE-350): the PC page answers only requests addressed to it by its loopback name
(the Host header: 127.0.0.1 or localhost and its port), so a web site whose name points at 127.0.0.1 (DNS rebinding)
can't read the library; and a browser request another site started (its Origin header names that site) is refused,
so a page open in another tab can't change the library or start a render. Tools that send no Origin (curl, the
cards' own browser) are let through.

Its body (CWE-400): a JSON body is read only when it says its length, that length is a sane number within the
route's limit, and all of it arrives; else the request is refused before anything is parsed.
"""

from __future__ import annotations

import json

LOOPBACK = ("127.0.0.1", "localhost")


class Refused(Exception):
    """A request not answered: `status` (400, 403, 411, 413) and a plain-words reason."""

    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status = status


def check_loopback(headers, port: int) -> None:
    """For the PC page: the Host must be this server by its loopback name, and an Origin, if sent, this page."""
    hosts = {f"{h}:{port}" for h in LOOPBACK}
    host = (headers.get("Host") or "").strip().lower()
    if host not in hosts:
        raise Refused(403, "This page only answers at http://127.0.0.1 or http://localhost.")
    origin = (headers.get("Origin") or "").strip().lower()
    if origin and origin not in {f"http://{h}" for h in hosts}:
        raise Refused(403, "A request from another web site was refused.")


def check_same_origin(headers) -> None:
    """For the phone share (any address on the network): an Origin, if sent, must be the address the phone used."""
    origin = (headers.get("Origin") or "").strip().lower()
    host = (headers.get("Host") or "").strip().lower()
    if origin and origin != f"http://{host}":
        raise Refused(403, "A request from another web site was refused.")


def read_json(handler, limit: int) -> dict:
    """The request's JSON object body, at most `limit` bytes."""
    if handler.headers.get("Transfer-Encoding"):
        raise Refused(411, "Send the body with a Content-Length.")
    lengths = handler.headers.get_all("Content-Length") or []
    if len(lengths) > 1:
        raise Refused(400, "More than one Content-Length.")
    try:
        length = int(lengths[0]) if lengths else 0
    except ValueError:
        raise Refused(400, "Content-Length is not a number.") from None
    if length < 0:
        raise Refused(400, "Content-Length is negative.")
    if length > limit:
        raise Refused(413, f"The request is too big ({length:,} bytes; at most {limit:,}).")
    raw = handler.rfile.read(length) if length else b""
    if len(raw) != length:
        raise Refused(400, "The request body ended early.")
    try:
        value = json.loads(raw or b"{}")
    except ValueError:
        raise Refused(400, "Request body is not JSON.") from None
    if not isinstance(value, dict):
        raise Refused(400, "Request body is not a JSON object.")
    return value

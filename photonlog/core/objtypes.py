"""What kind of thing a target is, when data/objects.json doesn't know it.

Two ways, the first offline:

1. Its name. The Sun, the Moon, the planets and comets are Solar System; the ISS, Tiangong, Starlink and
   anything called a satellite or space station is a Satellite; a star catalogue number (HD 8890, HIP 11767,
   SAO 308, TYC …, Gaia DR3 …) is a Star; "Wide field", "Milky Way" or star trails are a Wide Field shot.
2. SIMBAD (through the Universe view's own lookup, web/universe.py) for any other name: NGC 925 comes back a
   galaxy with its position and distance, NGC 1333 a reflection nebula. Each name is looked up once and kept in
   cache/objects_found.json (a name SIMBAD doesn't know is kept too, and asked again after a month), so the
   Catalog knows them from then on, offline, as if they were in data/objects.json. `object_lookup: false` in
   config/library.yaml turns the lookups off; only the names are sent.

A `category:` or `detail:` under a target in library.yaml's `targets:` always wins.
"""

from __future__ import annotations

import json
import re
import threading
import time

from .paths import CACHE_DIR

FOUND_PATH = CACHE_DIR / "objects_found.json"
RETRY_UNKNOWN_DAYS = 30

_PLANETS = ("mercury", "venus", "mars", "jupiter", "saturn", "uranus", "neptune", "pluto")
_RULES: tuple[tuple[re.Pattern, str, str], ...] = tuple((re.compile(p, re.I), cat, detail) for p, cat, detail in (
    (r"^(the\s+)?(sun|solar)\b", "Solar System", "Sun"),
    (r"^(the\s+)?(moon|lunar|luna)\b", "Solar System", "Moon"),
    (rf"^({'|'.join(_PLANETS)})\b", "Solar System", "Planet"),
    (r"^(\d+[PD](/|\b)|[CPD]/\d{4}\s*[A-Z]|comet\b)|\bcomet$", "Solar System", "Comet"),
    (r"^(iss|international\s+space\s+station|tiangong|css|space\s+station)\b|\bspace\s+station\b", "Satellite",
     "Space station"),
    (r"^(starlink|hubble\s+space\s+telescope|hst|satellite)\b|\bsatellites?$", "Satellite", "Satellite"),
    (r"^(hd|hde|hip|hr|sao|tyc|bd|gsc|wds|gaia\s*dr\d|2mass)[\s_-]*[+-]?\d", "Star", "Star"),
    (r"^(wide[\s_-]*field|milky[\s_-]*way|star[\s_-]*trails?|nightscape|landscape)\b", "Wide Field", "Wide field"),
))
_DEEP_SKY = re.compile(r"nebula|galaxy|cluster|ghost|remnant", re.I)
# names a scan gives a run with no target (scan.py's DWARF_NO_TARGET and the like): nothing to look up
_NOTHING = {"unnamedtarget", "unknown", "untitled", "test", "flat", "flats", "dark", "darks", "bias"}


def by_name(name: str) -> tuple[str, str] | None:
    """(category, detail) a target's name alone says, or None: "Sun" -> ("Solar System", "Sun")."""
    n = str(name or "").strip()
    if _DEEP_SKY.search(n):             # the Saturn Nebula, Jupiter's Ghost, the Sunflower Galaxy: SIMBAD's to say
        return None
    for rx, cat, detail in _RULES:
        if rx.search(n):
            return cat, detail
    return None


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def worth_looking_up(name: str) -> bool:
    """Whether SIMBAD might know a name: not one the name rules settle, and not a run with no target."""
    told = by_name(name)
    if told:
        return told[0] == "Star"            # a star's number: SIMBAD still gives its kind, position and distance
    k = _norm(name)
    return len(k) >= 2 and k not in _NOTHING


_NAME_RE = re.compile(r"[A-Z][a-z][A-Za-z' -]*")     # Polaris, North Star; not "alf UMi" or "HD 8890"
_STAR_ID_RE = re.compile(r"^V?\*+\s*")                # SIMBAD's star ids: "* 17 Per", "V* RR Lyr"


def _tidy(obj: dict, name: str) -> None:
    """SIMBAD's answer, as a target is shown: a star keeps the number you named it by as its id (HD 17709, not
    "* 17 Per") and is called by its proper name, the shortest of several (Polaris over Lodestar and North Star),
    or else its Bayer or Flamsteed name spelled out (17 Persei)."""
    old = obj["id"]
    spelled = next((n for n in map(star_name, (old, *obj.get("aliases", []))) if n), None)
    if _STAR_ID_RE.match(old) or (not re.search(r"\d", old) and re.search(r"\d", name)):
        obj["id"] = name
    aliases = [_STAR_ID_RE.sub("", a) for a in (old, *obj.get("aliases", []))]
    names = [a for a in (obj.get("common_name", ""), *aliases) if _NAME_RE.fullmatch(a)]
    obj["common_name"] = min(names, key=len) if names else spelled or obj["id"]     # Polaris; else 17 Persei
    obj["aliases"] = [a for a in dict.fromkeys(aliases) if _norm(a) not in (_norm(obj["id"]), _norm(obj["common_name"]))]


# Bayer and Flamsteed names, as SIMBAD writes them ("* 17 Per", "* alf UMi", "* tet01 Ori"), spelled out
_GENITIVE = dict(x.replace("_", " ").split(":") for x in (
    "And:Andromedae Ant:Antliae Aps:Apodis Aqr:Aquarii Aql:Aquilae Ara:Arae Ari:Arietis Aur:Aurigae Boo:Bootis "
    "Cae:Caeli Cam:Camelopardalis Cnc:Cancri CVn:Canum_Venaticorum CMa:Canis_Majoris CMi:Canis_Minoris "
    "Cap:Capricorni Car:Carinae Cas:Cassiopeiae Cen:Centauri Cep:Cephei Cet:Ceti Cha:Chamaeleontis Cir:Circini "
    "Col:Columbae Com:Comae_Berenices CrA:Coronae_Australis CrB:Coronae_Borealis Crv:Corvi Crt:Crateris "
    "Cru:Crucis Cyg:Cygni Del:Delphini Dor:Doradus Dra:Draconis Equ:Equulei Eri:Eridani For:Fornacis "
    "Gem:Geminorum Gru:Gruis Her:Herculis Hor:Horologii Hya:Hydrae Hyi:Hydri Ind:Indi Lac:Lacertae Leo:Leonis "
    "LMi:Leonis_Minoris Lep:Leporis Lib:Librae Lup:Lupi Lyn:Lyncis Lyr:Lyrae Men:Mensae Mic:Microscopii "
    "Mon:Monocerotis Mus:Muscae Nor:Normae Oct:Octantis Oph:Ophiuchi Ori:Orionis Pav:Pavonis Peg:Pegasi "
    "Per:Persei Phe:Phoenicis Pic:Pictoris Psc:Piscium PsA:Piscis_Austrini Pup:Puppis Pyx:Pyxidis "
    "Ret:Reticuli Sge:Sagittae Sgr:Sagittarii Sco:Scorpii Scl:Sculptoris Sct:Scuti Ser:Serpentis "
    "Sex:Sextantis Tau:Tauri Tel:Telescopii Tri:Trianguli TrA:Trianguli_Australis Tuc:Tucanae "
    "UMa:Ursae_Majoris UMi:Ursae_Minoris Vel:Velorum Vir:Virginis Vol:Volantis Vul:Vulpeculae"
).split())
_GREEK = dict(x.split(":") for x in (
    "alf:Alpha bet:Beta gam:Gamma del:Delta eps:Epsilon zet:Zeta eta:Eta tet:Theta iot:Iota kap:Kappa "
    "lam:Lambda mu.:Mu nu.:Nu ksi:Xi omi:Omicron pi.:Pi rho:Rho sig:Sigma tau:Tau ups:Upsilon phi:Phi "
    "chi:Chi psi:Psi ome:Omega").split())
_BAYER_RE = re.compile(r"^\*\s+(?:(\d+)\s+)?([a-z]{2,3}\.?)?(\d{2})?\s*([A-Z][A-Za-z]{2})$")


def star_name(ident: str) -> str | None:
    """"* 17 Per" -> "17 Persei", "* alf UMi" -> "Alpha Ursae Minoris", "* tet01 Ori" -> "Theta1 Orionis"."""
    m = _BAYER_RE.match(re.sub(r"\s+", " ", str(ident or "").strip()))
    if not m or m[4] not in _GENITIVE or not (m[1] or m[2]):
        return None
    greek = _GREEK.get(m[2] or "")
    if m[2] and not greek:
        return None
    first = f"{greek}{int(m[3]) if m[3] else ''}" if greek else m[1]
    return f"{first} {_GENITIVE[m[4]]}"


_lock = threading.Lock()


def found() -> dict:
    """cache/objects_found.json: {name as looked up: an object in data/objects.json's schema, or {"unknown": time}}."""
    try:
        return json.loads(FOUND_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def found_objects() -> list[dict]:
    """The objects SIMBAD gave, for the Catalog to know alongside data/objects.json."""
    return [o for o in found().values() if isinstance(o, dict) and o.get("id") and o.get("ra_deg") is not None]


def look_up(names: list[str], known, log=print, timeout_s: float = 60) -> int:
    """Ask SIMBAD about each name `known(name)` says the catalog doesn't have and that hasn't been asked (or was
    unknown over RETRY_UNKNOWN_DAYS ago). Returns how many it found. Never raises: offline, the names stay as they
    are and are asked again next time."""
    from ..web.universe import lookup        # SIMBAD through CDS Sesame, as the Universe view's search does

    have = found()
    now = time.time()
    todo = [n for n in dict.fromkeys(names) if worth_looking_up(n) and not known(n)
            and (n not in have or ("unknown" in have[n] and now - have[n]["unknown"] > RETRY_UNKNOWN_DAYS * 86400))]
    got = 0
    start = time.monotonic()
    for n in todo:
        if time.monotonic() - start > timeout_s:
            log("  object lookup: stopped for now, the rest next scan")
            break
        try:
            obj = lookup(n)
        except Exception as e:  # noqa: BLE001 - offline or SIMBAD down: try again next scan
            log(f"  object lookup: SIMBAD couldn't be reached ({str(e).splitlines()[0][:80]})")
            break
        if obj:
            _tidy(obj, n)
        if obj and _norm(n) not in {_norm(a) for a in (obj["id"], obj.get("common_name", ""), *obj.get("aliases", []))}:
            obj["aliases"] = [*obj.get("aliases", []), n]       # so the folder's own spelling finds it
        have[n] = obj if obj else {"unknown": now}
        if obj:
            got += 1
            log(f"  {n}: {obj.get('type') or 'found'} (SIMBAD)")
    if todo:
        with _lock:
            FOUND_PATH.parent.mkdir(parents=True, exist_ok=True)
            FOUND_PATH.write_text(json.dumps(have, indent=1, ensure_ascii=False), encoding="utf-8")
    return got

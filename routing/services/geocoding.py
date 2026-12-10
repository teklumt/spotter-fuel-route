"""Turn a user-supplied location string into coordinates.

Most inputs ("Chicago, IL", "Austin TX", "10001", "41.88,-87.63") are resolved
offline from a bundled US gazetteer, so they cost zero external API calls.
Only full street addresses fall back to Nominatim (OpenStreetMap).
"""
import csv
import gzip
import hashlib
import logging
import re
from dataclasses import dataclass
from functools import lru_cache

import requests
from django.conf import settings
from django.core.cache import cache

from routing.text import normalize_place, to_state_abbr

logger = logging.getLogger(__name__)

DATA_DIR = settings.BASE_DIR / "data"

_LATLON_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")
_ZIP_RE = re.compile(r"\b(\d{5})(?:-\d{4})?\s*$")

# Regions that are clearly not in the USA (Canadian provinces, Mexico, other countries).
_FOREIGN_REGIONS = {
    "on", "ontario", "qc", "quebec", "bc", "british columbia", "ab", "alberta", "mb", "manitoba",
    "sk", "saskatchewan", "ns", "nova scotia", "nb", "new brunswick", "nl", "newfoundland",
    "pe", "prince edward island", "yt", "yukon", "nt", "nu", "nunavut",
    "canada", "mexico", "méxico", "uk", "united kingdom", "england", "france", "germany",
}

# Rough bounding boxes: contiguous US, Alaska, Hawaii.
_US_BOXES = [
    (24.0, 49.6, -125.0, -66.5),
    (51.0, 71.6, -170.0, -129.0),
    (18.5, 22.5, -160.5, -154.5),
]


class GeocodingError(ValueError):
    """The location could not be resolved to a point in the USA."""


@dataclass(frozen=True)
class Location:
    query: str
    label: str
    lat: float
    lon: float
    source: str  # "coordinates" | "zip" | "gazetteer" | "nominatim"

    def as_dict(self):
        return {
            "query": self.query,
            "label": self.label,
            "lat": round(self.lat, 6),
            "lon": round(self.lon, 6),
            "resolved_by": self.source,
        }


def in_usa(lat: float, lon: float) -> bool:
    return any(a <= lat <= b and c <= lon <= d for a, b, c, d in _US_BOXES)


@lru_cache(maxsize=1)
def _places():
    with gzip.open(DATA_DIR / "us_places.csv.gz", "rt", encoding="utf-8") as f:
        return {(r["name"], r["state"]): (float(r["lat"]), float(r["lon"])) for r in csv.DictReader(f)}


@lru_cache(maxsize=1)
def _zips():
    with gzip.open(DATA_DIR / "us_zips.csv.gz", "rt", encoding="utf-8") as f:
        return {
            r["zip"]: (float(r["lat"]), float(r["lon"]), f'{r["city"]}, {r["state"]}')
            for r in csv.DictReader(f)
        }


def lookup_place(city: str, state: str):
    """Offline lookup of a (city, state) pair. Returns (lat, lon) or None."""
    abbr = to_state_abbr(state)
    if not abbr:
        return None
    return _places().get((normalize_place(city), abbr))


def _split_city_state(text: str):
    """'Chicago, IL' / 'Chicago IL' / 'Kansas City, Missouri' -> (city, state) or None."""
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if len(parts) >= 2:
        state = _ZIP_RE.sub("", parts[-1]).strip()
        if to_state_abbr(state):
            return parts[-2], state
    # No comma: try the trailing one or two words as the state.
    words = text.replace(",", " ").split()
    for n in (2, 1):
        if len(words) > n and to_state_abbr(" ".join(words[-n:])):
            return " ".join(words[:-n]), " ".join(words[-n:])
    return None


def _looks_like_street_address(text: str) -> bool:
    return bool(re.match(r"^\s*\d+\s+\D", text)) or text.count(",") >= 2


def _offline(text: str):
    m = _LATLON_RE.match(text)
    if m:
        lat, lon = float(m.group(1)), float(m.group(2))
        return Location(text, f"{lat:.5f}, {lon:.5f}", lat, lon, "coordinates")

    m = _ZIP_RE.search(text)
    if m and m.group(1) in _zips() and (text.strip() == m.group(0).strip() or not _split_city_state(text)):
        lat, lon, label = _zips()[m.group(1)]
        return Location(text, f"{label} {m.group(1)}", lat, lon, "zip")

    pair = _split_city_state(text)
    if pair:
        hit = lookup_place(*pair)
        if hit:
            city, state = pair
            return Location(text, f"{city.title()}, {to_state_abbr(state)}", hit[0], hit[1], "gazetteer")

    if m and m.group(1) in _zips():
        lat, lon, label = _zips()[m.group(1)]
        return Location(text, f"{label} {m.group(1)}", lat, lon, "zip")
    return None


def _nominatim(text: str):
    cfg = settings.FUEL_ROUTE
    try:
        resp = requests.get(
            f'{cfg["NOMINATIM_URL"]}/search',
            # No country filter on purpose: "Toronto, ON" must resolve to Canada (and be
            # rejected), not to a "Toronto Court" somewhere in the US.
            params={"q": text, "format": "jsonv2", "limit": 1, "addressdetails": 1},
            headers={"User-Agent": cfg["USER_AGENT"]},
            timeout=cfg["OSRM_TIMEOUT"],
        )
        resp.raise_for_status()
        results = resp.json()
    except (requests.RequestException, ValueError) as exc:
        logger.warning("Nominatim lookup failed for %r: %s", text, exc)
        return None
    if not results:
        return None
    r = results[0]
    if (r.get("address") or {}).get("country_code", "us") != "us":
        raise GeocodingError(f"'{text}' is outside the USA.")
    return Location(text, r.get("display_name", text), float(r["lat"]), float(r["lon"]), "nominatim")


def geocode(text: str) -> Location:
    text = (text or "").strip()
    if not text:
        raise GeocodingError("Location is empty.")

    parts = [p.strip().lower() for p in text.split(",")]
    if len(parts) > 1 and parts[-1] in _FOREIGN_REGIONS:
        raise GeocodingError(f"'{text}' is outside the USA.")

    key = "geocode:v2:" + hashlib.sha1(text.lower().encode()).hexdigest()
    loc = cache.get(key)
    if loc is None:
        loc = None
        if _looks_like_street_address(text):
            # Street-level precision matters here, so try the real geocoder first.
            loc = _nominatim(text) or _offline(text)
        else:
            loc = _offline(text) or _nominatim(text)
        if loc is None:
            raise GeocodingError(
                f"Could not find '{text}'. Try 'City, ST', a 5-digit ZIP code, or 'lat,lon'."
            )
        cache.set(key, loc)

    if not in_usa(loc.lat, loc.lon):
        raise GeocodingError(f"'{text}' resolves to a point outside the USA.")
    return loc


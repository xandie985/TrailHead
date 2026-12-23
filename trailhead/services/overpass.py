"""Points of interest from OpenStreetMap through one Overpass API query.

POI names are untrusted text written by strangers: they are kept as plain text and
length-capped here, and escaped by whoever renders them. Data (c) OpenStreetMap
contributors, ODbL.
"""

from __future__ import annotations

import logging
import math
import threading
import time
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import replace

import requests

from trailhead import config
from trailhead.core.matching import RouteMatcher
from trailhead.core.models import Poi, TrackPoint
from trailhead.core.taxonomy import describe
from trailhead.services.throttle import TokenBucket

log = logging.getLogger(__name__)

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
TIMEOUT_S = 30
QUERY_TIMEOUT_S = 25
CACHE_TTL_S = 3600.0
CACHE_MAX_ENTRIES = 32
# A multi-day trek fits comfortably; anything larger would hammer a shared public server.
MAX_BBOX_DEG2 = 2.0
MAX_NAME_CHARS = 80

# Places a walker would detour further for than a viewpoint or a tap.
DEFAULT_BUFFER_BY_TYPE: Mapping[str, float] = {
    "alpine_hut": 500.0,
    "wilderness_hut": 500.0,
    "camp_site": 500.0,
    "shelter": 500.0,
    "bus_stop": 500.0,
    "parking": 500.0,
}

Bbox = tuple[float, float, float, float]
"""(west, south, east, north) in degrees."""

_cache: dict[Bbox, tuple[float, tuple[Poi, ...]]] = {}
_budget = TokenBucket(capacity=30, refill_s=10)
_cache_lock = threading.Lock()


class ServiceUnavailable(RuntimeError):
    """A remote service could not give a trustworthy answer."""


def clean_name(text: object, limit: int = MAX_NAME_CHARS) -> str:
    """Single-line plain text of bounded length, without control characters."""
    kept = "".join(
        " " if ch.isspace() else ch
        for ch in str(text)[: 10 * limit]
        if ch.isspace() or unicodedata.category(ch) not in ("Cc", "Cs", "Cn")
    )
    return " ".join(kept.split())[:limit].strip()


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def build_query(bbox: Bbox) -> str:
    west, south, east, north = bbox
    box = f"({south:.5f},{west:.5f},{north:.5f},{east:.5f})"
    selectors = (
        'node["amenity"~"^(drinking_water|water_point|fountain|phone)$"]',
        'node["emergency"="phone"]',
        'node["natural"~"^(spring|peak)$"]',
        'node["tourism"="viewpoint"]',
        'node["highway"="bus_stop"]',
        # Huts, camps, shelters and car parks are often mapped as areas, not nodes.
        'nwr["tourism"~"^(alpine_hut|wilderness_hut|camp_site)$"]',
        'nwr["amenity"~"^(shelter|parking)$"]',
    )
    body = "".join(f"{selector}{box};" for selector in selectors)
    return f"[out:json][timeout:{QUERY_TIMEOUT_S}];({body});out center;"


def _poi_type(tags: Mapping[str, str]) -> str | None:
    """Map OSM tags to a POI type, or None for features that would mislead a walker."""
    amenity, tourism, natural = tags.get("amenity"), tags.get("tourism"), tags.get("natural")
    is_water = natural == "spring" or amenity in ("drinking_water", "water_point", "fountain")
    if is_water and tags.get("drinking_water") == "no":
        return None
    if tourism in ("alpine_hut", "wilderness_hut", "camp_site", "viewpoint"):
        return tourism
    if amenity == "shelter" and tags.get("shelter_type") == "public_transport":
        return None
    if amenity == "parking" and tags.get("access") in ("private", "no"):
        return None
    if amenity in ("drinking_water", "water_point", "fountain", "phone", "shelter", "parking"):
        return amenity
    if natural in ("spring", "peak"):
        return natural
    if tags.get("emergency") == "phone":
        return "phone"
    if tags.get("highway") == "bus_stop":
        return "bus_stop"
    return None


def parse_response(payload: object) -> list[Poi]:
    """Turn an Overpass JSON document into POIs, skipping elements without a position."""
    if not isinstance(payload, dict) or not isinstance(payload.get("elements"), list):
        raise ServiceUnavailable("Overpass returned an unexpected document")
    # Overpass reports server-side timeouts as HTTP 200 plus a remark, with partial data.
    if "error" in str(payload.get("remark", "")).lower():
        raise ServiceUnavailable(f"Overpass query failed: {clean_name(payload['remark'], 200)}")

    pois: list[Poi] = []
    for element in payload["elements"]:
        if not isinstance(element, dict):
            continue
        tags = element.get("tags") or {}
        position = element if "lat" in element else element.get("center") or {}
        lat, lon = position.get("lat"), position.get("lon")
        poi_type = _poi_type(tags)
        if poi_type is None or not _valid_position(lat, lon):
            continue
        name = clean_name(tags.get("name", "")) or describe(poi_type).label
        pois.append(
            Poi(
                id=f"osm-{element.get('type', 'node')}-{element.get('id')}",
                lat=float(lat),
                lon=float(lon),
                type=poi_type,
                name=name,
                source="osm",
            )
        )
    return pois


def _valid_position(lat: object, lon: object) -> bool:
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return False
    return math.isfinite(lat) and math.isfinite(lon) and abs(lat) <= 90 and abs(lon) <= 180


def fetch_pois(bbox: Bbox) -> list[Poi]:
    """All supported POIs inside bbox (west, south, east, north), cached for an hour."""
    west, south, east, north = bbox
    if not (_valid_position(south, west) and _valid_position(north, east)):
        raise ValueError(f"invalid bbox {bbox}")
    if (east - west) * (north - south) > MAX_BBOX_DEG2:
        raise ServiceUnavailable("route area is too large for a single POI query")

    key: Bbox = (round(west, 4), round(south, 4), round(east, 4), round(north, 4))
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_TTL_S:
            return list(hit[1])

    if not _budget.take():
        raise ServiceUnavailable("too many map lookups at the moment")
    try:
        response = requests.post(
            OVERPASS_URL,
            data={"data": build_query(key)},
            headers={"User-Agent": config.USER_AGENT},
            timeout=TIMEOUT_S,
        )
        if response.status_code in (429, 504):
            raise ServiceUnavailable(f"Overpass is busy (HTTP {response.status_code})")
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise ServiceUnavailable(f"Overpass request failed: {exc}") from exc

    pois = parse_response(payload)
    with _cache_lock:
        if len(_cache) >= CACHE_MAX_ENTRIES:
            del _cache[min(_cache, key=lambda k: _cache[k][0])]
        _cache[key] = (time.monotonic(), tuple(pois))
    log.info("Overpass returned %d POIs", len(pois))
    return pois


def locate_pois(points: Sequence[TrackPoint], pois: Sequence[Poi]) -> list[Poi]:
    """Fill offset_m, dist_m (position along the route) and passes_m for each POI."""
    if not points or not pois:
        return []
    matcher = RouteMatcher(points)
    located = []
    for poi in pois:
        match = matcher.match(poi.lat, poi.lon)
        passes = matcher.passes(poi.lat, poi.lon)
        located.append(
            replace(
                poi,
                offset_m=match.offset_m,
                dist_m=match.dist_m,
                passes_m=passes if len(passes) > 1 else (),
            )
        )
    return located


def pois_near_route(
    points: Sequence[TrackPoint],
    pois: Sequence[Poi],
    buffer_m: float = config.POI_BUFFER_M,
    by_type: Mapping[str, float] | None = None,
) -> list[Poi]:
    """POIs within their type's buffer of the route, ordered along it.

    by_type entries override DEFAULT_BUFFER_BY_TYPE; other types use buffer_m.
    """
    buffers = {**DEFAULT_BUFFER_BY_TYPE, **(by_type or {})}
    near = [p for p in locate_pois(points, pois) if p.offset_m <= buffers.get(p.type, buffer_m)]
    return sorted(near, key=lambda p: p.dist_m)

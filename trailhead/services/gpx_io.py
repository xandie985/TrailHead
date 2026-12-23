"""Read and write GPX. Uploads are untrusted input.

The XML is read with expat directly, so that document type declarations (and with
them every entity-expansion and external-entity attack) are refused before anything
is expanded. Point types come only from an explicit <type>: guessing "water" from a
waypoint name could send someone to a source that is not there.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import logging
import math
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from xml.parsers import expat

from trailhead import config
from trailhead.core.elevation import gain_loss, smooth_elevations
from trailhead.core.geo import haversine_m
from trailhead.core.models import (
    Checkpoint,
    ElevationSource,
    Poi,
    Route,
    RouteStats,
    TrackPoint,
)
from trailhead.core.timing import RouteTimer
from trailhead.services import elevation_api, overpass
from trailhead.services.overpass import ServiceUnavailable, clean_name

log = logging.getLogger(__name__)

PARSER_VERSION = "2"
CACHE_DIR = Path(tempfile.gettempdir()) / f"trailhead-gpx-{getattr(os, 'getuid', lambda: 0)()}"
CACHE_MAX_FILES = 64
MAX_WAYPOINTS = 500
# Weeks of walking; bounds the work a file with jumping points can cause.
MAX_ROUTE_M = 1_000_000.0
MIN_ELE_M, MAX_ELE_M = -500.0, 9500.0
SEGMENT_GAP_WARN_M = 100.0
# The elevation model is about 90 m, so denser requests add load but no information.
ELEVATION_SPACING_M = 60.0
MAX_ELEVATION_SAMPLES = 1000
BBOX_MARGIN_M = 500.0

LatLonEle = tuple[float, float, "float | None"]


class GpxError(ValueError):
    """The file cannot be turned into a route. The message is safe to show to the user."""


# Reading -------------------------------------------------------------------------


def _read_source(source: str | Path | bytes) -> bytes:
    if isinstance(source, bytes):
        data = source
    else:
        try:
            with open(source, "rb") as handle:
                data = handle.read(config.MAX_GPX_BYTES + 1)
        except OSError as exc:
            raise GpxError(f"could not read the file: {exc.strerror}") from exc
    if len(data) > config.MAX_GPX_BYTES:
        limit_mb = config.MAX_GPX_BYTES / (1024 * 1024)
        raise GpxError(f"file is larger than the {limit_mb:g} MB limit")
    return data


def _reject_dtd(*_args: object) -> None:
    raise GpxError("file contains a DTD or entity declaration, which is not allowed")


def _parse_xml(data: bytes) -> ET.Element:
    builder = ET.TreeBuilder()
    parser = expat.ParserCreate(namespace_separator="}")
    parser.StartDoctypeDeclHandler = _reject_dtd
    parser.EntityDeclHandler = _reject_dtd
    # Namespaces are dropped: GPX 1.0, 1.1 and prefixed variants then read the same.
    parser.StartElementHandler = lambda tag, attrs: builder.start(tag.rpartition("}")[2], attrs)
    parser.EndElementHandler = lambda tag: builder.end(tag.rpartition("}")[2])
    parser.CharacterDataHandler = builder.data
    try:
        parser.Parse(data, True)
        root = builder.close()
    except (expat.ExpatError, LookupError) as exc:
        raise GpxError(f"file is not valid XML: {exc}") from exc
    if root.tag != "gpx":
        raise GpxError("file is not a GPX document")
    return root


def _number(text: str | None, what: str) -> float:
    try:
        value = float(text)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise GpxError(f"missing or non-numeric {what}") from exc
    if not math.isfinite(value):
        raise GpxError(f"non-finite {what}")
    return value


def _check_position(lat: float, lon: float) -> None:
    if not (math.isfinite(lat) and math.isfinite(lon) and abs(lat) <= 90 and abs(lon) <= 180):
        raise GpxError(f"coordinates out of range: {lat}, {lon}")


def _read_point(element: ET.Element) -> LatLonEle:
    lat = _number(element.get("lat"), "latitude")
    lon = _number(element.get("lon"), "longitude")
    _check_position(lat, lon)
    text = (element.findtext("ele") or "").strip()
    return lat, lon, _number(text, "elevation") if text else None


def _read_waypoint(element: ET.Element, index: int) -> Poi:
    lat, lon, _ = _read_point(element)
    raw_type = clean_name(element.findtext("type") or "", 40).lower()
    poi_type = re.sub(r"[^a-z0-9]+", "_", raw_type).strip("_") or "waypoint"
    src = (element.findtext("src") or "").strip().lower()
    return Poi(
        id=f"gpx-{index}",
        lat=lat,
        lon=lon,
        type=poi_type,
        name=clean_name(element.findtext("name") or "") or "Waypoint",
        source=src if src in ("osm", "user") else "gpx",
    )


def _parse_document(data: bytes) -> tuple[str, list[list[LatLonEle]], list[Poi], list[str]]:
    """Return (name, segments, waypoints, warnings)."""
    root = _parse_xml(data)
    warnings: list[str] = []
    tracks = root.findall("trk")
    segments = [
        [_read_point(p) for p in seg.findall("trkpt")]
        for t in tracks
        for seg in t.findall("trkseg")
    ]
    segments = [s for s in segments if s]
    used = tracks
    if not segments:
        used = root.findall("rte")
        segments = [[_read_point(p) for p in r.findall("rtept")] for r in used]
        segments = [s for s in segments if s]

    wpts = root.findall("wpt")
    total = sum(map(len, segments)) + len(wpts)
    if total > config.MAX_GPX_POINTS:
        raise GpxError(f"file has more than {config.MAX_GPX_POINTS} points")
    if len(wpts) > MAX_WAYPOINTS:
        raise GpxError(f"file has more than {MAX_WAYPOINTS} waypoints")
    if not segments:
        hint = " It only has waypoints, which are not a route." if wpts else ""
        raise GpxError(f"no track or route found in the file.{hint}")

    if len(used) > 1:
        warnings.append(f"The file holds {len(used)} tracks; they were joined in file order.")
    gaps = [haversine_m(*a[-1][:2], *b[0][:2]) for a, b in itertools.pairwise(segments)]
    if gaps and max(gaps) > SEGMENT_GAP_WARN_M:
        warnings.append(
            f"The track has gaps up to {max(gaps):.0f} m; they are counted as straight lines."
        )

    name = root.findtext("metadata/name") or root.findtext("name") or ""
    name = name or next((t.findtext("name") for t in used if t.findtext("name")), "")
    waypoints = [_read_waypoint(w, i) for i, w in enumerate(wpts)]
    return clean_name(name), segments, waypoints, warnings


# Building ------------------------------------------------------------------------


def _cumulative_m(coords: Sequence[Sequence[float]]) -> list[float]:
    dist = [0.0]
    for a, b in itertools.pairwise(coords):
        dist.append(dist[-1] + haversine_m(a[0], a[1], b[0], b[1]))
    return dist


def _interpolate(x: float, x0: float, x1: float, y0: float, y1: float) -> float:
    return y0 if x1 <= x0 else y0 + (y1 - y0) * (x - x0) / (x1 - x0)


def _fill_gaps(dist_m: Sequence[float], eles: Sequence[float | None]) -> list[float]:
    """Linear interpolation by distance; the ends take the nearest known value."""
    known = [i for i, e in enumerate(eles) if e is not None]
    filled = list(eles)
    for i in range(known[0]):
        filled[i] = eles[known[0]]
    for i in range(known[-1] + 1, len(eles)):
        filled[i] = eles[known[-1]]
    for a, b in itertools.pairwise(known):
        for i in range(a + 1, b):
            filled[i] = _interpolate(dist_m[i], dist_m[a], dist_m[b], eles[a], eles[b])
    return filled  # type: ignore[return-value]


def route_bbox(points: Sequence[TrackPoint], margin_m: float = 0.0) -> overpass.Bbox:
    """(west, south, east, north) around the points, widened by margin_m."""
    lats = [p.lat for p in points]
    lons = [p.lon for p in points]
    dlat = margin_m / 111_320.0
    dlon = dlat / max(math.cos(math.radians(max(map(abs, lats)))), 0.01)
    return (
        max(min(lons) - dlon, -180.0),
        max(min(lats) - dlat, -90.0),
        min(max(lons) + dlon, 180.0),
        min(max(lats) + dlat, 90.0),
    )


def checkpoints(
    points: Sequence[TrackPoint], interval_m: float = config.CHECKPOINT_INTERVAL_M
) -> tuple[Checkpoint, ...]:
    """Start, one mark every interval_m (interpolated on the segment), and End."""
    if not points:
        return ()
    if interval_m <= 0:
        raise ValueError("interval_m must be positive")

    def at(name: str, p: TrackPoint) -> Checkpoint:
        return Checkpoint(name, p.lat, p.lon, p.ele, p.dist_m)

    marks = [at("Start", points[0])]
    total = points[-1].dist_m
    index = 1
    k = 1
    # A mark within a tenth of an interval of the finish would only duplicate "End".
    while k * interval_m < total - 0.1 * interval_m:
        target = k * interval_m
        while points[index].dist_m < target:
            index += 1
        a, b = points[index - 1], points[index]
        lat, lon, ele = (
            _interpolate(target, a.dist_m, b.dist_m, getattr(a, attr), getattr(b, attr))
            for attr in ("lat", "lon", "ele")
        )
        marks.append(Checkpoint(f"km {target / 1000:g}", lat, lon, ele, target))
        k += 1
    marks.append(at("End", points[-1]))
    return tuple(marks)


def build_route(
    name: str,
    latlonele: Sequence[LatLonEle],
    pois: Sequence[Poi] = (),
    *,
    elevation_source: ElevationSource = "gpx",
    warnings: Sequence[str] = (),
) -> Route:
    """Assemble a Route from coordinates whose elevation may be partly or wholly None.

    Without any elevation the source is "none" and ele is a 0.0 placeholder: check
    route.has_elevation before showing any height, gain or loss.
    """
    if len(latlonele) < 2:
        raise GpxError("a route needs at least two points")
    for lat, lon, ele in latlonele:
        _check_position(lat, lon)
        if ele is not None and not math.isfinite(ele):
            raise GpxError("non-finite elevation")
    if any(abs(b[1] - a[1]) > 180 for a, b in itertools.pairwise(latlonele)):
        raise GpxError("routes that cross the 180° meridian are not supported")
    dist_m = _cumulative_m(latlonele)
    if dist_m[-1] > MAX_ROUTE_M:
        raise GpxError(f"route is longer than the {MAX_ROUTE_M / 1000:.0f} km limit")
    notes = list(warnings)

    eles = [e if e is not None and MIN_ELE_M <= e <= MAX_ELE_M else None for _, _, e in latlonele]
    known = sum(e is not None for e in eles)
    if known and elevation_source != "none":
        if known < len(eles):
            notes.append(f"Elevation was interpolated for {len(eles) - known} points.")
        filled = _fill_gaps(dist_m, eles)
    else:
        elevation_source = "none"
        notes.append("No elevation data: heights, climb and descent are not available.")
        filled = [0.0] * len(eles)

    points = tuple(
        TrackPoint(lat, lon, ele, d)
        for (lat, lon, _), ele, d in zip(latlonele, filled, dist_m, strict=True)
    )
    # Raw values stay on the points (so export is lossless); statistics use smoothed ones.
    smooth = list(smooth_elevations(dist_m, filled))
    gain_m, loss_m = gain_loss(smooth)
    stats = RouteStats(
        distance_m=dist_m[-1],
        gain_m=float(gain_m),
        loss_m=float(loss_m),
        min_ele_m=float(min(smooth)),
        max_ele_m=float(max(smooth)),
        moving_time_s=float(RouteTimer(points).total_s),
    )
    located = sorted(overpass.locate_pois(points, pois), key=lambda p: p.dist_m)
    return Route(
        name=clean_name(name) or "Unnamed route",
        points=points,
        checkpoints=checkpoints(points),
        pois=tuple(located),
        stats=stats,
        elevation_source=elevation_source,
        warnings=tuple(notes),
    )


def _looked_up_elevations(coords: Sequence[tuple[float, float]]) -> list[float | None]:
    """Query a thinned set of points; the rest are filled by build_route."""
    dist = _cumulative_m(coords)
    spacing = max(ELEVATION_SPACING_M, dist[-1] / (MAX_ELEVATION_SAMPLES - 1))
    picked = [0]
    for i in range(1, len(coords)):
        if dist[i] - dist[picked[-1]] >= spacing:
            picked.append(i)
    if picked[-1] != len(coords) - 1:
        picked.append(len(coords) - 1)
    values = elevation_api.fetch_elevations([coords[i] for i in picked])
    eles: list[float | None] = [None] * len(coords)
    for i, value in zip(picked, values, strict=True):
        eles[i] = value
    return _fill_gaps(dist, eles)


def _merge_osm_pois(points: Sequence[TrackPoint], own: list[Poi]) -> list[Poi]:
    found = overpass.pois_near_route(points, overpass.fetch_pois(route_bbox(points, BBOX_MARGIN_M)))
    fresh = [
        p
        for p in found
        if not any(o.type == p.type and haversine_m(o.lat, o.lon, p.lat, p.lon) < 20 for o in own)
    ]
    return own + fresh


def _build_from_gpx(data: bytes, fetch_elevation: bool, fetch_pois: bool) -> tuple[Route, bool]:
    """Return the route and whether every requested lookup succeeded."""
    name, segments, waypoints, warnings = _parse_document(data)
    coords = [p for segment in segments for p in segment]
    if len(coords) < 2:
        raise GpxError("a route needs at least two points")
    complete = True

    source: ElevationSource = "gpx"
    if fetch_elevation and all(e is None for _, _, e in coords):
        try:
            looked_up = _looked_up_elevations([(lat, lon) for lat, lon, _ in coords])
            coords = [(lat, lon, e) for (lat, lon, _), e in zip(coords, looked_up, strict=True)]
            source = "open-meteo"
        except ServiceUnavailable as exc:
            log.warning("elevation lookup failed: %s", exc)
            warnings.append("Elevation lookup failed; try again when online.")
            complete = False

    route = build_route(name, coords, waypoints, elevation_source=source, warnings=warnings)
    # A file that already carries OpenStreetMap points (our own exports) needs no query.
    if fetch_pois and not any(w.source == "osm" for w in waypoints):
        try:
            merged = _merge_osm_pois(route.points, list(route.pois))
            located = overpass.locate_pois(route.points, merged)
            route = route.with_pois(tuple(sorted(located, key=lambda p: p.dist_m)))
        except ServiceUnavailable as exc:
            log.warning("POI lookup failed: %s", exc)
            route = replace(
                route,
                warnings=(*route.warnings, "Water and shelter lookup failed; none were added."),
            )
            complete = False
    return route, complete


# Cache ---------------------------------------------------------------------------


def _read_cache(path: Path) -> Route | None:
    try:
        return Route.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.warning("ignoring unreadable cache entry %s: %s", path.name, exc)
        return None


def _write_cache(path: Path, route: Route) -> None:
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", dir=path.parent, suffix=".tmp", delete=False, encoding="utf-8"
        ) as handle:
            json.dump(route.to_dict(), handle)
        os.replace(handle.name, path)
        entries = sorted(path.parent.glob("*.json"), key=lambda p: p.stat().st_mtime)
        for old in entries[:-CACHE_MAX_FILES]:
            old.unlink(missing_ok=True)
    except OSError as exc:
        log.warning("could not write route cache: %s", exc)


def load_gpx(
    source: str | Path | bytes,
    *,
    name: str | None = None,
    fetch_missing_elevation: bool = True,
    fetch_pois: bool = True,
) -> Route:
    """Load a route from a path or raw bytes. Raises GpxError for unusable input."""
    data = _read_source(source)
    options = f"{PARSER_VERSION}:{fetch_missing_elevation:d}{fetch_pois:d}:"
    key = hashlib.sha256(options.encode() + data).hexdigest()
    path = CACHE_DIR / f"{key}.json"
    route = _read_cache(path)
    if route is None:
        route, complete = _build_from_gpx(data, fetch_missing_elevation, fetch_pois)
        if complete:  # a failed lookup must be retried next time, not remembered
            _write_cache(path, route)

    fallback = "" if isinstance(source, bytes) else Path(source).stem
    if name or (route.name == "Unnamed route" and fallback):
        route = replace(route, name=clean_name(name or fallback) or route.name)
    return route


# Writing -------------------------------------------------------------------------


def _child(parent: ET.Element, tag: str, text: str | None = None, **attrs: str) -> ET.Element:
    element = ET.SubElement(parent, tag, attrs)
    element.text = text
    return element


def route_to_gpx(route: Route) -> str:
    """GPX 1.1 with the track and every POI as a typed waypoint."""
    root = ET.Element(
        "gpx", version="1.1", creator="Trailhead", xmlns="http://www.topografix.com/GPX/1/1"
    )
    _child(_child(root, "metadata"), "name", clean_name(route.name))
    for poi in route.pois:
        wpt = _child(root, "wpt", lat=f"{poi.lat:.7f}", lon=f"{poi.lon:.7f}")
        # Child order is fixed by the GPX schema: name, src, type.
        _child(wpt, "name", clean_name(poi.name))
        _child(wpt, "src", poi.source)
        _child(wpt, "type", poi.type)
    track = _child(root, "trk")
    _child(track, "name", clean_name(route.name))
    segment = _child(track, "trkseg")
    for p in route.points:
        trkpt = _child(segment, "trkpt", lat=f"{p.lat:.7f}", lon=f"{p.lon:.7f}")
        if route.has_elevation:
            _child(trkpt, "ele", f"{p.ele:.2f}")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")

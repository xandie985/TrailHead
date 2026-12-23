"""Pre-departure check: what will actually work without a network."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from trailhead import config
from trailhead.ai.retrieval import GuideError, load_guide
from trailhead.core.models import Route
from trailhead.core.taxonomy import SLEEP_TYPES, WATER_TYPES
from trailhead.services.gpx_io import route_bbox

Status = Literal["ok", "warn", "missing"]


@dataclass(frozen=True, slots=True)
class ReadinessItem:
    key: str
    label: str
    status: Status
    detail: str
    required: bool


def is_ready(items: Sequence[ReadinessItem]) -> bool:
    """True only if every required item is fully ok."""
    return all(item.status == "ok" for item in items if item.required)


def check_readiness(
    route: Route | None,
    *,
    llm_ready: bool,
    asr_ready: bool,
    static_dir: Path | None = None,
) -> list[ReadinessItem]:
    return [
        _route_item(route),
        _elevation_item(route),
        _poi_item(route, "water", "Water points", WATER_TYPES),
        _poi_item(route, "shelter", "Huts and shelters", SLEEP_TYPES),
        _basemap_item(route, static_dir or config.STATIC_DIR),
        _first_aid_item(),
        _model_item("llm", "Language model (optional)", llm_ready, "answers come from the guide"),
        _model_item("asr", "Speech recognition (optional)", asr_ready, "journal notes are typed"),
    ]


def _route_item(route: Route | None) -> ReadinessItem:
    if route is None:
        return ReadinessItem("route", "Route", "missing", "No route is loaded.", True)
    detail = f"{route.name}: {route.stats.distance_m / 1000:.1f} km"
    return ReadinessItem("route", "Route", "ok", detail, True)


def _elevation_item(route: Route | None) -> ReadinessItem:
    if route is None:
        status, detail = "missing", "No route is loaded."
    elif route.has_elevation:
        source = (
            "the GPX file" if route.elevation_source == "gpx" else "the Open-Meteo terrain model"
        )
        status, detail = "ok", f"From {source}."
    else:
        status, detail = "warn", "No elevation data: climb and time estimates ignore slopes."
    return ReadinessItem("elevation", "Elevation profile", status, detail, False)


def _poi_item(route: Route | None, key: str, label: str, types: Sequence[str]) -> ReadinessItem:
    if route is None:
        return ReadinessItem(key, label, "missing", "No route is loaded.", False)
    count = sum(poi.type in types for poi in route.pois)
    if count:
        return ReadinessItem(key, label, "ok", f"{count} mapped near the route.", False)
    detail = "None mapped near the route. Plan to carry what you need."
    return ReadinessItem(key, label, "warn", detail, False)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _basemap_item(route: Route | None, static_dir: Path) -> ReadinessItem:
    def item(status: Status, detail: str) -> ReadinessItem:
        return ReadinessItem("basemap", "Offline map", status, detail, True)

    folder = static_dir / "basemap"
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        path = folder / str(manifest["file"])
        west, south, east, north = map(float, manifest["bbox"])
        expected = str(manifest["sha256"]).lower()
        if not path.is_file():
            return item("missing", f"Map file {path.name} is not there.")
        if _sha256(path) != expected:
            return item("missing", "Map file is damaged or outdated (checksum mismatch).")
    except FileNotFoundError:
        return item("missing", "No offline map is bundled.")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return item("missing", f"Map manifest is unreadable: {exc}")

    if route is None:
        return item("missing", "No route to check the map against.")
    r_west, r_south, r_east, r_north = route_bbox(route.points)
    if r_west < west or r_south < south or r_east > east or r_north > north:
        return item("missing", "The offline map does not cover this whole route.")
    return item("ok", "Covers the whole route.")


def _first_aid_item() -> ReadinessItem:
    def item(status: Status, detail: str) -> ReadinessItem:
        return ReadinessItem("first_aid", "First-aid guide", status, detail, True)

    try:
        sections = load_guide().sections
    except GuideError as exc:
        return item("missing", f"Guide could not be loaded: {exc}")
    if not sections:
        return item("missing", "Guide is empty.")
    return item("ok", f"{len(sections)} sections available offline.")


def _model_item(key: str, label: str, ready: bool, fallback: str) -> ReadinessItem:
    if ready:
        return ReadinessItem(key, label, "ok", "Loaded on this device.", False)
    return ReadinessItem(key, label, "warn", f"Not available; {fallback}.", False)

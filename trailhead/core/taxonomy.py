"""Point-of-interest types: one table for labels, map glyphs, colours and roles.

The old prototype kept several diverging icon maps, so user-tagged "hazard" points had no
styling at all. Every consumer now goes through `describe`, which never fails.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Category = Literal["water", "sleep", "exit", "view", "hazard", "other"]


@dataclass(frozen=True, slots=True)
class PoiType:
    key: str
    label: str
    icon: str
    """Short map glyph."""
    color: str
    """Hex colour for markers."""
    category: Category


_WATER_COLOR = "#1d6fb8"
_SLEEP_COLOR = "#2e7d32"
_EXIT_COLOR = "#c62828"
_VIEW_COLOR = "#6a4c93"
_OTHER_COLOR = "#616161"

POI_TYPES: dict[str, PoiType] = {
    t.key: t
    for t in (
        PoiType("drinking_water", "Drinking water", "💧", _WATER_COLOR, "water"),
        PoiType("water_point", "Water point", "🚰", _WATER_COLOR, "water"),
        PoiType("fountain", "Fountain", "⛲", _WATER_COLOR, "water"),
        PoiType("spring", "Spring (treat before drinking)", "💦", _WATER_COLOR, "water"),
        PoiType("alpine_hut", "Alpine hut", "🏡", _SLEEP_COLOR, "sleep"),
        PoiType("wilderness_hut", "Wilderness hut", "🛖", _SLEEP_COLOR, "sleep"),
        PoiType("camp_site", "Camp site", "⛺", _SLEEP_COLOR, "sleep"),
        PoiType("shelter", "Shelter", "☂", _SLEEP_COLOR, "sleep"),
        PoiType("bus_stop", "Bus stop", "🚌", _EXIT_COLOR, "exit"),
        PoiType("parking", "Parking", "🅿", _EXIT_COLOR, "exit"),
        PoiType("phone", "Emergency phone", "📞", _EXIT_COLOR, "exit"),
        PoiType("viewpoint", "Viewpoint", "👁", _VIEW_COLOR, "view"),
        PoiType("peak", "Peak", "▲", _VIEW_COLOR, "view"),
        PoiType("hazard", "Hazard", "⚠", "#ef6c00", "hazard"),
        PoiType("other", "Point of interest", "📍", _OTHER_COLOR, "other"),
    )
}


def _keys(category: Category) -> frozenset[str]:
    return frozenset(k for k, t in POI_TYPES.items() if t.category == category)


WATER_TYPES = _keys("water")
SLEEP_TYPES = _keys("sleep")
EXIT_TYPES = _keys("exit")


def describe(poi_type: str) -> PoiType:
    """Styling for any type string; unknown types get the neutral 'other' styling."""
    known = POI_TYPES.get(poi_type)
    if known:
        return known
    other = POI_TYPES["other"]
    label = poi_type.replace("_", " ").strip().capitalize()
    if not label or label.lower() == "unknown":
        label = other.label
    return PoiType(poi_type, label, other.icon, other.color, other.category)

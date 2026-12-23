from __future__ import annotations

import re

import pytest

from trailhead.core.taxonomy import EXIT_TYPES, POI_TYPES, SLEEP_TYPES, WATER_TYPES, describe

LEGACY = [
    "drinking_water", "water_point", "fountain", "spring", "alpine_hut", "wilderness_hut",
    "camp_site", "shelter", "viewpoint", "peak", "phone", "hazard", "bus_stop", "parking",
]  # fmt: skip


@pytest.mark.parametrize("key", LEGACY)
def test_every_known_type_has_styling(key):
    info = describe(key)
    assert info.key == key and info.label and info.icon
    assert re.fullmatch(r"#[0-9a-f]{6}", info.color)


@pytest.mark.parametrize("key", ["unknown", "", "charging_station"])
def test_unknown_types_get_a_safe_default(key):
    info = describe(key)
    assert info.category == "other" and info.label
    assert info.color == POI_TYPES["other"].color


def test_groups_are_disjoint_and_consistent():
    assert not (WATER_TYPES & SLEEP_TYPES | WATER_TYPES & EXIT_TYPES | SLEEP_TYPES & EXIT_TYPES)
    assert "spring" in WATER_TYPES and "shelter" in SLEEP_TYPES and "bus_stop" in EXIT_TYPES

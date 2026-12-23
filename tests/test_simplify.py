from __future__ import annotations

import pytest

from trailhead.core.filtering import Fix
from trailhead.core.simplify import douglas_peucker

M_PER_DEG = 111_195.0


def path(*north_east):
    return [
        Fix(i, 46 + n / M_PER_DEG, 11 + e / 77_240, None) for i, (n, e) in enumerate(north_east)
    ]


def test_trivial_inputs():
    assert douglas_peucker([], 5) == []
    assert douglas_peucker(path((0, 0)), 5) == [0]
    assert douglas_peucker(path((0, 0), (0, 0)), 5) == [0, 1]


def test_tolerance_decides_what_survives():
    points = path((0, 0), (50, 3), (100, 0), (150, 40), (200, 0))
    assert douglas_peucker(points, 10) == [0, 2, 3, 4]
    assert douglas_peucker(points, 100) == [0, 4]


def test_out_and_back_keeps_the_turnaround():
    assert douglas_peucker(path((0, 0), (500, 0), (0, 0)), 5) == [0, 1, 2]
    assert douglas_peucker(path((0, 0), (500, 0), (100, 0)), 5) == [0, 1, 2]


def test_long_zigzag_does_not_recurse():
    points = path(*[(i, (i % 2) * 10) for i in range(5000)])
    assert len(douglas_peucker(points, 1)) == 5000


def test_bad_input():
    with pytest.raises(ValueError):
        douglas_peucker(path((0, 0), (1, 1), (2, 2)), -1)
    with pytest.raises(ValueError):
        douglas_peucker([Fix(0, float("nan"), 11)] * 3, 1)

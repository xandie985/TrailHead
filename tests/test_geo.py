from __future__ import annotations

import numpy as np
import pytest

from trailhead.core.geo import (
    LocalProjection,
    bearing_deg,
    compass_point,
    format_decimal,
    format_dms,
    format_utm,
    haversine_m,
    utm,
    utm_zone,
)


def test_haversine_one_degree_of_equator():
    assert haversine_m(0, 0, 0, 1) == pytest.approx(111_195.08, abs=0.1)
    assert haversine_m(46, 11, 46, 11) == 0.0


def test_haversine_antipodes_does_not_fail():
    assert haversine_m(0, 0, 0, 180) == pytest.approx(np.pi * 6_371_008.8)


@pytest.mark.parametrize(
    ("lat2", "lon2", "expected"), [(1, 0, 0), (0, 1, 90), (-1, 0, 180), (0, -1, 270)]
)
def test_bearing_cardinals(lat2, lon2, expected):
    assert bearing_deg(0, 0, lat2, lon2) == pytest.approx(expected)


def test_compass_point_wraps_and_rounds():
    assert compass_point(0) == "N"
    assert compass_point(359) == "N"
    assert compass_point(22.5) == "NNE"
    assert compass_point(-90) == "W"


def test_projection_round_trip_and_distance():
    projection = LocalProjection(46.0, 11.0)
    x, y = projection.to_xy(46.01, 11.02)
    assert projection.to_latlon(x, y) == pytest.approx((46.01, 11.02))
    assert np.hypot(x, y) == pytest.approx(haversine_m(46, 11, 46.01, 11.02), rel=1e-4)


def test_projection_accepts_arrays_and_crosses_antimeridian():
    x, _ = LocalProjection(0.0, 179.999).to_xy(np.zeros(2), np.array([179.999, -179.999]))
    assert x[1] == pytest.approx(222.39, abs=0.1)


def test_formats():
    assert format_decimal(46.0734974, -11.1717214) == "46.07350, -11.17172"
    assert format_dms(46.5, -11.25) == "46\u00b030'00.0\"N 11\u00b015'00.0\"W"
    # Rounding must carry into minutes rather than print 60 seconds.
    assert format_dms(0.999999999, 0.0).startswith("1\u00b000'00.0\"N")


@pytest.mark.parametrize(
    ("lat", "lon", "zone", "easting", "northing"),
    [
        (0.0, 0.0, 31, 166_021.443, 0.0),
        # Central meridian at 45 N: northing is k0 times the WGS84 meridian arc (4984944.378 m).
        (45.0, 9.0, 32, 500_000.0, 4_982_950.400),
        (-45.0, 9.0, 32, 500_000.0, 5_017_049.600),
    ],
)
def test_utm_known_values(lat, lon, zone, easting, northing):
    got_zone, _, got_easting, got_northing = utm(lat, lon)
    assert got_zone == zone
    assert got_easting == pytest.approx(easting, abs=0.01)
    assert got_northing == pytest.approx(northing, abs=0.01)


def test_utm_cn_tower():
    assert format_utm(43.642567, -79.387139) == "17T 630084 4833439"


def test_utm_zone_exceptions_and_range():
    assert utm_zone(60.0, 5.0) == 32
    assert utm_zone(78.0, 15.0) == 33
    with pytest.raises(ValueError):
        format_utm(85.0, 0.0)

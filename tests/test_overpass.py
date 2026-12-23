from __future__ import annotations

import pytest
import requests

from trailhead import config
from trailhead.core.models import Poi, TrackPoint
from trailhead.services import overpass
from trailhead.services.overpass import ServiceUnavailable

# Hand-written sample in the shape of an Overpass "out center" reply. Not real map data.
SAMPLE = {
    "elements": [
        {"type": "node", "id": 1, "lat": 46.0, "lon": 11.0, "tags": {"amenity": "drinking_water"}},
        {
            "type": "way",
            "id": 2,
            "center": {"lat": 46.001, "lon": 11.0},
            "tags": {"tourism": "alpine_hut", "name": "Sample Hut"},
        },
        {"type": "node", "id": 3, "lat": 46, "lon": 11, "tags": {"highway": "bus_stop"}},
        {"type": "way", "id": 4, "center": {"lat": 46, "lon": 11}, "tags": {"amenity": "parking"}},
        {
            "type": "node",
            "id": 5,
            "lat": 46,
            "lon": 11,
            "tags": {"natural": "spring", "drinking_water": "no"},
        },
        {
            "type": "node",
            "id": 6,
            "lat": 46,
            "lon": 11,
            "tags": {"amenity": "parking", "access": "private"},
        },
        {
            "type": "node",
            "id": 7,
            "lat": 46,
            "lon": 11,
            "tags": {"amenity": "shelter", "shelter_type": "public_transport"},
        },
        {"type": "way", "id": 8, "tags": {"tourism": "camp_site"}},
    ]
}
BBOX = (10.9, 45.9, 11.1, 46.1)


class Reply:
    def __init__(self, status=200, payload=SAMPLE):
        self.status_code = status
        self.payload = payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        if self.payload is None:
            raise ValueError("not JSON")
        return self.payload


@pytest.fixture
def calls(monkeypatch):
    log = []

    def post(url, **kwargs):
        log.append(kwargs)
        return Reply()

    monkeypatch.setattr(requests, "post", post)
    return log


def test_parsing_keeps_useful_features_only():
    pois = overpass.parse_response(SAMPLE)
    assert [p.type for p in pois] == ["drinking_water", "alpine_hut", "bus_stop", "parking"]
    assert pois[1].name == "Sample Hut" and pois[1].lat == 46.001
    assert pois[0].name == "Drinking water"
    assert pois[1].id == "osm-way-2" and pois[1].source == "osm"


def test_one_identified_post_then_cached(calls):
    first = overpass.fetch_pois(BBOX)
    assert overpass.fetch_pois(BBOX) == first
    assert len(calls) == 1
    assert calls[0]["headers"]["User-Agent"] == config.USER_AGENT
    assert calls[0]["timeout"] > 0
    query = calls[0]["data"]["data"]
    assert "bus_stop" in query and "out center" in query
    assert "(45.90000,10.90000,46.10000,11.10000)" in query


def test_cache_expires(calls, monkeypatch):
    overpass.fetch_pois(BBOX)
    monkeypatch.setattr(overpass, "CACHE_TTL_S", 0)
    overpass.fetch_pois(BBOX)
    assert len(calls) == 2


@pytest.mark.parametrize(
    "reply",
    [
        Reply(429),
        Reply(504),
        Reply(500),
        Reply(payload=None),
        Reply(payload={"elements": [], "remark": "runtime error: Query timed out"}),
    ],
)
def test_failures_raise_and_are_not_cached(monkeypatch, reply):
    monkeypatch.setattr(requests, "post", lambda *a, **k: reply)
    with pytest.raises(ServiceUnavailable):
        overpass.fetch_pois(BBOX)
    monkeypatch.setattr(requests, "post", lambda *a, **k: Reply())
    assert overpass.fetch_pois(BBOX)


def test_huge_area_is_not_queried(calls):
    with pytest.raises(ServiceUnavailable):
        overpass.fetch_pois((0, 0, 10, 10))
    assert not calls


def test_pois_near_route_buffers_by_type():
    points = [TrackPoint(46.0, 11.0, 0, 0), TrackPoint(46.01, 11.0, 0, 1112)]
    off = 0.004  # about 300 m east
    pois = [
        Poi("a", 46.008, 11.0 + off, "alpine_hut", "hut", "osm"),
        Poi("b", 46.002, 11.0 + off, "peak", "peak", "osm"),
        Poi("c", 46.001, 11.0, "spring", "spring", "osm"),
    ]
    near = overpass.pois_near_route(points, pois)
    assert [p.id for p in near] == ["c", "a"]
    assert near[1].dist_m == pytest.approx(890, abs=5)
    assert near[1].offset_m == pytest.approx(309, abs=5)
    assert [p.id for p in overpass.pois_near_route(points, pois, by_type={"peak": 400})][1] == "b"
    assert overpass.pois_near_route(points, []) == []
    assert overpass.pois_near_route([], pois) == []


def test_clean_name():
    assert overpass.clean_name(" a\x00\nb\t c ") == "a b c"
    assert len(overpass.clean_name("x" * 200)) == 80

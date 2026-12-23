from __future__ import annotations

import copy

import pytest

from trailhead.storage import session
from trailhead.storage.session import SessionError, SessionStore


def test_stores_share_nothing():
    a, b = SessionStore(), SessionStore()
    a.add_waypoint(46, 11, "hazard", "x")
    a.add_journal("note", 46, 11)
    assert b.waypoints == [] and b.journal == []
    clone = copy.deepcopy(a)
    clone.clear_waypoints()
    assert len(a.waypoints) == 1


def test_ids_are_never_reused():
    store = SessionStore()
    first = store.add_waypoint(46, 11, "spring", "a")
    assert store.remove_waypoint(first.id)
    assert not store.remove_waypoint(first.id)
    second = store.add_waypoint(46, 11, "spring", "b")
    store.clear_waypoints()
    third = store.add_waypoint(46, 11, "spring", "c")
    assert len({first.id, second.id, third.id}) == 3
    restored = SessionStore.from_json(store.to_json())
    assert restored.add_waypoint(46, 11, "spring", "d").id not in {first.id, second.id, third.id}


def test_json_round_trip():
    store = SessionStore()
    store.add_waypoint(46.1, 11.2, "hazard", "Loose rock")
    store.add_journal("Saw an ibex – wow", 46.1, 11.2, ele=900, dist_m=120, origin="voice")
    store.add_journal("no elevation", 46.1, 11.2)
    assert SessionStore.from_json(store.to_json()) == store


def test_waypoints_are_placed_on_the_route(trento_route):
    store = SessionStore()
    p = trento_route.points[100]
    store.add_waypoint(p.lat, p.lon, "hazard", "here")
    (poi,) = store.waypoint_pois(trento_route.points)
    assert poi.source == "user" and poi.offset_m < 1
    assert poi.dist_m == pytest.approx(p.dist_m, abs=1)
    assert store.waypoint_pois(()) == tuple(store.waypoints)


def test_bounds(monkeypatch):
    monkeypatch.setattr(session, "MAX_WAYPOINTS", 1)
    monkeypatch.setattr(session, "MAX_JOURNAL_ENTRIES", 1)
    store = SessionStore()
    assert len(store.add_waypoint(46, 11, "spring", "n" * 500).name) == 80
    store.add_journal("x" * session.MAX_TEXT_CHARS, 46, 11)
    with pytest.raises(SessionError):
        store.add_waypoint(46, 11, "spring", "two")
    with pytest.raises(SessionError):
        store.add_journal("two", 46, 11)


@pytest.mark.parametrize(
    ("text", "lat", "kwargs"),
    [
        ("  ", 46, {}),
        ("x" * 2001, 46, {}),
        ("x", float("nan"), {}),
        ("x", 95, {}),
        ("x", 46, {"ele": float("inf")}),
        ("x", 46, {"origin": "robot"}),
    ],
)
def test_bad_entries_refused(text, lat, kwargs):
    store = SessionStore()
    with pytest.raises(SessionError):
        store.add_journal(text, lat, 11, **kwargs)
    assert store.journal == []


@pytest.mark.parametrize(
    "text",
    ["", "[]", "{}", '{"next_id": 1, "waypoints": [{}], "journal": []}', "null"],
)
def test_invalid_json_refused(text):
    with pytest.raises(SessionError):
        SessionStore.from_json(text)

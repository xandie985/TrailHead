from __future__ import annotations

import pytest

from trailhead import config
from trailhead.core.models import Poi
from trailhead.services import elevation_api, gpx_io, overpass
from trailhead.services.gpx_io import GpxError, build_route, load_gpx, route_to_gpx


def gpx(body: str) -> bytes:
    return f'<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1">{body}</gpx>'.encode()


def trkpt(lat, lon, ele=None, tag="trkpt") -> str:
    inner = "" if ele is None else f"<ele>{ele}</ele>"
    return f'<{tag} lat="{lat}" lon="{lon}">{inner}</{tag}>'


def track(*points: str) -> str:
    return f"<trk><trkseg>{''.join(points)}</trkseg></trk>"


LINE = track(trkpt(46.0, 11.0, 100), trkpt(46.001, 11.0, 110), trkpt(46.002, 11.0, 120))


def load(data: bytes, **kwargs):
    options = {"fetch_missing_elevation": False, "fetch_pois": False, **kwargs}
    return load_gpx(data, **options)


def test_bundled_route(trento_route):
    assert trento_route.name == "Trento loop"
    assert len(trento_route.points) == 252
    assert 3000 < trento_route.stats.distance_m < 4000
    assert trento_route.stats.gain_m > 200
    assert sorted(p.type for p in trento_route.pois) == [
        "drinking_water",
        "drinking_water",
        "peak",
        "viewpoint",
    ]
    assert all(p.source == "osm" and p.offset_m < 150 for p in trento_route.pois)
    assert trento_route.checkpoints[0].name == "Start"
    assert trento_route.checkpoints[-1].name == "End"


@pytest.mark.parametrize(
    "payload",
    [
        (
            b'<?xml version="1.0"?><!DOCTYPE gpx [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]>'
            b"<gpx><trk><name>&b;</name></trk></gpx>"
        ),
        b'<!DOCTYPE gpx SYSTEM "file:///etc/passwd"><gpx/>',
        '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE gpx [<!ENTITY a "x">]><gpx/>'.encode(
            "utf-16"
        ),
    ],
    ids=["billion-laughs", "external-dtd", "utf16"],
)
def test_dtd_and_entities_rejected(payload):
    with pytest.raises(GpxError, match="DTD"):
        load(payload)


def test_oversized_file_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MAX_GPX_BYTES", 100)
    path = tmp_path / "big.gpx"
    path.write_bytes(gpx(LINE))
    for source in (path, gpx(LINE)):
        with pytest.raises(GpxError, match="limit"):
            load(source)


def test_too_many_points_rejected(monkeypatch):
    monkeypatch.setattr(config, "MAX_GPX_POINTS", 2)
    with pytest.raises(GpxError, match="more than 2 points"):
        load(gpx(LINE))


@pytest.mark.parametrize(
    "bad",
    [
        trkpt("nan", 11),
        trkpt(46, "inf"),
        trkpt(91, 11),
        trkpt(46, 181),
        trkpt(46, 11, "NaN"),
        trkpt("abc", 11),
        "<trkpt/>",
    ],
)
def test_bad_values_rejected(bad):
    with pytest.raises(GpxError):
        load(gpx(track(trkpt(46, 11), bad)))


@pytest.mark.parametrize("data", [b"", b"not xml", b"<kml/>", gpx(""), gpx(track(trkpt(46, 11)))])
def test_unusable_files(data):
    with pytest.raises(GpxError):
        load(data)


def test_absurdly_long_route_rejected():
    zigzag = [trkpt(-80 if i % 2 else 80, 11) for i in range(500)]
    with pytest.raises(GpxError, match="km limit"):
        load(gpx(track(*zigzag)))


def test_missing_file(tmp_path):
    with pytest.raises(GpxError):
        load(tmp_path / "nope.gpx")


def test_waypoints_are_not_a_track():
    with pytest.raises(GpxError, match="waypoints"):
        load(gpx('<wpt lat="46" lon="11"/><wpt lat="46.1" lon="11"/>'))


def test_route_only_file():
    body = "<rte><name>R</name>" + trkpt(46, 11, tag="rtept") + trkpt(46.01, 11, tag="rtept")
    route = load(gpx(body + "</rte>"))
    assert (route.name, len(route.points)) == ("R", 2)


def test_multiple_tracks_and_segments_are_joined_and_reported():
    body = (
        "<trk><trkseg>"
        + trkpt(46.0, 11)
        + trkpt(46.001, 11)
        + "</trkseg><trkseg>"
        + trkpt(46.001, 11)
        + "</trkseg></trk>"
        + track(trkpt(46.01, 11), trkpt(46.011, 11))
    )
    route = load(gpx(body))
    assert len(route.points) == 5
    assert any("2 tracks" in w for w in route.warnings)
    assert any("gaps" in w for w in route.warnings)


def test_prefixed_namespace_and_utf16():
    text = (
        '<?xml version="1.0" encoding="UTF-16"?><g:gpx xmlns:g="http://www.topografix.com/GPX/1/1">'
        '<g:trk><g:name>Höhenweg</g:name><g:trkseg><g:trkpt lat="46" lon="11"/>'
        '<g:trkpt lat="46.01" lon="11"/></g:trkseg></g:trk></g:gpx>'
    )
    assert load(text.encode("utf-16")).name == "Höhenweg"


def test_some_missing_elevation_is_interpolated():
    route = load(gpx(track(trkpt(46.0, 11, 100), trkpt(46.001, 11), trkpt(46.002, 11, 200))))
    assert route.elevation_source == "gpx"
    assert route.points[1].ele == pytest.approx(150, abs=0.1)
    assert any("interpolated" in w for w in route.warnings)


NO_ELE = gpx(track(trkpt(46.0, 11), trkpt(46.001, 11), trkpt(46.002, 11)))


def test_no_elevation_is_explicit():
    route = load(NO_ELE)
    assert route.elevation_source == "none" and not route.has_elevation
    assert any("No elevation" in w for w in route.warnings)
    assert "<ele>" not in route_to_gpx(route)


def test_elevation_is_fetched(monkeypatch):
    monkeypatch.setattr(
        elevation_api, "fetch_elevations", lambda coords: [500.0 + i for i in range(len(coords))]
    )
    route = load(NO_ELE, fetch_missing_elevation=True)
    assert route.elevation_source == "open-meteo"
    assert route.points[0].ele == 500.0


def test_failed_elevation_lookup_is_reported_and_retried(monkeypatch):
    def fail(coords):
        raise overpass.ServiceUnavailable("down")

    monkeypatch.setattr(elevation_api, "fetch_elevations", fail)
    route = load(NO_ELE, fetch_missing_elevation=True)
    assert route.elevation_source == "none"
    assert any("lookup failed" in w for w in route.warnings)

    monkeypatch.setattr(elevation_api, "fetch_elevations", lambda c: [10.0] * len(c))
    assert load(NO_ELE, fetch_missing_elevation=True).elevation_source == "open-meteo"


def test_pois_fetched_filtered_and_failure_reported(monkeypatch):
    near = Poi("osm-node-1", 46.001, 11.0005, "spring", "S", "osm")
    far = Poi("osm-node-2", 46.001, 11.05, "spring", "far", "osm")
    monkeypatch.setattr(overpass, "fetch_pois", lambda bbox: [near, far])
    route = load(gpx(LINE), fetch_pois=True)
    assert [p.id for p in route.pois] == ["osm-node-1"]

    def fail(bbox):
        raise overpass.ServiceUnavailable("429")

    monkeypatch.setattr(overpass, "fetch_pois", fail)
    other = load(gpx(LINE + "<!-- other content -->"), fetch_pois=True)
    assert other.pois == ()
    assert any("shelter lookup failed" in w for w in other.warnings)


def test_cache_is_keyed_by_content_not_file_name(tmp_path):
    path = tmp_path / "track.gpx"
    path.write_bytes(gpx(LINE))
    first = load(path)
    path.write_bytes(gpx(track(trkpt(47, 11), trkpt(47.001, 11))))
    second = load(path)
    assert first.points[0].lat == 46 and second.points[0].lat == 47
    assert first.name == "track"
    assert load(path) == second
    assert len(list(gpx_io.CACHE_DIR.glob("*.json"))) == 2


def test_corrupt_cache_entry_is_reparsed():
    route = load(gpx(LINE))
    next(gpx_io.CACHE_DIR.glob("*.json")).write_text("{broken")
    assert load(gpx(LINE)) == route


def test_untrusted_names_are_plain_and_capped():
    body = f'<wpt lat="46" lon="11"><name>&lt;b&gt;{"x" * 500}&#10;y</name></wpt>'
    poi = load(gpx(body + LINE)).pois[0]
    assert poi.name.startswith("<b>") and len(poi.name) == 80
    assert (poi.type, poi.source) == ("waypoint", "gpx")


def test_round_trip(trento_route):
    custom = Poi("user-1", 46.0735, 11.172, "hazard", "Loose <rock> & mud", "user")
    route = trento_route.with_pois((*trento_route.pois, custom))
    again = load(route_to_gpx(route).encode())
    assert again.name == route.name
    assert [(p.lat, p.lon, p.ele) for p in again.points] == [
        pytest.approx((p.lat, p.lon, p.ele), abs=0.01) for p in route.points
    ]
    assert sorted((p.type, p.source, p.name) for p in again.pois) == sorted(
        (p.type, p.source, p.name) for p in route.pois
    )
    assert again.stats.gain_m == pytest.approx(route.stats.gain_m, abs=1)


def test_checkpoints_are_interpolated():
    route = build_route("x", [(46.0, 11.0, 0.0), (46.0225, 11.0, 250.0)])
    names = [c.name for c in route.checkpoints]
    assert names == ["Start", "km 1", "km 2", "End"]
    assert route.checkpoints[1].dist_m == 1000
    assert route.checkpoints[1].ele == pytest.approx(100, abs=1)


@pytest.mark.parametrize("points", [[], [(46.0, 11.0, None)]])
def test_build_route_needs_two_points(points):
    with pytest.raises(GpxError):
        build_route("x", points)


def test_duplicate_points_are_harmless():
    route = build_route("x", [(46.0, 11.0, 5.0)] * 3)
    assert route.stats.distance_m == 0
    assert [c.name for c in route.checkpoints] == ["Start", "End"]


def test_route_across_the_180th_meridian_is_refused():
    with pytest.raises(GpxError, match="180"):
        build_route("Taveuni", [(-16.8, 179.98, 5.0), (-16.8, -179.98, 5.0)])


def test_cached_route_equals_the_parsed_one(tmp_path, monkeypatch):
    monkeypatch.setattr(gpx_io, "CACHE_DIR", tmp_path)
    source = config.ROUTES_DIR / "trento-loop.gpx"
    first = load_gpx(source, fetch_missing_elevation=False, fetch_pois=False)
    assert list(tmp_path.glob("*.json"))
    assert load_gpx(source, fetch_missing_elevation=False, fetch_pois=False) == first

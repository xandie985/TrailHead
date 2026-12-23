from __future__ import annotations

import hashlib
import json

import pytest

from trailhead.services import readiness
from trailhead.services.gpx_io import route_bbox
from trailhead.services.readiness import ReadinessItem, check_readiness, is_ready

PAYLOAD = b"not a real basemap, only bytes to hash"
REAL_FIRST_AID_ITEM = readiness._first_aid_item


@pytest.fixture(autouse=True)
def guide_ok(monkeypatch):
    """Keep the other checks independent of the guide's content."""
    monkeypatch.setattr(
        readiness, "_first_aid_item", lambda: ReadinessItem("first_aid", "g", "ok", "", True)
    )


def make_basemap(static_dir, bbox, sha256=None):
    folder = static_dir / "basemap"
    folder.mkdir()
    (folder / "map.pmtiles").write_bytes(PAYLOAD)
    manifest = {
        "file": "map.pmtiles",
        "bbox": list(bbox),
        "sha256": sha256 or hashlib.sha256(PAYLOAD).hexdigest(),
    }
    (folder / "manifest.json").write_text(json.dumps(manifest))


def run(route, static_dir):
    items = check_readiness(route, llm_ready=False, asr_ready=True, static_dir=static_dir)
    return {i.key: i for i in items}


def test_ready(trento_route, tmp_path):
    make_basemap(tmp_path, route_bbox(trento_route.points, 100))
    items = run(trento_route, tmp_path)
    assert items["basemap"].status == "ok"
    assert items["water"].status == "ok"
    assert items["shelter"].status == "warn"
    assert items["llm"].status == "warn" and items["asr"].status == "ok"
    assert is_ready(list(items.values()))


def test_hash_mismatch(trento_route, tmp_path):
    make_basemap(tmp_path, route_bbox(trento_route.points, 100), sha256="0" * 64)
    items = run(trento_route, tmp_path)
    assert items["basemap"].status == "missing" and "checksum" in items["basemap"].detail
    assert not is_ready(list(items.values()))


def test_bbox_not_covering(trento_route, tmp_path):
    west, south, east, north = route_bbox(trento_route.points)
    make_basemap(tmp_path, (west, south, east - 0.001, north))
    item = run(trento_route, tmp_path)["basemap"]
    assert item.status == "missing" and "cover" in item.detail


def test_no_basemap_and_bad_manifest(trento_route, tmp_path):
    assert run(trento_route, tmp_path)["basemap"].status == "missing"
    (tmp_path / "basemap").mkdir()
    (tmp_path / "basemap" / "manifest.json").write_text("{")
    assert "unreadable" in run(trento_route, tmp_path)["basemap"].detail


def test_no_route(tmp_path):
    make_basemap(tmp_path, (0, 0, 1, 1))
    items = run(None, tmp_path)
    assert items["route"].status == "missing"
    assert items["basemap"].status == "missing"
    assert not is_ready(list(items.values()))


def test_bundled_guide_loads():
    item = REAL_FIRST_AID_ITEM()
    assert item.status == "ok" and "sections" in item.detail


def test_broken_guide_is_reported(monkeypatch):
    def fail():
        raise readiness.GuideError("malformed")

    monkeypatch.setattr(readiness, "load_guide", fail)
    item = REAL_FIRST_AID_ITEM()
    assert item.status == "missing" and "malformed" in item.detail

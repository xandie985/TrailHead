"""What a hostile or careless client can send to a shared server."""

import json
import os
import time

import pytest
from fastapi.testclient import TestClient

from trailhead.ai import guide
from trailhead.ai.story import build_story
from trailhead.services.throttle import TokenBucket
from trailhead.storage.session import SessionStore
from trailhead.ui.files import remove_old_files
from trailhead.ui.guard import MAX_BODY_BYTES, RequestGuard


async def _echo(scope, receive, send):
    message = await receive()
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": message["body"]})


@pytest.fixture
def guarded():
    return TestClient(RequestGuard(_echo))


def test_ordinary_event_data_passes_unchanged(guarded):
    body = json.dumps({"data": ["see http://example.org", {"path": "/tmp/a.gpx"}]})
    response = guarded.post("/gradio_api/queue/join", content=body)
    assert (response.status_code, response.text) == (200, body)


@pytest.mark.parametrize("path", ["http://example.org/a", " HTTPS://example.org/a"])
def test_file_given_as_web_address_is_refused(guarded, path):
    body = json.dumps({"data": [[{"path": path}]]})
    assert guarded.post("/gradio_api/queue/join", content=body).status_code == 400


def test_escaped_web_address_is_refused(guarded):
    body = '{"data": [{"path": "\\u0068ttp://example.org/a"}]}'
    assert guarded.post("/gradio_api/queue/join", content=body).status_code == 400


def test_oversized_and_deeply_nested_bodies_are_refused(guarded):
    big = b"x" * (MAX_BODY_BYTES + 1)
    assert guarded.post("/gradio_api/queue/join", content=big).status_code == 413
    assert guarded.post("/gradio_api/upload", content=big).status_code == 200
    nested = b"[" * 200_000
    assert guarded.post("/gradio_api/queue/join", content=nested).status_code == 400


@pytest.mark.parametrize("word", ["swell", "droop", "slurr", "bleeding "])
def test_long_question_is_answered_quickly(word):
    started = time.perf_counter()
    list(guide.stream_reply(word * 20_000, []))
    assert time.perf_counter() - started < 1


def test_old_uploads_are_removed_and_new_ones_kept(tmp_path):
    old, new = tmp_path / "a" / "old.gpx", tmp_path / "b" / "new.gpx"
    for path in (old, new):
        path.parent.mkdir()
        path.write_text("x")
    hours_ago = time.time() - 7200
    for path in (old, old.parent):
        os.utime(path, (hours_ago, hours_ago))
    remove_old_files([tmp_path, tmp_path / "missing"], max_age_s=3600)
    assert not old.exists()
    assert new.exists()


def test_bucket_refuses_once_empty_and_refills():
    bucket = TokenBucket(capacity=2, refill_s=0.05)
    assert [bucket.take() for _ in range(3)] == [True, True, False]
    time.sleep(0.06)
    assert bucket.take()


def test_report_cannot_embed_images_or_links():
    store = SessionStore()
    store.add_journal("![t](http://evil.invalid/a.png) <img src=x>", 46, 11, dist_m=0.0)
    markdown = build_story(None, store.journal, "summary").markdown
    assert "](" not in markdown
    assert "<img" not in markdown.replace("\\<", "")

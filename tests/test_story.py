from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from trailhead.ai.llm import LlamaBackend
from trailhead.ai.story import AI_LABEL, TEMPLATE_LABEL, build_story
from trailhead.core.models import Route, RouteStats


@dataclass
class Entry:
    created_at: str
    dist_m: float
    text: str


def make_route(elevation_source: str = "gpx") -> Route:
    stats = RouteStats(12345.0, 678.0, 600.0, 900.0, 1600.0, 4 * 3600 + 5 * 60)
    return Route("Test loop", (), (), (), stats, elevation_source)  # type: ignore[arg-type]


ENTRIES = [
    Entry("2026-07-02T12:00:00+00:00", 5000.0, "Second note"),
    Entry("2026-07-02T10:00:00+00:00", 1000.0, "Marmots!\nTwo of them."),
]


@pytest.mark.parametrize("style", ["summary", "post"])
def test_template_uses_stats_and_quotes_in_route_order(style: str) -> None:
    story = build_story(make_route(), ENTRIES, style)  # type: ignore[arg-type]
    assert story.mode == "template" and TEMPLATE_LABEL in story.markdown
    assert "12.3 km" in story.markdown and "678 m" in story.markdown
    assert "4 h 05 min" in story.markdown
    assert "> Marmots!\n> Two of them." in story.markdown
    assert story.markdown.index("Marmots") < story.markdown.index("Second note")


def test_empty_journal_and_no_route() -> None:
    assert "No journal entries" in build_story(make_route(), [], "summary").markdown
    assert "No route loaded" in build_story(None, [], "post").markdown


def test_missing_elevation_is_not_reported_as_zero() -> None:
    markdown = build_story(make_route("none"), [], "summary").markdown
    assert "not available" in markdown and "Ascent" not in markdown


def test_unknown_style_rejected() -> None:
    with pytest.raises(ValueError):
        build_story(None, [], "novel")  # type: ignore[arg-type]


class Model:
    def create_chat_completion(self, *, messages: list[dict[str, str]], **_: Any) -> Any:
        assert "Marmots" in messages[0]["content"]
        return iter([{"choices": [{"delta": {"content": "A fine day."}}]}])


def test_generated_story_is_labelled() -> None:
    backend = LlamaBackend(loader=lambda r, f: Model())
    story = build_story(make_route(), ENTRIES, "post", generate=True, backend=backend)
    assert story.mode == "generated"
    assert story.markdown == f"{AI_LABEL}\n\nA fine day."


def test_model_failure_gives_labelled_template() -> None:
    def broken(repo: str, filename: str) -> Any:
        raise OSError("offline")

    story = build_story(
        make_route(), [], "summary", generate=True, backend=LlamaBackend(loader=broken)
    )
    assert story.mode == "template" and "AI version unavailable" in story.markdown

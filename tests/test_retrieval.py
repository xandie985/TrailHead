from __future__ import annotations

from pathlib import Path

import pytest

from trailhead.ai.retrieval import (
    Bm25Index,
    GuideError,
    load_guide,
    read_guide,
    retrieve,
    stem,
    tokenize,
)


@pytest.mark.parametrize("query", ["", "   ", "?!", "the and of", "🙂", "x" * 5000])
def test_empty_or_contentless_queries_abstain(query: str) -> None:
    assert retrieve(query) == []


@pytest.mark.parametrize(
    "query", ["what is the weather in paris", "recommend a good movie", "python sort a list"]
)
def test_off_topic_queries_abstain(query: str) -> None:
    assert retrieve(query) == []


@pytest.mark.parametrize(
    ("query", "section_id"),
    [
        ("chest pain and trouble breathing", "heart_stroke_cpr"),
        ("bit by snake", "snakebite"),
        ("twisted my ankle", "sprain_strain"),
        ("how do i put on a tourniquet", "severe_bleeding"),
        ("he is throwing up and has a headache at 3500 m", "altitude_illness"),
        ("stroke", "heart_stroke_cpr"),
        ("heat stroke", "heat_illness"),
    ],
)
def test_lay_queries_find_their_section(query: str, section_id: str) -> None:
    assert retrieve(query)[0].section.id == section_id


def test_hits_are_ordered_and_limited() -> None:
    hits = retrieve("cold wet shivering and numb white fingers", k=2)
    assert 1 <= len(hits) <= 2
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)
    assert retrieve("snake bite", k=0) == []


def test_synonyms_can_be_switched_off() -> None:
    query = "an adder got me"
    plain = Bm25Index(load_guide().sections, use_synonyms=False, min_score=0, min_coverage=0)
    expanded = Bm25Index(load_guide().sections, min_score=0, min_coverage=0)
    assert expanded.search(query)[0].section.id == "snakebite"
    assert plain.search(query)[0].score < expanded.search(query)[0].score


def test_stem_merges_inflections() -> None:
    assert stem("bleeding") == stem("bleeds")
    assert stem("injuries") == stem("injury")
    assert tokenize("It's bleeding!") == ["bleed"]


def test_index_rejects_empty_corpus() -> None:
    with pytest.raises(ValueError):
        Bm25Index([])


@pytest.mark.parametrize("content", ["not json", "{}", '{"sections": [], "disclaimer": "d"}'])
def test_broken_guide_raises_typed_error(tmp_path: Path, content: str) -> None:
    path = tmp_path / "guide.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(GuideError):
        read_guide(path)


def test_missing_guide_raises_typed_error(tmp_path: Path) -> None:
    with pytest.raises(GuideError):
        read_guide(tmp_path / "absent.json")


@pytest.mark.parametrize(
    "query",
    [
        "Headache and nausea at 3,200 m",
        "headache and nausea at 3200m",
        "headache at 3.200 metres",
        "dizzy and sick at 12,000 ft",
    ],
)
def test_heights_in_any_format_point_to_altitude_illness(query):
    assert retrieve(query)[0].section.id == "altitude_illness"

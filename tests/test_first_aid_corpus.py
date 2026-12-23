from __future__ import annotations

from urllib.parse import urlparse

import pytest

from trailhead.ai.guide import EMERGENCY_LINE, answer, is_red_flag
from trailhead.ai.retrieval import load_guide, retrieve

GUIDE = load_guide()
RED_FLAGS = [(s.id, flag) for s in GUIDE.sections for flag in s.red_flags]
PLAIN_QUERIES = {
    "severe_bleeding": "severe bleeding",
    "wounds_blisters": "blister on my heel",
    "sprain_strain": "sprained ankle",
    "fracture": "broken arm",
    "head_spine": "head and neck injury",
    "hypothermia": "hypothermia",
    "frostbite": "frostbite",
    "heat_illness": "heat exhaustion",
    "altitude_illness": "altitude sickness",
    "heart_stroke_cpr": "chest pain",
    "anaphylaxis_stings": "wasp sting",
    "snakebite": "snake bite",
    "ticks": "tick bite",
    "lightning": "lightning",
    "dehydration_water": "purify stream water",
    "rescue": "call mountain rescue",
}


def test_schema() -> None:
    assert "not been reviewed by a medical professional" in GUIDE.disclaimer
    assert 12 <= len(GUIDE.sections) <= 16
    ids = [s.id for s in GUIDE.sections]
    assert len(ids) == len(set(ids))
    for section in GUIDE.sections:
        assert section.title and section.text and section.steps
        assert all(isinstance(step, str) and step.strip() for step in section.steps)


def test_every_section_has_sources_with_urls() -> None:
    for section in GUIDE.sections:
        assert section.sources, section.id
        for source in section.sources:
            url = urlparse(source.url)
            assert url.scheme == "https" and url.netloc, source.url
            assert source.title and source.publisher and 1990 <= source.year <= 2026


def test_plain_queries_cover_every_section() -> None:
    assert set(PLAIN_QUERIES) == {s.id for s in GUIDE.sections}


@pytest.mark.parametrize(("section_id", "query"), PLAIN_QUERIES.items())
def test_every_section_is_reachable(section_id: str, query: str) -> None:
    hits = retrieve(query)
    assert hits and hits[0].section.id == section_id


@pytest.mark.parametrize(("section_id", "flag"), RED_FLAGS)
def test_every_red_flag_triggers_the_emergency_line(section_id: str, flag: str) -> None:
    assert is_red_flag(flag), section_id
    assert answer(flag).markdown.startswith(EMERGENCY_LINE)

from __future__ import annotations

from typing import Any

import pytest

from trailhead.ai.guide import AI_LABEL, EMERGENCY_LINE, answer, is_red_flag, stream_reply
from trailhead.ai.llm import LlamaBackend
from trailhead.ai.retrieval import load_guide


class FakeModel:
    def __init__(self, pieces: list[str] | None = None, error: str | None = None) -> None:
        self.pieces = pieces or []
        self.error = error
        self.prompts: list[str] = []

    def create_chat_completion(self, *, messages: list[dict[str, str]], **_: Any) -> Any:
        self.prompts.append(messages[-1]["content"])
        if self.error:
            raise RuntimeError(self.error)
        return iter({"choices": [{"delta": {"content": p}}]} for p in self.pieces)


def backend_for(model: FakeModel) -> LlamaBackend:
    return LlamaBackend(loader=lambda repo, filename: model)


def test_old_bug_chest_pain_gets_cardiac_advice_not_an_ankle() -> None:
    result = answer("chest pain and trouble breathing")
    assert result.markdown.startswith(EMERGENCY_LINE)
    assert result.hits[0].section.id == "heart_stroke_cpr"
    assert "Sprain" not in result.markdown


def test_extractive_answer_is_verbatim_with_sources_and_disclaimer() -> None:
    result = answer("snake bite")
    section = result.hits[0].section
    assert result.mode == "extractive"
    assert all(step in result.markdown for step in section.steps)
    assert all(source.url in result.markdown for source in section.sources)
    assert load_guide().disclaimer in result.markdown
    assert AI_LABEL not in result.markdown


@pytest.mark.parametrize("query", ["", "which film should I watch"])
def test_abstains_without_inventing(query: str) -> None:
    result = answer(query)
    assert result.mode == "abstain" and result.hits == ()
    assert "first aid" in result.markdown
    assert EMERGENCY_LINE not in result.markdown


@pytest.mark.parametrize(
    "text",
    [
        "She ISN'T breathing",
        "my friend passed out",
        "cant breathe",
        "his lips are swelling",
        "crushing pain in my chest",
        "the bleeding won't stop",
        "face drooping on one side",
        "he had a seizure",
    ],
)
def test_red_flag_phrasings(text: str) -> None:
    assert is_red_flag(text)


def test_red_flag_is_shown_even_when_abstaining() -> None:
    result = answer("seizure")
    assert result.markdown.startswith(EMERGENCY_LINE)


def test_generation_is_opt_in() -> None:
    model = FakeModel(["made up"])
    result = answer("snake bite", backend=backend_for(model))
    assert result.mode == "extractive" and model.prompts == []


def test_generated_answer_is_labelled_and_keeps_the_guide_text() -> None:
    model = FakeModel(["Keep ", "still."])
    result = answer("snake bite", generate=True, backend=backend_for(model))
    assert result.mode == "generated"
    assert result.markdown.startswith(EMERGENCY_LINE)
    assert AI_LABEL in result.markdown and "Keep still." in result.markdown
    assert result.hits[0].section.steps[0] in result.markdown
    assert result.hits[0].section.steps[0] in model.prompts[0]


def test_model_failure_falls_back_to_guide_text() -> None:
    model = FakeModel(error="out of memory")
    result = answer("snake bite", generate=True, backend=backend_for(model))
    assert result.mode == "extractive"
    assert "AI summary unavailable" in result.markdown
    assert result.hits[0].section.steps[0] in result.markdown


def test_no_model_call_when_nothing_matches() -> None:
    model = FakeModel(["anything"])
    result = answer("recommend a movie", generate=True, backend=backend_for(model))
    assert result.mode == "abstain" and model.prompts == []


def test_stream_reply_yields_growing_replies() -> None:
    model = FakeModel(["a", "b"])
    replies = list(stream_reply("snake bite", [], generate=True, backend=backend_for(model)))
    assert len(replies) == 2 and len(replies[0]) < len(replies[1])
    assert list(stream_reply("snake bite", [{"role": "user", "content": "hi"}])) == [
        answer("snake bite").markdown
    ]

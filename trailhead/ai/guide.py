"""First-aid answers: the guide's own words by default, a model only on request.

Red-flag detection is deliberately separate from retrieval, so that the emergency line appears
even when no section matches. It favours false alarms: "no chest pain" still raises it.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Literal

from trailhead.ai.llm import LlamaBackend, ModelUnavailable, default_backend
from trailhead.ai.retrieval import GuideSection, Hit, load_guide, normalise, retrieve

EMERGENCY_LINE = "**Call 112 / your local emergency number now.**"
AI_LABEL = "**AI-generated summary (may be wrong; the guide text below is authoritative):**"

# Longer questions are cut: matching time grows with length, and the server is shared.
MAX_QUERY_CHARS = 2000

_RED_FLAGS = tuple(
    re.compile(pattern)
    for pattern in (
        r"(not|isnt|stopped|no longer) breathing|no pulse",
        r"(cant|cannot|couldnt|hard to|struggling to|trouble|difficulty|difficult to) breath",
        r"breathless at rest|choking|turning blue|blue lips",
        r"unconscious|unresponsive|not responding|passed out|blacked out|knocked out",
        r"wont wake|hard to wake|not waking|collaps|seizure|\bfitting\b|convulsi",
        r"chest.{0,15}(pain|tight|pressure|hurt|crush)|(pain|tightness|pressure).{0,15}chest",
        r"heart attack|cardiac|tourniquet",
        r"(severe|heavy|massive|lots of).{0,10}(bleed|blood)|spurting|pumping|gushing",
        r"bleeding.{0,25}(heavily|badly|a lot|wont stop|not stop|will not stop)",
        r"(wont|cant|cannot|will not) stop.{0,15}bleed|\bshock\b",
        r"\bstroke\b|face.{0,15}droop|droop\w{0,4}.{0,10}face|slurr(ed|ing)|arm weakness",
        r"anaphyla|severe allergic",
        r"(throat|tongue|lips?).{0,20}(swell|swollen|tight|closing)",
        r"(swell\w{0,4}|swollen).{0,20}(throat|tongue|lips?)",
        r"snake ?bite|(snake|viper|adder).{0,15}(bit|bite)|(bit|bitten).{0,20}(snake|viper|adder)",
        r"(struck|hit) by lightning|lightning (struck|hit)",
        r"confus|delirious|stumbling|stopped shivering",
        r"bone.{0,20}(sticking|poking|through)",
        r"(cold|numb|blue).{0,30}(broken|fracture)|(broken|fracture).{0,30}(cold|numb|blue)",
        r"(cant|cannot) (move|feel).{0,12}(legs?|arms?)|numbness",
        r"(neck|back|spine).{0,20}(pain|injur|hurt).{0,30}(fall|fell)",
        r"(fall|fell).{0,40}(neck|back|spine)",
        r"head.{0,30}(vomit|throwing up)",
    )
)


@dataclass(frozen=True, slots=True)
class GuideAnswer:
    markdown: str
    mode: Literal["extractive", "generated", "abstain"]
    hits: tuple[Hit, ...]


def is_red_flag(text: str) -> bool:
    """True if the text describes something that needs emergency services."""
    normalised = normalise(text)
    return any(flag.search(normalised) for flag in _RED_FLAGS)


def render_section(section: GuideSection) -> str:
    """The section verbatim, with its sources."""
    steps = "\n".join(f"{n}. {step}" for n, step in enumerate(section.steps, 1))
    sources = "\n".join(
        f"- [{s.title}]({s.url}) - {s.publisher}, {s.year}" for s in section.sources
    )
    return f"### {section.title}\n\n{section.text}\n\n{steps}\n\n**Sources**\n\n{sources}"


def _abstention() -> str:
    topics = ", ".join(s.title for s in load_guide().sections)
    return (
        "I could not match that to the first-aid guide, so I will not guess. "
        f"I only cover first aid and rescue: {topics}. Try naming the injury or symptom."
    )


def _assemble(emergency: bool, *blocks: str) -> str:
    parts = [EMERGENCY_LINE] if emergency else []
    parts += [b for b in blocks if b]
    parts.append(f"_{load_guide().disclaimer}_")
    return "\n\n".join(parts)


def _extractive_body(hits: Sequence[Hit]) -> str:
    body = render_section(hits[0].section)
    others = ", ".join(h.section.title for h in hits[1:])
    return f"{body}\n\nAlso possibly relevant: {others}." if others else body


def _messages(query: str, section: GuideSection) -> list[dict[str, str]]:
    # One user turn: some chat templates (Gemma) reject a system role.
    prompt = (
        "Answer the hiker's question using only the first-aid text below. Do not add facts, "
        "doses or steps that are not in it. If it does not answer the question, say so. "
        "Be brief.\n\n"
        f"{render_section(section)}\n\nQuestion: {query}"
    )
    return [{"role": "user", "content": prompt}]


def _stream_answer(
    query: str, generate: bool, backend: LlamaBackend | None
) -> Iterator[GuideAnswer]:
    """Successively fuller answers; the last one is final."""
    query = query[:MAX_QUERY_CHARS]
    emergency = is_red_flag(query)
    hits = tuple(retrieve(query))
    if not hits:
        yield GuideAnswer(_assemble(emergency, _abstention()), "abstain", ())
        return
    extractive = _extractive_body(hits)
    note = ""
    if generate:
        model = backend or default_backend()
        text = ""
        try:
            for fragment in model.stream(_messages(query, hits[0].section)):
                text += fragment
                partial = _assemble(emergency, AI_LABEL, text, "---", extractive)
                yield GuideAnswer(partial, "generated", hits)
            return
        except ModelUnavailable as exc:
            note = f"_AI summary unavailable ({exc}); showing the guide text only._"
    yield GuideAnswer(_assemble(emergency, note, extractive), "extractive", hits)


def answer(
    query: str, *, generate: bool = False, backend: LlamaBackend | None = None
) -> GuideAnswer:
    """Answer one first-aid question. A model is used only if `generate` is true and it works."""
    *_, final = _stream_answer(query, generate, backend)
    return final


def stream_reply(
    message: str,
    history: Sequence[object],
    *,
    generate: bool = False,
    backend: LlamaBackend | None = None,
) -> Iterator[str]:
    """Chat adapter yielding the whole reply so far.

    `history` is accepted for the chat UI but not used: each question is answered on its own so
    an earlier topic cannot leak into a safety answer.
    """
    for partial in _stream_answer(message, generate, backend):
        yield partial.markdown

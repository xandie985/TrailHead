"""Post-hike write-up from recorded data: a fixed template, or a model on request."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from trailhead.ai.llm import LlamaBackend, ModelUnavailable, default_backend
from trailhead.core.models import Route

log = logging.getLogger(__name__)

StoryStyle = Literal["summary", "post"]

TEMPLATE_LABEL = "_Built from a fixed template using your route and journal data._"
AI_LABEL = "_AI-generated from your route and journal data; check it before sharing._"

_STYLE_REQUEST = {
    "summary": "Write a short factual summary of this hike in bullet points.",
    "post": "Write a short first-person social media post about this hike.",
}


class Entry(Protocol):
    """The parts of a journal entry the story needs."""

    created_at: str
    dist_m: float
    text: str


@dataclass(frozen=True, slots=True)
class Story:
    markdown: str
    mode: Literal["template", "generated"]


def _plain(text: str) -> str:
    """Escape Markdown: a shared GPX file could otherwise embed images that track its readers."""
    return re.sub(r"([\\`*_{}\[\]<>()#|~])", r"\\\1", text)


def _duration(time_s: float) -> str:
    hours, minutes = divmod(round(time_s / 60), 60)
    return f"{hours} h {minutes:02d} min"


def _stat_lines(route: Route) -> list[str]:
    stats = route.stats
    lines = [f"- Route length: {stats.distance_m / 1000:.1f} km"]
    if route.has_elevation:
        lines.append(f"- Ascent: {stats.gain_m:.0f} m, descent: {stats.loss_m:.0f} m")
        lines.append(f"- Elevation range: {stats.min_ele_m:.0f} to {stats.max_ele_m:.0f} m")
    else:
        lines.append("- Elevation: not available for this route")
    lines.append(f"- Estimated moving time (model, not recorded): {_duration(stats.moving_time_s)}")
    return lines


def _quote(entry: Entry) -> str:
    quoted = "\n".join(f"> {_plain(line)}" for line in entry.text.splitlines())
    return f"**Km {entry.dist_m / 1000:.1f}** ({entry.created_at})\n\n{quoted}"


def _facts(route: Route | None, journal: Sequence[Entry]) -> str:
    stats = "\n".join(_stat_lines(route)) if route else "- No route loaded."
    entries = sorted(journal, key=lambda e: (e.dist_m, e.created_at))
    notes = "\n\n".join(_quote(e) for e in entries) or "No journal entries were recorded."
    return f"{stats}\n\n#### Journal\n\n{notes}"


def _template(route: Route | None, journal: Sequence[Entry], style: StoryStyle) -> str:
    name = _plain(route.name) if route else "Untitled hike"
    if style == "summary":
        return f"### Hike summary: {name}\n\n{_facts(route, journal)}"
    distance = f" {route.stats.distance_m / 1000:.1f} km." if route else ""
    return f"### {name}\n\nOut on {name}.{distance}\n\n{_facts(route, journal)}\n\n#hiking"


def build_story(
    route: Route | None,
    journal: Sequence[Entry],
    style: StoryStyle,
    *,
    generate: bool = False,
    backend: LlamaBackend | None = None,
) -> Story:
    """Template by default; model text if `generate` is true and the model works."""
    if style not in _STYLE_REQUEST:
        raise ValueError(f"unknown story style: {style!r}")
    note = ""
    if generate:
        prompt = (
            f"{_STYLE_REQUEST[style]} Use only the facts below. Do not invent places, weather, "
            f"people or events.\n\n{_template(route, journal, 'summary')}"
        )
        model = backend or default_backend()
        try:
            text = "".join(model.stream([{"role": "user", "content": prompt}]))
            return Story(f"{AI_LABEL}\n\n{text}", "generated")
        except ModelUnavailable as exc:
            log.warning("story model unavailable: %s", exc)
            note = f" AI version unavailable: {exc}."
    return Story(f"{TEMPLATE_LABEL}{note}\n\n{_template(route, journal, style)}", "template")

"""Lexical retrieval over the first-aid guide, with abstention.

Ranking is Okapi BM25 in the form given by Robertson and Zaragoza (2009). Deviations: the
idf is the always-positive variant ln(1 + (N - df + 0.5) / (df + 0.5)), query term frequency
is ignored (queries are one short sentence), and title and red-flag fields are up-weighted by
repeating their tokens rather than by the BM25F field model.

A wrong section is worse than no section, so a query is refused when the best score or the
idf-weighted share of its words found in that section is too low. BM25 scores grow with query
length, so a short query whose every word occurs in the best section passes a lower bar.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from trailhead.config import DATA_DIR

GUIDE_PATH = DATA_DIR / "first_aid_guide.json"

K1 = 1.2
B = 0.75
# Tuned on the dev half of benchmarks/data/first_aid_queries.json only.
MIN_SCORE = 3.5
MIN_COVERAGE = 0.1
# Floor for short queries fully covered by one section, e.g. a single word like "tourniquet".
FULL_MATCH_MIN_SCORE = 3.0
# Runners-up must score at least this fraction of the best section to be listed.
RELATIVE_CUTOFF = 0.5
TITLE_WEIGHT = 3
RED_FLAG_WEIGHT = 2

_STOP_WORDS = frozenset(
    """a about after again all also am an and any are as at be because been before being bit but
    by can cannot cant could did do does doing dont down feel feeling for friend from get gets
    getting go going got had has have having he help her here hers him his how i if im in into is
    it its ive just like lot may me might mine my need no not now of off on one or our out over
    person please really she should so some someone somebody that the their them then there these
    they thing this those to too up us very was we went were what when where which while who why
    will with would you your need still day days two first aid put information time times hike hiked hikes hiker hiking mountain mountains trail trails walk
    walked walking""".split()  # noqa: SIM905 - a list literal would be unreadable
)

# Lay phrasing -> guide vocabulary. Patterns run on normalised text (lower case, no apostrophes).
_SYNONYMS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern), expansion)
    for pattern, expansion in (
        (r"(cant|cannot|hard to|struggling to|trouble) breath|short of breath|gasping", "breathing"),
        (r"\b(bit|bitten|bites|biting)\b", "bite"),
        (r"\b(stung|stings|stinging)\b", "sting"),
        (r"\b(wasp|bee|hornet)", "sting anaphylaxis"),
        (r"\b(adder|viper|serpent)", "snake bite"),
        (r"throw(ing|n)? up|threw up|puk(e|ed|ing)|vomit", "vomiting nausea"),
        (r"passed out|blacked out|fainted|knocked out|wont wake|not waking", "unconscious unresponsive"),
        (r"(twisted|rolled|turned|wrenched) .{0,12}(ankle|knee|wrist)", "sprain"),
        (r"(ankle|knee|wrist)s? .{0,15}(hurts?|pain|painful|sore)\b", "sprain"),
        (r"\b(broke|broken|snapped|cracked)\b", "fracture broken"),
        (r"freezing|so cold|shiver|teeth chattering", "hypothermia cold"),
        (r"sunstroke|overheat|too hot|baking", "heat"),
        (r"(white|numb|black|waxy) .{0,15}(fingers?|toes?|nose|ears?)|(fingers?|toes?|nose|ears?) .{0,20}(white|numb|black|waxy)", "frostbite"),
        (r"\bpee\b|\bwee\b", "urine"),
        (r"diarrh?oea|diarrhea|\bthe runs\b|upset stomach", "diarrhoea"),
        (r"heart attack|chest (hurts|is tight|tightness|pressure)", "chest pain heart"),
        (r"\b(gash|laceration|sliced|slashed)\b", "cut wound"),
        (r"gushing|pouring blood|blood everywhere|bleeding (badly|heavily|a lot)|lots of blood", "severe bleeding"),
        (r"allerg|\bhives\b|epi ?pen", "anaphylaxis"),
        (r"thunder|\bstorm", "lightning"),
        (r"thirsty|(run|ran) out of water|no water", "dehydration water"),
        (r"(drink|water) .{0,20}(stream|river|lake|spring)|purify|purifier|giardia", "treat drinking water"),
        (r"\bsos\b|helicopter|\bstuck\b|\blost\b|stranded", "rescue 112"),
        (r"whistle|distress|signal", "alpine signal rescue"),
        (r"thin air|high up|altitude sickness|mountain sickness", "altitude"),
        (r"\b[2-8]\d{3} ?(m|metres?|meters?)\b", "altitude"),
        (r"\b([89]|[12]\d)\d{3} ?(ft|feet)\b", "altitude"),
        (r"mountain rescue", "rescue calling 112"),
        (r"(?<!heat )(?<!sun)\bstroke\b", "face drooping speech slurred"),
        (r"(not|isnt|stopped) breathing|no pulse|unconscious|unresponsive", "cardiac arrest cpr"),
        (r"hot ?spot|heel.{0,10}rubb|rubbing .{0,10}(heel|toe)", "blister"),
    )
)  # fmt: skip


class GuideError(RuntimeError):
    """The first-aid guide is missing or malformed."""


@dataclass(frozen=True, slots=True)
class Source:
    title: str
    publisher: str
    year: int
    url: str


@dataclass(frozen=True, slots=True)
class GuideSection:
    id: str
    title: str
    text: str
    steps: tuple[str, ...]
    red_flags: tuple[str, ...]
    sources: tuple[Source, ...]


@dataclass(frozen=True, slots=True)
class Guide:
    disclaimer: str
    sections: tuple[GuideSection, ...]


@dataclass(frozen=True, slots=True)
class Hit:
    section: GuideSection
    score: float


def read_guide(path: Path) -> Guide:
    """Parse a guide file, raising GuideError instead of returning a partial guide."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        sections = tuple(
            GuideSection(
                id=s["id"],
                title=s["title"],
                text=s["text"],
                steps=tuple(s["steps"]),
                red_flags=tuple(s["red_flags"]),
                sources=tuple(Source(**src) for src in s["sources"]),
            )
            for s in raw["sections"]
        )
        disclaimer = raw["disclaimer"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise GuideError(f"cannot load first-aid guide {path}: {exc}") from exc
    if not sections:
        raise GuideError(f"first-aid guide {path} has no sections")
    return Guide(disclaimer=disclaimer, sections=sections)


@lru_cache(maxsize=1)
def load_guide() -> Guide:
    """The bundled guide, read once per process."""
    return read_guide(GUIDE_PATH)


def normalise(text: str) -> str:
    """Lower-case, drop apostrophes and thousands separators, collapse whitespace."""
    text = re.sub(r"['\u2019]", "", text.lower())
    text = re.sub(r"(?<=\d)[,.](?=\d{3}\b)", "", text)
    return " ".join(text.split())


def stem(word: str) -> str:
    """Very light suffix stripping; only needs to make query and guide forms agree."""
    if len(word) > 4 and word.endswith("ies"):
        word = word[:-3] + "y"
    elif len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    for suffix in ("ing",) if word.endswith("eed") else ("ing", "ed"):
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            word = word[: -len(suffix)]
            if word[-1] == word[-2] and word[-1] in "bdgmnprt":
                word = word[:-1]
            break
    if len(word) > 3 and word.endswith("e"):
        word = word[:-1]
    return word


def tokenize(text: str) -> list[str]:
    """Stemmed content words."""
    words = re.findall(r"[a-z0-9]+", normalise(text))
    return [stem(w) for w in words if w not in _STOP_WORDS and len(w) > 1]


def expand_query(query: str) -> list[str]:
    """Unique query tokens, plus guide vocabulary for any lay phrases found."""
    text = normalise(query)
    extra = [expansion for pattern, expansion in _SYNONYMS if pattern.search(text)]
    return list(dict.fromkeys(tokenize(" ".join([text, *extra]))))


def _document_tokens(section: GuideSection) -> list[str]:
    return [
        *tokenize(section.title) * TITLE_WEIGHT,
        *tokenize(" ".join(section.red_flags)) * RED_FLAG_WEIGHT,
        *tokenize(section.text),
        *tokenize(" ".join(section.steps)),
    ]


class Bm25Index:
    """BM25 over guide sections; `min_score` and `min_coverage` control abstention."""

    def __init__(
        self,
        sections: Sequence[GuideSection],
        *,
        use_synonyms: bool = True,
        min_score: float = MIN_SCORE,
        min_coverage: float = MIN_COVERAGE,
    ) -> None:
        if not sections:
            raise ValueError("cannot index an empty guide")
        self.sections = tuple(sections)
        self.use_synonyms = use_synonyms
        self.min_score = min_score
        self.min_coverage = min_coverage
        self._term_counts = [Counter(_document_tokens(s)) for s in self.sections]
        self._lengths = [sum(c.values()) for c in self._term_counts]
        self._avg_length = sum(self._lengths) / len(self._lengths)
        doc_freq = Counter(term for counts in self._term_counts for term in counts)
        total = len(self.sections)
        self._idf = {t: math.log(1 + (total - n + 0.5) / (n + 0.5)) for t, n in doc_freq.items()}
        self._unknown_idf = math.log(1 + (total + 0.5) / 0.5)

    def _query_tokens(self, query: str) -> list[str]:
        if self.use_synonyms:
            return expand_query(query)
        return list(dict.fromkeys(tokenize(query)))

    def _score(self, tokens: list[str], doc: int) -> float:
        counts = self._term_counts[doc]
        length_norm = K1 * (1 - B + B * self._lengths[doc] / self._avg_length)
        return sum(
            self._idf[t] * counts[t] * (K1 + 1) / (counts[t] + length_norm)
            for t in tokens
            if t in counts
        )

    def _coverage(self, tokens: list[str], doc: int) -> float:
        weights = {t: self._idf.get(t, self._unknown_idf) for t in tokens}
        found = sum(w for t, w in weights.items() if t in self._term_counts[doc])
        return found / sum(weights.values())

    def search(self, query: str, k: int = 3) -> list[Hit]:
        """Best sections first, or [] when the query does not look covered by the guide."""
        tokens = self._query_tokens(query)
        if not tokens or k < 1:
            return []
        scored = sorted(
            ((self._score(tokens, i), i) for i in range(len(self.sections))),
            key=lambda pair: (-pair[0], pair[1]),
        )
        top_score, top = scored[0]
        coverage = self._coverage(tokens, top)
        full_match = coverage == 1.0 and top_score >= min(FULL_MATCH_MIN_SCORE, self.min_score)
        if not full_match and (top_score < self.min_score or coverage < self.min_coverage):
            return []
        return [Hit(self.sections[i], s) for s, i in scored[:k] if s >= RELATIVE_CUTOFF * top_score]


@lru_cache(maxsize=1)
def _default_index() -> Bm25Index:
    return Bm25Index(load_guide().sections)


def retrieve(query: str, k: int = 3) -> list[Hit]:
    """Search the bundled guide."""
    return _default_index().search(query, k)

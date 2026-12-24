"""First-aid retrieval benchmark: old keyword scorer vs BM25 vs BM25 with synonyms.

Run with `python -m benchmarks.bench_retrieval`. Thresholds for the BM25 systems are chosen on
the dev split only; all reported figures are from the test split.
"""

from __future__ import annotations

import json
import random
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from trailhead.ai.retrieval import (
    MIN_COVERAGE,
    MIN_SCORE,
    Bm25Index,
    GuideSection,
    load_guide,
)

BENCH_DIR = Path(__file__).resolve().parent
QUERIES_PATH = BENCH_DIR / "data" / "first_aid_queries.json"
RESULTS_PATH = BENCH_DIR / "results" / "retrieval.json"
K = 3
BOOTSTRAP_SAMPLES = 2000
SEED = 0
MIN_SCORE_GRID = (0.0, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 5.0, 6.0)
MIN_COVERAGE_GRID = (0.0, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.5)

# The previous app's keyword lists, moved to the sections that now hold the same topics.
_OLD_BLEEDING = "bleed wound cut blood bandage tourniquet injury"
_OLD_COLD = "cold hypothermia freeze frostbite shiver rewarm"
_OLD_HEAT = "heat exhaustion dehydration stroke hot sunstroke sweat"
_OLD_ALTITUDE = "altitude ams hape hace headache dizzy nausea pulmonary cerebral"
_OLD_JOINT = "sprain fracture break splint ankle joint bone rice strain"


OLD_KEYWORDS: dict[str, list[str]] = {
    "severe_bleeding": _OLD_BLEEDING.split(),
    "wounds_blisters": _OLD_BLEEDING.split(),
    "hypothermia": _OLD_COLD.split(),
    "frostbite": _OLD_COLD.split(),
    "heat_illness": _OLD_HEAT.split(),
    "dehydration_water": _OLD_HEAT.split(),
    "altitude_illness": [*_OLD_ALTITUDE.split(), "mountain sickness"],
    "sprain_strain": _OLD_JOINT.split(),
    "fracture": _OLD_JOINT.split(),
}


@dataclass(frozen=True, slots=True)
class Query:
    text: str
    expected: str | None
    split: str


Ranker = Callable[[str], list[str]]


def old_ranker(sections: Sequence[GuideSection]) -> Ranker:
    """The old substring scorer: +3 per listed keyword, +1 per query word found in the text."""

    def rank(query: str) -> list[str]:
        lowered = query.lower()
        words = set(re.findall(r"\w+", lowered))
        scored: list[tuple[int, str]] = []
        for s in sections:
            body = f"{s.title} {s.text} {' '.join(s.steps)}".lower()
            score = 3 * sum(w in lowered for w in OLD_KEYWORDS.get(s.id, []))
            score += sum(len(w) > 2 and w in body for w in words)
            if score > 0:
                scored.append((score, s.id))
        scored.sort(key=lambda pair: -pair[0])
        return [section_id for _, section_id in scored[:K]]

    return rank


def bm25_ranker(index: Bm25Index) -> Ranker:
    return lambda query: [hit.section.id for hit in index.search(query, K)]


def load_queries() -> list[Query]:
    raw = json.loads(QUERIES_PATH.read_text(encoding="utf-8"))["queries"]
    return [Query(q["query"], q["expected"], q["split"]) for q in raw]


def outcomes(rank: Ranker, queries: Sequence[Query]) -> dict[str, list[float]]:
    """Per-query values of each metric; negatives only feed the false-answer rate."""
    values: dict[str, list[float]] = {
        "recall@1": [],
        "recall@3": [],
        "mrr": [],
        "wrong_top_section": [],
        "false_answer_rate": [],
    }
    for query in queries:
        ranked = rank(query.text)
        if query.expected is None:
            values["false_answer_rate"].append(float(bool(ranked)))
            continue
        position = ranked.index(query.expected) + 1 if query.expected in ranked else 0
        values["recall@1"].append(float(position == 1))
        values["recall@3"].append(float(position > 0))
        values["mrr"].append(1 / position if position else 0.0)
        values["wrong_top_section"].append(float(bool(ranked) and position != 1))
    return values


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def bootstrap_ci(values: Sequence[float]) -> tuple[float, float]:
    """95% percentile bootstrap interval of the mean."""
    rng = random.Random(SEED)
    means = sorted(mean(rng.choices(values, k=len(values))) for _ in range(BOOTSTRAP_SAMPLES))
    return means[int(0.025 * BOOTSTRAP_SAMPLES)], means[int(0.975 * BOOTSTRAP_SAMPLES) - 1]


def tune(sections: Sequence[GuideSection], dev: Sequence[Query], synonyms: bool) -> Bm25Index:
    """Pick thresholds maximising recall@1 + (1 - false-answer rate) on dev.

    Ties go to the middle of the tied settings so the choice is not on the edge of a plateau.
    """
    best: list[tuple[float, float]] = []
    best_value = -1.0
    for min_score in MIN_SCORE_GRID:
        for min_coverage in MIN_COVERAGE_GRID:
            index = Bm25Index(
                sections, use_synonyms=synonyms, min_score=min_score, min_coverage=min_coverage
            )
            got = outcomes(bm25_ranker(index), dev)
            value = mean(got["recall@1"]) + 1 - mean(got["false_answer_rate"])
            if value > best_value + 1e-9:
                best_value, best = value, [(min_score, min_coverage)]
            elif value > best_value - 1e-9:
                best.append((min_score, min_coverage))
    min_score, min_coverage = best[len(best) // 2]
    return Bm25Index(
        sections, use_synonyms=synonyms, min_score=min_score, min_coverage=min_coverage
    )


def summarise(values: dict[str, list[float]]) -> dict[str, dict[str, float]]:
    out = {}
    for metric, per_query in values.items():
        low, high = bootstrap_ci(per_query)
        out[metric] = {"value": mean(per_query), "ci95_low": low, "ci95_high": high}
    return out


def run() -> dict:
    sections = load_guide().sections
    queries = load_queries()
    dev = [q for q in queries if q.split == "dev"]
    test = [q for q in queries if q.split == "test"]
    plain = tune(sections, dev, synonyms=False)
    expanded = tune(sections, dev, synonyms=True)
    systems = {
        "old keyword scorer": old_ranker(sections),
        "BM25": bm25_ranker(plain),
        "BM25 + synonyms": bm25_ranker(expanded),
        "as shipped": bm25_ranker(Bm25Index(sections)),
    }
    return {
        "queries_author_written": True,
        "test_positives": sum(q.expected is not None for q in test),
        "test_negatives": sum(q.expected is None for q in test),
        "dev_size": len(dev),
        "thresholds": {
            "BM25": [plain.min_score, plain.min_coverage],
            "BM25 + synonyms": [expanded.min_score, expanded.min_coverage],
            "as shipped": [MIN_SCORE, MIN_COVERAGE],
        },
        "test": {name: summarise(outcomes(rank, test)) for name, rank in systems.items()},
    }


def markdown(results: dict) -> str:
    lines = [
        "# First-aid retrieval (test split)",
        "",
        (
            f"{results['test_positives']} answerable and {results['test_negatives']} off-topic test "
            "queries. All queries were written by the project author, not collected from users. "
            "Thresholds and synonyms were tuned using dev errors only (test totals were visible "
            "while developing). Brackets are 95% bootstrap intervals. 'Wrong top section' is the "
            "share of answerable queries answered with another section; the rest of the recall@1 "
            "shortfall is abstention."
        ),
        "",
        "| System | recall@1 | recall@3 | MRR | wrong top section | false-answer rate |",
        "|---|---|---|---|---|---|",
    ]
    for name, metrics in results["test"].items():
        cells = [
            f"{m['value']:.2f} [{m['ci95_low']:.2f}, {m['ci95_high']:.2f}]"
            for m in metrics.values()
        ]
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    lines += ["", f"Thresholds (min score, min coverage): {results['thresholds']}"]
    return "\n".join(lines)


def main() -> None:
    results = run()
    RESULTS_PATH.parent.mkdir(exist_ok=True)
    RESULTS_PATH.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    sys.stdout.write(markdown(results) + "\n")


if __name__ == "__main__":
    main()

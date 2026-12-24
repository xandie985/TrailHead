"""Small local models on the first-aid questions: section routing and grounded answers.

Run one model per process, so that peak memory belongs to that model:

    python -m benchmarks.bench_llm --name gemma-4-e2b --model path/to/model.gguf

Needs requirements-ai.txt. Routing is scored against the same labelled questions as
bench_retrieval. Answers are saved as written, to be read by a person; the only automatic check
on them is for numbers that the source section does not contain.

Times are from the machine that runs this, not from a phone. Routing times reuse the list of
sections from the question before, as an app that keeps the model loaded would.
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import resource
import time
from pathlib import Path

from benchmarks.bench_retrieval import BENCH_DIR, load_queries, mean
from trailhead.ai.guide import _messages, render_section
from trailhead.ai.retrieval import load_guide, retrieve

OUT_DIR = BENCH_DIR / "results" / "llm"
NONE = "none"


def router_messages(query: str) -> list[dict[str, str]]:
    topics = "\n".join(
        f"{s.id}: {s.title}. {'; '.join(s.red_flags[:3])}" for s in load_guide().sections
    )
    prompt = (
        "You sort a hiker's question into one section of a first-aid guide.\n"
        f"Sections:\n{topics}\n"
        f"{NONE}: the question is not about first aid or rescue, or no section covers it.\n\n"
        f'Reply with JSON like {{"section": "{NONE}"}}.\nQuestion: {query}'
    )
    return [{"role": "user", "content": prompt}]


def score(picks: list[tuple[str | None, str | None]]) -> dict[str, float | int]:
    """(expected, picked) pairs, None meaning no section."""
    valid = [(e, p) for e, p in picks if e is not None]
    other = [p for e, p in picks if e is None]
    return {
        "valid": len(valid),
        "right": mean([p == e for e, p in valid]),
        "wrong_section": mean([p is not None and p != e for e, p in valid]),
        "declined_valid": mean([p is None for _, p in valid]),
        "off_topic": len(other),
        "off_topic_answered": mean([p is not None for p in other]) if other else 0.0,
    }


def new_numbers(answer: str, source: str, query: str) -> list[str]:
    """Figures in the answer that neither the section nor the question contains."""
    found = re.compile(r"\d+(?:\.\d+)?")
    known = set(found.findall(source)) | set(found.findall(query))
    steps = set(re.findall(r"(?m)^\s*(\d+)[.)]\s", answer))
    return sorted(set(found.findall(answer)) - known - steps)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--limit", type=int, help="first N questions, for a quick check")
    args = parser.parse_args()

    from llama_cpp import Llama, LlamaGrammar, __version__

    queries = load_queries()[: args.limit]
    sections = {s.id: s for s in load_guide().sections}
    started = time.perf_counter()
    model = Llama(
        model_path=str(args.model),
        n_ctx=4096,
        n_threads=args.threads,
        n_threads_batch=args.threads,
        verbose=False,
    )
    load_s = time.perf_counter() - started
    grammar = LlamaGrammar.from_json_schema(
        json.dumps(
            {
                "type": "object",
                "properties": {"section": {"enum": [*sections, NONE]}},
                "required": ["section"],
            }
        ),
        verbose=False,
    )

    routing = []
    for query in queries:
        started = time.perf_counter()
        reply = model.create_chat_completion(
            router_messages(query.text), grammar=grammar, max_tokens=32, temperature=0.0
        )["choices"][0]["message"]["content"]
        seconds = time.perf_counter() - started
        picked = json.loads(reply)["section"]
        hits = retrieve(query.text)
        routing.append(
            {
                "query": query.text,
                "split": query.split,
                "expected": query.expected,
                "model": None if picked == NONE else picked,
                "bm25": hits[0].section.id if hits else None,
                "seconds": round(seconds, 2),
            }
        )

    answers = []
    for query in queries:
        if query.split != "test" or query.expected is None:
            continue
        section = sections[query.expected]
        model.reset()  # time each answer cold, without text reused from the last question
        started = time.perf_counter()
        first_s, text, tokens = None, "", 0
        for chunk in model.create_chat_completion(
            _messages(query.text, section), max_tokens=256, temperature=0.0, stream=True
        ):
            piece = chunk["choices"][0]["delta"].get("content")
            if piece:
                first_s = first_s or time.perf_counter() - started
                text += piece
                tokens += 1
        total_s = time.perf_counter() - started
        answers.append(
            {
                "query": query.text,
                "section": section.id,
                "answer": text,
                "first_token_s": round(first_s or total_s, 2),
                "total_s": round(total_s, 2),
                "tokens": tokens,
                "tokens_per_s": round((tokens - 1) / max(total_s - (first_s or 0), 1e-9), 1),
                "new_numbers": new_numbers(text, render_section(section), query.text),
            }
        )

    result = {
        "name": args.name,
        "file": args.model.name,
        "file_gb": round(args.model.stat().st_size / 1e9, 2),
        "load_s": round(load_s, 1),
        "peak_ram_gb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6, 2),
        "threads": args.threads,
        "machine": platform.processor() or platform.machine(),
        "llama_cpp_python": __version__,
        "routing": routing,
        "answers": answers,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / f"{args.name}.json").write_text(json.dumps(result, indent=1) + "\n")
    for split in ("dev", "test"):
        rows = [r for r in routing if r["split"] == split]
        if rows:
            for who in ("model", "bm25"):
                s = score([(r["expected"], r[who]) for r in rows])
                print(split, who, {k: round(v, 3) for k, v in s.items()})
    if answers:
        for key in ("first_token_s", "total_s", "tokens_per_s"):
            print(key, round(mean([a[key] for a in answers]), 1))
        print("answers with new numbers:", sum(bool(a["new_numbers"]) for a in answers))
    print("load_s", result["load_s"], "peak_ram_gb", result["peak_ram_gb"])


if __name__ == "__main__":
    main()

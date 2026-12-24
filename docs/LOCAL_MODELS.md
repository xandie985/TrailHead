# Small local models on the first-aid questions

Which small model can pick the right section of the first-aid guide, and can its summary be trusted?

## Method

- 160 labelled questions in [first_aid_queries.json](../benchmarks/data/first_aid_queries.json), written for this project, split into 80 for development and 80 for testing. The test half has 64 first-aid questions and 16 off-topic ones.
- Routing: the model is given the list of 16 sections and must reply with one of them or "none". The reply is constrained by a grammar. The prompt was written once and not tuned.
- Keyword search is BM25 with synonyms, the method in the demo today. Its thresholds were tuned on the development half.
- Summaries: the model is given the correct section and the question.
- llama.cpp through llama-cpp-python, 4 threads of a cloud Xeon, temperature 0. Script: [bench_llm.py](../benchmarks/bench_llm.py). Raw replies: [results/llm](../benchmarks/results/llm/).

## Results (test questions)

| System | Right section (of 64) | Wrong section | No answer | Off-topic answered (of 16) | Peak memory | File | Time per summary |
|---|---|---|---|---|---|---|---|
| Keyword search | 46 | 2 | 16 | 1 | | | |
| Gemma 1.1 2B | 0 | 0 | 64 | 0 | 3.9 GB | 1.6 GB | |
| Qwen 3.5 0.8B | 38 | 11 | 15 | 0 | 1.4 GB | 0.5 GB | 3.4 s |
| Qwen 3.5 2B | 51 | 6 | 7 | 0 | 2.9 GB | 1.3 GB | 8.4 s |
| Gemma 4 E2B | 59 | 5 | 0 | 0 | 5.1 GB | 3.4 GB | 2.7 s |
| Qwen 3.5 4B | 58 | 1 | 5 | 0 | 6.0 GB | 2.7 GB | 12.6 s |
| Gemma 4 E4B | 61 | 2 | 1 | 0 | 8.5 GB | 5.2 GB | 5.5 s |

Gemma 4 files are Google's quantisation-aware q4_0; the others are Q4_K_M. Summary times are the median of 8 questions, each started cold.

Gemma 1.1 2B replied "none" to almost everything. The prompt may not suit a model that old, so this says little about it.

## Reading the summaries

All 64 Gemma 4 E2B summaries were read by the AI assistant that built the benchmark, not by a medical professional. No invented facts were seen, but 12 left out something important, for example the call to 112 before CPR. The list is in [llm_review.json](../benchmarks/results/llm_review.json).

## What follows from it

Use the model to choose the section and show the guide's own text. A summary is an extra, shown beside that text and never instead of it. The emergency line is raised by fixed patterns, not by the model.

## Limits

- Nothing is measured on a phone. Another runtime, quantisation or processor can change some replies, and speed and memory will differ.
- 64 questions is a small sample. A difference of one or two between models means nothing.
- The questions were written for this project, not collected from hikers.
- The model is not yet connected to the demo or the Android app in this role.

## Background

See [research notes, section 11](RESEARCH.md#11-small-models-on-the-device).

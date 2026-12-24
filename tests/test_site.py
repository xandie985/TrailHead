"""The project page in site/ has no build step, so check its links here."""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
HTML = (SITE / "index.html").read_text(encoding="utf-8")
REPO_FILE = "https://github.com/xandie985/TrailHead/blob/main/"
LINKS = sorted(set(re.findall(r'(?:src|href)="([^"]+)"', HTML)))


@pytest.mark.parametrize("link", LINKS)
def test_link_has_a_target(link):
    if link.startswith("#"):
        assert HTML.count(f'id="{link[1:]}"') == 1
    elif link.startswith(REPO_FILE):
        assert (ROOT / link.removeprefix(REPO_FILE)).is_file()
    elif not link.startswith(("https://", "data:")):
        assert (SITE / link).is_file()


def test_fonts_and_ids():
    css = (SITE / "style.css").read_text(encoding="utf-8")
    for font in re.findall(r"url\(([^)]+)\)", css):
        assert (SITE / font).is_file()
    ids = re.findall(r'\bid="([^"]+)"', HTML)
    assert len(ids) == len(set(ids))


def test_model_chart_matches_the_benchmark_results():
    js = (SITE / "models.js").read_text(encoding="utf-8")
    rows = {row[0]: row[1:] for row in json.loads(re.search(r"const M=(\[\[.*?\]\]),", js)[1])}
    names = {p.lower().replace(" ", "-").replace("qwen-", "qwen"): p for p in rows}
    for path in (ROOT / "benchmarks/results/llm").glob("*.json"):
        run = json.loads(path.read_text(encoding="utf-8"))
        row = rows[names[run["name"].replace("-it", "")]]
        test = [r for r in run["routing"] if r["split"] == "test"]
        valid = [r for r in test if r["expected"]]
        assert row[0] == sum(r["model"] == r["expected"] for r in valid)
        assert row[1] == sum(r["model"] not in (None, r["expected"]) for r in valid)
        assert row[2] == sum(r["model"] is None for r in valid)
        assert rows["Keyword search"][0] == sum(r["bm25"] == r["expected"] for r in valid)

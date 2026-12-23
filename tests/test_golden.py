"""The reference implementation must reproduce the committed fixtures in spec/fixtures/.

A port runs the same files. After an intended change of behaviour, regenerate them with
`python -m spec.generate_fixtures` and review the diff.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from spec.generate_fixtures import (
    EVALUATORS,
    FIXTURE_DIR,
    TOLERANCES,
    current_constants,
    tolerance_for,
)

FIXTURES = {
    path.stem: json.loads(path.read_text(encoding="utf-8"))
    for path in sorted(FIXTURE_DIR.glob("*.json"))
}
CASES = [
    pytest.param(area, case, id=f"{area}-{case['name']}")
    for area, fixture in FIXTURES.items()
    for case in fixture["cases"]
]


def _assert_close(actual: Any, expected: Any, tolerances: dict, key: str, where: str) -> None:
    if isinstance(expected, dict):
        assert isinstance(actual, dict) and actual.keys() == expected.keys(), where
        for name, value in expected.items():
            _assert_close(actual[name], value, tolerances, name, f"{where}.{name}")
    elif isinstance(expected, list):
        assert isinstance(actual, (list, tuple)) and len(actual) == len(expected), where
        for i, (a, e) in enumerate(zip(actual, expected, strict=True)):
            _assert_close(a, e, tolerances, key, f"{where}[{i}]")
    elif isinstance(expected, float):
        limit = tolerance_for(key, tolerances)
        assert actual == pytest.approx(expected, rel=0, abs=limit), where
    else:
        assert type(actual) is type(expected) and actual == expected, (
            f"{where}: {actual!r} != {expected!r}"
        )


def test_every_area_has_a_fixture():
    assert sorted(FIXTURES) == sorted(current_constants())
    assert sum(p.stat().st_size for p in FIXTURE_DIR.glob("*.json")) < 400_000


@pytest.mark.parametrize("area", sorted(FIXTURES))
def test_constants_match(area):
    assert FIXTURES[area]["tolerances"] == TOLERANCES
    current = json.loads(json.dumps(current_constants()[area]))
    assert current == FIXTURES[area]["constants"]


@pytest.mark.parametrize(("area", "case"), CASES)
def test_golden(area, case):
    fixture = FIXTURES[area]
    actual = EVALUATORS[case["function"]](case["input"], fixture["shared"])
    _assert_close(actual, case["expected"], fixture["tolerances"], "default", case["name"])

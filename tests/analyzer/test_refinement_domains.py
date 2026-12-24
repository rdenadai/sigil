"""What the generators of property tests read in the condition of a refinement type.

Coverage program: docs/examples/04-expert/31-refinement-types.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.analyzer.refinements.domain import Domain
from tests.analyzer.purity.programs import analyze, errors


@pytest.mark.parametrize(
    ("declaration", "expected"),
    [
        ("int32 where 1 <= value <= 65535", Domain(1, 65535)),
        ("int32 where 1 < value and 9 > value", Domain(2, 8)),
        ("int32 where value == 5", Domain(5, 5)),
        ("int32 where value > -5 and value != 0", Domain(-4)),
        ("int32 where value > 5 and value < 3", Domain(6, 2)),
        ("int32 where value > 5 or value < 3", Domain()),
        ("int32 where not (value > 5)", Domain()),
        ("int32 where value > 5 and value + 1 < 9", Domain(6)),
        ("int32 where value % 3 == 4", Domain(step=3, remainder=1)),
        ("int32 where value % 2 == 0 and value % 3 == 0", Domain(step=2)),
        ("int32 where value % value == 0", Domain()),
        ("int32 where value < LIMIT", Domain(None, 8)),
        ("int32 where -LIMIT <= value and TOP >= value", Domain(-9, 40)),
        ("int32 where value < config.TOP and value % STEP == 1", Domain(None, 39, step=4, remainder=1)),
        ("int32 where value < OTHER", Domain()),
        ("float64 where 0 < value < RATE", Domain(0.0, 9.5)),
        ("string where len(value) < LONGEST", Domain(longest=8)),
        ("float64 where 0 < value < 0.5", Domain(0.0, 0.5)),
        ("string where 0 < len(value) <= 8", Domain(shortest=1, longest=8)),
        ("string where value.len() == 4", Domain(shortest=4, longest=4)),
        ("string where value > 'a'", Domain()),
        ("tuple[int32, ...] where len(value) < 3", Domain(longest=2)),
        ("Small where value > 3", Domain(4, 9)),
    ],
)
def test_the_limits_of_a_condition(tmp_path: Path, declaration: str, expected: Domain) -> None:
    constants = (
        "const LIMIT = 9\nconst STEP = 2 + 2\nconst RATE: float64 = 9.5\nlet OTHER = 9\nconst LONGEST: int64 = 9\n"
    )
    source = (
        "import config\nfrom config import TOP\n"
        f"{constants}type Small = int32 where value < 10\ntype Tested = {declaration}\n"
    )
    analyses = analyze(tmp_path, source, config="export const TOP = 40\n")
    [symbol] = [analysis["symbols"]["Tested"] for analysis in analyses.values() if "Tested" in analysis["symbols"]]
    assert symbol.domain == expected


def test_a_len_of_the_program_says_nothing(tmp_path: Path) -> None:
    source = "pure fn len(text: string) -> int32:\n    return 5\ntype Tested = string where len(value) > 4\n"
    analyses = analyze(tmp_path, source)
    [symbol] = [analysis["symbols"]["Tested"] for analysis in analyses.values() if "Tested" in analysis["symbols"]]
    assert symbol.domain == Domain()


def test_a_condition_gives_no_generator_to_a_type_without_one(tmp_path: Path) -> None:
    source = """\
record Span:
    low: int32
type Ordered = Span where value.low > 0
type Pair = tuple[int32, Span] where true
test 'x'(span: Ordered):
    assert true
test 'y'(pair: Pair):
    assert true
"""
    assert [message for _, _, message in errors(tmp_path, source)] == [
        "Test parameter 'span' has no builtin generator for 'Ordered'",
        "Test parameter 'pair' has no builtin generator for 'Span'",
    ]

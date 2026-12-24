"""`invariant` and `decreases` of a loop, for docs/examples/04-expert/30b-loop-contracts.sl."""

from __future__ import annotations

import pytest

from conftest import find_first
from src.parser import ASTType, ParserError


@pytest.mark.parametrize("header", ["loop i < 3", "loop", "for i in 0..3", "for index, i in values"])
def test_clauses_start_the_body_of_a_loop(parse, header: str) -> None:
    source = f"fn f() -> None:\n    {header}:\n        invariant (i + 1) > 0, 'low'\n        decreases -i\n        print(i)\n"
    kind = ASTType.LOOP_STATEMENT if header.startswith("loop") else ASTType.FOR_STATEMENT
    loop = find_first(parse(source), kind)
    clauses = loop.metadata["contract"]
    assert [(clause.value, clause.metadata.get("message")) for clause in clauses] == [
        ("invariant", "low"),
        ("decreases", None),
    ]
    assert loop.children[-1].type == ASTType.CALL_EXPRESSION


def test_the_words_stay_names(parse) -> None:
    source = "fn f() -> None:\n    loop invariant < 2:\n        invariant += 1\n        decreases := 2\n        decreases(1)\n"
    loop = find_first(parse(source), ASTType.LOOP_STATEMENT)
    assert "contract" not in loop.metadata
    assert len(loop.children) == 3


@pytest.mark.parametrize(
    ("body", "code", "message"),
    [
        ("invariant i > 0\n", "E0400", "A loop needs a statement after its contract"),
        ("i += 1\n        invariant i > 0\n", "E0388", "Expected a new line after the statement but got 'i'"),
        ("decreases i, 2\n        i += 1\n", "E0388", "Expected a new line after the statement but got ','"),
        ("requires i > 0\n        i += 1\n", "E0388", "Expected a new line after the statement but got 'i'"),
    ],
)
def test_misplaced_clauses(parse, body: str, code: str, message: str) -> None:
    with pytest.raises(ExceptionGroup) as caught:
        parse(f"fn f() -> None:\n    let i = 0\n    loop i < 3:\n        {body}")
    error = caught.value.exceptions[0]
    assert isinstance(error, ParserError)
    assert (error.code, error.message) == (code, message)

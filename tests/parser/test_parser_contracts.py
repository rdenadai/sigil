"""`requires`, `ensures` and `invariant`, for docs/examples/04-expert/30-contracts.sl."""

from __future__ import annotations

import pytest

from src.parser import ASTType, ParserError


def clauses(node) -> list[tuple[str, str | None]]:
    return [(clause.value, clause.metadata.get("message")) for clause in node.metadata.get("contract", ())]


def test_clauses_start_a_function_body(parse) -> None:
    source = """fn clamp(x: int32, low: int32) -> int32:
    requires low <= 10, 'low is small'
    requires (x + 1) > 0
    ensures -low <= result
    return x
"""
    [function] = parse(source)["body"]
    assert clauses(function) == [
        ("requires", "low is small"),
        ("requires", None),
        ("ensures", None),
    ]
    assert [child.type for child in function.children] == [ASTType.RETURN_STATEMENT]


def test_a_method_and_a_local_function_keep_their_clauses(parse) -> None:
    source = """class Account:
    fn draw(self, amount: int32) -> int32:
        requires amount > 0
        fn inner(x: int32) -> int32:
            ensures result == x
            return x
        return inner(amount)
"""
    [account] = parse(source)["body"]
    [method] = account.children
    assert clauses(method) == [("requires", None)]
    assert clauses(method.children[0]) == [("ensures", None)]


def test_an_abstract_method_can_have_a_contract(parse) -> None:
    source = "abstract class Shape:\n    fn area(self, k: int32) -> int32:\n        requires k > 0\n        pass\n"
    [method] = parse(source)["body"][0].children
    assert method.value.is_abstract_stub and clauses(method)


def test_invariants_follow_the_fields_of_a_record(parse) -> None:
    source = "record Span:\n    low: int32\n    high: int32\n    invariant low <= high, 'order'\n"
    [record] = parse(source)["body"]
    assert [field.value.name for field in record.children] == ["low", "high"]
    assert clauses(record) == [("invariant", "order")]


def test_the_words_stay_names_everywhere_else(parse) -> None:
    source = """record Rule:
    requires: int32
    invariant: int32

fn requires(ensures: list[int32], invariant: int32) -> int32:
    invariant := 1
    ensures[0]
    let requires = 3
    ensures.append(requires)
    return invariant

fn other(ensures: Rule) -> None:
    ensures.requires
"""
    record, function, other = parse(source)["body"]
    assert [field.value.name for field in record.children] == ["requires", "invariant"]
    assert not clauses(function) and not clauses(other)


@pytest.mark.parametrize(
    ("source", "code", "text"),
    [
        ("fn f(x: int32) -> None:\n    requires x > 0\n", "E0400", "A function needs a statement after its contract"),
        (
            "record R:\n    a: int32\n    invariant a > 0\n    b: int32\n",
            "E0400",
            "The fields of a record go before its invariants",
        ),
        (
            "fn f(x: int32) -> int32:\n    let y = x\n    requires y > 0\n    return x\n",
            "E0388",
            "Expected a new line after the statement but got 'y'",
        ),
        ("fn f(x: int32) -> int32:\n    requires x > 0 x\n    return x\n", "E0388", "Expected a new line"),
    ],
)
def test_misplaced_clauses_are_errors(parse, source: str, code: str, text: str) -> None:
    with pytest.raises(ExceptionGroup) as caught:
        parse(source)
    error = caught.value.exceptions[0]
    assert isinstance(error, ParserError)
    assert error.code == code and text in str(error)


@pytest.mark.parametrize(
    "source",
    [
        "fn f(x: int32) -> int32:\n    let y = x\n    ensures y > 0\n    return x\n",
        "class A:\n    pub x: int32 = 1\n    invariant x > 0\n",
    ],
)
def test_a_misplaced_clause_says_where_a_contract_goes(parse, source: str) -> None:
    with pytest.raises(ExceptionGroup) as caught:
        parse(source)
    assert "A contract goes before the other statements" in caught.value.exceptions[0].help

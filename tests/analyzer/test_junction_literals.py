"""A number literal in `any` or `all` takes a type as it does alone (docs/examples/03-advanced/18-junctions.sl)."""

from itertools import product

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser

VALUES = {
    "int8": "int8(3)",
    "int32": "3",
    "int64": "int64(3)",
    "float32": "float32(3)",
    "float64": "3.5",
    "byte": "byte(3)",
    "complex": "complex(3.0, 1.0)",
}
LITERALS = ["1", "-1", "300", "1.5", "3000000000"]
HEAD = "".join(f"fn take_{kind}(x: {kind}) -> {kind}:\n    return x\n" for kind in VALUES) + "fn main() -> None:\n"


def _errors(body: str) -> list[tuple[str, str]]:
    lines = f"{HEAD}    {body}".splitlines()
    try:
        SemanticAnalyzer(Parser(Lexer("main.sl", lines).tokenize(), lines).parse()).analyze()
    except ExceptionGroup as group:
        return [(error.code, error.message) for error in group.exceptions]  # type: ignore[attr-defined]
    return []


@pytest.mark.parametrize("kind", VALUES)
def test_a_literal_member_adapts_like_a_literal_operand(kind: str) -> None:
    for literal, operator in product(LITERALS, ["==", "<", "+", "//", "&"]):
        start = f"let x: {kind} = {VALUES[kind]}\n    let r = "
        for alone, distributed in (
            (f"x {operator} {literal}", f"x {operator} any({literal})"),
            (f"x {operator} {literal}", f"any(x, all(x)) {operator} {literal}"),
            (f"x {operator} {literal}", f"x {operator} any(all({literal}), x)"),
            (f"{literal} {operator} x", f"any({literal}, x) {operator} x"),
            (f"{literal} {operator} x", f"{literal} {operator} any(x, x)"),
        ):
            expected, found = _errors(start + alone), _errors(start + distributed)
            assert bool(found) == bool(expected), (alone, distributed, found)
            if expected and "out of range" in expected[0][1]:
                assert expected[0] in found


@pytest.mark.parametrize("kind", VALUES)
def test_a_literal_member_adapts_to_its_place(kind: str) -> None:
    for literal in LITERALS:
        for alone, distributed in (
            (f"let a: {kind} = {literal}", f"let a: any[{kind}] = any({literal})"),
            (f"take_{kind}({literal})", f"take_{kind}(all({literal}))"),
        ):
            expected, found = _errors(alone), _errors(distributed)
            assert bool(found) == bool(expected), (alone, distributed, found)
            if expected and "out of range" in expected[0][1]:
                assert found == expected


def test_a_member_that_is_no_literal_keeps_its_type() -> None:
    body = "let x: int64 = 3\n    let y: int32 = 4\n    print(x == any(1, y))"
    assert _errors(body) == [("E0300", "Cannot compare int64 with int32")]


def test_members_of_two_types_give_a_literal_no_type() -> None:
    body = "let x: int64 = 3\n    let y: int32 = 4\n    print(any(x, y) == 1)"
    assert _errors(body) == [("E0300", "Cannot compare int64 with int32")]

"""A `_` inside a pattern covers what a name covers there (docs/examples/02-intermediate/14-match.sl)."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


def _errors(subject: str, arms: list[str]) -> list[str | None]:
    lines = [
        "record Point:",
        "    x: int32",
        "    y: string",
        f"fn inspect(value: {subject}) -> int32:",
        "    return match value:",
        *(f"        {arm} => {index}" for index, arm in enumerate(arms)),
    ]
    try:
        SemanticAnalyzer(Parser(Lexer("match.sl", lines).tokenize(), lines).parse()).analyze()
    except ExceptionGroup as group:
        return [error.code for error in group.exceptions]  # type: ignore[attr-defined]
    return []


@pytest.mark.parametrize(
    ("subject", "arms"),
    [
        ("Result[int32, string]", ["Ok(_)", "Err(_)"]),
        ("Result[int32, string]", ["Err(_)", "Ok(n)"]),
        ("Result[int32, string]", ["Ok(_) if 1 > 2", "Ok(_)", "Err(e)"]),
        ("Result[int32, string]", ["Ok(1)", "Ok(_)", "Err(_)"]),
        ("Result[int32, string]", ["Ok(_)", "_"]),
        ("Result[tuple[int32, string], int32]", ["Ok((1, _))", "Ok(_)", "Err(_)"]),
        ("Option[Result[int32, string]]", ["None", "Ok(_)", "_"]),
        ("tuple[int32, string]", ["(1, _)", "(_, 'a')", "(_, _)"]),
        ("Point", ["Point { x: 1, y: _ }", "Point { x: _, y }", "_"]),
        ("list[int32]", ["[_]", "[_, 2]", "[_, ..._]", "_"]),
        ("Union[int32, string]", ["_: int32", "_: string"]),
        ("int32", ["_ if value > 1", "1", "_"]),
        # The final arm may name the value, or list values it already covers.
        ("int32", ["1", "_ as other"]),
        ("int32", ["1", "2 or _"]),
        ("int32", ["1", "(_ or 2) as other"]),
        ("string", ["_ as other"]),
        ("Point", ["Point { x: 1 }", "_ as other"]),
        ("list[int32]", ["[]", "[1] or _"]),
        ("Result[int32, string]", ["Ok(_)", "Err('a') or _"]),
        ("tuple[int32, string]", ["(1, _)", "(2, _) or _"]),
    ],
)
def test_nested_wildcards_are_accepted_in_any_arm(subject: str, arms: list[str]) -> None:
    assert _errors(subject, arms) == []


@pytest.mark.parametrize(
    ("subject", "arms", "code"),
    [
        ("Result[int32, string]", ["Ok(_)"], "E0320"),
        ("Result[int32, string]", ["Ok(_) if 1 > 2", "Err(_)"], "E0320"),
        ("Result[int32, string]", ["Ok(_)", "Err(_) if 1 > 2"], "E0320"),
        ("Result[tuple[int32, string], int32]", ["Ok((1, _))", "Err(_)"], "E0320"),
        ("Result[int32, string]", ["Ok(_)", "Err('a')"], "E0320"),
        ("tuple[int32, string]", ["(1, _)", "(2, _)"], "E0376"),
        ("int32", ["1", "_ if value > 1"], "E0376"),
        ("int32", ["1", "_ as other if value > 1"], "E0376"),
        ("int32", ["1", "2 or _ if value > 1"], "E0376"),
        ("int32", ["1", "2 or 3"], "E0376"),
        ("int32", ["1", "other or _"], "E0376"),
        # An arm after a tuple that matches everything can never run.
        ("tuple[int32, string]", ["(_, _)", "_"], "E0321"),
        ("tuple[int32, string]", ["(n, _)", "(1, _)", "_"], "E0321"),
        ("Union[int32, string]", ["_: int32", "_: int32", "_: string"], "E0321"),
        ("Union[int32, string]", ["_: int32", "_ if 1 > 2"], "E0320"),
    ],
)
def test_nested_wildcards_do_not_hide_a_missing_or_dead_arm(subject: str, arms: list[str], code: str) -> None:
    assert _errors(subject, arms) == [code]


@pytest.mark.parametrize(
    ("subject", "arms"),
    [
        ("None", ["None"]),
        ("Result[None, string]", ["Ok(None)", "Err(_)"]),
        ("tuple[None, bool]", ["(None, true)", "(_, false)"]),
        ("tuple[None, int32]", ["(None, _)", "_"]),
        ("Option[tuple[None, int32]]", ["(None, _)", "None"]),
    ],
)
def test_none_is_the_only_value_of_its_type(subject: str, arms: list[str]) -> None:
    assert _errors(subject, arms) == []


def test_none_covers_only_the_absent_value_of_an_option() -> None:
    assert _errors("Result[Option[int32], string]", ["Ok(None)", "Err(_)"]) == ["E0320"]

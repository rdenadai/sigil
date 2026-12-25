"""`==` and `!=` between an `Option` or a union and a value that it can hold.

Coverage programs: docs/examples/02-intermediate/28-json-values.sl, docs/examples/03-advanced/15e-union-members.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.analyzer import SemanticError
from tests.analyzer.purity.programs import analyze


def _found(folder: Path, source: str) -> list[SemanticError]:
    try:
        analyze(folder, source)
    except ExceptionGroup as group:
        return list(group.exceptions)  # type: ignore[arg-type]
    return []


def _errors(folder: Path, setup: str, comparison: str) -> list[SemanticError]:
    return _found(folder, f"fn main() -> None:\n    {setup}\n    print({comparison})\n")


@pytest.mark.parametrize(
    ("kind", "other"),
    [
        ("Option[int32]", "41"),
        ("Option[int64]", "small"),
        ("Option[int64]", "3000000000"),
        ("Option[int8]", "5"),
        ("Option[float64]", "0.1"),
        ("Option[float64]", "2"),
        ("Option[bool]", "true"),
        ("Option[list[float64]]", "[0.1, 2]"),
        ("Option[map[string, int32]]", "{}"),
        ("Option[tuple[int64, float64]]", "(1, 0.1)"),
        ("Option[Option[int32]]", "41"),
        ("Option[Result[int32, string]]", "Ok(1)"),
        ("Option[Union[int64, string]]", "None"),
        ("Option[Union[int64, string]]", "'a'"),
        ("Option[Union[int64, string]]", "small"),
        ("Union[int64, list[string]]", "[]"),
        ("Union[int64, Option[string]]", "None"),
        ("Option[list[Option[int32]]]", "[1, None]"),
        ("Option[int8]", "any(1, 2)"),
        ("Option[int32]", "any(None, 2)"),
    ],
)
def test_a_value_that_fits_can_be_compared(tmp_path: Path, kind: str, other: str) -> None:
    setup = f"let small: int32 = 1\n    let values: list[{kind}] = []\n    let value = values.get(0)"
    assert _errors(tmp_path, setup, f"value == {other}") == []
    assert _errors(tmp_path, setup, f"value != {other}") == []
    assert _errors(tmp_path, setup, f"{other} == value") == []


@pytest.mark.parametrize(
    ("kind", "other", "message", "note"),
    [
        (
            "Option[int32]",
            "'a'",
            "Cannot compare Option[int32] with string",
            "Option[int32] can only be None or int32",
        ),
        ("Option[int32]", "wide", "Cannot compare Option[int32] with int64", "Option[int32] can only be None or int32"),
        (
            "Union[int32, string]",
            "None",
            "Cannot compare Union[int32, string] with none",
            "Union[int32, string] can only be int32 or string",
        ),
        (
            "Option[Union[bool, string]]",
            "(1, 2)",
            "Cannot compare Option[Union[bool, string]] with tuple[int32, int32]",
            "Option[Union[bool, string]] can only be None, bool or string",
        ),
    ],
)
def test_a_type_that_the_value_never_has_is_an_error(
    tmp_path: Path, kind: str, other: str, message: str, note: str
) -> None:
    setup = f"let wide: int64 = 1\n    let values: list[{kind}] = []\n    let value = values.get(0)"
    for comparison in (f"value == {other}", f"value != {other}"):
        (error,) = _errors(tmp_path, setup, comparison)
        assert (error.code, error.message, error.note) == ("E0300", message, note)


def test_two_plain_types_have_no_note(tmp_path: Path) -> None:
    (error,) = _errors(tmp_path, "let value = 1", "value == 'a'")
    assert error.note is None


def test_an_order_still_needs_plain_values(tmp_path: Path) -> None:
    (error,) = _errors(tmp_path, "let value: Option[int32] = 1", "value < 5")
    assert error.message == "Cannot compare Option[int32] with int32"


def test_the_comparison_does_not_narrow(tmp_path: Path) -> None:
    source = "fn f(value: Option[int32]) -> int32:\n    if value == 41:\n        return value\n    return 0\n"
    (error,) = _found(tmp_path, source)
    assert "Option[int32]" in error.message


def test_a_class_with_another_equals_is_still_an_error(tmp_path: Path) -> None:
    source = (
        "class Key:\n    pub fn equals(self, other: string) -> bool:\n        return true\n"
        "fn f(value: Option[Key]) -> bool:\n    return value == Key()\n"
    )
    (error,) = _found(tmp_path, source)
    assert error.message == "Cannot compare values of type Option[Key]"


def test_a_pure_function_runs_the_equals_of_the_value(tmp_path: Path) -> None:
    """A comparison with None runs no method."""
    source = (
        "class Key:\n    pub fn equals(self, other: Self) -> bool:\n        print('x')\n        return true\n"
        "pure fn f(value: Option[Key], key: Key) -> bool:\n    return value == key\n"
    )
    (error,) = _found(tmp_path, source)
    assert error.message == "'f' is declared pure but calls 'Key.equals', which prints"
    assert _found(tmp_path, source.replace("value == key", "value == None")) == []

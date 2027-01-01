"""Preserve integer alternatives when a nested numeric conversion would round."""

import json
from pathlib import Path

import pytest

from tests.frontend.native_check import run_check


@pytest.mark.parametrize(
    ("left", "right", "common"),
    [
        ("list[int32]", "list[float32]", "Union[list[float32], list[int32]]"),
        ("set[float64]", "set[int64]", "Union[set[float64], set[int64]]"),
        ("Option[int32]", "Option[float32]", "Union[Option[float32], Option[int32]]"),
        ("int64", "Option[float64]", "Union[Option[float64], int64]"),
        ("map[int64, string]", "map[float64, string]", "Union[map[float64, string], map[int64, string]]"),
        ("map[string, int32]", "map[string, float32]", "Union[map[string, float32], map[string, int32]]"),
        ("tuple[string, int32]", "tuple[string, float32]", "Union[tuple[string, float32], tuple[string, int32]]"),
        ("tuple[int32, int32]", "tuple[float32, ...]", "Union[tuple[float32, ...], tuple[int32, int32]]"),
        ("list[Option[int64]]", "list[Option[float64]]", "Union[list[Option[float64]], list[Option[int64]]]"),
        ("list[int32]", "list[float64]", "list[float64]"),
        ("int32", "float32", "float32"),
    ],
)
@pytest.mark.parametrize("choice", ["flag ? left : right", "match flag:\n        true => left\n        _ => right"])
def test_numeric_branch_types(
    native_check_binary: Path, tmp_path: Path, left: str, right: str, common: str, choice: str
) -> None:
    # A deliberately incompatible annotation exposes the inferred type without contextualizing the choice.
    source = (
        f"fn pick(flag: bool, left: {left}, right: {right}):\n    let value = {choice}\n    let bad: bool = value\n"
    )
    (tmp_path / "main.sl").write_text(source)
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    [error] = json.loads(result.stdout)["diagnostics"]
    assert (error["code"], error["message"]) == ("E0300", f"Cannot assign {common} to bool")


@pytest.mark.parametrize(
    ("body", "code", "message"),
    [
        (
            "let xs = flag ? [1] : [1.5]\n    let result = match xs:\n        [v] => v\n        _ => 0",
            "E0324",
            "a list pattern could match more than one member of Union[list[float32], list[int32]]",
        ),
        (
            "let xs = flag ? ![1] : ![1.5]",
            "E0300",
            "Union[array[float32, 1], array[int32, 1]] cannot hold a member of type array[float32, 1]",
        ),
        (
            "let xs = [[1], [1.5]]\n    let bad: bool = xs",
            "E0300",
            "Cannot assign list[Union[list[float32], list[int32]]] to bool",
        ),
    ],
)
def test_nested_choice_diagnostics(
    native_check_binary: Path, tmp_path: Path, body: str, code: str, message: str
) -> None:
    (tmp_path / "main.sl").write_text(f"fn pick(flag: bool):\n    {body}\n")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    [error] = json.loads(result.stdout)["diagnostics"]
    assert (error["code"], error["message"]) == (code, message)


@pytest.mark.parametrize(
    ("expression", "common"),
    [
        ("{1, 1.5}", "set[float32]"),
        ("{1: 'one', 1.5: 'other'}", "map[float32, string]"),
        ("{'one': 1, 'other': 1.5}", "map[string, float32]"),
        ("[1, 1.5, 'text']", "list[Union[float32, int32, string]]"),
        ("[[1], [1.5], 'text']", "list[Union[list[float32], list[int32], string]]"),
        ("['text', [1.5], [1]]", "list[Union[list[float32], list[int32], string]]"),
    ],
)
def test_numeric_promotion_depends_on_all_literal_members(
    native_check_binary: Path, tmp_path: Path, expression: str, common: str
) -> None:
    (tmp_path / "main.sl").write_text(f"fn main():\n    let value = {expression}\n    let bad: bool = value\n")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    [error] = json.loads(result.stdout)["diagnostics"]
    assert (error["code"], error["message"]) == ("E0300", f"Cannot assign {common} to bool")

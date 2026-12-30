"""Generic calls keep concrete arguments in provided methods and map literals."""

import json
from pathlib import Path

import pytest

from src.cli.command import main
from tests.frontend.native_check import run_check


def compare_check(
    binary: Path, folder: Path, capsys: pytest.CaptureFixture[str], source: str, code: str | None = None
) -> None:
    entry = folder / "main.sl"
    entry.write_text(source)
    args = ["--format=json", str(entry)]
    assert main(["check", *args]) == 0
    expected = json.loads(capsys.readouterr().out)["diagnostics"]
    assert [item["code"] for item in expected] == ([] if code is None else [code])
    result = run_check(binary, folder, *args)
    assert (result.returncode, result.stderr) == (0, "")
    assert json.loads(result.stdout)["diagnostics"] == expected


@pytest.mark.parametrize(
    ("requirement", "expression", "value", "result"),
    [
        ("Equatable", "x.equals(x)", "3", "bool"),
        ("Equatable", "x.equals(x)", "[1, 2]", "bool"),
        ("Comparable", "x.compare(x)", "3", "int32"),
        ("Sized", "x.len()", "'abc'", "int64"),
        ("Sized", "x.len()", "[1, 2]", "int64"),
    ],
)
def test_specialized_provided_method(
    native_check_binary: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    requirement: str,
    expression: str,
    value: str,
    result: str,
) -> None:
    source = f"""pure fn read[T: {requirement}](x: T) -> {result}:
    return {expression}
fn main():
    print(read({value}))
"""
    compare_check(native_check_binary, tmp_path, capsys, source)


@pytest.mark.parametrize("literal", ["{1: 2}", "{1: 2, 3: 4}"])
def test_generic_map_key_and_value_placement(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], literal: str
) -> None:
    source = f"""fn combine[K, V](items: map[K, V], key: K, value: V) -> map[K, V]:
    items.set(key, value)
    return items
fn main():
    let key: int64 = 7
    let value: int8 = 5
    let items: map[int64, int8] = combine({literal}, key, value)
    print(items.len())
"""
    compare_check(native_check_binary, tmp_path, capsys, source)


def test_range_rejects_named_argument(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    compare_check(native_check_binary, tmp_path, capsys, "fn main():\n    let values = range(end=3)\n", "E0306")

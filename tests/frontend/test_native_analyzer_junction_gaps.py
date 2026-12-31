"""Junction argument binding, indexing, writes, ordering and union placement."""

import json
from pathlib import Path

import pytest

from src.cli.command import main
from tests.frontend.native_check import run_check


def compare_junction(
    binary: Path, folder: Path, capsys: pytest.CaptureFixture[str], source: str, code: str | None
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
    ("arguments", "code"),
    [
        ("right=any(1, 2), left=3", None),
        ("right=any(1, 'two'), left=3", "E0307"),
        ("right='two', left=3", "E0307"),
        ("1, left=2", "E0363"),
        ("left=1, missing=2", "E0363"),
        ("left=1", "E0306"),
        ("1", "E0306"),
        ("1, 2, 3", "E0306"),
    ],
)
def test_junction_parameters(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], arguments: str, code: str | None
) -> None:
    source = f"""fn add(left: int32, right: int32) -> int32:
    return left + right
fn sub(left: int32, right: int32) -> int32:
    return left - right
fn main():
    let actions = any(add, sub)
    print(actions({arguments}))
"""
    compare_junction(native_check_binary, tmp_path, capsys, source, code)


@pytest.mark.parametrize(
    ("statement", "code"),
    [
        ("print(values[0](1))", "E0364"),
        ("print(values[i](1))", "E0364"),
        ("values.field := 1", "E0382"),
        ("print(0 < values < 3)", "E0300"),
        ("print(values < values < values)", "E0300"),
    ],
)
def test_junction_invalid_operations(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], statement: str, code: str
) -> None:
    source = f"""fn main():
    let i = 0
    let values: any[int32] = any(1, 2)
    {statement}
"""
    compare_junction(native_check_binary, tmp_path, capsys, source, code)


@pytest.mark.parametrize(
    ("declaration", "code"),
    [
        ("let selected: any[complex] = any(number)", None),
        ("let selected = any((number, 3))", "E0382"),
        ("let selected = any(items)", "E0382"),
    ],
)
def test_junction_union_storage(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], declaration: str, code: str | None
) -> None:
    source = f"""fn select(number: Union[int64, float32], items: list[Union[int32, string]]):
    {declaration}
fn main():
    print(1)
"""
    compare_junction(native_check_binary, tmp_path, capsys, source, code)

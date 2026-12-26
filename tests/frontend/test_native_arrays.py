"""Exercise fixed arrays and their managed elements in the Sigil backend."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_builds_indexes_iterates_and_freezes_arrays(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """record Snapshot:
    values: array[int64, 3]
fn main():
    let numbers: array[int64, 3] = ![2, 3, 4]
    let copy = Snapshot { values: numbers }
    numbers.set(1, 9)
    for index, value in numbers:
        print(`{index}={value}`)
    print(numbers.get(-1, 55))
    print(numbers.get(1))
    print(9 in numbers)
    print(numbers.contains(3))
    print(numbers == copy.values)
    print(copy.values)
    let empty: array[bool, 0] = ![]
    print(len(empty))
    let bits = ![true, false]
    print(`{bits.get(1)} {bits}`)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "0=2\n1=9\n2=4\n55\n9\ntrue\nfalse\nfalse\n[2, 3, 4]\n0\nfalse [true, false]\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_releases_array_elements_when_a_later_value_fails(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn next_text(valid: bool) -> Result[string, string]:
    if valid:
        return Ok('reached')
    return Err('failed')
fn pair(valid: bool) -> Result[array[string, 2], string]:
    return Ok(![`first {1}`, try next_text(valid)])
fn main():
    print(pair(false))
    print(pair(true))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "Err(failed)\nOk([first 1, reached])\n", "")


@pytest.mark.e2e
def test_native_codegen_keeps_the_array_alive_while_evaluating_an_index(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """let active: array[int32, 1] = ![7]
fn replace() -> int64:
    active := ![9]
    return 0
fn main():
    print(active.get(replace()))
    print(active.get(0))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "7\n9\n", "")

"""Check fixed aggregate destructuring with the Python frontend blocked."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_destructures_nested_patterns_and_exports_each_binding(
    native_codegen: Path, tmp_path: Path
) -> None:
    (tmp_path / "choices.sl").write_text(
        """record Entry:
    name: string
    counts: tuple[int32, int32]
let (left, right) = (10, 20)
(left, right) := (right, left)
let item = Entry { name: 'café', counts: (left, right) }
export const Entry { name, counts: (first, second) } = item
"""
    )
    (tmp_path / "main.sl").write_text(
        """from choices import name, first, second
fn main():
    let (text, (initial, _), ...tail) = (name, (first, false), second, 30)
    print(`{text}: {initial} {tail}`)
    let (_, ...empty) = (text,)
    print(empty)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "café: 20 (10, 30)\n()\n", "")


@pytest.mark.e2e
def test_native_codegen_preserves_live_values_and_holds_an_entire_assignment(
    native_codegen: Path, tmp_path: Path
) -> None:
    (tmp_path / "main.sl").write_text(
        """fn bind(flag: bool) -> Result[string, string]:
    if flag:
        return Ok('done')
    return Err('stop')
fn tracked() -> string:
    print('source')
    return `first {1}`
fn unpack(ok: bool) -> Result[string, string]:
    let (first, second) = (tracked(), try bind(ok))
    return Ok(`{first}: {second}`)
fn main():
    let first = [1]
    let second = [2]
    (first, second) := (second, first)
    first.append(3)
    let ((swapped,), ...saved) = ((first,), second)
    swapped.append(4)
    second.append(5)
    print(first)
    print(second)
    print(saved)
    print(unpack(false))
    print(unpack(true))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "[2, 3, 4]\n[1, 5]\n([1],)\nsource\nErr(stop)\nsource\nOk(first 1: done)\n",
        "",
    )

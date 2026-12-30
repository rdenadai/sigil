"""Check fixed aggregate destructuring with the Python frontend blocked."""

import json
from pathlib import Path

import pytest

from src.cli.command import main
from tests.frontend.native_check import run_check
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


@pytest.mark.e2e
def test_native_for_bindings_destructure_tuple_record_and_map_items(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """record Note:
    name: string
    times: int32

fn main() -> Result[None, PipelineError]:
    let pairs = [('ana'.upper(), 7), ('bia'.upper(), 9)]
    for index, (name, _) in pairs:
        print(`{index}: {name}`)
    let notes = [Note { name: 'hello'.upper(), times: 2 }]
    for Note { name, times } in notes:
        print(`{name}: {times}`)
    let windows = {'first'.upper(): (3, 8)}
    for key, (start, stop) in windows:
        print(`{key}: {stop - start}`)
    for index, (key, (start, _)) in iter(windows):
        print(`{index}: {key} {start}`)
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "0: ANA\n1: BIA\nHELLO: 2\nFIRST: 5\n0: FIRST 3\n",
        "",
    )


@pytest.mark.e2e
def test_native_tuple_assignment_contextualizes_nested_results_and_rest(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn show(value: Result[int32, string]):
    match value:
        Ok(number) => print(number)
        Err(message) => print(message)
        _ => print('unexpected')

fn main():
    let first: Result[int32, string] = Ok(1)
    let tail = (first,)
    ((first, _), ...tail) := ((Ok(2), 0), Err('problem'))
    let (second,) = tail
    show(first)
    show(second)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "2\nproblem\n", "")


@pytest.mark.e2e
def test_unpacking_preserves_numbers_before_sibling_writes(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn nothing() -> None:
    return None
fn consume(value: None) -> int32:
    return 1
fn main() -> None:
    let source = 3
    let (size, _, (empty, last)) = (source, source := 4, (nothing(), source))
    let left: array[int32, size] = ![1, 2, 3]
    let right: array[int32, last] = ![1, 2, 3, 4]
    print(left.len())
    print(right.len())
    print(consume(empty))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "3\n4\n1\n", "")


@pytest.mark.parametrize(
    ("loop", "body", "codes"),
    [
        ("(b, c) in [(a, b)]", "b.parent := a", ["E0379"]),
        ("i, (b, c) in [(a, b)]", "print(i)", ["E0379"]),
        ("item in [(a, b)]", "print(1)", ["E0379"]),
        ("_ in [(a, b)]", "print(1)", ["E0379"]),
        ("(b, c) in [(a, b)]", "print(unknown)", ["E0361"]),
        ("b in [a]", "b.parent := a", []),
    ],
)
def test_loop_checks_frozen_copies_before_unpacking_recursive_classes(
    native_check_binary: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    loop: str,
    body: str,
    codes: list[str],
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        f"""class Folder:
    pub parent: Option[Folder] = None

fn change(a: Folder, b: Folder):
    a.parent := b
    for {loop}:
        {body}
"""
    )
    assert main(["check", "--format=json", str(source)]) == 0
    expected = json.loads(capsys.readouterr().out)["diagnostics"]
    assert [item["code"] for item in expected] == codes
    checked = run_check(native_check_binary, tmp_path, "--format=json", source.name)
    assert json.loads(checked.stdout)["diagnostics"] == expected

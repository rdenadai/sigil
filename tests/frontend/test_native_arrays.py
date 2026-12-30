"""Exercise fixed arrays and their managed elements in the Sigil backend."""

import json
from pathlib import Path
import subprocess

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_defaults_fixed_arrays_in_a_loop(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """const LENGTH = comptime 100000

fn main():
    let numbers = array[int32, LENGTH].default()
    print(numbers.len())
    print(numbers.get(LENGTH - 1))
    let lists = array[list[string], 3].default()
    lists.get(0).append('changed')
    print(lists.get(0))
    print(lists.get(1))
    let nested = array[array[int32, 0], 2].default()
    print(nested)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "100000\n0\n[changed]\n[]\n[[], []]\n", "")


def test_native_default_array_requires_a_default_only_when_nonempty(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """class Item:
    pub number: int32 = 1

fn main():
    let empty = array[Item, 0].default()
    let populated = array[Item, 1].default()
""",
        encoding="utf-8",
    )
    result = subprocess.run(
        [native_codegen, "check", "--format=json", source],
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )
    issues = json.loads(result.stdout)["diagnostics"]
    assert len(issues) == 1
    assert (issues[0]["code"], issues[0]["line"]) == ("E0362", 6)
    assert issues[0]["note"] == "The class 'Item' has no static method 'default'"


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


@pytest.mark.parametrize("initializer", ["", "let observed = bump()\n"])
def test_native_array_length_tracks_initializer_calls(native_codegen: Path, tmp_path: Path, initializer: str) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        f"""let size = 3
fn bump() -> int32:
    return size++
{initializer}fn check(values: array[int32, size]) -> int32:
    return 0
""",
        encoding="utf-8",
    )
    result = subprocess.run(
        [native_codegen, "check", "--format=json", source],
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )
    issues = json.loads(result.stdout)["diagnostics"]
    assert [item["code"] for item in issues] == (["E0380"] if initializer else [])


@pytest.mark.parametrize("length", ["1 / 2", "1 // 0", "9223372036854775807 + 1"])
def test_array_length_rejects_invalid_arithmetic(native_check_binary: Path, tmp_path: Path, length: str) -> None:
    from tests.frontend.native_check import run_check

    (tmp_path / "main.sl").write_text(f"fn main():\n    let values: array[int8, {length}] = ![]\n")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert [(d["code"], d["line"], d["column"]) for d in diagnostics] == [("E0380", 2, 17)]


@pytest.mark.e2e
def test_alias_array_length_uses_preceding_module_value(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """let N = 2
type Row = array[int32, N]
fn pair() -> Row:
    return ![1, 2]
fn main():
    print(pair().len())
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "2\n", "")


@pytest.mark.parametrize(
    ("later", "codes"),
    [
        ("let size = 3", []),
        ("let (size, _) = (3, 0)", []),
        ("let size = 3\nsize := 4", ["E0380"]),
    ],
)
def test_array_signature_falls_back_to_stable_module_lengths(
    native_check_binary: Path, tmp_path: Path, later: str, codes: list[str]
) -> None:
    from tests.frontend.native_check import run_check

    (tmp_path / "main.sl").write_text(
        f"""fn inspect(values: array[int32, size]) -> int32:
    return int32(values.len())
{later}
fn main() -> int32:
    return inspect(![1, 2, 3])
""",
        encoding="utf-8",
    )
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (0, "")
    assert [issue["code"] for issue in json.loads(result.stdout)["diagnostics"]] == codes

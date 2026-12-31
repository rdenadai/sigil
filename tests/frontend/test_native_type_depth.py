"""The adapter and standalone analyzer obey the parser's depth limit."""

import json
from pathlib import Path
import sys

import pytest

from src.cli.command import main
from tests.frontend.native_check import run_check


@pytest.mark.e2e
@pytest.mark.parametrize("depth", [500, 1100, 2100])
def test_deep_option_annotations(
    native_check_binary: Path,
    tmp_path: Path,
    depth: int,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    entry = tmp_path / "main.sl"
    annotation = "Option[" * depth + "int32" + "]" * depth
    entry.write_text(f"fn main() -> None:\n    let x: {annotation} = None\n")
    standalone = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert standalone.returncode == 0, standalone.stderr
    diagnostics = json.loads(standalone.stdout)["diagnostics"]
    if depth == 2100:
        [error] = diagnostics
        assert (error["code"], error["line"]) == ("E0415", 2)
    else:
        assert diagnostics == []

    # A previous Python reference run may already have raised this process's recursion limit.
    monkeypatch.setenv("SIGIL_NATIVE_FRONTEND", str(native_check_binary))
    previous = sys.getrecursionlimit()
    try:
        sys.setrecursionlimit(1000)
        assert main(["check", "--format=json", str(entry)]) == 0
        assert sys.getrecursionlimit() == 1000
        assert json.loads(capsys.readouterr().out)["diagnostics"] == diagnostics
    finally:
        sys.setrecursionlimit(previous)


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("declaration", "depth", "expected"),
    [
        ("record Box[T]:\n    item: T", 33, None),
        ("record Box[T]:\n    item: T", 34, "Box"),
        ("record Box[T]:\n    item: T", 1100, "Box"),
        ("enum Box[T]:\n    Item { item: T }", 34, "Box.Item"),
        ("class Box[T]:\n    pub item: T\n    fn new(item: T):\n        self.item = item", 34, "new"),
        ("protocol Box[T]:\n    fn read(self) -> T", 34, None),
    ],
)
def test_nested_specializations(
    native_check_binary: Path, tmp_path: Path, declaration: str, depth: int, expected: str | None
) -> None:
    annotation = "Box[" * depth + "int32" + "]" * depth
    (tmp_path / "main.sl").write_text(f"{declaration}\nfn read(x: {annotation}) -> None:\n    return\n")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    diagnostics = json.loads(result.stdout)["diagnostics"]
    if expected is None:
        assert diagnostics == []
    else:
        [error] = diagnostics
        assert error["code"] == "E0379"
        assert error["message"] == f"Generic specialization of '{expected}' recursively expands type arguments"
        assert error["line"] == (5 if expected == "new" else None)


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("constructor", "depth", "code", "column"),
    [
        ("list", 1100, None, None),
        ("tuple", 1100, None, None),
        ("list", 2100, "E0415", 9989),
        ("set", 1100, "E0305", 4401),
        ("Range", 1100, "E0372", 6597),
        ("Matrix", 1100, "E0372", 7695),
        ("ClassValue", 1100, "E0361", 12098),
    ],
)
def test_deep_type_constructor_keeps_the_error_site(
    native_check_binary: Path,
    tmp_path: Path,
    constructor: str,
    depth: int,
    code: str | None,
    column: int | None,
) -> None:
    annotation = f"{constructor}[" * depth + "int32" + "]" * depth
    (tmp_path / "main.sl").write_text(f"fn f(x: {annotation}) -> None:\n    return\n")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    diagnostics = json.loads(result.stdout)["diagnostics"]
    if code is None:
        assert diagnostics == []
    else:
        [error] = diagnostics
        assert (error["code"], error["line"], error["column"]) == (code, 1, column)


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("opening", "closing", "error_column"),
    [
        ("map[int32, ", "]", 21965),
        ("Result[", ", int32]", 15548),
        ("tuple[", ", int32]", 13448),
        ("Callable[int32, ", "]", 31945),
        ("array[", ", 1]", 13032),
        ("Task[", "]", 9989),
    ],
)
def test_nested_arguments_in_each_slot(
    native_check_binary: Path,
    tmp_path: Path,
    opening: str,
    closing: str,
    error_column: int,
) -> None:
    for depth in (1100, 2100):
        annotation = opening * depth + "int32" + closing * depth
        (tmp_path / "main.sl").write_text(f"fn f(x: {annotation}) -> None:\n    return\n")
        result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
        assert result.returncode == 0, result.stderr
        diagnostics = json.loads(result.stdout)["diagnostics"]
        if depth == 1100:
            assert diagnostics == []
        else:
            [error] = diagnostics
            assert (error["code"], error["line"], error["column"]) == ("E0415", 1, error_column)


@pytest.mark.e2e
def test_nested_protocol_arguments_preserve_the_binding(native_check_binary: Path, tmp_path: Path) -> None:
    protocol = "protocol Producer:\n    type Item\n    fn get(self) -> Item:\n        ...\n\n"
    # Each associated binding adds both a named argument and a type node.
    for depth in (900, 1100):
        annotation = "Producer[Item=" * depth + "int32" + "]" * depth
        (tmp_path / "main.sl").write_text(f"{protocol}fn f(x: {annotation}) -> None:\n    return\n")
        result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
        assert result.returncode == 0, result.stderr
        diagnostics = json.loads(result.stdout)["diagnostics"]
        if depth == 900:
            assert diagnostics == []
        else:
            [error] = diagnostics
            assert (error["code"], error["line"], error["column"]) == ("E0415", 6, 13981)


@pytest.mark.e2e
def test_deep_row_fields_use_the_tree_limit(native_check_binary: Path, tmp_path: Path) -> None:
    for depth in (900, 1100):
        annotation = "{x: " * depth + "int32" + "}" * depth
        (tmp_path / "main.sl").write_text(f"fn f(x: {annotation}) -> None:\n    return\n")
        result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
        assert result.returncode == 0, result.stderr
        diagnostics = json.loads(result.stdout)["diagnostics"]
        if depth == 900:
            assert diagnostics == []
        else:
            [error] = diagnostics
            assert (error["code"], error["line"], error["column"]) == ("E0415", 1, 4001)


@pytest.mark.e2e
@pytest.mark.parametrize("age", ["int32", "string"])
def test_nested_row_identity_includes_sorted_fields(native_check_binary: Path, tmp_path: Path, age: str) -> None:
    source = """fn read(value: {a: {name: string, age: int32}, b: {x: int32}}) -> int32:
    return value.a.age
fn use(value: {b: {x: int32}, a: {age: TYPE, name: string}}) -> int32:
    return read(value)
"""
    (tmp_path / "main.sl").write_text(source.replace("TYPE", age))
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    codes = [error["code"] for error in json.loads(result.stdout)["diagnostics"]]
    assert codes == ([] if age == "int32" else ["E0301"])


@pytest.mark.e2e
@pytest.mark.parametrize("depth", [600, 1998, 1999, 2000, 6000])
def test_nested_direct_calls_use_the_tree_limit(native_check_binary: Path, tmp_path: Path, depth: int) -> None:
    calls = "f(" * depth + "1" + ")" * depth
    (tmp_path / "main.sl").write_text(f"fn f(a: int32) -> int32:\n    return a\nlet b = {calls}\n")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    diagnostics = json.loads(result.stdout)["diagnostics"]
    if depth < 1999:
        assert diagnostics == []
    else:
        [error] = diagnostics
        assert (error["stage"], error["code"], error["message"]) == ("parser", "E0415", "Source nests too deeply")
        assert error["line"] == 3 and error["column"] >= 4007
        assert error["help"] == "Give a part of the expression a name, or move a part of the code to a function"


@pytest.mark.e2e
def test_nested_direct_calls_still_check_arguments(native_check_binary: Path, tmp_path: Path) -> None:
    calls = "f(" * 600 + "'bad'" + ")" * 600
    (tmp_path / "main.sl").write_text(f"fn f(a: int32) -> int32:\n    return a\nlet b = {calls}\n")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    [error] = json.loads(result.stdout)["diagnostics"]
    assert (error["code"], error["line"], error["column"]) == ("E0307", 3, 1209)


@pytest.mark.e2e
def test_hundreds_of_nested_parentheses_are_accepted(native_check_binary: Path, tmp_path: Path) -> None:
    expression = "(" * 900 + "v" + " + v)" * 900
    (tmp_path / "main.sl").write_text(f"fn main():\n    let v: int64 = 1\n    print({expression})\n")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["diagnostics"] == []


@pytest.mark.e2e
@pytest.mark.parametrize("depth", [300, 998, 999])
def test_nested_blocks_use_the_tree_limit(native_check_binary: Path, tmp_path: Path, depth: int) -> None:
    blocks = "".join("    " * level + "if x > 0:\n" for level in range(1, depth + 1))
    body = "    " * (depth + 1) + "print(x)\n"
    (tmp_path / "main.sl").write_text(f"fn main() -> None:\n    let x = 1\n{blocks}{body}")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    diagnostics = json.loads(result.stdout)["diagnostics"]
    if depth < 999:
        assert diagnostics == []
    else:
        [error] = diagnostics
        assert (error["stage"], error["code"], error["line"]) == ("parser", "E0415", depth + 3)

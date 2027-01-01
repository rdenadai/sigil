"""Native diagnostics for declarations and docs/examples/01-basics/08-builtins-and-casts.sl."""

import json
from pathlib import Path

import pytest

from src.analyzer.schema import SemanticError
from tests.analyzer.test_builtin_analysis import analyze
from tests.frontend.native_check import run_check

# The compiler written in Sigil accepts more than the Python reference here (SEP-008), and words these differently.
NATIVE_MESSAGES = {
    "print expects 1 argument(s), got 0": "print expects at least 1 argument(s), got 0",
    "range expects int32 or int64 arguments, got string": "range expects integer arguments, got string",
}


@pytest.mark.e2e
@pytest.mark.parametrize(
    "source",
    [
        "fn main() -> None:\n    print(value=1)",
        "fn main() -> None:\n    len(items=[1])",
        "fn main() -> None:\n    let callback = len",
        "fn main() -> None:\n    print((1, spawn))",
        "fn length[T](value: T) -> int32:\n    return len(value)",
        "fn main() -> None:\n    print()",
        "fn main() -> None:\n    len()",
        "fn main() -> None:\n    iter(...(), ...())",
        "fn main() -> None:\n    next(...(), 1, 2)",
        "fn main() -> None:\n    to_list(...(), ...())",
        "fn main() -> None:\n    print([any([1], [2])])",
        "fn main() -> None:\n    let numbers = range(...())",
        "fn main() -> None:\n    let numbers = range(...(1, 'x'))",
        "record P:\n    x: int32\nfn main() -> None:\n    let value: P",
        "fn f[T](x: T) -> None:\n    const value: T",
        "class Box:\n    x: int32 = 0\nfn main() -> None:\n    let value: Option[Box]",
        "fn main() -> None:\n    let value: array[int32, 4]",
        "fn main() -> None:\n    let value: Object",
        "fn main() -> None:\n    let (x, y) = (None, 1)",
        "fn main() -> None:\n    let (a, (x, c)) = (1, (None, 2))",
        "fn main() -> None:\n    match None:\n        x if 1 == 2 => print(2)\n        _ => print(1)",
    ],
)
def test_builtin_and_declaration_errors(tmp_path: Path, request: pytest.FixtureRequest, source: str) -> None:
    with pytest.raises(ExceptionGroup) as raised:
        analyze(source + "\n")
    expected = []
    for error in raised.value.exceptions:
        assert isinstance(error, SemanticError)
        expected.append((error.code, NATIVE_MESSAGES.get(error.message, error.message), error.note, error.help))
    (tmp_path / "main.sl").write_text(source + "\n", encoding="utf-8")
    result = run_check(request.getfixturevalue("native_codegen"), tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert [(d["code"], d["message"], d["note"], d["help"]) for d in diagnostics] == expected


@pytest.mark.e2e
@pytest.mark.parametrize(
    "literal, variable",
    [("Box { v: 0.1 }", "box"), ("(1, 0.1)", "pair"), ("{1: 'a'}", "names"), ("[1, -1]", "ports")],
)
def test_comparison_literal_context(native_check_binary: Path, tmp_path: Path, literal: str, variable: str) -> None:
    from tests.analyzer.purity.programs import errors
    from tests.analyzer.test_literals_beside_operators import SETUP

    for left, right in [(literal, variable), (variable, literal)]:
        source = f"{SETUP}{left} == {right}\n"
        assert errors(tmp_path, source) == []
        (tmp_path / "main.sl").write_text(source, encoding="utf-8")
        result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["diagnostics"] == []


@pytest.mark.e2e
@pytest.mark.parametrize("returns, arm, fallback", [("T", "value", "spare"), ("string", "`{value}`", "'other'")])
def test_match_keeps_class_parameters(
    native_check_binary: Path, tmp_path: Path, returns: str, arm: str, fallback: str
) -> None:
    from tests.analyzer.enums.test_gadts import CLASS, EXPR, errors_of

    source = EXPR + CLASS.format(returns, arm, fallback)
    (tmp_path / "main.sl").write_text(source, encoding="utf-8")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert [d["code"] for d in diagnostics] == [code for code, _ in errors_of(source)]
    if returns == "T":
        assert diagnostics[0]["message"] == "The arms of this match have different types: int64, T"
        assert "IntLit needs T to be int64" in diagnostics[0]["note"]


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("source", "message", "column"),
    [
        ("effect E:\n    fn w(x: Nope) -> None:\n        ...", "Unknown type 'Nope'", 13),
        ("effect E:\n    fn w(x: list[Nope]) -> None:\n        ...", "Unknown type 'list[Nope]'", 5),
        ("fn main() -> None:\n    print((1.5).lower())", "Unknown float32 member 'lower'", 17),
    ],
)
def test_native_unknown_type_and_member_anchors(
    native_codegen: Path, tmp_path: Path, source: str, message: str, column: int
) -> None:
    (tmp_path / "main.sl").write_text(source + "\n", encoding="utf-8")
    result = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    (diagnostic,) = json.loads(result.stdout)["diagnostics"]
    assert (diagnostic["message"], diagnostic["line"], diagnostic["column"]) == (message, 2, column)

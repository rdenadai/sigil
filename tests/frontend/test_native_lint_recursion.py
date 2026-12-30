"""Exercise SEP-124 diagnostics through the standalone compiler."""

import json
from pathlib import Path

import pytest

from tests.frontend.test_native_lint import run_lint


def lint(compiler: Path, folder: Path, source: str, status: int = 0) -> list[dict[str, object]]:
    (folder / "main.sl").write_text(source + "\nfn main() -> None:\n    print(1)\n")
    result = run_lint(compiler, folder, "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (status, ""), result.stdout
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert all(item["stage"] == "lint" for item in diagnostics), diagnostics
    return [item for item in diagnostics if item["code"] == "L0503"]


@pytest.mark.parametrize(
    "source",
    [
        "fn f(n: int32) -> int32:\n    return n == 0 ? 0 : f(n - 1)",
        "fn f(b: bool) -> bool:\n    return b or f(b)",
        "fn f() -> Iterator[int32]:\n    let _ = f()\n    yield 1",
        "fn f(f: Callable[int32, int32]) -> int32:\n    return f(1)",
        "fn f(n: int32) -> None:\n    if n > 0:\n        f(n - 1)",
        "fn f() -> None:\n    let later = lambda => f()\n    later()",
        "fn f() -> None:\n    g()\nfn g() -> None:\n    f()",
        "import std.system.process as process\nfn f() -> None:\n    process.exit(1)\n    f()",
        "fn f(n: bool) -> int32:\n    return match n:\n        true => f(false)\n        false => 0",
        "fn f(n: int32) -> int32:\n    return 0 < n < f(n) ? 1 : 0",
        "fn f(n: Option[int32]) -> int32:\n    return n ?? f(n)",
        "fn f() -> None:\n    assert true\n    f()",
    ],
)
def test_a_possible_exit_or_indirect_call_prevents_a_warning(native_codegen: Path, tmp_path: Path, source: str) -> None:
    assert not lint(native_codegen, tmp_path, source)


@pytest.mark.parametrize(
    ("expression", "line", "column"),
    [
        ("(b and f(false)) or f(true)", 2, 19),
        ("(b or f(true)) and f(false)", 2, 18),
        ("not (b ? f(true) : f(false))", 2, 21),
        ("match b:\n        true => f(false)\n        false => f(true)", 3, 17),
        ("match b:\n        _ as x => f(x)", 3, 19),
    ],
)
def test_all_paths_recur(native_codegen: Path, tmp_path: Path, expression: str, line: int, column: int) -> None:
    [item] = lint(native_codegen, tmp_path, f"fn f(b: bool) -> bool:\n    return {expression}")
    assert (item["line"], item["column"], item["endColumn"]) == (line, column, column + 1)
    assert item["severity"] == "warning"
    assert item["rule"] == "unconditional-recursion"
    assert item["message"] == "'f' has no return path without a direct recursive call"


def test_recursion_diagnostic_obeys_config_and_suppression(native_codegen: Path, tmp_path: Path) -> None:
    manifest = '[package]\nname = "example"\nversion = "0.1.0"\n[lint]\ndeny = ["unconditional-recursion"]\n'
    (tmp_path / "sigil.toml").write_text(manifest)
    source = """fn looped(n: int32) -> int32:
    decreases n
    if n == 0:
        return 1 + looped(n)
    return looped(n - 1)
"""
    [item] = lint(native_codegen, tmp_path, source, 1)
    assert (item["line"], item["column"], item["endColumn"], item["severity"]) == (4, 20, 26, "error")
    assert not lint(
        native_codegen, tmp_path, source.replace("looped(n)", "looped(n)  # sigil-lint: allow(unconditional-recursion)")
    )


def test_explicit_type_arguments_use_the_resolved_generic(native_codegen: Path, tmp_path: Path) -> None:
    source = "fn spin[T](x: T) -> T:\n    return spin[T](x)"
    [item] = lint(native_codegen, tmp_path, source)
    assert (item["line"], item["column"], item["endColumn"]) == (2, 19, 23)

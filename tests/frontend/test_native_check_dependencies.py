"""Check cross-module writes and recursive specialization dependencies."""

import json
from pathlib import Path

import pytest

from tests.frontend.native_check import run_check


def test_imported_generic_method_cannot_expand_itself(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "box.sl").write_text(
        "export class Box:\n    pub fn grow[T](self, value: T) -> int32:\n        return self.grow[list[T]]([value])\n"
    )
    (tmp_path / "main.sl").write_text("from box import Box\nfn main() -> None:\n    print(Box().grow[int32](1))\n")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    [error] = json.loads(result.stdout)["diagnostics"]
    assert (error["code"], error["file"], error["line"], error["column"]) == ("E0379", "box.sl", 3, 21)


@pytest.mark.parametrize("write", [True, False])
def test_later_assignment_invalidates_imported_defaults(native_check_binary: Path, tmp_path: Path, write: bool) -> None:
    (tmp_path / "state.sl").write_text(
        "export fn left(value: int32 = 1) -> int32:\n    return value\n"
        "export fn right(value: int32 = 2) -> int32:\n    return value\n"
        "export let f: Callable[int32, int32] = left\n"
    )
    (tmp_path / "reader.sl").write_text("import state\nexport fn read() -> int32:\n    return state.f()\n")
    assignment = "    state.f := state.right\n" if write else ""
    (tmp_path / "main.sl").write_text(
        f"import state\nimport reader\nfn main() -> None:\n{assignment}    print(reader.read())\n"
    )
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    errors = json.loads(result.stdout)["diagnostics"]
    if write:
        [error] = errors
        assert (error["code"], error["file"], error["line"], error["column"]) == ("E0381", "reader.sl", 3, 18)
    else:
        assert errors == []


@pytest.mark.parametrize("nested", ["Box[T]", "T", "Box[int32]"])
def test_type_growth_across_a_static_method(native_check_binary: Path, tmp_path: Path, nested: str) -> None:
    (tmp_path / "main.sl").write_text(
        "class Box[T]:\n"
        "    pub static fn go(n: int32) -> int32:\n"
        "        if n == 0:\n"
        "            return 0\n"
        "        return helper[T](n)\n\n"
        "fn helper[T](n: int32) -> int32:\n"
        f"    return Box[{nested}].go(n - 1)\n\n"
        "fn main() -> None:\n"
        "    print(Box[int32].go(3))\n"
    )
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    errors = json.loads(result.stdout)["diagnostics"]
    if nested == "Box[T]":
        [error] = errors
        assert (error["code"], error["line"], error["column"]) == ("E0379", 8, 24)
    else:
        assert errors == []


@pytest.mark.parametrize(
    ("source", "subject", "line", "column"),
    [
        ("fn main():\n    import missing\n", "imports", 2, 5),
        ("fn main():\n    from missing import value\n", "imports", 2, 5),
        ("export fn f():\n    if true:\n        import missing\n", "imports", 3, 9),
        ("fn main():\n    export fn f():\n        print(1)\n", "exports", 2, 5),
        ("fn main():\n    import missing\n    export value\n", "exports", 3, 5),
        ("fn main():\n    module inner\n    import missing\n", "module declarations", 2, 5),
    ],
)
def test_nested_declarations_fail_in_the_module_graph(
    native_check_binary: Path, tmp_path: Path, source: str, subject: str, line: int, column: int
) -> None:
    (tmp_path / "main.sl").write_text(source)
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    [error] = json.loads(result.stdout)["diagnostics"]
    assert (error["stage"], error["code"], error["line"], error["column"]) == ("analyzer", "E0387", line, column)
    assert error["message"] == f"{subject} are only allowed at module scope"


@pytest.mark.parametrize(
    ("source", "message", "line"),
    [
        ("module other\nmodule extra\n", "a module can contain only one module declaration", 2),
        (
            "if true:\n    import missing\n",
            "Top-level ConditionalStatement is not supported during module initialization",
            1,
        ),
    ],
)
def test_module_errors_keep_their_precedence(
    native_check_binary: Path, tmp_path: Path, source: str, message: str, line: int
) -> None:
    (tmp_path / "main.sl").write_text(source)
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    [error] = json.loads(result.stdout)["diagnostics"]
    assert (error["code"], error["message"], error["line"], error["column"]) == ("E0387", message, line, 1)


@pytest.mark.parametrize(
    "source",
    [
        "@derive(Comparable)\nexport record Point:\n    x: int32\n",
        "import std.chrono.time as time\nfn main():\n    let wait = time.milliseconds(1)\n",
    ],
)
def test_attributes_keep_exports_at_module_scope(native_check_binary: Path, tmp_path: Path, source: str) -> None:
    (tmp_path / "main.sl").write_text(source)
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert json.loads(result.stdout)["diagnostics"] == []


def test_standalone_comptime_expression_is_not_a_module_initializer(native_check_binary: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text("comptime 1\n")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    [error] = json.loads(result.stdout)["diagnostics"]
    assert (error["code"], error["line"], error["column"]) == ("E0387", 1, 1)
    assert error["message"] == "Top-level ComptimeExpression is not supported during module initialization"
    assert error["help"] == "Put it in a function; the program starts at `fn main()`"

    source.write_text("let answer = comptime 42\n")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert json.loads(result.stdout)["diagnostics"] == []

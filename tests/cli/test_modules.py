from __future__ import annotations

import errno
import json
import subprocess
import sys
from pathlib import Path

import pytest

import src.main as main_module
from src import module_graph


def test_match_branch_does_not_publish_unexecuted_assignment(tmp_path, monkeypatch, capsys):
    source = tmp_path / "main.sl"
    source.write_text("""let size = 3
let unused = match (1, 2):
    (0, ...rest) => size++
    _ => 0
let (n,) = (size,)
fn check(values: array[int32, n]) -> int32:
    return 0
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    diagnostics = json.loads(capsys.readouterr().out)["diagnostics"]
    assert any("compile-time integer" in item["message"] for item in diagnostics)


def test_match_failed_guard_does_not_publish_stale_signature(tmp_path, monkeypatch, capsys):
    source = tmp_path / "main.sl"
    source.write_text("""let size = 3
let unused = match 1:
    1 if size++ < 0 => size--
    _ => 0
let (n,) = (size,)
fn check(values: array[int32, n]) -> int32:
    return 0
fn main() -> int32:
    return check(![1, 1, 1])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert json.loads(capsys.readouterr().out)["diagnostics"]


def check_program(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], source: Path, build_dir: Path
) -> dict[str, object]:
    monkeypatch.setattr(
        sys,
        "argv",
        ["sigilc", str(source), "--check", "--format=json", "--build-dir", str(build_dir)],
    )
    assert main_module.main() == 0
    return json.loads(capsys.readouterr().out)


def test_check_imports_std_math_without_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # docs/examples/02-intermediate/12b-standard-math.sl: named exports can be aliased.
    source = tmp_path / "main.sl"
    source.write_text("from std.numbers.math import clamp as limit\nfn main() -> None:\n    print(limit(x=7, low=0, high=5))\n")
    assert check_program(monkeypatch, capsys, source, tmp_path / "build")["diagnostics"] == []
    assert list(tmp_path.iterdir()) == [source]


def test_check_std_math_native_exports_without_llvm(tmp_path: Path) -> None:
    (tmp_path / "bridge.sl").write_text("from std.numbers.math import sqrt as root\nexport root\n")
    source = tmp_path / "main.sl"
    source.write_text("from bridge import root\nfn main() -> None:\n    print(root(x=16))\n")
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from src.main import main; status = main(); "
            "assert 'llvmlite' not in sys.modules; raise SystemExit(status)",
            str(source),
            "--check",
            "--format=json",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout)["diagnostics"] == []
    assert sorted(path.name for path in tmp_path.iterdir()) == ["bridge.sl", "main.sl"]


@pytest.mark.parametrize(
    ("source_text", "message"),
    [
        ("fn main() -> None:\n    print(sqrt(16))\n", "sqrt"),
        ("import std.numbers.math as math\nfn main() -> None:\n    print(math.sqrt('text'))\n", "float64"),
    ],
)
def test_check_std_math_native_functions_use_normal_resolution_and_types(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], source_text: str, message: str
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(source_text)
    errors = check_program(monkeypatch, capsys, source, tmp_path / "build")["diagnostics"]
    assert len(errors) == 1
    assert message in errors[0]["message"]


def test_check_std_math_native_function_is_visible_inside_its_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    shipped = tmp_path / "shipped"
    (shipped / "numbers").mkdir(parents=True)
    (shipped / "numbers/math.sl").write_text("module std.numbers.math\nexport fn root(x: float64) -> float64:\n    return sqrt(x)\n")
    monkeypatch.setattr(module_graph, "STD_MODULE_ROOT", shipped)
    source = tmp_path / "main.sl"
    source.write_text("from std.numbers.math import root\nfn main() -> None:\n    print(root(16))\n")
    assert check_program(monkeypatch, capsys, source, tmp_path / "build")["diagnostics"] == []


def test_check_std_math_rejects_redeclaration_of_native_function(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    shipped = tmp_path / "shipped"
    (shipped / "numbers").mkdir(parents=True)
    (shipped / "numbers/math.sl").write_text("module std.numbers.math\nfn sqrt(x: float64) -> float64:\n    return x\n")
    monkeypatch.setattr(module_graph, "STD_MODULE_ROOT", shipped)
    source = tmp_path / "main.sl"
    source.write_text("import std.numbers.math\n")
    errors = check_program(monkeypatch, capsys, source, tmp_path / "build")["diagnostics"]
    assert len(errors) == 1
    assert errors[0]["file"] == "<std>/numbers/math.sl"
    assert "sqrt" in errors[0]["message"] and "already declared" in errors[0]["message"]


def test_check_reports_std_semantic_error_without_installation_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # docs/examples/02-intermediate/12b-standard-math.sl: errors name the bundled source.
    shipped = tmp_path / "shipped"
    (shipped / "numbers").mkdir(parents=True)
    (shipped / "numbers/math.sl").write_text("module std.numbers.math\nexport const invalid: int32 = 'text'\n")
    monkeypatch.setattr(module_graph, "STD_MODULE_ROOT", shipped)
    source = tmp_path / "main.sl"
    source.write_text("import std.numbers.math\n")

    errors = check_program(monkeypatch, capsys, source, tmp_path / "build")["diagnostics"]
    assert len(errors) == 1
    assert errors[0]["file"] == "<std>/numbers/math.sl"
    assert str(shipped) not in str(errors)


def test_check_reports_unknown_standard_module_when_local_hint_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # docs/examples/02-intermediate/12b-standard-math.sl: only bundled modules are searched.
    source = tmp_path / "main.sl"
    source.write_text("import std.unknown\n")
    local = tmp_path.resolve() / "std/unknown.sl"
    is_file = Path.is_file

    def check_file(path: Path, *, follow_symlinks: bool = True) -> bool:
        if path == local:
            raise PermissionError("local path is inaccessible")
        return is_file(path, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "is_file", check_file)
    build_dir = tmp_path / "build"
    diagnostics = check_program(monkeypatch, capsys, source, build_dir)["diagnostics"]

    assert len(diagnostics) == 1
    assert diagnostics[0]["file"] == source.name
    assert diagnostics[0]["line"] == 1
    assert (
        "unknown standard module 'std.unknown'; available: std."
        in diagnostics[0]["message"]
    )
    assert not build_dir.exists()


@pytest.mark.parametrize("probe", ["is_symlink", "stat"])
def test_check_reports_std_path_errors_without_installation_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], probe: str
) -> None:
    # docs/examples/02-intermediate/12b-standard-math.sl: report bundled path failures at the import.
    shipped = tmp_path / "shipped"
    (shipped / "numbers").mkdir(parents=True)
    module = shipped / "numbers/math.sl"
    module.write_text("module std.numbers.math\n")
    monkeypatch.setattr(module_graph, "STD_MODULE_ROOT", shipped)
    original = getattr(Path, probe)

    def inspect_path(path: Path, **options):
        if path == module:
            raise PermissionError(errno.EACCES, "Permission denied", str(module))
        return original(path, **options)

    monkeypatch.setattr(Path, probe, inspect_path)
    source = tmp_path / "main.sl"
    source.write_text("import std.numbers.math\n")

    diagnostics = check_program(monkeypatch, capsys, source, tmp_path / "build")["diagnostics"]
    assert len(diagnostics) == 1
    assert diagnostics[0]["file"] == source.name
    assert diagnostics[0]["line"] == 1
    assert "std.numbers.math" in diagnostics[0]["message"]
    assert "Permission denied" in diagnostics[0]["message"]
    assert str(shipped) not in str(diagnostics)


def test_check_lists_only_available_standard_modules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # docs/examples/02-intermediate/12b-standard-math.sl: the availability hint is optional.
    shipped = tmp_path / "shipped"
    (shipped / "numbers").mkdir(parents=True)
    (shipped / "numbers/math.sl").write_text("module std.numbers.math\n")
    blocked = shipped / "numbers/blocked.sl"
    blocked.write_text("module std.numbers.blocked\n")
    monkeypatch.setattr(module_graph, "STD_MODULE_ROOT", shipped)
    is_file = Path.is_file

    def check_file(path: Path, *, follow_symlinks: bool = True) -> bool:
        if path == blocked:
            raise PermissionError(errno.EACCES, "Permission denied", str(blocked))
        return is_file(path, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "is_file", check_file)
    source = tmp_path / "main.sl"
    source.write_text("import std.unknown\n")

    diagnostics = check_program(monkeypatch, capsys, source, tmp_path / "build")["diagnostics"]
    assert len(diagnostics) == 1
    assert diagnostics[0]["file"] == source.name
    assert diagnostics[0]["message"] == "unknown standard module 'std.unknown'; available: std.numbers.math"


def test_check_rejects_forward_callable_with_imported_blocking_protocol(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # docs/examples/04-expert/20-effects.sl: imported requirements retain Blocking.
    (tmp_path / "library.sl").write_text(
        "export protocol Reader:\n    fn read(self) -> string & {Blocking}:\n        ...\n"
    )
    source = tmp_path / "main.sl"
    source.write_text(
        "from library import Reader\n"
        "fn check() -> None:\n    let callback: Callable[Reader, string] = caller\n"
        "fn caller(reader: Reader) -> string:\n    return reader.read()\n"
    )
    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")
    assert any("Blocking" in item["message"] for item in payload["diagnostics"]), payload


def test_check_resolves_local_exported_function(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "math.sl").write_text(
        "module math\nexport fn double(value: int32) -> int32:\n    return value * 2\n",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        "import math\nfn main() -> None:\n    print(math.double(3))\n",
        encoding="utf-8",
    )
    build_dir = tmp_path / "build"

    payload = check_program(monkeypatch, capsys, source, build_dir)

    assert payload["diagnostics"] == []
    assert not build_dir.exists()


def test_check_rejects_nested_imported_generic_print_specialization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "library.sl").write_text("""fn show[T](value: T) -> None:
    print(...(), ...(value,))

export fn relay[T](value: T) -> None:
    show[T](value)
""")
    source = tmp_path / "main.sl"
    source.write_text("""import library
fn main() -> None:
    let value = iter([5])
    library.relay[Iterator[int32]](value)
""")
    build_dir = tmp_path / "build"

    payload = check_program(monkeypatch, capsys, source, build_dir)
    [diagnostic] = payload["diagnostics"]
    assert diagnostic["stage"] == "analyzer"
    assert diagnostic["message"] == "print does not support argument type 'Iterator[int32]'"
    assert (diagnostic["file"], diagnostic["line"]) == ("main.sl", 4)
    assert not build_dir.exists()


@pytest.mark.parametrize("recursive", [False, True])
def test_check_module_specializations_without_llvm(tmp_path: Path, recursive: bool) -> None:
    body = "return self.grow[list[T]]([value])" if recursive else "return identity[int32](1)"
    (tmp_path / "box.sl").write_text(
        "fn identity[T](value: T) -> T:\n    return value\n"
        "export class Box:\n"
        "    pub fn grow[T](self, value: T) -> int32:\n"
        f"        {body}\n",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text("from box import Box\nfn main() -> None:\n    print(Box().grow[int32](1))\n", encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """import sys

class BlockLLVM:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] == 'llvmlite':
            raise AssertionError(f'--check imported {fullname}')

sys.meta_path.insert(0, BlockLLVM())
import src.specialization.types
from src.main import main
raise SystemExit(main())
""",
            str(source),
            "--check",
            "--format=json",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    diagnostics = json.loads(result.stdout)["diagnostics"]
    if recursive:
        assert any("recursively expands" in diagnostic["message"] for diagnostic in diagnostics), diagnostics
    else:
        assert diagnostics == []
    assert not (tmp_path / "build").exists()


@pytest.mark.parametrize("paths", [["pkg", "pkg.child"], ["pkg.child", "pkg"]])
def test_importing_package_and_child_is_order_independent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], paths: list[str]
) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg.sl").write_text("export let parent_value = 1\n")
    (tmp_path / "pkg" / "child.sl").write_text("export let child_value = 2\n")
    source = tmp_path / "main.sl"
    imports = "".join(f"import {path}\n" for path in paths)
    source.write_text(f"{imports}fn main() -> int32:\n    return pkg.parent_value + pkg.child.child_value\n")

    assert check_program(monkeypatch, capsys, source, tmp_path / "build")["diagnostics"] == []


@pytest.mark.parametrize(
    ("imports", "expression", "message"),
    [
        ("import facade\nimport pkg", "pkg.child.child_value", "Unknown member 'child' on module 'pkg'"),
        ("import pkg\nimport pkg.child\nfrom pkg import child", "0", "Unknown symbol 'child' in module 'pkg'"),
        (
            "import pkg\nimport pkg.child\nimport pkg as original",
            "original.child.child_value",
            "Unknown member 'child'",
        ),
        ("import pkg.child", "pkg.parent_value", "Unknown member 'parent_value' on module 'pkg'"),
    ],
)
def test_importing_child_exposes_it_only_in_its_own_namespace(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    imports: str,
    expression: str,
    message: str,
) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg.sl").write_text("export let parent_value = 1\n")
    (tmp_path / "pkg" / "child.sl").write_text("export let child_value = 2\n")
    (tmp_path / "facade.sl").write_text("import pkg\nimport pkg.child\n")
    source = tmp_path / "main.sl"
    source.write_text(f"{imports}\nfn main() -> int32:\n    return {expression}\n")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any(message in item["message"] for item in payload["diagnostics"]), payload


def test_package_can_explicitly_export_child_namespace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg.sl").write_text("import pkg.child as child\nexport child\n")
    (tmp_path / "pkg" / "child.sl").write_text("export let child_value = 2\n")
    source = tmp_path / "main.sl"
    source.write_text("from pkg import child\nfn main() -> int32:\n    return child.child_value\n")

    assert check_program(monkeypatch, capsys, source, tmp_path / "build")["diagnostics"] == []


def test_dotted_import_does_not_mutate_an_imported_intermediate_namespace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "pkg" / "child").mkdir(parents=True)
    (tmp_path / "pkg" / "child.sl").write_text("export let child_value = 1\n")
    (tmp_path / "pkg" / "child" / "leaf.sl").write_text("export let leaf_value = 2\n")
    (tmp_path / "facade.sl").write_text("import pkg.child\nimport pkg.child.leaf\n")
    source = tmp_path / "main.sl"
    source.write_text("import facade\nimport pkg.child\nfn main() -> int32:\n    return pkg.child.leaf.leaf_value\n")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any("Unknown member 'leaf'" in item["message"] for item in payload["diagnostics"]), payload


def test_check_locates_recursive_method_specialization_in_imported_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "box.sl").write_text(
        "export class Box:\n    pub fn grow[T](self, value: T) -> int32:\n        return self.grow[list[T]]([value])\n",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text("from box import Box\nfn main() -> None:\n    print(Box().grow[int32](1))\n", encoding="utf-8")
    build_dir = tmp_path / "build"

    payload = check_program(monkeypatch, capsys, source, build_dir)

    diagnostic = next(item for item in payload["diagnostics"] if "recursively expands" in item["message"])
    assert (diagnostic["file"], diagnostic["line"], diagnostic["column"]) == ("box.sl", 3, 21)
    assert not build_dir.exists()


def test_check_reports_a_static_call_that_grows_its_class_type(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # docs/examples/03-advanced/20-generics.sl: each static call requests one specialization of its class.
    source = tmp_path / "main.sl"
    source.write_text(
        "class Box[T]:\n    pub static fn go(n: int32) -> int32:\n        if n == 0:\n            return 0\n"
        "        return helper[T](n)\n\n"
        "fn helper[T](n: int32) -> int32:\n    return Box[Box[T]].go(n - 1)\n\n"
        "fn main() -> None:\n    print(Box[int32].go(3))\n",
        encoding="utf-8",
    )

    [diagnostic] = check_program(monkeypatch, capsys, source, tmp_path / "build")["diagnostics"]

    assert (diagnostic["code"], diagnostic["line"], diagnostic["column"]) == ("E0379", 8, 24)


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("state.VALUE := 7", "Cannot assign to constant module member 'VALUE'"),
        ("state.VALUE++", "Postfix increment requires mutable target"),
    ],
)
def test_check_rejects_mutating_imported_constant(
    statement: str,
    message: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "state.sl").write_text("export const VALUE: int32 = 1\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text(f"import state\nfn main() -> None:\n    {statement}\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any(message in item["message"] for item in payload["diagnostics"]), payload


@pytest.mark.parametrize("call", ["state.f()", "f()"])
@pytest.mark.parametrize("write_first", [False, True])
def test_check_rejects_stale_callable_default_after_qualified_assignment(
    call: str, write_first: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # docs/examples/04-expert/20-effects.sl: qualified writes invalidate callable defaults.
    (tmp_path / "state.sl").write_text(
        """export fn left(value: int32 = 1) -> int32:
    return value
export fn right(value: int32 = 2) -> int32:
    return value
export let f: Callable[int32, int32] = left
""",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    statements = ["state.f := state.right", f"print({call})"]
    if not write_first:
        statements.reverse()
    body = "".join(f"    {statement}\n" for statement in statements)
    source.write_text(f"import state\nfrom state import f\nfn main() -> None:\n{body}", encoding="utf-8")
    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")
    assert any("mutable callable" in item["message"].lower() for item in payload["diagnostics"]), payload


def test_check_rejects_stale_callable_default_after_defining_module_reassignment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # docs/examples/04-expert/20-effects.sl: a write in the defining module invalidates defaults.
    (tmp_path / "state.sl").write_text(
        """export fn left(value: int32 = 1) -> int32:
    return value
export fn right(value: int32 = 2) -> int32:
    return value
export let f: Callable[int32, int32] = left
export fn switch() -> None:
    f := right
    return None
""",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text("import state\nfn main() -> None:\n    state.switch()\n    print(state.f())\n", encoding="utf-8")
    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")
    assert any("mutable callable" in item["message"].lower() for item in payload["diagnostics"]), payload


def test_check_rejects_stale_callable_default_written_by_a_later_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # docs/examples/04-expert/20-effects.sl: a write in another module invalidates defaults.
    (tmp_path / "state.sl").write_text(
        """export fn left(value: int32 = 1) -> int32:
    return value
export fn right(value: int32 = 2) -> int32:
    return value
export let f: Callable[int32, int32] = left
""",
        encoding="utf-8",
    )
    (tmp_path / "reader.sl").write_text(
        "import state\nexport fn read() -> int32:\n    return state.f()\n", encoding="utf-8"
    )
    source = tmp_path / "main.sl"
    source.write_text(
        "import state\nimport reader\nfn main() -> None:\n    state.f := state.right\n    print(reader.read())\n",
        encoding="utf-8",
    )
    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")
    assert any("mutable callable" in item["message"].lower() for item in payload["diagnostics"]), payload


def test_check_allows_explicit_argument_after_defining_module_reassignment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # docs/examples/04-expert/20-effects.sl: explicit arguments do not depend on defaults.
    (tmp_path / "state.sl").write_text(
        """export fn left(value: int32 = 1) -> int32:
    return value
export fn right(value: int32 = 2) -> int32:
    return value
export let f: Callable[int32, int32] = left
export fn switch() -> None:
    f := right
    return None
""",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text("import state\nfn main() -> None:\n    state.switch()\n    print(state.f(3))\n", encoding="utf-8")
    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")
    assert payload["diagnostics"] == [], payload


def test_check_allows_explicit_argument_after_qualified_callable_assignment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # docs/examples/04-expert/20-effects.sl: explicit arguments do not depend on defaults.
    (tmp_path / "state.sl").write_text(
        """export fn left(value: int32 = 1) -> int32:
    return value
export fn right(value: int32 = 2) -> int32:
    return value
export let f: Callable[int32, int32] = left
""",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        "import state\nfn main() -> None:\n    state.f := state.right\n    print(state.f(3))\n", encoding="utf-8"
    )
    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")
    assert payload["diagnostics"] == []


def test_check_distinguishes_callable_members_of_different_modules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # docs/examples/04-expert/20-effects.sl: callable writes are tracked by binding.
    source_text = """export fn left(value: int32 = 1) -> int32:
    return value
export fn right(value: int32 = 2) -> int32:
    return value
export let f: Callable[int32, int32] = left
"""
    (tmp_path / "state.sl").write_text(source_text, encoding="utf-8")
    (tmp_path / "other.sl").write_text(source_text, encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text(
        "import state\nimport other\nfn main() -> None:\n    other.f := other.right\n    print(state.f())\n",
        encoding="utf-8",
    )
    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")
    assert payload["diagnostics"] == []


def test_check_rejects_stale_constant_alias_of_qualified_callable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # docs/examples/04-expert/20-effects.sl: aliases cannot inherit mutable target defaults.
    (tmp_path / "state.sl").write_text(
        """export fn left(value: int32 = 1) -> int32:
    return value
export fn right(value: int32 = 2) -> int32:
    return value
export let f: Callable[int32, int32] = left
""",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        "import state\nfn main() -> None:\n    state.f := state.right\n"
        "    const snapshot = state.f\n    print(snapshot())\n",
        encoding="utf-8",
    )
    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")
    assert any("expects 1 arguments, got 0" in item["message"] for item in payload["diagnostics"]), payload


def test_check_rejects_unsupported_top_level_control_flow_in_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "state.sl").write_text("let value: int32 = 0\nif true:\n    value := 7\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text("import state\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any(
        "Top-level ConditionalStatement is not supported during module initialization" in item["message"]
        for item in payload["diagnostics"]
    )


def test_check_reports_missing_module_at_import_site(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "main.sl"
    source.write_text("import missing\nfn main() -> None:\n    pass\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    diagnostic = payload["diagnostics"][0]
    assert diagnostic["file"] == "main.sl"
    assert diagnostic["line"] == 1
    assert "module 'missing' not found" in diagnostic["message"]


def test_check_rejects_importing_private_module_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "math.sl").write_text("fn hidden() -> int32:\n    return 1\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text("from math import hidden\nfn main() -> None:\n    pass\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any("Unknown symbol 'hidden'" in diagnostic["message"] for diagnostic in payload["diagnostics"])


def test_check_rejects_calling_private_method_on_imported_class(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "library.sl").write_text(
        "export class Box:\n    fn secret() -> int32:\n        return 42\n",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        "from library import Box\nfn main() -> None:\n    let box = Box()\n    print(box.secret())\n",
        encoding="utf-8",
    )

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any("private method 'secret'" in diagnostic["message"] for diagnostic in payload["diagnostics"])


def test_check_rejects_super_call_to_imported_private_method(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "base.sl").write_text(
        "export class Base:\n    fn secret() -> int32:\n        return 42\n",
        encoding="utf-8",
    )
    (tmp_path / "child.sl").write_text(
        "from base import Base\n"
        "export class Child(Base):\n"
        "    pub fn reveal() -> int32:\n        return super.secret()\n",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text("from child import Child\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any("private method 'secret'" in diagnostic["message"] for diagnostic in payload["diagnostics"])


def test_check_rejects_concrete_class_missing_transitive_imported_abstract_method(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "base.sl").write_text(
        "export abstract class Base:\n    pub fn run() -> int32:\n        pass\n",
        encoding="utf-8",
    )
    (tmp_path / "middle.sl").write_text(
        "from base import Base\nexport abstract class Middle(Base):\n    marker: int32 = 0\n",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        "from middle import Middle\nclass Leaf(Middle):\n    value: int32 = 1\n",
        encoding="utf-8",
    )

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any(
        "does not implement abstract method 'run'" in diagnostic["message"] for diagnostic in payload["diagnostics"]
    )


def test_check_rejects_reading_private_attribute_on_imported_class(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "library.sl").write_text(
        "export class Box:\n    value: int32 = 42\n",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        "from library import Box\nfn main() -> None:\n    let box = Box()\n    print(box.value)\n",
        encoding="utf-8",
    )

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any("private attribute 'value'" in diagnostic["message"] for diagnostic in payload["diagnostics"])


@pytest.mark.parametrize("constructor", ["fn new", "pub fn new"])
def test_a_constructor_is_public_and_a_class_without_export_keeps_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys, constructor: str
) -> None:
    box = f"class Box:\n    pub size: int32\n\n    {constructor}(size: int32):\n        self.size = size\n\n"
    (tmp_path / "opened.sl").write_text(f"export {box}")
    (tmp_path / "kept.sl").write_text(f"{box}export fn make(size: int32) -> Box:\n    return Box(size)\n")
    source = tmp_path / "main.sl"
    program = "import opened\nimport kept\n\nfn main() -> None:\n    print(opened.Box(3).size + kept.make(4).size)\n"
    source.write_text(program)
    assert check_program(monkeypatch, capsys, source, tmp_path / "build")["diagnostics"] == []

    source.write_text(f"{program}    print(kept.Box(3).size)\n")
    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")
    assert [item["code"] for item in payload["diagnostics"]] == ["E0362"]


def test_check_rejects_conflicting_import_aliases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "first.sl").write_text("export const value: int32 = 1\n", encoding="utf-8")
    (tmp_path / "second.sl").write_text("export const value: int32 = 2\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text(
        "from first import value as shared\nfrom second import value as shared\n",
        encoding="utf-8",
    )

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any("conflicts with an existing name" in diagnostic["message"] for diagnostic in payload["diagnostics"])


def test_check_rejects_repeating_the_same_import_alias(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "values.sl").write_text("export const value: int32 = 1\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text(
        "from values import value as shared\nfrom values import value as shared\n"
        "fn main() -> None:\n    print(shared)\n",
        encoding="utf-8",
    )

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any("conflicts with an existing name" in diagnostic["message"] for diagnostic in payload["diagnostics"])


def test_check_rejects_dotted_import_root_colliding_with_from_alias(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    package = tmp_path / "app"
    package.mkdir()
    (package / "math.sl").write_text("export const value: int32 = 42\n", encoding="utf-8")
    (tmp_path / "other.sl").write_text("export fn run() -> int32:\n    return 1\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text(
        "from other import run as app\nimport app.math\n",
        encoding="utf-8",
    )

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any(
        "Import 'app' conflicts with an existing name" in diagnostic["message"] for diagnostic in payload["diagnostics"]
    )


def test_check_rejects_repeating_module_alias(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    (tmp_path / "math.sl").write_text("export const value: int32 = 42\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text("import math as m\nimport math as m\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any(
        "Import 'm' conflicts with an existing name" in diagnostic["message"] for diagnostic in payload["diagnostics"]
    )


def test_check_rejects_imported_record_with_unhashable_map_key_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "records.sl").write_text(
        "export record Key:\n    values: list[int32] = []\n",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        "from records import Key\nlet values: map[Key, int32] = {}\n",
        encoding="utf-8",
    )

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any("not hashable" in diagnostic["message"] for diagnostic in payload["diagnostics"])


def test_check_attributes_imported_syntax_errors_to_the_module_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "math.sl").write_text("export fn broken( -> int32:\n    return 1\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text("import math\nfn main() -> None:\n    pass\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert payload["diagnostics"]
    assert payload["diagnostics"][0]["file"] == "math.sl"
    assert payload["diagnostics"][0]["stage"] == "parser"


def test_compile_reports_imported_syntax_errors_without_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "math.sl").write_text("export fn broken( -> int32:\n    return 1\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text("import math\nfn main() -> None:\n    return None\n", encoding="utf-8")
    build_dir = tmp_path / "build"
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--build-dir", str(build_dir)])

    assert main_module.main() == 1

    captured = capsys.readouterr()
    assert "ParserError" in captured.err
    assert "Traceback" not in captured.err


def test_check_reports_imported_file_encoding_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "math.sl").write_bytes(b"\xff\xfe")
    source = tmp_path / "main.sl"
    source.write_text("import math\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert payload["diagnostics"][0]["file"] == "math.sl"
    assert "cannot read module" in payload["diagnostics"][0]["message"]


def test_check_attributes_imported_semantic_errors_to_the_module_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "math.sl").write_text(
        "export fn broken() -> int32:\n    return 'not an integer'\n",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text("import math\nfn main() -> None:\n    pass\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    diagnostic = payload["diagnostics"][0]
    assert diagnostic["file"] == "math.sl"
    assert diagnostic["line"] == 2


def test_check_reports_transitive_missing_modules_at_dependency_import_sites(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    package = tmp_path / "app"
    package.mkdir()
    (package / "math.sl").write_text("import absent\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text("import app.math\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    diagnostic = payload["diagnostics"][0]
    assert diagnostic["file"] == "app/math.sl"
    assert diagnostic["line"] == 1


def test_module_link_error_is_reported_without_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "main.sl"
    source.write_text("fn main() -> None:\n    return None\n", encoding="utf-8")

    def fail_linking(*_: object, **__: object) -> str:
        raise RuntimeError("invalid linked module")

    monkeypatch.setattr(main_module, "compile_module_graph", fail_linking)
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--build-dir", str(tmp_path / "build")])

    assert main_module.main() == 1

    captured = capsys.readouterr()
    assert "LLVM code generation failed" in captured.err
    assert "invalid linked module" in captured.err
    assert "Traceback" not in captured.err

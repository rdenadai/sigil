from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

import pytest

from src import module_graph
from src.analyzer.schema import SemanticError, SemanticExceptionGroup
from src.lexer import Lexer
from src.module_compiler import analyze_module_graph
from src.module_graph import MAX_MODULE_COUNT, load_module_graph
from src.parser import Parser


def parse(path: Path, source: str) -> dict[str, object]:
    return Parser(Lexer(str(path), source.splitlines()).tokenize()).parse()


# Standard-module lookup for docs/examples/02-intermediate/12b-standard-math.sl.
def test_standard_and_local_math_have_separate_roots(tmp_path: Path) -> None:
    local = tmp_path / "math.sl"
    local.write_text("export const value: int32 = 1\n")
    (tmp_path / "std/numbers").mkdir(parents=True)
    (tmp_path / "std/numbers/math.sl").write_text("this isn't a module\n")
    entry = tmp_path / "std.sl"
    source = "import math\nimport std.numbers.math as standard\n"
    entry.write_text(source)

    graph = load_module_graph(entry, parse(entry, source))

    assert graph.initialization_order == ("math", "std.numbers.math", graph.root_name)
    assert graph.modules["math"].path == local
    assert graph.modules["std.numbers.math"].filename == "<std>/numbers/math.sl"


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("import std\n", "'std' is not a module"),
        ("from std import math\n", "'std' is not a module"),
        ("import std.language.core\n", "every module sees the protocols of 'std.language.core'"),
        ("import std.tools\n", "local 'std/tools.sl' is not searched"),
        (
            "import std.numbers.maths\n",
            "available: std.",
        ),
    ],
)
def test_std_imports_never_fall_back_to_local_files(tmp_path: Path, source: str, message: str) -> None:
    local_std = tmp_path / "std"
    local_std.mkdir()
    (local_std / "tools.sl").write_text("export const value: int32 = 1\n")
    entry = tmp_path / "main.sl"
    entry.write_text(source)

    with pytest.raises(SemanticError, match=message):
        load_module_graph(entry, parse(entry, source))


@pytest.mark.parametrize(
    ("module_source", "message"),
    [
        ("module std.numbers.math\nimport helper\n", "cannot import local"),
        ("module std.numbers.math\nfn main() -> None:\n    return\n", "only the entry module can declare main"),
        ("module std.numbers.math\nimport std.numbers.math\n", "cyclic module imports"),
        ("export const value: int32 = 1\n", "standard module must declare"),
    ],
)
def test_shipped_module_is_validated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, module_source: str, message: str
) -> None:
    shipped = tmp_path / "shipped"
    (shipped / "numbers").mkdir(parents=True)
    (shipped / "numbers/math.sl").write_text(module_source)
    monkeypatch.setattr(module_graph, "STD_MODULE_ROOT", shipped)
    entry = tmp_path / "main.sl"
    source = "import std.numbers.math\n"
    entry.write_text(source)
    (tmp_path / "helper.sl").write_text("export const value: int32 = 1\n")

    with pytest.raises(SemanticError, match=message) as exc:
        load_module_graph(entry, parse(entry, source))
    assert exc.value.filename == "<std>/numbers/math.sl"


def test_std_module_can_import_another_std_module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shipped = tmp_path / "shipped"
    (shipped / "numbers").mkdir(parents=True)
    (shipped / "numbers/math.sl").write_text("module std.numbers.math\nimport std.numbers.helper\n")
    (shipped / "numbers/helper.sl").write_text("module std.numbers.helper\n")
    monkeypatch.setattr(module_graph, "STD_MODULE_ROOT", shipped)
    entry = tmp_path / "main.sl"
    source = "import std.numbers.math\n"
    entry.write_text(source)

    graph = load_module_graph(entry, parse(entry, source))

    assert graph.initialization_order == ("std.numbers.helper", "std.numbers.math", graph.root_name)
    assert graph.modules["std.numbers.helper"].filename == "<std>/numbers/helper.sl"


def test_std_modules_share_graph_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shipped = tmp_path / "shipped"
    (shipped / "numbers").mkdir(parents=True)
    (shipped / "numbers/math.sl").write_text("module std.numbers.math\n")
    monkeypatch.setattr(module_graph, "STD_MODULE_ROOT", shipped)
    helper = tmp_path / "helper.sl"
    helper.write_text("module helper\n")
    entry = tmp_path / "main.sl"
    source = "import helper\nimport std.numbers.math\n"
    entry.write_text(source)
    ast = parse(entry, source)

    with pytest.raises(SemanticError, match="module count exceeds the graph limit"):
        load_module_graph(entry, ast, max_modules=2)
    with pytest.raises(SemanticError, match="total module source exceeds the graph size limit") as exc:
        load_module_graph(entry, ast, max_graph_bytes=entry.stat().st_size + helper.stat().st_size)
    assert exc.value.filename == "<std>/numbers/math.sl"


def test_std_module_has_a_per_file_size_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shipped = tmp_path / "shipped"
    (shipped / "numbers").mkdir(parents=True)
    (shipped / "numbers/math.sl").write_text("module std.numbers.math\nexport const value: int32 = 1\n")
    monkeypatch.setattr(module_graph, "STD_MODULE_ROOT", shipped)
    entry = tmp_path / "main.sl"
    source = "import std.numbers.math\n"
    entry.write_text(source)

    with pytest.raises(SemanticError, match="module 'std.numbers.math' exceeds the source size limit"):
        load_module_graph(entry, parse(entry, source), max_bytes=entry.stat().st_size)


@pytest.mark.parametrize("directory", [False, True], ids=["file", "directory"])
def test_std_rejects_symlinked_module_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, directory: bool) -> None:
    shipped = tmp_path / "shipped"
    shipped.mkdir()
    if directory:
        target = tmp_path / "outside"
        target.mkdir()
        (target / "math.sl").write_text("module std.numbers.math\n")
        link = shipped / "numbers"
        source = "import std.numbers.math\n"
        message = "module paths cannot contain symlinks"
    else:
        target = tmp_path / "outside.sl"
        target.write_text("module std.numbers.math\n")
        link = shipped / "numbers/math.sl"
        link.parent.mkdir()
        source = "import std.numbers.math\n"
        message = "module files cannot be symlinks"
    try:
        link.symlink_to(target, target_is_directory=directory)
    except OSError as error:
        pytest.skip(f"symlink creation is unavailable: {error}")
    monkeypatch.setattr(module_graph, "STD_MODULE_ROOT", shipped)
    entry = tmp_path / "main.sl"
    entry.write_text(source)

    with pytest.raises(SemanticError, match=message):
        load_module_graph(entry, parse(entry, source))


def test_module_graph_orders_dependencies_before_entry(tmp_path: Path) -> None:
    dependency = tmp_path / "math.sl"
    dependency.write_text("module math\nexport fn twice(value: int32) -> int32:\n    return value * 2\n")
    entry = tmp_path / "main.sl"
    entry_source = "import math\nfn main() -> None:\n    print(math.twice(2))\n"
    entry.write_text(entry_source)

    graph = load_module_graph(entry, parse(entry, entry_source))

    assert graph.initialization_order == ("math", graph.root_name)
    assert graph.modules["math"].path == dependency.resolve()
    assert graph.modules[graph.root_name].path == entry.resolve()


def test_module_graph_rejects_cycles_with_module_chain(tmp_path: Path) -> None:
    (tmp_path / "a.sl").write_text("import b\n")
    (tmp_path / "b.sl").write_text("import a\n")
    entry = tmp_path / "main.sl"
    source = "import a\n"
    entry.write_text(source)

    with pytest.raises(SemanticError, match=r"a -> b -> a"):
        load_module_graph(entry, parse(entry, source))


def test_module_graph_rejects_imports_that_escape_root(tmp_path: Path) -> None:
    outside = tmp_path / "outside.sl"
    outside.write_text("export fn secret() -> int32:\n    return 1\n")
    root = tmp_path / "project"
    root.mkdir()
    try:
        (root / "outside.sl").symlink_to(outside)
    except OSError as error:
        pytest.skip(f"symlink creation is unavailable: {error}")
    entry = root / "main.sl"
    source = "import outside\n"
    entry.write_text(source)

    with pytest.raises(SemanticError, match="symlinks"):
        load_module_graph(entry, parse(entry, source))


def test_module_graph_ignores_symlink_matching_module_stem(tmp_path: Path) -> None:
    (tmp_path / "foo.sl").write_text("export const value: int32 = 1\n")
    (tmp_path / "target").mkdir()
    (tmp_path / "foo").symlink_to(tmp_path / "target", target_is_directory=True)
    entry = tmp_path / "main.sl"
    source = "import foo\n"
    entry.write_text(source)

    graph = load_module_graph(entry, parse(entry, source))

    assert graph.modules["foo"].path == (tmp_path / "foo.sl").resolve()


def test_module_graph_rejects_case_aliases_of_same_file_on_case_insensitive_fs(tmp_path: Path) -> None:
    upper = tmp_path / "Math.sl"
    upper.write_text("export const value: int32 = 1\n")
    if not (tmp_path / "math.sl").exists():
        pytest.skip("filesystem is case-sensitive")
    entry = tmp_path / "main.sl"
    source = "import Math\nimport math\n"
    entry.write_text(source)

    with pytest.raises(SemanticError, match="aliases an already loaded module"):
        load_module_graph(entry, parse(entry, source))


@pytest.mark.parametrize("direct", [True, False])
def test_module_graph_names_the_entry_file_when_it_is_imported(tmp_path: Path, direct: bool) -> None:
    entry = tmp_path / "app.sl"
    source = "import app\n" if direct else "import helper\n"
    entry.write_text(source)
    (tmp_path / "helper.sl").write_text("import app\n")

    with pytest.raises(SemanticError) as error:
        load_module_graph(entry, parse(entry, source))

    assert "module path 'app' refers to the entry module 'app.sl', which cannot be imported" in str(error.value)
    assert "$entry" not in str(error.value)


def test_module_graph_rejects_identity_that_disagrees_with_path(tmp_path: Path) -> None:
    (tmp_path / "math.sl").write_text("module geometry\n")
    entry = tmp_path / "main.sl"
    source = "import math\n"
    entry.write_text(source)

    with pytest.raises(SemanticError, match="does not match path 'math'"):
        load_module_graph(entry, parse(entry, source))


def test_module_graph_rejects_main_in_an_imported_module(tmp_path: Path) -> None:
    (tmp_path / "math.sl").write_text("fn main() -> None:\n    return None\n")
    entry = tmp_path / "main.sl"
    source = "import math\n"
    entry.write_text(source)

    with pytest.raises(SemanticError, match="only the entry module can declare main"):
        load_module_graph(entry, parse(entry, source))


def test_entry_filename_cannot_collide_with_a_dotted_import_path(tmp_path: Path) -> None:
    package = tmp_path / "app"
    package.mkdir()
    dependency = package / "math.sl"
    dependency.write_text("module app.math\nexport const value: int32 = 1\n")
    entry = tmp_path / "app.math.sl"
    source = "import app.math\n"
    entry.write_text(source)

    graph = load_module_graph(entry, parse(entry, source))

    assert graph.root_name != "app.math"
    assert graph.modules[graph.root_name].path != dependency.resolve()
    assert graph.modules["app.math"].path == dependency.resolve()


def test_module_graph_limits_total_source_bytes(tmp_path: Path) -> None:
    (tmp_path / "math.sl").write_text("module math\n")
    entry = tmp_path / "main.sl"
    source = "import math\n"
    entry.write_text(source)

    with pytest.raises(SemanticError, match="total module source exceeds"):
        load_module_graph(entry, parse(entry, source), max_graph_bytes=len(source) + 1)


def test_module_graph_allows_empty_dependency_at_exact_byte_limit(tmp_path: Path) -> None:
    (tmp_path / "empty.sl").write_bytes(b"")
    entry = tmp_path / "main.sl"
    source = "import empty\n"
    entry.write_text(source)

    graph = load_module_graph(entry, parse(entry, source), max_graph_bytes=len(source.encode("utf-8")))

    assert graph.modules["empty"].dependencies == ()


@pytest.mark.skipif(os.name != "posix", reason="FIFO open behavior is POSIX-specific")
def test_module_reader_rejects_fifo_without_blocking(tmp_path: Path) -> None:
    fifo = tmp_path / "module.sl"
    os.mkfifo(fifo)
    command = [
        sys.executable,
        "-c",
        "import sys\n"
        "from pathlib import Path\n"
        "from src.module_graph import read_module_bytes\n"
        "try:\n    read_module_bytes(Path(sys.argv[1]), Path(sys.argv[1]) / 'module.sl', 100)\n"
        "except OSError as error:\n    print(error)\n",
        str(tmp_path),
    ]

    result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)

    assert result.returncode == 0, result.stderr
    assert "module is not a regular file" in result.stdout


def test_module_graph_applies_file_limit_to_entry_source(tmp_path: Path) -> None:
    entry = tmp_path / "main.sl"
    source = "fn main() -> None:\n    return None\n"
    entry.write_text(source)

    with pytest.raises(SemanticError, match="entry module exceeds the source size limit"):
        load_module_graph(entry, parse(entry, source), max_bytes=4)


def test_module_graph_applies_file_limit_to_imported_sources(tmp_path: Path) -> None:
    (tmp_path / "math.sl").write_text("export const value: int32 = 123456789\n")
    entry = tmp_path / "main.sl"
    source = "import math\n"
    entry.write_text(source)

    with pytest.raises(SemanticError, match="exceeds the source size limit"):
        load_module_graph(entry, parse(entry, source), max_bytes=16)


def test_module_graph_limits_module_count(tmp_path: Path) -> None:
    (tmp_path / "one.sl").write_text("import two\n")
    (tmp_path / "two.sl").write_text("export const value: int32 = 1\n")
    entry = tmp_path / "main.sl"
    source = "import one\n"
    entry.write_text(source)

    with pytest.raises(SemanticError, match="module count exceeds"):
        load_module_graph(entry, parse(entry, source), max_modules=2)


def test_module_graph_loads_a_chain_up_to_the_module_limit(tmp_path: Path) -> None:
    imported_count = MAX_MODULE_COUNT - 1
    for index in range(imported_count):
        source = f"import m{index + 1:03}\n" if index + 1 < imported_count else "export const value: int32 = 1\n"
        (tmp_path / f"m{index:03}.sl").write_text(source)
    entry = tmp_path / "main.sl"
    source = "import m000\n"
    entry.write_text(source)

    graph = load_module_graph(entry, parse(entry, source))

    assert len(graph.modules) == MAX_MODULE_COUNT
    assert len(graph.initialization_order) == MAX_MODULE_COUNT


# docs/examples/01-basics/02-variables.sl: a binding needs a type before it can be compiled.
def test_none_binding_without_a_type_is_reported(tmp_path: Path) -> None:
    entry = tmp_path / "main.sl"
    source = """let shared = None
fn store() -> None:
    shared := 4
fn main() -> None:
    let open = None
    let filled = None
    filled := 'a'
    let _ = None
    store()
"""
    entry.write_text(source)

    with pytest.raises(SemanticExceptionGroup) as raised:
        analyze_module_graph(load_module_graph(entry, parse(entry, source)))

    (error,) = raised.value.exceptions
    assert (error.message, error.line) == ("Cannot infer the type of 'open' from None", 5)

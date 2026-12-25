"""Imports, types, lowering, and linking of `std.files.io`.

Coverage program: docs/examples/04-expert/21-async-await.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from llvmlite import binding

from src.runtime_sources import runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from tests.cli.std_modules import analyze, errors


def test_every_export_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        "import std.files.io as io\n"
        "from std.files.io import IoError\n\n"
        "fn main() -> None:\n"
        "    let data: Task[Result[list[byte], IoError]] = io.read_bytes(path='a')\n"
        "    let line: Task[Result[Option[string], IoError]] = io.read_line()\n"
        "    let read: Callable[string, Task[Result[string, IoError]]] = io.read_text\n"
        "    let error = IoError { reason: io.IoReason.Closed, message: 'done' }\n"
        "    print(error.reason)\n",
    )


@pytest.mark.parametrize("name", ["open_file", "sleep", "sigil_io_read_line", "IO_ERROR"])
def test_names_that_std_io_does_not_have_are_reported_like_any_other(tmp_path: Path, name: str) -> None:
    imported = errors(tmp_path, f"from std.files.io import {name}\n\nfn main() -> None:\n    print(1)\n")
    assert f"Unknown symbol '{name}' in module 'std.files.io'" in imported
    member = errors(tmp_path, f"import std.files.io as io\n\nfn main() -> None:\n    let x = io.{name}('a')\n")
    assert f"Unknown member '{name}' on module 'std.files.io'" in member


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("    let _ = await io.read_text(10)\n", "string"),
        ("    io.read_line()\n", "Task is discarded without running"),
        ("    let line: string = await io.read_line()\n", "Cannot assign"),
    ],
)
def test_calls_follow_the_normal_type_rules(tmp_path: Path, statement: str, message: str) -> None:
    assert message in errors(tmp_path, "import std.files.io as io\n\nasync fn main() -> None:\n" + statement)


def test_input_in_async_code_points_to_read_line(tmp_path: Path) -> None:
    source = "async fn main() -> None:\n    print(input())\n"
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, source)
    [error] = caught.value.exceptions
    assert "Blocking call in async fn" in str(error)
    assert error.help == "Await io.read_line() from std.files.io instead of calling input()"


MAIN = "async fn main() -> Result[None, {error}]:\n    return Err({error} {{ reason: {reason}, message: 'm' }})\n"


def test_async_main_reports_the_error_record_of_std_io(tmp_path: Path) -> None:
    graph, analyses = analyze(
        tmp_path,
        "from std.files.io import IoError as Failure, IoReason\n\n"
        + MAIN.format(error="Failure", reason="IoReason.Closed"),
    )
    llvm_module = binding.parse_assembly(compile_module_graph(graph, analyses))
    llvm_module.verify()
    entry = str(llvm_module.get_function("main"))
    assert "call void @sigil_std_error_report(" in entry
    assert "sigil_pipeline_error_report" not in str(llvm_module)


def test_async_main_rejects_a_local_record_named_io_error(tmp_path: Path) -> None:
    local = "record IoError:\n    reason: string\n    message: string\n\n"
    assert "async main must return" in errors(tmp_path, local + MAIN.format(error="IoError", reason="'r'"))
    imported = errors(
        tmp_path, "from lib import IoError\n\n" + MAIN.format(error="IoError", reason="'r'"), lib="export " + local
    )
    assert "async main must return" in imported


def test_a_synchronous_main_reports_io_error_too(tmp_path: Path) -> None:
    source = "from std.files.io import IoError, IoReason\n\n" + MAIN.format(
        error="IoError", reason="IoReason.Closed"
    ).removeprefix("async ")
    graph, analyses = analyze(tmp_path, source)
    llvm_module = binding.parse_assembly(compile_module_graph(graph, analyses))
    assert "call void @sigil_std_error_report(" in str(llvm_module.get_function("main"))


def test_natives_lower_to_the_runtime(tmp_path: Path) -> None:
    graph, analyses = analyze(
        tmp_path,
        "import std.files.io as io\n\nfn main() -> None:\n    cancel(io.read_text('a'))\n    cancel(io.read_line())\n",
    )
    llvm_module = binding.parse_assembly(compile_module_graph(graph, analyses))
    llvm_module.verify()
    entry = str(llvm_module.get_function("main"))
    assert "call ptr @sigil_io_read_text(" in entry
    assert "call ptr @sigil_io_read_line()" in entry


SYNC = "fn main() -> None:\n    print(1)\n"


@pytest.mark.parametrize(
    ("source", "modules", "linked"),
    [
        ("import std.files.io as io\n\nfn main() -> None:\n    cancel(io.read_line())\n", {}, True),
        (
            "from lib import read_line\n\nfn main() -> None:\n    let read = read_line\n",
            {"lib": "from std.files.io import read_line\nexport read_line\n"},
            True,
        ),
        ("import std.files.io\n\n" + SYNC, {}, False),
        ("import std.numbers.math\n\n" + SYNC, {}, False),
        ("import io\n\n" + SYNC, {"io": "export fn read_line() -> int64:\n    return 1\n"}, False),
    ],
    ids=["std.files.io", "re-export as a value", "unused std.files.io", "std.numbers.math", "local io.sl"],
)
def test_only_a_waiting_native_links_libuv_without_an_async_entry(
    tmp_path: Path, source: str, modules: dict[str, str], linked: bool
) -> None:
    graph, analyses = analyze(tmp_path, source, **modules)
    options = runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))
    assert (options.async_runtime, options.event_loop) == (linked, linked)

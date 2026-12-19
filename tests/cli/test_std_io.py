"""Imports, types, lowering, and linking of `std.io`.

Coverage program: docs/examples/04-expert/21-async-await.sl.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from llvmlite import binding

from src.lexer import Lexer
from src.main import runtime_link_options
from src.module_compiler import analyze_module_graph, compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY, load_module_graph
from src.parser import Parser


def analyze(tmp_path: Path, source: str, **modules: str) -> tuple:
    for name, text in modules.items():
        (tmp_path / f"{name}.sl").write_text(text)
    program = tmp_path / "main.sl"
    program.write_text(source)
    graph = load_module_graph(program, Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse())
    return graph, analyze_module_graph(graph)


def errors(tmp_path: Path, source: str, **modules: str) -> str:
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, source, **modules)
    return "\n".join(str(error) for error in caught.value.exceptions)


def test_every_export_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        "import std.io as io\n"
        "from std.io import IoError\n\n"
        "fn main() -> None:\n"
        "    let nap: Task[Result[None, IoError]] = io.sleep(milliseconds=-1)\n"
        "    let line: Task[Result[Option[string], IoError]] = io.read_line()\n"
        "    let text: string = io.decode_utf8(data=[byte(65)])\n"
        "    let data: list[byte] = io.encode_utf8(text=text)\n"
        "    let pause: Callable[int64, Task[Result[None, IoError]]] = io.sleep\n"
        "    let error = IoError { code: 'closed', message: 'done' }\n"
        "    print(error.code)\n",
    )


@pytest.mark.parametrize("name", ["read_file", "write_file", "sigil_io_sleep", "IO_ERROR"])
def test_names_that_std_io_does_not_have_are_reported_like_any_other(tmp_path: Path, name: str) -> None:
    imported = errors(tmp_path, f"from std.io import {name}\n\nfn main() -> None:\n    print(1)\n")
    assert f"Unknown symbol '{name}' in module 'std.io'" in imported
    member = errors(tmp_path, f"import std.io as io\n\nfn main() -> None:\n    let x = io.{name}('a')\n")
    assert f"Unknown member '{name}' on module 'std.io'" in member


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("    await io.sleep('10')\n", "int64"),
        ("    io.sleep(10)\n", "Task is discarded without running"),
        ("    let line: string = await io.read_line()\n", "Cannot assign"),
        ("    print(io.decode_utf8([1, 2]))\n", "list[byte]"),
    ],
)
def test_calls_follow_the_normal_type_rules(tmp_path: Path, statement: str, message: str) -> None:
    assert message in errors(tmp_path, "import std.io as io\n\nasync fn main() -> None:\n" + statement)


def test_input_in_async_code_points_to_read_line(tmp_path: Path) -> None:
    source = "async fn main() -> None:\n    print(input())\n"
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, source)
    [error] = caught.value.exceptions
    assert "Blocking call in async fn" in str(error)
    assert error.help == "Await io.read_line() from std.io instead of calling input()"


MAIN = "async fn main() -> Result[None, {error}]:\n    return Err({error} {{ code: 'c', message: 'm' }})\n"


def test_async_main_reports_the_error_record_of_std_io(tmp_path: Path) -> None:
    graph, analyses = analyze(tmp_path, "from std.io import IoError as Failure\n\n" + MAIN.format(error="Failure"))
    llvm_module = binding.parse_assembly(compile_module_graph(graph, analyses))
    llvm_module.verify()
    entry = str(llvm_module.get_function("main"))
    assert "call void @sigil_std_error_report(" in entry
    assert "sigil_pipeline_error_report" not in str(llvm_module)


def test_async_main_rejects_a_local_record_named_io_error(tmp_path: Path) -> None:
    local = "record IoError:\n    code: string\n    message: string\n\n"
    assert "async main must return" in errors(tmp_path, local + MAIN.format(error="IoError"))
    imported = errors(tmp_path, "from lib import IoError\n\n" + MAIN.format(error="IoError"), lib="export " + local)
    assert "async main must return" in imported


def test_a_synchronous_main_cannot_return_io_error(tmp_path: Path) -> None:
    source = "from std.io import IoError\n\n" + MAIN.format(error="IoError").removeprefix("async ")
    assert "main must return None, int32, or Result[None, PipelineError]" in errors(tmp_path, source)


def test_natives_lower_to_the_runtime(tmp_path: Path) -> None:
    graph, analyses = analyze(
        tmp_path,
        "import std.io as io\n\n"
        "fn main() -> None:\n"
        "    cancel(io.sleep(5))\n"
        "    cancel(io.read_line())\n"
        "    print(io.decode_utf8(io.encode_utf8('a')))\n",
    )
    llvm_module = binding.parse_assembly(compile_module_graph(graph, analyses))
    llvm_module.verify()
    entry = str(llvm_module.get_function("main"))
    assert "call i8* @sigil_io_sleep(i64 5)" in entry
    assert "call i8* @sigil_io_read_line()" in entry
    assert "call i8* @sigil_string_decode_utf8(i8* " in entry
    # A native that returns a list also gets the descriptor of its elements.
    assert re.search(
        r"(%\S+) = bitcast \S+ @\.sigil\.typeops\.byte\S* to i8\*\n.*@sigil_string_encode_utf8\(.*, i8\* \1\)", entry
    )


SYNC = "fn main() -> None:\n    print(1)\n"


@pytest.mark.parametrize(
    ("source", "modules", "linked"),
    [
        ("import std.io\n\n" + SYNC, {}, True),
        ("from lib import sleep\n\n" + SYNC, {"lib": "from std.io import sleep\nexport sleep\n"}, True),
        ("import std.math\n\n" + SYNC, {}, False),
        ("import io\n\n" + SYNC, {"io": "export fn sleep(ms: int64) -> int64:\n    return ms\n"}, False),
    ],
    ids=["std.io", "re-export", "std.math", "local io.sl"],
)
def test_only_std_io_links_libuv_without_an_async_entry(
    tmp_path: Path, source: str, modules: dict[str, str], linked: bool
) -> None:
    _, analyses = analyze(tmp_path, source, **modules)
    options = runtime_link_options(analyses, ENTRY_MODULE_KEY)
    assert (options["async_runtime"], options["event_loop"]) == (linked, linked)

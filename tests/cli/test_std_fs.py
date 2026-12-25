"""Imports, types, effects, and linking of `std.files.fs` and of the files and buffers of `std.files.io`.

Coverage programs: docs/examples/02-intermediate/22-files.sl, 22b-open-files.sl and 22c-paths-and-names.sl.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from llvmlite import binding

from src.runtime_sources import runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from tests.cli.std_modules import analyze, errors

SYNC = "fn main() -> None:\n    print(1)\n"


def linked(tmp_path: Path, source: str, **modules: str) -> dict[str, bool]:
    graph, analyses = analyze(tmp_path, source, **modules)
    return runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))


def test_every_export_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        "import std.files.fs as fs\n"
        "from std.files.fs import FileInfo\n"
        "from std.files.io import IoError\n\n"
        "fn main() -> None:\n"
        "    let text: Result[string, IoError] = fs.read_text(path='a')\n"
        "    let data: Result[list[byte], IoError] = fs.read_bytes(path='a')\n"
        "    let lines: Result[list[string], IoError] = fs.read_lines(path='a')\n"
        "    let written: Result[None, IoError] = fs.write_text(path='a', text='b')\n"
        "    let stored: Result[None, IoError] = fs.write_bytes(path='a', data=[byte(1)])\n"
        "    let added: Result[None, IoError] = fs.append_text(path='a', text='b')\n"
        "    let found: Result[FileInfo, IoError] = fs.info('a', follow=false)\n"
        "    let names: Result[list[string], IoError] = fs.list_dir(path='a')\n"
        "    let made: Result[None, IoError] = fs.make_dir('a', parents=true)\n"
        "    let moved: Result[None, IoError] = fs.rename(source='a', target='b')\n"
        "    let gone: Result[None, IoError] = fs.remove(path='b')\n"
        "    let cleared: Result[None, IoError] = fs.remove_dir('b', recursive=false)\n"
        "    let checks: list[bool] = [fs.exists('a'), fs.is_file('a'), fs.is_dir('a')]\n"
        "    let reader: Callable[string, Result[string, IoError]] & {Blocking} = fs.read_text\n",
    )


@pytest.mark.parametrize(
    "name",
    ["stat_path", "stat_link", "make_one_dir", "make_all_dirs", "remove_empty_dir", "remove_tree", "has_kind"],
)
def test_the_helpers_of_the_module_stay_private(tmp_path: Path, name: str) -> None:
    imported = errors(tmp_path, f"from std.files.fs import {name}\n\n{SYNC}")
    assert f"Unknown symbol '{name}' in module 'std.files.fs'" in imported
    member = errors(tmp_path, f"import std.files.fs as fs\n\nfn main() -> None:\n    let x = fs.{name}('a')\n")
    assert f"Unknown member '{name}' on module 'std.files.fs'" in member


@pytest.mark.parametrize(
    "body",
    [
        "    let text = fs.read_text('a')\n",
        "    let found = fs.exists('a')\n",
        "    let size = measure('a')\n",
    ],
    ids=["native", "Sigil function of the module", "user function"],
)
def test_async_code_cannot_use_files(tmp_path: Path, body: str) -> None:
    helper = "fn measure(path: string) -> bool:\n    return fs.is_file(path)\n\n"
    source = "import std.files.fs as fs\n\n" + helper + "async fn main() -> None:\n" + body
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, source)
    [error] = caught.value.exceptions
    assert "Blocking call in async fn" in str(error)
    assert "Await io.read_line(), io.read_text() or io.write_text()" in error.help


def test_a_native_result_comes_back_through_a_pointer_outside_loops(tmp_path: Path) -> None:
    graph, analyses = analyze(
        tmp_path,
        "import std.files.fs as fs\n\nfn main() -> None:\n    for i in 0..3:\n        let data = fs.read_bytes('a')\n",
    )
    llvm_module = binding.parse_assembly(compile_module_graph(graph, analyses))
    llvm_module.verify()
    entry = next(iter(llvm_module.get_function("main").blocks))
    call = re.search(r"call void @sigil_fs_read_bytes\(ptr \S+, ptr \S+, .* (%\S+)\)", str(llvm_module))
    assert call is not None
    # A slot in the loop body would grow the stack on every turn.
    assert f"{call[1]} = alloca" in str(entry)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("from std.files.fs import FileInfo\n\n" + SYNC, (False, False)),
        ("import std.files.fs as fs\n\nfn main() -> None:\n    print(fs.exists('a'))\n", (True, False)),
        ("import std.files.io as io\n\nfn main() -> None:\n    print(io.buffer().size())\n", (True, False)),
        (
            "import std.files.fs as fs\nimport std.files.io as io\n\nfn main() -> None:\n"
            "    let read = io.read_line\n    print(fs.exists('a'))\n",
            (True, True),
        ),
        ("fn main() -> None:\n    print('@sigil_io_x @sigil_net_x @sigil_fs_x')\n", (False, False)),
    ],
    ids=["import only", "use", "std.files.io without waiting", "waiting native as a value", "names in a string"],
)
def test_the_runtime_is_linked_by_use(tmp_path: Path, source: str, expected: tuple[bool, bool]) -> None:
    options = linked(tmp_path, source)
    assert (options.files, options.event_loop) == expected
    assert options.async_runtime == expected[1]


@pytest.mark.parametrize(
    ("error", "accepted"),
    [("IoError", True), ("NetError", False)],
    ids=["std.files.io", "std.network.net needs async main"],
)
def test_a_synchronous_main_returns_the_error_of_std_io(tmp_path: Path, error: str, accepted: bool) -> None:
    module = {"IoError": "std.files.io", "NetError": "std.network.net"}[error]
    source = f"from {module} import {error}\n\nfn main() -> Result[None, {error}]:\n    return Ok(None)\n"
    if accepted:
        analyze(tmp_path, source)
    else:
        assert (
            "main must return None, int32, Result[None, PipelineError], Result[None, IoError], "
            "Result[None, SharedError], Result[None, WorkerError], Result[None, MatrixError], "
            "Result[None, RandomError], or Result[None, Error]" in errors(tmp_path, source)
        )


@pytest.mark.parametrize("name", ["FileHandle", "file_read", "buffer_new", "standard_file"])
def test_the_resource_behind_a_file_stays_private(tmp_path: Path, name: str) -> None:
    assert f"Unknown symbol '{name}' in module 'std.files.io'" in errors(
        tmp_path, f"from std.files.io import {name}\n\n{SYNC}"
    )
    field = "import std.files.fs as fs\n\nfn main() -> None:\n    match fs.open('a'):\n        Ok(file) => print(file.source)\n"
    assert "private" in errors(tmp_path, field + "        _ => print('')\n")


def test_std_fs_exports_the_file_type_of_std_io(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        "import std.files.fs as fs\nimport std.files.io as io\nfrom std.files.fs import File as Opened\n"
        "from std.files.io import File, IoError\n\n"
        "fn same(file: Opened) -> File:\n    return file\n\n"
        "fn main() -> None:\n    let found: Result[Opened, IoError] = fs.open('a')\n    same(io.stdout())\n",
    )


BUFFERED = "    let out = io.buffer('a')\n    let _ = out.write('b')\n    print(out.size())\n"


def test_async_code_can_use_buffers_but_not_files(tmp_path: Path) -> None:
    imports = "import std.files.io as io\nfrom std.files.io import File, IoError, Writer\n\n"
    analyze(tmp_path, imports + "async fn main() -> None:\n" + BUFFERED)
    helper = "fn emit(out: Writer) -> Result[None, IoError]:\n    return out.write('x')\n\n"
    for body in ("    io.stdout().write('x')\n", "    emit(io.buffer())\n"):
        found = errors(tmp_path, imports + helper + "async fn main() -> None:\n" + body)
        assert "Blocking call in async fn" in found


def test_every_export_for_names_and_paths_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        "import std.files.fs as fs\nimport std.files.path as path\nfrom std.files.io import File, IoError\n\n"
        "fn main() -> None:\n"
        "    let written: Result[None, IoError] = fs.write_text('a', 'b', atomic=true)\n"
        "    let bytes: Result[None, IoError] = fs.write_bytes('a', [byte(1)], atomic=true)\n"
        "    let below: Result[list[string], IoError] = fs.walk('a')\n"
        "    let found: Result[list[string], IoError] = fs.glob(pattern='*')\n"
        "    let copied: Result[None, IoError] = fs.copy(source='a', target='b')\n"
        "    let linked: Result[None, IoError] = fs.make_link(target='a', path='b')\n"
        "    let link: Result[string, IoError] = fs.read_link('a')\n"
        "    let mode: Result[None, IoError] = fs.set_mode('a', mode=0o600)\n"
        "    let dir: Result[string, IoError] = fs.temp_dir()\n"
        "    let file: Result[File, IoError] = fs.temp_file()\n"
        "    let here: Result[string, IoError] = fs.current_dir()\n"
        "    let parts: list[string] = path.parts(path.join_all(['a', path.join('b', 'c')]))\n"
        "    let text: string = path.name(path.stem(path.extension(path.parent(path.normalize('a')))))\n"
        "    let changed: string = path.with_extension('a', extension='.b')\n"
        "    let near: Option[string] = path.relative('a', base='b')\n"
        "    let same: bool = path.is_absolute('a') == path.matches('a', pattern='*')\n"
        "    let whole: Result[string, IoError] = path.absolute('a')\n",
    )


def test_async_code_can_use_paths(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        "import std.files.fs as fs\nimport std.files.path as path\n\nasync fn main() -> None:\n"
        "    let _ = path.absolute(path.join('a', 'b'))\n    let _ = fs.current_dir()\n",
    )
    for call in ("walk('a')", "glob('a')", "temp_file()", "write_text('a', 'b', atomic=true)"):
        source = f"import std.files.fs as fs\n\nasync fn main() -> None:\n    fs.{call}\n"
        assert "Blocking call in async fn" in errors(tmp_path, source)


def test_std_path_links_no_event_loop(tmp_path: Path) -> None:
    options = linked(tmp_path, "import std.files.path as path\n\nfn main() -> None:\n    print(path.name('a/b'))\n")
    assert not options.event_loop and not options.async_runtime

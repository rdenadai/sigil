"""Imports, types, stdio-mode checks, lowering, and linking of `std.process`.

Coverage program: docs/examples/04-expert/21d-child-processes.sl.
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

IMPORTS = "import std.process as process\nfrom std.process import Child, ExitStatus, Pipe, ProcessError, ProcessReason, ProcessResult\n\n"
SYNC = "fn main() -> None:\n    print(1)\n"


def using(*lines: str) -> str:
    """Return a program with the lines in a function that has a child and a pipe."""
    body = "".join(f"    {line}\n" for line in lines)
    return f"{IMPORTS}fn use(child: Child, pipe: Pipe, mode: string) -> None:\n{body}\n{SYNC}"


def error_codes(tmp_path: Path, source: str) -> list[str | None]:
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, source)
    return [getattr(error, "code", None) for error in caught.value.exceptions]


def test_every_export_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        using(
            "let started: Task[Result[Child, ProcessError]] = process.start('ls')",
            "let full: Task[Result[Child, ProcessError]] = process.start(program='ls', args=['-l'], cwd='/', "
            "env={'A': 'b'}, inherit_env=false, stdin='pipe', stdout='null', stderr='inherit', kill_on_drop=true)",
            "let ran: Task[Result[ProcessResult, ProcessError]] = process.run('ls', ['-l'], cwd=None, env={}, "
            "inherit_env=true, input=[byte(1)])",
            "let waited: Task[Result[ExitStatus, ProcessError]] = process.wait(child)",
            "let killed: Result[None, ProcessError] = process.kill(child, process.SIGTERM)",
            "let pid: int32 = process.pid(child)",
            "let pipes: list[Option[Pipe]] = [process.stdin(child), process.stdout(child), process.stderr(child)]",
            "let data: Task[Result[Option[list[byte]], ProcessError]] = process.read(pipe, 10)",
            "let written: Task[Result[None, ProcessError]] = process.write(pipe, [byte(1)])",
            "let closed: Task[Result[None, ProcessError]] = process.close(pipe)",
            "let me: int32 = process.id()",
            "let ok: bool = process.success(ExitStatus { code: 0 })",
            "let signals = [process.SIGHUP, process.SIGINT, process.SIGQUIT, process.SIGKILL, process.SIGTERM]",
            "let leave: Callable[int32, None] = process.exit",
            "let stop: Task[int32] = process.wait_for_stop()",
            "cancel(stop)",
            "cancel(started)",
            "cancel(full)",
            "cancel(ran)",
            "cancel(waited)",
            "cancel(data)",
            "cancel(written)",
            "cancel(closed)",
        ),
    )


@pytest.mark.parametrize("name", ["start_child", "child_pipe", "read_all", "spawn", "shell", "sigil_process_start"])
def test_names_that_std_process_does_not_export_are_unknown(tmp_path: Path, name: str) -> None:
    imported = errors(tmp_path, f"from std.process import {name}\n\n{SYNC}")
    assert f"Unknown symbol '{name}' in module 'std.process'" in imported


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("let made = Child()", "Child is an opaque type: it cannot be constructed or used as a value"),
        ("let made = process.Pipe()", "Pipe is an opaque type: it cannot be constructed or used as a value"),
        ("print(child == child)", "Child values have no =="),
        ("print(process.stdout(child) == process.stdin(child))", "Pipe values have no =="),
        ("print(child)", "print does not support argument type 'Child'"),
        ("let seen = {pipe}", "Set element type 'Pipe' is not hashable"),
        ("process.wait(child)", "Task is discarded without running"),
    ],
)
def test_a_child_and_a_pipe_are_opaque_handles(tmp_path: Path, statement: str, message: str) -> None:
    assert message in errors(tmp_path, using(statement))


@pytest.mark.parametrize(
    "call",
    [
        "process.start('ls', stdout=mode)",
        "process.start('ls', stdin='file')",
        "process.start('ls', stderr='PIPE')",
        "process.start('ls', [], None, {}, true, 'pipe', mode)",
        "start('ls', stdout=`{mode}`)",
    ],
)
def test_a_stdio_mode_must_be_a_literal_the_compiler_knows(tmp_path: Path, call: str) -> None:
    source = using(f"cancel({call})").replace(IMPORTS, IMPORTS + "from std.process import start\n")
    assert error_codes(tmp_path, source) == ["E0346"]
    assert "must be one of the literals 'inherit', 'null', 'pipe'" in errors(tmp_path, source)


def test_the_stdio_literals_and_defaults_pass(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        using(
            "cancel(process.start('ls'))",
            "cancel(process.start('ls', stdin='null', stdout='pipe', stderr='inherit'))",
            "cancel(process.start('ls', [], None, {}, true, 'pipe', 'pipe', 'pipe', false))",
        ),
    )


MAIN = "async fn main() -> Result[None, {error}]:\n    return Err({error} {{ reason: {reason}, message: 'm' }})\n"


def test_async_main_reports_the_error_record_of_std_process(tmp_path: Path) -> None:
    graph, analyses = analyze(tmp_path, IMPORTS + MAIN.format(error="ProcessError", reason="ProcessReason.Closed"))
    llvm_module = binding.parse_assembly(compile_module_graph(graph, analyses))
    llvm_module.verify()
    assert "call void @sigil_std_error_report(" in str(llvm_module.get_function("main"))
    assert 'c"process\\00"' in str(llvm_module)


def test_a_local_record_named_process_error_is_not_the_std_one(tmp_path: Path) -> None:
    local = "record ProcessError:\n    reason: string\n    message: string\n\n"
    assert "async main must return" in errors(tmp_path, local + MAIN.format(error="ProcessError", reason="'r'"))


def test_natives_lower_to_the_runtime(tmp_path: Path) -> None:
    graph, analyses = analyze(
        tmp_path,
        using(
            "cancel(process.run('ls'))",
            "cancel(process.start('ls', stdout='pipe'))",
            "cancel(process.wait(child))",
            "let killed = process.kill(child, 9)",
            "cancel(process.read(pipe, 10))",
            "process.exit(process.pid(child))",
        ),
    )
    llvm_module = binding.parse_assembly(compile_module_graph(graph, analyses))
    llvm_module.verify()
    ir_text = str(llvm_module)
    assert re.search(r"call ptr @sigil_process_start\(", ir_text)
    assert re.search(r"call ptr @sigil_process_wait\(ptr \S+\)", ir_text)
    assert re.search(r"call void @sigil_process_kill\(ptr \S+, i32 9, ", ir_text)
    assert re.search(r"call void @sigil_process_exit\(i32 \S+\)", ir_text)
    assert re.search(r"call ptr @sigil_stream_read_all\(ptr \S+, ptr \S+\)", ir_text)
    assert "call void @sigil_process_child_retain(" in ir_text
    assert "call void @sigil_process_child_release(" in ir_text
    options = runtime_link_options(analyses, ENTRY_MODULE_KEY, ir_text)
    assert (options.async_runtime, options.event_loop) == (True, True)


def test_is_terminal_does_not_block_async_code(tmp_path: Path) -> None:
    source = "import std.io as io\n\nasync fn main() -> None:\n    print(io.stdout().is_terminal())\n"
    analyze(tmp_path, source)
    blocking = source.replace("is_terminal()", "flush()")
    assert "Blocking" in errors(tmp_path, blocking)

"""Exercise the runtime ABI of Tasks emitted by the Sigil code generator."""

from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_keeps_async_arguments_and_results_alive(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """record Message:
    text: string
async fn speak(text: string, n: int32) -> Message:
    print('running')
    return Message { text: `{text} {n}` }
async fn deferred(text: string) -> Message:
    return await speak(text, 9)
async fn discarded() -> None:
    print('ran discarded task')
async fn main() -> int32:
    let cold = deferred(`message-{7}`)
    let _ = discarded()
    print('created')
    let work = spawn(cold)
    let first = await work
    let second = await work
    print(first.text)
    print(second.text)
    return 17
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(async_runtime=True))
    assert (result.returncode, result.stdout, result.stderr) == (
        17,
        "created\nrunning\nmessage-7 9\nmessage-7 9\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_unwinds_async_frames_on_cancel(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """async fn cold(text: string) -> string:
    print(text)
    return text
async fn main():
    let active = `kept-{7}`
    let task = cold(`cancelled-{8}`)
    cancel(task)
    let message = await task
    print(active)
    print(message)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(async_runtime=True))
    assert (result.returncode, result.stdout, result.stderr) == (1, "", "cancelled\n")


@pytest.mark.e2e
def test_native_codegen_runs_process_with_map_environment(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.system.process as process
async fn main() -> int32:
    let run = process.run('/usr/bin/printenv', ['SIGIL_NATIVE_TEST'], None, {'SIGIL_NATIVE_TEST': 'child'}, false, None)
    let result = await run
    return match result:
        Ok(value) => check(value)
        Err(error) => failed(error)
fn check(value: process.ProcessResult) -> int32:
    print(value.status.code ?? -1)
    print(value.stdout.len())
    print(value.stderr.len())
    return 0
fn failed(error: process.ProcessError) -> int32:
    print(error.message)
    return 1
"""
    )
    runtime = RuntimeParts(async_runtime=True, event_loop=True)
    result = build_and_run(native_codegen, tmp_path, runtime=runtime)
    assert (result.returncode, result.stdout, result.stderr) == (0, "0\n6\n0\n", "")


@pytest.mark.e2e
def test_native_local_async_task_keeps_its_captures_after_return(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """async fn echo(text: string) -> string:
    return text

fn later(text: string) -> Task[string]:
    async fn work(suffix: string = '!') -> string:
        let value = await echo(text)
        return `{value}{suffix}`
    return work()

async fn main() -> None:
    let abandoned = later('unused')
    let work = later('hello')
    print(await work)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(async_runtime=True))
    assert (result.returncode, result.stdout, result.stderr) == (0, "hello!\n", "")

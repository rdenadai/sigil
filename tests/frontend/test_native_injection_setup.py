"""SEP-123: a setup that stops before `yield`. Expected output is written from the SEP."""

from pathlib import Path

import pytest

from tests.frontend.test_native_injection_scopes import run_async

pytestmark = pytest.mark.e2e

# "Failure before the handoff never executes that provider's suffix. Its author owns rollback of partial work."
# This holds for a synchronous release too: `finally` is what runs when a cancel arrives during a later await.
CANCELLED_SETUPS = """from std.chrono.time import sleep, Duration

async fn pause(ms: int64) -> None:
    let _ = await sleep(Duration(ms * 1000000))

async fn outer() -> Resource[int32]:
    print('open outer')
    yield 1
    print('close outer')

async fn bare() -> Resource[int32]:
    await pause(5)
    print('acquired')
    await pause(100)
    yield 2
    print('never released')

async fn guarded() -> Resource[int32]:
    let handed = false
    try:
        await pause(5)
        print('acquired')
        await pause(100)
        handed := true
    finally:
        if not handed:
            print('rolled back')
    yield 3
    print('never released')

@inject(outer, bare)
async fn use_bare(outer: int32, bare: int32) -> None:
    print('never')

@inject(outer, guarded)
async fn use_guarded(outer: int32, guarded: int32) -> None:
    print('never')

async fn stop(task: Task[None]) -> None:
    let running = spawn(task)
    await pause(30)
    cancel(running)
    await pause(100)
    print('done')

async fn main() -> None:
    await stop(use_bare())
    print('--')
    await stop(use_guarded())
"""


def test_a_cancel_before_the_handoff_leaves_rollback_to_the_setup(native_codegen: Path, tmp_path: Path) -> None:
    result = run_async(native_codegen, tmp_path, CANCELLED_SETUPS)
    bare = "open outer\nacquired\nclose outer\ndone\n"
    guarded = "open outer\nacquired\nrolled back\nclose outer\ndone\n"
    assert (result.returncode, result.stdout, result.stderr) == (0, f"{bare}--\n{guarded}", "")

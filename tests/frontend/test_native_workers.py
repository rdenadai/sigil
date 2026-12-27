"""Exercise the native compiler's worker and channel ABI across threads."""

from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts
from tests.e2e.native_harness import require_libuv
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_worker_copies_messages_and_owns_its_module_state(native_codegen: Path, tmp_path: Path) -> None:
    require_libuv()
    (tmp_path / "main.sl").write_text(
        """import std.concurrent.worker as worker
from std.concurrent.worker import Sender, WorkerError

let count = 2

async fn work(output: Sender[list[int32]], amount: int32) -> Result[int32, WorkerError]:
    count += amount
    let numbers = [count]
    try await worker.send(output, numbers)
    numbers.append(99)
    worker.close(output)
    return Ok(count)

async fn main() -> Result[None, WorkerError]:
    let (first, first_input) = try worker.channel[list[int32]](1)
    let (second, second_input) = try worker.channel[list[int32]](1)
    let left = try worker.spawn(work, first, amount=3)
    let right = try worker.spawn(work, second, 4)
    print((try await worker.recv(first_input)) ?? [])
    print((try await worker.recv(second_input)) ?? [])
    print(try await worker.join(left))
    print(try await worker.join(right))
    print(count)
    return Ok(None)
""",
        encoding="utf-8",
    )
    run = build_and_run(
        native_codegen,
        tmp_path,
        runtime=RuntimeParts(async_runtime=True, event_loop=True, workers=True),
    )
    assert (run.returncode, run.stdout) == (0, "[5]\n[6]\n5\n6\n2\n"), run.stderr

"""Exercise the native compiler's worker and channel ABI across threads."""

import json
import os
from pathlib import Path
import subprocess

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


def test_worker_rejects_an_object_nested_in_a_channel(native_check_binary: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """import std.concurrent.worker as worker

class Job:
    value: int32 = 0

fn main() -> None:
    let _ = worker.channel[list[Job]](1)
""",
        encoding="utf-8",
    )
    checked = subprocess.run(
        [native_check_binary, "check", "--format=json", source.name],
        cwd=tmp_path,
        env=os.environ | {"PATH": ""},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert (checked.returncode, checked.stderr) == (0, "")
    (diagnostic,) = json.loads(checked.stdout)["diagnostics"]
    assert diagnostic["code"] == "E0329"
    assert diagnostic["message"] == "Type 'list[Job]' is not sendable between workers: it holds 'Job'"

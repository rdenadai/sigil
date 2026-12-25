"""What one worker wrote to a SharedBuffer is there for the other after a spawn, a message, a close, and a join.

The writes are the plain ones, which give no order themselves. ThreadSanitizer checks that the same handovers order
the memory of the messages, which is plain memory.
docs/examples/04-expert/21f-workers.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.workers.programs import run_everywhere

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_a_handover_shows_what_was_written_before_it(tmp_path: Path) -> None:
    source = """import std.system.shared as shared
from std.system.shared import SharedBuffer
from std.concurrent.worker import Receiver, Sender

const SIZE: int64 = 4096

fn fill(buffer: SharedBuffer, value: int64) -> None:
    for at in 0..SIZE // 8:
        shared.set_i64(buffer, int64(at) * 8, value + int64(at))

fn holds(buffer: SharedBuffer, value: int64) -> bool:
    for at in 0..SIZE // 8:
        if shared.get_i64(buffer, int64(at) * 8) != value + int64(at):
            return false
    return true

async fn work(buffer: SharedBuffer, asked: Receiver[list[int64]], out: Sender[list[int64]]) -> Result[int64, WorkerError]:
    let right: int64 = holds(buffer, 7) ? 1 : 0
    try await worker.send(out, [int64(0)])
    loop:
        let turn = try await worker.recv(asked)
        if turn is None:
            break
        for value in turn:
            if holds(buffer, value):
                right += 1
            fill(buffer, value + 1)
            try await worker.send(out, [value + 1])
    if holds(buffer, 5):
        right += 1
    fill(buffer, 9)
    return Ok(right)

async fn play(buffer: SharedBuffer) -> Result[None, WorkerError]:
    let (ask, asked) = try worker.channel[list[int64]](1)
    let (out, answers) = try worker.channel[list[int64]](1)
    fill(buffer, 7)
    let one = try worker.spawn(work, buffer, asked, out)
    let right = 0
    let _ = try await worker.recv(answers)
    for round in 1..200:
        fill(buffer, int64(round) * 10)
        try await worker.send(ask, [int64(round) * 10])
        let answer = try await worker.recv(answers)
        if answer is list[int64] and holds(buffer, answer.get(0)):
            right += 1
    fill(buffer, 5)
    worker.close(ask)
    print((try await worker.join(one), right, holds(buffer, 9)))
    return Ok(None)

async fn main() -> Result[None, WorkerError]:
    match shared.allocate(SIZE):
        Ok(buffer) => try await play(buffer)
        Err(error) => print(error.message)
    return Ok(None)
"""
    run_everywhere(tmp_path, source, "(201, 199, true)\n")

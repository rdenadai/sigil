"""A worker that traps gives back what it has open in the system, also while its operations still run.

docs/examples/04-expert/21f-workers.sl
"""

from __future__ import annotations

import os
import resource
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, asan_binary, require_asan, run_limited
from tests.e2e.workers.programs import build, run, run_with_tsan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# 300 workers break a contract, one after the other. Half of them have an event loop.
OPEN = """import std.files.fs as fs
import std.files.gzip as gzip
import std.files.io as io
import std.network.net as net
import std.system.process as process
import std.data.sqlite as sqlite
import std.chrono.time as time

const FOLDER = 'FOLDER_NAME'

class Held:
    pub files: list[io.File] = []
    pub databases: list[sqlite.Database] = []
    pub open_work: list[sqlite.Transaction] = []
    pub listeners: list[net.TcpListener] = []

let held = Held()

fn positive(value: int64) -> int64:
    requires value > 0
    return value

fn open_files() -> Result[None, Error]:
    let file = try fs.create(`{FOLDER}/lost.txt`)
    held.files.append(file)
    try file.write('not finished')
    let packed = try gzip.create(`{FOLDER}/lost.gz`)
    held.files.append(packed)
    try packed.write('not finished')
    let database = try sqlite.open(`{FOLDER}/app.db`, wal=true)
    held.databases.append(database)
    let work = try database.begin()
    held.open_work.append(work)
    let _ = try work.execute('INSERT INTO seen VALUES (?)', [1])
    return Ok(None)

fn plain(value: int64) -> Result[int64, Error]:
    try open_files()
    return Ok(positive(value))

async fn with_loop(value: int64) -> Result[int64, Error]:
    held.listeners.append(try await net.listen('127.0.0.1', 0))
    let _ = try await process.start('sleep', ['100'], stdout=process.Stdio.Pipe)
    let waiting = spawn(time.sleep(time.seconds(100)))
    await time.sleep(time.milliseconds(1))
    let result = positive(value)
    cancel(waiting)
    return Ok(result)

fn start(turn: int32) -> Result[Worker[int64], WorkerError]:
    if turn % 2 == 0:
        return worker.spawn(plain, 0)
    return worker.spawn(with_loop, 0)

async fn main() -> Result[None, Error]:
    let database = try await sqlite.connect(`{FOLDER}/app.db`, wal=true, timeout=time.milliseconds(0))
    let _ = try await database.execute('CREATE TABLE seen (n INTEGER)')
    let trapped = 0
    for turn in 0..300:
        let ended = await worker.join(try start(turn))
        if `{ended}`.contains('Trapped, message: contract violated: requires value > 0'):
            trapped += 1
    print(trapped)
    # No worker keeps the lock of the file.
    print(try await database.execute('INSERT INTO seen VALUES (2)'))
    print(try await database.query('SELECT n FROM seen'))
    print(try await worker.join(try worker.spawn(with_loop, 7)))
    return Ok(None)
"""


def test_many_traps_leave_no_descriptor_and_no_lock(tmp_path: Path) -> None:
    result = run_limited(build(tmp_path, OPEN.replace("FOLDER_NAME", str(tmp_path))), resource.RLIMIT_NOFILE, 64)
    assert (result.returncode, result.stdout) == (0, "300\n1\n[{n: 2}]\n7\n"), result.stderr[-2000:]
    # As when a contract ends a program: what waits in a buffer is lost.
    assert (tmp_path / "lost.txt").read_bytes() == (tmp_path / "lost.gz").read_bytes() == b""


# Every kind of operation waits when the worker traps, and other threads go on with them: a sender, a child worker, a
# cancel, and the threads of libuv.
BUSY = """import std.files.io as io
import std.network.net as net
import std.system.process as process
import std.data.sqlite as sqlite
import std.chrono.time as time
from std.concurrent.worker import Receiver, Sender

const FOLDER = 'FOLDER_NAME'

record Job:
    turn: int32
    numbers: Receiver[int32]
    full: Sender[int32]

async fn soon(turn: int32) -> int32:
    await time.sleep(time.milliseconds(turn % 4))
    return turn

async fn take(numbers: Receiver[int32]) -> Result[None, WorkerError]:
    loop:
        if (try await worker.recv(numbers)) is None:
            return Ok(None)

async fn count(database: sqlite.AsyncDatabase) -> Result[None, Error]:
    let _ = try await database.query('WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) SELECT max(x) FROM n')
    return Ok(None)

async fn swap(port: int32) -> Result[None, Error]:
    let stream = try await net.connect('localhost', port)
    let block = try await io.read_bytes(`{FOLDER}/block`)
    loop:
        try await net.write(stream, block)

async fn use_all(job: Job) -> Result[None, Error]:
    let database = try await sqlite.connect(`{FOLDER}/{job.turn}.db`, wal=true)
    let first = spawn(count(database))
    let second = spawn(count(database))
    let server = try await net.listen('127.0.0.1', 0)
    let client = spawn(swap(net.port(server)))
    let accepted = spawn(net.accept(server))
    let child = try await process.start('sleep', ['100'], stdout=process.Stdio.Pipe)
    let ended = spawn(process.wait(child))
    let joined = spawn(worker.join(try worker.spawn(soon, job.turn)))
    let taken = spawn(take(job.numbers))
    let first_sent = spawn(worker.send(job.full, 1))
    let second_sent = spawn(worker.send(job.full, 2))
    let read = spawn(io.read_bytes(`{FOLDER}/large`))
    let written = spawn(io.write_text(`{FOLDER}/{job.turn}.txt`, 'text', atomic=true))
    let found = spawn(net.resolve('localhost'))
    await time.sleep(time.milliseconds(job.turn % 3))
    assert job.turn < 0
    return Ok(None)

async fn send_until_closed(out: Sender[int32]) -> None:
    let open = true
    loop open:
        match await worker.send(out, 1):
            Ok(_) => None
            Err(_) => open := false

async fn main() -> Result[None, Error]:
    let ends = 0
    for turn in 0..16:
        let (out, numbers) = try worker.channel[int32](4)
        let (full, unread) = try worker.channel[int32](1)
        let started = try worker.spawn(use_all, Job { turn: turn, numbers: numbers, full: full })
        let sending = spawn(send_until_closed(out))
        if turn % 4 == 3:
            await time.sleep(time.milliseconds(turn % 5))
            worker.cancel(started)
        let ended = `{await worker.join(started)}`
        if ended.contains('reason: Trapped') or ended.contains('reason: Cancelled'):
            ends += 1
        else:
            print(ended)
        cancel(sending)
    print(ends)
    return Ok(None)
"""


def test_a_trap_while_operations_run(tmp_path: Path) -> None:
    (tmp_path / "large").write_bytes(bytes(5_000_000))
    (tmp_path / "block").write_bytes(bytes(60_000))
    binary = build(tmp_path, BUSY.replace("FOLDER_NAME", str(tmp_path)))
    result = run(binary)
    assert (result.returncode, result.stdout) == (0, "16\n"), result.stderr
    require_asan()
    # The objects of a worker that trapped stay, so leaks say nothing here.
    checked = run(
        asan_binary(tmp_path, tmp_path / "build/program.ll"),
        environment={**os.environ, "ASAN_OPTIONS": "detect_leaks=0:halt_on_error=1:exitcode=99"},
    )
    assert (checked.returncode, checked.stdout) == (0, "16\n"), checked.stderr
    run_with_tsan(tmp_path, "16\n", stderr=None)

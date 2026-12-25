"""The arguments and the errors of the function that starts a worker.

Coverage programs: docs/examples/04-expert/21f-workers.sl and 21i-worker-pools.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.workers.programs import run_everywhere

pytestmark = [pytest.mark.e2e, E2E_SKIP]

ARGUMENTS = """import std.system.shared as shared
from std.system.shared import SharedBuffer
from std.concurrent.worker import Sender

let mark = '.'

fn seven() -> int32:
    return 7

fn repeat(text: string, times: int32 = 2, end: string = `{mark}{times}`) -> string:
    let whole = ''
    for _ in 0..times:
        whole := `{whole}{text}`
    return `{whole}{end}`

# Values of every size and kind, and one list in two places.
fn mix(flag: bool, z: complex, one: list[string], nothing: None, two: list[string], m: Matrix[float64], entry: Option[string]) -> string:
    one.append('new')
    return `{flag} {z} {two} {nothing} {m} {entry}`

fn pair[T](first: T, rest: list[T] = []) -> list[T]:
    return [first, ...rest]

# A tuple as one argument is not two arguments.
fn joined(both: tuple[int32, string]) -> string:
    return `{both}`

fn apart(number: int32, text: string) -> string:
    return `{number} {text}`

async fn count(out: Sender[int64], total: SharedBuffer, times: int32) -> int64:
    for _ in 0..times:
        shared.atomic_add_i64(total, 0, 1)
    let _ = await worker.send(out, int64(times))
    return shared.atomic_load_i64(total, 0)

async fn main() -> Result[None, WorkerError]:
    print(try await worker.join(try worker.spawn(seven)))
    print(try await worker.join(try worker.spawn(repeat, 'ha')))
    print(try await worker.join(try worker.spawn(repeat, end='!', text='ha')))
    print(try await worker.join(try worker.spawn(repeat, ...('ho', 3))))
    let names = ['ana']
    print(try await worker.join(try worker.spawn(mix, true, 2i, names, None, names, m![1.0, 2.5], entry='x')))
    print(names)
    print(try await worker.join(try worker.spawn(pair[string], 'a', [string(1), 'c'])))
    print(try await worker.join(try worker.spawn(pair[int64], 1)))
    print(try await worker.join(try worker.spawn(joined, (1, 'a'))))
    print(try await worker.join(try worker.spawn(apart, 1, 'a')))
    let (out, counts) = try worker.channel[int64](1)
    match shared.allocate(8):
        Ok(total) => print(try await worker.join(try worker.spawn(count, out, total, 5)))
        Err(error) => print(error.message)
    print(try await worker.recv(counts))
    return Ok(None)
"""


def test_an_entry_takes_arguments_as_a_call_does(tmp_path: Path) -> None:
    expected = (
        "7\nhaha.2\nhaha!\nhohoho.3\ntrue 0+2i [ana, new] None [1, 2.5] x\n[ana]\n[a, 1, c]\n[1]\n(1, a)\n1 a\n5\n5\n"
    )
    run_everywhere(tmp_path, ARGUMENTS, expected)


ERRORS = """import std.files.io as io
import std.chrono.time as time
import std.files.fs as fs
from std.files.io import IoError
from std.concurrent.worker import Receiver, Sender

record TooLong:
    limit: int32
    message: string

# An object that keeps the cause of its error. Neither crosses.
class Wrapped:
    pub message: string
    cause: Error

    pub fn new(self, message: string, cause: Error) -> None:
        self.message = message
        self.cause = cause

fn check(text: string, limit: int32 = 3) -> Result[string, Error]:
    if len(text) > int64(limit):
        return Err(TooLong { limit: limit, message: `{text} is longer than {limit}` })
    return Ok(`{text}!`)

async fn wrap(text: string) -> Result[None, Error]:
    await time.sleep(time.milliseconds(1))
    return match check(text):
        Ok(_) => Ok(None)
        Err(error) => Err(Wrapped(`wrapped: {error.message}`, error))

fn capacity(size: int32) -> Result[int32, WorkerError]:
    let _ = try worker.channel[int32](size)
    return Ok(size)

fn whole(path: string) -> Result[string, IoError]:
    return fs.read_text(path)

fn identity[T](value: T) -> T:
    return value

async fn endless(_: string) -> Result[None, Error]:
    loop:
        await time.sleep(time.milliseconds(1))

record Job:
    text: string
    answer: Sender[Result[string, WorkerError]]

async fn work(jobs: Receiver[Job], limit: int32) -> Result[None, Error]:
    loop:
        let job = try await worker.recv(jobs)
        if job is Job:
            try await worker.send(job.answer, worker.sendable(check(job.text, limit)))
        else:
            return Ok(None)

fn why(result: Result[None, WorkerError]) -> None:
    match result:
        Ok(_) => print('fine')
        Err(error) => print(error.reason)

async fn main() -> Result[None, Error]:
    for text in ['abc', 'abcd']:
        let started: Worker[string] = try worker.spawn(check, text)
        print(await worker.join(started))
        print(await worker.join(started))
        print(await worker.join(try worker.spawn(wrap, text)))
    print(await worker.join(try worker.spawn(capacity, 2)))
    print(await worker.join(try worker.spawn(capacity, 0)))
    print(match try await worker.join(try worker.spawn(whole, '/nowhere')):
        Ok(text) => text
        Err(error) => `{error.reason}`)
    let kept: Result[int32, WorkerError] = Ok(4)
    print(await worker.join(try worker.spawn(identity[Result[int32, WorkerError]], kept)))

    let stopped = try worker.spawn(endless, '')
    worker.cancel(stopped)
    why(await worker.join(stopped))
    # Nobody joins this one, so nobody takes its error.
    let _ = try worker.spawn(check, 'dropped')

    let (jobs, inbox) = try worker.channel[Job](4)
    let (answer, answers) = try worker.channel[Result[string, WorkerError]](4)
    let pool = try worker.spawn(work, inbox, limit=2)
    for text in ['ab', 'abc']:
        try await worker.send(jobs, Job { text: text, answer: answer })
        print(try await worker.recv(answers))
    worker.close(jobs)
    why(await worker.join(pool))
    let failed = await worker.join(try worker.spawn(check, 'the end'))
    print(try failed)
    return Ok(None)
"""


def test_an_ordinary_failure_is_an_error_of_the_join(tmp_path: Path) -> None:
    """Of an Error, only the message crosses. A WorkerError keeps its reason, and any other error stays as it is."""

    def failed(message: str, reason: str = "Failed") -> str:
        return f"Err(WorkerError {{ reason: {reason}, message: {message} }})\n"

    expected = (
        "Ok(abc!)\n" * 2
        + "Ok(None)\n"
        + failed("abcd is longer than 3") * 2
        + failed("wrapped: abcd is longer than 3")
        + "Ok(2)\n"
        + failed("channel: the capacity must be from 1 to 1048576", "InvalidArgument")
        + "NotFound\nOk(Ok(4))\nCancelled\nOk(ab!)\n"
        + failed("abc is longer than 2")
        + "fine\n"
    )
    run_everywhere(tmp_path, ERRORS, expected, status=1, stderr="error: the end is longer than 3\n")

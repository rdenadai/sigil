"""A `PipelineError` where a function returns an `Error`.

Coverage program: docs/examples/04-expert/26-iterators.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, require_libuv, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

CHANGED = "source mutated during iteration"
FAILED = f"Err(PipelineError {{ code: source_mutated, message: {CHANGED} }})\n"

# Changes the list that it reads, so the second pull fails.
BAD = """fn bad(values: list[string]) -> Iterator[string]:
    for value in values:
        yield value
        values.append('!')

"""


def test_loops_in_every_kind_of_function(tmp_path: Path) -> None:
    require_libuv()
    source = """import std.files.io as io
import std.chrono.time as time
from std.files.io import IoError

fn bad(values: list[string]) -> Iterator[string]:
    for value in values:
        yield value
        values.append('!')

record Wrong:
    message: string

class Shelf[T]:
    items: list[T]

    pub fn new(items: list[T]) -> None:
        self.items = items

    pub fn count(self, extra: T) -> Result[int32, Error]:
        let n = 0
        for i, _ in iter(self.items):
            n += 1
            if i == 0:
                self.items.append(extra)
        return Ok(n)

async fn sum(values: list[string]) -> Result[int64, Error]:
    let n: int64 = 0
    for value in bad(values):
        await time.sleep(time.milliseconds(1))
        n += value.len()
    return Ok(n)

effect Ask:
    fn ask(text: string) -> int32:
        ...

fn asks(values: list[string]) -> Result[int32, Error] & {Ask}:
    let n = 0
    for value in bad(values):
        n += perform Ask.ask(value)
    return Ok(n)

fn asks_first(values: list[string]) -> Result[int32, Error] & {Ask}:
    try:
        for value in bad(values):
            print(perform Ask.ask(value))
    catch error:
        print(`caught {error.message}`)
        return Err(Wrong { message: 'mine' })
    return Ok(1)

fn either(values: list[string]) -> Result[int32, Union[PipelineError, IoError]]:
    for value in bad(values):
        print(value)
    return Ok(1)

fn relay(values: list[string]) -> Iterator[int64]:
    for value in bad(values):
        yield value.len()

fn listed(values: list[string]) -> Result[list[int64], Error]:
    let count = lambda items: list[string] => relay(items) |> to_list()
    let more = [...(try count(['a']))]
    return Ok(more)

async fn main() -> Result[None, Error]:
    print(await sum(['ab']))
    print(Shelf([1]).count(2))
    print(Shelf(['a']).count('b'))
    let asked: Result[int32, Error] = handle asks(['a']):
        effect Ask.ask(text) => resume 5
    print(asked)
    let first: Result[int32, Error] = handle asks_first(['a']):
        effect Ask.ask(text) => resume 5
    print(first)
    print(either(['q']))
    print(listed(['q']))
    print(try await sum(['x']))
    return Ok(None)
"""
    expected = f"{FAILED * 4}5\ncaught {CHANGED}\nErr(Wrong {{ message: mine }})\nq\n{FAILED * 2}"
    run_with_asan(tmp_path, source, expected, exit_code=1)


def test_the_error_is_a_value(tmp_path: Path) -> None:
    source = f"""{BAD}fn first_two(values: list[string]) -> Result[string, Error]:
    let source = bad(values)
    let first = (try next(source)) ?? ''
    return Ok(`{{first}}{{(try next(source)) ?? ''}}`)

fn kind(error: Error) -> string:
    if error is PipelineError:
        return error.code
    return 'other'

fn main() -> Result[None, Error]:
    match first_two(['a']):
        Ok(text) => print(text)
        Err(error) => print(`{{kind(error)}}: {{error.message}}`)
    let source = bad(['a'])
    print(next(source))
    let kept: list[PipelineError] = []
    for _ in 0..2:
        match next(source):
            Err(error) => kept.append(error)
            Ok(_) => print('no error')
    print(kept.get(0) == kept.get(1))
    print(kept)
    try:
        for value in bad(['b']):
            print(value)
    catch (error: PipelineError):
        print(error.code)
    return Ok(None)
"""
    record = f"PipelineError {{ code: source_mutated, message: {CHANGED} }}"
    expected = f"source_mutated: {CHANGED}\nOk(a)\ntrue\n[{record}, {record}]\nb\nsource_mutated\n"
    run_with_asan(tmp_path, source, expected)


@pytest.mark.parametrize("error", ["Error", "PipelineError"])
def test_main_reports_the_error(tmp_path: Path, error: str) -> None:
    source = f"""{BAD}fn main() -> Result[None, {error}]:
    for value in bad(['a']):
        print(value)
    return Ok(None)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert (result.returncode, result.stdout) == (1, "a\n")
    code = "" if error == "Error" else " [source_mutated]"
    assert result.stderr == f"{'error' if error == 'Error' else 'pipeline error'}{code}: {CHANGED}\n"


def test_a_worker_sends_the_error(tmp_path: Path) -> None:
    require_libuv()
    source = f"""import std.concurrent.worker as worker

{BAD}fn count(text: string) -> Result[int32, PipelineError]:
    let total = 0
    for _ in bad([`{{text}}!`]):
        total += 1
    return Ok(total)

async fn main() -> Result[None, Error]:
    let started = try worker.spawn(count, 'a')
    print(try await worker.join(started))
    return Ok(None)
"""
    run_with_asan(tmp_path, source, FAILED)

"""`time.timeout` natively and under AddressSanitizer.

Coverage program: docs/examples/04-expert/21h-time-limits.sl.
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

IMPORTS = """import std.files.io as io
import std.network.net as net
import std.system.process as process
import std.chrono.time as time
import std.concurrent.worker as worker
from std.chrono.time import Duration, TimeoutError

async fn step(name: string, length: int64) -> string:
    try:
        await time.sleep(time.milliseconds(length))
        return `{name} done`
    finally:
        print(`{name} stops`)

async fn show(work: Task[Result[string, TimeoutError]]) -> None:
    match await work:
        Ok(text) => print(text)
        Err(error) => print(error.message)

"""


def test_the_limit_stops_the_work_and_not_the_caller(tmp_path: Path) -> None:
    source = f"""{IMPORTS}async fn steps() -> string:
    print(await step('one', 0))
    return await step('two', 100000)

async fn busy() -> int32:
    let start = time.monotonic()
    loop start.elapsed() < time.milliseconds(20):
        continue
    return 5

async fn main() -> Result[None, Error]:
    await show(time.timeout(step('early', 1), time.minutes(1)))
    await show(time.timeout(steps(), time.milliseconds(20)))
    # Work that never waits gives its result, however late it is.
    print(try await time.timeout(busy(), time.milliseconds(1)))
    # Only work that has ended already has a result at a limit of zero.
    await show(time.timeout(step('never', 0), time.seconds(0)))
    let ended = spawn(step('ended', 0))
    print(await ended)
    await show(time.timeout(ended, time.seconds(-1)))
    let running = spawn(step('running', 100000))
    await time.sleep(time.milliseconds(1))
    await show(time.timeout(running, time.seconds(0)))
    let _ = try await time.timeout(step('last', 100000), time.microseconds(1))
    return Ok(None)
"""
    expected = """early stops
early done
one stops
one done
two stops
no result after 20ms
5
no result after 0ns
ended stops
ended done
ended done
running stops
no result after 0ns
last stops
"""
    run_with_asan(tmp_path, source, expected, exit_code=1)


def test_a_cancelled_caller_or_work_ends_both(tmp_path: Path) -> None:
    source = f"""{IMPORTS}async fn caller(name: string, work: Task[string], limit: int64) -> None:
    try:
        await show(time.timeout(work, time.milliseconds(limit)))
        print(`{{name}} goes on`)
    finally:
        print(`{{name}} ends`)

async fn main() -> None:
    # Someone else still has the work, and it ends all the same.
    let held = step('held', 100000)
    let first = spawn(caller('first', held, 100000))
    await time.sleep(time.milliseconds(1))
    cancel(first)
    await time.sleep(time.milliseconds(1))
    let work = spawn(step('work', 100000))
    let second = spawn(caller('second', work, 100000))
    await time.sleep(time.milliseconds(1))
    cancel(work)
    await time.sleep(time.milliseconds(1))
    # Both in one step, and a caller that has not started.
    let both = spawn(step('both', 100000))
    let third = spawn(caller('third', both, 100000))
    await time.sleep(time.milliseconds(1))
    cancel(both)
    cancel(third)
    cancel(spawn(caller('fourth', step('unseen', 0), 100000)))
    await time.sleep(time.milliseconds(1))
    # The limit and the cancellation meet.
    for _ in 0..50:
        let racing = spawn(time.timeout(time.sleep(time.seconds(100)), time.milliseconds(1)))
        await time.sleep(time.milliseconds(1))
        cancel(racing)
"""
    expected = """first ends
held stops
work stops
second ends
"""
    # `both` and `third` stop in the order in which they were cancelled.
    run_with_asan(tmp_path, source, f"{expected}both stops\nthird ends\n")


def test_nested_limits_and_one_work_with_two(tmp_path: Path) -> None:
    source = f"""{IMPORTS}async fn nested(inner: int64, outer: int64) -> None:
    let limited = time.timeout(step('nested', 100000), time.milliseconds(inner))
    match await time.timeout(limited, time.milliseconds(outer)):
        Ok(Ok(text)) => print(text)
        Ok(Err(error)) => print(`inner: {{error.message}}`)
        Err(error) => print(`outer: {{error.message}}`)

async fn main() -> Result[None, Error]:
    await nested(5, 100000)
    await nested(100000, 5)
    let shared = spawn(step('shared', 10))
    let first = spawn(time.timeout(shared, time.minutes(1)))
    let second = spawn(time.timeout(shared, time.minutes(2)))
    print(`{{try await first}}, {{try await second}}, {{await shared}}`)
    return Ok(None)
"""
    expected = """nested stops
inner: no result after 5ms
nested stops
outer: no result after 5ms
shared stops
shared done, shared done, shared done
"""
    run_with_asan(tmp_path, source, expected)


def test_every_operation_that_waits_can_have_a_limit(tmp_path: Path) -> None:
    kept = tmp_path / "kept"
    source = f"""{IMPORTS}async fn brief[T](work: Task[T]) -> string:
    return match await time.timeout(work, time.milliseconds(10)):
        Ok(_) => 'in time'
        Err(_) => 'too late'

async fn main() -> Result[None, Error]:
    let server = try await net.listen('127.0.0.1', 0)
    print(`accept {{await brief(net.accept(server))}}`)
    let stream = try await net.connect('127.0.0.1', net.port(server))
    let client = try try await time.timeout(net.accept(server), time.minutes(1))
    print(`read {{await brief(net.read(client, 10))}}`)
    try await net.write(stream, [byte(65)])
    print((try try await time.timeout(net.read(client, 10), time.minutes(1))) ?? [])

    let (sender, receiver) = try worker.channel[string](1)
    print(`recv {{await brief(worker.recv(receiver))}}`)
    try await worker.send(sender, 'kept')
    print(`send {{await brief(worker.send(sender, 'dropped'))}}`)
    print((try try await time.timeout(worker.recv(receiver), time.minutes(1))) ?? 'none')
    print(`recv {{await brief(worker.recv(receiver))}}`)

    let child = try await process.start('/bin/cat', [], stdin=process.Stdio.Pipe)
    print(`wait {{await brief(process.wait(child))}}`)
    try process.kill(child, process.SIGKILL)
    print(process.success(try try await time.timeout(process.wait(child), time.minutes(1))))

    try try await time.timeout(io.write_text('{kept}', 'text'), time.minutes(1))
    print(try try await time.timeout(io.read_text('{kept}'), time.minutes(1)))
    return Ok(None)
"""
    expected = """accept too late
read too late
[65]
recv too late
send too late
kept
recv too late
wait too late
false
text
"""
    run_with_asan(tmp_path, source, expected)


def test_generics_methods_and_many_limits_at_once(tmp_path: Path) -> None:
    source = f"""{IMPORTS}class Limited[T]:
    limit: Duration

    fn new(limit: Duration) -> None:
        self.limit = limit

    pub async fn run(self, work: Task[T], otherwise: T) -> T:
        return match await time.timeout(work, self.limit):
            Ok(value) => value
            Err(_) => otherwise

async fn words(length: int64) -> list[string]:
    await time.sleep(time.milliseconds(length))
    return ['a', 'b']

async fn main() -> None:
    let limited = Limited[list[string]](time.milliseconds(20))
    print(await limited.run(words(0), []))
    print(await limited.run(words(100000), ['late']))
    let tasks: list[Task[Result[list[string], TimeoutError]]] = []
    for number in 0..1000:
        let ends = number % 2 == 0
        tasks.append(spawn(time.timeout(words(ends ? 1 : 100000), time.milliseconds(ends ? 100000 : 1))))
    let total = 0
    for task in tasks:
        match await task:
            Ok(items) => total += int32(items.len())
            Err(_) => total += 1000
    print(total)
"""
    run_with_asan(tmp_path, source, "[a, b]\n[late]\n501000\n")

"""`tasks.group` natively and under AddressSanitizer.

Coverage program: docs/examples/04-expert/21n-task-groups.sl.
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

IMPORTS = """import std.network.net as net
import std.system.process as process
import std.concurrent.tasks as tasks
import std.chrono.time as time
import std.concurrent.worker as worker

record Failed:
    message: string

async fn step(name: string, length: int64) -> string:
    try:
        await time.sleep(time.milliseconds(length))
        return `{name} done`
    finally:
        print(`{name} stops`)

async fn deep(length: int64) -> None:
    let _ = spawn(step('grandchild', length))
    print(await step('child', 0))

"""


def test_a_group_ends_with_the_tasks_of_its_tasks(tmp_path: Path) -> None:
    source = f"""{IMPORTS}async fn value() -> string:
    let _ = spawn(deep(20))
    return 'value'

async fn check(fails: bool, length: int64) -> Result[string, Error]:
    let _ = spawn(deep(length))
    print(await step('own', 10))
    if fails:
        return Err(Failed {{ message: `failed after {{length}}` }})
    return Ok('checked')

async fn wrapped[T](work: Task[T]) -> T:
    return await tasks.group(work)

async fn main() -> Result[None, Error]:
    print(await tasks.group(value()))
    print(try await wrapped(check(false, 20)))
    # An Err of the work cancels the others.
    match await wrapped(check(true, 100000)):
        Ok(text) => print(text)
        Err(error) => print(error.message)
    # So does a limit, also when the work has ended with a value.
    try await time.timeout(tasks.group(deep(1)), time.minutes(1))
    match await time.timeout(tasks.group(deep(100000)), time.milliseconds(20)):
        Ok(_) => print('no limit')
        Err(error) => print(error.message)
    print('end')
    return Ok(None)
"""
    children = "child stops\nchild done\n"
    expected = (
        f"{children}grandchild stops\nvalue\n"
        f"{children}own stops\nown done\ngrandchild stops\nchecked\n"
        f"{children}own stops\nown done\ngrandchild stops\nfailed after 100000\n"
        f"{children}grandchild stops\n"
        f"{children}grandchild stops\nno result after 20ms\nend\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_an_err_or_a_cancel_stops_every_kind_of_wait(tmp_path: Path) -> None:
    source = f"""{IMPORTS}async fn waits(server: net.TcpListener) -> Result[None, Error]:
    let client = try await net.connect('127.0.0.1', net.port(server))
    let _ = spawn(net.accept(server))
    let _ = spawn(net.accept(server))
    let _ = spawn(net.read(client, 10))
    let _ = spawn(process.run('sleep', ['100']))
    let _ = spawn(step('timer', 100000))
    let (sender, receiver) = try worker.channel[int64](1)
    let _ = spawn(worker.recv(receiver))
    await time.sleep(time.milliseconds(20))
    worker.close(sender)
    return Ok(None)

async fn failing(server: net.TcpListener) -> Result[None, Error]:
    try await waits(server)
    return Err(Failed {{ message: 'failed' }})

async fn long(server: net.TcpListener) -> Result[None, Error]:
    try await waits(server)
    let _ = await step('long', 100000)
    return Ok(None)

async fn main() -> Result[None, Error]:
    let start = time.monotonic()
    let server = try await net.listen('127.0.0.1', 0)
    match await tasks.group(failing(server)):
        Ok(_) => print('done')
        Err(error) => print(error.message)
    match await time.timeout(tasks.group(long(server)), time.milliseconds(200)):
        Ok(_) => print('done')
        Err(error) => print(error.message)
    print(start.elapsed() < time.seconds(50))
    return Ok(None)
"""
    run_with_asan(tmp_path, source, "timer stops\nfailed\nlong stops\ntimer stops\nno result after 200ms\ntrue\n")


def test_tasks_that_are_shared_with_the_outside(tmp_path: Path) -> None:
    source = f"""{IMPORTS}# It ends when main opens the gate, not after some time, so a slow machine changes nothing.
async fn held(name: string, gate: worker.Receiver[int64]) -> string:
    let _ = await worker.recv(gate)
    print(`{{name}} stops`)
    return `{{name}} done`

async fn outside(shared: Task[string]) -> string:
    return `outside: {{await shared}}`

async fn inside(shared: Task[string]) -> string:
    let _ = spawn(step('mine', 100000))
    return `inside: {{await shared}}`

async fn leave() -> Task[string]:
    return spawn(step('leaver', 5))

async fn unwinding() -> None:
    try:
        let _ = spawn(step('inner', 100000))
        await time.sleep(time.seconds(100))
    finally:
        # The scope is cancelled already, so this one never starts.
        let _ = spawn(step('late', 0))
        print('unwinding')

async fn elsewhere(gate: worker.Receiver[int64]) -> string:
    let _ = spawn(held('free', gate))
    return await step('running', 100000)

async fn main() -> Result[None, Error]:
    # The group stops to wait, and the Task of the outside goes on.
    let (open_shared, shared_gate) = try worker.channel[int64](1)
    let shared = spawn(held('shared', shared_gate))
    let other = spawn(outside(shared))
    await time.sleep(time.milliseconds(1))
    match await time.timeout(tasks.group(inside(shared)), time.milliseconds(10)):
        Ok(text) => print(text)
        Err(error) => print(error.message)
    worker.close(open_shared)
    print(await shared)
    print(await other)
    print(await await tasks.group(leave()))
    match await time.timeout(tasks.group(unwinding()), time.milliseconds(10)):
        Ok(_) => print('done')
        Err(error) => print(error.message)
    # Work that ran before is cancelled with the group, but its own Tasks are not of the group.
    let (open_free, free_gate) = try worker.channel[int64](1)
    let running = spawn(elsewhere(free_gate))
    await time.sleep(time.milliseconds(1))
    match await time.timeout(tasks.group(running), time.milliseconds(5)):
        Ok(text) => print(text)
        Err(error) => print(error.message)
    print('end')
    # Main waits for the Task that is still there.
    worker.close(open_free)
    return Ok(None)
"""
    expected = """mine stops
no result after 10ms
shared stops
shared done
outside: shared done
leaver stops
leaver done
unwinding
inner stops
no result after 10ms
running stops
no result after 5ms
end
free stops
"""
    run_with_asan(tmp_path, source, expected)


def test_groups_nest_and_mix_with_handle(tmp_path: Path) -> None:
    source = f"""{IMPORTS}effect Ask:
    fn get() -> int64:
        ...

fn need() -> int64 & {{Ask}}:
    return perform Ask.get() + 1

async fn inner() -> Result[string, string]:
    let _ = spawn(step('inner', 100000))
    await time.sleep(time.milliseconds(5))
    return Err('inner failed')

async fn outer() -> string:
    let _ = spawn(step('outer', 20))
    match await tasks.group(inner()):
        Ok(text) => print(text)
        Err(text) => print(text)
    return 'outer value'

async fn handles() -> int64:
    let _ = spawn(step('of the group', 20))
    let answer: int64 = handle need():
        effect Ask.get():
            let _ = spawn(step('of the handle', 5))
            let _ = spawn(tasks.group(outer()))
            return resume 41
    print('handled')
    return answer

async fn main() -> None:
    print(await tasks.group(outer()))
    print(await tasks.group(handles()))
"""
    expected = """inner stops
inner failed
outer stops
outer value
of the handle stops
inner stops
inner failed
of the group stops
outer stops
handled
42
"""
    run_with_asan(tmp_path, source, expected)


def test_ten_thousand_groups(tmp_path: Path) -> None:
    source = f"""{IMPORTS}async fn leaf(value: int64) -> int64:
    await time.sleep(time.milliseconds(value % 3))
    return value

async fn work(value: int64) -> Result[list[int64], string]:
    let one = spawn(leaf(value))
    let _ = spawn(leaf(value + 1))
    if value % 2 == 0:
        return Err(`even {{value}}`)
    return Ok([await one])

async fn main() -> None:
    let groups: list[Task[Result[list[int64], string]]] = []
    for index in 0..10000:
        groups.append(spawn(tasks.group(work(int64(index)))))
    let total: int64 = 0
    let failed: int64 = 0
    for running in groups:
        match await running:
            Ok(values) => total += values.get(0)
            Err(_) => failed += 1
    print(`{{total}} {{failed}}`)
"""
    run_with_asan(tmp_path, source, "25000000 5000\n")

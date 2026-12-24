"""Async Sigil programs on the Task executor, checked under AddressSanitizer.

Coverage program: docs/examples/04-expert/21a-async-tasks.sl.
"""

import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import (
    E2E_SKIP,
    asan_binary,
    compile_program,
    require_asan,
    run_asan_binary,
    run_program,
    run_with_asan,
)

pytestmark = [pytest.mark.e2e, E2E_SKIP]

TICK = "async fn tick() -> None:\n    return\n\n"


def test_spawned_tasks_run_in_fifo_order_and_cold_tasks_start_when_awaited(tmp_path: Path) -> None:
    source = TICK + (
        "async fn step(name: string, count: int32) -> string:\n"
        "    for i in 0..count:\n"
        "        print(`{name} {i}`)\n"
        "        await tick()\n"
        "    return `{name} done`\n\n"
        "async fn main() -> None:\n"
        "    let a = spawn(step('a', 2))\n"
        "    let b = spawn(step('b', 2))\n"
        "    let cold = step('cold', 1)\n"
        "    print('spawned')\n"
        "    print(await b)\n"
        "    print(await cold)\n"
        "    print(await a)\n"
    )
    expected = "spawned\na 0\nb 0\na 1\nb 1\nb done\ncold 0\ncold done\na done\n"
    run_with_asan(tmp_path, source, expected)


def test_cancel_before_start_and_while_waiting_runs_finally_and_releases_locals(tmp_path: Path) -> None:
    source = TICK + (
        "async fn slow(steps: int32) -> string:\n"
        "    for i in 0..steps:\n"
        "        await tick()\n"
        "    return 'slow done'\n\n"
        "async fn worker(name: string) -> string:\n"
        "    let note: string = `held {name}`\n"
        "    let items: list[string] = ['a', name]\n"
        "    try:\n"
        "        print(`start {name}`)\n"
        "        let value: string = await slow(10)\n"
        "        print(`after {value}`)\n"
        "        return value\n"
        "    finally:\n"
        "        print(`cleanup {name} {note} {len(items)}`)\n\n"
        "async fn main() -> None:\n"
        "    let cold = worker('cold')\n"
        "    cancel(cold)\n"
        "    let early = spawn(worker('early'))\n"
        "    cancel(early)\n"
        "    let waiting = spawn(worker('waiting'))\n"
        "    await tick()\n"
        "    await tick()\n"
        "    cancel(waiting)\n"
        "    cancel(waiting)\n"
        "    let done = spawn(worker('done'))\n"
        "    print(await done)\n"
        "    cancel(done)\n"
        "    print(await done)\n"
    )
    expected = (
        "start waiting\ncleanup waiting held waiting 2\n"
        "start done\nafter slow done\ncleanup done held done 2\nslow done\nslow done\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_cancel_reaches_an_awaited_task_that_nothing_else_holds(tmp_path: Path) -> None:
    source = TICK + (
        "async fn inner(name: string) -> int32:\n"
        "    try:\n"
        "        for i in 0..5:\n"
        "            print(`{name} {i}`)\n"
        "            await tick()\n"
        "        return 1\n"
        "    finally:\n"
        "        print(`{name} cleanup`)\n\n"
        "async fn outer(target: Task[int32]) -> int32:\n"
        "    return await target\n\n"
        "async fn alone() -> int32:\n"
        "    return await inner('alone')\n\n"
        "async fn main() -> None:\n"
        "    let first = spawn(alone())\n"
        "    await tick()\n"
        "    await tick()\n"
        "    cancel(first)\n"
        "    let shared = inner('shared')\n"
        "    let second = spawn(outer(shared))\n"
        "    await tick()\n"
        "    cancel(second)\n"
        "    print(await shared)\n"
    )
    expected = "alone 0\nalone 1\nalone cleanup\nshared 0\nshared 1\nshared 2\nshared 3\nshared 4\nshared cleanup\n1\n"
    run_with_asan(tmp_path, source, expected)


def test_a_task_handed_on_after_its_awaiter_is_cancelled_keeps_running(tmp_path: Path) -> None:
    source = (
        "async fn tick() -> None:\n"
        "    return\n"
        "\n"
        "async fn inner(name: string) -> int32:\n"
        "    try:\n"
        "        for i in 0..8:\n"
        "            print(`{name} {i}`)\n"
        "            await tick()\n"
        "        return 7\n"
        "    finally:\n"
        "        print(`{name} cleanup`)\n"
        "\n"
        "async fn outer(target: Task[int32]) -> int32:\n"
        "    return await target\n"
        "\n"
        "fn wrap(t: Task[int32]) -> list[Task[int32]]:\n"
        "    return [t]\n"
        "\n"
        "record Box:\n"
        "    t: Task[int32]\n"
        "\n"
        "async fn abandon(t: Task[int32]) -> None:\n"
        "    let w = spawn(outer(t))\n"
        "    await tick()\n"
        "    cancel(w)\n"
        "    await tick()\n"
        "    await tick()\n"
        "\n"
        "async fn main() -> None:\n"
        "    let c = inner('c')\n"
        "    await abandon(c)\n"
        "    let cs = wrap(c)\n"
        "    c := inner('c2')\n"
        "    let cx = cs.pop() ?? inner('none')\n"
        "    print(`c {await cx}`)\n"
        "    let e = inner('e')\n"
        "    await abandon(e)\n"
        "    let box = Box { t: e }\n"
        "    e := inner('e2')\n"
        "    print(`e {await box.t}`)\n"
        "    let f = inner('f')\n"
        "    await abandon(f)\n"
        "    let get: Callable[int32, Task[int32]] = lambda v: int32 -> Task[int32] => f\n"
        "    f := inner('f2')\n"
        "    print(`f {await get(0)}`)\n"
    )
    expected = "".join(f"{name} {i}\n" if i < 8 else f"{name} cleanup\n{name} 7\n" for name in "cef" for i in range(9))
    run_with_asan(tmp_path, source, expected)


def test_cancel_reaches_through_a_chain_of_awaits_and_spares_held_tasks(tmp_path: Path) -> None:
    source = (
        "async fn tick() -> None:\n"
        "    return\n"
        "\n"
        "async fn inner(name: string) -> int32:\n"
        "    try:\n"
        "        for i in 0..6:\n"
        "            print(`{name} {i}`)\n"
        "            await tick()\n"
        "        return 7\n"
        "    finally:\n"
        "        print(`{name} cleanup`)\n"
        "\n"
        "async fn outer(target: Task[int32]) -> int32:\n"
        "    return await target\n"
        "\n"
        "async fn later_await(t: Task[int32]) -> int32:\n"
        "    try:\n"
        "        await tick()\n"
        "        await tick()\n"
        "        await tick()\n"
        "        return await t\n"
        "    finally:\n"
        "        print('later cleanup')\n"
        "\n"
        "async fn middle(name: string) -> int32:\n"
        "    try:\n"
        "        return await inner(name)\n"
        "    finally:\n"
        "        print(`middle {name} cleanup`)\n"
        "\n"
        "async fn top(name: string) -> int32:\n"
        "    try:\n"
        "        return await middle(name)\n"
        "    finally:\n"
        "        print(`top {name} cleanup`)\n"
        "\n"
        "async fn main() -> None:\n"
        "    # Two awaiters one after the other, the handle held only by their envs.\n"
        "    let s = inner('s')\n"
        "    let a = spawn(outer(s))\n"
        "    let b = spawn(later_await(s))\n"
        "    s := inner('unused')\n"
        "    await tick()\n"
        "    cancel(a)\n"
        "    print(`b got {await b}`)\n"
        "    # Cancel the second awaiter before it awaits: nobody holds s2 any more.\n"
        "    let s2 = inner('s2')\n"
        "    let a2 = spawn(outer(s2))\n"
        "    let b2 = spawn(later_await(s2))\n"
        "    s2 := inner('unused2')\n"
        "    await tick()\n"
        "    cancel(a2)\n"
        "    cancel(b2)\n"
        "    await tick()\n"
        "    await tick()\n"
        "    print('--- chain')\n"
        "    let t = spawn(top('chain'))\n"
        "    await tick()\n"
        "    await tick()\n"
        "    cancel(t)\n"
        "    cancel(t)\n"
        "    await tick()\n"
        "    print('main end')\n"
    )
    # Cleanup runs from the cancelled Task inward: it does not wait for the Task it awaited.
    expected = (
        "s 0\ns 1\ns 2\ns 3\ns 4\ns 5\ns cleanup\nlater cleanup\nb got 7\ns2 0\nlater cleanup\ns2 cleanup\n"
        "--- chain\nchain 0\nchain 1\ntop chain cleanup\nmiddle chain cleanup\nmain end\nchain cleanup\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_managed_values_cross_await_and_come_back_as_results(tmp_path: Path) -> None:
    source = TICK + (
        "record Point:\n    x: int32\n    label: string\n\n"
        "class Counter:\n    count: int32\n\n"
        "    fn new(count: int32) -> None:\n        self.count = count\n\n"
        "    async fn bump(self, by: int32) -> int32:\n"
        "        await tick()\n"
        "        self.count := self.count + by\n"
        "        return self.count\n\n"
        "async fn text(n: int32) -> string:\n    await tick()\n    return `text {n}`\n\n"
        "async fn items(prefix: string) -> list[string]:\n    await tick()\n    return [prefix, `{prefix}!`]\n\n"
        "async fn point(label: string) -> Point:\n    await tick()\n    return Point { x: 7, label: label }\n\n"
        "async fn table() -> map[string, int32]:\n    await tick()\n    return {'a': 1}\n\n"
        "async fn maybe(flag: bool) -> Option[string]:\n"
        "    await tick()\n    if flag:\n        return 'yes'\n    return None\n\n"
        "async fn parse(text: string) -> Result[int32, string]:\n"
        "    await tick()\n    if text == 'bad':\n        return Err(`bad input {text}`)\n    return Ok(42)\n\n"
        "async fn pair() -> tuple[string, list[int32]]:\n    await tick()\n    return ('left', [1, 2])\n\n"
        "async fn holds(s: string, xs: list[string], p: Point, c: Counter) -> string:\n"
        "    await tick()\n    await tick()\n    return `{s} {len(xs)} {p.label} {c.count}`\n\n"
        "async fn main() -> None:\n"
        "    let s = await text(1)\n"
        "    print(await items('x'))\n"
        "    let p = await point('pt')\n"
        "    let c = Counter(3)\n"
        "    print(await c.bump(2))\n"
        "    print((await table()).get('a', 0))\n"
        "    print((await maybe(true)) ?? 'none')\n"
        "    print((await maybe(false)) ?? 'none')\n"
        "    match await parse('bad'):\n"
        "        Err(e) => print(e)\n"
        "        _ => print('ok')\n"
        "    print(await pair())\n"
        "    let kept = `kept {s}`\n"
        "    print(await holds(kept, ['q'], p, c))\n"
        "    print(kept)\n"
        "    let shared = spawn(text(9))\n"
        "    print(await shared)\n"
        "    print(await shared)\n"
    )
    expected = (
        "[x, x!]\n5\n1\nyes\nnone\nbad input bad\n(left, [1, 2])\nkept text 1 1 pt 5\nkept text 1\ntext 9\ntext 9\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_nested_tasks_and_task_values_in_collections(tmp_path: Path) -> None:
    source = TICK + (
        "async fn nested(depth: int32) -> int32:\n"
        "    if depth == 0:\n        return 1\n"
        "    let inner = spawn(nested(depth - 1))\n"
        "    return (await inner) + (await nested(depth - 1))\n\n"
        "async fn main() -> None:\n"
        "    print(await nested(4))\n"
        "    let base = 100\n"
        "    async fn add(x: int32) -> int32:\n        await tick()\n        return x + base\n"
        "    let tasks: list[Task[int32]] = []\n"
        "    for i in 0..4:\n        tasks.append(spawn(add(i)))\n"
        "    let total = 0\n"
        "    for t in tasks:\n        total += await t\n"
        "    print(total)\n"
    )
    run_with_asan(tmp_path, source, "16\n406\n")


def test_a_handle_joins_the_tasks_spawned_under_it(tmp_path: Path) -> None:
    source = TICK + (
        "effect Ask:\n    fn get() -> int32:\n        ...\n\n"
        "fn need() -> int32 & {Ask}:\n    return perform Ask.get() + 1\n\n"
        "async fn child(name: string, steps: int32) -> int32:\n"
        "    try:\n"
        "        for i in 0..steps:\n            await tick()\n"
        "        print(`child {name} done`)\n"
        "    finally:\n"
        "        print(`child {name} cleanup`)\n"
        "    return steps\n\n"
        "async fn joiner() -> int32:\n"
        "    try:\n"
        "        let r: int32 = handle need():\n"
        "            effect Ask.get():\n"
        "                let _ = spawn(child('scoped', 50))\n"
        "                return resume 1\n"
        "        print('joined')\n"
        "        return r\n"
        "    finally:\n"
        "        print('joiner cleanup')\n\n"
        "async fn main() -> None:\n"
        "    let r: int32 = handle need():\n"
        "        effect Ask.get():\n"
        "            let _ = spawn(child('in clause', 3))\n"
        "            return resume 10\n"
        "    print(`handled {r}`)\n"
        "    let j = spawn(joiner())\n"
        "    await tick()\n"
        "    await tick()\n"
        "    cancel(j)\n"
        "    let _ = spawn(child('free', 2))\n"
        "    print('main end')\n"
    )
    expected = (
        "child in clause done\nchild in clause cleanup\nhandled 11\n"
        "main end\nchild scoped cleanup\njoiner cleanup\nchild free done\nchild free cleanup\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_a_deadlock_aborts_with_the_runtime_message(tmp_path: Path) -> None:
    source = (
        "class Holder:\n    tasks: list[Task[int32]] = []\n\n    fn new() -> Holder:\n        return self\n\n"
        "async fn me(holder: Holder) -> int32:\n"
        "    for t in holder.tasks:\n        return await t\n"
        "    return 0\n\n"
        "async fn main() -> None:\n"
        "    let holder = Holder()\n"
        "    let t = me(holder)\n"
        "    holder.tasks.append(t)\n"
        "    print('before')\n"
        "    print(await t)\n"
    )
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert (result.stdout, result.stderr) == ("before\n", "deadlock: all tasks are waiting\n")


def test_async_main_returns_a_result_or_a_status(tmp_path: Path) -> None:
    failing = (
        "async fn check(mutate: bool) -> Result[int64, PipelineError]:\n"
        "    let values: list[int32] = [1, 2]\n"
        "    for value in iter(values):\n"
        "        if mutate:\n            values.append(3)\n"
        "    return Ok(len(values))\n\n"
        "async fn main() -> Result[None, PipelineError]:\n"
        "    print(try await check(false))\n"
        "    print(try await check(true))\n"
        "    print('unreachable')\n"
        "    return Ok(None)\n"
    )
    result = run_program(tmp_path, failing, capture_native_output=True)
    assert (result.returncode, result.stdout) == (1, "2\n")
    assert result.stderr == "pipeline error [source_mutated]: source mutated during iteration\n"

    status = run_program(
        tmp_path, "async fn code() -> int32:\n    return 7\n\nasync fn main() -> int32:\n    return await code()\n"
    )
    assert status.returncode == 7


def test_a_cancelled_main_prints_cancelled(tmp_path: Path) -> None:
    source = TICK + (
        "async fn victim() -> int32:\n    await tick()\n    await tick()\n    return 1\n\n"
        "async fn killer(target: Task[int32]) -> None:\n    cancel(target)\n\n"
        "async fn main() -> None:\n"
        "    let v = spawn(victim())\n"
        "    let _ = spawn(killer(v))\n"
        "    try:\n"
        "        print('waiting')\n"
        "        print(await v)\n"
        "    finally:\n"
        "        print('main cleanup')\n"
    )
    result = run_program(tmp_path, source, capture_native_output=True)
    assert (result.returncode, result.stdout, result.stderr) == (1, "waiting\nmain cleanup\n", "cancelled\n")


def test_async_test_blocks_run_on_the_executor(tmp_path: Path) -> None:
    program = tmp_path / "tasks_test.sl"
    program.write_text(
        TICK
        + "async fn square(value: int32) -> int32:\n    await tick()\n    return value * value\n\n"
        + "test 'awaits':\n    assert (await square(3)) == 9\n\n"
        + "test 'spawns':\n    let t = spawn(square(4))\n    assert (await t) == 16\n\n"
        + "test 'fails':\n    assert (await square(2)) == 5\n"
    )
    result = compile_program(program, tmp_path / "build", "--test")
    assert result.returncode == 1, result.stderr
    assert "test awaits ... ok" in result.stdout
    assert "test spawns ... ok" in result.stdout
    assert "test fails ... FAILED" in result.stdout


def test_an_async_method_awaits_itself_recursively(tmp_path: Path) -> None:
    source = (
        "class Node:\n    depth: int32\n\n"
        "    fn new(depth: int32) -> None:\n        self.depth = depth\n\n"
        "    async fn walk(self) -> int32:\n"
        "        if self.depth == 0:\n            return 0\n"
        "        let child = Node(self.depth - 1)\n"
        "        return 1 + (await child.walk())\n\n"
        "    async fn other(self) -> int32:\n        return await self.walk()\n\n"
        "async fn main() -> None:\n    print(await Node(3).walk())\n    print(await Node(2).other())\n"
    )
    run_with_asan(tmp_path, source, "3\n2\n")


def test_an_async_test_releases_its_root_task_under_asan(tmp_path: Path) -> None:
    require_asan()
    program = tmp_path / "tasks_test.sl"
    program.write_text(
        TICK
        + "async fn label(value: int32) -> string:\n    await tick()\n    return `v{value}`\n\n"
        + "test 'awaits':\n    assert (await label(3)) == 'v3'\n"
    )
    result = compile_program(program, tmp_path / "build", "--test")
    assert result.returncode == 0, result.stderr
    [program_ll] = (tmp_path / "build").rglob("tasks_test.test.ll")

    checked = run_asan_binary(asan_binary(tmp_path, program_ll), "0")
    assert checked.returncode == 0, checked.stderr


def test_a_synchronous_main_uses_tasks_without_libuv(tmp_path: Path) -> None:
    source = (
        "async fn fetch(name: string) -> string:\n    return `got {name}`\n\n"
        "fn main() -> None:\n"
        "    let cold = fetch('a')\n"
        "    cancel(cold)\n"
        "    let tasks: list[Task[string]] = [fetch('b'), fetch('c')]\n"
        "    print(len(tasks))\n"
    )
    run_with_asan(tmp_path, source, "2\n")
    linked = subprocess.run(["ldd", str(tmp_path / "build/program")], capture_output=True, text=True, check=False)
    assert linked.returncode == 0, linked.stderr
    assert "libuv" not in linked.stdout


def test_a_cancelled_main_unwinds_without_leaks(tmp_path: Path) -> None:
    source = TICK + (
        "async fn victim() -> string:\n    await tick()\n    await tick()\n    return `v{1}`\n\n"
        "async fn bystander(name: string) -> string:\n"
        "    try:\n        for i in 0..10:\n            await tick()\n        return name\n"
        "    finally:\n        print(`bystander {name} finally`)\n\n"
        "async fn killer(target: Task[string]) -> None:\n    cancel(target)\n\n"
        "async fn main() -> int32:\n"
        "    let items: list[string] = [`held{1}`, `x{2}`]\n"
        "    let b = spawn(bystander(`b{1}`))\n"
        "    let v = spawn(victim())\n"
        "    let _ = spawn(killer(v))\n"
        "    try:\n        print(await v)\n        return 0\n"
        "    finally:\n        print(`main finally {len(items)}`)\n"
    )
    run_with_asan(tmp_path, source, "main finally 2\nbystander b1 finally\n", exit_code=1)


def test_an_async_program_is_clean_under_asan_at_o3(tmp_path: Path) -> None:
    source = TICK + (
        "record Point:\n    x: int32\n    label: string\n\n"
        "async fn point(label: string) -> Point:\n    await tick()\n    return Point { x: 1, label: label }\n\n"
        "async fn worker(name: string) -> string:\n"
        "    let held: list[string] = [name, `{name}!`]\n"
        "    try:\n        await tick()\n        await tick()\n        return `{name} {len(held)}`\n"
        "    finally:\n        print(`cleanup {name}`)\n\n"
        "async fn main() -> None:\n"
        "    let a = spawn(worker('a'))\n"
        "    let b = spawn(worker('b'))\n"
        "    await tick()\n"
        "    cancel(b)\n"
        "    print(await a)\n"
        "    print((await point('p')).label)\n"
    )
    run_with_asan(tmp_path, source, "cleanup b\ncleanup a\na 2\np\n", optimize=True)


def test_deep_synchronous_recursion_fits_on_a_task_stack(tmp_path: Path) -> None:
    source = (
        "fn depth(n: int32) -> int32:\n    if n == 0:\n        return 0\n    return 1 + depth(n - 1)\n\n"
        "async fn deep(n: int32) -> int32:\n    return depth(n)\n\n"
        "async fn main() -> None:\n    let t = spawn(deep(5000))\n    print(await t)\n"
    )
    run_with_asan(tmp_path, source, "5000\n")


def test_a_task_holds_a_generator_across_await_and_cancel(tmp_path: Path) -> None:
    # Coverage programs: docs/examples/04-expert/21a-async-tasks.sl and 21b-generators.sl.
    # `yield` is rejected inside an async fn (E0326); a Task may still consume a generator.
    source = TICK + (
        "fn count(n: int32) -> Iterator[int32]:\n"
        "    try:\n        for i in 0..n:\n            yield i\n"
        "    finally:\n        print(`gen {n} cleanup`)\n\n"
        "async fn sum_slowly(n: int32) -> Result[int32, PipelineError]:\n"
        "    let total = 0\n"
        "    for v in count(n):\n        await tick()\n        total += v\n"
        "    return Ok(total)\n\n"
        "async fn main() -> Result[None, PipelineError]:\n"
        "    let a = spawn(sum_slowly(3))\n"
        "    let b = spawn(sum_slowly(4))\n"
        "    print(try await a)\n"
        "    print(try await b)\n"
        "    let c = spawn(sum_slowly(100))\n"
        "    await tick()\n"
        "    await tick()\n"
        "    cancel(c)\n"
        "    print(try to_list(count(2)))\n"
        "    return Ok(None)\n"
    )
    expected = "gen 3 cleanup\n3\ngen 4 cleanup\n6\ngen 2 cleanup\n[0, 1]\ngen 100 cleanup\n"
    run_with_asan(tmp_path, source, expected)


@E2E_SKIP
@pytest.mark.parametrize(
    "body",
    [
        "async fn work() -> int32:\n    return deep(1)\nasync fn main() -> None:\n    print(await work())\n",
        "fn work() -> Iterator[int32]:\n    yield deep(1)\n"
        "fn main() -> Result[None, PipelineError]:\n    for value in work():\n        print(value)\n    return Ok(None)\n",
    ],
    ids=["task", "generator"],
)
def test_stack_overflow_is_explained_before_the_process_dies(tmp_path: Path, body: str) -> None:
    result = run_program(tmp_path, "fn deep(n: int32) -> int32:\n    return 1 + deep(n + 1)\n" + body)

    assert result.returncode != 0
    assert result.stderr == "Runtime error: stack overflow in a Task, a generator or a worker\n"


def test_a_template_interpolation_awaits(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """async fn name(value: int32) -> string:
    return `n{value}`

async fn main() -> None:
    print(`{await name(1)}{await name(2)}!`)
""",
        "n1n2!\n",
    )


def test_a_union_holds_a_task(tmp_path: Path) -> None:
    source = """async fn one() -> int32:
    return 1

fn pick(flag: bool) -> Union[Task[int32], string]:
    if flag:
        return one()
    return 'text'

fn describe(value: Union[Task[int32], string]) -> string:
    return match value:
        task: Task[int32] => 'task'
        text: string => text

async fn main() -> None:
    let held: Union[Task[int32], string] = one()
    if held is Task[int32]:
        print(await held)
    held := pick(false)
    held := pick(true)
    for item in [held, pick(false), pick(true)]:
        print(describe(item))
"""
    run_with_asan(tmp_path, source, expected="1\ntask\ntext\ntask\n")

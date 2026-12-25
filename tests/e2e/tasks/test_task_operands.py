"""Every way to use a Task, on every expression that makes one.

Coverage program: docs/examples/04-expert/21-async-await.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

DECLARATIONS = """import std.files.io as io
import std.chrono.time as time
class Box:
    pub task: Task[string]
    fn new(task: Task[string]):
        self.task = task
    fn take(self) -> Task[string]:
        return self.task
async fn id(s: string) -> string:
    await time.sleep(time.milliseconds(0))
    return `{s}!`
async fn quick(s: string) -> string:
    return `{s}?`
fn maybe(n: int32) -> Option[Task[string]]:
    if n == 1:
        return id('m')
    return None
fn attempt(n: int32) -> Result[Task[string], string]:
    if n == 1:
        return Ok(id('t'))
    return Err(`e{n}`)
fn show(r: Result[string, string]) -> string:
    return match r:
        Ok(s) => s
        Err(_) => 'error'
effect Ask:
    fn ask(s: string) -> string:
        ...
fn chosen(n: int32) -> Task[string] & {Ask}:
    let held = quick('held')
    return match n:
        1 => id(perform Ask.ask('x'))
        _ => held
fn started(n: int32) -> Task[string] & {Ask}:
    let held = quick('held')
    cancel(match n:
        1 => quick(perform Ask.ask('c'))
        _ => id('c')
    )
    let started = match n:
        1 => id(perform Ask.ask('y'))
        _ => held
    let last = perform Ask.ask('z')
    return started
fn handled(n: int32) -> Task[string]:
    return handle chosen(n):
        effect Ask.ask(s) => resume `{s}{n}`
fn begun(n: int32) -> Task[string]:
    return handle started(n):
        effect Ask.ask(s) => resume `{s}{n}`
async fn join(t: Task[string]) -> string:
    return await t
fn pass(t: Task[string]) -> Task[string]:
    return t
"""

# What each cell can use.
LOCALS = """    let held = quick('held')
    let text = 'x'
    let box = Box(id('box'))
    let make: Callable[int32, Task[string]] = lambda v => id('v')
    let choose: Callable[int32, Task[string]] = lambda v => match v:
        1 => id('w')
        _ => held
"""


def match(one: str, other: str) -> str:
    return f"""match n:
            1 => {one}
            _ => {other}
        """


# The expression, and what its Task gives for 1 and for 2.
PRODUCERS = {
    "match": (match("id('a')", "quick('b')"), ("a!", "b?")),
    "match borrowed": (match("held", "box.task"), ("held?", "box!")),
    "match mixed": (match("held", "id('c')"), ("held?", "c!")),
    "match subject": (
        """match (await quick('q')) == 'q?' ? n : 0:
            1 => box.take()
            _ => held
        """,
        ("box!", "held?"),
    ),
    "match nested": (
        """match n:
            1 => match text:
                'x' => id('n')
                _ => held
            _ => quick('o')
        """,
        ("n!", "o?"),
    ),
    "ternary": ("n == 1 ? id('a') : held", ("a!", "held?")),
    "ternary match": ("n == 1 ? (" + match("id('d')", "held") + ") : quick('e')", ("d!", "e?")),
    "match ternary": (match("text == 'x' ? id('f') : held", "n == 2 ? held : id('g')"), ("f!", "held?")),
    "coalesce": ("maybe(n) ?? id('h')", ("m!", "h!")),
    "coalesce held": ("maybe(n) ?? held", ("m!", "held?")),
    "coalesce match": ("maybe(n) ?? (" + match("id('i')", "held") + ")", ("m!", "held?")),
    "try": ("try attempt(1)", ("t!", "t!")),
    "try match": ("try (" + match("attempt(1)", "attempt(n)") + ")", ("t!", "error")),
    "closure": ("make(n)", ("v!", "v!")),
    "closure match": ("choose(n)", ("w!", "held?")),
    "call": ("pass(id('j'))", ("j!", "j!")),
    "call match": ("pass(" + match("id('k')", "held") + ")", ("k!", "held?")),
    "method": ("Box(id('l')).take()", ("l!", "l!")),
    "field": ("Box(id('l')).task", ("l!", "l!")),
    "effect": ("handled(n)", ("x1!", "held?")),
    "effect cancel": ("begun(n)", ("y1!", "held?")),
    "effect match": (match("handled(1)", "held"), ("x1!", "held?")),
    "list": ("[id('u'), held].get(0)", ("u!", "u!")),
}
# The statements, and what they print when the Task gives {0}.
CONSUMERS = {
    "let": (
        """let r = await ({e})
print(r)""",
        "{0}\n",
    ),
    "return": ("return Ok(await ({e}))", ""),
    "print": ("print(await ({e}))", "{0}\n"),
    "discard": ("let _ = await ({e})", ""),
    "statement": ("await ({e})", ""),
    "loop": (
        """for i in 0..2:
    let r = await ({e})
    print(r)""",
        "{0}\n{0}\n",
    ),
    "argument": ("print(await join({e}))", "{0}\n"),
    "list": (
        """let ts = [{e}]
print(await ts.get(0))""",
        "{0}\n",
    ),
    "tuple": (
        """let (t, k) = ({e}, 1)
print(await t)""",
        "{0}\n",
    ),
    "class": (
        """let b = Box({e})
print(await b.task)""",
        "{0}\n",
    ),
    "spawn": (
        """let t = spawn({e})
print(await t)""",
        "{0}\n",
    ),
    "spawn await": ("print(await spawn({e}))", "{0}\n"),
    "spawn drop": ("let _ = spawn({e})", ""),
    "cancel": ("cancel({e})", ""),
    "match on": (
        """match await ({e}):
    '' => print('empty')
    _ => print('text')""",
        "text\n",
    ),
    "bind": (
        """let t = ({e})
print(await t)
print(await t)""",
        "{0}\n{0}\n",
    ),
    "assign": (
        """let t = held
t := ({e})
print(await t)""",
        "{0}\n",
    ),
    "closure": (
        """let f: Callable[int32, Task[string]] = lambda v => ({e})
print(await f(1))""",
        "{0}\n",
    ),
    "pipe": ("print(await (({e}) |> join))", "{0}\n"),
    "compare": ("print((await ({e})) != (await quick('other')))", "true\n"),
}
# A defect belongs to a consumer or to a producer, so each of them has a cell; the whole table takes minutes.
CELLS = [
    (consumer, producer)
    for consumer in CONSUMERS
    for producer in PRODUCERS
    if consumer == "let" or producer in {"match mixed", "coalesce"}
]


def test_each_consumer_releases_the_task_of_each_producer_once(tmp_path: Path) -> None:
    source, main, expected = DECLARATIONS, "async fn main() -> None:\n", ""
    for index, (consumer, producer) in enumerate(CELLS):
        expression, results = PRODUCERS[producer]
        statements, printed = CONSUMERS[consumer]
        body = statements.replace("\n", "\n    ").replace("{e}", expression)
        source += f"async fn cell{index}(n: int32) -> Result[string, string]:\n{LOCALS}    {body}\n"
        if consumer != "return":
            source += "    return Ok('')\n"
        source += f"async fn run{index}() -> None:\n"
        main += f"    await run{index}()\n"
        for n, result in enumerate(results, start=1):
            source += f"    print(`{consumer} of {producer}, {n}: {{show(await cell{index}({n}))}}`)\n"
            expected += "" if result == "error" else printed.format(result)
            returned = result if consumer == "return" or result == "error" else ""
            expected += f"{consumer} of {producer}, {n}: {returned}\n"
    run_with_asan(tmp_path, source + main, expected)

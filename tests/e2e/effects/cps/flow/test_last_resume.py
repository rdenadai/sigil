"""The only `resume` of a path, as its last step, continues the computation itself: its `finally` runs once."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

EFFECT = """effect Ask:
    fn ask(x: int32) -> int32:
        ...

"""

ASKS = (
    EFFECT
    + """fn asks(name: string) -> int32 & {Ask}:
    let held = [name]
    try:
        held.append(`{perform Ask.ask(1)}`)
        held.append(`{perform Ask.ask(2)}`)
        return int32(held.len())
    finally:
        print(`closed {held}`)

"""
)


def test_a_single_resume_runs_the_finally_once(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl
    run_with_asan(
        tmp_path,
        EFFECT
        + """fn asks() -> int32 & {Ask}:
    try:
        return perform Ask.ask(0)
    finally:
        print('closed')

fn main() -> None:
    let answer: int32 = handle asks():
        effect Ask.ask(x) => resume 5
    print(answer)
""",
        "closed\n5\n",
    )


@pytest.mark.parametrize(
    ("clause", "printed"),
    [
        ("            return resume x", ["1, 2"]),
        (
            """            match x:
                1 => print('one')
                _ => print('more')
            return match x:
                1 => resume 10
                _ => resume 20""",
            ["one", "more", "10, 20"],
        ),
        ("            return x > 1 ? (resume 7) : resume 8", ["8, 7"]),
        (
            """            if x == 1:
                return resume x
            return abort -1""",
            ["1"],
        ),
        ("            return 7", [""]),
        (
            """            let name: string = `own {x}`
            fn next() -> int32:
                print(name)
                return x + 1
            return resume next()""",
            ["own 1", "own 2", "2, 3"],
        ),
        # Each of these leaves the original, which runs the `finally` too.
        ("            let r = resume x\n            return r", ["1, 2"] * 3),
        (
            """            if x == 1:
                return resume x
            let a = resume 1
            return resume 2""",
            ["1, 1", "1, 1, 2", "1, 1, 2"],
        ),
        (
            "            return resume (resume x)",
            ["1, 2", "1, 2, 3", "1, 2, 3", "1, 2, 3, 4, 2", *["1, 2, 3, 4, 2, 6"] * 3],
        ),
        ("            loop true:\n                return resume x\n            return 0", ["1, 2"] * 3),
        (
            """            try:
                return resume x
            finally:
                print(`clause {x}`)""",
            ["1, 2", "clause 2", "1, 2", "clause 1", "1, 2"],
        ),
    ],
)
def test_the_place_of_a_resume_decides(tmp_path: Path, clause: str, printed: list[str]) -> None:
    # docs/examples/04-expert/20-effects.sl: `printed` has the numbers of each `closed` line, and the other lines.
    lines = [
        f"closed [{', '.join(filter(None, ('n', line)))}]" if not line or line[0].isdigit() else line
        for line in printed
    ]
    run_with_asan(
        tmp_path,
        ASKS
        + f"""fn main() -> None:
    let end: int32 = handle asks('n'):
        effect Ask.ask(x):
{clause}
    print('end')
""",
        "\n".join([*lines, "end", ""]),
    )


def test_a_last_resume_in_other_computations(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: a forwarded operation, recursion, a generic function, a constructor and an
    # error that a `catch` of the clause takes before it resumes.
    run_with_asan(
        tmp_path,
        ASKS
        + """effect Out:
    fn note(x: string) -> int32:
        ...

fn passes(name: string) -> int32 & {Out}:
    return handle asks(name):
        effect Ask.ask(x) => resume perform Out.note(`{name}{x}`)

fn deep(n: int32) -> int32 & {Ask}:
    if n == 0:
        return 0
    try:
        return perform Ask.ask(n) + deep(n - 1)
    finally:
        print(`deep {n}`)

fn generic[T](value: T) -> T & {Ask}:
    let kept: list[T] = [value]
    try:
        for i in 0..perform Ask.ask(1):
            kept.append(value)
        return kept.get(perform Ask.ask(1))
    finally:
        print(`closed {kept}`)

class Door:
    name: string
    fn new(name: string) -> Self & {Ask}:
        self.name = name
        try:
            print(perform Ask.ask(3))
        finally:
            print(`built {name}`)

fn result(name: string) -> Result[int32, string] & {Ask}:
    try:
        let n = perform Ask.ask(1)
        return n > 1 ? Err(`big {n}`) : Ok(n)
    finally:
        print(`result {name}`)

fn low(x: int32) -> Result[int32, string]:
    return Err(`no {x}`)

fn main() -> None:
    print(handle passes('p'):
        effect Out.note(x) => resume int32(x.len()))
    print(handle passes('q'):
        effect Out.note(x):
            let first = resume 1
            return first)
    print(handle deep(3):
        effect Ask.ask(x) => resume x)
    print(handle generic('a'):
        effect Ask.ask(x) => resume x)
    print(handle generic(1.5):
        effect Ask.ask(x) => resume x)
    let door: Door = handle Door('d'):
        effect Ask.ask(x) => resume x
    print(door.name)
    let end: Result[int32, string] = handle result('r'):
        effect Ask.ask(x):
            try:
                return resume (try low(x))
            catch error:
                return resume 5
    print(end)
""",
        """closed [p, 2, 2]
3
closed [q, 1, 1]
closed [q, 1, 1]
closed [q, 1, 1]
3
deep 1
deep 2
deep 3
6
closed [a, a]
a
closed [1.5, 1.5]
1.5
3
built d
d
result r
Err(big 5)
""",
    )


def test_a_last_resume_in_a_task(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: the Tasks that the clauses start are joined after the computation.
    run_with_asan(
        tmp_path,
        """from std.chrono.time import milliseconds, sleep

"""
        + ASKS
        + """async fn child(name: string, wait: int64) -> None:
    try:
        await sleep(milliseconds(wait))
        print(`child {name} done`)
    finally:
        print(`child {name} closed`)

async fn run(name: string, wait: int64) -> int32:
    let total: int32 = handle asks(name):
        effect Ask.ask(x):
            let _ = spawn(child(`{name}{x}`, wait * int64(x)))
            return resume x
    print(`run {name} {total}`)
    return total

async fn main() -> None:
    print(await run('a', 20))
    let late = spawn(run('b', 20000))
    await sleep(milliseconds(1))
    cancel(late)
    print('end')
""",
        """closed [a, 1, 2]
child a1 done
child a1 closed
child a2 done
child a2 closed
run a 3
3
closed [b, 1, 2]
end
child b2 closed
child b1 closed
""",
    )

"""When `decreases` of a function is checked, for docs/examples/04-expert/30c-recursion-contracts.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

ASK = "effect Ask:\n    fn ask() -> int32:\n        ...\n\n"


def run(tmp_path: Path, source: str, *, optimize: bool = False) -> tuple[int, list[str], list[str]]:
    result = run_program(tmp_path, source, capture_native_output=True, optimize=optimize)
    return result.returncode, result.stdout.split(), result.stderr.splitlines()


@pytest.mark.parametrize("optimize", [False, True])
@pytest.mark.parametrize("effect", [False, True])
def test_each_call_makes_the_value_smaller(tmp_path: Path, optimize: bool, effect: bool) -> None:
    step = "perform Ask.ask()" if effect else "1"
    source = f"""{ASK if effect else ""}fn walk(n: int32, by: int32) -> int32{" & {Ask}" if effect else ""}:
    requires n < 9
    ensures result >= 0
    decreases n
    print(n)
    return n == 0 ? 0 : {step} + walk(n - by, by)

fn main() -> None:
    {"handle use():" if effect else "use()"}
{"        effect Ask.ask() => resume 1" if effect else ""}

fn use() -> None{" & {Ask}" if effect else ""}:
    print(walk(2, 1))
    print(walk(4, 0))
"""
    code, printed, errors = run(tmp_path, source, optimize=optimize)
    lines = source.splitlines()
    at = next(index for index, line in enumerate(lines, start=1) if "walk(n - by, by)" in line)
    assert (code, printed) == (-6, ["2", "1", "0", "2", "4"])
    assert errors == [
        "contract violated: decreases n: the value did not get smaller",
        f"  --> program.sl:{lines.index('    decreases n') + 1}:5",
        f"  caller: program.sl:{at}:{lines[at - 1].index('walk(') + 1}",
        "  blame: function",
    ]


def test_what_a_clause_requires_comes_before_the_value(tmp_path: Path) -> None:
    source = """fn f(n: int32) -> int32:
    requires n != 3
    decreases 100 // (n - 3)
    let three = 3
    return f(three)

fn main() -> None:
    print(f(4))
"""
    code, _, errors = run(tmp_path, source)
    assert (code, errors[0]) == (-6, "contract violated: requires n != 3")
    assert run(tmp_path, source.replace("    requires n != 3\n", ""))[2] == [
        "Runtime error: division by zero",
        "  --> program.sl:2:19",
        "inside contract: decreases 100 // (n - 3)",
        "  --> program.sl:2:5",
    ]


def test_a_negative_value_stops_also_the_first_call(tmp_path: Path) -> None:
    source = """fn f(n: int32) -> int32:
    decreases n
    return n == 0 ? 0 : f(n - 1)

fn main() -> None:
    print(f(-1))
"""
    assert run(tmp_path, source) == (
        -6,
        [],
        ["contract violated: decreases n: the value is negative", "  --> program.sl:2:5", "  blame: function"],
    )


def test_functions_that_call_each_other_compare_their_values(tmp_path: Path) -> None:
    source = """fn ping(n: int32) -> int32:
    decreases 2 * n + 1
    return pong(n)

fn pong(n: int32) -> int32:
    decreases 2 * n
    return n == 0 ? 7 : n == 4 ? ping(n) : ping(n - 1)

fn main() -> None:
    print(ping(3))
    print(pong(4))
"""
    code, printed, errors = run(tmp_path, source)
    assert (code, printed) == (-6, ["7"])
    assert errors[0] == "contract violated: decreases 2 * n + 1: the value did not get smaller"
    assert errors[2] == "  caller: program.sl:7:34"


def test_another_call_at_the_same_time_has_its_own_value(tmp_path: Path) -> None:
    source = """async fn later(n: int32) -> int32:
    decreases n
    return n == 0 ? 0 : 1 + await later(n - 1)

fn count(n: int32) -> Iterator[int32]:
    decreases n
    yield n
    if n > 0:
        for x in count(n - 1):
            yield x

fn total() -> Result[int32, PipelineError]:
    let sum = 0
    for x in count(3):
        for y in count(5):
            sum += x * y
    return Ok(sum)

async fn main() -> None:
    let slow = later(2)
    let fast = later(6)
    print((await slow) + (await fast))
    print(match total():
        Ok(n) => n
        Err(_) => 0)
"""
    assert run(tmp_path, source) == (0, ["8", "90"], [])


@pytest.mark.parametrize("optimize", [False, True])
def test_the_arguments_of_a_recursion_are_released(tmp_path: Path, optimize: bool) -> None:
    source = """fn join(parts: list[string], at: int64, text: string = '') -> string:
    requires 0 <= at <= len(parts)
    ensures result.len() >= text.len()
    decreases len(parts) - at
    if at == len(parts):
        return text
    return join(parts, at + 1, text=`{text}{parts.get(at)};`)

fn first[T](items: list[T], n: int32) -> list[T]:
    decreases n
    return n == 0 ? items : first([...items, ...items], n - 1)

fn main() -> None:
    print(join(['a', 'b', 'c'], 0))
    print(first(['x'], 2))
"""
    run_with_asan(tmp_path, source, "a;b;c;\n[x, x, x, x]\n", optimize=optimize)


@pytest.mark.parametrize("optimize", [False, True])
def test_a_member_with_the_name_of_the_function_is_another_call(tmp_path: Path, optimize: bool) -> None:
    source = """import std.system.env as env

class Tree:
    pub fn total(self, n: int32) -> int32:
        return n + 1
    pub fn maybe(self, n: int32) -> int32:
        return n

fn get(names: map[int32, int32], key: int32) -> int32:
    decreases key
    return key < 1 ? names.get(key, 0) : get(names, key - 1)

fn total(tree: Tree, n: int32) -> int32:
    decreases n
    return n < 1 ? tree.total(50) : total(tree, n - 1)

fn maybe(names: Option[Tree], n: int32) -> int32:
    decreases n
    return n < 1 ? (names?.maybe(9) ?? 0) : maybe(names, n - 1)

fn main() -> None:
    let n = 3 + int32(env.args().len())
    print(get({0: 7}, n))
    print(total(Tree(), n))
    print(maybe(Tree(), n))
"""
    assert run(tmp_path, source, optimize=optimize) == (0, ["7", "51", "9"], [])


@pytest.mark.parametrize("optimize", [False, True])
def test_a_lambda_starts_a_recursion_of_its_own(tmp_path: Path, optimize: bool) -> None:
    source = """import std.system.env as env

fn run(n: int32, made: list[Callable[int32, int32]]) -> int32:
    decreases n
    if n < 1:
        return 0
    made.append(lambda x => run(x, []))
    return 1 + run(n - 1, made)

fn main() -> None:
    let n = 3 + int32(env.args().len())
    let made: list[Callable[int32, int32]] = []
    print(run(n, made))
    for later in made:
        print(later(n + 6))
"""
    assert run(tmp_path, source, optimize=optimize) == (0, ["3", "9", "9", "9"], [])


@pytest.mark.parametrize(
    ("header", "body"),
    [
        ("async fn later(n: int32) -> int32:", "return n < 1 ? 0 : await later(n - 1)"),
        (
            "fn later(n: int32) -> Iterator[int32]:",
            "yield n\n    if n > 0:\n        for x in later(n - 1):\n            yield x",
        ),
    ],
)
def test_deferred_calls_check_the_measure_before_the_body_runs(tmp_path: Path, header: str, body: str) -> None:
    source = f"""{header}
    decreases n
    {body}

fn main() -> None:
    let _ = later(-1)
    print('not reached')
"""
    assert run(tmp_path, source) == (
        -6,
        [],
        ["contract violated: decreases n: the value is negative", "  --> program.sl:2:5", "  blame: function"],
    )


def test_local_function_carries_the_enclosing_measure(tmp_path: Path) -> None:
    source = """fn outer(n: int32) -> int32:
    decreases n
    fn inner(k: int32) -> int32:
        return n > 0 ? outer(n - k) : 0
    return inner(0)

fn main() -> None:
    print(outer(1))
"""
    code, output, errors = run(tmp_path, source)
    assert (code, output) == (-6, [])
    assert errors[0] == "contract violated: decreases n: the value did not get smaller"
    assert errors[2] == "  caller: program.sl:4:24"

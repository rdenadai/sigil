"""When the contract of a loop is checked, for docs/examples/04-expert/30b-loop-contracts.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def run(tmp_path: Path, source: str, *, optimize: bool = False) -> tuple[int, list[str], list[str]]:
    result = run_program(tmp_path, source, capture_native_output=True, optimize=optimize)
    return result.returncode, result.stdout.split(), result.stderr.splitlines()


def broken(clause: str, line: int) -> list[str]:
    return [f"contract violated: {clause}", f"  --> program.sl:{line}:9", "  blame: loop"]


@pytest.mark.parametrize("optimize", [False, True])
def test_an_invariant_is_checked_before_each_test(tmp_path: Path, optimize: bool) -> None:
    source = """\
fn count(n: int32, limit: int32) -> None:
    let i = 0
    loop i < n:
        invariant i <= limit, 'too far'
        if i == 1:
            i += 1
            continue
        i += 1
        print(i)

fn main() -> None:
    count(0, 0)
    count(3, 3)
    count(3, 2)
"""
    # The last check comes after the last iteration, before the test that ends the loop.
    clause = "invariant i <= limit: too far"
    assert run(tmp_path, source, optimize=optimize) == (-6, ["1", "3", "1", "3"], broken(clause, 4))


def test_an_invariant_is_not_checked_when_the_body_leaves(tmp_path: Path) -> None:
    source = """\
fn leave(how: int32) -> Result[int32, string]:
    let i = 0
    loop:
        invariant i == 0
        i := 7
        if how == 0:
            break
        else if how == 1:
            return Ok(i)
        let failed: Result[int32, string] = Err('no')
        try failed
    return Ok(i + 1)

fn main() -> None:
    print(leave(0))
    print(leave(1))
    print(leave(2))
"""
    assert run(tmp_path, source) == (0, ["Ok(8)", "Ok(7)", "Err(no)"], [])


def test_continue_checks_after_finally(tmp_path: Path) -> None:
    source = """\
fn main() -> None:
    let i = 0
    loop i < 3:
        invariant i != 2
        try:
            print(i)
            continue
        finally:
            i += 1
"""
    assert run(tmp_path, source) == (-6, ["0", "1"], broken("invariant i != 2", 4))


@pytest.mark.parametrize(
    ("step", "printed", "reason"),
    [
        ("i -= 0", ["3"], "the value did not get smaller"),
        ("i -= 2", ["3", "1"], "the value is negative"),
        ("i -= 1", ["3", "2", "1", "0"], "the value is negative"),
    ],
)
def test_decreases_is_checked(tmp_path: Path, step: str, printed: list[str], reason: str) -> None:
    source = f"""\
fn main() -> None:
    let i = 3
    loop:
        decreases i
        print(i)
        {step}
"""
    assert run(tmp_path, source) == (-6, printed, broken(f"decreases i: {reason}", 4))


def test_decreases_runs_only_when_an_iteration_starts_or_ends(tmp_path: Path) -> None:
    # `12 // n` stops for 0, and the first loop has no iteration. The last value can be negative.
    source = """\
fn main() -> None:
    let n = int32('0')
    loop n > 0:
        decreases 12 // n
        n -= 1
    n := 3
    loop n > 0:
        decreases n
        n -= 2
    print(n)
"""
    assert run(tmp_path, source) == (0, ["-1"], [])


RANGES = {
    "up": ("0..3", [0, 1, 2, 3]),
    "up-inclusive": ("0..=3", [0, 1, 2, 3, 4]),
    "down": ("3..0", [3, 2, 1, 0]),
    "down-inclusive": ("3..=0", [3, 2, 1, 0, -1]),
    "empty": ("5..5", [5]),
    "step": ("range(0, 5, 2)", [0, 2, 4, 6]),
    # The value after the last one does not fit in the type.
    "end-of-int32": ("2147483646..=2147483647", [2147483646, 2147483647]),
    "end-of-int8": ("int8(126)..=int8(127)", [126, 127]),
    "end-of-byte": ("byte(254)..=byte(255)", [254, 255]),
    "start-of-byte": ("byte(1)..=byte(0)", [1, 0]),
}
ASK = """\
effect Ask:
    fn ask() -> int32:
        ...

"""


@pytest.mark.parametrize("effect", [False, True])
def test_a_range_gives_its_next_value(tmp_path: Path, effect: bool) -> None:
    """The invariant sees each value before the test, also the first one that the loop does not take."""
    functions, calls, expected = [], [], []
    add = "perform Ask.ask()" if effect else "1"
    for index, (values, seen) in enumerate(RANGES.values()):
        functions.append(f"""\
fn loop{index}(wrong: int32) -> int32{" & {Ask}" if effect else ""}:
    let count = 0
    for i in {values}:
        invariant int64(i) == int64({seen[0]}) + int64({seen[1] - seen[0] if len(seen) > 1 else 0}) * int64(count)
        invariant count <= {len(seen)}
        count += {add}
    return count
""")
        call = f"loop{index}(0)"
        calls.append(
            f"    print(handle {call}:\n        effect Ask.ask() => resume 1)" if effect else f"    print({call})"
        )
        whole = "end" in list(RANGES)[index] or list(RANGES)[index] == "start-of-byte"
        expected.append(str(len(seen) - (not whole)))
    source = (ASK if effect else "") + "\n".join(functions) + "\nfn main() -> None:\n" + "\n".join(calls) + "\n"
    assert run(tmp_path, source) == (0, expected, [])


@pytest.mark.parametrize("effect", [False, True])
@pytest.mark.parametrize(
    ("values", "clause", "count"),
    [
        ("0..=3", "i != 4", 4),
        ("0..3", "i != 3", 3),
        ("0..3", "count != 3", 3),
        ("2147483646..=2147483647", "count != 2", 2),
        ("byte(254)..=byte(255)", "count != 2", 2),
        ("[7, 8]", "count != 2", 2),
        ("'ab'", "count != 2", 2),
        ("iter([7, 8])", "count != 2", 2),
    ],
)
def test_the_check_after_the_last_iteration(tmp_path: Path, effect: bool, values: str, clause: str, count: int) -> None:
    add = "perform Ask.ask()" if effect else "1"
    source = f"""\
fn walk() -> Result[int32, PipelineError]{" & {Ask}" if effect else ""}:
    let count = 0
    for i in {values}:
        invariant {clause}
        count += {add}
        print(count)
    print('after')
    return Ok(count)

fn main() -> None:
    let done = {"handle walk():" if effect else "walk()"}
{"        effect Ask.ask() => resume 1" if effect else ""}
    print(done)
"""
    source = (ASK if effect else "") + source
    printed = [str(number + 1) for number in range(count)]
    line = 8 if effect else 4
    assert run(tmp_path, source) == (-6, printed, broken(f"invariant {clause}", line))


def test_effects_tasks_and_generators(tmp_path: Path) -> None:
    source = f"""\
import std.chrono.time as time
from std.files.io import IoError

{ASK}
fn work() -> int32 & {{Ask}}:
    let i = 0
    let total = 0
    loop i < 3:
        invariant 0 <= i <= 3 and total == i
        decreases 3 - i
        total += perform Ask.ask()
        i += 1
    loop (perform Ask.ask()) + total < 6:
        invariant total <= 5
        decreases 9 - total
        total += 1
    return total

fn numbers(n: int32) -> Iterator[int32]:
    let made = 0
    for i in 0..n:
        invariant made == i
        yield i
        made += 1

async fn wait() -> Result[int32, IoError]:
    let i = 0
    loop i < 2:
        invariant i <= 2
        decreases 2 - i
        await time.sleep(time.milliseconds(1))
        i += 1
    return Ok(i)

async fn main() -> Result[None, IoError]:
    let total = handle work():
        effect Ask.ask() => resume 1
    print(total)
    print(to_list(numbers(3)))
    print(try await wait())
    return Ok(None)
"""
    assert run(tmp_path, source) == (0, ["5", "Ok([0,", "1,", "2])", "2"], [])


@pytest.mark.parametrize("optimize", [False, True])
def test_checks_release_what_they_read(tmp_path: Path, optimize: bool) -> None:
    source = f"""\
{ASK}
fn join(words: list[string]) -> string & {{Ask}}:
    let text = 'start'
    let left = words.len()
    for word in words:
        invariant `{{text}}!`.len() > left and words.contains(`b{{'c'}}`)
        decreases left
        text := `{{text}} {{word}}`
        left -= int64(perform Ask.ask())
    loop text.len() < 20:
        invariant `{{text}}.` != 'x'
        text := `{{text}}.`
    return text

fn main() -> None:
    print(handle join(['a', 'bc']):
        effect Ask.ask() => resume 1)
"""
    run_with_asan(tmp_path, source, "start a bc..........\n", optimize=optimize)


@pytest.mark.parametrize("effect", [False, True])
def test_a_template_with_the_variable_is_left_out_after_the_last_value(tmp_path: Path, effect: bool) -> None:
    add = "perform Ask.ask()" if effect else "1"
    source = f"""\
fn walk() -> int32{" & {Ask}" if effect else ""}:
    let t = 0
    for i in 2147483646..=2147483647:
        invariant t < 2 or `{{i}}`.len() == 0
        t += {add}
    return t

fn main() -> None:
    print({"handle walk():" if effect else "walk())"}
{"        effect Ask.ask() => resume 1)" if effect else ""}
"""
    assert run(tmp_path, (ASK if effect else "") + source) == (0, ["2"], [])


@pytest.mark.parametrize("effect", [False, True])
@pytest.mark.parametrize("optimize", [False, True])
@pytest.mark.parametrize("measure", ["n * 2", "small(n)"])
def test_a_stop_inside_a_measure_names_the_clause(tmp_path: Path, effect: bool, optimize: bool, measure: str) -> None:
    step = "int8(perform Ask.ask())" if effect else "1"
    source = f"""\
pure fn small(n: int8) -> int8:
    requires n < 50
    return n
fn walk() -> None{" & {Ask}" if effect else ""}:
    let n: int8 = 100
    loop n > 0:
        decreases {measure}
        n -= {step}

fn main() -> None:
    {"handle walk():" if effect else "walk()"}
{"        effect Ask.ask() => resume 1" if effect else ""}
"""
    source = (ASK if effect else "") + source
    code, printed, errors = run(tmp_path, source, optimize=optimize)
    line = source.splitlines().index(f"        decreases {measure}") + 1
    assert (code < 0, printed) == (True, [])
    assert errors[-2:] == [f"inside contract: decreases {measure}", f"  --> program.sl:{line}:9"]
    if measure == "n * 2":
        assert errors[:-2] == ["Runtime error: integer overflow", f"  --> program.sl:{line}:21"]
    else:
        assert errors[0] == "contract violated: requires n < 50"


@pytest.mark.parametrize("effect", [False, True])
def test_a_stop_inside_an_invariant_says_what_failed_and_names_the_clause(tmp_path: Path, effect: bool) -> None:
    source = f"""\
fn walk() -> int32{" & {Ask}" if effect else ""}:
    let i = 0
    loop i < 9:
        invariant 10 // (3 - i) > 0
        i += {"perform Ask.ask()" if effect else "1"}
        print(i)
    return i

fn main() -> None:
    print({"handle walk():" if effect else "walk())"}
{"        effect Ask.ask() => resume 1)" if effect else ""}
"""
    source = (ASK if effect else "") + source
    code, printed, errors = run(tmp_path, source)
    line = source.splitlines().index("        invariant 10 // (3 - i) > 0") + 1
    assert (code < 0, printed) == (True, ["1", "2", "3"])
    assert errors == [
        "Runtime error: division by zero",
        f"  --> program.sl:{line}:22",
        "inside contract: invariant 10 // (3 - i) > 0",
        f"  --> program.sl:{line}:9",
    ]

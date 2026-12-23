"""Effectful loops whose iterations mostly complete without suspending."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

ITERATIONS = 200000
# Doubling builds the long string in a few steps; appending one letter at a time copies it quadratically.
STRING_DOUBLINGS = 18

EFFECT = """effect Choice:
    fn pick() -> int32:
        ...

"""

MAIN = """
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick()HANDLER
    print(result)
"""


def _program(body: str, handler: str = " => resume 5") -> str:
    return EFFECT + body.replace("ITERATIONS", str(ITERATIONS)) + MAIN.replace("HANDLER", handler)


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(
            """fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for item in 0..ITERATIONS:
        let label: string = `label {item}`
        if item == 100:
            total := total + perform Choice.pick()
        else:
            total := total + int32(len(label)) - int32(len(label)) + 1
    return total
""",
            ITERATIONS + 4,
            id="range",
        ),
        pytest.param(
            """fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    let item: int32 = 0
    loop item < ITERATIONS:
        if item == 7:
            total := total + perform Choice.pick()
        else:
            total := total + 1
        let label: string = `label {item}`
        total := total + int32(len(label)) - int32(len(label))
        item := item + 1
    return total
""",
            ITERATIONS + 4,
            id="condition",
        ),
        pytest.param(
            """fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for outer in 0..2:
        for item in 0..ITERATIONS:
            if item == 3:
                total := total + perform Choice.pick()
            else:
                total := total + 1
    return total
""",
            2 * (ITERATIONS + 4),
            id="nested",
        ),
        pytest.param(
            """fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for item in 0..ITERATIONS:
        let maybe: Option[int32] = 1
        if item == 7:
            maybe := None
        let value: int32 = maybe ?? perform Choice.pick()
        total := total + value
    return total
""",
            ITERATIONS + 4,
            id="coalesce",
        ),
        pytest.param(
            """fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for item in 0..ITERATIONS:
        match item:
            7 => total := total + perform Choice.pick()
            _ => total := total + 1
        total := total + 0
    return total
""",
            ITERATIONS + 4,
            id="match",
        ),
    ],
)
def test_quiet_iterations_do_not_grow_the_stack(tmp_path: Path, body: str, expected: int) -> None:
    # docs/examples/04-expert/20-effects.sl: iterations that do not perform stay in one native frame.
    run_with_asan(tmp_path, _program(body), f"{expected}\n")


def test_quiet_list_iterations_do_not_grow_the_stack(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: list iterations that do not perform stay in one native frame.
    source = (
        EFFECT
        + """fn choose(values: list[int32]) -> int32 & {Choice}:
    let total: int32 = 0
    for value in values:
        if value == 7:
            total := total + perform Choice.pick()
        else:
            total := total + 1
    return total

fn main() -> None:
    let values: list[int32] = []
    for item in 0..ITERATIONS:
        values.append(item)
    let result: int32 = handle choose(values):
        effect Choice.pick() => resume 5
    print(result)
""".replace("ITERATIONS", str(ITERATIONS))
    )
    run_with_asan(tmp_path, source, f"{ITERATIONS + 4}\n")


def test_quiet_string_iterations_do_not_grow_the_stack(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: string iterations that do not perform stay in one native frame.
    source = (
        EFFECT
        + """fn choose(text: string) -> int32 & {Choice}:
    let total: int32 = 0
    for letter in text:
        if letter == c'b':
            total := total + perform Choice.pick()
        else:
            total := total + 1
    return total

fn main() -> None:
    let tail: string = 'a'
    for item in 0..DOUBLINGS:
        tail := `{tail}{tail}`
    let result: int32 = handle choose(`b{tail}`):
        effect Choice.pick() => resume 5
    print(result)
""".replace("DOUBLINGS", str(STRING_DOUBLINGS))
    )
    run_with_asan(tmp_path, source, f"{2**STRING_DOUBLINGS + 5}\n")


def test_quiet_iterations_after_multishot_resume(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: each resumed clone continues its quiet iterations in place.
    body = """fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    let total: int32 = 0
    for item in 0..ITERATIONS:
        if item == 3:
            total := total + perform Choice.pick()
        else:
            total := total + 1
    return total + first
"""
    handler = """:
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second"""
    # Inner clause: (ITERATIONS + first) + (ITERATIONS + 1 + first); outer sums first = 1 and first = 2.
    run_with_asan(tmp_path, _program(body, handler=handler), f"{4 * ITERATIONS + 8}\n")


def test_quiet_iterations_inside_finally_scope(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: cleanup runs once per clone and once for the original frame.
    body = """fn choose() -> int32 & {Choice}:
    try:
        let total: int32 = 0
        for item in 0..ITERATIONS:
            if item == 3:
                total := total + perform Choice.pick()
            else:
                total := total + 1
        return total
    finally:
        print('cleanup')
"""
    run_with_asan(tmp_path, _program(body), f"cleanup\ncleanup\n{ITERATIONS + 4}\n")


def test_abort_after_quiet_iterations(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: abort discards a loop that ran in place.
    body = """fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    let label: string = 'kept'
    for item in 0..ITERATIONS:
        if item == ITERATIONS - 1:
            total := total + perform Choice.pick()
        else:
            total := total + int32(len(label)) - 3
    return total
"""
    run_with_asan(tmp_path, _program(body, handler=" => abort 9"), "9\n")

"""Long effectful loops handled where no outer handler exists."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

EFFECT = """effect Choice:
    fn pick() -> int32:
        ...

"""


@pytest.mark.parametrize("iterations", [3, 200000])
def test_finally_runs_once_per_frame(tmp_path: Path, iterations: int) -> None:
    # docs/examples/04-expert/20-effects.sl: each abandoned frame runs cleanup.
    # The clause has a `resume` before its last one, so the last one makes a copy too.
    run_with_asan(
        tmp_path,
        EFFECT
        + """fn choose() -> int32 & {Choice}:
    try:
        let total: int32 = 0
        for item in 0..ITERATIONS:
            let selected: int32 = perform Choice.pick()
            total := total + selected
        return total
    finally:
        print('cleanup')

fn main() -> None:
    let count: int32 = 0
    let result: int32 = handle choose():
        effect Choice.pick():
            if count < 0:
                let _ = resume 0
            count := count + 1
            return resume 1
    print(count)
    print(result)
""".replace("ITERATIONS", str(iterations)),
        "cleanup\n" * (iterations + 1) + f"{iterations}\n{iterations}\n",
    )


@pytest.mark.parametrize("iterations", [3, 200000])
def test_clause_steps_around_resume_keep_their_order(tmp_path: Path, iterations: int) -> None:
    # docs/examples/04-expert/20-effects.sl: code after a resume runs once per completion.
    run_with_asan(
        tmp_path,
        EFFECT
        + """fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for item in 0..ITERATIONS:
        total := total + perform Choice.pick()
    return total

fn main() -> None:
    let seen: list[int32] = []
    let before: int32 = 0
    let after: int32 = 0
    let result: int32 = handle choose():
        effect Choice.pick():
            before := before + 1
            assert before > after
            seen.append(before)
            let value: int32 = resume 1
            after := after + 1
            return value + 1
    print(len(seen))
    print(before - after)
    print(result)
""".replace("ITERATIONS", str(iterations)),
        f"{iterations}\n0\n{2 * iterations}\n",
    )


@pytest.mark.parametrize("iterations", [3, 200000])
def test_calls_in_the_computation_do_not_limit_depth(tmp_path: Path, iterations: int) -> None:
    # docs/examples/04-expert/20-effects.sl: callable values and effectful helpers share the handler.
    run_with_asan(
        tmp_path,
        EFFECT
        + """fn identity(value: int32) -> int32:
    return value

fn apply(callback: Callable[int32, int32], value: int32) -> int32:
    return callback(value)

fn helper() -> int32 & {Choice}:
    return perform Choice.pick() + 1

fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for item in 0..ITERATIONS:
        let selected: int32 = helper()
        total := total + apply(identity, selected)
    return total

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 1
    print(result)
""".replace("ITERATIONS", str(iterations)),
        f"{2 * iterations}\n",
    )


@pytest.mark.parametrize("iterations", [4, 200000])
def test_conditional_clause_resumes_or_aborts(tmp_path: Path, iterations: int) -> None:
    # docs/examples/04-expert/20-effects.sl: abort discards every pending resume.
    run_with_asan(
        tmp_path,
        EFFECT
        + """fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for item in 0..ITERATIONS:
        total := total + perform Choice.pick()
    return total

fn main() -> None:
    let count: int32 = 0
    let limit: int32 = ITERATIONS - 1
    let result: int32 = handle choose():
        effect Choice.pick():
            count := count + 1
            if count > limit:
                abort 0 - count
            return resume 1
    print(result)
""".replace("ITERATIONS", str(iterations)),
        f"-{iterations}\n",
    )


@pytest.mark.parametrize("action", ["abort", "return abort"])
@pytest.mark.parametrize(
    ("clause", "expected"),
    [
        pytest.param(
            """if n == 2:
                ABORT
            let x: int32 = resume n
            print(7)
            return x""",
            "99\n",
            id="pending_suffix",
        ),
        pytest.param(
            """if n == 2:
                ABORT
            else:
                return resume n""",
            "99\n",
            id="else_resumes",
        ),
        pytest.param(
            """print(n)
            if n == 2:
                ABORT
            return resume n""",
            "1\n2\n99\n",
            id="pure_prefix",
        ),
        pytest.param(
            """try:
                ABORT
            finally:
                print(8)""",
            "8\n99\n",
            id="finally",
        ),
    ],
)
def test_return_abort_is_abort(tmp_path: Path, clause: str, action: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: abort ends the handle and discards pending resumes.
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask(n: int32) -> int32:
        ...

fn go() -> int32 & {Ask}:
    let first: int32 = perform Ask.ask(1)
    let second: int32 = perform Ask.ask(2)
    return first + second

fn main() -> None:
    let result: int32 = handle go():
        effect Ask.ask(n):
            CLAUSE
    print(result)
""".replace("CLAUSE", clause).replace("ABORT", f"{action} 99"),
        expected,
    )

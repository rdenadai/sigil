"""Long effectful loops whose handler can leave for an outer handler."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

EFFECT = """effect Choice:
    fn pick() -> int32:
        ...
    fn other() -> int32:
        ...
    fn stop() -> int32:
        ...

"""


@pytest.mark.parametrize("iterations", [3, 50000])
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

fn route() -> int32 & {Choice}:
    let count: int32 = 0
    let result: int32 = handle choose():
        effect Choice.pick():
            if count < 0:
                let _ = resume 0
            count := count + 1
            return resume 1
    print(count)
    return result + perform Choice.other()

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.other() => resume 2
        effect Choice.pick() => resume 1
        effect Choice.stop() => resume 1
    print(result)
""".replace("ITERATIONS", str(iterations)),
        "cleanup\n" * (iterations + 1) + f"{iterations}\n{iterations + 2}\n",
    )


@pytest.mark.parametrize("iterations", [3, 50000, 200000])
def test_outer_multishot_handler_clones_pending_resumes(tmp_path: Path, iterations: int) -> None:
    # docs/examples/04-expert/20-effects.sl: each outer resume owns its pending frames.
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
        return total + perform Choice.other()
    finally:
        print('cleanup')

fn route() -> int32 & {Choice}:
    let count: int32 = 0
    let result: int32 = handle choose():
        effect Choice.pick():
            if count < 0:
                let _ = resume 0
            count := count + 1
            return resume 1
    print(count)
    return result

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.other():
            let left: int32 = resume 2
            let right: int32 = resume 3
            return left + right
        effect Choice.pick() => resume 1
        effect Choice.stop() => resume 1
    print(result)
""".replace("ITERATIONS", str(iterations)),
        # The abandoned originals go when the handler suspends, and the last one when its operation is settled.
        "cleanup\n" * iterations + f"cleanup\n{iterations}\n" * 2 + f"cleanup\n{2 * iterations + 5}\n",
    )


@pytest.mark.parametrize("iterations", [3, 50000])
def test_clause_suffixes_run_once_per_completion(tmp_path: Path, iterations: int) -> None:
    # docs/examples/04-expert/20-effects.sl: code after a resume runs in each branch.
    run_with_asan(
        tmp_path,
        EFFECT
        + """fn choose() -> int32 & {Choice}:
    try:
        let total: int32 = 0
        for item in 0..ITERATIONS:
            total := total + perform Choice.pick()
        return total + perform Choice.other()
    finally:
        print('cleanup')

fn route(label: string) -> int32 & {Choice}:
    let after: int32 = 0
    let result: int32 = handle choose():
        effect Choice.pick():
            let text: string = `{label}!`
            let value: int32 = resume 1
            after := after + int32(len(text))
            return value + 1
    print(after)
    return result

fn main() -> None:
    let label: string = input()
    let result: int32 = handle route(label):
        effect Choice.other():
            let left: int32 = resume 2
            let right: int32 = resume 3
            return left + right
        effect Choice.pick() => resume 1
        effect Choice.stop() => resume 1
    print(result)
""".replace("ITERATIONS", str(iterations)),
        # Both copies and the original run the `finally` of each request that a clause holds.
        ("cleanup\n" * (iterations + 1) + f"{iterations * 3}\n") * 2
        + "cleanup\n" * (iterations + 1)
        + f"{4 * iterations + 5}\n",
        input_data="ab\n",
    )


@pytest.mark.parametrize("iterations", [3, 50000])
def test_managed_result_keeps_pending_resumes_on_the_heap(tmp_path: Path, iterations: int) -> None:
    # docs/examples/04-expert/20-effects.sl: branches own their string results.
    run_with_asan(
        tmp_path,
        EFFECT
        + """fn choose() -> string & {Choice}:
    try:
        let total: int32 = 0
        for item in 0..ITERATIONS:
            let selected: int32 = perform Choice.pick()
            total := total + selected
        let last: int32 = perform Choice.other()
        return `{total}:{last}`
    finally:
        print('cleanup')

fn route() -> string & {Choice}:
    let result: string = handle choose():
        effect Choice.pick():
            let value: string = resume 1
            return value
    return `<{result}>`

fn main() -> None:
    let result: string = handle route():
        effect Choice.other():
            let left: string = resume 2
            let right: string = resume 3
            return `{left}{right}`
        effect Choice.pick() => resume 1
        effect Choice.stop() => resume 1
    print(result)
""".replace("ITERATIONS", str(iterations)),
        "cleanup\n" * (3 * (iterations + 1)) + f"<{iterations}:2><{iterations}:3>\n",
    )


@pytest.mark.parametrize("iterations", [2, 50000])
@pytest.mark.parametrize("extra", ["2", "perform Choice.other()"])
def test_abort_discards_every_pending_resume(tmp_path: Path, extra: str, iterations: int) -> None:
    # docs/examples/04-expert/20-effects.sl: abort ends the handle, even after a suspension.
    run_with_asan(
        tmp_path,
        EFFECT
        + """fn choose() -> int32 & {Choice}:
    try:
        let total: int32 = 0
        for item in 0..ITERATIONS:
            total := total + perform Choice.pick()
        let extra: int32 = EXTRA
        return total + extra + perform Choice.stop()
    finally:
        print('cleanup')

fn route() -> int32 & {Choice}:
    let result: int32 = handle choose():
        effect Choice.pick():
            let value: int32 = resume 1
            print('suffix')
            return value + 1
        effect Choice.stop() => abort 50
    return result + 1

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.other() => resume 2
        effect Choice.pick() => resume 1
        effect Choice.stop() => resume 1
    print(result)
""".replace("ITERATIONS", str(iterations)).replace("EXTRA", extra),
        "cleanup\n" * (iterations + 1) + "51\n",
    )


def test_operations_forwarded_on_every_iteration(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: pending resumes survive repeated suspensions.
    run_with_asan(
        tmp_path,
        EFFECT
        + """fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for item in 0..200:
        total := total + perform Choice.pick()
        total := total + perform Choice.other()
    return total

fn route() -> int32 & {Choice}:
    let count: int32 = 0
    let result: int32 = handle choose():
        effect Choice.pick():
            count := count + 1
            let value: int32 = resume 1
            return value + 1
    print(count)
    return result

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.other() => resume 2
        effect Choice.pick() => resume 1
        effect Choice.stop() => resume 1
    print(result)
""",
        "200\n800\n",
    )


def test_clause_performs_outward_on_every_iteration(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: a clause body runs outside its handler.
    run_with_asan(
        tmp_path,
        EFFECT
        + """fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for item in 0..200:
        total := total + perform Choice.pick()
    return total

fn route() -> int32 & {Choice}:
    return handle choose():
        effect Choice.pick():
            let extra: int32 = perform Choice.pick()
            let value: int32 = resume extra + 1
            return value + perform Choice.other()

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.other() => resume 2
        effect Choice.pick() => resume 1
        effect Choice.stop() => resume 1
    print(result)
""",
        "800\n",
    )

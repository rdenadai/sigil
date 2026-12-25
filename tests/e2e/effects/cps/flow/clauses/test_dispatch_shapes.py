"""Every clause shape keeps its code, whatever suspends and however often it resumes."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# Each clause resumes with 1 once and adds one entry to ``seen``.
SHAPES = {
    "branch_after_resume": """let value: int32 = resume 1
            if value > 0:
                seen.append(value)
            return value""",
    "branch_after_discarded_resume": """resume 1
            if len(seen) >= 0:
                seen.append(1)
            return ITERATIONS""",
    "append_before_branch": """seen.append(1)
            if len(seen) < 0:
                abort 77
            return resume 1""",
    "assert_before_branch": """seen.append(1)
            assert len(seen) > 0
            if len(seen) < 0:
                abort 77
            return resume 1""",
    "match_after_resume": """let value: int32 = resume 1
            match value:
                0 => print('zero')
                _ => seen.append(value)
            return value""",
    "match_in_branch": """let value: int32 = resume 1
            if value > 0:
                match value:
                    0 => print('zero')
                    _ => seen.append(value)
            return value""",
    "returned_match_resumes": """seen.append(1)
            return match len(seen):
                0 => abort 77
                _ => resume 1""",
    "returned_match_of_text": """let value: int32 = resume 1
            seen.append(1)
            return match label(value):
                'v0' => 77
                _ => value""",
    "loop_after_resume": """let value: int32 = resume 1
            for item in 0..1:
                seen.append(item)
            return value""",
    "loop_in_branch": """let value: int32 = resume 1
            if value > 0:
                for item in 0..1:
                    seen.append(item)
            return value""",
}


def program(clause: str, iterations: int) -> str:
    return f"""effect Choice:
    fn pick() -> int32:
        ...
    fn stop() -> int32:
        ...

fn label(value: int32) -> string:
    return `v{{value}}`

fn choose() -> int32 & {{Choice}}:
    let total: int32 = 0
    for item in 0..{iterations}:
        total := total + perform Choice.pick()
    return total + perform Choice.stop()

fn route(seen: list[int32]) -> int32 & {{Choice}}:
    return handle choose():
        effect Choice.pick():
            {clause.replace("ITERATIONS", str(iterations))}

fn main() -> None:
    let seen: list[int32] = []
    let result: int32 = handle route(seen):
        effect Choice.stop() => resume 0
        effect Choice.pick() => resume 50
    print(result)
    print(len(seen))
"""


@pytest.mark.parametrize("clause", SHAPES.values(), ids=SHAPES.keys())
def test_clause_code_survives_an_outer_suspension(tmp_path: Path, clause: str) -> None:
    # docs/examples/04-expert/20-effects.sl: code after a resume runs when the outer handler continues.
    run_with_asan(tmp_path, program(clause, 3), "3\n3\n")


@pytest.mark.parametrize("clause", SHAPES.values(), ids=SHAPES.keys())
def test_clause_shape_does_not_limit_depth(tmp_path: Path, clause: str) -> None:
    # docs/examples/04-expert/20-effects.sl: every clause shape runs in the dispatch loop.
    result = run_program(tmp_path, program(clause, 200000), capture_native_output=True)
    assert (result.returncode, result.stdout) == (0, "200000\n200000\n"), result.stderr


def test_match_guard_runs_only_after_its_pattern(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: a guard can assume that its pattern matched.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn large(value: int32) -> bool:
    print(value)
    return value > 2

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.pick(1)
    let second: int32 = perform Choice.pick(2)
    return first + second + perform Choice.pick(3)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick(value):
            return match value:
                2 if large(value) => abort 77
                3 if large(value) => abort value * 10
                _ => resume value
    print(result)
""",
        "2\n3\n30\n",
    )


def test_abandoned_frame_is_cleaned_before_code_after_the_handle(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: an outer suspension does not delay cleanup.
    # Neither `resume` is the only one of its path as its last step, so each makes a copy.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn other() -> int32:
        ...

fn choose(log: list[int32]) -> int32 & {Choice}:
    try:
        let first: int32 = perform Choice.pick()
        return first + perform Choice.other()
    finally:
        log.append(1)

fn route(log: list[int32]) -> int32 & {Choice}:
    let result: int32 = handle choose(log):
        effect Choice.pick():
            if len(log) > 9:
                let _ = resume 0
            return resume 1
    print(len(log))
    return result

fn main() -> None:
    let log: list[int32] = []
    let result: int32 = handle route(log):
        effect Choice.other():
            let last = resume 5
            return last
        effect Choice.pick() => resume 2
    print(result)
    print(len(log))
""",
        "2\n6\n3\n",
    )


def test_finished_resumes_are_not_cloned_by_outer_resumes(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: 10000 finished resumes cost nothing to 5000 outer ones.
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn other() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for item in 0..10000:
        total := total + perform Choice.pick()
    for item in 0..5000:
        total := total + perform Choice.other()
    return total

fn route() -> int32 & {Choice}:
    return handle choose():
        effect Choice.pick() => resume 1

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.other() => resume 1
        effect Choice.pick() => resume 50
    print(result)
""",
        capture_native_output=True,
    )
    assert (result.returncode, result.stdout) == (0, "15000\n"), result.stderr


@pytest.mark.parametrize(
    ("clause", "expected"),
    [
        pytest.param("return", "0\n", id="alone"),
        pytest.param("count := count + 1\n            return", "1\n", id="after_assignment"),
        pytest.param("resume 5\n            count := count + 1\n            return", "5\n5\n2\n", id="after_resume"),
        pytest.param(
            "count := count + 1\n            if count == 2:\n                return\n            resume 5\n            return",
            "5\n2\n",
            id="in_branch",
        ),
    ],
)
def test_bare_return_ends_a_none_handler(tmp_path: Path, clause: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: a bare return is `return None`.
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> None & {{Choice}}:
    let first: int32 = perform Choice.pick()
    print(first)
    let second: int32 = perform Choice.pick()
    print(second)
    return None

fn main() -> None:
    let count: int32 = 0
    handle choose():
        effect Choice.pick():
            {clause}
    print(count)
""",
        expected,
    )

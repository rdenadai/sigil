"""Lexical scopes across suspended handler loop branches."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_shadow_after_discarded_operation_stays_in_branch(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: branch locals cannot escape after suspension.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn third() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let result: int32 = perform Choice.first()
    print(result)
    return result

fn route(flags: list[bool]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            let value: int32 = 42
            for flag in flags:
                if flag:
                    perform Choice.second()
                    let value: int32 = perform Choice.third()
                    resume value
                print(value)
            return 9

fn main() -> None:
    let flags: list[bool] = [true]
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
        effect Choice.third() => resume 2
    print(result)
""",
        "2\n42\n9\n",
    )


def test_shadow_after_suspending_resume_stays_in_branch(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: a resumed suspension preserves lexical scope.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn third() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    print(first + second)
    return first + second

fn route(flags: list[bool]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            let value: int32 = 42
            for flag in flags:
                if flag:
                    resume 1
                    let value: int32 = perform Choice.third()
                    resume value
                print(value)
            return 9

fn main() -> None:
    let flags: list[bool] = [true]
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 10
        effect Choice.third() => resume 2
    print(result)
""",
        "11\n12\n42\n9\n",
    )


@pytest.mark.parametrize(
    ("exit_statement", "expected"),
    [("continue", "1\n42\n42\n9\n"), ("break", "1\n42\n9\n")],
)
def test_loop_exit_restores_shadowed_capture_after_suspension(
    tmp_path: Path, exit_statement: str, expected: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: loop exits restore outer captures.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(flags: list[bool]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            let value: int32 = 42
            for flag in flags:
                let selected: int32 = perform Choice.second()
                resume selected
                if flag:
                    let value: int32 = perform Choice.second()
                    print(value)
                    resume value
                    EXIT
                print(value)
            print(value)
            return 9

fn main() -> None:
    let flags: list[bool] = [true, false]
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
    print(result)
""".replace("EXIT", exit_statement),
        expected,
    )

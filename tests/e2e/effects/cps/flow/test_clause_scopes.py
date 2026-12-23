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


def test_shadow_after_suspended_declaration_stays_in_branch(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: a suspended declaration preserves lexical scope.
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
                    let selected: int32 = perform Choice.second()
                    print(value + selected)
                    let value: int32 = perform Choice.third()
                    resume value
                print(value)
            return 9

fn main() -> None:
    let flags: list[bool] = [true, true]
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
        effect Choice.third() => resume 2
    print(result)
""",
        "43\n2\n42\n43\n2\n42\n9\n",
    )


@pytest.mark.parametrize(
    ("exit_statement", "expected"),
    [("continue", "42\n1\n42\n42\n9\n"), ("break", "42\n1\n42\n9\n"), ("print(0)", "42\n1\n0\n42\n42\n9\n")],
)
def test_final_branch_exit_restores_shadowed_capture(tmp_path: Path, exit_statement: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: a branch that ends the loop body restores captures.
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
                print(value)
                let selected: int32 = perform Choice.second()
                resume selected
                if flag:
                    let value: int32 = perform Choice.second()
                    print(value)
                    resume value
                    EXIT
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


@pytest.mark.parametrize(("flag", "expected"), [("true", "1\n43\n5\n"), ("false", "43\n5\n")])
def test_shared_capture_survives_shadowing_branch(tmp_path: Path, flag: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: handler state outlives a suspended branch that shadows it.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(flag: bool) -> int32 & {Choice}:
    let count: int32 = 42
    let result: int32 = handle choose():
        effect Choice.first():
            if flag:
                let count: int32 = perform Choice.second()
                print(count)
            count := count + 1
            return resume 5
    print(count)
    return result

fn main() -> None:
    let result: int32 = handle route(FLAG):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
    print(result)
""".replace("FLAG", flag),
        expected,
    )


@pytest.mark.parametrize(("exit_statement", "expected"), [("continue", "1\n54\n9\n"), ("break", "1\n53\n9\n")])
def test_shared_capture_survives_shadowing_loop_exit(tmp_path: Path, exit_statement: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: loop exits keep handler state shared.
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
    let count: int32 = 42
    let result: int32 = handle choose():
        effect Choice.first():
            for flag in flags:
                let selected: int32 = perform Choice.second()
                resume selected
                if flag:
                    let count: int32 = perform Choice.second()
                    print(count)
                    resume count
                    EXIT
                count := count + 1
            count := count + 10
            return 9
    print(count)
    return result

fn main() -> None:
    let flags: list[bool] = [false, true, false]
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
    print(result)
""".replace("EXIT", exit_statement),
        expected,
    )


SUSPENDED_ARM = """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(flag: bool, text: string) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
BODY

fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(FLAG, text):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
    print(result)
"""


def _suspended_arm(body: str, flag: str) -> str:
    clause = "\n".join(f"            {line}" for line in body.splitlines())
    return SUSPENDED_ARM.replace("BODY", clause).replace("FLAG", flag)


@pytest.mark.parametrize(("flag", "expected"), [("true", "1\n43\n9\n"), ("false", "42\n9\n")])
def test_assignment_before_shadow_reaches_the_suffix(tmp_path: Path, flag: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: an assignment after a suspension is kept.
    body = """let value: int32 = 42
if flag:
    perform Choice.second()
    value := value + 1
    let value: int32 = perform Choice.second()
    print(value)
print(value)
return 9"""
    run_with_asan(tmp_path, _suspended_arm(body, flag), expected, input_data="abc\n")


@pytest.mark.parametrize(("flag", "expected"), [("true", "inner:abc\nchanged:abc\n9\n"), ("false", "outer:abc\n9\n")])
def test_string_assignment_before_shadow_is_owned_once(tmp_path: Path, flag: str, expected: str) -> None:
    body = """let label: string = `outer:{text}`
if flag:
    perform Choice.second()
    label := `changed:{text}`
    let label: string = `inner:{text}`
    print(label)
print(label)
return 9"""
    run_with_asan(tmp_path, _suspended_arm(body, flag), expected, input_data="abc\n")


@pytest.mark.parametrize(("flag", "expected"), [("true", "0:abc\n1:1:abc\n9\n"), ("false", "0:abc\n1:0:abc\n9\n")])
def test_suffix_assigns_a_string_after_both_arms(tmp_path: Path, flag: str, expected: str) -> None:
    body = """let label: string = `0:{text}`
print(label)
if flag:
    let first: int32 = perform Choice.second()
    label := `{first}:{text}`
let second: int32 = perform Choice.second()
label := `{second}:{label}`
print(label)
return 9"""
    run_with_asan(tmp_path, _suspended_arm(body, flag), expected, input_data="abc\n")


def test_shadow_of_a_captured_string_is_released_when_both_arms_return(tmp_path: Path) -> None:
    body = """let label: string = `outer:{text}`
let first: int32 = perform Choice.second()
if flag:
    let label: string = `inner:{text}`
    let second: int32 = perform Choice.second()
    print(label)
    return first + second
else:
    return int32(len(label))"""
    run_with_asan(tmp_path, _suspended_arm(body, "true"), "inner:abc\n2\n", input_data="abc\n")

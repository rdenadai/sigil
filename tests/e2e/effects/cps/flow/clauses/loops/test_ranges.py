"""Handler clause ranges preserve their cursor, bounds, and bindings across suspension."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("span", "expected"),
    [
        ("1..=3", "1\n2\n3\n1\n"),
        ("3..=1", "3\n2\n1\n1\n"),
    ],
)
def test_handler_named_inclusive_range_with_resume(tmp_path: Path, span: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn make() -> range[int32]:
    return SPAN
fn route(callback: Callable[int32] & {Choice}, values: range[int32]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in values:
                print(value)
                resume 1
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose, make()):
        effect Choice.first() => resume 0
    print(result)
""".replace("SPAN", span),
        expected,
    )


@pytest.mark.parametrize("suspend", [False, True])
def test_handler_int64_range_after_suspending_guard(tmp_path: Path, suspend: bool) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match 1:
                value if perform Choice.guard() => print(value)
                _ => print(0)
            for index in int64(2147483647)..=int64(2147483648):
                SUSPENDprint(index)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next() => resume 2
    print(result)
""".replace("int64(2147483648)", "(int64(2147483647) + int64(1))").replace(
            "SUSPEND", "let value = perform Choice.next()\n                " if suspend else ""
        ),
        "1\n2147483647\n2147483648\n1\n",
    )


@pytest.mark.parametrize(
    ("span", "expected"),
    [("int8(126)..=int8(127)", "126\n127\n1\n"), ("byte(126)..=byte(129)", "126\n127\n128\n129\n1\n")],
)
@pytest.mark.parametrize("named", [False, True])
def test_handler_narrow_range_across_suspension(tmp_path: Path, span: str, expected: str, named: bool) -> None:
    definition = f"let values = {span}\n            " if named else ""
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            DEFINITIONfor index in SPAN:
                let value = perform Choice.next()
                print(index)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.next() => resume 2
    print(result)
""".replace("DEFINITION", definition).replace("SPAN", "values" if named else span),
        expected,
    )


def test_handler_range_resume_stops_on_step_overflow(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let values = range(2147483646, 2147483647, 2)
            for value in values:
                print(value)
                resume 1
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
    print(result)
""",
        "2147483646\n1\n",
    )


@pytest.mark.parametrize(
    ("bounds", "exit_statement"),
    [
        ("0..1", "break"),
        ("2147483647..=2147483647", "if count == 0:\n                    print(count)\n                    break"),
    ],
)
def test_clause_range_break_preserves_shadowed_outer_binding(tmp_path: Path, bounds: str, exit_statement: str) -> None:
    # docs/examples/04-expert/20-effects.sl: loop exits restore lexical bindings.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 42
            for count in BOUNDS:
                resume count
                EXIT
            return count

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""".replace("BOUNDS", bounds).replace("EXIT", exit_statement),
        "42\n",
    )


@pytest.mark.parametrize(
    ("second_handler", "expected"),
    [
        ("effect Choice.second() => resume 0", "owned:value\n9\n"),
        (
            """effect Choice.second():
            let first: int32 = resume 0
            let second: int32 = resume 0
            return first + second""",
            "owned:value\nowned:value\n18\n",
        ),
    ],
)
def test_clause_range_break_preserves_shadowed_managed_local(
    tmp_path: Path, second_handler: str, expected: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: shadowed managed values survive a resume.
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
    return first + perform Choice.second()

fn route(callback: Callable[int32] & {Choice}, text: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: string = `owned:{text}`
            for count in 0..1:
                resume count
                break
            let after: int32 = perform Choice.third()
            print(count)
            return after

fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume 0
        SECOND_HANDLER
        effect Choice.third() => resume 9
    print(result)
""".replace("SECOND_HANDLER", second_handler),
        expected,
        input_data="value\n",
    )


def test_clause_range_loop_breaks_after_forwarded_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for n in 0..3:
                print(n)
                resume n
                break
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "0\n99\n",
    )


def test_clause_range_loop_conditional_continue_skips_suffix(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for n in 0..3:
                resume n
                if n == 1:
                    continue
                print(n)
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "0\n2\n99\n",
    )

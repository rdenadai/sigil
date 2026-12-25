"""Suspending handler clause loops preserve local and continuation state."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("span", "action", "control", "expected"),
    [
        ("0..2", "return resume 2", "", "1\n1\n1\n1\n1\n7\n"),
        ("0..0", "return resume 2", "", "1\n1\n1\n7\n"),
        ("2147483647..=2147483647", "return resume 2", "", "1\n1\n1\n1\n7\n"),
        ("0..2", "abort 9", "", "1\n9\n"),
        ("0..2", "return resume 2", "                break\n", "1\n1\n1\n1\n7\n"),
        ("0..2", "return resume 2", "                continue\n", "1\n1\n1\n1\n1\n7\n"),
    ],
)
def test_sequential_handler_suspending_loops(tmp_path: Path, span: str, action: str, control: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: sequential loops share their continuation.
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
            let base: int32 = 7
            for first in SPAN:
                let one = perform Choice.next()
CONTROL            for second in 0..3:
                let two = perform Choice.next()
            return resume base
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.next():
            print(1)
            ACTION
    print(result)
""".replace("ACTION", action).replace("SPAN", span).replace("CONTROL", control),
        expected,
    )


@pytest.mark.parametrize(
    ("action", "expected"),
    [("return resume 2", "ITEM\n2\nITEM\n2\n99\nITEM\n2\nITEM\n2\n99\n8\n"), ("abort 9", "ITEM\n9\n")],
)
@pytest.mark.parametrize("capture", ["string", "list"])
@pytest.mark.parametrize("named", [False, True])
def test_sequential_handler_suspending_loops_retain_capture(
    tmp_path: Path, action: str, expected: str, capture: str, named: bool
) -> None:
    # docs/examples/04-expert/20-effects.sl: forwarded resumes retain handler locals.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn next(text: CAPTURE_TYPE) -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let label: CAPTURE_TYPE = CAPTURE_VALUE
            let total: int32 = 0
            SETUPfor first in FIRST_SPAN:
                let one = perform Choice.next(label)
                print(one)
                total := total + one
            print(99)
            let first_total = total
            for second in SECOND_SPAN:
                let two = perform Choice.next(label)
                print(two)
                total := total + two
            print(99)
            return resume first_total + (total - first_total)
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.next(text):
            print(PRINT_VALUE)
            ACTION
    print(result)
""".replace("ACTION", action)
        .replace("CAPTURE_TYPE", "string" if capture == "string" else "list[int32]")
        .replace("CAPTURE_VALUE", "'value'" if capture == "string" else "[1]")
        .replace("PRINT_VALUE", "text" if capture == "string" else "1")
        .replace("SETUP", "let left = 0..2\n            let right = 0..2\n            " if named else "")
        .replace("FIRST_SPAN", "left" if named else "0..2")
        .replace("SECOND_SPAN", "right" if named else "0..2"),
        expected.replace("ITEM", "value" if capture == "string" else "1"),
    )


@pytest.mark.parametrize(
    ("outer", "expected"),
    [
        ("effect Choice.second():\n            print('outer')\n            return resume 0", "outer\nouter\n9\n"),
        ("effect Choice.second() => abort 33", "33\n"),
        (
            "effect Choice.second():\n            print('outer')\n"
            "            let first: int32 = resume 0\n"
            "            let second: int32 = resume 0\n"
            "            return first + second",
            "outer\nouter\nouter\n36\n",
        ),
    ],
)
@pytest.mark.parametrize(
    "body",
    [
        "resume count\n                count := count + 1",
        "count := count + 1\n                resume count",
    ],
)
def test_iterative_clause_loop_preserves_suspending_resumes(
    tmp_path: Path, outer: str, expected: str, body: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: the iterative fast path forwards real suspensions once.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    return first + perform Choice.second()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 2:
                LOOP_BODY
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        OUTER
    print(result)
""".replace("OUTER", outer).replace("LOOP_BODY", body),
        expected,
    )


def test_iterative_clause_loop_preserves_borrowed_managed_result(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: a borrowed managed branch result survives the loop.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    label: string = ''

    fn new(label: string):
        self.label := label

class Child(Base):
    fn new(label: string):
        super(label)

fn choose(ready: Child) -> Child & {Choice}:
    perform Choice.pick()
    return ready

fn main() -> None:
    let ready: Child = Child('owned')
    let result: Child = handle choose(ready):
        effect Choice.pick():
            for n in 1..5:
                resume n
            return ready
    print(result.label)
""",
        "owned\n",
    )


def test_iterative_clause_loop_forwards_each_of_two_resumes(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: each resume forwards its own suspension exactly once.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    return first + perform Choice.second()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 2:
                resume count
                resume count
                count := count + 1
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            print('outer')
            return resume 0
    print(result)
""",
        "outer\nouter\nouter\nouter\n9\n",
    )


def test_iterative_clause_loop_preserves_owned_locals(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: iterative resumes retain clause-owned values.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 1

fn make(text: string) -> string:
    return `owned:{text}`

fn route(callback: Callable[int32] & {Choice}, text: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let saved: string = make(text)
            let count: int32 = 0
            loop count < 100:
                resume count
                count := count + 1
            print(saved)
            return 9

fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume 0
    print(result)
""",
        "owned:value\n9\n",
        input_data="value\n",
    )


@pytest.mark.parametrize("loop", ["loop", "for index in 0..1"])
def test_clause_loop_wraps_optional_resume_value(tmp_path: Path, loop: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[string]:
        ...

fn choose() -> int32 & {Choice}:
    perform Choice.pick()
    return 7

fn main() -> None:
    let label: string = input()
    let result: int32 = handle choose():
        effect Choice.pick():
            LOOP:
                resume label
                break
            return 9
    print(result)
""".replace("LOOP", loop),
        "9\n",
        input_data="owned\n",
    )


@pytest.mark.parametrize("loop", ["loop", "for index in 0..1"])
@pytest.mark.parametrize(
    ("return_type", "expression"),
    [("string", "`value:{label}`"), ("Option[string]", "label"), ("Result[int32, string]", "Err(label)")],
)
def test_clause_loop_releases_discarded_pure_result(
    tmp_path: Path, loop: str, return_type: str, expression: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn decorate(label: string) -> RETURN_TYPE:
    return EXPRESSION

fn choose() -> int32 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let label: string = input()
    let result: int32 = handle choose():
        effect Choice.pick():
            LOOP:
                DISCARD
                resume 1
                break
            return 9
    print(result)
""".replace("LOOP", loop)
        .replace("RETURN_TYPE", return_type)
        .replace("EXPRESSION", expression)
        # A statement cannot drop a Result.
        .replace("DISCARD", f"{'let _ = ' if return_type.startswith('Result') else ''}decorate(label)"),
        "9\n",
        input_data="owned\n",
    )


def test_clause_loop_continues_after_outer_perform(tmp_path: Path) -> None:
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
    return first + second

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for n in 1..3:
                print(n)
                let shift: int32 = perform Choice.third()
                resume n + shift
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
        effect Choice.third() => resume 10
    print(result)
""",
        "1\n2\n99\n",
    )


def test_clause_loop_releases_managed_outer_perform_per_iteration(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn third() -> string:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for n in 1..3:
                let shift: string = perform Choice.third()
                print(shift)
                resume n + int32(len(shift))
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
        effect Choice.third() => resume 'owned'
    print(result)
""",
        "owned\nowned\n99\n",
    )


def test_clause_loop_assignment_waits_for_outer_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn third() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.third()

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 3:
                resume count + 1
                count := pick()
                print(count)
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
        effect Choice.third() => resume 3
    print(result)
""",
        "3\n99\n",
    )

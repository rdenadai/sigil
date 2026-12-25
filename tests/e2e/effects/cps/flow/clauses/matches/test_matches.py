"""Match arms can suspend a clause for an outer operation."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_clause_match_wraps_optional_resume_value(tmp_path: Path) -> None:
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
            match 1:
                1 => resume label
                _ => resume None
            return 9
    print(result)
""",
        "9\n",
        input_data="owned\n",
    )


@pytest.mark.parametrize(
    ("return_type", "expression"),
    [("string", "`value:{label}`"), ("Option[string]", "label"), ("Result[int32, string]", "Err(label)")],
)
def test_clause_match_releases_discarded_pure_result(tmp_path: Path, return_type: str, expression: str) -> None:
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
            DROPmatch 1:
                1 => decorate(label)
                _ => decorate('unused')
            return resume 7
    print(result)
""".replace("RETURN_TYPE", return_type)
        .replace("EXPRESSION", expression)
        # A statement cannot drop a Result.
        .replace("DROP", "let _ = " if return_type.startswith("Result") else ""),
        "7\n",
        input_data="owned\n",
    )


@pytest.mark.parametrize(
    ("return_type", "expression"),
    [("string", "`value:{label}`"), ("Option[string]", "label"), ("Result[int32, string]", "Err(label)")],
)
def test_clause_match_after_outer_perform_releases_discarded_pure_result(
    tmp_path: Path, return_type: str, expression: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn decorate(label: string) -> RETURN_TYPE:
    return EXPRESSION

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let selected: int32 = perform Choice.second()
            DROPmatch selected:
                1 => decorate(label)
                _ => decorate('unused')
            return resume 7

fn main() -> None:
    let label: string = input()
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
    print(result)
""".replace("RETURN_TYPE", return_type)
        .replace("EXPRESSION", expression)
        # A statement cannot drop a Result.
        .replace("DROP", "let _ = " if return_type.startswith("Result") else ""),
        "7\n",
        input_data="owned\n",
    )


@pytest.mark.parametrize(("selected", "expected"), [(1, "true\n9\n"), (2, "false\n9\n")])
def test_clause_match_after_outer_perform_wraps_optional_resume_value(
    tmp_path: Path, selected: int, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> Option[string]:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: Option[string] = perform Choice.first()
    let expected: Option[string] = 'owned'
    print(value == expected)
    return 7

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let selected: int32 = perform Choice.second()
            match selected:
                1 => resume label
                _ => resume None
            return 9

fn main() -> None:
    let label: string = input()
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume None
        effect Choice.second() => resume SELECTED
    print(result)
""".replace("SELECTED", str(selected)),
        expected,
        input_data="owned\n",
    )


@pytest.mark.parametrize(
    ("outer", "expected"),
    [
        ("effect Choice.second() => resume 2", "outer\n11\n"),
        (
            "effect Choice.second():\n            let first: int32 = resume 2\n            let second: int32 = resume 3\n            return first + second",
            "outer\nouter\n22\n",
        ),
    ],
)
def test_clause_match_arm_performs_to_outer_handler(tmp_path: Path, outer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match 1:
                1 if len(label) > 0 => perform Choice.second()
                _ => print('unused')
            print(label)
            return resume 1

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        OUTER_CLAUSE
    print(result)
""".replace("OUTER_CLAUSE", outer),
        expected,
    )


def test_clause_match_releases_discarded_managed_operation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> string:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match 1:
                1 => perform Choice.second()
                _ => print('unused')
            print(label)
            return resume 1

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 'owned'
    print(result)
""",
        "outer\n11\n",
    )


def test_clause_match_subject_performs_to_outer_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match perform Choice.second():
                2 => print('selected')
                _ => print('unused')
            print(label)
            return resume 1

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""",
        "selected\nouter\n11\n",
    )


@pytest.mark.parametrize(
    ("outer", "expected"),
    [
        ("effect Choice.second() => resume true", "subject\nouter\n11\n"),
        ("effect Choice.second() => resume false", "subject\nfallback\n11\n"),
        (
            "effect Choice.second():\n            let first: int32 = resume true\n            let second: int32 = resume false\n            return first + second",
            "subject\nouter\nfallback\n22\n",
        ),
    ],
)
def test_clause_match_guard_performs_to_outer_handler(tmp_path: Path, outer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn subject() -> int32:
    print('subject')
    return 2

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match subject():
                2 if perform Choice.second() => print(label)
                _ => print('fallback')
            return resume 1

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        OUTER_CLAUSE
    print(result)
""".replace("OUTER_CLAUSE", outer),
        expected,
    )


def test_returned_match_abort_is_terminal(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: abort terminates a returned match arm.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 1

fn main() -> None:
    let number: int32 = 1
    let result: int32 = handle choose():
        effect Choice.pick():
            return match number:
                1 => abort 42
                _ => resume 7
    print(result)
""",
        "42\n",
    )


def test_clause_terminal_exhaustive_match_aborts(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: an exhaustive terminal match needs no trailing return.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.first():
            match 1:
                _ => abort 42
    print(result)
""",
        "42\n",
    )


def test_clause_match_subject_aborts_selected_arm_after_outer_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match perform Choice.second():
                2 => abort 42
                _ => print('fallback')
            return resume 1

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""",
        "42\n",
    )


def test_clause_match_subject_resumes_selected_arm_after_outer_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match perform Choice.second():
                2 => resume 1
                _ => abort 42
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""",
        "99\n",
    )


@pytest.mark.parametrize("subject", ["label", "'owned'", "`{label}`"])
def test_clause_match_borrowed_string_subject_survives_outer_resume(tmp_path: Path, subject: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match SUBJECT:
                'owned' => perform Choice.second()
                _ => print('unused')
            print(label)
            return resume 1

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""".replace("SUBJECT", subject),
        "owned\n11\n",
    )


def test_clause_match_owned_string_survives_effectful_guard_fallback(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match `{label}`:
                'owned' if perform Choice.second() => print('selected')
                _ => print('fallback')
            print(label)
            return resume 1

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume false
    print(result)
""",
        "fallback\nowned\n11\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume true", "hello\n1\n1\n"),
        (
            "let first = resume true\n            let second = resume false\n            return first + second",
            "hello\n1\nsecond fallback\nfirst fallback\n1\nsecond fallback\n4\n",
        ),
        ("abort 7", "7\n"),
    ],
)
def test_handler_consecutive_matches_suspend_independently(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, items: list[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match items:
                [head, ...tail] if perform Choice.guard() => print(head)
                _ => print('first fallback')
            match items:
                [head, ...tail] if perform Choice.guard() => print(len(tail))
                _ => print('second fallback')
            return resume 1
fn main() -> None:
    let items: list[string] = [input(), input()]
    let result: int32 = handle route(choose, items):
        effect Choice.first() => resume 0
        effect Choice.guard():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
        input_data="hello\nworld\n",
    )


def test_handler_perform_after_match(tmp_path: Path) -> None:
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
fn route(callback: Callable[int32] & {Choice}, items: list[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match items:
                [head, ...tail] if perform Choice.guard() => print(head)
                _ => print('fallback')
            let value = perform Choice.next()
            print(value)
            return resume 1
fn main() -> None:
    let items: list[string] = [input()]
    let result: int32 = handle route(choose, items):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            let first = resume 2
            let second = resume 3
            return first + second
    print(result)
""",
        "hello\n2\n3\n2\n",
        input_data="hello\n",
    )


def test_handler_match_after_effectful_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn check() -> bool & {Choice}:
    return perform Choice.guard()
fn route(callback: Callable[int32] & {Choice}, items: list[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let enabled = check()
            match items:
                [head, ...tail] if enabled and perform Choice.guard() => print(head)
                _ => print('fallback')
            return resume 1
fn main() -> None:
    let items: list[string] = [input()]
    let result: int32 = handle route(choose, items):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
    print(result)
""",
        "hello\n1\n",
        input_data="hello\n",
    )


@pytest.mark.parametrize(
    ("enabled", "handler", "expected"),
    [
        ("true", "return resume true", "hello\n1\n"),
        ("false", "abort 9", "disabled\n1\n"),
        (
            "true",
            "let first = resume true\n            let second = resume false\n            return first + second",
            "hello\nfallback\n2\n",
        ),
        ("true", "abort 9", "9\n"),
    ],
)
def test_handler_conditional_with_effectful_match_guard(
    tmp_path: Path, enabled: str, handler: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, items: list[string], enabled: bool) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            if enabled:
                match items:
                    [head, ...tail] if perform Choice.guard() => print(head)
                    _ => print('fallback')
            else:
                print('disabled')
            return resume 1
fn main() -> None:
    let items: list[string] = [input()]
    let result: int32 = handle route(choose, items, ENABLED):
        effect Choice.first() => resume 0
        effect Choice.guard():
            HANDLER
    print(result)
""".replace("ENABLED", enabled).replace("HANDLER", handler),
        expected,
        input_data="hello\n",
    )


@pytest.mark.parametrize(
    ("receiver", "expected"),
    [("Box()", "selected\n1\n"), ("None", "fallback\n1\n")],
)
def test_handler_guard_with_effectful_optional_receiver(tmp_path: Path, receiver: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn box() -> Option[Box]:
        ...
    fn value() -> int32:
        ...
effect Body:
    fn pick() -> int32:
        ...
class Box:
    pub fn add(self, value: int32) -> int32 & {Body}:
        return value + perform Body.pick()
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice, Body}:
    return handle callback():
        effect Choice.first():
            match 1:
                1 if ((perform Choice.box())?.add(perform Choice.value()) ?? 0) > 1 => print('selected')
                _ => print('fallback')
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.box() => resume RECEIVER
        effect Choice.value() => resume 2
        effect Body.pick() => resume 1
    print(result)
""".replace("RECEIVER", receiver),
        expected,
    )


@pytest.mark.parametrize(
    ("control", "expected"),
    [
        ("break", "1\n1\n"),
        ("continue", "1\n2\n3\n1\n"),
    ],
)
def test_handler_loop_control_after_effectful_match(tmp_path: Path, control: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 3:
                count := count + 1
                match count:
                    number if perform Choice.guard() => print(number)
                    _ => print(0)
                CONTROL
                print(99)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
    print(result)
""".replace("CONTROL", control),
        expected,
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 5", "0\n5\n1\n5\n1\n"),
        ("abort 7", "0\n7\n"),
        (
            "let first = resume 5\n            let second = resume 6\n            return first + second",
            "0\n5\n1\n5\n6\n6\n1\n5\n6\n4\n",
        ),
    ],
)
def test_handler_loop_perform_after_effectful_match(tmp_path: Path, handler: str, expected: str) -> None:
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
            let count: int32 = 0
            loop count < 2:
                match count:
                    number if perform Choice.guard() => print(number)
                    _ => print(9)
                let next = perform Choice.next()
                print(next)
                count := count + 1
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume true", "1\n2\n1\n"),
        ("return resume false", "0\n0\n1\n"),
        ("let a = resume true\n            let b = resume false\n            return a + b", "1\n2\n0\n0\n2\n0\n4\n"),
        ("abort 9", "9\n"),
    ],
)
def test_handler_for_with_effectful_match_guard(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in 1..3:
                match value:
                    number if perform Choice.guard() => print(number)
                    _ => print(0)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )

"""Handler clauses resume after outer effectful conditions."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume true", "1\n3\n2\n5\n1\n"),
        (
            "let a = resume true\n            let b = resume false\n            return a + b",
            "1\n3\n2\n5\n0\n5\n0\n3\n2\n5\n0\n5\n4\n",
        ),
        ("abort 9", "9\n"),
    ],
)
def test_handler_for_destructuring_after_effectful_match_guard(tmp_path: Path, handler: str, expected: str) -> None:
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
                let (left, right) = (value, value + 1)
                print(left + right)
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


def test_handler_for_destructured_values_survive_later_effect(tmp_path: Path) -> None:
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
            for value in 1..3:
                match value:
                    number if perform Choice.guard() => print(number)
                    _ => print(0)
                let (left, right) = (value, value + 1)
                perform Choice.next()
                print(left + right)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next() => resume 0
    print(result)
""",
        "1\n3\n2\n5\n1\n",
    )


@pytest.mark.parametrize(
    ("handler", "next_handler", "expected"),
    [
        ("return resume true", "resume 0", "1\nhello\n2\nhello\n1\n"),
        (
            "let a = resume true\n            let b = resume false\n            return a + b",
            "resume 0",
            "1\nhello\n2\nhello\n0\nhello\n0\nhello\n2\nhello\n0\nhello\n4\n",
        ),
        ("abort 9", "resume 0", "9\n"),
        ("return resume true", "abort 8", "1\n8\n"),
    ],
)
def test_handler_for_managed_destructuring_after_guard(
    tmp_path: Path, handler: str, next_handler: str, expected: str
) -> None:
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
fn route(callback: Callable[int32] & {Choice}, text: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in 1..3:
                match value:
                    number if perform Choice.guard() => print(number)
                    _ => print(0)
                let (label, count) = (text, value)
                perform Choice.next()
                print(label)
            return resume 1
fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume 0
        effect Choice.guard():
            HANDLER
        effect Choice.next() => NEXT_HANDLER
    print(result)
""".replace("NEXT_HANDLER", next_handler).replace("HANDLER", handler),
        expected,
        input_data="hello\n",
    )


@pytest.mark.parametrize(
    ("control", "expected"), [("break", "\nhello\nouter\n1\n"), ("continue", "\nhello\n\nhello\nouter\n1\n")]
)
def test_handler_for_managed_destructuring_loop_exit(tmp_path: Path, control: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, text: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let label: string = 'outer'
            for value in 1..3:
                match value:
                    number if perform Choice.guard() => print('')
                    _ => print('')
                let (label, count) = (text, value)
                print(label)
                CONTROL
            print(label)
            return resume 1
fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
    print(result)
""".replace("CONTROL", control),
        expected,
        input_data="hello\n",
    )


def test_handler_for_managed_destructuring_stays_stack_bounded(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}, text: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in 0..50000:
                match value:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                let (label, count) = (text, value)
            return resume 1
fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
    print(text)
    print(result)
""",
        "hello\n1\n",
        input_data="hello\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 0", "2\n2\n1\n"),
        ("let a = resume 0\n            let b = resume 0\n            return a + b", "2\n2\n2\n2\n2\n2\n4\n"),
        ("abort 9", "9\n"),
    ],
)
def test_handler_for_list_destructuring_survives_effect(tmp_path: Path, handler: str, expected: str) -> None:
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
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}, items: list[int32]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in 1..3:
                match value:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                let (copy, count) = (items, value)
                perform Choice.next()
                print(int32(len(copy)))
            return resume 1
fn main() -> None:
    let items: list[int32] = [1, 2]
    let result: int32 = handle route(choose, items):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


def test_handler_for_destructured_list_snapshots_before_effect(tmp_path: Path) -> None:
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
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}, items: list[int32]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in 1..2:
                match value:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                let held = (items, value)
                let (copy, count) = held
                perform Choice.next()
                print(int32(len(copy)))
            return resume 1
fn main() -> None:
    let items: list[int32] = [1, 2]
    let result: int32 = handle route(choose, items):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            items.append(3)
            return resume 0
    print(int32(len(items)))
    print(result)
""",
        "2\n3\n1\n",
    )


def test_clause_outer_condition_wraps_optional_resume_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> Option[string]:
        ...
    fn second() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    perform Choice.first()
    return 7

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            if perform Choice.second():
                return resume label
            else:
                return resume None

fn main() -> None:
    let label: string = input()
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume None
        effect Choice.second() => resume true
    print(result)
""",
        "7\n",
        input_data="owned\n",
    )


def test_clause_condition_after_outer_perform_wraps_optional_resume_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> Option[string]:
        ...
    fn second() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    perform Choice.first()
    return 7

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let selected: bool = perform Choice.second()
            if selected:
                return resume label
            else:
                return resume None

fn main() -> None:
    let label: string = input()
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume None
        effect Choice.second() => resume true
    print(result)
""",
        "7\n",
        input_data="owned\n",
    )


@pytest.mark.parametrize(
    ("outer", "expected"),
    [
        ("effect Choice.second() => resume true", "outer\n11\n"),
        (
            "effect Choice.second():\n            let first: int32 = resume true\n            let second: int32 = resume false\n            return first + second",
            "outer\n23\n",
        ),
    ],
)
def test_clause_condition_performs_to_outer_handler(tmp_path: Path, outer: str, expected: str) -> None:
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
            if perform Choice.second():
                print(label)
                return resume 1
            else:
                return resume 2

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        OUTER_CLAUSE
    print(result)
""".replace("OUTER_CLAUSE", outer),
        expected,
    )


def test_clause_condition_preserves_pure_prefix_before_outer_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn prefix() -> int32:
    print('prefix')
    return 1

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            if prefix() < perform Choice.second():
                print(label)
                return resume 1
            else:
                return resume 2

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""",
        "prefix\nouter\n11\n",
    )


@pytest.mark.parametrize(("selected", "expected"), [("true", "outer\n11\n"), ("false", "12\n")])
def test_clause_condition_falls_through_after_outer_perform(tmp_path: Path, selected: str, expected: str) -> None:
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
            if perform Choice.second():
                print(label)
                return resume 1
            return resume 2

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume SELECTED
    print(result)
""".replace("SELECTED", selected),
        expected,
    )


def test_managed_clause_condition_performs_to_outer_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> string:
        ...
    fn second() -> bool:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[string] & {Choice}, label: string) -> string & {Choice}:
    return handle callback():
        effect Choice.first():
            if perform Choice.second():
                print(label)
                return resume 'owned'
            else:
                return resume 'other'

fn main() -> None:
    let label: string = 'outer'
    let result: string = handle route(choose, label):
        effect Choice.first() => resume 'fallback'
        effect Choice.second() => resume true
    print(result)
""",
        "outer\nowned\n",
    )


@pytest.mark.parametrize(
    ("outer", "expected"),
    [
        ("effect Choice.second() => resume 2", "outer\n12\n"),
        (
            "effect Choice.second():\n            let first: int32 = resume 2\n            let second: int32 = resume 3\n            return first + second",
            "outer\nouter\n25\n",
        ),
    ],
)
def test_clause_branch_performs_to_outer_handler(tmp_path: Path, outer: str, expected: str) -> None:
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
            if true:
                let answer: int32 = perform Choice.second()
                print(label)
                return resume answer
            else:
                return resume 0

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        OUTER_CLAUSE
    print(result)
""".replace("OUTER_CLAUSE", outer),
        expected,
    )


def test_clause_else_branch_performs_to_outer_handler(tmp_path: Path) -> None:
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
            if false:
                return resume 0
            else:
                let answer: int32 = perform Choice.second()
                print(label)
                return resume answer

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""",
        "outer\n12\n",
    )


def test_managed_clause_branch_retains_outer_performed_string(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> string:
        ...

fn choose() -> string & {Choice}:
    let picked: int32 = perform Choice.first()
    return `tag:{picked}`

fn route(callback: Callable[string] & {Choice}, label: string) -> string & {Choice}:
    return handle callback():
        effect Choice.first():
            if true:
                let answer: string = perform Choice.second()
                print(label)
                return resume int32(len(answer))
            else:
                return resume 0

fn main() -> None:
    let label: string = 'outer'
    let result: string = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 'owned'
    print(result)
""",
        "outer\ntag:5\n",
    )


def test_clause_branch_returns_outer_perform_result(tmp_path: Path) -> None:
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
            if true:
                return perform Choice.second()
            else:
                return 0

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""",
        "2\n",
    )


def test_clause_branch_releases_pure_managed_binding(tmp_path: Path) -> None:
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
            let values: list[int32] = [1, 2]
            if true:
                return resume int32(len(values))
            else:
                return resume 0

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 3
    print(result)
""",
        "5\n",
    )


def test_direct_clause_branch_releases_pure_managed_binding(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let values: list[int32] = [1, 2]
            if true:
                return resume int32(len(values))
            else:
                return resume 0
    print(result)
""",
        "12\n",
    )


def test_direct_managed_clause_branch_releases_pure_list_binding(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> string & {Choice}:
    let picked: int32 = perform Choice.pick()
    return `tag:{picked}`

fn main() -> None:
    let result: string = handle choose():
        effect Choice.pick():
            let values: list[int32] = [1, 2]
            if true:
                return resume int32(len(values))
            else:
                return resume 0
    print(result)
""",
        "tag:2\n",
    )


@pytest.mark.parametrize(("flag", "expected"), [("true", "12\n"), ("false", "11\n")])
def test_clause_branch_assignment_waits_for_effectful_call(tmp_path: Path, flag: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.second()

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let selected: int32 = 0
            if FLAG:
                selected := pick()
            else:
                selected := 1
            return resume selected

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""".replace("FLAG", flag),
        expected,
    )

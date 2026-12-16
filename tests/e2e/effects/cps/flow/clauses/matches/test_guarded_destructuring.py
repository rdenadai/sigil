"""Destructuring around a suspending match guard for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_handler_loop_guarded_arm_with_effectful_coalesce(tmp_path: Path) -> None:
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
fn route(callback: Callable[int32] & {Choice}, source: Option[int32]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in 1..2:
                match (item, 2, 3):
                    (head, ...tail) if perform Choice.guard() => source ?? perform Choice.next()
                    _ => 0
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose, None):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next() => resume 2
    print(result)
""",
        "1\n",
    )


def test_handler_guarded_arm_with_effectful_optional_method(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
class Box:
    pub fn get(self, value: int32) -> int32:
        print(value)
        return value
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, box: Option[Box]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match 1:
                1 if perform Choice.guard() => box?.get(perform Choice.next())
                _ => None
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose, Box()):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next() => resume 2
    print(result)
""",
        "2\n1\n",
    )


def test_handler_consecutive_effectful_match_subjects(tmp_path: Path) -> None:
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
            match (perform Choice.next(), 2, 3):
                (value, ...tail) if perform Choice.guard() => print(value)
                _ => print(0)
            match (perform Choice.next(), 3, 4):
                (value, ...tail) if perform Choice.guard() => print(value)
                _ => print(0)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next() => resume 2
    print(result)
""",
        "2\n2\n1\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume true", "hello\nhello\nhello\n1\n"),
        (
            "let first = resume true\n            let second = resume true\n            return first + second",
            "hello\nhello\nhello\nhello\nhello\n2\n",
        ),
        ("abort 7", "hello\n7\n"),
    ],
)
def test_handler_destructuring_before_guard_and_binding_after(tmp_path: Path, handler: str, expected: str) -> None:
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
            let (before, _) = (text, 2)
            print(before)
            match 1:
                value if perform Choice.guard() => print(before)
                _ => print('skip')
            let after = text
            print(after)
            return resume 1
fn main() -> None:
    let text = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume 0
        effect Choice.guard():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
        input_data="hello\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume text", "1\n"),
        ("let first = resume text\n            let second = resume text\n            return first + second", "2\n"),
        ("abort 7", "7\n"),
    ],
)
def test_guarded_coalesce_arm_releases_managed_result(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> string:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, source: Option[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match 1:
                1 if perform Choice.guard() => source ?? perform Choice.next()
                _ => 'fallback'
            return resume 1
fn main() -> None:
    let text = input()
    let result: int32 = handle route(choose, None):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
        input_data="hello\n",
    )


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("match 1:\n                1 if perform Choice.guard() => 2\n                _ => 0", "1\n"),
        (
            "match 1:\n                1 if perform Choice.guard() => print(1)\n                _ => print(0)"
            "\n            if true:\n                let value = source ?? perform Choice.next()\n                print(value)",
            "1\n2\n1\n",
        ),
        (
            "match 1:\n                1 if perform Choice.guard() => print(1)\n                _ => print(0)"
            "\n            if true:\n                let (value, _) = (perform Choice.next(), 5)\n                print(value)",
            "1\n2\n1\n",
        ),
    ],
)
def test_handler_guard_with_following_expressions(tmp_path: Path, body: str, expected: str) -> None:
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
fn route(callback: Callable[int32] & {Choice}, source: Option[int32]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            BODY
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose, None):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next() => resume 2
    print(result)
""".replace("BODY", body),
        expected,
    )


def test_handler_destructuring_after_guard_outside_loop(tmp_path: Path) -> None:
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
            match 1:
                number if perform Choice.guard() => print(number)
                _ => print(0)
            let (value, _) = (text, 2)
            print(value)
            return resume 1
fn main() -> None:
    let text = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
    print(result)
""",
        "1\nhello\n1\n",
        input_data="hello\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("let first = resume 2\n            let second = resume 3\n            return first + second", "1\n2\n3\n2\n"),
        ("abort 7", "1\n7\n"),
    ],
)
def test_handler_loop_coalesce_resumes_and_abort(tmp_path: Path, handler: str, expected: str) -> None:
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
fn route(callback: Callable[int32] & {Choice}, source: Option[int32]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in 1..2:
                match item:
                    number if perform Choice.guard() => print(number)
                    _ => print(0)
                let value = source ?? perform Choice.next()
                print(value)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose, None):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


def test_conditional_destructuring_restores_shadow_after_guard(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, value: string, other: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match 1:
                number if perform Choice.guard() => print(number)
                _ => print(0)
            if true:
                let (value, _) = ('inside', 2)
                print(value)
                let (other, _) = ('deeper', 3)
                print(other)
            print(value)
            print(other)
            return resume 1
fn main() -> None:
    let value = input()
    let result: int32 = handle route(choose, value, value):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
    print(result)
""",
        "1\ninside\ndeeper\noutside\noutside\n1\n",
        input_data="outside\n",
    )


def test_sequential_effectful_match_guards_share_suffix_across_resumes(tmp_path: Path) -> None:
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
            match text:
                text if perform Choice.guard() => print(text)
                _ => print('skip')
            match 1:
                number if perform Choice.guard() => print(number)
                _ => print(0)
            print(text)
            return resume 1
fn main() -> None:
    let text = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume 0
        effect Choice.guard():
            let first = resume true
            let second = resume false
            return first + second
    print(result)
""",
        "hello\n1\nhello\n0\nhello\nskip\n1\nhello\n0\nhello\n4\n",
        input_data="hello\n",
    )


def test_handler_loop_effectful_destructuring_call_after_guard(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
fn pair() -> tuple[int32, int32] & {Choice}:
    return (perform Choice.next(), 4)
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in 1..2:
                match item:
                    number if perform Choice.guard() => print(number)
                    _ => print(0)
                let (value, _) = pair()
                print(value)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next() => resume 3
    print(result)
""",
        "1\n3\n1\n",
    )


@pytest.mark.parametrize(("argument", "expected"), [("None", "0\n1\n"), ("Box()", "next\n3\n1\n")])
def test_handler_loop_optional_method_after_guard(tmp_path: Path, argument: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
class Box:
    pub fn get(self, value: int32) -> int32:
        return value + 1
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, source: Option[Box]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in 1..2:
                match item:
                    number if perform Choice.guard() => print(0)
                    _ => print(0)
                let value = source?.get(perform Choice.next()) ?? 0
                print(value)
            return resume 1
fn main() -> None:
    let source: Option[Box] = ARGUMENT
    let result: int32 = handle route(choose, source):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            print('next')
            return resume 2
    print(result)
""".replace("ARGUMENT", argument),
        "0\n" + expected,
    )


@pytest.mark.parametrize(
    ("expression", "argument", "expected"),
    [
        ("source ?? perform Choice.next()", "None", "1\nnext\n2\n1\n"),
        ("source ?? perform Choice.next()", "8", "1\n8\n1\n"),
    ],
)
def test_handler_loop_coalesce_after_guard(tmp_path: Path, expression: str, argument: str, expected: str) -> None:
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
fn route(callback: Callable[int32] & {Choice}, source: Option[int32]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in 1..2:
                match item:
                    number if perform Choice.guard() => print(number)
                    _ => print(0)
                let value = EXPRESSION
                print(value)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose, ARGUMENT):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            print('next')
            return resume 2
    print(result)
""".replace("EXPRESSION", expression).replace("ARGUMENT", argument),
        expected,
    )


@pytest.mark.parametrize("loop", [False, True])
def test_handler_conditional_destructuring_after_guard(tmp_path: Path, loop: bool) -> None:
    match = """match 1:
                number if perform Choice.guard() => print(number)
                _ => print(0)"""
    body = """if true:
                let (value, _) = (4, 5)
                print(value)"""
    statements = f"{match}\n            {body}"
    if loop:
        statements = "for item in 1..2:\n                " + statements.replace("\n", "\n    ")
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
            STATEMENTS
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
    print(result)
""".replace("STATEMENTS", statements),
        "1\n4\n1\n",
    )


@pytest.mark.parametrize(("arm", "expected"), [("0", "1\n"), ("perform Choice.next()", "next\n1\n")])
def test_handler_loop_guard_arm_expression(tmp_path: Path, arm: str, expected: str) -> None:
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
            for item in 1..2:
                match item:
                    number if perform Choice.guard() => ARM
                    _ => 0
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            print('next')
            return resume 2
    print(result)
""".replace("ARM", arm),
        expected,
    )


def test_handler_loop_nested_record_and_wildcard_after_guard(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Box:
    value: string
effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, text: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in 1..2:
                match item:
                    number if perform Choice.guard() => print(number)
                    _ => print(0)
                let (Box { value }, _) = (Box { value: text }, item)
                print(value)
            return resume 1
fn main() -> None:
    let text = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
    print(result)
""",
        "1\nhello\n1\n",
        input_data="hello\n",
    )

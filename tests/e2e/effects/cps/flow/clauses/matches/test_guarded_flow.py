"""Handler control flow following a suspending match guard for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume text", "1\nhello\n1\n"),
        (
            "let first = resume text\n            let second = resume text\n            return first + second",
            "1\nhello\nhello\n2\n",
        ),
        ("abort 7", "1\n7\n"),
    ],
)
def test_suspending_for_after_guard_retains_managed_values(tmp_path: Path, handler: str, expected: str) -> None:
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
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match 1:
                value if perform Choice.guard() => print(value)
                _ => print(0)
            for item in 1..2:
                let (value, _) = (perform Choice.next(), item)
                print(value)
            return resume 1
fn main() -> None:
    let text = input()
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
        input_data="hello\n",
    )


def test_suspending_for_after_guard_is_stack_bounded(tmp_path: Path) -> None:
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
            for item in 1..50001:
                let (value, _) = (perform Choice.next(), item)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next() => resume 2
    print(result)
""",
        "1\n1\n",
    )


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            "for item in 1..2:\n                let (value, _) = (perform Choice.next(), item)"
            "\n                print(value)",
            "1\n2\n1\n",
        ),
        (
            "try:\n                let (value, _) = (perform Choice.next(), 2)\n                print(value)"
            "\n            finally:\n                print(3)\n            print(4)",
            "1\n2\n3\n4\n3\n1\n",
        ),
        (
            "loop true:\n                let (value, _) = (2, 3)\n                print(value)\n                break",
            "1\n2\n1\n",
        ),
        (
            "try:\n                const value = 2\n                print(value)\n            finally:\n                print(3)",
            "1\n2\n3\n1\n",
        ),
    ],
)
def test_handler_suspending_control_flow_after_guard(tmp_path: Path, body: str, expected: str) -> None:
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
            BODY
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next() => resume 2
    print(result)
""".replace("BODY", body),
        expected,
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume true", "hello\nhello\nhello\ncleanup\nafter\n1\n"),
        (
            "let first = resume true\n            let second = resume true\n            return first + second",
            "hello\nhello\nhello\ncleanup\nafter\nhello\nhello\nhello\ncleanup\nafter\n2\n",
        ),
        ("abort 7", "7\n"),
    ],
)
def test_guard_then_pure_loop_and_finally_preserve_order(tmp_path: Path, handler: str, expected: str) -> None:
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
                value if perform Choice.guard() => print(value)
                _ => print('skip')
            for item in 1..2:
                let (value, _) = (text, item)
                print(value)
            try:
                let (value, _) = (text, 2)
                print(value)
            finally:
                print('cleanup')
            print('after')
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
    ("body", "expected"),
    [
        (
            "match (1, 2, 3):\n                (head, ...tail) if perform Choice.guard() => print(head)"
            "\n                _ => print(0)\n            for item in 1..2:"
            "\n                let (value, _) = (item, 2)\n                print(value)",
            "1\n1\n1\n",
        ),
        (
            "match (1, 2, 3):\n                (head, ...tail) if perform Choice.guard() => print(head)"
            "\n                _ => print(0)\n            try:"
            "\n                let (value, _) = (1, 2)\n                print(value)"
            "\n            finally:\n                print(3)",
            "1\n1\n3\n1\n",
        ),
        (
            "match (1, 2, 3):\n                (head, ...tail) if perform Choice.guard()"
            " => source ?? perform Choice.next()\n                _ => 0",
            "1\n",
        ),
    ],
)
def test_handler_guard_followed_by_control_flow(tmp_path: Path, body: str, expected: str) -> None:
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


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume inside", "1\ninside\noutside\n1\n"),
        (
            "let first = resume inside\n            let second = resume inside\n            return first + second",
            "1\ninside\noutside\ninside\noutside\n2\n",
        ),
        ("abort 7", "1\n7\n"),
    ],
)
def test_handler_conditional_effectful_binding_restores_shadow(tmp_path: Path, handler: str, expected: str) -> None:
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
fn route(callback: Callable[int32] & {Choice}, value: string, source: Option[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match 1:
                1 if perform Choice.guard() => print(1)
                _ => print(0)
            if true:
                let value = source ?? perform Choice.next()
                print(value)
            print(value)
            return resume 1
fn main() -> None:
    let outside = input()
    let inside = input()
    let result: int32 = handle route(choose, outside, None):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
        input_data="outside\ninside\n",
    )

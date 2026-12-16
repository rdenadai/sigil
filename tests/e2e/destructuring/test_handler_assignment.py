"""Handler assignment coverage for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume (`new {1}`, 3)", "new 1\n3\n1\n"),
        (
            "let a = resume (`new {1}`, 3)\n            let b = resume (`new {1}`, 4)\n            return a + b",
            "new 1\n3\nnew 1\n4\n2\n",
        ),
        ("abort 9", "9\n"),
    ],
)
def test_handler_destructuring_assignment_after_suspending_guard(tmp_path, handler, expected):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn pick() -> tuple[string, int32]:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let label = `old {0}`
            let count = 0
            for value in 1..2:
                match value:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                (label, count) := perform Choice.pick()
                print(label)
                print(count)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.pick():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 3", "new 1\n3\n1\n"),
        ("let a = resume 3\n            let b = resume 4\n            return a + b", "new 1\n3\nnew 1\n4\n2\n"),
        ("abort 9", "9\n"),
    ],
)
def test_handler_destructuring_assignment_with_effect_inside_tuple(tmp_path, handler, expected):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn pick() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let label = `old {0}`
            let count = 0
            for value in 1..2:
                match value:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                (label, count) := (`new {1}`, perform Choice.pick())
                print(label)
                print(count)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.pick():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


def test_handler_aborted_destructuring_assignment_keeps_destinations(tmp_path):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn pick() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let label = `old {0}`
            let count = 2
            try:
                for value in 1..2:
                    match value:
                        number if perform Choice.guard() => noop()
                        _ => noop()
                    (label, count) := (`new {1}`, perform Choice.pick())
                return resume 1
            finally:
                print(label)
                print(count)
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.pick():
            abort 9
    print(result)
""",
        "old 0\n2\nold 0\n2\n9\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume pair", "hello\n3\n1\n"),
        ("let a = resume pair\n            let b = resume pair\n            return a + b", "hello\n3\nhello\n3\n2\n"),
        ("abort 9", "9\n"),
    ],
)
def test_record_rest_assignment_after_suspending_guard(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """record Pair:
    label: string
    count: int32
record Rest:
    count: int32
effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn pair() -> Pair:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let label = `old {0}`
            let rest: Rest = Rest { count: 0 }
            for value in 1..2:
                match value:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                Pair { label, ...rest: Rest } := perform Choice.pair()
                print(label)
                print(rest.count)
            return resume 1
fn main() -> None:
    let text: string = input()
    let pair: Pair = Pair { label: text, count: 3 }
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.pair():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
        input_data="hello\n",
    )

"""Handler aggregate bindings for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("kind", "member"),
    [
        ("union[int32, string]", "7"),
        ("union[int32, string]", "text"),
        ("Result[int32, string]", "Ok(7)"),
        ("Result[int32, string]", "Err(text)"),
        ("array[string, 1]", "![text]"),
        ("Box[string]", "Box[string] { item: text }"),
        ("Callable[int32]", "lambda -> int32 => int32(len(text))"),
        ("Iterator[int32]", "iter(range(1, 3))"),
        ("Reader", "Worker()"),
    ],
)
@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 0", "1\n"),
        ("let a = resume 0\n            let b = resume 0\n            return a + b", "2\n"),
        ("abort 9", "9\n"),
    ],
)
def test_tuple_binding_survives_handler_suspension(
    tmp_path: Path, kind: str, member: str, handler: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """record Box[T]:
    item: T
protocol Reader:
    fn read(self) -> int32:
        ...
class Worker:
    fn read(self) -> int32:
        return 1
effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
fn consume(value: KIND) -> None:
    return None
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}, value: KIND) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in 1..2:
                match item:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                const (copy, count) = (value, item)
                perform Choice.next()
                consume(copy)
            return resume 1
fn main() -> None:
    let text: string = input()
    let value: KIND = MEMBER
    let result: int32 = handle route(choose, value):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            HANDLER
    print(result)
""".replace("KIND", kind)
        .replace("MEMBER", member)
        .replace("HANDLER", handler),
        expected,
        input_data="hello\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 0", "inner 2\nouter 1\n1\n"),
        (
            "let a = resume 0\n            let b = resume 0\n            return a + b",
            "inner 2\nouter 1\ninner 2\nouter 1\n2\n",
        ),
        ("abort 9", "9\n"),
    ],
)
@pytest.mark.parametrize("control", ["", "break", "continue"])
def test_pure_shadow_after_suspending_guard(tmp_path: Path, handler: str, expected: str, control: str) -> None:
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
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let label = `outer {1}`
            for item in 1..2:
                match item:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                let label = `inner {2}`
                perform Choice.next()
                print(label)
                CONTROL
            print(label)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler).replace("CONTROL", control or "noop()"),
        expected,
    )

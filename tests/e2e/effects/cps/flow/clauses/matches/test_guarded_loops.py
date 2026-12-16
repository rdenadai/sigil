"""Suspending match guards in handler loops for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume true", "hello\nhello\n1\n"),
        (
            "let a = resume true\n            let b = resume false\n            return a + b",
            "hello\nhello\nfallback\nfallback\nhello\nfallback\n4\n",
        ),
        ("abort 9", "9\n"),
    ],
)
def test_handler_for_list_rest_guard_preserves_ownership(tmp_path: Path, handler: str, expected: str) -> None:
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
            for index in 0..2:
                match items:
                    [head, ...tail] if perform Choice.guard() => print(head)
                    _ => print('fallback')
            return resume 1
fn main() -> None:
    let items: list[string] = [input()]
    let result: int32 = handle route(choose, items):
        effect Choice.first() => resume 0
        effect Choice.guard():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
        input_data="hello\n",
    )


@pytest.mark.parametrize(("control", "expected"), [("break", "1\n2\n1\n"), ("continue", "1\n2\n3\n1\n")])
def test_handler_for_match_guard_followed_by_loop_control(tmp_path: Path, control: str, expected: str) -> None:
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
            for index in 1..4:
                match index:
                    number if perform Choice.guard() => print(number)
                    _ => print(0)
                if index == 2:
                    CONTROL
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
    ("box", "handler", "expected"),
    [
        ("Box()", "let a = resume 1\n            let b = resume 0\n            return a + b", "7\n8\n2\n"),
        ("None", "let a = resume 11\n            let b = resume 0\n            return a + b", "7\n8\n2\n"),
        ("Box()", "abort 9", "9\n"),
        ("None", "abort 9", "9\n"),
    ],
)
def test_handler_match_optional_guard_effectful_fallback(tmp_path: Path, box: str, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn pick() -> int32:
        ...
    fn fallback() -> int32:
        ...
class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, box: Option[Box]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match 1:
                1 if (box?.add(perform Choice.pick()) ?? perform Choice.fallback()) > 10 => print(7)
                _ => print(8)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose, BOX):
        effect Choice.first() => resume 0
        effect Choice.pick():
            HANDLER
        effect Choice.fallback():
            HANDLER
    print(result)
""".replace("BOX", box).replace("HANDLER", handler),
        expected,
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume true", "hello\nworld\n1\n"),
        (
            "let a = resume true\n            let b = resume false\n            return a + b",
            "hello\nworld\nno\nno\nworld\nno\n4\n",
        ),
        ("abort 9", "9\n"),
    ],
)
def test_handler_for_managed_elements_survive_effectful_match_guard(
    tmp_path: Path, handler: str, expected: str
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
fn route(callback: Callable[int32] & {Choice}, items: list[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in items:
                match value:
                    text if perform Choice.guard() => print(text)
                    _ => print('no')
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


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 2", "1\n2\n1\n"),
        ("let a = resume 2\n            let b = resume 3\n            return a + b", "1\n2\n2\n4\n"),
        ("abort 9", "1\n9\n"),
    ],
)
def test_handler_for_perform_after_effectful_match(tmp_path: Path, handler: str, expected: str) -> None:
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
                perform Choice.next()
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
        ("return resume true", "1\n2\n42\n1\n"),
        (
            "let a = resume true\n            let b = resume false\n            return a + b",
            "1\n2\n42\n0\n42\n0\n2\n42\n0\n42\n4\n",
        ),
        ("abort 9", "9\n"),
    ],
)
def test_handler_for_guard_restores_shadowed_iterator(tmp_path: Path, handler: str, expected: str) -> None:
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
            let value: int32 = 42
            for value in 1..3:
                match value:
                    number if perform Choice.guard() => print(number)
                    _ => print(0)
            print(value)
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


@pytest.mark.parametrize(
    ("handler", "expected"), [("resume true", "1\n2\ncleanup\ncleanup\ncleanup\n1\n"), ("abort 9", "cleanup\n9\n")]
)
def test_handler_for_match_guard_runs_finally(tmp_path: Path, handler: str, expected: str) -> None:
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
            try:
                for value in 1..3:
                    match value:
                        number if perform Choice.guard() => print(number)
                        _ => print(0)
                return resume 1
            finally:
                print('cleanup')
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )

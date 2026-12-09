"""Handler finally blocks that suspend for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("flag", "handler", "expected"),
    [
        ("true", "return resume 2", "1\n2\ncleanup\nafter\ncleanup\n1\n"),
        (
            "true",
            "let first = resume 2\n            let second = resume 3\n            return first + second",
            "1\n2\ncleanup\nafter\n3\ncleanup\nafter\ncleanup\n2\n",
        ),
        ("true", "abort 7", "1\ncleanup\n7\n"),
        ("false", "abort 7", "1\n5\ncleanup\nafter\n1\n"),
    ],
)
def test_finally_with_effectful_call_in_protected_block(tmp_path: Path, flag: str, handler: str, expected: str) -> None:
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
fn get(flag: bool) -> int32 & {Choice}:
    if flag:
        return perform Choice.next()
    return 5
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match 1:
                value if perform Choice.guard() => print(value)
                _ => print(0)
            try:
                let (value, _) = (get(FLAG), 2)
                print(value)
            finally:
                print('cleanup')
            print('after')
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            HANDLER
    print(result)
""".replace("FLAG", flag).replace("HANDLER", handler),
        expected,
    )


def test_finally_with_discarded_perform(tmp_path: Path) -> None:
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
            try:
                perform Choice.next()
            finally:
                print('cleanup')
            print('after')
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next() => resume 2
    print(result)
""",
        "1\ncleanup\nafter\ncleanup\n1\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 3", "1\n2\n3\ncleanup\nafter\ncleanup\ncleanup\n1\n"),
        ("abort 7", "1\ncleanup\ncleanup\n7\n"),
    ],
)
def test_finally_effectful_call_then_perform(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
    fn second() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn get() -> int32 & {Choice}:
    return perform Choice.next()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match 1:
                value if perform Choice.guard() => print(value)
                _ => print(0)
            try:
                let (first, second) = (get(), perform Choice.second())
                print(first)
                print(second)
            finally:
                print('cleanup')
            print('after')
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next() => resume 2
        effect Choice.second():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


def test_finally_assignment_is_visible_to_suffix_after_resume(tmp_path: Path) -> None:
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
            let seen: int32 = 0
            match 1:
                value if perform Choice.guard() => print(value)
                _ => print(0)
            try:
                let (value, _) = (perform Choice.next(), 2)
                print(value)
            finally:
                seen := 42
            print(seen)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next() => resume 2
    print(result)
""",
        "1\n2\n42\n1\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 2", "1\nchanged\n1\n"),
        (
            "let first = resume 2\n            let second = resume 3\n            return first + second",
            "1\nchanged\nchanged\n2\n",
        ),
        ("abort 7", "1\n7\n"),
    ],
)
@pytest.mark.parametrize("source", ["perform Choice.next()", "get()"])
def test_finally_managed_assignment_after_resume(tmp_path: Path, handler: str, expected: str, source: str) -> None:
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
fn get() -> int32 & {Choice}:
    return perform Choice.next()
fn route(callback: Callable[int32] & {Choice}, initial: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let text = initial
            match 1:
                value if perform Choice.guard() => print(value)
                _ => print(0)
            try:
                let (value, _) = (SOURCE, 2)
            finally:
                text := 'changed'
            print(text)
            return resume 1
fn main() -> None:
    let initial = input()
    let result: int32 = handle route(choose, initial):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler).replace("SOURCE", source),
        expected,
        input_data="original\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume text", "1\nhello\ncleanup\nafter\ncleanup\n1\n"),
        (
            "let first = resume text\n            let second = resume text\n            return first + second",
            "1\nhello\ncleanup\nafter\nhello\ncleanup\nafter\ncleanup\n2\n",
        ),
        ("abort 7", "1\ncleanup\n7\n"),
    ],
)
def test_suspending_finally_after_guard_preserves_order(tmp_path: Path, handler: str, expected: str) -> None:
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
            try:
                let (value, _) = (perform Choice.next(), 2)
                print(value)
            finally:
                print('cleanup')
            print('after')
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


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("resume 2", "1\n2\ncaptured\nlater\ncaptured\n1\n"),
        ("abort 7", "1\ncaptured\n7\n"),
    ],
)
def test_finally_capture_and_suspending_suffix(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
    fn later() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match 1:
                value if perform Choice.guard() => print(value)
                _ => print(0)
            try:
                let (value, _) = (perform Choice.next(), 3)
                print(value)
            finally:
                print(label)
            let later = perform Choice.later()
            print('later')
            return resume 1
fn main() -> None:
    let label = input()
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next() => HANDLER
        effect Choice.later() => resume 4
    print(result)
""".replace("HANDLER", handler),
        expected,
        input_data="captured\n",
    )


def test_successive_suspending_finally_blocks(tmp_path: Path) -> None:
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
            try:
                let (value, _) = (perform Choice.next(), 3)
                print(value)
            finally:
                print('first')
            try:
                let (other, _) = (perform Choice.next(), 4)
                print(other)
            finally:
                print('second')
            print('after')
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next() => resume 2
    print(result)
""",
        "1\n2\nfirst\n2\nsecond\nafter\nsecond\nfirst\n1\n",
    )

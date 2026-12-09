"""Finally cleanup in effect handler flow for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("perform Choice.next()", "second_value()"),
        ("next_value()", "second_value()"),
    ],
)
@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 3", "2\n3\ncleanup\nafter\ncleanup\ncleanup\n1\n"),
        ("resume 3\n            return resume 4", "2\n3\ncleanup\nafter\n2\n4\ncleanup\nafter\ncleanup\ncleanup\n1\n"),
        ("abort 7", "cleanup\ncleanup\n7\n"),
    ],
)
def test_finally_with_perform_and_call_combinations(
    tmp_path: Path, first: str, second: str, handler: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn next() -> int32:
        ...
    fn second() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn next_value() -> int32 & {Choice}:
    return perform Choice.next()
fn second_value() -> int32 & {Choice}:
    return perform Choice.second()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            try:
                let first = FIRST
                let second = SECOND
                print(first)
                print(second)
            finally:
                print('cleanup')
            print('after')
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.next() => resume 2
        effect Choice.second():
            HANDLER
    print(result)
""".replace("FIRST", first)
        .replace("SECOND", second)
        .replace("HANDLER", handler),
        expected,
    )


def test_two_sequential_finally_blocks_in_handler(tmp_path: Path) -> None:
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
            try:
                let first = perform Choice.next()
                print(first)
            finally:
                print('first cleanup')
            try:
                let second = perform Choice.next()
                print(second)
            finally:
                print('second cleanup')
            print('after')
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.next() => resume 2
    print(result)
""",
        "2\nfirst cleanup\n2\nsecond cleanup\nafter\nsecond cleanup\nfirst cleanup\n1\n",
    )


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        ("break", "0\n2\ncleanup\nafter\ncleanup\n1\n"),
        ("continue", "0\n2\ncleanup\n1\n2\ncleanup\nafter\ncleanup\ncleanup\n1\n"),
    ],
)
def test_handler_loop_control_runs_finally_before_exit(tmp_path: Path, action: str, expected: str) -> None:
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
            for index in 0..2:
                print(index)
                try:
                    let value = perform Choice.next()
                    print(value)
                    ACTION
                finally:
                    print('cleanup')
                print('unreachable')
            print('after')
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.next() => resume 2
    print(result)
""".replace("ACTION", action),
        expected,
    )


def test_finally_in_handler_conditional_loop_after_guard(tmp_path: Path) -> None:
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
            let index = 0
            loop index < 2:
                index := index + 1
                try:
                    let value = perform Choice.next()
                    print(value)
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
        "1\n2\ncleanup\nafter\n2\ncleanup\nafter\ncleanup\ncleanup\n1\n",
    )


def test_discarded_effectful_call_inside_handler_finally(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn next_value() -> int32 & {Choice}:
    return perform Choice.next()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            try:
                next_value()
            finally:
                print('cleanup')
            print('after')
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.next() => resume 2
    print(result)
""",
        "cleanup\nafter\ncleanup\n1\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 2", "2\ninner\n2\nouter\ninner\nouter\nouter\n1\n"),
        ("abort 7", "outer\n7\n"),
    ],
)
def test_nested_finally_in_handler_with_suspensions(tmp_path: Path, handler: str, expected: str) -> None:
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
            try:
                let first = perform Choice.next()
                try:
                    let second = perform Choice.next()
                    print(second)
                finally:
                    print('inner')
                print(first)
            finally:
                print('outer')
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


@pytest.mark.parametrize(
    ("handler", "expected"), [("return resume 2", "2\nprefix\nprefix\n1\n"), ("abort 7", "prefix\n7\n")]
)
def test_handler_finally_captures_binding_before_suspension(tmp_path: Path, handler: str, expected: str) -> None:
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
            try:
                let label = 'prefix'
                let value = perform Choice.next()
                print(value)
            finally:
                print(label)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


def test_finally_at_end_of_handler_loop_runs_before_next_iteration(tmp_path: Path) -> None:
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
            for index in 0..2:
                print(index)
                try:
                    let value = perform Choice.next()
                    print(value)
                finally:
                    print('cleanup')
            print('after loop')
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.next() => resume 2
    print(result)
""",
        "0\n2\ncleanup\n1\n2\ncleanup\nafter loop\ncleanup\ncleanup\n1\n",
    )


def test_finally_in_handler_loop_after_suspending_guard(tmp_path: Path) -> None:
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
            for index in 0..2:
                try:
                    let next = perform Choice.next()
                    print(next)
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
        "1\n2\ncleanup\nafter\n2\ncleanup\nafter\ncleanup\ncleanup\n1\n",
    )


@pytest.mark.parametrize(
    ("guard", "prefix"),
    [
        ("", ""),
        (
            "match 1:\n                value if perform Choice.guard() => print(value)\n                _ => print(0)\n            ",
            "let prefix = 3\n                ",
        ),
    ],
)
def test_sequential_finally_with_optional_guard_and_prefix(tmp_path: Path, guard: str, prefix: str) -> None:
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
            GUARDtry:
                PREFIXlet (value, _) = (perform Choice.next(), 2)
                print(value)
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
""".replace("GUARD", guard).replace("PREFIX", prefix),
        ("1\n" if guard else "") + "2\ncleanup\nafter\ncleanup\n1\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 3", "1\n2\n3\ncleanup\nafter\ncleanup\ncleanup\n1\n"),
        ("abort 7", "1\ncleanup\ncleanup\n7\n"),
    ],
)
def test_finally_with_two_suspensions(tmp_path: Path, handler: str, expected: str) -> None:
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
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match 1:
                value if perform Choice.guard() => print(value)
                _ => print(0)
            try:
                let (first, second) = (perform Choice.next(), perform Choice.second())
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

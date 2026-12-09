"""Destructuring in effect handler match clauses for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume true", "accepted\n1\n"),
        ("return resume false", "rejected\n1\n"),
        ("resume true\n            return resume false", "accepted\nrejected\n1\n"),
        ("abort 7", "7\n"),
    ],
)
def test_handler_guard_calls_effectful_function(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn guard_value() -> bool & {Choice}:
    return perform Choice.guard()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match 1:
                1 if guard_value() => print('accepted')
                _ => print('rejected')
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
    ("items", "handler", "expected"),
    [
        (
            "[input(), input()]",
            "let first = resume true\n            let second = resume false\n            return first + second",
            "hello 1\nfallback\n2\n",
        ),
        ("[input(), input()]", "abort 7", "7\n"),
        ("[]", "abort 7", "fallback\n1\n"),
    ],
)
def test_handler_match_list_rest_with_effectful_guard(tmp_path: Path, items: str, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}, items: list[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match items:
                [head, ...tail] if perform Choice.second() => print(`{head} {len(tail)}`)
                _ => print('fallback')
            return resume 1

fn main() -> None:
    let items: list[string] = ITEMS
    let result: int32 = handle route(choose, items):
        effect Choice.first() => resume 0
        effect Choice.second():
            HANDLER
    print(result)
""".replace("ITEMS", items).replace("HANDLER", handler),
        expected,
        input_data="hello\nworld\n",
    )


def test_handler_match_rejected_pure_guard_releases_bindings(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, items: list[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match items:
                [head, ...tail] if false => print(head)
                _ => perform Choice.second()
            return resume 1
fn main() -> None:
    let items: list[string] = [input(), input()]
    let result: int32 = handle route(choose, items):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""",
        "1\n",
        input_data="hello\nworld\n",
    )


def test_handler_match_effectful_guard_restores_shadowed_binding(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, items: list[string], head: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match items:
                [head, ...tail] if perform Choice.second() => print(head)
                _ => print(head)
            return resume 1
fn main() -> None:
    let items: list[string] = [input()]
    let outer: string = input()
    let result: int32 = handle route(choose, items, outer):
        effect Choice.first() => resume 0
        effect Choice.second() => resume false
    print(result)
""",
        "outside\n1\n",
        input_data="inside\noutside\n",
    )


def test_handler_match_selected_arm_restores_shadow_for_suffix(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, items: list[string], head: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match items:
                [head, ...tail] if perform Choice.second() => print(head)
                _ => print('fallback')
            print(head)
            return resume 1
fn main() -> None:
    let items: list[string] = [input()]
    let outer: string = input()
    let result: int32 = handle route(choose, items, outer):
        effect Choice.first() => resume 0
        effect Choice.second() => resume true
    print(result)
""",
        "inside\noutside\n1\n",
        input_data="inside\noutside\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        (
            "let first = resume true\n            let second = resume false\n            return first + second",
            "1+2i\nfallback\n2\n",
        ),
        ("abort 7", "7\n"),
    ],
)
def test_handler_match_complex_field_survives_guard(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """record Box:
    value: complex
effect Choice:
    fn first() -> int32:
        ...
    fn second() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, box: Box) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match box:
                Box { value } if perform Choice.second() => print(value)
                _ => print('fallback')
            return resume 1
fn main() -> None:
    let box = Box { value: complex(1.0, 2.0) }
    let result: int32 = handle route(choose, box):
        effect Choice.first() => resume 0
        effect Choice.second():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


def test_handler_match_complex_binding_survives_two_suspensions(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Box:
    value: complex
effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, box: Box) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match box:
                Box { value } if perform Choice.guard() => perform Choice.next()
                _ => print('fallback')
            return resume 1
fn main() -> None:
    let box = Box { value: complex(1.0, 2.0) }
    let result: int32 = handle route(choose, box):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            let first = resume 2
            let second = resume 3
            return first + second
    print(result)
""",
        "2\n",
    )


def test_handler_match_complex_binding_used_as_resume_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Box:
    value: complex
effect Choice:
    fn first() -> complex:
        ...
    fn guard() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    let result = perform Choice.first()
    print(result)
    return 1
fn route(callback: Callable[int32] & {Choice}, box: Box) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match box:
                Box { value } if perform Choice.guard() => resume value
                _ => resume complex(3.0, 4.0)
            return 0
fn main() -> None:
    let box = Box { value: complex(1.0, 2.0) }
    let result: int32 = handle route(choose, box):
        effect Choice.first() => resume complex(0.0, 0.0)
        effect Choice.guard() => resume true
    print(result)
""",
        "1+2i\n0\n",
    )


def test_handler_match_complex_binding_released_on_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Box:
    value: complex
effect Choice:
    fn first() -> int32:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, box: Box) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match box:
                Box { value } => abort 7
                _ => perform Choice.next()
            return resume 1
fn main() -> None:
    let box = Box { value: complex(1.0, 2.0) }
    let result: int32 = handle route(choose, box):
        effect Choice.first() => resume 0
        effect Choice.next() => resume 2
    print(result)
""",
        "7\n",
    )


def test_handler_match_complex_binding_across_effectful_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Box:
    value: complex
effect Choice:
    fn first() -> int32:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn read() -> int32 & {Choice}:
    return perform Choice.next()
fn route(callback: Callable[int32] & {Choice}, box: Box) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match box:
                Box { value } => read()
                _ => print('fallback')
            return resume 1
fn main() -> None:
    let box = Box { value: complex(1.0, 2.0) }
    let result: int32 = handle route(choose, box):
        effect Choice.first() => resume 0
        effect Choice.next():
            let first = resume 2
            let second = resume 3
            return first + second
    print(result)
""",
        "2\n",
    )


def test_handler_match_complex_binding_across_resumed_suspension(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Box:
    value: complex
effect Choice:
    fn first() -> complex:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    let number = perform Choice.first()
    perform Choice.next()
    print(number)
    return 1
fn route(callback: Callable[int32] & {Choice}, box: Box) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match box:
                Box { value } if perform Choice.guard() => resume value
                _ => resume complex(3.0, 4.0)
            return 0
fn main() -> None:
    let box = Box { value: complex(1.0, 2.0) }
    let result: int32 = handle route(choose, box):
        effect Choice.first() => resume complex(0.0, 0.0)
        effect Choice.guard() => resume true
        effect Choice.next():
            let first = resume 2
            let second = resume 3
            return first + second
    print(result)
""",
        "1+2i\n1+2i\n0\n",
    )

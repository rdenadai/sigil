"""Nested optional continuations for docs/examples/04-expert/20-effects.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("member", ["text", "items", "7", "None"])
@pytest.mark.parametrize(
    ("handler", "expected"),
    [("let a = resume value\n            let b = resume value\n            return a + b", "2\n"), ("abort 9", "9\n")],
)
def test_optional_union_with_multiple_managed_arms(tmp_path: Path, member: str, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: Option[union[int32, string, list[int32]]]) -> Option[union[int32, string, list[int32]]]:
        ...
fn choose(value: Option[union[int32, string, list[int32]]]) -> int32 & {Choice}:
    let selected: Option[union[int32, string, list[int32]]] = perform Choice.pick(value)
    return 1
fn main() -> None:
    let text: string = input()
    let items: list[int32] = [1, 2]
    let value: Option[union[int32, string, list[int32]]] = MEMBER
    let result: int32 = handle choose(value):
        effect Choice.pick(value):
            HANDLER
    print(len(text))
    print(len(items))
    print(result)
""".replace("MEMBER", member).replace("HANDLER", handler),
        "5\n2\n" + expected,
        input_data="hello\n",
    )


@pytest.mark.parametrize("member", ["text", "items", "7", "None"])
@pytest.mark.parametrize("argument", ["Ok(value)", "Err(4)"])
@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("let a = resume argument\n            let b = resume argument\n            return a + b", "2\n"),
        ("abort 9", "9\n"),
    ],
)
def test_result_with_optional_managed_union(
    tmp_path: Path, member: str, argument: str, handler: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[Option[union[int32, string, list[int32]]], int32]:
        ...
fn choose() -> int32 & {Choice}:
    let selected: Result[Option[union[int32, string, list[int32]]], int32] = perform Choice.pick()
    return 1
fn main() -> None:
    let text: string = input()
    let items: list[int32] = [1, 2]
    let value: Option[union[int32, string, list[int32]]] = MEMBER
    let argument: Result[Option[union[int32, string, list[int32]]], int32] = ARGUMENT
    let result: int32 = handle choose():
        effect Choice.pick():
            HANDLER
    print(len(text))
    print(len(items))
    print(result)
""".replace("MEMBER", member)
        .replace("ARGUMENT", argument)
        .replace("HANDLER", handler),
        "5\n2\n" + expected,
        input_data="hello\n",
    )


@pytest.mark.parametrize(
    ("argument", "handler", "expected"),
    [
        ("value", "abort 9", "1\n"),
        ("None", "let a = resume items\n            let b = resume text\n            return a + b", "fallback\n2\n"),
        ("None", "abort 9", "fallback\n9\n"),
    ],
)
def test_optional_managed_union_effectful_coalesce(tmp_path: Path, argument: str, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn fallback() -> union[int32, string, list[int32]]:
        ...
fn choose(value: Option[union[int32, string, list[int32]]]) -> int32 & {Choice}:
    let selected: union[int32, string, list[int32]] = value ?? perform Choice.fallback()
    return 1
fn main() -> None:
    let text: string = input()
    let items: list[int32] = [1, 2]
    let value: union[int32, string, list[int32]] = text
    let optional: Option[union[int32, string, list[int32]]] = ARGUMENT
    let result: int32 = handle choose(optional):
        effect Choice.fallback():
            print('fallback')
            HANDLER
    print(result)
""".replace("ARGUMENT", argument).replace("HANDLER", handler),
        expected,
        input_data="hello\n",
    )


@pytest.mark.parametrize(("argument", "expected"), [("value", "1\n"), ("None", "fallback\n2\n")])
def test_optional_managed_union_coalesce_as_argument(tmp_path: Path, argument: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn fallback() -> union[int32, string, list[int32]]:
        ...
fn consume(value: union[int32, string, list[int32]]) -> int32:
    return 1
fn choose(value: Option[union[int32, string, list[int32]]]) -> int32 & {Choice}:
    return consume(value ?? perform Choice.fallback())
fn main() -> None:
    let text: string = input()
    let items: list[int32] = [1, 2]
    let value: union[int32, string, list[int32]] = text
    let optional: Option[union[int32, string, list[int32]]] = ARGUMENT
    let result: int32 = handle choose(optional):
        effect Choice.fallback():
            print('fallback')
            let a = resume items
            let b = resume text
            return a + b
    print(result)
""".replace("ARGUMENT", argument),
        expected,
        input_data="hello\n",
    )


@pytest.mark.parametrize("answer", ["complex(1.0, 2.0)", "None"])
def test_nested_optional_complex_operation_resumes_twice(tmp_path: Path, answer: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[Option[complex]]:
        ...

fn choose() -> int32 & {Choice}:
    let value: Option[Option[complex]] = perform Choice.pick()
    return 1

fn main() -> None:
    let inner: Option[complex] = ANSWER
    let argument: Option[Option[complex]] = inner
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""".replace("ANSWER", answer),
        "2\n",
    )


@pytest.mark.parametrize(
    ("outer", "handler", "expected"),
    [
        (
            "inner",
            "let first = resume argument\n            let second = resume argument\n            return first + second",
            "1+2i\n1+2i\n2\n",
        ),
        (
            "None",
            "let first = resume argument\n            let second = resume argument\n            return first + second",
            "3+4i\n3+4i\n2\n",
        ),
        ("inner", "abort 7", "7\n"),
    ],
)
def test_nested_optional_complex_coalesce_and_abort(tmp_path: Path, outer: str, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[Option[complex]]:
        ...

fn choose() -> int32 & {Choice}:
    let inner: Option[complex] = perform Choice.pick() ?? None
    print(inner ?? complex(3.0, 4.0))
    return 1

fn main() -> None:
    let inner: Option[complex] = complex(1.0, 2.0)
    let argument: Option[Option[complex]] = OUTER
    let result: int32 = handle choose():
        effect Choice.pick():
            HANDLER
    print(result)
""".replace("OUTER", outer).replace("HANDLER", handler),
        expected,
    )


@pytest.mark.parametrize("abort", [False, True])
def test_nested_optional_complex_captured_across_effect(tmp_path: Path, abort: bool) -> None:
    handler = (
        "abort 7"
        if abort
        else "let first = resume 1\n            let second = resume 2\n            return first + second"
    )
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(argument: Option[Option[complex]]) -> int32 & {Choice}:
    let result = perform Choice.pick()
    let inner: Option[complex] = argument ?? None
    print(inner ?? complex(3.0, 4.0))
    return result

fn main() -> None:
    let inner: Option[complex] = complex(1.0, 2.0)
    let argument: Option[Option[complex]] = inner
    let result: int32 = handle choose(argument):
        effect Choice.pick():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        "7\n" if abort else "1+2i\n1+2i\n3\n",
    )


@pytest.mark.parametrize("abort", [False, True])
def test_nested_optional_complex_return_across_resumes(tmp_path: Path, abort: bool) -> None:
    handler = (
        "let first = resume 1\n            abort None"
        if abort
        else "let first = resume 1\n            let second = resume 2\n            return second"
    )
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(argument: Option[Option[complex]]) -> Option[Option[complex]] & {Choice}:
    perform Choice.pick()
    return argument

fn main() -> None:
    let inner: Option[complex] = complex(1.0, 2.0)
    let argument: Option[Option[complex]] = inner
    let result: Option[Option[complex]] = handle choose(argument):
        effect Choice.pick():
            HANDLER
    let selected: Option[complex] = result ?? None
    print(selected ?? complex(3.0, 4.0))
""".replace("HANDLER", handler),
        "3+4i\n" if abort else "1+2i\n",
    )

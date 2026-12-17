"""Coalescing fallbacks with multiple effectful operands."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("left", "handler", "expected"),
    [
        ("7", "resume 2", "7\n"),
        ("None", "resume 2", "first\nsecond\n2\n"),
        ("None", "abort 9", "first\nsecond\n9\n"),
    ],
)
def test_coalesce_chain_preserves_live_result_and_unused_effects(
    tmp_path: Path, left: str, handler: str, expected: str
) -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: unused bindings still evaluate their initializer.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
fn choose(value: Option[int32]) -> int32 & {Choice}:
    let first = value ?? perform Choice.first()
    let unused = value ?? perform Choice.second()
    return first
fn main() -> None:
    let result = handle choose(LEFT):
        effect Choice.first():
            print('first')
            return resume 2
        effect Choice.second():
            print('second')
            return HANDLER
    print(result)
""".replace("LEFT", left).replace("HANDLER", handler),
        expected,
    )


@pytest.mark.parametrize(
    ("expression", "left", "expected"),
    [
        ("helper(perform Choice.maybe() ?? perform Choice.number())", "None", "fallback\n5\n"),
        ("helper(...(perform Choice.maybe() ?? perform Choice.number(), 3))", "7", "10\n"),
        ("int32(perform Choice.maybe() ?? perform Choice.number())", "None", "fallback\n1\n"),
    ],
)
def test_coalesce_with_suspending_operands_inside_expression(
    tmp_path: Path, expression: str, left: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn maybe() -> Option[int32]:
        ...
    fn number() -> int32:
        ...
fn helper(value: int32, other: int32 = 4) -> int32:
    return value + other
fn choose() -> int32 & {Choice}:
    return EXPR
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.maybe() => resume LEFT
        effect Choice.number():
            print('fallback')
            return resume 1
    print(result)
""".replace("EXPR", expression).replace("LEFT", left),
        expected,
    )


@pytest.mark.parametrize(("left", "expected"), [("None", "first\nsecond\n5\n"), ("7", "7\n")])
def test_coalesce_fallback_evaluates_two_effects_in_order(tmp_path: Path, left: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
fn choose(value: Option[int32]) -> int32 & {Choice}:
    return value ?? (perform Choice.first() + perform Choice.second())
fn main() -> None:
    let result: int32 = handle choose(LEFT):
        effect Choice.first():
            print('first')
            return resume 2
        effect Choice.second():
            print('second')
            return resume 3
    print(result)
""".replace("LEFT", left),
        expected,
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("let first = resume 3\n            let second = resume 4\n            return first + second", "2 3\n2 4\n7\n"),
        ("abort 8", "8\n"),
    ],
)
def test_coalesce_destructuring_after_two_effects(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
fn choose(value: Option[tuple[int32, int32]]) -> int32 & {Choice}:
    let (first, second) = value ?? (perform Choice.first(), perform Choice.second())
    print(`{first} {second}`)
    return second
fn main() -> None:
    let result: int32 = handle choose(None):
        effect Choice.first() => resume 2
        effect Choice.second():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


def test_coalesce_fallback_with_nested_effectful_prefix(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn third() -> int32:
        ...
fn choose(value: Option[int32]) -> int32 & {Choice}:
    return value ?? ((perform Choice.first() + perform Choice.second()) + perform Choice.third())
fn main() -> None:
    let result: int32 = handle choose(None):
        effect Choice.first() => resume 1
        effect Choice.second() => resume 2
        effect Choice.third() => resume 3
    print(result)
""",
        "6\n",
    )


@pytest.mark.parametrize(
    ("value", "handler", "expected"),
    [
        ("None", "let first = resume 3\n            let second = resume 4\n            return first + second", "2\n"),
        ("text", "abort 8", "1\n"),
        ("None", "abort 8", "8\n"),
    ],
)
def test_optional_union_fallback_with_two_effects(tmp_path: Path, value: str, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
fn choose(value: Option[union[int32, string]]) -> int32 & {Choice}:
    let selected: union[int32, string] = value ?? (perform Choice.first() + perform Choice.second())
    return 1
fn main() -> None:
    let text: string = input()
    let result: int32 = handle choose(VALUE):
        effect Choice.first() => resume 2
        effect Choice.second():
            HANDLER
    print(result)
""".replace("VALUE", value).replace("HANDLER", handler),
        expected,
        input_data="hello\n",
    )


CHAIN_PROGRAM = """effect Ask:
    fn first() -> Option[string]:
        ...
    fn second() -> Option[string]:
        ...
    fn last() -> string:
        ...
fn choose() -> string & {Ask}:
    STATEMENT
fn main() -> None:
    let result = handle choose():
        effect Ask.first():
            let absent = resume None
            let present = resume `a{1}`
            return `{absent}|{present}`
        effect Ask.second():
            print('second')
            return SECOND
        effect Ask.last():
            print('last')
            return LAST
    print(result)
"""


@pytest.mark.parametrize(
    "statement",
    [
        "return perform Ask.first() ?? perform Ask.second() ?? perform Ask.last()",
        "let value = perform Ask.first() ?? perform Ask.second() ?? perform Ask.last()\n    return value",
        "let value = `old{0}`\n    value := perform Ask.first() ?? perform Ask.second() ?? perform Ask.last()\n"
        "    return value",
        "let (value, _) = (perform Ask.first() ?? perform Ask.second() ?? perform Ask.last(), 1)\n    return value",
    ],
)
@pytest.mark.parametrize(
    ("second", "last", "expected"),
    [
        ("resume `b{2}`", "resume 'unused'", "second\nb2|a1\n"),
        ("resume None", "resume `c{3}`", "second\nlast\nc3|a1\n"),
        ("resume None", "abort `stop{4}`", "second\nlast\nstop4\n"),
        ("abort `halt{5}`", "resume 'unused'", "second\nhalt5\n"),
    ],
)
def test_coalesce_chain_suspends_in_every_operand(
    tmp_path: Path, statement: str, second: str, last: str, expected: str
) -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: each fallback runs only after a None.
    source = CHAIN_PROGRAM.replace("STATEMENT", statement).replace("SECOND", second).replace("LAST", last)
    run_with_asan(tmp_path, source, expected)

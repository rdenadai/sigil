"""Effectful match guards in handler clauses for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("operator", "head", "handler", "expected"),
    [
        (
            "and",
            "hello",
            "let first = resume true\n            let second = resume false\n            return first + second",
            "hello\nfallback\n2\n",
        ),
        ("and", "", "abort 7", "fallback\n1\n"),
        ("and", "hello", "abort 7", "7\n"),
        ("or", "hello", "abort 7", "hello\n1\n"),
        (
            "or",
            "",
            "let first = resume true\n            let second = resume false\n            return first + second",
            "\nfallback\n2\n",
        ),
    ],
)
def test_handler_match_short_circuit_effectful_guard(
    tmp_path: Path, operator: str, head: str, handler: str, expected: str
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
            match items:
                [head, ...tail] if len(head) > 0 OPERATOR perform Choice.guard() => print(head)
                _ => print('fallback')
            return resume 1
fn main() -> None:
    let items: list[string] = [input(), input()]
    let result: int32 = handle route(choose, items):
        effect Choice.first() => resume 0
        effect Choice.guard():
            HANDLER
    print(result)
""".replace("OPERATOR", operator).replace("HANDLER", handler),
        expected,
        input_data=f"{head}\nworld\n",
    )


def test_handler_match_two_effectful_guard_operands(tmp_path: Path) -> None:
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
            match items:
                [head, ...tail] if perform Choice.guard() and perform Choice.guard() => print(head)
                _ => print('fallback')
            return resume 1
fn main() -> None:
    let items: list[string] = [input()]
    let result: int32 = handle route(choose, items):
        effect Choice.first() => resume 0
        effect Choice.guard():
            let first = resume true
            let second = resume false
            return first + second
    print(result)
""",
        "hello\nfallback\nfallback\n3\n",
        input_data="hello\n",
    )


def test_handler_match_effectful_comparison_guard(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, items: list[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match items:
                [head, ...tail] if perform Choice.guard() > int32(len(tail)) => print(head)
                _ => print('fallback')
            return resume 1
fn main() -> None:
    let items: list[string] = [input(), input()]
    let result: int32 = handle route(choose, items):
        effect Choice.first() => resume 0
        effect Choice.guard():
            let first = resume 2
            let second = resume 0
            return first + second
    print(result)
""",
        "hello\nfallback\n2\n",
        input_data="hello\nworld\n",
    )


def test_handler_match_comparison_guard_with_two_effects(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, items: list[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match items:
                [head, ...tail] if perform Choice.guard() > perform Choice.guard() => print(head)
                _ => print('fallback')
            return resume 1
fn main() -> None:
    let items: list[string] = [input()]
    let result: int32 = handle route(choose, items):
        effect Choice.first() => resume 0
        effect Choice.guard():
            let first = resume 2
            let second = resume 1
            return first + second
    print(result)
""",
        "fallback\nhello\nfallback\nfallback\n4\n",
        input_data="hello\n",
    )


@pytest.mark.parametrize("answer", [True, False])
def test_handler_match_guard_fallback_preserves_owned_subject(tmp_path: Path, answer: bool) -> None:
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
            match [text, text]:
                [head, ...tail] if perform Choice.guard() => print(head)
                [head, ...tail] if perform Choice.guard() => print(len(tail))
                _ => print('fallback')
            print(text)
            return resume 1
fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume ANSWER
    print(result)
""".replace("ANSWER", "true" if answer else "false"),
        "hello\nhello\n1\n" if answer else "fallback\nhello\n1\n",
        input_data="hello\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume false", "8\n1\n"),
        (
            "let first = resume true\n            let second = resume false\n            return first + second",
            "7\n8\n2\n",
        ),
        ("abort 9", "9\n"),
    ],
)
def test_handler_match_effectful_guard_inside_loop(tmp_path: Path, handler: str, expected: str) -> None:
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
            let count: int32 = 0
            loop count < 1:
                match count:
                    0 if perform Choice.guard() => print(7)
                    _ => print(8)
                count := count + 1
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


def test_handler_match_guard_loop_stays_stack_bounded(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 50000:
                match 0:
                    0 if perform Choice.guard() => noop()
                    _ => noop()
                count := count + 1
            print(count)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
    print(result)
""",
        "50000\n1\n",
    )


def test_handler_match_guard_continue_stays_stack_bounded(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 50000:
                count := count + 1
                match 0:
                    0 if perform Choice.guard() => noop()
                    _ => noop()
                continue
            print(count)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
    print(result)
""",
        "50000\n1\n",
    )


@pytest.mark.parametrize(("control", "expected"), [("break", "1\n2\n1\n"), ("continue", "1\n2\n3\n1\n")])
def test_handler_match_guard_loop_conditional_control(tmp_path: Path, control: str, expected: str) -> None:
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
            let count: int32 = 0
            loop count < 3:
                count := count + 1
                match count:
                    number if perform Choice.guard() => print(number)
                    _ => print(0)
                if count == 2:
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


def test_handler_match_negated_effectful_guard(tmp_path: Path) -> None:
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
            match items:
                [head, ...tail] if not perform Choice.guard() => print(head)
                _ => print('fallback')
            return resume 1
fn main() -> None:
    let items: list[string] = [input()]
    let result: int32 = handle route(choose, items):
        effect Choice.first() => resume 0
        effect Choice.guard():
            let first = resume false
            let second = resume true
            return first + second
    print(result)
""",
        "hello\nfallback\n2\n",
        input_data="hello\n",
    )


@pytest.mark.parametrize(("box", "expected"), [("Box()", "7\n8\n2\n"), ("None", "8\n1\n")])
@pytest.mark.parametrize(
    ("parameter", "argument"),
    [("value: int32", "perform Choice.pick()"), ("value: int32 = perform Choice.pick()", "")],
)
def test_handler_match_guard_optional_effectful_method(
    tmp_path: Path, box: str, expected: str, parameter: str, argument: str
) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn first() -> int32:
        ...
    fn pick() -> int32:
        ...
class Box:
    pub fn add(self, {parameter}) -> int32:
        return value + 10
fn choose() -> int32 & {{Choice}}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {{Choice}}, box: Option[Box]) -> int32 & {{Choice}}:
    return handle callback():
        effect Choice.first():
            match 1:
                1 if (box?.add({argument}) ?? 0) > 10 => print(7)
                _ => print(8)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose, {box}):
        effect Choice.first() => resume 0
        effect Choice.pick():
            let first = resume 1
            let second = resume 0
            return first + second
    print(result)
""",
        expected,
    )


@pytest.mark.parametrize("after", ["", "perform Choice.next()"])
def test_handler_for_effectful_match_guard_stays_stack_bounded(tmp_path: Path, after: str) -> None:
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
            for value in 0..50000:
                match value:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                AFTER
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next() => resume 1
    print(result)
""".replace("AFTER", after),
        "1\n",
    )

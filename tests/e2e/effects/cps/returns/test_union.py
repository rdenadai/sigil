"""Scalar and string union payloads for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_effectful_branch_restores_destructured_shadow(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn choose() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    let n = 1
    if perform Choice.choose():
        let (n,) = (2,)
    return n
fn main() -> None:
    let value = handle choose():
        effect Choice.choose() => resume true
    print(value)
""",
        "1\n",
    )


def test_discarded_complex_string_effect_result_releases_once(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn value() -> tuple[complex, string]:
        ...
fn choose() -> int32 & {Choice}:
    perform Choice.value()
    return 1
fn main() -> None:
    let text = input()
    let result = handle choose():
        effect Choice.value() => resume (1i, text)
    print(text)
    print(result)
""",
        "hello\n1\n",
        input_data="hello\n",
    )


def test_resumed_union_widens_tags(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> union[int32, string]:
        ...
fn classify(picked: union[bool, int32, string]) -> int32:
    let expected: set[union[bool, int32, string]] = {'hello'}
    if expected.contains(picked):
        return 1
    return 0
fn choose() -> int32 & {Choice}:
    let picked: union[bool, int32, string] = perform Choice.pick()
    return classify(picked)
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 'hello'
    print(result)
""",
        "1\n",
    )


@pytest.mark.parametrize(
    "handler, expected",
    [("let a = resume 3\n            let b = resume 4\n            return a + b", "2\n"), ("abort 0", "0\n")],
)
def test_numeric_complex_union_survives_resume_and_abort(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> union[string, complex]:
        ...

fn choose() -> int32 & {{Choice}}:
    let selected: union[string, complex] = perform Choice.pick()
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            {handler}
    print(result)
""",
        expected,
    )


def test_scalar_union_operation_resumes_multiple_times(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> union[int32, int64]:
        ...

fn classify(picked: union[int32, int64]) -> int32:
    let narrow: union[int32, int64] = 42
    let wide: union[int32, int64] = int64(2147483648)
    let narrow_values: set[union[int32, int64]] = {narrow}
    let wide_values: set[union[int32, int64]] = {wide}
    if narrow_values.contains(picked):
        return 1
    if wide_values.contains(picked):
        return 2
    return 0

fn choose() -> int32 & {Choice}:
    let picked: union[int32, int64] = perform Choice.pick()
    return classify(picked)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume 42
            let second = resume int64(2147483648)
            return first + second
    print(result)
""",
        "3\n",
    )


@pytest.mark.parametrize("value", ["42", "int64(2147483648)"])
def test_scalar_union_effect_result_is_forwarded(tmp_path: Path, value: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> union[int32, int64]:
        ...

fn choose() -> (union[int32, int64]) & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let expected: union[int32, int64] = VALUE
    let result: union[int32, int64] = handle choose():
        effect Choice.pick() => resume VALUE
    let values: set[union[int32, int64]] = {expected}
    print(values.contains(result))
""".replace("VALUE", value),
        "true\n",
    )


def test_scalar_union_operation_argument_and_resume_binding(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: union[int32, int64]) -> union[int32, int64]:
        ...

fn choose() -> int32 & {Choice}:
    let selected: union[int32, int64] = perform Choice.pick(7)
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick(value):
            let first = resume value
            let second = resume value
            return first + second
    print(result)
""",
        "2\n",
    )


def test_scalar_union_injection_from_local(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> union[int32, int64]:
        ...

fn choose() -> int32 & {Choice}:
    let selected: union[int32, int64] = perform Choice.pick()
    return 1

fn main() -> None:
    let number: int32 = 42
    let result: int32 = handle choose():
        effect Choice.pick() => resume number
    print(result)
""",
        "1\n",
    )


def test_string_union_operation_resumes_multiple_times(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: union[int32, string]) -> union[int32, string]:
        ...

fn choose() -> int32 & {Choice}:
    let selected: union[int32, string] = perform Choice.pick('hello')
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick(value):
            let first = resume value
            let second = resume value
            return first + second
    print(result)
""",
        "2\n",
    )


def test_string_union_local_survives_cloned_continuation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn consume(value: union[int32, string]) -> int32:
    return 1

fn choose() -> int32 & {Choice}:
    let text: string = input()
    let selected: union[int32, string] = text
    let number: int32 = perform Choice.pick()
    return consume(selected) + number

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "5\n",
        input_data="hello\n",
    )


def test_string_union_effect_result_is_forwarded(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> union[int32, string]:
        ...

fn choose() -> (union[int32, string]) & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let text: string = input()
    let result: union[int32, string] = handle choose():
        effect Choice.pick() => resume text
    print('ok')
""",
        "ok\n",
        input_data="hello\n",
    )


@pytest.mark.parametrize("handler, expected", [("resume value", "1\n"), ("abort 0", "0\n")])
def test_string_union_borrowed_operation_argument(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick(value: union[int32, string]) -> union[int32, string]:
        ...

fn choose() -> int32 & {{Choice}}:
    let text: string = input()
    let selected: union[int32, string] = perform Choice.pick(text)
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick(value) => {handler}
    print(result)
""",
        expected,
        input_data="hello\n",
    )


def test_string_union_owns_temporary_in_plain_function(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let selected: union[int32, string] = input()
    print('ok')
""",
        "ok\n",
        input_data="hello\n",
    )


def test_string_union_scalar_arm_is_not_released_as_pointer(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: union[int32, string]) -> union[int32, string]:
        ...

fn choose() -> int32 & {Choice}:
    let selected: union[int32, string] = perform Choice.pick(42)
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick(value):
            let first = resume value
            let second = resume value
            return first + second
    print(result)
""",
        "2\n",
    )


def test_generic_string_union_capture_survives_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn consume(value: union[int32, string]) -> int32:
    return 1

fn choose[T](value: T) -> T & {Choice}:
    let copy: T = value
    perform Choice.pick()
    return copy

fn main() -> None:
    let text: string = input()
    let value: union[int32, string] = text
    let result: union[int32, string] = handle choose[union[int32, string]](value):
        effect Choice.pick():
            let first = resume 0
            let second = resume 1
            return second
    print(consume(result))
""",
        "1\n",
        input_data="hello\n",
    )


def test_boolean_union_operation_resumes_multiple_times(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> union[bool, int32]:
        ...

fn choose() -> int32 & {Choice}:
    let selected: union[bool, int32] = perform Choice.pick()
    return 1

fn main() -> None:
    let decision: bool = true
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume decision
            let second = resume false
            return first + second
    print(result)
""",
        "2\n",
    )


def test_boolean_union_result_forwarded_through_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: union[bool, int32]) -> union[bool, int32]:
        ...

fn choose() -> (union[bool, int32]) & {Choice}:
    return perform Choice.pick(true)

fn main() -> None:
    let result: union[bool, int32] = handle choose():
        effect Choice.pick(value) => resume value
    print('ok')
""",
        "ok\n",
    )

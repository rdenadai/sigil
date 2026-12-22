"""Optional effect values in synchronous continuations."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("value", ["complex(1.0, 2.0)", "None"])
def test_result_with_optional_complex_operation_resumes_twice(tmp_path: Path, value: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[Option[complex], int32]:
        ...

fn choose() -> int32 & {Choice}:
    let value: Result[Option[complex], int32] = perform Choice.pick()
    return 1

fn main() -> None:
    let argument: Result[Option[complex], int32] = Ok(VALUE)
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""".replace("VALUE", value),
        "2\n",
    )


@pytest.mark.parametrize("value", ["Ok(complex(1.0, 2.0))", "Err(input())"])
def test_result_with_complex_and_string_operation_resumes_twice(tmp_path: Path, value: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[complex, string]:
        ...

fn choose() -> int32 & {Choice}:
    let value: Result[complex, string] = perform Choice.pick()
    return 1

fn main() -> None:
    let argument: Result[complex, string] = VALUE
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""".replace("VALUE", value),
        "2\n",
        input_data="hello\n",
    )


def test_complex_result_return_is_released_when_handler_aborts(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: Result[complex, string]) -> Result[complex, string] & {Choice}:
    perform Choice.pick()
    return value

fn main() -> None:
    let argument: Result[complex, string] = Ok(complex(1.0, 2.0))
    let message: string = input()
    let result: Result[complex, string] = handle choose(argument):
        effect Choice.pick():
            let first = resume 1
            abort Err(message)
    match result:
        Ok(number) => print(number)
        _ => print(7)
""",
        "7\n",
        input_data="hello\n",
    )


@pytest.mark.parametrize("value", ["Ok(complex(1.0, 2.0))", "Err(message)"])
def test_result_with_complex_and_union_operation_resumes_twice(tmp_path: Path, value: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[complex, union[int32, string]]:
        ...

fn choose() -> int32 & {Choice}:
    let value: Result[complex, union[int32, string]] = perform Choice.pick()
    return 1

fn main() -> None:
    let message: union[int32, string] = input()
    let argument: Result[complex, union[int32, string]] = VALUE
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""".replace("VALUE", value),
        "2\n",
        input_data="hello\n",
    )


@pytest.mark.parametrize("answer", ["Ok(complex(1.0, 2.0))", "Err(input())", "None"])
def test_optional_result_with_complex_operation_resumes_twice(tmp_path: Path, answer: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[Result[complex, string]]:
        ...

fn choose() -> int32 & {Choice}:
    let value: Option[Result[complex, string]] = perform Choice.pick()
    return 1

fn main() -> None:
    let argument: Option[Result[complex, string]] = ANSWER
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""".replace("ANSWER", answer),
        "2\n",
        input_data="hello\n",
    )


@pytest.mark.parametrize("answer", ["Ok(complex(1.0, 2.0))", "None"])
def test_effectful_coalesce_with_complex_result(tmp_path: Path, answer: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[Result[complex, string]]:
        ...

fn choose(fallback: Result[complex, string]) -> Result[complex, string] & {Choice}:
    return perform Choice.pick() ?? fallback

fn main() -> None:
    let argument: Option[Result[complex, string]] = ANSWER
    let fallback: Result[complex, string] = Ok(complex(3.0, 4.0))
    let result: Result[complex, string] = handle choose(fallback):
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return second
    match result:
        Ok(number) => print(number)
        _ => print(0)
""".replace("ANSWER", answer),
        "1+2i\n" if answer != "None" else "3+4i\n",
    )


@pytest.mark.parametrize("answer", ["Ok(complex(1.0, 2.0))", "None"])
def test_complex_result_coalesce_with_effectful_fallback(tmp_path: Path, answer: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[complex, string]:
        ...

fn choose(value: Option[Result[complex, string]]) -> Result[complex, string] & {Choice}:
    return value ?? perform Choice.pick()

fn main() -> None:
    let value: Option[Result[complex, string]] = ANSWER
    let fallback: Result[complex, string] = Ok(complex(3.0, 4.0))
    let result: Result[complex, string] = handle choose(value):
        effect Choice.pick():
            let first = resume fallback
            let second = resume fallback
            return second
    match result:
        Ok(number) => print(number)
        _ => print(0)
""".replace("ANSWER", answer),
        "1+2i\n" if answer != "None" else "3+4i\n",
    )


def test_complex_result_effectful_coalesce_fallback_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[complex, string]:
        ...

fn choose(value: Option[Result[complex, string]]) -> Result[complex, string] & {Choice}:
    return value ?? perform Choice.pick()

fn main() -> None:
    let message: string = input()
    let result: Result[complex, string] = handle choose(None):
        effect Choice.pick() => abort Err(message)
    match result:
        Ok(number) => print(number)
        _ => print(7)
""",
        "7\n",
        input_data="hello\n",
    )


@pytest.mark.parametrize("left", ["Ok(complex(1.0, 2.0))", "None"])
def test_complex_result_coalesce_with_effectful_left_and_fallback(tmp_path: Path, left: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn left() -> Option[Result[complex, string]]:
        ...
    fn fallback() -> Result[complex, string]:
        ...

fn choose() -> Result[complex, string] & {Choice}:
    return perform Choice.left() ?? perform Choice.fallback()

fn main() -> None:
    let selected: Option[Result[complex, string]] = LEFT
    let fallback: Result[complex, string] = Ok(complex(3.0, 4.0))
    let result: Result[complex, string] = handle choose():
        effect Choice.left() => resume selected
        effect Choice.fallback() => resume fallback
    match result:
        Ok(number) => print(number)
        _ => print(0)
""".replace("LEFT", left),
        "1+2i\n" if left != "None" else "3+4i\n",
    )


@pytest.mark.parametrize(("receiver", "expected"), [("Box()", "1+2i\n"), ("None", "3+4i\n")])
def test_optional_method_complex_result_with_effectful_argument(tmp_path: Path, receiver: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn select(self, value: int32) -> Result[complex, string]:
        return Ok(complex(1.0, 2.0))

fn choose(box: Option[Box], fallback: Result[complex, string]) -> Result[complex, string] & {Choice}:
    return box?.select(perform Choice.pick()) ?? fallback

fn main() -> None:
    let fallback: Result[complex, string] = Ok(complex(3.0, 4.0))
    let result: Result[complex, string] = handle choose(RECEIVER, fallback):
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return second
    match result:
        Ok(number) => print(number)
        _ => print(0)
""".replace("RECEIVER", receiver),
        expected,
    )


def test_result_with_complex_record_operation_resumes_twice(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Box:
    value: complex

effect Choice:
    fn pick() -> Result[Box, int32]:
        ...

fn choose() -> int32 & {Choice}:
    let value: Result[Box, int32] = perform Choice.pick()
    match value:
        Ok(box) => print(box.value)
        _ => print(0)
    return 1

fn main() -> None:
    let argument: Result[Box, int32] = Ok(Box {value: complex(1.0, 2.0)})
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""",
        "1+2i\n1+2i\n2\n",
    )


def test_result_with_generic_complex_record_operation_resumes_twice(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Box[T]:
    value: T

effect Choice:
    fn pick() -> Result[Box[complex], int32]:
        ...

fn choose() -> int32 & {Choice}:
    let value: Result[Box[complex], int32] = perform Choice.pick()
    match value:
        Ok(box) => print(box.value)
        _ => print(0)
    return 1

fn main() -> None:
    let argument: Result[Box[complex], int32] = Ok(Box[complex] {value: complex(1.0, 2.0)})
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""",
        "1+2i\n1+2i\n2\n",
    )


@pytest.mark.parametrize("answer", ["Ok(complex(1.0, 2.0))", "Err([input()])"])
def test_result_with_complex_and_list_operation_resumes_twice(tmp_path: Path, answer: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[complex, list[string]]:
        ...

fn choose() -> int32 & {Choice}:
    let value: Result[complex, list[string]] = perform Choice.pick()
    match value:
        Ok(number) => print(number)
        _ => print(0)
    return 1

fn main() -> None:
    let argument: Result[complex, list[string]] = ANSWER
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""".replace("ANSWER", answer),
        "1+2i\n1+2i\n2\n" if answer.startswith("Ok") else "0\n0\n2\n",
        input_data="hello\n",
    )


def test_result_with_complex_and_map_operation_resumes_twice(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[complex, map[string, string]]:
        ...

fn choose() -> int32 & {Choice}:
    let value: Result[complex, map[string, string]] = perform Choice.pick()
    return 1

fn main() -> None:
    let argument: Result[complex, map[string, string]] = Err({input(): input()})
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""",
        "2\n",
        input_data="key\nvalue\n",
    )


def test_match_effectful_arm_returns_complex_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[complex, string]:
        ...

fn choose(items: list[string]) -> Result[complex, string] & {Choice}:
    return match items:
        [head, ...tail] => perform Choice.pick()
        _ => Err('empty')

fn main() -> None:
    let items: list[string] = [input(), input()]
    let value: Result[complex, string] = Ok(complex(7.0, 2.0))
    let result: Result[complex, string] = handle choose(items):
        effect Choice.pick():
            let first = resume value
            let second = resume value
            return second
    match result:
        Ok(number) => print(number)
        _ => print(0)
""",
        "7+2i\n",
        input_data="hello\nworld\n",
    )


def test_match_arm_constructs_complex_result_from_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(items: list[string]) -> Result[complex, string] & {Choice}:
    return match items:
        [head, ...tail] => Ok(complex(float64(int32(len(head)) + perform Choice.pick()), 2.0))
        _ => Err('empty')

fn main() -> None:
    let items: list[string] = [input(), input()]
    let result: Result[complex, string] = handle choose(items):
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return second
    match result:
        Ok(number) => print(number)
        _ => print(0)
""",
        "7+2i\n",
        input_data="hello\nworld\n",
    )


def test_complex_constructor_with_two_effectful_operands(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn choose() -> complex & {Choice}:
    return complex(float64(perform Choice.pick(1)), float64(perform Choice.pick(2)))

fn main() -> None:
    let result: complex = handle choose():
        effect Choice.pick(value):
            print(value)
            return resume value
    print(result)
""",
        "1\n2\n1+2i\n",
    )


def test_complex_constructor_abort_after_first_operand(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn choose() -> complex & {Choice}:
    return complex(float64(perform Choice.pick(1)), float64(perform Choice.pick(2)))

fn main() -> None:
    let result: complex = handle choose():
        effect Choice.pick(value):
            if value == 1:
                return resume value
            else:
                abort complex(3.0, 4.0)
    print(result)
""",
        "3+4i\n",
    )


def test_float_union_operation_resumes_twice(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> union[int32, float64]:
        ...

fn choose() -> int32 & {Choice}:
    let value: union[int32, float64] = perform Choice.pick()
    return 1

fn main() -> None:
    let argument: union[int32, float64] = 3.5
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""",
        "2\n",
    )


@pytest.mark.parametrize("value", ["float64(3.5)", "complex(1.0, 2.0)"])
@pytest.mark.parametrize("float_type", ["float32", "float64"])
def test_float_complex_union_operation_resumes_twice(tmp_path: Path, value: str, float_type: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> union[complex, FLOAT_TYPE]:
        ...

fn choose() -> int32 & {Choice}:
    let value: union[complex, FLOAT_TYPE] = perform Choice.pick()
    return 1

fn main() -> None:
    let argument: union[complex, FLOAT_TYPE] = VALUE
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""".replace("VALUE", value.replace("float64", float_type)).replace("FLOAT_TYPE", float_type),
        "2\n",
    )


def test_set_of_float_union_deduplicates_values(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let first: union[int32, float64] = float64(3.5)
    let second: union[int32, float64] = float64(3.5)
    let number: union[int32, float64] = 3
    let zero: union[int32, float64] = float64(0.0)
    let negative_zero: union[int32, float64] = float64(-0.0)
    let values: set[union[int32, float64]] = {first, second, number, zero, negative_zero}
    print(len(values))
""",
        "3\n",
    )


def test_record_spread_with_float_union_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Box:
    value: union[int32, float64]
    count: int32

effect Choice:
    fn pick() -> int32:
        ...

fn choose(box: Box) -> int32 & {Choice}:
    let result: Box = Box { ...box, count: perform Choice.pick() }
    return result.count

fn main() -> None:
    let value: union[int32, float64] = float64(3.5)
    let box: Box = Box {value: value, count: 0}
    let result: int32 = handle choose(box):
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "3\n",
    )


@pytest.mark.parametrize("answer", ["2", "None"])
def test_option_operation_returns_through_handler(tmp_path: Path, answer: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[int32]:
        ...

fn choose() -> Option[int32] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let value: Option[int32] = handle choose():
        effect Choice.pick() => resume ANSWER
    let expected: Option[int32] = ANSWER
    print(value == expected)
""".replace("ANSWER", answer),
        "true\n",
    )


def test_option_string_operation_keeps_managed_multishot_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[string]:
        ...

fn choose() -> Option[string] & {Choice}:
    let picked: Option[string] = perform Choice.pick()
    return picked

fn main() -> None:
    let value: Option[string] = handle choose():
        effect Choice.pick():
            let first: Option[string] = resume 'owned'
            let second: Option[string] = resume None
            return first
    let expected: Option[string] = 'owned'
    print(value == expected)
""",
        "true\n",
    )


def test_option_string_operation_retains_borrowed_resume_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[string]:
        ...

fn choose() -> Option[string] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let label: string = 'owned'
    let value: Option[string] = handle choose():
        effect Choice.pick() => resume label
    let expected: Option[string] = label
    print(value == expected)
""",
        "true\n",
    )


def test_option_string_handle_can_abort_with_owned_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[string]:
        ...

fn choose() -> Option[string] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let value: Option[string] = handle choose():
        effect Choice.pick() => abort 'fallback'
    let expected: Option[string] = 'fallback'
    print(value == expected)
""",
        "true\n",
    )


@pytest.mark.parametrize("answer", ["label", "None"])
def test_option_abort_retains_borrowed_payload_after_outer_perform(tmp_path: Path, answer: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> Option[string] & {Choice}:
    perform Choice.first()
    let value: Option[string] = 'unused'
    return value

fn route(callback: Callable[Option[string]] & {Choice}, label: string) -> Option[string] & {Choice}:
    return handle callback():
        effect Choice.first():
            let ignored: int32 = perform Choice.second()
            abort ANSWER

fn main() -> None:
    let label: string = input()
    let result: Option[string] = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
    let expected: Option[string] = ANSWER
    print(result == expected)
""".replace("ANSWER", answer),
        "true\n",
        input_data="owned\n",
    )


def test_deep_handler_retains_option_string_across_two_performs(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[string]:
        ...

fn choose() -> Option[string] & {Choice}:
    let first: Option[string] = perform Choice.pick()
    let second: Option[string] = perform Choice.pick()
    return second

fn main() -> None:
    let value: Option[string] = handle choose():
        effect Choice.pick() => resume 'owned'
    let expected: Option[string] = 'owned'
    print(value == expected)
""",
        "true\n",
    )


def test_option_string_clause_propagates_to_outer_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[string]:
        ...

fn choose() -> Option[string] & {Choice}:
    return perform Choice.pick()

fn route(callback: Callable[Option[string]] & {Choice}) -> Option[string] & {Choice}:
    return handle callback():
        effect Choice.pick():
            let outer: Option[string] = perform Choice.pick()
            return resume outer

fn main() -> None:
    let value: Option[string] = handle route(choose):
        effect Choice.pick() => resume 'owned'
    let expected: Option[string] = 'owned'
    print(value == expected)
""",
        "true\n",
    )


def test_option_string_clause_keeps_capture_during_outer_propagation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[string]:
        ...

fn choose() -> Option[string] & {Choice}:
    return perform Choice.pick()

fn route(callback: Callable[Option[string]] & {Choice}, label: string) -> Option[string] & {Choice}:
    return handle callback():
        effect Choice.pick():
            let outer: Option[string] = perform Choice.pick()
            print(label)
            return resume outer

fn main() -> None:
    let value: Option[string] = handle route(choose, 'capture'):
        effect Choice.pick() => resume 'owned'
    let expected: Option[string] = 'owned'
    print(value == expected)
""",
        "capture\ntrue\n",
    )

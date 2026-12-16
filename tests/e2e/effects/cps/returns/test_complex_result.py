"""Complex function results for docs/examples/04-expert/20-effects.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("abort", [False, True])
def test_complex_string_tuple_survives_multiple_resumes(tmp_path: Path, abort: bool) -> None:
    handler = (
        "abort 0"
        if abort
        else "let first = resume (complex(1.0, 2.0), text)\n"
        "            let second = resume (complex(3.0, 4.0), text)\n"
        "            return first + second"
    )
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> tuple[complex, string]:
        ...

fn choose() -> int32 & {{Choice}}:
    let (number, text) = perform Choice.pick()
    print(number)
    print(text)
    return 1

fn main() -> None:
    let text: string = input()
    let result: int32 = handle choose():
        effect Choice.pick():
            {handler}
    print(result)
""",
        "0\n" if abort else "1+2i\nhello\n3+4i\nhello\n2\n",
        input_data="hello\n",
    )


def test_complex_effectful_function_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn choose() -> complex & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let value: complex = handle choose():
        effect Choice.pick() => resume complex(1.0, 2.0)
    print(value)
""",
        "1+2i\n",
    )


def test_complex_function_results_from_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn choose() -> complex & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let value: complex = handle choose():
        effect Choice.pick():
            let first: complex = resume complex(1.0, 2.0)
            let second: complex = resume complex(3.0, 4.0)
            print(second)
            return first
    print(value)
""",
        "3+4i\n1+2i\n",
    )


@pytest.mark.parametrize("action", ["return value", "abort value"])
def test_complex_function_result_from_handler_capture(tmp_path: Path, action: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn choose() -> complex & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let value: complex = complex(3.0, 4.0)
    let result: complex = handle choose():
        effect Choice.pick():
            let first: complex = resume complex(1.0, 2.0)
            print(first)
            ACTION
    print(result)
""".replace("ACTION", action),
        "1+2i\n3+4i\n",
    )


def test_complex_function_returns_local_after_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn choose() -> complex & {Choice}:
    let value: complex = perform Choice.pick()
    return value

fn main() -> None:
    let result: complex = handle choose():
        effect Choice.pick() => resume complex(1.0, 2.0)
    print(result)
""",
        "1+2i\n",
    )


def test_complex_result_local_survives_second_operation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...
    fn again() -> int32:
        ...

fn choose() -> complex & {Choice}:
    let value: complex = perform Choice.pick()
    let ignored: int32 = perform Choice.again()
    print(ignored)
    return value

fn main() -> None:
    let result: complex = handle choose():
        effect Choice.pick() => resume complex(1.0, 2.0)
        effect Choice.again() => resume 7
    print(result)
""",
        "7\n1+2i\n",
    )


def test_complex_result_resume_propagates_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...
    fn again() -> int32:
        ...

fn choose() -> complex & {Choice}:
    let value: complex = perform Choice.pick()
    let ignored: int32 = perform Choice.again()
    print(ignored)
    return value

fn main() -> None:
    let result: complex = handle choose():
        effect Choice.pick():
            let first: complex = resume complex(1.0, 2.0)
            return first
        effect Choice.again() => abort complex(3.0, 4.0)
    print(result)
""",
        "3+4i\n",
    )


def test_discarded_complex_handle_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn choose() -> complex & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    handle choose():
        effect Choice.pick() => resume complex(1.0, 2.0)
    print(7)
""",
        "7\n",
    )


def test_complex_function_returns_borrowed_parameter(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn next() -> int32:
        ...

fn choose(value: complex) -> complex & {Choice}:
    let ignored: int32 = perform Choice.next()
    print(ignored)
    return value

fn main() -> None:
    let value: complex = complex(3.0, 4.0)
    let result: complex = handle choose(value):
        effect Choice.next() => resume 7
    print(value)
    print(result)
""",
        "7\n3+4i\n3+4i\n",
    )


def test_generic_effectful_function_returns_complex(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose[T](value: T) -> T & {Choice}:
    perform Choice.pick()
    return value

fn main() -> None:
    let value: complex = handle choose[complex](complex(1.0, 2.0)):
        effect Choice.pick() => resume 1
    print(value)
""",
        "1+2i\n",
    )


def test_complex_function_returns_expression_of_operation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn choose() -> complex & {Choice}:
    return -(perform Choice.pick())

fn main() -> None:
    let result: complex = handle choose():
        effect Choice.pick() => resume complex(1.0, 2.0)
    print(result)
""",
        "-1-2i\n",
    )


@pytest.mark.parametrize(("condition", "expected"), [("true", "1+2i\n"), ("false", "3+4i\n")])
def test_complex_result_conditional_handler(tmp_path: Path, condition: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn choose() -> complex & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let result: complex = handle choose():
        effect Choice.pick():
            if CONDITION:
                return resume complex(1.0, 2.0)
            else:
                return resume complex(3.0, 4.0)
    print(result)
""".replace("CONDITION", condition),
        expected,
    )


@pytest.mark.parametrize(("condition", "expected"), [("true", "1+2i\n"), ("false", "5+6i\n")])
def test_complex_result_conditional_abort(tmp_path: Path, condition: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn choose() -> complex & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let fallback: complex = complex(5.0, 6.0)
    let result: complex = handle choose():
        effect Choice.pick():
            if CONDITION:
                return resume complex(1.0, 2.0)
            else:
                abort fallback
    print(fallback)
    print(result)
""".replace("CONDITION", condition),
        "5+6i\n" + expected,
    )


@pytest.mark.parametrize(("condition", "expected"), [("true", "1+2i\n"), ("false", "3+4i\n")])
def test_complex_result_conditional_after_resume(tmp_path: Path, condition: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn choose() -> complex & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let result: complex = handle choose():
        effect Choice.pick():
            let first: complex = resume complex(1.0, 2.0)
            if CONDITION:
                return first
            else:
                abort complex(3.0, 4.0)
    print(result)
""".replace("CONDITION", condition),
        expected,
    )


def test_complex_result_nested_conditional_after_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn choose() -> complex & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let result: complex = handle choose():
        effect Choice.pick():
            let first: complex = resume complex(1.0, 2.0)
            if true:
                if false:
                    abort complex(3.0, 4.0)
                else:
                    return first
            else:
                abort complex(5.0, 6.0)
    print(result)
""",
        "1+2i\n",
    )


@pytest.mark.parametrize(("condition", "expected"), [("true", "1+2i\n"), ("false", "3+4i\n")])
def test_complex_result_resume_binding_inside_conditional(tmp_path: Path, condition: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn choose() -> complex & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let result: complex = handle choose():
        effect Choice.pick():
            if CONDITION:
                let first: complex = resume complex(1.0, 2.0)
                return first
            else:
                abort complex(3.0, 4.0)
    print(result)
""".replace("CONDITION", condition),
        expected,
    )


def test_complex_result_multiple_resume_bindings_inside_conditional(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn choose() -> complex & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let result: complex = handle choose():
        effect Choice.pick():
            if true:
                let first: complex = resume complex(1.0, 2.0)
                let second: complex = resume complex(3.0, 4.0)
                abort first
            else:
                abort complex(5.0, 6.0)
    print(result)
""",
        "1+2i\n",
    )


@pytest.mark.parametrize(
    ("argument", "expected"),
    [("complex(1.0, 2.0)", "1+2i\n"), ("None", "0+0i\n")],
)
def test_optional_complex_function_result(tmp_path: Path, argument: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[complex]:
        ...

fn choose() -> Option[complex] & {Choice}:
    let value: Option[complex] = perform Choice.pick()
    return value

fn main() -> None:
    let value: Option[complex] = handle choose():
        effect Choice.pick() => resume ARGUMENT
    print(value ?? complex(0.0, 0.0))
""".replace("ARGUMENT", argument),
        expected,
    )


def test_optional_complex_function_result_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[complex]:
        ...

fn choose() -> Option[complex] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let value: Option[complex] = handle choose():
        effect Choice.pick():
            let first: Option[complex] = resume complex(1.0, 2.0)
            let second: Option[complex] = resume None
            print(second ?? complex(0.0, 0.0))
            return first
    print(value ?? complex(0.0, 0.0))
""",
        "0+0i\n1+2i\n",
    )


def test_complex_tuple_function_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[complex, int32]:
        ...

fn choose() -> tuple[complex, int32] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let (number, count) = handle choose():
        effect Choice.pick() => resume (complex(1.0, 2.0), 3)
    print(number)
    print(count)
""",
        "1+2i\n3\n",
    )


def test_complex_tuple_function_result_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[complex, int32]:
        ...

fn choose() -> tuple[complex, int32] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let (number, count) = handle choose():
        effect Choice.pick():
            let first: tuple[complex, int32] = resume (complex(1.0, 2.0), 3)
            let second: tuple[complex, int32] = resume (complex(4.0, 5.0), 6)
            return first
    print(number)
    print(count)
""",
        "1+2i\n3\n",
    )


def test_complex_tuple_destructuring_in_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[complex, int32]:
        ...

fn choose() -> tuple[complex, int32] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let (number, count) = handle choose():
        effect Choice.pick():
            let first: tuple[complex, int32] = resume (complex(1.0, 2.0), 3)
            let second: tuple[complex, int32] = resume (complex(4.0, 5.0), 6)
            let (other, _) = second
            print(other)
            return first
    print(number)
    print(count)
""",
        "4+5i\n1+2i\n3\n",
    )


def test_complex_tuple_destructuring_before_handler_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[complex, int32]:
        ...

fn choose() -> tuple[complex, int32] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let (number, count) = handle choose():
        effect Choice.pick():
            let first: tuple[complex, int32] = resume (complex(1.0, 2.0), 3)
            let (other, _) = first
            print(other)
            abort first
    print(number)
    print(count)
""",
        "1+2i\n1+2i\n3\n",
    )


def test_complex_tuple_rest_destructuring_in_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[int32, complex, int32]:
        ...

fn choose() -> tuple[int32, complex, int32] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let (count, number, last) = handle choose():
        effect Choice.pick():
            let result: tuple[int32, complex, int32] = resume (3, complex(1.0, 2.0), 4)
            let (head, ...tail) = result
            let (other, _) = tail
            print(head)
            print(other)
            return result
    print(count)
    print(number)
    print(last)
""",
        "3\n1+2i\n3\n1+2i\n4\n",
    )


def test_destructured_handler_values_released_on_nested_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[complex, int32]:
        ...
    fn next(count: int32) -> int32:
        ...

fn choose() -> tuple[complex, int32] & {Choice}:
    let pair: tuple[complex, int32] = perform Choice.pick()
    let (_, count) = pair
    let ignored: int32 = perform Choice.next(count)
    return pair

fn main() -> None:
    let (number, count) = handle choose():
        effect Choice.pick():
            let first: tuple[complex, int32] = resume (complex(1.0, 2.0), 3)
            let (other, _) = first
            print(other)
            let second: tuple[complex, int32] = resume (complex(4.0, 5.0), 4)
            return second
        effect Choice.next(count):
            if count == 3:
                return resume 0
            else:
                abort (complex(7.0, 8.0), 9)
    print(number)
    print(count)
""",
        "1+2i\n7+8i\n9\n",
    )


def test_complex_record_function_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Box:
        ...

record Box:
    value: Option[complex]

fn choose() -> Box & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let Box {value} = handle choose():
        effect Choice.pick() => resume Box {value: complex(1.0, 2.0)}
    print(value ?? complex(0.0, 0.0))
""",
        "1+2i\n",
    )


@pytest.mark.parametrize(
    ("field", "printed"), [("complex", "value"), ("Option[complex]", "value ?? complex(0.0, 0.0)")]
)
def test_complex_record_function_returns_borrowed_parameter(tmp_path: Path, field: str, printed: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Box:
    value: FIELD

fn choose(box: Box) -> Box & {Choice}:
    perform Choice.pick()
    return box

fn main() -> None:
    let box: Box = Box {value: complex(1.0, 2.0)}
    let Box {value} = handle choose(box):
        effect Choice.pick() => resume 2
    print(PRINTED)
""".replace("FIELD", field).replace("PRINTED", printed),
        "1+2i\n",
    )


def test_complex_record_multiple_resume_bindings(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Box:
        ...

record Box:
    value: complex

fn choose() -> Box & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let result: Box = handle choose():
        effect Choice.pick():
            let first: Box = resume Box {value: complex(1.0, 2.0)}
            let second: Box = resume Box {value: complex(3.0, 4.0)}
            return first
    let Box {value} = result
    print(value)
""",
        "1+2i\n",
    )


def test_complex_record_operation_argument_and_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Box:
    value: complex

effect Choice:
    fn pick(value: Box) -> Box:
        ...

fn choose(value: Box) -> Box & {Choice}:
    return perform Choice.pick(value)

fn main() -> None:
    let value: Box = Box {value: complex(1.0, 2.0)}
    let result: Box = handle choose(value):
        effect Choice.pick(answer) => resume answer
    let Box {value: selected} = result
    print(selected)
""",
        "1+2i\n",
    )


@pytest.mark.parametrize(("initial", "expected"), [("Box {value: complex(1.0, 2.0)}", "1+2i\n"), ("None", "0+0i\n")])
def test_optional_complex_record_function_result(tmp_path: Path, initial: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """record Box:
    value: complex

effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: Option[Box]) -> Option[Box] & {Choice}:
    perform Choice.pick()
    return value

fn main() -> None:
    let value: Option[Box] = INITIAL
    let result: Option[Box] = handle choose(value):
        effect Choice.pick() => resume 1
    let Box {value: selected} = result ?? Box {value: complex(0.0, 0.0)}
    print(selected)
""".replace("INITIAL", initial),
        expected,
    )


@pytest.mark.parametrize(
    ("argument", "expected"), [("(3, complex(1.0, 2.0))", "1+2i\n3\n"), ("None", "0+0i\n0\n")]
)
def test_optional_complex_tuple_operation(tmp_path: Path, argument: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[tuple[int32, complex]]:
        ...

fn choose() -> int32 & {Choice}:
    let selected: Option[tuple[int32, complex]] = perform Choice.pick()
    let (count, value) = selected ?? (0, complex(0.0, 0.0))
    print(value)
    return count

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume ARGUMENT
    print(result)
""".replace("ARGUMENT", argument),
        expected,
    )


def test_optional_complex_record_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Box:
    value: complex

effect Choice:
    fn pick() -> Option[Box]:
        ...

fn choose() -> Option[Box] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let result: Option[Box] = handle choose():
        effect Choice.pick():
            let first: Option[Box] = resume Box {value: complex(1.0, 2.0)}
            let second: Option[Box] = resume None
            return first
    let Box {value} = result ?? Box {value: complex(0.0, 0.0)}
    print(value)
""",
        "1+2i\n",
    )

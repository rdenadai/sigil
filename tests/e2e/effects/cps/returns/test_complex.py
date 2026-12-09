"""Complex ownership across effect continuations."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("let first: int32 = resume 1\n            print(first)\n            return resume 2", "1+2i\n1\n1+2i\n2\n"),
        ("abort 8", "8\n"),
    ],
)
def test_complex_local_survives_resume_and_abort(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: complex = complex(1.0, 2.0)
    let answer = perform Choice.pick()
    print(value)
    return answer

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


@pytest.mark.parametrize(("value", "expected"), [("complex(1.0, 2.0)", "1+2i\n"), ("None", "0+0i\n")])
def test_optional_complex_local_survives_resume(tmp_path: Path, value: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: Option[complex] = VALUE
    let answer = perform Choice.pick()
    print(value ?? complex(0.0, 0.0))
    return answer

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""".replace("VALUE", value),
        expected * 2 + "3\n",
    )


def test_tuple_complex_local_survives_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: tuple[complex, int32] = (complex(1.0, 2.0), 7)
    let answer = perform Choice.pick()
    let (number, count) = value
    print(number)
    print(count)
    return answer

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "1+2i\n7\n1+2i\n7\n3\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        (
            "let first = resume 1\n            let second = resume 2\n            return first + second",
            "1+2i\n1+2i\n3\n",
        ),
        ("abort 8", "8\n"),
    ],
)
def test_record_complex_local_survives_resume(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Box:
    value: complex

fn choose() -> int32 & {Choice}:
    let box: Box = Box {value: complex(1.0, 2.0)}
    let answer = perform Choice.pick()
    print(box.value)
    return answer

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


def test_nested_complex_local_survives_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Box:
    value: Option[complex]

fn choose() -> int32 & {Choice}:
    let box: Box = Box {value: complex(1.0, 2.0)}
    let answer = perform Choice.pick()
    print(box.value ?? complex(0.0, 0.0))
    return answer

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "1+2i\n1+2i\n3\n",
    )


def test_complex_class_field_assignment_from_operation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

class Box:
    value: complex = complex(1.0, 2.0)

fn choose() -> int32 & {Choice}:
    let box = Box()
    box.value := perform Choice.pick()
    print(box.value)
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume complex(3.0, 4.0)
            let second = resume complex(5.0, 6.0)
            return first + second
    print(result)
""",
        "3+4i\n5+6i\n2\n",
    )


def test_complex_local_assignment_after_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: complex = complex(1.0, 2.0)
    let answer = perform Choice.pick()
    print(value)
    value := complex(3.0, 4.0)
    print(value)
    return answer

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "1+2i\n3+4i\n1+2i\n3+4i\n3\n",
    )


def test_complex_local_assignment_from_operation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn choose() -> int32 & {Choice}:
    let value: complex = complex(1.0, 2.0)
    value := perform Choice.pick()
    print(value)
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume complex(3.0, 4.0)
            let second = resume complex(5.0, 6.0)
            return first + second
    print(result)
""",
        "3+4i\n5+6i\n2\n",
    )


def test_optional_complex_assignment_after_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: Option[complex] = complex(1.0, 2.0)
    let answer = perform Choice.pick()
    print(value ?? complex(0.0, 0.0))
    value := None
    print(value ?? complex(0.0, 0.0))
    return answer

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "1+2i\n0+0i\n1+2i\n0+0i\n3\n",
    )


def test_complex_operation_value_survives_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn choose() -> int32 & {Choice}:
    let selected: complex = perform Choice.pick()
    print(selected)
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume complex(2.0, 3.0)
            let second = resume complex(4.0, 5.0)
            return first + second
    print(result)
""",
        "2+3i\n4+5i\n2\n",
    )


def test_optional_complex_operation_value_survives_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[complex]:
        ...

fn choose() -> int32 & {Choice}:
    let selected = perform Choice.pick()
    print(selected ?? complex(0.0, 0.0))
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume complex(2.0, 3.0)
            let second = resume None
            return first + second
    print(result)
""",
        "2+3i\n0+0i\n2\n",
    )


def test_destructure_complex_tuple_from_operation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[complex, int32]:
        ...

fn choose() -> int32 & {Choice}:
    let (number, count) = perform Choice.pick()
    print(number)
    return count

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume (complex(1.0, 2.0), 3)
            let second = resume (complex(4.0, 5.0), 6)
            return first + second
    print(result)
""",
        "1+2i\n4+5i\n9\n",
    )


def test_direct_destructure_complex_tuple_from_operation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[complex, int32]:
        ...

fn main() -> None:
    let (number, count) = handle perform Choice.pick():
        effect Choice.pick() => resume (complex(1.0, 2.0), 3)
    print(number)
    print(count)
""",
        "1+2i\n3\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("let first = resume Box {value: complex(1.0, 2.0)}\n            return first", "1+2i\n1\n"),
        ("abort 8", "8\n"),
    ],
)
def test_destructure_complex_record_from_operation(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Box:
        ...

record Box:
    value: complex

fn choose() -> int32 & {Choice}:
    let Box {value} = perform Choice.pick()
    print(value)
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


def test_record_with_optional_complex_operation_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Box:
        ...

record Box:
    value: Option[complex]

fn choose() -> int32 & {Choice}:
    let Box {value} = perform Choice.pick()
    print(value ?? complex(0.0, 0.0))
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume Box {value: complex(1.0, 2.0)}
    print(result)
""",
        "1+2i\n1\n",
    )


def test_optional_complex_operation_argument_aborted(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: Option[complex]) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: Option[complex] = complex(1.0, 2.0)
    return perform Choice.pick(value)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick(value) => abort 8
    print(result)
""",
        "8\n",
    )


def test_unused_optional_complex_operation_result_is_released(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[complex]:
        ...

fn choose() -> int32 & {Choice}:
    perform Choice.pick()
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume complex(2.0, 3.0)
    print(result)
""",
        "1\n",
    )


@pytest.mark.parametrize(("initial", "expected"), [("None", "effect\n2+3i\n1\n"), ("complex(1.0, 2.0)", "1+2i\n1\n")])
def test_complex_coalesce_fallback_performs_lazily(tmp_path: Path, initial: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn choose() -> int32 & {Choice}:
    let initial: Option[complex] = INITIAL
    let selected: complex = initial ?? perform Choice.pick()
    print(selected)
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            print('effect')
            return resume complex(2.0, 3.0)
    print(result)
""".replace("INITIAL", initial),
        expected,
    )


def test_unused_complex_operation_result_is_released(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn choose() -> int32 & {Choice}:
    perform Choice.pick()
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume complex(2.0, 3.0)
    print(result)
""",
        "1\n",
    )


def test_complex_operation_argument_is_safe_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: complex) -> complex:
        ...

fn choose() -> int32 & {Choice}:
    let selected: complex = perform Choice.pick(complex(1.0, 2.0))
    print(selected)
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick(value):
            let first = resume value
            let second = resume value
            return first + second
    print(result)
""",
        "1+2i\n1+2i\n2\n",
    )


def test_owned_complex_operation_argument_is_released(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: complex) -> int32:
        ...

fn make() -> complex:
    return complex(1.0, 2.0)

fn choose() -> int32 & {Choice}:
    return perform Choice.pick(make())

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick(value):
            print(value)
            return resume 1
    print(result)
""",
        "1+2i\n1\n",
    )


def test_owned_complex_resume_argument_is_released(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn make() -> complex:
    return complex(1.0, 2.0)

fn choose() -> int32 & {Choice}:
    let selected = perform Choice.pick()
    print(selected)
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume make()
    print(result)
""",
        "1+2i\n1\n",
    )


def test_owned_complex_effectful_function_argument_is_released(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn make() -> complex:
    return complex(1.0, 2.0)

fn choose(value: complex) -> int32 & {Choice}:
    let number = perform Choice.pick()
    print(value)
    return number

fn outer() -> int32 & {Choice}:
    return choose(make())

fn main() -> None:
    let result: int32 = handle outer():
        effect Choice.pick() => resume 1
    print(result)
""",
        "1+2i\n1\n",
    )


def test_owned_complex_argument_of_direct_handle_is_released(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: complex) -> int32:
        ...

fn make() -> complex:
    return complex(1.0, 2.0)

fn main() -> None:
    let result: int32 = handle perform Choice.pick(make()):
        effect Choice.pick(value):
            print(value)
            return resume 1
    print(result)
""",
        "1+2i\n1\n",
    )


def test_complex_operation_as_print_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn choose() -> int32 & {Choice}:
    print(perform Choice.pick())
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume complex(2.0, 3.0)
    print(result)
""",
        "2+3i\n1\n",
    )


@pytest.mark.parametrize(
    ("value_type", "printed"), [("complex", "value"), ("Option[complex]", "value ?? complex(0.0, 0.0)")]
)
def test_generic_complex_capture_has_independent_ownership(tmp_path: Path, value_type: str, printed: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose[T](value: T) -> int32 & {Choice}:
    let copy: T = value
    perform Choice.pick()
    return 1

fn main() -> None:
    let value: VALUE_TYPE = complex(1.0, 2.0)
    let result: int32 = handle choose[VALUE_TYPE](value):
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(PRINTED)
    print(result)
""".replace("VALUE_TYPE", value_type).replace("PRINTED", printed),
        "1+2i\n2\n",
    )


@pytest.mark.parametrize("answer", ["complex(1.0, 2.0)", "make()"])
def test_direct_handle_complex_operation_result(tmp_path: Path, answer: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn main() -> None:
    let value: complex = handle perform Choice.pick():
        effect Choice.pick() => resume ANSWER
    print(value)
fn make() -> complex:
    return complex(1.0, 2.0)
""".replace("ANSWER", answer),
        "1+2i\n",
    )


def test_direct_handle_aborts_with_complex(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn main() -> None:
    let value: complex = handle perform Choice.pick():
        effect Choice.pick() => abort complex(1.0, 2.0)
    print(value)
""",
        "1+2i\n",
    )


@pytest.mark.parametrize(("answer", "expected"), [("complex(1.0, 2.0)", "1+2i\n"), ("None", "0+0i\n")])
def test_direct_handle_optional_complex_result(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[complex]:
        ...

fn main() -> None:
    let value: Option[complex] = handle perform Choice.pick():
        effect Choice.pick() => resume ANSWER
    print(value ?? complex(0.0, 0.0))
""".replace("ANSWER", answer),
        expected,
    )


@pytest.mark.parametrize(("second", "expected"), [("resume 2", "1+2i\n3\n"), ("abort 8", "8\n")])
def test_complex_operation_result_captured_by_later_effect(tmp_path: Path, second: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...
    fn next() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let selected = perform Choice.pick()
    let number = perform Choice.next()
    print(selected)
    return number + 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume complex(1.0, 2.0)
        effect Choice.next() => ACTION
    print(result)
""".replace("ACTION", second),
        expected,
    )


def test_complex_operation_results_survive_cloning(tmp_path: Path) -> None:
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
            let first: complex = resume complex(2.0, 3.0)
            let second: complex = resume complex(4.0, 5.0)
            return first
    print(value)
""",
        "2+3i\n",
    )


def test_option_complex_operation_result_survives_cloning(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[complex]:
        ...

fn choose() -> Option[complex] & {Choice}:
    let picked: Option[complex] = perform Choice.pick()
    return picked

fn main() -> None:
    let value: Option[complex] = handle choose():
        effect Choice.pick() => resume complex(2.0, 3.0)
    print('ok')
""",
        "ok\n",
    )

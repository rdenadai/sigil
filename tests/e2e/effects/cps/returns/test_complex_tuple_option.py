"""Optional complex tuple payloads for docs/examples/04-expert/20-effects.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_numeric_complex_union_local_survives_cloned_continuation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let selected: union[string, complex] = 3
    let result: int32 = perform Choice.pick()
    return result

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "3\n",
    )


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        ("complex(1.0, 2.0)", "None", "1+2i\n0+0i\n9\n"),
        ("None", "complex(4.0, 5.0)", "0+0i\n4+5i\n9\n"),
    ],
)
def test_optional_complex_tuple_survives_multiple_resumes(
    tmp_path: Path, first: str, second: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[Option[complex], int32]:
        ...

fn choose() -> int32 & {Choice}:
    let (number, count) = perform Choice.pick()
    print(number ?? complex(0.0, 0.0))
    return count

fn main() -> None:
    let first_value: Option[complex] = FIRST
    let second_value: Option[complex] = SECOND
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume (first_value, 3)
            let second = resume (second_value, 6)
            return first + second
    print(result)
""".replace("FIRST", first).replace("SECOND", second),
        expected,
    )


def test_optional_complex_tuple_aborted_before_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[Option[complex], int32]:
        ...

fn choose() -> int32 & {Choice}:
    let (number, count) = perform Choice.pick()
    print(number ?? complex(0.0, 0.0))
    return count

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => abort 8
    print(result)
""",
        "8\n",
    )


def test_optional_complex_tuple_local_survives_second_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[Option[complex], int32]:
        ...
    fn again() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let pair: tuple[Option[complex], int32] = perform Choice.pick()
    let extra: int32 = perform Choice.again()
    let (number, count) = pair
    print(number ?? complex(0.0, 0.0))
    return count + extra

fn main() -> None:
    let value: Option[complex] = complex(1.0, 2.0)
    let result: int32 = handle choose():
        effect Choice.pick() => resume (value, 3)
        effect Choice.again() => resume 4
    print(result)
""",
        "1+2i\n7\n",
    )


@pytest.mark.parametrize(("condition", "expected"), [("true", "1+2i\n"), ("false", "5+6i\n")])
def test_complex_rest_destructuring_inside_conditional_handler(tmp_path: Path, condition: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[int32, complex, int32]:
        ...

fn choose() -> tuple[int32, complex, int32] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let (_, number, _) = handle choose():
        effect Choice.pick():
            if CONDITION:
                let result: tuple[int32, complex, int32] = resume (3, complex(1.0, 2.0), 4)
                let (_, ...tail) = result
                let (other, _) = tail
                print(other)
                return result
            else:
                abort (0, complex(5.0, 6.0), 0)
    print(number)
""".replace("CONDITION", condition),
        ("1+2i\n" if condition == "true" else "") + expected,
    )


def test_complex_rest_conditional_handler_releases_on_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[int32, complex, int32]:
        ...

fn choose() -> tuple[int32, complex, int32] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let (_, number, _) = handle choose():
        effect Choice.pick():
            if true:
                let first: tuple[int32, complex, int32] = resume (3, complex(1.0, 2.0), 4)
                let (_, ...tail) = first
                let (other, _) = tail
                let second: tuple[int32, complex, int32] = resume (5, complex(7.0, 8.0), 6)
                print(other)
                abort second
            else:
                abort (0, complex(5.0, 6.0), 0)
    print(number)
""",
        "1+2i\n7+8i\n",
    )


def test_generic_record_complex_result_survives_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Box[T]:
    value: T

effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: Box[complex]) -> Box[complex] & {Choice}:
    perform Choice.pick()
    return value

fn main() -> None:
    let value: Box[complex] = Box[complex] {value: complex(1.0, 2.0)}
    let result: Box[complex] = handle choose(value):
        effect Choice.pick():
            let first: Box[complex] = resume 1
            let second: Box[complex] = resume 2
            return first
    print(result.value)
""",
        "1+2i\n",
    )


def test_generic_record_complex_result_survives_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Box[T]:
    value: T

effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: Box[complex]) -> Box[complex] & {Choice}:
    perform Choice.pick()
    return value

fn main() -> None:
    let value: Box[complex] = Box[complex] {value: complex(1.0, 2.0)}
    let result: Box[complex] = handle choose(value):
        effect Choice.pick() => abort Box[complex] {value: complex(3.0, 4.0)}
    print(value.value)
    print(result.value)
""",
        "1+2i\n3+4i\n",
    )


def test_generic_record_complex_operation_resumes_twice(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Box[T]:
    value: T

effect Choice:
    fn pick() -> Box[complex]:
        ...

fn choose() -> int32 & {Choice}:
    let value: Box[complex] = perform Choice.pick()
    print(value.value)
    return 1

fn main() -> None:
    let argument: Box[complex] = Box[complex] {value: complex(1.0, 2.0)}
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""",
        "1+2i\n1+2i\n2\n",
    )


@pytest.mark.parametrize("present", [True, False])
def test_optional_generic_record_complex_operation(tmp_path: Path, present: bool) -> None:
    run_with_asan(
        tmp_path,
        """record Box[T]:
    value: T

effect Choice:
    fn pick() -> Option[Box[complex]]:
        ...

fn choose() -> int32 & {Choice}:
    let value: Option[Box[complex]] = perform Choice.pick()
    return 1

fn main() -> None:
    let boxed: Box[complex] = Box[complex] {value: complex(1.0, 2.0)}
    let argument: Option[Box[complex]] = ARGUMENT
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""".replace("ARGUMENT", "boxed" if present else "None"),
        "2\n",
    )


def test_nested_handler_conditional_after_destructuring(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[int32, complex, int32]:
        ...

fn choose() -> tuple[int32, complex, int32] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let (_, number, _) = handle choose():
        effect Choice.pick():
            if true:
                let result: tuple[int32, complex, int32] = resume (3, complex(1.0, 2.0), 4)
                let (_, ...tail) = result
                let (other, _) = tail
                if true:
                    print(other)
                    return result
                else:
                    abort (0, complex(3.0, 4.0), 0)
            else:
                abort (0, complex(5.0, 6.0), 0)
    print(number)
""",
        "1+2i\n1+2i\n",
    )


@pytest.mark.parametrize("present", [True, False])
def test_complex_union_coalesce_effectful_fallback(tmp_path: Path, present: bool) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> union[int32, complex]:
        ...

fn consume(value: union[int32, complex]) -> int32:
    return 1

fn choose(value: Option[union[int32, complex]]) -> int32 & {Choice}:
    let selected: union[int32, complex] = value ?? perform Choice.pick()
    return consume(selected)

fn main() -> None:
    let value: union[int32, complex] = complex(1.0, 2.0)
    let argument: Option[union[int32, complex]] = ARGUMENT
    let result: int32 = handle choose(argument):
        effect Choice.pick():
            print('fallback')
            let first = resume value
            let second = resume value
            return first + second
    print(result)
""".replace("ARGUMENT", "value" if present else "None"),
        "1\n" if present else "fallback\n2\n",
    )


@pytest.mark.parametrize("argument", ["Err(value)", "Ok(7)"])
def test_result_complex_union_operation_resumes_twice(tmp_path: Path, argument: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, union[int32, complex]]:
        ...

fn choose() -> int32 & {Choice}:
    let selected: Result[int32, union[int32, complex]] = perform Choice.pick()
    return 1

fn main() -> None:
    let value: union[int32, complex] = complex(1.0, 2.0)
    let argument: Result[int32, union[int32, complex]] = ARGUMENT
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""".replace("ARGUMENT", argument),
        "2\n",
    )


def test_tuple_complex_union_operation_resumes_twice(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[int32, union[int32, complex]]:
        ...

fn choose() -> int32 & {Choice}:
    let selected: tuple[int32, union[int32, complex]] = perform Choice.pick()
    return 1

fn main() -> None:
    let value: union[int32, complex] = complex(1.0, 2.0)
    let argument: tuple[int32, union[int32, complex]] = (7, value)
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""",
        "2\n",
    )


def test_tuple_complex_union_middle_field_survives_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[int32, union[int32, complex], int32]:
        ...

fn choose() -> int32 & {Choice}:
    let (first, _, last) = perform Choice.pick()
    return first + last

fn main() -> None:
    let value: union[int32, complex] = complex(1.0, 2.0)
    let argument: tuple[int32, union[int32, complex], int32] = (7, value, 9)
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""",
        "32\n",
    )


def test_list_spread_of_string_union_survives_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(items: list[union[int32, string]]) -> int32 & {Choice}:
    let copy: list[union[int32, string]] = [...items, perform Choice.pick()]
    return int32(len(copy))

fn main() -> None:
    let text: string = input()
    let value: union[int32, string] = text
    let items: list[union[int32, string]] = [value]
    let result: int32 = handle choose(items):
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "4\n",
        input_data="hello\n",
    )


def test_set_of_scalar_union_keeps_distinct_members(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let number: union[int32, string] = 7
    let text: union[int32, string] = input()
    let items: set[union[int32, string]] = {number, text, number}
    print(len(items))
""",
        "2\n",
        input_data="hello\n",
    )


def test_record_spread_with_complex_union_survives_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Config:
    value: union[int32, complex]
    count: int32

effect Choice:
    fn pick() -> int32:
        ...

fn choose(base: Config) -> int32 & {Choice}:
    let result: Config = Config { ...base, count: perform Choice.pick() }
    return result.count

fn main() -> None:
    let value: union[int32, complex] = complex(1.0, 2.0)
    let base: Config = Config {value: value, count: 0}
    let result: int32 = handle choose(base):
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "3\n",
    )


def test_record_spread_with_complex_union_cleans_up_on_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Config:
    value: union[int32, complex]
    count: int32

effect Choice:
    fn pick() -> int32:
        ...

fn choose(base: Config) -> int32 & {Choice}:
    let result: Config = Config { ...base, count: perform Choice.pick() }
    return result.count

fn main() -> None:
    let value: union[int32, complex] = complex(1.0, 2.0)
    let base: Config = Config {value: value, count: 7}
    let result: int32 = handle choose(base):
        effect Choice.pick() => abort 0
    print(base.count)
    print(result)
""",
        "7\n0\n",
    )


def test_record_spread_with_string_union_survives_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Config:
    value: union[int32, string]
    count: int32

effect Choice:
    fn pick() -> int32:
        ...

fn choose(base: Config) -> int32 & {Choice}:
    let result: Config = Config { ...base, count: perform Choice.pick() }
    return result.count

fn main() -> None:
    let value: union[int32, string] = input()
    let base: Config = Config {value: value, count: 0}
    let result: int32 = handle choose(base):
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "3\n",
        input_data="hello\n",
    )


def test_record_with_complex_union_operation_resumes_twice(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Box:
    value: union[int32, complex]

effect Choice:
    fn pick() -> Box:
        ...

fn choose() -> int32 & {Choice}:
    let value: Box = perform Choice.pick()
    return 1

fn main() -> None:
    let value: union[int32, complex] = complex(1.0, 2.0)
    let argument: Box = Box {value: value}
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""",
        "2\n",
    )


def test_record_with_complex_and_complex_union_operation_resumes_twice(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Box:
    value: union[int32, complex]
    extra: complex

effect Choice:
    fn pick() -> Box:
        ...

fn choose() -> int32 & {Choice}:
    let value: Box = perform Choice.pick()
    print(value.extra)
    return 1

fn main() -> None:
    let value: union[int32, complex] = complex(1.0, 2.0)
    let argument: Box = Box {value: value, extra: complex(3.0, 4.0)}
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""",
        "3+4i\n3+4i\n2\n",
    )


def test_tuple_with_complex_and_complex_union_operation_resumes_twice(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[union[int32, complex], complex]:
        ...

fn choose() -> int32 & {Choice}:
    let (value, extra) = perform Choice.pick()
    print(extra)
    return 1

fn main() -> None:
    let value: union[int32, complex] = complex(1.0, 2.0)
    let argument: tuple[union[int32, complex], complex] = (value, complex(3.0, 4.0))
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""",
        "3+4i\n3+4i\n2\n",
    )


def test_record_with_complex_and_complex_union_operation_aborts(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Box:
    value: union[int32, complex]
    extra: complex

effect Choice:
    fn pick() -> Box:
        ...

fn choose() -> int32 & {Choice}:
    let value: Box = perform Choice.pick()
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => abort 7
    print(result)
""",
        "7\n",
    )


def test_optional_tuple_with_complex_union_operation_resumes_twice(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[tuple[union[int32, complex], complex]]:
        ...

fn choose() -> int32 & {Choice}:
    let value: Option[tuple[union[int32, complex], complex]] = perform Choice.pick()
    let fallback: tuple[union[int32, complex], complex] = (1, complex(0.0, 0.0))
    let (item, extra) = value ?? fallback
    print(extra)
    return 1

fn main() -> None:
    let value: union[int32, complex] = complex(1.0, 2.0)
    let argument: tuple[union[int32, complex], complex] = (value, complex(3.0, 4.0))
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""",
        "3+4i\n3+4i\n2\n",
    )


@pytest.mark.parametrize(
    ("argument", "expected"),
    [("Ok(complex(1.0, 2.0))", "1+2i\n1+2i\n2\n"), ("Err(7)", "0\n0\n2\n")],
)
def test_result_with_complex_operation_resumes_twice(tmp_path: Path, argument: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[complex, int32]:
        ...

fn choose() -> int32 & {Choice}:
    let value: Result[complex, int32] = perform Choice.pick()
    match value:
        Ok(number) => print(number)
        _ => print(0)
    return 1

fn main() -> None:
    let argument: Result[complex, int32] = ARGUMENT
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""".replace("ARGUMENT", argument),
        expected,
    )


def test_effectful_function_returns_complex_result_twice(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: Result[complex, int32]) -> Result[complex, int32] & {Choice}:
    perform Choice.pick()
    return value

fn main() -> None:
    let argument: Result[complex, int32] = Ok(complex(1.0, 2.0))
    let result: Result[complex, int32] = handle choose(argument):
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return second
    match result:
        Ok(number) => print(number)
        _ => print(0)
    match argument:
        Ok(number) => print(number)
        _ => print(0)
""",
        "1+2i\n1+2i\n",
    )


@pytest.mark.parametrize(
    ("kind", "value"),
    [("int8", "int8(-7)"), ("byte", "byte(255)"), ("char", "c'🙂'")],
)
def test_small_primitive_complex_union_operation_resumes_twice(tmp_path: Path, kind: str, value: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> union[complex, KIND]:
        ...

fn choose() -> int32 & {Choice}:
    let value: union[complex, KIND] = perform Choice.pick()
    return 1

fn main() -> None:
    let argument: union[complex, KIND] = VALUE
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""".replace("KIND", kind).replace("VALUE", value),
        "2\n",
    )


def test_result_with_complex_error_operation_resumes_twice(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, complex]:
        ...

fn choose() -> int32 & {Choice}:
    let value: Result[int32, complex] = perform Choice.pick()
    return 1

fn main() -> None:
    let argument: Result[int32, complex] = Err(complex(1.0, 2.0))
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""",
        "2\n",
    )

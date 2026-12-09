"""Managed unions and unions nested in aggregate payloads for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("present", [True, False])
def test_optional_string_union_operation_survives_multiple_resumes(tmp_path: Path, present: bool) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[union[int32, string]]:
        ...

fn choose() -> int32 & {Choice}:
    let selected: Option[union[int32, string]] = perform Choice.pick()
    return 1

fn main() -> None:
    let text: string = input()
    let value: union[int32, string] = text
    let argument: Option[union[int32, string]] = ARGUMENT
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""".replace("ARGUMENT", "value" if present else "None"),
        "2\n",
        input_data="hello\n",
    )


@pytest.mark.parametrize(("handler", "expected"), [("resume 1", "2\n"), ("abort 0", "0\n")])
def test_optional_string_union_capture_survives_resume_and_abort(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn consume(value: Option[union[int32, string]]) -> int32:
    return 1

fn choose(value: Option[union[int32, string]]) -> int32 & {Choice}:
    let copy: Option[union[int32, string]] = value
    let number: int32 = perform Choice.pick()
    return consume(copy) + number

fn main() -> None:
    let text: string = input()
    let value: union[int32, string] = text
    let argument: Option[union[int32, string]] = value
    let result: int32 = handle choose(argument):
        effect Choice.pick() => HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
        input_data="hello\n",
    )


def test_optional_string_union_effect_result_is_forwarded(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[union[int32, string]]:
        ...

fn choose() -> Option[union[int32, string]] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let text: string = input()
    let value: union[int32, string] = text
    let argument: Option[union[int32, string]] = value
    let result: Option[union[int32, string]] = handle choose():
        effect Choice.pick() => resume argument
    print('ok')
""",
        "ok\n",
        input_data="hello\n",
    )


def test_tuple_string_union_operation_survives_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[int32, union[int32, string]]:
        ...

fn choose() -> int32 & {Choice}:
    let selected: tuple[int32, union[int32, string]] = perform Choice.pick()
    return 1

fn main() -> None:
    let text: string = input()
    let value: union[int32, string] = text
    let pair: tuple[int32, union[int32, string]] = (7, value)
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume pair
            let second = resume pair
            return first + second
    print(result)
""",
        "2\n",
        input_data="hello\n",
    )


@pytest.mark.parametrize("argument", ["Err(value)", "Ok(7)"])
def test_result_string_union_operation_survives_multiple_resumes(tmp_path: Path, argument: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, union[int32, string]]:
        ...

fn choose() -> int32 & {Choice}:
    let selected: Result[int32, union[int32, string]] = perform Choice.pick()
    return 1

fn main() -> None:
    let text: string = input()
    let value: union[int32, string] = text
    let argument: Result[int32, union[int32, string]] = ARGUMENT
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""".replace("ARGUMENT", argument),
        "2\n",
        input_data="hello\n",
    )


@pytest.mark.parametrize("present", [True, False])
def test_union_coalescing_effectful_fallback(tmp_path: Path, present: bool) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> union[int32, string]:
        ...

fn consume(value: union[int32, string]) -> int32:
    return 1

fn choose(value: Option[union[int32, string]]) -> int32 & {Choice}:
    let selected: union[int32, string] = value ?? perform Choice.pick()
    return consume(selected)

fn main() -> None:
    let text: string = input()
    let value: union[int32, string] = text
    let argument: Option[union[int32, string]] = ARGUMENT
    let result: int32 = handle choose(argument):
        effect Choice.pick():
            print('fallback')
            let first = resume value
            let second = resume value
            return first + second
    print(result)
""".replace("ARGUMENT", "value" if present else "None"),
        "1\n" if present else "fallback\n2\n",
        input_data="hello\n",
    )


def test_list_union_operation_survives_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: union[int32, list[int32]]) -> union[int32, list[int32]]:
        ...

fn choose(value: list[int32]) -> int32 & {Choice}:
    let selected: union[int32, list[int32]] = perform Choice.pick(value)
    return 1

fn main() -> None:
    let values: list[int32] = [1, 2]
    let result: int32 = handle choose(values):
        effect Choice.pick(value):
            let first = resume value
            let second = resume value
            return first + second
    print(len(values))
    print(result)
""",
        "2\n2\n",
    )


@pytest.mark.parametrize(("handler", "expected"), [("resume value", "2\n1\n"), ("abort 0", "2\n0\n")])
def test_list_union_operation_preserves_borrowed_value_on_abort(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: union[int32, list[int32]]) -> union[int32, list[int32]]:
        ...

fn choose(value: list[int32]) -> int32 & {Choice}:
    let selected: union[int32, list[int32]] = perform Choice.pick(value)
    return 1

fn main() -> None:
    let values: list[int32] = [1, 2]
    let result: int32 = handle choose(values):
        effect Choice.pick(value) => HANDLER
    print(len(values))
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


@pytest.mark.parametrize("value", ["words", "items", "7"])
def test_union_with_multiple_managed_arms_releases_only_active_value(tmp_path: Path, value: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> union[int32, string, list[int32]]:
        ...

fn choose() -> int32 & {Choice}:
    let selected: union[int32, string, list[int32]] = perform Choice.pick()
    return 1

fn main() -> None:
    let words: string = input()
    let items: list[int32] = [1, 2]
    let result: int32 = handle choose():
        effect Choice.pick() => resume VALUE
    print(len(words))
    print(len(items))
    print(result)
""".replace("VALUE", value),
        "5\n2\n1\n",
        input_data="hello\n",
    )


@pytest.mark.parametrize("present", [True, False])
def test_optional_list_union_captured_across_resume(tmp_path: Path, present: bool) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn consume(value: Option[union[int32, list[int32]]]) -> int32:
    return 1

fn choose(value: Option[union[int32, list[int32]]]) -> int32 & {Choice}:
    let copy: Option[union[int32, list[int32]]] = value
    let number: int32 = perform Choice.pick()
    return consume(copy) + number

fn main() -> None:
    let items: list[int32] = [1, 2]
    let value: union[int32, list[int32]] = items
    let argument: Option[union[int32, list[int32]]] = ARGUMENT
    let result: int32 = handle choose(argument):
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(len(items))
    print(result)
""".replace("ARGUMENT", "value" if present else "None"),
        "2\n5\n",
    )


@pytest.mark.parametrize(
    ("kind", "literal"),
    [("set[int32]", "{1, 2}"), ("map[string, int32]", "{'a': 1, 'b': 2}")],
)
def test_collection_union_operation_survives_multiple_resumes(tmp_path: Path, kind: str, literal: str) -> None:
    source = """effect Choice:
    fn pick(value: union[int32, KIND]) -> union[int32, KIND]:
        ...

fn choose(value: KIND) -> int32 & {Choice}:
    let selected: union[int32, KIND] = perform Choice.pick(value)
    return 1

fn main() -> None:
    let values: KIND = LITERAL
    let result: int32 = handle choose(values):
        effect Choice.pick(value):
            let first = resume value
            let second = resume value
            return first + second
    print(len(values))
    print(result)
""".replace("KIND", kind).replace("LITERAL", literal)
    run_with_asan(tmp_path, source, "2\n2\n")


@pytest.mark.parametrize(
    ("kind", "literal"),
    [("set[int32]", "{1, 2}"), ("map[string, int32]", "{'a': 1, 'b': 2}")],
)
def test_collection_union_abort_preserves_borrowed_value(tmp_path: Path, kind: str, literal: str) -> None:
    source = """effect Choice:
    fn pick(value: union[int32, KIND]) -> union[int32, KIND]:
        ...

fn choose(value: KIND) -> int32 & {Choice}:
    let selected: union[int32, KIND] = perform Choice.pick(value)
    return 1

fn main() -> None:
    let values: KIND = LITERAL
    let result: int32 = handle choose(values):
        effect Choice.pick(value) => abort 0
    print(len(values))
    print(result)
""".replace("KIND", kind).replace("LITERAL", literal)
    run_with_asan(tmp_path, source, "2\n0\n")


def test_complex_union_operation_survives_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: union[int32, complex]) -> union[int32, complex]:
        ...

fn choose(value: complex) -> int32 & {Choice}:
    let selected: union[int32, complex] = perform Choice.pick(value)
    return 1

fn main() -> None:
    let value: complex = complex(1.0, 2.0)
    let result: int32 = handle choose(value):
        effect Choice.pick(selected):
            let first = resume selected
            let second = resume selected
            return first + second
    print(value)
    print(result)
""",
        "1+2i\n2\n",
    )


@pytest.mark.parametrize("handler", ["resume selected", "abort 0"])
def test_complex_union_operation_preserves_borrowed_value(tmp_path: Path, handler: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: union[int32, complex]) -> union[int32, complex]:
        ...

fn choose(value: complex) -> int32 & {Choice}:
    let selected: union[int32, complex] = perform Choice.pick(value)
    return 1

fn main() -> None:
    let value: complex = complex(1.0, 2.0)
    let result: int32 = handle choose(value):
        effect Choice.pick(selected) => HANDLER
    print(value)
    print(result)
""".replace("HANDLER", handler),
        "1+2i\n1\n" if handler.startswith("resume") else "1+2i\n0\n",
    )


def test_complex_union_frame_capture_survives_clones(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn consume(value: union[int32, complex]) -> int32:
    return 1

fn choose() -> int32 & {Choice}:
    let value: union[int32, complex] = complex(1.0, 2.0)
    let number: int32 = perform Choice.pick()
    return consume(value) + number

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "5\n",
    )


@pytest.mark.parametrize("member", ["complex(1.0, 2.0)", "7"])
def test_complex_union_effect_result_forwarded(tmp_path: Path, member: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> union[int32, complex]:
        ...

fn choose() -> (union[int32, complex]) & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let value: union[int32, complex] = MEMBER
    let result: union[int32, complex] = handle choose():
        effect Choice.pick():
            let first = resume value
            let second = resume value
            return first
    print('ok')
""".replace("MEMBER", member),
        "ok\n",
    )


@pytest.mark.parametrize("argument", ["value", "None"])
def test_optional_complex_union_operation_resumes_twice(tmp_path: Path, argument: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[union[int32, complex]]:
        ...

fn choose() -> int32 & {Choice}:
    let selected: Option[union[int32, complex]] = perform Choice.pick()
    return 1

fn main() -> None:
    let value: union[int32, complex] = complex(1.0, 2.0)
    let argument: Option[union[int32, complex]] = ARGUMENT
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume argument
            let second = resume argument
            return first + second
    print(result)
""".replace("ARGUMENT", argument),
        "2\n",
    )


@pytest.mark.parametrize("member", ["words", "complex(1.0, 2.0)", "7"])
def test_mixed_complex_union_copies_selected_arm(tmp_path: Path, member: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> union[int32, string, complex]:
        ...

fn choose() -> int32 & {Choice}:
    let selected: union[int32, string, complex] = perform Choice.pick()
    return 1

fn main() -> None:
    let words: string = input()
    let value: union[int32, string, complex] = MEMBER
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume value
            let second = resume value
            return first + second
    print(len(words))
    print(result)
""".replace("MEMBER", member),
        "5\n2\n",
        input_data="hello\n",
    )

from __future__ import annotations

import signal
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_compiler_executes_arithmetic_and_conditionals(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn answer(value: int32) -> int32:
    if value == 42:
        return value
    else:
        return 0

fn main() -> int32:
    return answer(42)
""",
    )

    assert result.returncode == 42, result.stderr


@pytest.mark.parametrize("annotation", ["int32", "(int32)"])
def test_main_grouped_status_preserves_exit_code(tmp_path: Path, annotation: str) -> None:
    result = run_program(tmp_path, f"fn main() -> {annotation}:\n    return 42\n")
    assert result.returncode == 42, result.stderr


def test_main_bare_return_exits_before_following_statement(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    print(1)
    return
    print(2)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


def test_native_none_function_releases_locals_on_fallthrough(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn report(value: int32) -> None:
    let values: list[int32] = [value]
    print(len(values))

fn main() -> None:
    report(42)
""",
        "1\n",
    )


@pytest.mark.parametrize("annotation", ["Result[None, PipelineError]", "(Result[None, PipelineError])"])
@pytest.mark.parametrize("error", [False, True])
def test_main_grouped_result_preserves_exit_code(tmp_path: Path, annotation: str, error: bool) -> None:
    body = (
        """    let values: list[int32] = [1, 2]
    for value in iter(values):
        values.append(3)
    return Ok(None)
"""
        if error
        else "    return Ok(None)\n"
    )
    result = run_program(tmp_path, f"fn main() -> {annotation}:\n{body}")
    assert (result.returncode != 0) == error, result.stderr
    if error:
        assert "source_mutated" in result.stderr


def test_native_compiler_executes_float_comparison(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let value: float32 = 84.0 / 2.0
    if value == 42.0:
        return 42
    else:
        return 0
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_float64_comparison(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    print(float64(1.5) < float64(2.5))
    print(float64(2.5) >= float64(2.5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\ntrue\n"


def test_native_compiler_iterates_unicode_strings_by_scalar(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        r"""fn main() -> None:
    let value: string = 'Aé\0中🙂Z'
    print(len(value))
    for index, scalar in value:
        if scalar == c'A':
            value := 'reassigned'
        if scalar == c'é':
            continue
        if scalar == c'Z':
            break
        print(index)
        print(scalar)
        for inner in 'é🙂':
            print(inner)
            break
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "6\n0\nA\né\n2\n\0\né\n3\n中\né\n4\n🙂\né\n"


@pytest.mark.parametrize(
    ("source", "replacement", "expected"),
    [
        ("0..3", "100", "0\n1\n2\n"),
        ("range(3, 0, -1)", "-10", "3\n2\n1\n"),
    ],
    ids=["ascending-literal", "descending-builtin"],
)
def test_mutating_range_binding_does_not_change_traversal(
    tmp_path: Path, source: str, replacement: str, expected: str
) -> None:
    result = run_program(
        tmp_path,
        f"""fn main() -> None:
    let value: int32 = 77
    for value in {source}:
        print(value)
        value := {replacement}
    print(value)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == expected + "77\n"


@pytest.mark.parametrize(
    "source",
    ["iter([4, 5, 6])", "[4, 5, 6]", "![4, 5, 6]", "'Aé🙂'"],
    ids=["iterator", "list", "array", "string"],
)
def test_mutating_index_binding_does_not_change_traversal(tmp_path: Path, source: str) -> None:
    result = run_program(
        tmp_path,
        f"""fn main() -> Result[None, PipelineError]:
    for index, value in {source}:
        print(index)
        index := 50
    return Ok(None)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n1\n2\n"


def test_native_compiler_preserves_embedded_nul_in_strings(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        r"""fn main() -> None:
    let value: string = 'a\0b'
    print(len(value))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n"


def test_native_compiler_iter_builtin_uses_unicode_scalars(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        r"""fn main() -> Result[None, PipelineError]:
    let cursor: Iterator[char] = iter('Aé\0中🙂Z')
    let first: Option[char] = try next(cursor)
    print(first ?? c'?')
    for scalar in take(cursor, 0):
        print('unexpected')
    for index, scalar in take(skip(cursor, 1), 2):
        print(index)
        print(scalar)
    for scalar in cursor:
        print(scalar)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "A\n0\n\0\n1\n中\n🙂\nZ\n"


def test_native_compiler_converts_char_to_string(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let value: char = c'🙂'
    print(string(value))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "🙂\n"


def test_native_compiler_converts_string_to_char(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let value: char = char('🙂')
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "🙂\n"


# Coverage: docs/examples/01-basics/08-builtins-and-casts.sl
def test_native_compiler_converts_char_to_code_point(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn code(value: char) -> int64:
    return int64(value)

fn main() -> None:
    let letter: char = c'a'
    print(int32(letter))
    print(int(c'é'))
    print(code(c'🙂'))
    print(byte(c'A'))
    print(byte(c'é'))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "97\n233\n128578\n65\n233\n"


# Coverage: docs/examples/01-basics/08-builtins-and-casts.sl
@pytest.mark.parametrize("source", ["c'Ā'", "symbol"])
def test_native_compiler_traps_char_above_byte_range(tmp_path: Path, source: str) -> None:
    result = run_program(
        tmp_path,
        f"""fn main() -> None:
    for symbol in '€':
        print(byte({source}))
""",
        capture_native_output=True,
    )

    assert result.returncode == -signal.SIGILL, result.stderr


@pytest.mark.parametrize("receiver", ["self", ""])
def test_native_compiler_interpolates_stringable_class(tmp_path: Path, receiver: str) -> None:
    result = run_program(
        tmp_path,
        f"""class Person:
    name: string

    fn new(name: string):
        self.name = name

    fn to_string({receiver}) -> string:
        return `Person({{self.name}})`

fn main() -> None:
    let person = Person('Ada')
    print(`user={{person}}`)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "user=Person(Ada)\n"


def test_native_compiler_reaches_an_inherited_or_implicit_self_to_string(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Named:
    fn to_string(self) -> string:
        ...

class Person:
    name: string

    fn new(name: string):
        self.name = name

    fn to_string() -> string:
        return `Person({self.name})`

class Child(Person):
    fn new(name: string):
        super(name)

fn show(value: Stringable) -> string:
    return value.to_string()

fn named(value: Named) -> string:
    return value.to_string()

fn main() -> None:
    let child = Child('Bo')
    print(`user={child}`)
    print(show(child))
    print(named(Person('Ada')))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "user=Person(Bo)\nPerson(Bo)\nPerson(Ada)\n"


def test_native_compiler_preserves_embedded_nul_string_data(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let value: string = 'A\\u{0000}B'
    print(len(value))
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.encode() == b"3\nA\x00B\n"


def test_native_compiler_compares_embedded_nul_strings_by_full_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let value: string = 'A\\u{0000}B'
    print(value == 'A\\u{0000}B')
    print(value == 'A\\u{0000}C')
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\nfalse\n"


def test_native_compiler_input_preserves_unicode_scalars(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let value: string = input()
    print(len(value))
    print(value)
""",
        capture_native_output=True,
        input_data="Aé🙂\n",
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\nAé🙂\n"


def test_native_compiler_iterates_variadic_tuple(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: tuple[int32, ...] = (1, 2, 3)
    for value in iter(values):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2\n3\n"


def test_native_compiler_iterates_list(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: list[int32] = [1, 2, 3]
    for value in iter(values):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2\n3\n"


def test_native_compiler_iterates_set(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: set[int32] = {1, 2, 3}
    for value in iter(values):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert sorted(result.stdout.splitlines()) == ["1", "2", "3"]


def test_native_compiler_iterates_range(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    for value in iter(range(1, 4)):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2\n3\n"


def test_native_compiler_iterates_inclusive_range_expression(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    for value in iter(1..=3):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2\n3\n"


def test_native_compiler_iterates_string_codepoints(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    for index, value in iter('aé🙂'):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "a\né\n🙂\n"


def test_native_compiler_iterator_continue(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    for value in iter(range(1, 4)):
        if value == 2:
            continue
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n3\n"


def test_native_compiler_iterates_map_entries_in_insertion_order(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: map[int32, int32] = {2: 20, 1: 10}
    for entry in iter(values):
        print(entry.key)
        print(entry.value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n20\n1\n10\n"


def test_native_compiler_take_and_skip_are_lazy_iterators(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: Iterator[int32] = iter(range(1, 6))
    for value in take(values, 2):
        print(value)
    for value in skip(values, 1):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2\n4\n5\n"


def test_native_compiler_transform_and_filter_are_lazy(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn double(value: int32) -> int32:
    return value * 2

fn positive(value: int32) -> bool:
    return value > 0

fn main() -> Result[None, PipelineError]:
    let values: Iterator[int32] = iter(range(-2, 3))
    for value in transform(filter(values, positive), double):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n4\n"


def test_native_compiler_adapters_create_fresh_cursors_for_concrete_sources(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn double(value: int32) -> int32:
    return value * 2

fn main() -> Result[None, PipelineError]:
    for value in take([1, 2, 3], 2):
        print(value)
    for value in transform([1, 2, 3], double):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2\n2\n4\n6\n"


def test_native_compiler_to_list_materializes_iterator(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: list[int32] = try to_list(take(range(1, 4), 2))
    for value in values:
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2\n"


def test_native_compiler_reduce_returns_accumulator(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn add(total: int32, value: int32) -> int32:
    return total + value

fn main() -> Result[None, PipelineError]:
    let total: int32 = try reduce(range(1, 4), 0, add)
    print(total)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "6\n"


def test_native_compiler_reduce_releases_managed_accumulator(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn choose(total: list[int32], value: list[int32]) -> list[int32]:
    return value

fn main() -> Result[None, PipelineError]:
    let values: tuple[list[int32], ...] = ([1], [2])
    let total: list[int32] = try reduce(values, [0], choose)
    for value in total:
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n"


def test_native_compiler_each_invokes_callback_for_every_item(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn observe(value: int32) -> None:
    print(value)
    return None

fn main() -> Result[None, PipelineError]:
    let done: Result[None, PipelineError] = each(range(1, 4), observe)
    return done
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2\n3\n"


def test_native_compiler_pipeline_pipe_form(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn double(value: int32) -> int32:
    return value * 2

fn main() -> Result[None, PipelineError]:
    for value in range(1, 4) |> transform(double) |> take(2):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n4\n"


def test_native_compiler_placeholder_pipe_form(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let value: int32 = 10 |> _ + 5
    print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "15\n"


def test_native_compiler_pipeline_pipe_terminals(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn double(value: int32) -> int32:
    return value * 2

fn observe(value: int32) -> None:
    print(value)
    return None

fn main() -> Result[None, PipelineError]:
    let values: list[int32] = try range(1, 4) |> transform(double) |> to_list()
    let done: Result[None, PipelineError] = values |> each(observe)
    return done
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n4\n6\n"


def test_native_compiler_to_list_preserves_upstream_pipeline_error(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: list[int32] = [1, 2]
    fn mutate(value: int32) -> int32:
        values.append(3)
        return value
    let collected: list[int32] = try to_list(transform(values, mutate))
    return Ok(None)
""",
    )

    assert result.returncode != 0
    assert "pipeline error [source_mutated]: source mutated during iteration" in result.stderr


def test_native_compiler_empty_reduce_returns_seed(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn add(total: int32, value: int32) -> int32:
    return total + value

fn main() -> Result[None, PipelineError]:
    let total: int32 = try reduce(range(1, 1), 42, add)
    print(total)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_take_zero_does_not_invoke_callback(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn observe(value: int32) -> int32:
    print(value)
    return value

fn main() -> Result[None, PipelineError]:
    for value in take(transform(range(1, 4), observe), 0):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == ""


def test_native_compiler_next_advances_shared_cursor(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let cursor: Iterator[int32] = iter(range(1, 4))
    let first: Result[Option[int32], PipelineError] = next(cursor)
    let second: Result[Option[int32], PipelineError] = next(cursor)
    for value in cursor:
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n"


def test_native_compiler_invalidates_list_iterator_after_append(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: list[int32] = [1, 2]
    let cursor: Iterator[int32] = iter(values)
    let first: Result[Option[int32], PipelineError] = next(cursor)
    values.append(3)
    let second: Option[int32] = try next(cursor)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "pipeline error [source_mutated]: source mutated during iteration" in result.stderr


def test_native_compiler_reports_mutated_iterator_error_from_for_loop(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: list[int32] = [1, 2]
    for value in iter(values):
        values.append(3)
    return Ok(None)
""",
    )

    assert result.returncode != 0
    assert "pipeline error [source_mutated]: source mutated during iteration" in result.stderr


def test_native_compiler_returns_mutated_iterator_error_from_for_loop(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn iterate(values: list[int32]) -> Result[None, PipelineError]:
    for value in iter(values):
        values.append(3)
    return Ok(None)

fn main() -> Result[None, PipelineError]:
    return iterate([1, 2])
""",
    )

    assert result.returncode != 0
    assert "pipeline error [source_mutated]: source mutated during iteration" in result.stderr


def test_native_compiler_invalidates_map_iterator_after_value_replacement(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: map[int32, int32] = {1: 10}
    let cursor: Iterator[Entry[int32, int32]] = iter(values)
    let first: Result[Option[Entry[int32, int32]], PipelineError] = next(cursor)
    values.set(1, 99)
    let second: Option[Entry[int32, int32]] = try next(cursor)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "pipeline error [source_mutated]: source mutated during iteration" in result.stderr


def test_native_compiler_invalidates_map_iterator_after_class_value_change(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: int32

    fn new(value: int32):
        self.value = value

fn main() -> Result[None, PipelineError]:
    let box: Box = Box(1)
    let values: map[int32, Box] = {1: box}
    let cursor: Iterator[Entry[int32, Box]] = iter(values)
    let first: Result[Option[Entry[int32, Box]], PipelineError] = next(cursor)
    box.value := 2
    values.set(1, box)
    let second: Option[Entry[int32, Box]] = try next(cursor)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert (tmp_path / "build/program").is_file(), result.stderr
    assert result.returncode == 1, result.stderr
    assert "pipeline error [source_mutated]: source mutated during iteration" in result.stderr


def test_native_compiler_invalidates_map_iterator_after_nested_class_value_change(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: int32

    fn new(value: int32):
        self.value = value

fn main() -> Result[None, PipelineError]:
    let box: Box = Box(1)
    let wrapped: Option[Box] = box
    let values: map[int32, Option[Box]] = {1: wrapped}
    let cursor: Iterator[Entry[int32, Option[Box]]] = iter(values)
    let first: Result[Option[Entry[int32, Option[Box]]], PipelineError] = next(cursor)
    box.value := 2
    values.set(1, wrapped)
    let second: Option[Entry[int32, Option[Box]]] = try next(cursor)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert (tmp_path / "build/program").is_file(), result.stderr
    assert result.returncode == 1, result.stderr
    assert "pipeline error [source_mutated]: source mutated during iteration" in result.stderr


def test_native_compiler_transform_handles_different_element_sizes(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn constant(value: string) -> int32:
    return 7

fn main() -> Result[None, PipelineError]:
    for value in transform(['one', 'two'], constant):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n7\n"


def test_native_compiler_user_function_can_use_builtin_name(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn take(value: int32) -> int32:
    return value + 1

fn main() -> int32:
    return take(41)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_iterates_descending_range(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    for value in iter(range(6, 0, -2)):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "6\n4\n2\n"


def test_native_compiler_iterates_descending_range_expression(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    for value in iter(3..1):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n2\n"


def test_native_compiler_rejects_dynamic_negative_adapter_count(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn negative() -> int32:
    return -1

fn main() -> Result[None, PipelineError]:
    let count: int32 = negative()
    let cursor: Iterator[int32] = take(range(1, 4), count)
    let value: Option[int32] = try next(cursor)
    return Ok(None)
""",
    )

    assert result.returncode != 0
    assert "pipeline error [negative_take]: take count must be non-negative" in result.stderr


def test_native_compiler_rejects_dynamic_negative_skip_count(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn negative() -> int32:
    return -1

fn main() -> Result[None, PipelineError]:
    let count: int32 = negative()
    let cursor: Iterator[int32] = skip(range(1, 4), count)
    let value: Option[int32] = try next(cursor)
    return Ok(None)
""",
    )

    assert result.returncode != 0
    assert "pipeline error [negative_skip]: skip count must be non-negative" in result.stderr


def test_native_compiler_reports_negative_take_for_failing_iterator(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn negative() -> int32:
    return -1

fn failing() -> Result[None, PipelineError]:
    let take_cursor: Iterator[int32] = take(range(1, 4), negative())
    let skip_cursor: Iterator[int32] = skip(range(1, 4), negative())
    let take_result: Result[Option[int32], PipelineError] = next(take_cursor)
    let skip_result: Result[Option[int32], PipelineError] = next(skip_cursor)
    let value: Option[int32] = try take_result
    return Ok(None)

fn main() -> Result[None, PipelineError]:
    return failing()
""",
    )

    assert result.returncode != 0
    assert "pipeline error [negative_take]: take count must be non-negative" in result.stderr


def test_native_pipeline_error_result_is_safe_in_managed_collection(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn negative() -> int32:
    return -1

fn failure() -> Result[Option[int32], PipelineError]:
    let cursor: Iterator[int32] = take(range(1, 3), negative())
    return next(cursor)

fn main() -> Result[None, PipelineError]:
    let values: list[Result[Option[int32], PipelineError]] = [failure()]
    print(len(values))
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


@pytest.mark.skipif(sys.platform != "linux", reason="checks Linux trap signal")
@pytest.mark.parametrize("arguments", ["1, 4, step", "...(1, 4, step)"], ids=["direct", "spread"])
@pytest.mark.parametrize(
    "statement",
    [
        pytest.param("let values = RANGE", id="value"),
        pytest.param("let cursor = iter(RANGE)", id="iter"),
        pytest.param("let value = next(iter(RANGE))", id="next"),
        pytest.param("for value in iter(RANGE):\n        print(value)", id="for-iterator"),
        pytest.param("for value in RANGE:\n        print(value)", id="for-range"),
        pytest.param("let done = each(iter(RANGE), observe)", id="each"),
    ],
)
def test_native_compiler_dynamic_zero_range_step_traps(tmp_path: Path, arguments: str, statement: str) -> None:
    source = tmp_path / "program.sl"
    source.write_text(f"""fn observe(value: int32) -> None:
    print(value)
    return None

fn run(step: int32) -> Result[None, PipelineError]:
    {statement.replace("RANGE", f"range({arguments})")}
    return Ok(None)

fn main() -> None:
    run(0)
""")
    build = tmp_path / "build"
    compiled = compile_program(source, build)
    assert compiled.returncode == 0, compiled.stderr
    result = subprocess.run([build / "program"], capture_output=True, check=False, timeout=5)
    assert result.returncode == -signal.SIGILL, result.stderr


def test_native_compiler_pipeline_retains_captured_lambda(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let offset: int32 = 10
    let transformed: Iterator[int32] = transform(range(1, 3), lambda value: int32 -> int32 => value + offset)
    for value in transformed:
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "11\n12\n"


def test_native_compiler_filter_retains_captured_lambda(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let minimum: int32 = 2
    let filtered: Iterator[int32] = filter(range(1, 4), lambda value: int32 -> bool => value >= minimum)
    for value in filtered:
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n3\n"


def test_native_compiler_map_entry_retains_managed_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: map[int32, list[int32]] = {1: [10], 2: [20]}
    for entry in iter(values):
        for value in entry.value:
            print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "10\n20\n"


def test_native_compiler_next_keeps_managed_value_usable(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: tuple[list[int32], ...] = ([1], [2])
    let cursor: Iterator[list[int32]] = iter(values)
    let first: Result[Option[list[int32]], PipelineError] = next(cursor)
    for values in cursor:
        for value in values:
            print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n"


def test_native_compiler_stops_range_iterator_at_integer_boundary(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    for value in iter(range(2147483646, 2147483647, 2)):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "2147483646\n"


def test_native_compiler_enumerates_variadic_tuple(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: tuple[int32, ...] = (10, 20, 30)
    for index, value in iter(values):
        print(index)
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n10\n1\n20\n2\n30\n"


def test_native_compiler_runs_successful_result_main(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    return Ok(None)
""",
    )

    assert result.returncode == 0, result.stderr


def test_native_compiler_consumes_managed_iterator_values_twice(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: tuple[list[int32], ...] = ([1], [2])
    let cursor: Iterator[list[int32]] = iter(values)
    let first: Result[Option[list[int32]], PipelineError] = next(cursor)
    let second: Result[Option[list[int32]], PipelineError] = next(cursor)
""",
    )

    assert result.returncode == 0, result.stderr


def test_native_compiler_cleans_managed_iterator_value_on_break(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: tuple[list[int32], ...] = ([1], [2])
    for value in iter(values):
        break
    return Ok(None)
""",
    )

    assert result.returncode == 0, result.stderr


def test_native_compiler_passes_named_function_to_hof(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn apply(operation: Callable[int32, int32]) -> int32:
    return operation(41)

fn increment(value: int32) -> int32:
    return value + 1

fn main() -> int32:
    return apply(increment)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_passes_captured_closure_to_hof(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn apply(operation: Callable[int32, int32]) -> int32:
    return operation(41)

fn main() -> int32:
    let offset: int32 = 1
    let operation: Callable[int32, int32] = lambda value: int32 -> int32 => value + offset
    return apply(operation)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_captured_lambda_and_callable(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let offset: int32 = 1
    let adjust: Callable[int32, int32] = lambda value: int32 -> int32 => value + offset
    return adjust(41)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_float32_arithmetic(tmp_path: Path) -> None:
    source = dedent(
        """
        fn main() -> int32:
            let summed: float32 = float32(1.5) + float32(2.5)
            let diffed: float32 = float32(5.0) - float32(2.0)
            let scaled: float32 = float32(3.0) * float32(4.0)
            let score: int32 = int32(summed + diffed + scaled)
            return score
        """
    )
    run_result = run_program(tmp_path, source, capture_native_output=True)
    assert run_result.returncode == 19, f"{run_result.stdout}{run_result.stderr}"


def test_native_compiler_executes_float64_arithmetic(tmp_path: Path) -> None:
    source = dedent(
        """
        fn main() -> int32:
            let summed: float64 = float64(1.25) + float64(2.5)
            let diffed: float64 = float64(7.0) - float64(2.5)
            let scaled: float64 = float64(2.0) * float64(3.0)
            let score: int32 = int32(summed + diffed + scaled)
            return score
        """
    )
    run_result = run_program(tmp_path, source, capture_native_output=True)
    assert run_result.returncode == 14, f"{run_result.stdout}{run_result.stderr}"


def test_native_compiler_reuses_returned_captured_closure(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make(offset: int32) -> Callable[int32, int32]:
    let operation: Callable[int32, int32] = lambda value: int32 -> int32 => value + offset
    return operation

fn main() -> int32:
    let operation: Callable[int32, int32] = make(1)
    let first: int32 = operation(41)
    let second: int32 = operation(40)
    return first + second - 83
""",
    )

    assert result.returncode == 0, result.stderr


def test_native_compiler_executes_lambda_capturing_callable_parameter(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn apply(operation: Callable[int32, int32]) -> int32:
    let wrapper: Callable[int32, int32] = lambda item: int32 -> int32 => operation(item)
    return wrapper(41)

fn increment(value: int32) -> int32:
    return value + 1

fn main() -> int32:
    return apply(increment)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_direct_returned_capturing_lambda(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make(offset: int32) -> Callable[int32, int32]:
    return lambda value: int32 -> int32 => value + offset

fn main() -> int32:
    let operation: Callable[int32, int32] = make(1)
    return operation(41)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_nested_capturing_lambda(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make(offset: int32) -> Callable[int32, Callable[int32, int32]]:
    return lambda value: int32 => (lambda item: int32 -> int32 => item + value + offset)

fn main() -> int32:
    let outer: Callable[int32, Callable[int32, int32]] = make(1)
    let inner: Callable[int32, int32] = outer(40)
    return inner(1)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_bool_list_access(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let flags: list[bool] = [true]
    if flags.get(0):
        return 42
    else:
        return 0
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_float32_list_growth(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: list[float32] = [1.0]
    values.append(41.0)
    if values.get(1) == 41.0:
        return 42
    else:
        return 0
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_uses_bool_list_value_in_assignment_and_return(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn first(values: list[bool]) -> bool:
    return values.get(0)

fn main() -> int32:
    let flag: bool = first([true])
    if flag == true:
        return 42
    else:
        return 0
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_returns_managed_value_from_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Factory:
    fn values() -> list[int32]:
        let result: list[int32] = [42]
        return result

fn main() -> int32:
    let factory: Factory = Factory()
    let values: list[int32] = factory.values()
    return values.get(0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_retains_self_return_from_non_constructor_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Value:
    value: int32 = 42

    fn same() -> Value:
        return self

fn main() -> int32:
    let value: Value = Value()
    let same: Value = value.same()
    return same.value
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_owns_managed_static_method_parameter(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Reader:
    static fn first(values: list[int32]) -> int32:
        return values.get(0)

fn main() -> int32:
    return Reader.first([42])
""",
    )

    assert result.returncode == 42, result.stderr

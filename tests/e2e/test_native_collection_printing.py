from textwrap import dedent

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


@E2E_SKIP
def test_native_collection_printing_for_primitive_values(tmp_path) -> None:
    result = run_program(
        tmp_path,
        dedent(
            """
            fn main() -> None:
                let values: list[int32] = [1, 2, 3]
                let unique: set[int32] = {1, 2, 3}
                let indexed: map[int32, int32] = {1: 10, 2: 20}
                print(values)
                print(unique)
                print(indexed)
            """
        ),
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "[1, 2, 3]\n{1, 2, 3}\n{1: 10, 2: 20}\n"


@E2E_SKIP
def test_printing_collection_literal_releases_temporary_handle(tmp_path) -> None:
    result = run_program(
        tmp_path,
        dedent(
            """
            fn main() -> None:
                print([1, 2, 3])
                print(![4, 5])
            """
        ),
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "[1, 2, 3]\n[4, 5]\n"


@E2E_SKIP
def test_native_collection_printing_for_float_and_bool_sets(tmp_path) -> None:
    result = run_program(
        tmp_path,
        dedent(
            """
            fn main() -> None:
                let values: set[float64] = {1.5, 2.5}
                let flags: set[bool] = {true, false}
                print(values)
                print(flags)
            """
        ),
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "{1.5, 2.5}\n{true, false}\n"


@E2E_SKIP
def test_native_collection_printing_for_numeric_maps(tmp_path) -> None:
    result = run_program(
        tmp_path,
        dedent(
            """
            fn main() -> None:
                let wide: map[int64, int64] = {1: 10, 2: 20}
                let decimals: map[float64, float64] = {1.5: 2.5}
                let flags: map[bool, bool] = {true: false}
                print(wide)
                print(decimals)
                print(flags)
            """
        ),
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "{1: 10, 2: 20}\n{1.5: 2.5}\n{true: false}\n"


@E2E_SKIP
def test_native_collection_printing_for_string_maps(tmp_path) -> None:
    result = run_program(
        tmp_path,
        dedent(
            """
            fn main() -> None:
                let scores: map[string, int32] = {'ana': 10, 'bia': 20}
                print(scores)
            """
        ),
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "{ana: 10, bia: 20}\n"


@E2E_SKIP
def test_native_collection_printing_for_float32_values(tmp_path) -> None:
    result = run_program(
        tmp_path,
        dedent(
            """
            fn main() -> None:
                let values: list[float32] = [1.5, 2.5]
                let fixed: array[float32, 2] = ![3.5, 4.5]
                let pair: tuple[float32, float32] = (5.5, 6.5)
                print(values)
                print(fixed)
                print(pair)
            """
        ),
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "[1.5, 2.5]\n[3.5, 4.5]\n(5.5, 6.5)\n"


@E2E_SKIP
def test_native_collection_printing_for_byte_and_char_values(tmp_path) -> None:
    result = run_program(
        tmp_path,
        dedent(
            r"""
            fn main() -> None:
                let bytes: list[byte] = [b'a', b'b']
                let chars: array[char, 2] = ![c'x', c'y']
                let pair: tuple[char, char] = (c'm', c'n')
                print(bytes)
                print(chars)
                print(pair)
            """
        ),
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "[97, 98]\n['x', 'y']\n('m', 'n')\n"


@E2E_SKIP
def test_native_collection_printing_for_string_values(tmp_path) -> None:
    result = run_program(
        tmp_path,
        dedent(
            """
            fn main() -> None:
                let values: list[string] = ['ana', 'bia']
                let fixed: array[string, 2] = !['caio', 'duda']
                let pair: tuple[string, string] = ('eva', 'fabi')
                print(values)
                print(fixed)
                print(pair)
            """
        ),
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "[ana, bia]\n[caio, duda]\n(eva, fabi)\n"


@E2E_SKIP
def test_native_collection_printing_for_string_sets(tmp_path) -> None:
    result = run_program(
        tmp_path,
        dedent(
            """
            fn main() -> None:
                let tags: set[string] = {'sigil', 'compiler'}
                print(tags)
            """
        ),
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "{sigil, compiler}\n"


@E2E_SKIP
def test_native_collection_printing_for_integer_string_maps(tmp_path) -> None:
    result = run_program(
        tmp_path,
        dedent(
            """
            fn main() -> None:
                let names: map[int32, string] = {1: 'ana', 2: 'bia'}
                print(names)
            """
        ),
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "{1: ana, 2: bia}\n"


@E2E_SKIP
def test_native_collection_printing_for_int64_sets(tmp_path) -> None:
    result = run_program(
        tmp_path,
        dedent(
            """
            fn main() -> None:
                let values: set[int64] = {10000000000, 20000000000}
                print(values)
            """
        ),
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "{10000000000, 20000000000}\n"


@E2E_SKIP
@pytest.mark.parametrize(
    ("declaration", "expected"),
    [
        ("let small: int8 = -3\n    let value: list[int8] = [small]", "[-3]"),
        ("let value: list[list[int32]] = [[1], [2, 3]]", "[[1], [2, 3]]"),
        ("let value: list[byte] = [byte(200)]", "[200]"),
        ("let value: list[char] = [char('a'), char('\\n')]", r"['a', '\n']"),
        ("let value: set[byte] = {byte(200)}", "{200}"),
        ("let value: map[string, string] = {'key': 'text'}", "{key: text}"),
        ("let value: map[int64, bool] = {1: true}", "{1: true}"),
        ("let value: map[string, list[tuple[int32, string]]] = {'a': [(1, 'b')]}", "{a: [(1, b)]}"),
        ("let value: array[list[string], 1] = ![['a', 'b']]", "[[a, b]]"),
        ("let value: tuple[bool, float64, string] = (true, 1.5, 'a')", "(true, 1.5, a)"),
        ("let value: tuple[int32] = (-2,)", "(-2,)"),
        ("let value: tuple[] = ()", "()"),
        ("let value: tuple[int32, ...] = (1, 2)", "(1, 2)"),
        ("let value: tuple[string, ...] = ('a',)", "(a,)"),
        ("let value: list[tuple[int32, int32]] = [(1, 2)]", "[(1, 2)]"),
        ("let value: tuple[list[int32], tuple[int32]] = ([1], (2,))", "([1], (2,))"),
    ],
)
def test_print_collection(tmp_path, declaration, expected):
    run_with_asan(tmp_path, f"fn main() -> None:\n    {declaration}\n    print(value)\n", f"{expected}\n")


@E2E_SKIP
def test_print_releases_temporary_collections(tmp_path):
    source = """fn rows(text: string) -> list[list[string]]:
    return [[`{text}!`]]

fn pair(text: string) -> tuple[string, string]:
    return (`{text}!`, text)

fn show[T](items: list[T]) -> int64:
    print(items)
    return items.len()

fn main() -> None:
    print(rows('a'))
    print(pair('a'))
    show(['b'])
    show([1, 2])
"""
    run_with_asan(tmp_path, source, "[[a!]]\n(a!, a)\n[b]\n[1, 2]\n")

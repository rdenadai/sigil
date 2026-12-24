"""Programs with values that the compiler computes, as in docs/examples/04-expert/32-comptime.sl."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = E2E_SKIP

# Each expression with the functions that it calls. A program prints it from both evaluations.
FUNCTIONS = """
import std.math as math

class Total:
    value: float64 = 0.0

    fn add(self, amount: float64) -> None:
        self.value += amount

fn thirds(count: int32) -> float64:
    let total = Total()
    for index in 0..count:
        total.add(float64(index) / 3.0)
    return total.value

fn text(count: int32) -> string:
    let found: list[string] = []
    for index in 0..count:
        found.append(`{index * index}`)
    return 'é'.join(found)

fn waves() -> array[float64, 3]:
    return ![math.sin(0.5), math.exp(0.1), math.pow(2.0, 0.5)]

fn small() -> array[float32, 2]:
    return ![0.1, 1.0e-40]

fn names() -> array[string, 3]:
    return !['', 'a\\\\b', text(3)]

fn grid() -> array[array[int32, 2], 2]:
    return ![![1, -2], ![-2147483648, 4]]

fn letters() -> array[char, 2]:
    return ![c'x', c'\\u{1F600}']

fn flags() -> array[bool, 3]:
    return ![true, false, true]

fn ratio(top: float64, bottom: float64) -> float64:
    return top / bottom

fn lowest() -> int64:
    return -9223372036854775807 - 1

fn mask(value: byte) -> byte:
    return byte(int32(value) & 15)

fn first[T](values: list[T]) -> T:
    return values.get(0)

fn count_words(line: string) -> int32:
    let found = {'': 0}
    for word in line.split(' '):
        found.set(word, 1)
    return int32(len(found))
"""
EXPRESSIONS = (
    "thirds(1000)",
    "text(12)",
    "waves()",
    "small()",
    "names()",
    "grid()",
    "letters()",
    "flags()",
    "ratio(1.0, 3.0)",
    "ratio(1.0, 0.0)",
    "ratio(-0.0, 1.0)",
    "ratio(0.0, 0.0)",
    "lowest()",
    "mask(b'z')",
    "first([7, 8])",
    "first(['a', 'b'])",
    "math.floor(2.5)",
    "(3 > 2)",
    "c'é'",
    "-5",
)


def test_a_value_is_the_same_as_at_run_time(tmp_path: Path) -> None:
    lines = "".join(f"    print({item})\n    print(comptime {item})\n" for item in EXPRESSIONS)
    result = run_program(tmp_path, f"{FUNCTIONS}\nfn main() -> None:\n{lines}", capture_native_output=True)
    assert result.returncode == 0, result.stderr
    printed = result.stdout.splitlines()
    assert len(printed) == 2 * len(EXPRESSIONS)
    assert printed[::2] == printed[1::2]
    program = (tmp_path / "build/program.ll").read_text()
    assert len(re.findall(r"= call double @[^(]*thirds", program)) == 1  # Only the call without `comptime`.


def test_values_in_every_place_free_their_memory(tmp_path: Path) -> None:
    source = """
    fn repeat(text: string, count: int32) -> string:
        let result = ''
        for _ in 0..count:
            result := `{result}{text}`
        return result

    fn table(start: int64) -> array[int64, 4]:
        return ![start, start * 2, start * 3, start * 4]

    fn names() -> array[string, 2]:
        return ![repeat('ab', 2), repeat('c', 3)]

    const SIZE = comptime len(repeat('ab', 2))
    const TABLE: array[int64, SIZE] = comptime table(SIZE)
    let text = comptime repeat('-', 5)

    record Row:
        name: string
        values: array[int64, comptime SIZE] = comptime table(9)

    class Holder:
        name: string = comptime repeat('h', 3)
        rows: list[Row] = [Row { name: 'first' }]

        fn label(self, end: string = comptime repeat('!', 2)) -> string:
            return `{self.name}{end}`

    fn maybe(found: bool) -> Option[string]:
        if found:
            return comptime repeat('yes', 1)
        return None

    fn either(number: bool) -> Union[int32, string]:
        return number ? comptime int32(SIZE) : comptime repeat('no', 1)

    fn checked(value: int64) -> Result[string, string]:
        if value == comptime (SIZE * 2):
            return Ok(comptime repeat('ok', 1))
        return Err(comptime repeat('bad', 1))

    fn asked() -> Result[string, string]:
        let answer = try checked(8)
        return Ok(`{answer}{comptime repeat('.', 3)}`)

    effect Ask:
        fn ask(question: string) -> string:
            ...

    fn question() -> string & {Ask}:
        return perform Ask.ask(comptime repeat('q', 2))

    fn show(value: string) -> None:
        print(value)

    async fn later() -> string:
        return comptime repeat('z', 2)

    async fn main() -> None:
        print(SIZE)
        print(TABLE)
        print(text)
        const more = 2
        print(comptime repeat('x', more + 1))
        let holder = Holder()
        print(holder.label())
        print(holder.rows.get(0).values)
        print(maybe(true))
        print(either(true))
        print(either(false))
        print(asked())
        let found = handle question():
            effect Ask.ask(q) => resume `{q}{comptime repeat('a', 2)}`
        print(found)
        print(await later())
        let make = lambda => comptime names()
        for name in make():
            show(name)
        for value in comptime table(1):
            print(value + comptime int64(1))
        match comptime repeat('m', 2):
            'mm' => print('matched')
            _ => print('missed')
        let items = [comptime repeat('l', 1), 'k']
        items.append(comptime repeat('n', 2))
        print(items)
        comptime repeat('dropped', 2)
        let copy = comptime names()
        copy.set(0, 'changed')
        print(copy)
        print(comptime names())
        print(comptime repeat('a', 1) == comptime repeat('a', 1))
    """
    expected = """4
[4, 8, 12, 16]
-----
xxx
hhh!!
[9, 18, 27, 36]
yes
4
no
Ok(ok...)
qqaa
zz
abab
ccc
2
3
4
5
matched
[l, k, nn]
[changed, ccc]
[abab, ccc]
true
"""
    run_with_asan(tmp_path, source, expected)


def test_a_value_through_modules(tmp_path: Path) -> None:
    (tmp_path / "tables.sl").write_text(
        """
export const WIDTH = comptime power(2, 3)

export record Cell:
    text: string

export fn row(cell: Cell) -> string:
    let result = ''
    for _ in 0..WIDTH:
        result := `{result}{cell.text}`
    return result

export fn power(base: int32, exponent: int32) -> int32:
    return exponent == 0 ? 1 : base * power(base, exponent - 1)

export fn unused() -> None:
    print('never needed')
"""
    )
    source = """
    import tables
    from tables import Cell, power as raised, WIDTH

    const LINE = comptime tables.row(Cell { text: 'ab' })
    const CELL = Cell { text: '.' }

    fn main() -> None:
        let values: array[int32, WIDTH] = ![1, 2, 3, 4, 5, 6, 7, 8]
        print(LINE)
        print(comptime tables.row(CELL))
        print(comptime raised(tables.WIDTH, 2) + int32(len(values)))
    """
    run_with_asan(tmp_path, source, "abababababababab\n........\n72\n")


@pytest.mark.parametrize("optimize", [False, True])
def test_a_large_table_is_data_of_the_program(tmp_path: Path, optimize: bool) -> None:
    source = """
    fn squares() -> array[int64, 0]:
        return ![]

    fn table() -> string:
        let result = ''
        for index in 0..20000:
            result := `{result}{index % 10}`
        return result

    fn main() -> None:
        print(len(comptime table()))
        print(comptime squares())
    """
    result = run_program(tmp_path, source, capture_native_output=True, optimize=optimize)
    assert (result.returncode, result.stdout) == (0, "20000\n[]\n"), result.stderr

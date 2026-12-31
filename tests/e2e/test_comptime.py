"""Programs with values that the compiler computes, as in docs/examples/04-expert/33-comptime.sl."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from src.comptime.runner import Runner
from tests.comptime.programs import errors
from tests.comptime.valid_programs import VALID_PROGRAMS
from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = E2E_SKIP

# Each expression with the functions that it calls. A program prints it from both evaluations.
FUNCTIONS = """
import std.numbers.math as math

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
    # Only the ordinary call remains. The native compiler encodes the qualified name as hex.
    native = "sigil_" + b"$entry:thirds".hex()
    symbols = re.findall(r"= call double @([^\s(]+)\(", program)
    assert sum(name.strip('"') in ("sigil_module_6_$entry___thirds", native) for name in symbols) == 1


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


def test_calls_evaluated_by_an_optimized_build(tmp_path: Path) -> None:
    source = """
    effect Ask:
        fn ask(question: string) -> string:
            ...

    fn repeat(text: string, count: int32) -> string:
        let result = ''
        for _ in 0..count:
            result := `{result}{text}`
        return result

    fn negative(value: int32) -> int32:
        return -value

    fn ratio(top: float64, bottom: float64) -> float64:
        return top / bottom

    fn zero() -> int32:
        return negative(0)

    fn fails(value: int32) -> int32:
        assert value > 0
        return value

    fn generic[T](value: T) -> Option[T]:
        if negative(2) == negative(3):
            return None
        return value

    class Holder:
        name: string = repeat('h', 2)

        fn label(self, end: string = repeat('!', 2)) -> string:
            return `{self.name}{end}`

    class Child(Holder):
        size: int64 = negative(3)

    fn question() -> string & {Ask}:
        return perform Ask.ask(repeat('q', 2))

    fn sizes() -> Iterator[int32]:
        yield negative(1)
        yield negative(2)

    fn shown() -> Result[int32, PipelineError]:
        for size in sizes():
            print(size)
        return Ok(negative(8))

    async fn later() -> string:
        return repeat('z', 2)

    fn checked() -> Result[string, int32]:
        if negative(1) > 0:
            return Err(negative(1))
        return Ok(repeat('ok', 1))

    async fn main() -> None:
        let child = Child()
        print(`{child.label()} {child.size}`)
        let option: Option[string] = repeat('o', 2)
        print(option)
        let either: Union[int32, string] = negative(4)
        print(either)
        let wide: int64 = negative(5)
        print(wide)
        print(generic(repeat('g', 2)))
        print(generic(negative(6)))
        let found = handle question():
            effect Ask.ask(q) => resume `{q}{repeat('a', 2)}`
        print(found)
        print(shown())
        print(await later())
        print(checked())
        let items = [repeat('l', 1), repeat('m', 2)]
        items.append(repeat('n', 3))
        print(items)
        let entry = {repeat('k', 1): negative(7)}
        print(entry)
        print([ratio(-1.0, 0.0), ratio(1.0, 3.0)])
        repeat('dropped', 2)
        match repeat('m', 2):
            'mm' => print('matched')
            _ => print('missed')
        if len(items) == 0:
            print(fails(zero()))
    """
    expected = """hh!! -3
oo
-4
-5
gg
-6
qqaa
-1
-2
Ok(-8)
zz
Ok(ok)
[l, mm, nnn]
{k: -7}
[-inf, 0.3333333333333333]
matched
"""
    run_with_asan(tmp_path, source, expected, optimize=True)


@pytest.mark.parametrize("last", ["print(1 // zero())", "print(positive(zero()))"])
def test_a_call_that_fails_does_so_when_it_runs(tmp_path: Path, last: str) -> None:
    source = f"""
fn zero() -> int32:
    return 0

fn positive(value: int32) -> int32:
    assert value > 0
    return value

fn main() -> None:
    print('before')
    {last}
"""
    normal = run_program(tmp_path, source, capture_native_output=True)
    assert (tmp_path / "build/program.o").is_file(), normal.stderr
    result = run_program(tmp_path, source, capture_native_output=True, optimize=True)
    assert result.returncode == normal.returncode != 0
    assert (result.stdout, result.stderr) == (normal.stdout, normal.stderr)


@pytest.mark.parametrize("source", VALID_PROGRAMS.values(), ids=VALID_PROGRAMS)
def test_a_build_accepts_what_a_check_has_to_accept(tmp_path: Path, runner: Runner, source: str) -> None:
    assert errors(tmp_path, runner, source) == []

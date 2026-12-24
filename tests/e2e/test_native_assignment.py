from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_compiler_accepts_named_managed_temporary_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn pair(left: int32, right: int32) -> int32:
    return left + right

fn main() -> int32:
    return pair(right=2, left=40)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_preserves_named_managed_identifier_argument(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn first(values: list[int32]) -> int32:
    return values.get(0)

fn main() -> int32:
    let values: list[int32] = [42]
    return first(values=values)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_returns_walrus_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let value: int32 = 1
    let result: int32 = (value := 41)
    return result
""",
    )

    assert result.returncode == 41, result.stderr


def test_native_compiler_compounds_option_payload(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let value: Option[int32] = 2
    value += 40
    return 42
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_traps_compound_option_none(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let value: Option[int32] = None
    value += 1
    return 0
""",
    )

    assert result.returncode != 0


def test_native_compiler_checks_unsigned_byte_compound_overflow(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let value: byte = byte(255)
    value += byte(1)
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert result.stderr == "Runtime error: integer overflow\n  --> program.sl:3:11\n"


def test_native_compiler_shifts_unsigned_byte_compound_right(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let value: byte = byte(128)
    value >>= byte(1)
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "64\n"


def test_native_compiler_compounds_option_field_payload(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: Option[int32]

    fn new():
        self.value = 2

    fn increment() -> int32:
        self.value += 40
        return 42

fn main() -> int32:
    let counter: Counter = Counter()
    return counter.increment()
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_retains_managed_field_read_in_local(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    values: list[int32]

    fn new(values: list[int32]):
        self.values = values

    fn read() -> int32:
        let copy: list[int32] = self.values
        return copy.get(0)

fn main() -> int32:
    let box: Box = Box([42])
    return box.read()
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_preserves_managed_walrus_alias(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let first: list[int32] = [7]
    let second: list[int32] = (first := [42])
    first := [1]
    return second.get(0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_returns_option_compound_expression(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let value: Option[int32] = 1
    let result: Option[int32] = (value += 1)
    return 42
""",
    )

    assert result.returncode == 42, result.stderr


def test_union_reassignment_releases_the_replaced_value(tmp_path) -> None:
    run_asan(
        tmp_path,
        """fn main() -> None:
    let value: Union[string, list[int32], int32] = `first {1}`
    for i in 0..3:
        value := [i]
        value := `text {i}`
    let copy: Union[string, list[int32], int32] = value
    value := copy
    value := value
    value := 3
    print('done')
""",
        "done\n",
    )


def test_native_none_bindings_run_initializers_once(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """let G: None = print(9)
let (GA, GB) = (3, print(8))

fn take(value: None) -> int32:
    return 5

fn main() -> None:
    let x: None = print(1)
    let (a, b) = (2, x)
    let f = lambda -> int32 => take(b) + take(G)
    print(a + GA + take(GB) + f())
""",
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["9", "8", "1", "20"]


def test_fields_store_classes_as_optional_and_listed_protocols(tmp_path: Path) -> None:
    run_asan(
        tmp_path,
        """protocol Shape:
    fn sides(self) -> int32:
        ...

class Square:
    pub fn sides(self) -> int32:
        return 4

class Holder:
    pub one: Option[Shape] = None
    pub many: list[Shape] = []
    pub fn fill(self) -> None:
        self.one := Square()
        self.many := [Square(), Square()]

fn run() -> None:
    let holder = Holder()
    holder.fill()
    holder.one := Square()
    for shape in holder.many:
        print(shape.sides())

fn main() -> None:
    run()
    run()
""",
        "4\n" * 4,
    )


def test_none_joins_values_in_literals_for_every_declared_option(tmp_path: Path) -> None:
    run_asan(
        tmp_path,
        """class Holder:
    pub one: Option[string] = None
    pub many: list[Option[string]] = [None, 'a']
    pub maybe: Option[list[Option[string]]] = None
    pub fn fill(self) -> None:
        self.many := [None, `b{1}`, None]
        self.maybe := ['c', None]

fn count(values: list[Option[string]] = [None, 'd']) -> int32:
    return int32(len(values))

fn listed() -> Result[list[Option[string]], string]:
    return Ok([`e{1}`, None])

fn run() -> None:
    let holder = Holder()
    print(holder.one ?? 'none')
    print(count(holder.many))
    holder.fill()
    print(count(holder.many))
    print(count(holder.maybe ?? []))
    print(count([None, `f{2}`, 'g', None]) + count())
    match listed():
        Ok(values) => print(count(values))
        _ => print('error')

fn main() -> None:
    run()
    run()
""",
        "none\n2\n3\n2\n6\n2\n" * 2,
    )


def test_compound_assignment_of_complex_values(tmp_path: Path) -> None:
    # docs/examples/01-basics/04-operators.sl
    run_with_asan(
        tmp_path,
        """class Cell:
    pub value: complex = 1i
    pub maybe: Option[complex]

fn make() -> complex:
    return 2 + 1i

let shared = 1i

fn main() -> None:
    let c = 1i
    c += 1
    c *= make()
    print(c)
    let half: float64 = 0.5
    c -= half
    c /= 2i
    print(c)
    let two: int32 = 2
    c *= two
    print(c)
    let cell = Cell()
    cell.value += 1i
    cell.value *= make()
    print(cell.value)
    cell.maybe := 1i
    cell.maybe += 3
    cell.maybe += make()
    print(cell.maybe ?? 0i)
    shared += make()
    print(shared)
    let result = (c += 1)
    print(result)
""",
        "1+3i\n1.5-0.25i\n3-0.5i\n-2+4i\n5+2i\n2+2i\n4-0.5i\n",
    )


def test_compound_assignment_mixes_a_byte_with_other_integers(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let low = byte(1)
    let three: int32 = 3
    low += three
    low *= three
    low |= three
    print(low)
    low := byte(3)
    low **= three
    low -= int64(1)
    print(low)
    let small = int8(5)
    small += byte(3)
    small -= byte(10)
    print(small)
    let large = int64(5)
    large *= byte(200)
    print(large)
    let bits = 7
    bits &= byte(3)
    bits ^= byte(255)
    print(bits)
""",
        capture_native_output=True,
    )
    assert result.stdout == "15\n26\n-2\n1000\n252\n", result.stderr


@pytest.mark.parametrize(
    "body",
    [
        "let value = int8(5)\n    value += byte(200)",
        "let value = byte(5)\n    let other = 6\n    value -= other",
        "let value = byte(200)\n    value += int64(100)",
    ],
)
def test_compound_assignment_traps_when_the_target_cannot_hold_the_result(tmp_path: Path, body: str) -> None:
    result = run_program(tmp_path, f"fn main() -> None:\n    {body}\n    print('no')\n", capture_native_output=True)
    assert result.returncode < 0
    assert result.stdout == ""


def test_an_assigned_value_can_replace_the_target_that_it_is_added_to(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Cell:
    pub value: complex = 1i
    pub maybe: Option[complex]
    pub count: int32 = 1
    pub static shared: complex = 1i

protocol Valued:
    value: complex

let whole = 1i
let optional: Option[complex] = 1i
let held = Cell()
let top = Cell()
let behind: Valued = Cell()

fn replace() -> complex:
    whole := 6 + 6i
    optional := 6 + 6i
    held.value := 6 + 6i
    held.maybe := 7i
    Cell.shared := 6i
    behind.value := 9i
    return 1 + 0i

fn swap() -> int32:
    top := Cell()
    return 5

fn swap_complex() -> complex:
    top := Cell()
    return 5i

fn fail() -> Result[complex, string]:
    return Err(`failed {1}`)

fn attempt(first: bool) -> Result[int32, string]:
    if first:
        whole += try fail()
    held.value += try fail()
    return Ok(1)

fn attempt_optional() -> Result[int32, string]:
    held.maybe += try fail()
    return Ok(1)

fn show(result: Result[int32, string]) -> None:
    match result:
        Ok(value) => print(value)
        Err(error) => print(error)

fn main() -> None:
    whole += replace()
    print(whole)
    optional := 1i
    optional += replace()
    print(optional ?? 0i)
    held.value := 1i
    held.value += replace()
    print(held.value)
    held.maybe := 1i
    held.maybe += replace()
    print(held.maybe ?? 0i)
    Cell.shared := 1i
    Cell.shared += replace()
    print(Cell.shared)
    behind.value := 1i
    behind.value += replace()
    print(behind.value)
    show(attempt(true))
    show(attempt(false))
    show(attempt_optional())
    let before = top
    top.count := swap()
    print(`{before.count} {top.count}`)
    let kept = top
    top.value += swap_complex()
    print(kept.value)
    print(top.value)
    let one = Cell()
    let other = one
    one.count := (one := Cell()).count + 6
    print(`{other.count} {one.count}`)
    one.value += (one := Cell()).value
    print(one.value)
    let c = 1i
    c += (c := 5i)
    print(c)
""",
        "1+1i\n1+1i\n1+1i\n1+1i\n1+1i\n1+1i\nfailed 1\nfailed 1\nfailed 1\n5 1\n0+6i\n0+1i\n7 1\n0+1i\n0+6i\n",
    )


def test_branch_assigns_a_pipe_in_a_ternary_to_a_module_variable(tmp_path: Path) -> None:
    # Coverage: docs/examples/02-intermediate/10-pipe-operator.sl
    run_with_asan(
        tmp_path,
        """let name: string = 'a'
fn join(a: string, b: string) -> string:
    return `{a}{b}`
fn main() -> None:
    for i in 0..2:
        if i == i:
            name := i == 1 ? (name |> join('c')) : join(name, 'b')
    print(name)
""",
        "abc\n",
    )

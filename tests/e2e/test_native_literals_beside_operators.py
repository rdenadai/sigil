"""A literal beside `==` or `in` takes the type of the other side, and `in` takes a range, under ASan.

Coverage programs: docs/examples/01-basics/04-operators.sl, docs/examples/02-intermediate/09-ranges.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import run_program, run_with_asan


def test_a_range_has_the_numbers_that_a_loop_visits(tmp_path: Path) -> None:
    source = """
    fn main() -> None:
        for ends in [(0, 5), (5, 0), (2, 2), (-3, 1)]:
            let (first, last) = ends
            let visited: list[int32] = []
            for i in first..last:
                visited.append(i)
            let closed: list[int32] = []
            for i in first..=last:
                closed.append(i)
            for i in -5..7:
                let wide = int64(i)
                let small = int8(i)
                assert (i in visited) == (i in first..last)
                assert (i in closed) == (wide in first..=last)
                assert (i in visited) == (small in first..last)
                assert (i not in visited) == (wide not in int64(first)..last)
        let most: int64 = 9223372036854775807
        print(`{most in 0..5} {most in 0..=most} {-most in most..-most} {b'a' in 90..100}`)
    """
    run_with_asan(tmp_path, source, "false true false true\n")


def test_a_range_in_place_is_not_built(tmp_path: Path) -> None:
    program = "fn main() -> None:\n    let n = 4\n    print(n in 0..10)\n"
    assert run_program(tmp_path, program).stdout == "true\n"
    assert "sigil_range_new" not in (tmp_path / "build" / "program.ll").read_text()


def test_a_literal_is_compared_as_the_other_side(tmp_path: Path) -> None:
    source = """
    from std.formats.json import Json
    record Box[T]:
        v: T
    enum Opt[T]:
        Some { v: T }
        Nothing
    fn main() -> None:
        let n = 1
        let text = `a{n}`
        let role: Json = text
        print(`{role in ['a1', 'b']} {role in ['x', 1, None]} {role in ('a1', 2)} {role not in []}`)
        let order: map[string, Json] = {'id': 7, 'note': [None, text]}
        print(order == {'id': 7, 'note': [None, 'a1']})
        print({'id': 7} == order)
        let held: list[Option[string]] = [text]
        print(`{held == ['a1']} {held == [None]}`)
        let rates: list[float64] = [1.0, 0.1]
        print(`{rates == [1, 0.1]} {0.1 in rates} {rates == any([1, 0.1], [2])}`)
        let box: Box[float64] = Box { v: 0.1 }
        print(box == Box { v: 0.1 })
        let some: Option[Opt[float64]] = Opt.Some { v: 0.1 }
        print(some == Opt.Some { v: 0.1 })
        let id: int64 = 5
        print(`{id in any([5], [6])} {id in any(0..3, 3..9)}`)
        let lists: list[list[string]] = [[text]]
        print(`{lists == [['a1']]} {[text] in lists} {[text] in (['b'], ['a1'])}`)
    """
    expected = (
        "true false true true\ntrue\nfalse\ntrue false\ntrue true any(true, false)\ntrue\ntrue\n"
        "any(true, false) any(false, true)\ntrue true true\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_a_range_can_perform(tmp_path: Path) -> None:
    source = """
    effect Ask:
        fn first() -> int32:
            ...
    fn plain(x: int32) -> bool & {Ask}:
        let values = perform Ask.first()..9
        return x in values
    fn inside(x: int64) -> bool & {Ask}:
        return x in perform Ask.first()..=perform Ask.first() + 2 and x not in 0..perform Ask.first()
    async fn five() -> int32:
        return 5
    async fn main() -> None:
        print(handle plain(4):
            effect Ask.first() => resume 1)
        print(handle inside(4):
            effect Ask.first() => resume 2)
        print(`{5 in 0..await five()} {5 in 0..=await five()}`)
    """
    run_with_asan(tmp_path, source, "true\ntrue\nfalse true\n")


def test_optional_needle_supplies_the_element_type_of_a_list_with_none(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn contains(held: Option[int64]) -> bool:
    return held in [1, None]

fn main():
    print(contains(1))
    print(contains(2))
    print(contains(None))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["true", "false", "true"]


def test_a_junction_places_each_fresh_container_independently(tmp_path: Path) -> None:
    source = """fn main() -> None:
    let id: int64 = 1
    print(id in any({1}, {2}))
    print(id in any(![1], ![2]))
    print(id in any({1: 'a'}, {2: 'b'}))
    print(id not in any(0..1, 1..2))
    let small: int8 = 1
    print(small in all([1], [300]))
    let held: Option[int64] = 1
    print(held in any([1], [None]))
    print(held in (1, None))
"""
    expected = "any(true, false)\n" * 4 + "all(true, false)\nany(true, false)\ntrue\n"
    run_with_asan(tmp_path, source, expected)


def test_a_literal_under_complement_takes_the_type_of_the_other_side(tmp_path: Path) -> None:
    source = """
    fn main() -> None:
        let a: int64 = 5
        print(`{a & ~1} {~1 & a} {a | ~1} {a ^ ~1} {a + ~1} {a == ~(-6)} {a < ~1}`)
        let narrow: int8 = 7
        let wider: int32 = 9
        let wide: int8 = narrow & ~1
        print(`{wide} {narrow & ~ ~3} {wider & -(~1)} {a & (~1)} {[a] == [~(-6)]} {a in [~(-6)]}`)
        let changed = a
        changed &= ~4
        print(changed)
    """
    run_with_asan(tmp_path, source, "4 4 -1 -5 3 true false\n6 3 0 4 true true\n1\n")


@pytest.mark.parametrize("expression", ["narrow & ~200", "narrow & ~(-200)", "narrow == ~128"])
def test_a_literal_under_complement_keeps_the_range_of_the_other_side(tmp_path: Path, expression: str) -> None:
    source = f"fn main() -> None:\n    let narrow: int8 = 7\n    print({expression})\n"
    result = run_program(tmp_path, source)
    assert result.returncode != 0
    assert "E0380" in result.stderr and "out of range for int8" in result.stderr


def test_computed_literals_take_the_type_of_the_other_side(tmp_path: Path) -> None:
    source = """
    fn main() -> None:
        let a: int64 = -6
        print(`{a == -6 + 0} {-6 + 0 == a} {a != (1 + 2)} {a < 1 + 2} {(1 + 2) < a}`)
        print(`{a + (1 + 2)} {(1 + 2) + a} {a * -(2 + 1)} {a & ~(1 + 0)} {a + 2147483647 * 2}`)
        print(`{a == 2147483647 + 1} {a + 2 ** 3} {a + 7 // 2} {a + 7 % 2}`)
        let narrow: int8 = 7
        print(`{narrow == 130 - 3} {narrow + (1 + 2)} {(100 - 90) * narrow}`)
        let real: float64 = 3.0
        let single: float32 = 3.0
        print(`{real == 1 + 2} {1 + 2 == real} {single == 1 + 2} {0.1 + 0.2 == 0.1 + 0.2 + real - real}`)
        print(`{5000000000 == 1 + 2} {1 + 2 < 5000000000} {(1 + 2) == (5000000000 + 0)}`)
        print(`{-6 + 0 <= a <= 3 + 3} {0 < a < 1 + 2} {a in [-7 + 1]} {(1 + 2) in [a]} {a == (narrow > 0 ? -3 - 3 : 0)}`)
        print(`{[a] == [-6 + 0]} {(a, 1) == (-6 + 0, 1)} {[narrow] == [3 + 4]}`)
    """
    expected = (
        "true true true true false\n"
        "-3 -3 18 -6 4294967288\n"
        "false 2 -3 -5\n"
        "false 10 70\n"
        "true true true false\n"
        "false true false\n"
        "true false true false true\n"
        "true true true\n"
    )
    run_with_asan(tmp_path, source, expected)


@pytest.mark.parametrize(
    "expression",
    [
        "narrow == 100 + 100",
        "100 + 100 == narrow",
        "narrow + (100 + 100)",
        "[narrow] == [100 + 100]",
        "wider == 2147483647 + 1",
    ],
)
def test_computed_literals_keep_the_range_of_the_other_side(tmp_path: Path, expression: str) -> None:
    source = f"fn main() -> None:\n    let narrow: int8 = 7\n    let wider: int32 = 9\n    print({expression})\n"
    result = run_program(tmp_path, source)
    assert result.returncode != 0
    assert "E0380" in result.stderr and "out of range for" in result.stderr


def test_bit_literals_take_the_type_of_the_other_side(tmp_path: Path) -> None:
    source = """
    fn main() -> None:
        let a: int64 = 8
        print(`{a == 1 << 3} {1 << 3 == a} {a & (6 | 1)} {a | 1 << 40} {a ^ ~(1 | 2)} {a < 1 << 40} {(1 << 3) - a}`)
        print(`{a in [1 << 3]} {[a] == [1 << 3]} {0 < a < 1 << 40} {(a, 1) == (1 << 3, 1)} {a + (1 << 40)}`)
        let small: int8 = 8
        print(`{small == 1 << 3} {small + (1 << 2)} {small & (6 | 1)} {max(a, 1 << 40)}`)
        let h: int32 = 1
        let k: byte = b'a'
        print(`{h << 4} {k & (1 << 3)} {k | (2 ^ 3)} {a << (1 << 1)}`)
    """
    expected = (
        "true true 0 1099511627784 -12 true 0\ntrue true true true 1099511627784\ntrue 12 0 1099511627776\n16 0 97 32\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_a_declared_type_is_the_width_of_a_bit_literal(tmp_path: Path) -> None:
    source = """
    record Held:
        v: int8

    const WIDE: int64 = 1 << 40
    type Small = int8 where value > 0

    fn narrow(y: int8 = 1 << 2) -> int8:
        return y

    fn inverted() -> int8:
        return ~(1 << 3)

    fn same[T](a: T, b: T) -> T:
        return b

    fn built() -> int64:
        let a: int64 = 1 << 40
        let b: int64 = -1 >> 1
        let c: int8 = 1 << 7
        let two: int64 = 2
        assert a == 1 << 40 and b == -1 >> 1 and two & (6 | 1) == 2
        return a + int64(c) + b % 1000

    fn main() -> None:
        let top: int8 = 1 << 7
        let top32: int32 = 1 << 31
        let top64: int64 = 1 << 63
        let shifted: int8 = -1 >> 1
        let wide: int64 = -1 >> 1
        let lost: int8 = 100 << 4
        let mix: int8 = (1 << 6) + (1 << 6) - 1
        let cut: int8 = 300 & 255
        let inverse: int8 = ~(1 | 2)
        print(`{top} {top32} {top64} {shifted} {wide} {lost} {mix} {cut} {inverse}`)
        let n: int64 = 0
        let list8: list[int8] = [1 << 3, 1 | 2]
        let pair: tuple[int8, int64] = (1 << 3, 1 << 40)
        let table: map[int8, int64] = {1 << 1: 1 << 40}
        let held = Held { v: 1 << 3 }
        let maybe: Option[int8] = 1 << 3
        let either: Union[int8, string] = 1 << 3
        let flag = n == 0
        let chosen: int64 = flag ? 1 << 40 : 1 << 41
        let other: int64 = flag ? -1 >> 1 : 0
        let matched: int8 = match n:
            0 => 1 << 3
            _ => 2 ^ 7
        let proven: Small = 1 << 3
        let real: float64 = 1 << 40
        print(`{list8} {pair} {table} {held} {maybe} {either} {chosen} {other} {matched} {proven} {real}`)
        let w: int64 = 0
        w := 1 << 40
        w += 1 << 40
        let grown: list[int64] = []
        grown.append(1 << 40)
        print(`{w} {grown} {same(n, 1 << 40)} {narrow()} {inverted()} {WIDE} {real == 1 << 40}`)
        print(`{comptime built()} {built()} {comptime (1 << 3)}`)
        let beside: int64 = flag ? -1 >> 1 : n
        let arm: int64 = match n:
            0 => 1 << 40
            _ => n
        print(`{beside} {arm}`)
    """
    expected = (
        "-128 -2147483648 -9223372036854775808 127 9223372036854775807 64 127 44 -4\n"
        "[8, 3] (8, 1099511627776) {2: 1099511627776} Held { v: 8 } 8 8 1099511627776 9223372036854775807 8 8 "
        "1099511627776\n"
        "2199023255552 [1099511627776] 1099511627776 4 -9 1099511627776 true\n"
        "1099511628455 1099511628455 8\n"
        "9223372036854775807 1099511627776\n"
    )
    run_with_asan(tmp_path, source, expected)


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("let v: int8 = 1 << 8", "Shift count 8 is out of range for int8"),
        ("let v: int8 = 1 << -1", "Shift count -1 is out of range for int8"),
        ("let v: int32 = 1 << 32", "Shift count 32 is out of range for int32"),
        ("let v: int64 = 1 >> 64", "Shift count 64 is out of range for int64"),
        ("print(narrow == 1 << 8)", "Shift count 8 is out of range for int8"),
        ("print(1 << 40 == wider)", "Shift count 40 is out of range for int32"),
        ("let v: list[int8] = [1 << 9]", "Shift count 9 is out of range for int8"),
        ("let v: int8 = narrow > 0 ? 1 << 8 : 0", "Shift count 8 is out of range for int8"),
        ("let v: int8 = (100 + 100) >> 1", "Value 200 out of range for int8"),
        ("let v: int8 = 200 & 255", "Value 200 out of range for int8"),
        ("let v: int8 = -(1 << 7)", "Value 128 out of range for int8"),
        ("let v: int32 = (1 << 31) - 1", "Value -2147483649 out of range for int32"),
        ("let v: int64 = (1 << 63) - 1", "integer overflow"),
    ],
)
def test_a_bit_literal_without_a_value_in_its_type_is_an_error(tmp_path: Path, statement: str, message: str) -> None:
    source = f"fn main() -> None:\n    let narrow: int8 = 7\n    let wider: int32 = 9\n    {statement}\n"
    result = run_program(tmp_path, source)
    assert result.returncode != 0
    assert "E0380" in result.stderr and message in result.stderr


def test_literal_expressions_join_as_the_other_values(tmp_path: Path) -> None:
    source = """
    fn main() -> None:
        let n: int64 = 5
        let yes = n > 0
        print([n, -1 >> 1])
        print([2147483647 + 1, n])
        print([3000000000, 2147483647 + 1])
        print([n, yes ? 2147483647 + 1 : 0])
        print({'a': n, 'b': 2147483647 + 1})
        print({n, 2147483647 + 1}.len())
        print(yes ? 2147483647 + 1 : n)
        print(yes ? n : -1 >> 1)
        let chosen = match yes:
            true => 2147483647 + 1
            false => n
        print(chosen)
        let held: Option[int64] = None
        print(held ?? 2147483647 + 1)
        let small: int8 = 7
        print([small, 130 - 3])
        print([1.5, 2147483647 + 1])
    """
    expected = (
        "[5, 9223372036854775807]\n[2147483648, 5]\n[3000000000, 2147483648]\n[5, 2147483648]\n"
        "{a: 5, b: 2147483648}\n2\n2147483648\n5\n2147483648\n2147483648\n[7, 127]\n[1.5, 2.1474836e+09]\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_literal_expressions_take_the_expected_type(tmp_path: Path) -> None:
    source = """
    fn chosen(yes: bool) -> int64:
        return yes ? 2147483647 + 1 : 0

    fn matched(yes: bool) -> int64:
        return match yes:
            true => 2147483647 * 2
            false => 0

    fn wide(x: int64) -> int64:
        let a: int64 = 2147483647 + 1
        let xs = [x, -1 >> 1]
        let b: int64 = x > 0 ? 2147483647 + 1 : 0
        let o: Option[int64] = 2147483647 * 2
        let top = xs.get(1) - 9223372036854775807
        return a + b + top + (o ?? 0) + (x == 2147483647 + 1 ? 1 : 0)

    fn main() -> None:
        let narrow: Option[int8] = 130 - 3
        let tagged: Union[int8, string] = 130 - 3
        let either: Union[int64, string] = 2147483647 + 1
        print(`{narrow} {tagged} {either}`)
        print(`{chosen(true)} {matched(true)}`)
        print(`{wide(1)} {comptime wide(1)}`)
    """
    expected = "127 127 2147483648\n2147483648 4294967294\n8589934590 8589934590\n"
    run_with_asan(tmp_path, source, expected)


@pytest.mark.parametrize(
    "statement",
    [
        "let value: Option[int8] = 100 + 100",
        "let value: Union[int8, string] = 100 + 100",
        "let value = [wider, 2147483647 + 1]",
    ],
)
def test_literal_expressions_keep_the_range_of_the_expected_type(tmp_path: Path, statement: str) -> None:
    source = f"fn main() -> None:\n    let wider: int32 = 9\n    {statement}\n"
    result = run_program(tmp_path, source)
    assert result.returncode != 0
    assert "E0380" in result.stderr, result.stderr


def test_a_written_collection_takes_the_type_of_the_other_side(tmp_path: Path) -> None:
    source = """
    fn main() -> None:
        let seen: set[int64] = {1}
        print(seen == {1})
        print({1} != seen)
        let rows: list[list[int64]] = [[1]]
        print(`{rows == [[1]]} {[[2]] != rows} {rows == [[1 + 0]]}`)
    """
    run_with_asan(tmp_path, source, "true\nfalse\ntrue true true\n")


def test_a_written_collection_keeps_the_range_of_the_other_side(tmp_path: Path) -> None:
    source = "fn main() -> None:\n    let rows: list[list[int8]] = [[1]]\n    print(rows == [[300]])\n"
    result = run_program(tmp_path, source)
    assert result.returncode != 0
    assert "E0380" in result.stderr, result.stderr


def test_a_literal_takes_the_one_integer_member_of_a_union(tmp_path: Path) -> None:
    source = """
    record Held:
        v: Union[int8, string]

    fn show(x: Union[int8, string]) -> None:
        match x:
            n: int8 => print(n)
            s: string => print(s)

    fn back() -> Union[int8, string]:
        return -128

    fn main() -> None:
        let a: Union[int8, string] = 127
        show(a)
        show(127)
        show(back())
        show(Held { v: 5 }.v)
        show(true ? 6 : 'a')
        let xs: list[Union[int8, string]] = [7, 'a', 8 + 1]
        for x in xs:
            show(x)
        let held: Option[Union[int8, string]] = 9
        show(held ?? 'none')
    """
    run_with_asan(tmp_path, source, "127\n127\n-128\n5\n6\n7\na\n9\n9\n")


@pytest.mark.parametrize(
    "union, member, value",
    [
        ("Union[int8, float64]", "float64", "5"),
        ("Union[int8, float64]", "float64", "1 + 2"),
        ("Union[int8, float64]", "int8", "1 << 3"),
        ("Union[int8, int64]", "int64", "5"),
        ("Union[int8, int32]", "int32", "5"),
        ("Union[float32, string]", "float32", "1.5"),
    ],
)
def test_a_union_keeps_the_member_that_it_gave_a_literal(tmp_path: Path, union: str, member: str, value: str) -> None:
    source = f"fn main() -> None:\n    let u: {union} = {value}\n    match u:\n"
    source += f"        a: {member} => print('yes')\n        _ => print('no')\n"
    assert run_program(tmp_path, source).stdout == "yes\n"


@pytest.mark.parametrize(
    "union, value, code",
    [
        ("Union[int8, string]", "128", "E0380"),
        ("Union[int8, string]", "-129", "E0380"),
        ("Union[int8, string]", "3000000000", "E0380"),
        ("Union[int8, byte]", "5", "E0300"),
        ("Union[int8, byte]", "2 + 3", "E0300"),
        ("Union[byte, string]", "300", "E0380"),
    ],
)
def test_a_union_member_bounds_its_literal(tmp_path: Path, union: str, value: str, code: str) -> None:
    result = run_program(tmp_path, f"fn main() -> None:\n    let u: {union} = {value}\n    print(u)\n")
    assert result.returncode != 0
    assert code in result.stderr, result.stderr


def test_a_byte_takes_integer_literals(tmp_path: Path) -> None:
    source = """
    record Held:
        v: byte = 7

    fn take(b: byte) -> byte:
        return b

    fn back() -> byte:
        return 255

    fn pick[T](a: T, b: T) -> T:
        return b

    fn built() -> list[byte]:
        let c: byte = 200 + 55
        return [c, 1, 1 << 7]

    fn main() -> None:
        let first = Held {}
        let second = Held { v: 200 + 55 }
        print(`{take(65)} {back()} {first.v} {second.v}`)
        print(built())
        print(comptime built())
        let xs: list[byte] = [1, 2, 100 + 1]
        print(`{xs == [1, 2, 101]} {2 in xs} {101 not in xs}`)
        let c: byte = 65
        print(`{c == 65} {65 != c} {c < 100} {c == 60 + 5} {0 < c < 90} {c in [65, 66]}`)
        print(`{c + 1} {c + (200 + 100)}`)
        c := 66
        c += 1
        c -= 2
        c <<= 1
        print(c)
        let u: Union[byte, string] = 4
        let chosen: byte = c > 0 ? 200 + 1 : 0
        let pair: tuple[byte, int32] = (5, 6)
        print(`{u} {chosen} {pair}`)
        match c:
            130 => print('matched')
            _ => print('missed')
        print(pick(c, 5))
        print(c == any(1, 130))
    """
    expected = (
        "65 255 7 255\n[255, 1, 128]\n[255, 1, 128]\ntrue true false\ntrue false true true true true\n"
        "66 365\n130\n4 201 (5, 6)\nmatched\n5\nany(false, true)\n"
    )
    run_with_asan(tmp_path, source, expected)


@pytest.mark.parametrize(
    "statement",
    [
        "let c: byte = 256",
        "let c: byte = -1",
        "let c: byte = 200 + 100",
        "let c: byte = 1 << 8",
        "let c: list[byte] = [1, 300]",
        "print(k == 300)",
        "k += 300",
        "k += -1",
    ],
)
def test_a_byte_keeps_its_range(tmp_path: Path, statement: str) -> None:
    source = f"fn main() -> None:\n    let k: byte = 1\n    {statement}\n"
    result = run_program(tmp_path, source)
    assert result.returncode != 0
    assert "E0380" in result.stderr, result.stderr


def test_a_byte_takes_no_integer_variable(tmp_path: Path) -> None:
    result = run_program(tmp_path, "fn main() -> None:\n    let n = 5\n    let c: byte = n\n")
    assert result.returncode != 0
    assert "E0300" in result.stderr, result.stderr


def test_a_written_collection_on_the_left_takes_the_type_of_the_right(tmp_path: Path) -> None:
    source = """
    fn rows() -> list[list[int64]]:
        return [[1]]

    fn pair() -> tuple[int64, int64]:
        return (1, 2)

    fn main() -> None:
        let seen: set[int64] = {1}
        let held = (rows().get(0), 2)
        print(`{[[1]] == rows()} {[[2]] != rows()} {[[1 + 0]] == rows()}`)
        print({1} == seen)
        print(`{(1, 2) == pair()} {[(1, 2)] == [pair()]} {([1], 2) == held}`)
    """
    run_with_asan(tmp_path, source, "true true true\ntrue\ntrue true true\n")


@pytest.mark.parametrize(
    "statement",
    [
        "let v: int32 = yes ? 2147483647 + 1 : 0",
        "let v: list[int32] = [yes ? 0 : 2147483647 + 1]",
        "let v: Option[int32] = yes ? (yes ? 2147483647 + 1 : 0) : 0",
        "print(take(yes ? 2147483647 + 1 : 0))",
        "print(wider == (yes ? 2147483647 + 1 : 0))",
        "print(wider + (yes ? 2147483647 + 1 : 0))",
        "print([wider, yes ? 2147483647 + 1 : 0])",
        "print(yes ? 2147483647 + 1 : wider)",
        "let v: int32 = yes ? 1 << 40 : 0",
    ],
)
def test_an_int32_choice_keeps_the_range_of_its_context(tmp_path: Path, statement: str) -> None:
    source = (
        "fn take(x: int32) -> int32:\n    return x\n\n"
        f"fn main() -> None:\n    let wider: int32 = 9\n    let yes = wider > 0\n    {statement}\n"
    )
    result = run_program(tmp_path, source)
    assert result.returncode != 0
    assert "E0380" in result.stderr, result.stderr


def test_an_int32_choice_of_literals_keeps_its_values_and_its_trap(tmp_path: Path) -> None:
    source = """
    fn main() -> None:
        let wider: int32 = 9
        let yes = wider > 0
        let low: int32 = yes ? -2147483647 - 1 : 0
        let shifted: int32 = yes ? 1 << 31 : 0
        print(`{low} {shifted} {wider == (yes ? 4 + 5 : 0)}`)
        print([wider, yes ? 2 + 3 : 0])
    """
    run_with_asan(tmp_path, source, "-2147483648 -2147483648 true\n[9, 5]\n")
    trapped = run_program(
        tmp_path,
        "fn main() -> None:\n    let yes = 1 > 0\n    let v: int32 = yes ? (-2147483647 - 1) // -1 : 0\n    print(v)\n",
    )
    assert trapped.returncode != 0
    assert "Runtime error" in trapped.stderr, trapped.stderr

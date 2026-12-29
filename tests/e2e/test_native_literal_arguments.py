"""Native coverage for docs/examples/01-basics/07b-named-and-default-arguments.sl: int8 literal arguments."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_integer_literals_take_declared_int8_types(tmp_path):
    source = """class Box:
    v: int8 = -1

    fn put(self, x: int8) -> None:
        self.v := x

record Pair:
    left: int8
    right: int8 = -3

fn tiny(x: int8) -> int8:
    return x

fn low() -> int8:
    return -128

fn fallback(x: int8 = -5) -> int8:
    return x

fn second[T](first: T, x: int8) -> int8:
    return x

fn count(values: list[int8]) -> int32:
    return int32(len(values))

fn main() -> None:
    print(tiny(-128))
    print(tiny(x=127))
    print(low())
    print(fallback())
    print(second('a', -7))
    print(count([1, -2, 3]))
    let b: Box = Box()
    print(b.v)
    b.put(-9)
    print(b.v)
    b.v := 100
    print(b.v)
    let p: Pair = Pair { left: -1 }
    print(p.left + p.right)
    let xs: list[int8] = [1, -2]
    let ys: set[int8] = {5}
    let m: map[int8, int8] = {1: -1}
    let o: Option[int8] = -4
    print(xs)
    print(ys)
    print(m)
    print(o is None)
    let f: Callable[int8, int8] = lambda value: int8 -> int8 => value
    print(f(-1))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "-128", "127", "-128", "-5", "-7", "3", "-1", "-9", "100", "-4", "[1, -2]", "{5}", "{1: -1}", "false", "-1"
    ]  # fmt: skip


def test_callable_context_survives_literal_tuple_spreads(tmp_path):
    source = """fn main() -> None:
    let f: Callable[int8, int8, int8] = lambda a: int8, b: int8 -> int8 => a + b
    print(f(...(-120, 1)))
    print(f(...(-120,), -2))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["-119", "-122"]

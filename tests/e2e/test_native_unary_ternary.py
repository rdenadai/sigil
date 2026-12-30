from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def _run_and_capture(tmp_path: Path, source: str) -> subprocess.CompletedProcess[str]:
    return run_program(tmp_path, source, capture_native_output=True)


def test_unary_and_postfix_operators(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let value: int32 = 2
    print(-value)
    print(~value)
    print(not false)
    print(value++)
    print(value)
    print(value--)
    print(value)
    let byte_value: byte = b'A'
    print(int32(byte_value++))
    print(int32(byte_value))
    let small: int8 = int8(1)
    print(int32(small++))
    print(int32(small))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "-2\n-3\ntrue\n2\n3\n3\n2\n65\n66\n1\n2\n"


def test_ternary_evaluates_only_selected_branch(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let enabled: bool = true
    let zero: int32 = 0
    let value: int32 = enabled ? 42 : 1 // zero
    print(value)
    let disabled: bool = false
    let other: int32 = disabled ? 1 // zero : 7
    print(other)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n7\n"


def test_ternary_numeric_promotions_execute_natively(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let integer: int64 = true ? int32(1) : int64(2)
    let real: float64 = false ? float32(1.5) : float64(2.5)
    let complex_value: complex = false ? 1.0 : complex(2.0, 3.0)
    print(integer)
    print(real)
    print(complex_value)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2.5\n2+3i\n"


def test_list_ternary_preserves_selected_value_ownership(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let enabled: bool = true
    let first: list[int32] = [1]
    let second: list[int32] = [2]
    let selected: list[int32] = enabled ? first : second
    print(len(selected))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


def test_class_ternary_preserves_selected_value_ownership(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """class Box:
    value: int32 = 0

fn main() -> None:
    let enabled: bool = true
    let first: Box = Box()
    let second: Box = Box()
    first.value := 1
    second.value := 2
    let selected: Box = enabled ? first : second
    print(selected.value)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


def test_mutable_class_field_postfix_update(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """class Counter:
    value: int32 = 1

fn main() -> None:
    let counter: Counter = Counter()
    print(counter.value++)
    print(counter.value)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2\n"


def test_mutable_protocol_field_postfix_update(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """protocol Counter:
    value: int32

class Box:
    value: int32 = 1

fn main() -> None:
    let counter: Counter = Box()
    print(counter.value++)
    print(counter.value)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2\n"


def test_closure_ternary_preserves_selected_value_ownership(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let enabled: bool = true
    let first: Callable[int32, int32] = lambda value: int32 -> int32 => value + 1
    let second: Callable[int32, int32] = lambda value: int32 -> int32 => value + 2
    let selected: Callable[int32, int32] = enabled ? first : second
    print(selected(1))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n"


def test_float_and_complex_unary_and_postfix_operators(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let real: float64 = -float64(1.5)
    print(real)
    let complex_value: complex = complex(1.0, 2.0)
    print(-complex_value)
    print(real++)
    print(real)
    print(real--)
    print(real)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "-1.5\n-1-2i\n-1.5\n-0.5\n-0.5\n-1.5\n"


def test_byte_postfix_uses_unsigned_bounds(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let incremented: byte = byte(127)
    print(int32(incremented++))
    print(int32(incremented))
    let decremented: byte = byte(1)
    print(int32(decremented--))
    print(int32(decremented))
""",
    )

    assert result.returncode == 0, f"{result.returncode=}, {result.stdout=}, {result.stderr=}"
    assert result.stdout == "127\n128\n1\n0\n"


@pytest.mark.parametrize("operator", ["++", "--"])
def test_postfix_rejects_captured_variable(tmp_path: Path, operator: str) -> None:
    result = _run_and_capture(
        tmp_path,
        f"""fn main() -> None:
    let value: int32 = 1

    fn bump() -> int32:
        value{operator}
        return value

    print(bump())
""",
    )
    assert result.returncode != 0
    assert "E0366" in result.stderr
    assert "Cannot assign to captured variable 'value'" in result.stderr


@pytest.mark.parametrize(("operator", "expected"), [("++", 2), ("--", 0)])
def test_postfix_updates_captured_class_field(tmp_path: Path, operator: str, expected: int) -> None:
    result = _run_and_capture(
        tmp_path,
        f"""class Counter:
    value: int32 = 1

fn main() -> None:
    let counter: Counter = Counter()

    fn bump() -> int32:
        return counter.value{operator}

    print(bump())
    print(counter.value)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"1\n{expected}\n"


def test_option_ternary_accepts_payload_branch(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let first: Option[int32] = 1
    let selected = true ? first : None
    let updated: Option[int32] = (selected += 1)
    print(1)
""",
    )

    assert result.returncode == 0, f"{result.returncode=}, {result.stdout=}, {result.stderr=}"
    assert result.stdout == "1\n"


def test_option_ternary_accepts_none_branch(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let first: Option[int32] = 1
    let selected = false ? first : None
    let updated: Option[int32] = (selected += 1)
""",
    )

    assert result.returncode != 0, f"{result.returncode=}, {result.stdout=}, {result.stderr=}"
    assert result.stdout == ""


def test_option_ternary_accepts_managed_payload_branch(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """class Box:
    value: int32 = 1

fn main() -> None:
    let existing: Option[Box] = Box()
    let fresh: Box = Box()
    let selected = false ? existing : fresh
""",
    )

    assert result.returncode == 0, f"{result.returncode=}, {result.stdout=}, {result.stderr=}"


def test_option_ternary_accepts_subclass_payload_branch(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """class Base:
    value: int32 = 1

class Child(Base):
    extra: int32 = 2

fn make() -> Child:
    return Child()

fn main() -> None:
    let prior: Option[Base] = Base()
    let selected = false ? prior : make()
""",
    )

    assert result.returncode == 0, f"{result.returncode=}, {result.stdout=}, {result.stderr=}"


def test_option_list_ternary_call_executes_and_cleans_up(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn consume(value: Option[list[int32]]) -> int32:
    return 1

fn main() -> None:
    let existing: Option[list[int32]] = [1]
    print(consume(false ? existing : [2]))
""",
    )

    assert result.returncode == 0, f"{result.returncode=}, {result.stdout=}, {result.stderr=}"
    assert result.stdout == "1\n"


@pytest.mark.parametrize(
    "source",
    [
        """fn main() -> None:
    let value: int8 = -128
    value--
""",
        """fn main() -> None:
    let value: int8 = 127
    value++
""",
        """fn main() -> None:
    let value: int32 = 2147483647
    value++
""",
        """fn main() -> None:
    let value: int32 = -2147483648
    value--
""",
        """fn main() -> None:
    let value: byte = byte(255)
    value++
""",
        """fn main() -> None:
    let value: byte = byte(0)
    value--
""",
        """fn main() -> None:
    let value: int64 = 9223372036854775807
    value++
""",
        """fn main() -> None:
    let value: int64 = -9223372036854775808
    value--
""",
    ],
)
def test_postfix_overflow_traps(tmp_path: Path, source: str) -> None:
    result = _run_and_capture(tmp_path, source)

    # The compiler exits with a positive status; only the trapped program dies by a signal.
    assert (tmp_path / "build/program").is_file(), result.stderr
    assert result.returncode < 0, f"{result.returncode=}, {result.stdout=}, {result.stderr=}"


def test_minimum_int32_literal_is_valid(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let value: int32 = -2147483648
    print(value)
""",
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "-2147483648\n"


def test_array_ternary_call_releases_managed_elements(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn consume(values: array[list[int32], 1]) -> int32:
    return int32(len(values.get(0)))

fn main() -> None:
    print(consume(true ? ![[1]] : ![[2]]))
""",
    )

    assert result.returncode == 0, f"{result.returncode=}, {result.stdout=}, {result.stderr=}"
    assert result.stdout == "1\n"


def test_standalone_managed_ternary_is_released(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    true ? [1] : [2]
""",
    )

    assert result.returncode == 0, f"{result.returncode=}, {result.stdout=}, {result.stderr=}"
    assert result.stdout == ""


def test_nested_ternaries_execute_both_nesting_positions(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(true ? false ? 1 : 2 : 3)
    print(false ? 1 : false ? 2 : 3)
""",
    )

    assert result.returncode == 0, f"{result.returncode=}, {result.stdout=}, {result.stderr=}"
    assert result.stdout == "2\n3\n"


def test_complex_postfix_updates_return_old_value(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let value: complex = complex(1.0, 2.0)
    print(value++)
    print(value)
    print(value--)
    print(value)
""",
    )

    assert result.returncode == 0, f"{result.returncode=}, {result.stdout=}, {result.stderr=}"
    assert result.stdout == "1+2i\n2+2i\n2+2i\n1+2i\n"


def test_managed_ternary_can_be_returned_and_consumed(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn choose(enabled: bool) -> list[int32]:
    let first: list[int32] = [1]
    let second: list[int32] = [2, 3]
    let selected: list[int32] = enabled ? first : second
    return selected

fn main() -> None:
    print(len(choose(true)))
    print(len(choose(false)))
""",
    )

    assert result.returncode == 0, f"{result.returncode=}, {result.stdout=}, {result.stderr=}"
    assert result.stdout == "1\n2\n"


def test_ternaries_form_a_union(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record P:
    x: int32
fn tag(u: Union[int32, string, list[string]]) -> string:
    return match u:
        i: int32 => `i{i}`
        s: string => `s{s}`
        l: list[string] => `l{l.len()}`
fn pass_[T](v: T, n: int32) -> string:
    let u: Union[T, string] = n == 1 ? v : `d{n}`
    return u is string ? 'str' : 'val'
fn ret(n: int32) -> Union[int32, string, list[string]]:
    return n == 1 ? 1 : n == 2 ? `a{n}` : [`b{n}`]
async fn later(n: int32) -> Union[int32, string]:
    return n == 1 ? 1 : `x{n}`
async fn main() -> None:
    for n in [1, 2, 3]:
        let a: Union[int32, string] = n == 1 ? 1 : `a{n}`
        print(a is int32)
        let z: list[Union[string, int32]] = n == 1 ? [`a{n}`] : [2]
        print(z.get(0) is int32)
        let b = n == 1 ? 1 : `b{n}`
        print(b is int32)
        print(tag(ret(n)))
        print(tag(n == 1 ? 1 : n == 2 ? `a{n}` : [`b{n}`]))
        print(pass_(5, n))
        print(pass_([`q{n}`], n))
        let c = n == 1 ? P { x: 1 } : [`c{n}`]
        match c:
            p: P => print(p.x)
            l: list[string] => print(l)
        let o = n == 1 ? None : n == 2 ? 5 : `o{n}`
        match o:
            None => print('none')
            i: int32 => print(i)
            s: string => print(s)
        let s = b
        let d = n == 1 ? b : a
        print(d == s)
        let e = n == 1 ? a : [`e{n}`]
        print(e is string)
        let m: map[string, Union[int32, string]] = n == 1 ? {'a': 1} : {'a': `m{n}`}
        print(m.get('a', 0) is int32)
        let lam = lambda k: int32 => k == 1 ? k : `l{k}`
        print(lam(n) is int32)
        let r = await later(n)
        print(r is int32)
        let f = [n == 1 ? 1 : `z{n}`, 'k']
        print(f.len())
        let t = (n == 1 ? 1 : `t{n}`, 5)
        let (t1, _) = t
        print(t1 is int32)
""",
        "true\nfalse\ntrue\ni1\ni1\nval\nval\n1\nnone\ntrue\nfalse\ntrue\ntrue\ntrue\n2\ntrue\nfalse\ntrue\nfalse\nsa2\nsa2\nstr\nstr\n[c2]\n5\nfalse\nfalse\nfalse\nfalse\nfalse\n2\nfalse\nfalse\ntrue\nfalse\nl1\nl1\nstr\nstr\n[c3]\no3\nfalse\nfalse\nfalse\nfalse\nfalse\n2\nfalse\n",
    )

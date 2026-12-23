"""Native behavior of assert, assert_eq, assert_ne, and test declarations in normal builds."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


# Coverage: docs/examples/02-intermediate/20-tests.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_passing_comparisons_release_their_operands(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Point:
    x: int32
    name: string

fn label(n: int32) -> string:
    return `n{n}`

fn main() -> None:
    let wide: int64 = 5
    assert_eq(wide, 5)
    assert_eq(label(1), 'n1')
    assert_ne(label(1), label(2))
    let name = label(3)
    assert_eq(name, name)
    assert_eq((1, label(4)), (1, 'n4'))
    assert_eq(Point { x: 1, name: label(5) }, Point { x: 1, name: 'n5' })
    let maybe: Option[string] = label(6)
    let other: Option[string] = 'n6'
    assert_eq(maybe, other)
    print(name)
""",
        "n3\n",
    )


def test_failed_assert_eq_reports_source_location_and_both_values(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn label(n: int32) -> string:
    return `n{n}`

fn main() -> None:
    print('before')
    assert_eq(label(1), 'n2')
    print('after')
""",
        capture_native_output=True,
    )
    assert result.returncode == -6
    assert result.stdout == "before\n"
    assert result.stderr == (
        "assertion failed: assert_eq(label(1), 'n2')\n  --> program.sl:6:5\n  left:  n1\n  right: n2\n"
    )


def test_failed_assert_ne_prints_collection_values(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    assert_ne((1, 'a'), (1, 'a'))
""",
        capture_native_output=True,
    )
    assert result.returncode == -6
    assert result.stderr == (
        "assertion failed: assert_ne((1, 'a'), (1, 'a'))\n  --> program.sl:2:5\n  left:  (1, a)\n  right: (1, a)\n"
    )


def test_failed_assert_reports_its_expression_and_keeps_earlier_output(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let total = 3
    print(total)
    assert total > 5
""",
        capture_native_output=True,
    )
    assert result.returncode == -6
    assert result.stdout == "3\n"
    assert result.stderr == "assertion failed: assert total > 5\n  --> program.sl:4:5\n"


def test_normal_build_leaves_tests_out(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    print('main')

test 'never runs':
    assert false
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "main\n"
    assert "test" not in (tmp_path / "build/program.ll").read_text()


def test_assertions_in_effectful_and_generic_functions(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Log:
    fn write(message: string) -> string:
        ...

fn logged() -> int32 & {Log}:
    let first = perform Log.write('a')
    assert_eq(first, 'a!')
    assert_eq(perform Log.write('b'), 'b!')
    return 1

fn same[T](a: T, b: T) -> None:
    assert_eq(a, b)

fn main() -> None:
    let value: int32 = handle logged():
        effect Log.write(message) => resume `{message}!`
    same(value, 1)
    same('x', 'x')
    print(value)
""",
        "1\n",
    )


def test_failed_generic_assert_eq_prints_specialized_values(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn same[T](a: T, b: T) -> None:
    assert_eq(a, b)

fn main() -> None:
    same('x', 'y')
""",
        capture_native_output=True,
    )
    assert result.returncode == -6
    assert result.stderr == "assertion failed: assert_eq(a, b)\n  --> program.sl:2:5\n  left:  x\n  right: y\n"


def test_passing_assert_matches_releases_its_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Point:
    x: int32
    name: string

class Box:
    pub v: int32

    fn new(v: int32):
        self.v = v

effect Log:
    fn write(message: string) -> string:
        ...

fn parse(text: string) -> Result[string, string]:
    if text == '':
        return Err(`empty {text}`)
    return Ok(`got {text}`)

fn logged() -> int32 & {Log}:
    assert_matches(perform Log.write('b'), 'b!')
    return 1

fn shape[T](items: list[T]) -> None:
    assert_matches(items, [_, ...rest])

fn main() -> None:
    assert_matches(parse('1'), Ok('got 1'))
    assert_matches(parse(''), Ok(_) or Err(_))
    assert_matches(Point { x: 1, name: `n{2}` }, Point { x: 1, name: 'n2' })
    assert_matches(Box(3), Box { v: 3 })
    assert_matches([`a{1}`, 'b'], ['a1', ...rest])
    let u: Union[int32, string] = `q{1}`
    assert_matches(u, s: string)
    let value: int32 = handle logged():
        effect Log.write(message) => resume `{message}!`
    shape([`s{1}`])
    print(value)
""",
        "1\n",
    )


def test_failed_assert_matches_reports_the_value_and_the_pattern(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    print('before')
    assert_matches([`a{1}`, 'b'], [_])
    print('after')
""",
        capture_native_output=True,
    )
    assert result.returncode == -6
    assert result.stdout == "before\n"
    assert result.stderr == (
        "assertion failed: assert_matches([`a{1}`, 'b'], [_])\n  --> program.sl:3:5\n"
        "  value:   [a1, b]\n  pattern: [_]\n"
    )


def test_failed_assert_matches_shows_a_result(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn parse(text: string) -> Result[int32, string]:
    return Err(`bad {text}`)

fn main() -> None:
    assert_matches(parse('x'), Ok(_))
""",
        capture_native_output=True,
    )
    assert result.returncode == -6
    assert (
        result.stderr == "assertion failed: assert_matches(parse('x'), Ok(_))\n  --> program.sl:5:5\n"
        "  value:   Err(bad x)\n  pattern: Ok(_)\n"
    )


def test_assert_matches_pattern_reads_a_captured_local(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let n = 1
    fn check(s: string) -> None:
        assert_matches(s, `a{n}`)
    check('a1')
    print('ok')
""",
        "ok\n",
    )


def test_assert_matches_pattern_calls_a_generic_function(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn ident[T](value: T) -> T:
    return value

fn main() -> None:
    assert_matches('a1', `a{ident(1)}`)
    print('ok')
""",
        "ok\n",
    )


def test_none_call_subjects_match_and_compare_equal(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    match print(1):
        None => print(2)
        _ => print(3)
    assert_eq(print(4), None)
    assert_ne(print(5), None)
    print(6)
""",
    )

    assert result.returncode != 0
    assert result.stdout.splitlines() == ["1", "2", "4", "5"]
    assert "assert_ne(print(5), None)" in result.stderr


def test_none_calls_compare_and_pass_as_arguments(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class K:
    pub n: int32 = 0

    fn take(self, x: None) -> int32:
        return 2

fn nothing() -> None:
    return None

fn take(x: None) -> int32:
    return 1

fn main() -> None:
    assert nothing() == None
    assert None == nothing()
    if nothing() != None:
        print('wrong')
    let x: None = None
    assert x == nothing()
    print(nothing() == None)
    print(take(print(0)))
    print(K().take(nothing()))
""",
        "true\n0\n1\n2\n",
    )

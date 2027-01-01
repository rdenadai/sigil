"""Native behavior of assert and test declarations in normal builds.

The reports of comparisons and `matches` need the Sigil compiler: see test_native_assert_reports.py.
"""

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
    assert wide == 5
    assert label(1) == 'n1'
    assert label(1) != label(2)
    let name = label(3)
    assert name == name
    assert (1, label(4)) == (1, 'n4')
    assert Point { x: 1, name: label(5) } == Point { x: 1, name: 'n5' }
    let maybe: Option[string] = label(6)
    let other: Option[string] = 'n6'
    assert maybe == other
    print(name)
""",
        "n3\n",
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
    # The Sigil compiler also shows the operands.
    assert result.stderr.startswith("assertion failed: assert total > 5\n  --> program.sl:4:5\n")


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
    assert first == 'a!'
    assert perform Log.write('b') == 'b!'
    return 1

fn same[T](a: T, b: T) -> None:
    assert a == b

fn main() -> None:
    let value: int32 = handle logged():
        effect Log.write(message) => resume `{message}!`
    same(value, 1)
    same('x', 'x')
    print(value)
""",
        "1\n",
    )


def test_none_call_subjects_match_and_compare_equal(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    match print(1):
        None => print(2)
        _ => print(3)
    assert print(4) == None
    assert print(5) != None
    print(6)
""",
    )

    assert result.returncode != 0
    assert result.stdout.splitlines() == ["1", "2", "4", "5"]
    assert "assert print(5) != None" in result.stderr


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

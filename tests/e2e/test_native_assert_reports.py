"""SEP-122: `assert` with comparisons, `matches` and messages, and what a failed one reports."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, NATIVE_ONLY, run_program, run_with_asan


# Coverage: docs/examples/02-intermediate/20-tests.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP, NATIVE_ONLY]


def report(tmp_path: Path, source: str) -> str:
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == -6, result.stderr
    return result.stderr


def test_a_failed_comparison_shows_both_operands_and_the_first_difference(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn label(n: int32) -> string:
    return `n{n}`

fn main() -> None:
    print('before')
    assert label(1) == 'n2', 'second label'
    print('after')
""",
        capture_native_output=True,
    )
    assert (result.returncode, result.stdout) == (-6, "before\n")
    assert result.stderr == (
        "assertion failed: assert label(1) == 'n2', 'second label'\n  --> program.sl:6:5\n"
        "  message: second label\n  left:  n1\n  right: n2\n"
        "  first difference at index 1: left 'n1', right 'n2'\n"
    )


def test_a_string_difference_counts_characters(tmp_path: Path) -> None:
    stderr = report(tmp_path, "fn main() -> None:\n    assert 'héllo world\\n' == 'héllo wOrld\\n'\n")
    assert "  first difference at index 7: left 'héllo world\\n', right 'héllo wOrld\\n'\n" in stderr


@pytest.mark.parametrize(
    ("condition", "difference"),
    [
        ("[1, 2, 3] == [1, 5, 3]", "index 1: left 2, right 5"),
        ("[[1], [2]] == [[1]]", "index 1: left [2], right no item"),
        ("['a'] == ['a', 'b']", "index 1: left no item, right b"),
    ],
)
def test_a_list_difference_names_the_first_index(tmp_path: Path, condition: str, difference: str) -> None:
    stderr = report(tmp_path, f"fn main() -> None:\n    assert {condition}\n")
    assert f"  first difference at {difference}\n" in stderr


def test_an_unequal_assertion_shows_no_difference(tmp_path: Path) -> None:
    stderr = report(tmp_path, "fn main() -> None:\n    assert (1, 'a') != (1, 'a')\n")
    assert stderr == (
        "assertion failed: assert (1, 'a') != (1, 'a')\n  --> program.sl:2:5\n  left:  (1, a)\n  right: (1, a)\n"
    )


def test_a_chain_reports_the_failing_pair_and_skips_later_operands(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn loud(n: int32) -> int32:
    print(n)
    return n

fn main() -> None:
    assert loud(1) < loud(5) < loud(3) < loud(9)
""",
        capture_native_output=True,
    )
    assert (result.returncode, result.stdout) == (-6, "1\n5\n3\n")
    assert result.stderr.endswith("  left:  5\n  right: 3\n")


def test_values_are_capped_and_opaque_ones_show_their_type(tmp_path: Path) -> None:
    stderr = report(tmp_path, "fn main() -> None:\n    assert 'x'.repeat(500) == 'y'\n")
    assert f"  left:  {'x' * 200}...\n" in stderr
    assert f"left '{'x' * 40}...', right 'y'\n" in stderr
    stderr = report(
        tmp_path,
        """class Opaque:
    n: int32

    fn new(n: int32):
        self.n = n

fn main() -> None:
    assert [Opaque(1)] == [Opaque(2)]
""",
    )
    assert "  first difference at index 0: left Opaque, right Opaque\n" in stderr


def test_a_failed_match_shows_the_value_the_pattern_and_the_message(tmp_path: Path) -> None:
    stderr = report(
        tmp_path,
        """fn parse(text: string) -> Result[int32, string]:
    return Err(`bad {text}`)

fn main() -> None:
    assert parse('x') matches Ok(_), 'a number'
""",
    )
    assert stderr == (
        "assertion failed: assert parse('x') matches Ok(_), 'a number'\n  --> program.sl:5:5\n"
        "  message: a number\n  value:   Err(bad x)\n  pattern: Ok(_)\n"
    )


def test_an_arm_of_a_match_statement_can_assert(tmp_path: Path) -> None:
    stderr = report(
        tmp_path,
        """fn main() -> None:
    let found: Result[int32, string] = Ok(2)
    match found:
        Ok(value) => assert value == 3
        Err(_) => assert false
""",
    )
    assert stderr == "assertion failed: assert value == 3\n  --> program.sl:4:22\n  left:  2\n  right: 3\n"


def test_passing_assertions_release_their_operands(tmp_path: Path) -> None:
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

fn logged() -> int32 & {Log}:
    assert perform Log.write('b') matches 'b!'
    return 1

fn shape[T](items: list[T]) -> None:
    assert items matches [_, ...rest]

fn label(n: int32) -> string:
    return `n{n}`

fn check(found: Result[string, string]) -> None:
    match found:
        Ok(text) => assert text == label(1), 'in an arm'
        Err(text) => assert text matches `e{label(1)}`

fn main() -> None:
    assert label(1) == 'n1', 'message'
    assert label(1) < label(2) <= label(3) < 'z'
    assert (1, label(4)) == (1, 'n4')
    assert Point { x: 1, name: label(5) } == Point { x: 1, name: 'n5' }
    assert [label(1), label(2)] == ['n1', 'n2']
    assert Point { x: 1, name: `n{2}` } matches Point { x: 1, name: 'n2' }
    assert Box(3) matches Box { v: 3 }
    assert [`a{1}`, 'b'] matches ['a1', ...rest]
    let u: Union[int32, string] = `q{1}`
    assert u matches s: string
    check(Ok(label(1)))
    check(Err('en1'))
    let n = 1
    fn captured(s: string) -> None:
        assert s matches `a{n}`
    captured('a1')
    assert 'a1' matches `a{label(1).len() - 1}`
    let value: int32 = handle logged():
        effect Log.write(message) => resume `{message}!`
    shape([label(value)])
    print('ok')
""",
        "ok\n",
    )


@pytest.mark.parametrize(
    "condition",
    [
        "[label(1), label(2)] == [label(1), label(3)]",
        "Row { name: label(1) } == Row { name: label(2) }",
        "label(1) < label(2) < label(0)",
        "[label(1)] matches []",
    ],
)
def test_failed_reports_of_managed_values_are_clean_under_asan(tmp_path: Path, condition: str) -> None:
    source = f"""record Row:
    name: string

fn label(n: int32) -> string:
    return `n{{n}}`

fn main() -> None:
    assert {condition}, 'managed'
"""
    run_with_asan(tmp_path, source, "", exit_code=-6)


def test_a_program_can_declare_the_names_of_the_removed_builtins(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn assert_eq(a: int32, b: int32) -> None:
    print(a + b)

fn assert_ne(a: int32) -> None:
    print(a)

fn assert_matches(a: int32) -> None:
    print(a)

fn main() -> None:
    assert_eq(1, 2)
    assert_ne(4)
    assert_matches(7)
    let matches = 3
    assert matches matches 3, 'matches is not reserved'
""",
    )
    assert (result.returncode, result.stdout) == (0, "3\n4\n7\n"), result.stderr


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("assert true, `n{1}`", "The assert message must be a plain string literal, not a template"),
        ("assert true, 1", "The assert message must be a string literal"),
        ("assert 1 matches n if n > 0", "assert matches takes no match guard"),
        ("let y = match 1:\n        _ => assert true", "it cannot be the value of a match arm"),
        ("assert_eq(1, 1)", "Unknown callable 'assert_eq'"),
    ],
)
def test_rejected_assertions(tmp_path: Path, statement: str, message: str) -> None:
    result = run_program(tmp_path, f"fn main() -> None:\n    {statement}\n", capture_native_output=True)
    assert result.returncode != 0
    assert message in result.stderr

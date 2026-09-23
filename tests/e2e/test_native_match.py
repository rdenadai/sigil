from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_match_expression_executes_or_range_and_fallback(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn classify(value: int32) -> int32:
    return match value:
        1 or 2 => 10
        3..=5 => 20
        _ => 30

fn main() -> int32:
    return classify(4)
""",
    )

    assert result.returncode == 20, result.stderr


def test_match_range_checks_inclusive_exclusive_boundaries(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn classify(value: int32) -> int32:
    return match value:
        1..3 => 10
        3..=5 => 20
        _ => 30

fn main() -> None:
    print(classify(1))
    print(classify(3))
    print(classify(5))
    print(classify(6))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "10\n20\n20\n30\n"


def test_match_statement_discards_arm_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let value: int32 = 2
    match value:
        1 => print(10)
        _ => print(20)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "20\n"


def test_match_guard_falls_through_at_runtime(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn classify(value: int32) -> int32:
    return match value:
        1 if false => 10
        1 => 20
        _ => 30

fn main() -> int32:
    return classify(1)
""",
    )

    assert result.returncode == 20, result.stderr


def test_match_guard_true_uses_pattern_binding(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn classify(value: int32) -> int32:
    return match value:
        1 as number if number == 1 => 20
        _ => 30

fn main() -> int32:
    return classify(1)
""",
    )

    assert result.returncode == 20, result.stderr


def test_match_evaluates_subject_once(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn subject() -> int32:
    print(1)
    return 1

fn main() -> None:
    let result = match subject():
        1 => 10
        _ => 20
    print(result)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n10\n"


def test_match_binds_from_selected_or_pattern(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn classify(value: tuple[int32, int32]) -> int32:
    return match value:
        (1, number) or (number, 1) => number
        _ => 0

fn main() -> int32:
    return classify((7, 1))
""",
    )

    assert result.returncode == 7, result.stderr


def test_match_binds_from_first_or_pattern_alternative(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn classify(value: tuple[int32, int32]) -> int32:
    return match value:
        (1, number) or (number, 1) => number
        _ => 0

fn main() -> int32:
    return classify((1, 7))
""",
    )

    assert result.returncode == 7, result.stderr


def test_match_tuple_and_struct_patterns_execute_structural_fallback(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Point:
    x: int32

    fn new(x: int32):
        self.x = x

fn tuple_classify(value: tuple[int32, int32]) -> int32:
    return match value:
        (1, number) => number
        _ => 0

fn point_classify(value: Point) -> int32:
    return match value:
        Point{x: 1} => 10
        _ => 20

fn point_value(value: Point) -> int32:
    return match value:
        Point{x} => x
        _ => 0

fn main() -> None:
    print(tuple_classify((1, 7)))
    print(tuple_classify((2, 7)))
    print(point_classify(Point(1)))
    print(point_classify(Point(2)))
    print(point_value(Point(7)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n0\n10\n20\n7\n"


def test_match_preserves_managed_result_ownership(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: string

    fn new(value: string):
        self.value = value

fn choose(flag: bool, value: Box) -> Box:
    return match flag:
        true => value
        _ => value

fn main() -> None:
    let value = choose(true, Box('ok'))
    print(value.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "ok\n"


def test_match_managed_results_use_selected_arm(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: string

    fn new(value: string):
        self.value = value

fn choose(flag: bool) -> Box:
    return match flag:
        true => Box('yes')
        _ => Box('no')

fn main() -> None:
    let yes = choose(true)
    let no = choose(false)
    print(yes.value)
    print(no.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "yes\nno\n"


def test_match_complex_literal_executes_matching_and_fallback(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn classify(value: complex) -> int32:
    return match value:
        1i => 10
        _ => 20

fn main() -> int32:
    return classify(1i) + classify(2i)
""",
    )

    assert result.returncode == 30, result.stderr


def test_match_statement_does_not_release_borrowed_arm_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: string

    fn new(value: string):
        self.value = value

fn main() -> None:
    let value = Box('ok')
    match true:
        true => value
        _ => value
    print(value.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "ok\n"


def test_match_releases_owned_managed_subject(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: string

    fn new(value: string):
        self.value = value

fn classify() -> int32:
    return match Box('x'):
        _ => 7

fn main() -> int32:
    return classify()
""",
    )

    assert result.returncode == 7, result.stderr

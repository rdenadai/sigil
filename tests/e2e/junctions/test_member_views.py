from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_returns_from_main_inside_junction_loop(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1)
    for value in values:
        return None
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr


@E2E_SKIP
def test_native_compiler_snapshots_junction_before_evaluating_index(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """let values: any[int32] = any(1, 2)

fn replace_values() -> int32:
    values := any(3)
    return 0

fn main() -> None:
    print(values[(replace_values())])
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1)\nany(3)\n"


@E2E_SKIP
def test_native_compiler_keeps_assigned_junction_alive_through_iteration(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1)
    for item in (values := any(2)):
        print(item)
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2)\nany(2)\n"


@E2E_SKIP
def test_native_compiler_indexes_junction_with_uppercase_identifier(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let Count: int32 = 0
    let values: any[int32] = any(1, 2)
    print(values[Count])
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1)\n"


@E2E_SKIP
def test_native_compiler_indexes_projected_junction_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Item:
    pub value: int32

    fn new(value: int32) -> Item:
        self.value = value
        return self

fn main() -> None:
    let items: any[Item] = any(Item(1), Item(2))
    let Count: int32 = 1
    print(items.value[Count])
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2)\n"


@E2E_SKIP
def test_native_compiler_indexes_junction_with_identifier(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, 2)
    let i: int32 = 1
    print(values[i])
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2)\n"


@E2E_SKIP
def test_native_compiler_indexes_junction_with_call_containing_comma(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn choose(first: int32, second: int32) -> int32:
    return first

fn main() -> None:
    let values: any[int32] = any(1, 2)
    print(values[choose(0, 1)])
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1)\n"


@E2E_SKIP
def test_native_compiler_indexes_junction_with_integer_cast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, 2)
    print(values[int32(0)])
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1)\n"


@E2E_SKIP
def test_native_compiler_iterates_junctions_as_single_member_views(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, 2, 3)
    for value in values:
        print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1)\nany(2)\nany(3)\n"


@E2E_SKIP
def test_native_compiler_iterates_junction_expression_results(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    for value in any(1, 2) + any(10, 20):
        print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(11)\nany(21)\nany(12)\nany(22)\n"


@E2E_SKIP
def test_native_compiler_indexes_junctions_to_single_member_views(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, -2, 3)
    print(values[1])
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(-2)\n"


@E2E_SKIP
def test_native_compiler_rejects_out_of_range_junction_indices(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, 2)
    print(values[2])
""",
        capture_native_output=True,
    )

    assert (tmp_path / "build" / "program").is_file(), result.stderr
    assert result.returncode != 0

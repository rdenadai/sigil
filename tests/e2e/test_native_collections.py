from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_compiler_executes_map_get_and_set(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: map[int32, int32] = {1: 10}
    values.set(1, 42)
    return values.get(1, 0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_list_mutation_and_access(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: list[int32] = [7]
    values.append(35)
    return values.get(0) + values.get(1)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_string_map_growth_and_fallback(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: map[string, int32] = {'first': 1}
    values.set('second', 35)
    return values.get('second', 0) + values.get('missing', 7)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_retains_aliased_list(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let first: list[int32] = [42]
    let second: list[int32] = first
    return second.get(0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_retains_aliased_i32_set(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: set[int32] = {42}
    return values.length()
""",
    )

    assert result.returncode == 1, result.stderr


def test_native_compiler_links_all_set_retain_variants(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn use_f64(values: set[float64]) -> int32:
    return 42

fn use_bool(values: set[bool]) -> int32:
    return 42

fn main() -> int32:
    let f64_values: set[float64] = {42.0}
    let bool_values: set[bool] = {true}
    return use_f64(f64_values) + use_bool(bool_values) - 42
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_links_all_map_retain_variants(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let counts: map[int32, int32] = {1: 1, 2: 2}
    return counts.get(1, 0) + counts.get(2, 0)
""",
    )

    assert result.returncode == 3, result.stderr


def test_native_compiler_retains_aliased_map(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let first: map[int32, int32] = {1: 42}
    let second: map[int32, int32] = first
    return second.get(1, 0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_returns_managed_list_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make_values() -> list[int32]:
    let values: list[int32] = [42]
    return values

fn main() -> int32:
    let values: list[int32] = make_values()
    return values.get(0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_returns_managed_map_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make_counts() -> map[string, int32]:
    let counts: map[string, int32] = {'answer': 42}
    return counts

fn main() -> int32:
    let counts: map[string, int32] = make_counts()
    return counts.get('answer', 0)
""",
    )

    assert result.returncode == 42, result.stderr

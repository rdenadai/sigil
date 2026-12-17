from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_narrows_source_junction_before_rhs_reassigns_it(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """let values: any[int32] = any(1, 2)

fn replace_values() -> int32:
    values := any(10)
    return 0

fn main() -> None:
    if values > replace_values():
        print(values)
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\nany(10)\n"


@E2E_SKIP
def test_native_compiler_dispatches_through_retyped_nested_variable(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

fn main() -> None:
    let inner: all[any[Counter, Counter]] = all(any(Counter(), Counter()))
    let outer: any[all[any[Counter]]] = any(inner)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_dispatches_through_narrowed_junction_alias(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

fn main() -> None:
    let inner: all[any[Counter, Counter]] = all(any(Counter(), Counter()))
    let narrowed: all[any[Counter]] = inner
    let outer: any[all[any[Counter]]] = any(narrowed)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_dispatches_through_narrowed_junction_parameter(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

fn wrap(value: all[any[Counter]]) -> any[all[any[Counter]]]:
    return any(value)

fn main() -> None:
    let inner: all[any[Counter, Counter]] = all(any(Counter(), Counter()))
    print(wrap(inner).current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_dispatches_through_narrowed_junction_return(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

fn narrow() -> all[any[Counter]]:
    let inner: all[any[Counter, Counter]] = all(any(Counter(), Counter()))
    return inner

fn main() -> None:
    let outer: any[all[any[Counter]]] = any(narrow())
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_dispatches_through_narrowed_junction_assignment(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

fn main() -> None:
    let wide: all[any[Counter, Counter]] = all(any(Counter(), Counter()))
    let narrow: all[any[Counter]] = all(any(Counter()))
    narrow := wide
    let outer: any[all[any[Counter]]] = any(narrow)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_filters_flat_junctions_in_if_branches(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, -2, 3)
    if values > 0:
        print(values)

    let requirements: all[int32] = all(1, -2, 3)
    if requirements > 0:
        print(requirements)
    else:
        print(requirements)
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 3)\nall(-2)\nany(1, -2, 3)\n"

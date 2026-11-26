"""Tuple snapshot coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_borrowed_complex_is_snapshotted_before_later_assignment(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let value = 1i
    let (before, _) = (value, value := 2i)
    print(before == 1i)
    print(value == 2i)
""",
        "true\ntrue\n",
    )


def test_module_destructured_constant_uses_pre_mutation_operand(tmp_path):
    run_asan(
        tmp_path,
        """let source = 1
const (size,) = (source + source++,)
fn main() -> None:
    print(size)
    print(source)
""",
        "2\n2\n",
    )


def test_variadic_complex_tuple_preserves_values(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let value: tuple[complex, ...] = (1i, 2i)
    let (first, ...tail) = value
    print(first == 1i)
""",
        "true\n",
    )


def test_variadic_complex_tuple_snapshots_before_reassignment(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let value = 1i
    let values: tuple[complex, ...] = (value, value := 2i)
    let (first, ...tail) = values
    print(first == 1i)
""",
        "true\n",
    )

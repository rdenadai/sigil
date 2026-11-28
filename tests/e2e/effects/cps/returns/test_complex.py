"""Reject complex pointers that cannot survive continuation cloning."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_complex_operation_is_rejected_before_cloning(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...

fn choose() -> complex & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let value: complex = handle choose():
        effect Choice.pick():
            let first: complex = resume complex(2.0, 3.0)
            let second: complex = resume complex(4.0, 5.0)
            return first
    print(value)
""",
    )
    assert result.returncode != 0
    assert "Continuation lowering is required for effectful function 'choose'" in result.stderr
    assert not (tmp_path / "build/program.o").exists()


def test_option_complex_operation_is_rejected_before_cloning(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[complex]:
        ...

fn choose() -> Option[complex] & {Choice}:
    let picked: Option[complex] = perform Choice.pick()
    return picked

fn main() -> None:
    let value: Option[complex] = handle choose():
        effect Choice.pick() => resume complex(2.0, 3.0)
    print('ok')
""",
    )
    assert result.returncode != 0
    assert "Continuation lowering is required for effectful function 'choose'" in result.stderr
    assert not (tmp_path / "build/program.o").exists()

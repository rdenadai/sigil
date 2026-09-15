from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_compiler_does_not_release_uninitialized_branch_local(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    if false:
        let values: list[int32] = [42]
        return values.get(0)
    else:
        return 42
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_releases_fallthrough_branch_local(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    if true:
        let values: list[int32] = [42]
    return 42
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_does_not_release_untaken_branch_closure(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    if false:
        let offset: int32 = 1
        let adjust: Callable[int32, int32] = lambda value: int32 -> int32 => value + offset
        return adjust(41)
    else:
        return 42
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_handles_nested_managed_branches(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    if true:
        if true:
            let values: list[int32] = [42]
            return values.get(0)
        return 0
    return 0
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_releases_taken_branch_closure(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    if true:
        let offset: int32 = 1
        let adjust: Callable[int32, int32] = lambda value: int32 -> int32 => value + offset
        let _ignored: int32 = adjust(40)
    return 42
""",
    )

    assert result.returncode == 42, result.stderr

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_import_alias_updates_the_original_storage(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text("export let count: int32 = 1\n", encoding="utf-8")
    result = run_program(
        tmp_path,
        """import state
from state import count as total

fn main() -> None:
    total += 2
    print(state.count)
    state.count := 4
    print(total++)
    print(state.count)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n4\n5\n"


@pytest.mark.parametrize("write", ["total += 2", "total++", "state.count := 4"])
def test_import_alias_cannot_modify_a_constant(tmp_path: Path, write: str) -> None:
    (tmp_path / "state.sl").write_text("export const count: int32 = 1\n", encoding="utf-8")
    result = run_program(
        tmp_path,
        f"import state\nfrom state import count as total\nfn main() -> None:\n    {write}\n",
        capture_native_output=True,
    )
    assert result.returncode != 0
    assert "E0366" in result.stderr


def test_module_callable_distributes_arguments(tmp_path: Path) -> None:
    (tmp_path / "steps.sl").write_text(
        "export let step = lambda value: int32 -> int32 => value + 1\n", encoding="utf-8"
    )
    result = run_program(
        tmp_path,
        "import steps\nfn main() -> None:\n    print(steps.step(any(1, 2)))\n",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2, 3)\n"


def test_imported_literals_keep_distinct_private_helpers(tmp_path: Path) -> None:
    for unit, delta in (("first", 1), ("second", 9)):
        (tmp_path / f"{unit}.sl").write_text(
            f"fn adjust(n: int32) -> int32:\n    return n + {delta}\nexport literal m: int32 = adjust($value)\n",
            encoding="utf-8",
        )
    result = run_program(
        tmp_path,
        "from first import m as a\nfrom second import m as b\nfn main() -> None:\n    print(2a)\n    print(2b)\n",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n11\n"

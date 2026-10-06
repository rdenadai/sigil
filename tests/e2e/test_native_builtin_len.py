from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


# Coverage: docs/examples/01-basics/08-builtins-and-casts.sl
def test_len_evaluates_and_releases_temporary_array_argument(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn next_value() -> int32:
    print('evaluated')
    return 7

fn main() -> None:
    print(len(![next_value()]))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "evaluated\n1\n"
    ir_text = (tmp_path / "build" / "program.ll").read_text()
    assert re.search(r'call void @"?sigil_array_release"?\(', ir_text)


# Coverage: docs/examples/01-basics/08-builtins-and-casts.sl
def test_len_does_not_release_borrowed_array_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: array[int32, 1] = ![7]
    print(len(values))
    print(values.get(0))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n7\n"
    ir_text = (tmp_path / "build" / "program.ll").read_text()
    assert len(re.findall(r'call void @"?sigil_array_release"?\(', ir_text)) == 1


# Coverage: docs/examples/01-basics/08-builtins-and-casts.sl
def test_len_releases_temporary_list_and_string_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    print(len([1]))
    print(len('abc'))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n3\n"
    ir_text = (tmp_path / "build" / "program.ll").read_text()
    assert re.search(r'call void @"?sigil_list_release"?\(', ir_text)
    assert re.search(r'call void @"?sigil_string_release"?\(', ir_text)

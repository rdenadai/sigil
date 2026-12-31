"""A refinement cast in a pure function keeps the proof of the list that the function changes."""

import json
from pathlib import Path
import subprocess

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_refinement_cast_beside_a_local_list_change_is_pure(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """export type Name = string where value.len() > 0
export pure fn label(name: Name) -> Name:
    let found = extended(name)
    return Name(`{name}{found.len()}`)
export pure fn empty(name: Name) -> list[byte]:
    let found: list[byte] = []
    return found
pure fn extended(name: Name) -> list[byte]:
    let data = empty(name)
    data.append(b'a')
    return data
fn main() -> None:
    print(label(Name('x')))
""",
        encoding="utf-8",
    )
    check = subprocess.run(
        [native_codegen, "check", "--format=json", source], text=True, capture_output=True, check=False
    )
    assert json.loads(check.stdout)["diagnostics"] == []
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (0, "x1\n", "")

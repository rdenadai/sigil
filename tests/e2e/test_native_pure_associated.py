"""An omitted associated type is projected from the bound receiver at the call."""

import os
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("kind", ["Num", "Src"])
def test_implicit_associated_text_follows_the_originating_parameter(tmp_path: Path, kind: str) -> None:
    source = f"""let seen: list[int64] = []
class Loud:
    pub fn to_string(self) -> string:
        seen.append(1)
        return 'effect'
class Src:
    pub fn first(self) -> Loud:
        return Loud()
class Num:
    pub fn first(self) -> int32:
        return 1
protocol Source:
    type Item
    fn first(self) -> Item
pure fn show[S: Source](right: S) -> string:
    return `{{right.first()}}`
pure fn forward[U: Source](value: U) -> string:
    return show(value)
fn main() -> None:
    print(forward({kind}()))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if kind == "Src":
        assert result.returncode != 0
        assert "E0393" in result.stderr
    elif os.environ.get("SIGIL_STANDALONE_E2E"):
        assert result.returncode == 0, result.stderr
        assert result.stdout == "1\n"
    else:
        # The bootstrap analyzer accepts this valid specialization but its
        # LLVM backend still sees the unresolved associated name.
        assert result.returncode != 0
        assert "Unsupported LLVM type: Item" in result.stderr

"""Witness purity uses the module that defines the concrete implementation."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("generic", [False, True])
@pytest.mark.parametrize("noisy", [False, True])
def test_imported_implementation_of_a_pure_protocol(tmp_path: Path, noisy: bool, generic: bool) -> None:
    body = "print(7)" if noisy else "let n = 7"
    (tmp_path / "items.sl").write_text(
        f"""export class Item:
    pub fn size(self) -> int32:
        {body}
        return 7
""",
        encoding="utf-8",
    )
    signature = "fn read[T: Sized](x: T)" if generic else "fn read(x: Sized)"
    source = f"""from items import Item
protocol Sized:
    pure fn size(self) -> int32
{signature} -> int32:
    return x.size()
fn main():
    print(read(Item()))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if noisy:
        assert result.returncode != 0
        assert "E0393" in result.stderr
        assert "'Item' does not fit 'Sized': 'Item.size' is not pure" in result.stderr
        assert "See items.sl:3" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "7\n"

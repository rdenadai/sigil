"""Primitive conversions through type aliases from imported modules."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
@pytest.mark.parametrize("prefix", ["", "types.", "bridge.types."])
def test_alias_cast_keeps_runtime_and_comptime_values(native_codegen: Path, tmp_path: Path, prefix: str) -> None:
    (tmp_path / "types.sl").write_text(
        "export type Count = int64\nexport type Flag = bool\nexport type Amount = float64\nexport type Letter = char\n"
    )
    (tmp_path / "bridge.sl").write_text("import types\nexport types\n")
    imports = {
        "": "from types import Count, Flag, Amount, Letter",
        "types.": "import types",
        "bridge.types.": "import bridge",
    }
    (tmp_path / "main.sl").write_text(
        f"""{imports[prefix]}
const TOTAL: int64 = comptime {prefix}Count('42')
const ENABLED: bool = comptime {prefix}Flag('FALSE')
const FRACTION: float64 = comptime {prefix}Amount('2.5')
const MARK: char = comptime {prefix}Letter('é')
fn main():
    print(TOTAL)
    print(ENABLED)
    print(FRACTION == 2.5)
    print(MARK)
    print({prefix}Count('42') == TOTAL)
    print({prefix}Flag('0') == ENABLED)
    print({prefix}Amount('2.5') == FRACTION)
    print({prefix}Letter('é') == MARK)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "42\nfalse\ntrue\né\ntrue\ntrue\ntrue\ntrue\n", "")

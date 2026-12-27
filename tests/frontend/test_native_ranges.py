"""Check stored ranges with the native code generator."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_preserves_stored_range_bounds_and_identity(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn reverse(stop: int32) -> range[int32]:
    return 4..=stop

fn main() -> None:
    let values = reverse(2)
    print(values == reverse(2))
    print(values == (4..2))
    print(values is reverse(2))
    print(values is values)
    print(2 in values)
    print(1 not in values)
    for value in values:
        print(value)
    let stepped = range(8, 1, -3)
    print(5 in stepped)
    print(2 in stepped)
    print(1 in stepped)
    let lower: int64 = -int64(9223372036854775807) - 1
    let upper: int64 = 9223372036854775807
    let wide = lower..=upper
    print(upper in wide)
    let last = upper..=upper
    for item in last:
        print(item)
    let missing: Option[range[int32]] = None
    let also_missing: Option[range[int32]] = None
    print(missing == also_missing)
    let lengths = {4..=2: 3}
    print(lengths.get(values, 0))
    print(hash(values) == hash(reverse(2)))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "true\nfalse\nfalse\ntrue\ntrue\ntrue\n4\n3\n2\ntrue\ntrue\nfalse\ntrue\n9223372036854775807\ntrue\n3\ntrue\n",
        "",
    )

"""Exercise concrete type binding in native compile-time evaluation."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_comptime_specializes_generic_calls_in_each_scope(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "helpers.sl").write_text(
        """export fn collect[T](value: T) -> list[T]:
    let items: list[T] = [value]
    return items

export fn first[T](value: T) -> T:
    return collect[T](value).get(0)
""",
        encoding="utf-8",
    )
    (tmp_path / "main.sl").write_text(
        """import helpers
from helpers import collect

fn main() -> None:
    print(comptime helpers.first[int64](22))
    print(comptime helpers.first[string]('sigil'))
    print(comptime collect[T=string]('generic').get(0))
    print(comptime collect(18).get(0))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "22\nsigil\ngeneric\n18\n", "")

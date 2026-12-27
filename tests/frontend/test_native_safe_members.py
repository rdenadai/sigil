"""Check ownership and short-circuit behavior of optional members."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_evaluates_only_present_safe_members(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """record Label:
    alias: Option[string]

fn index() -> int32:
    print('used index')
    return 0

fn present() -> Option[list[string]]:
    return ['ready']

fn tagged() -> Option[Label]:
    return Label { alias: 'alias' }

fn main():
    let absent: Option[Label] = None
    let no_items: Option[list[string]] = None
    print(no_items?.get(index()) ?? 'missing')
    print(present()?.get(index()) ?? 'missing')
    print(tagged()?.alias ?? 'missing')
    print(absent?.alias ?? 'missing')
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "missing\nused index\nready\nalias\nmissing\n",
        "",
    )

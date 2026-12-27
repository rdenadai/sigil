"""Check ownership and short-circuit behavior of optional members."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_safe_call_distinguishes_none_result_from_absent_receiver(
    native_codegen: Path, tmp_path: Path
) -> None:
    (tmp_path / "main.sl").write_text(
        """class Counter:
    pub value: int32 = 0
    fn add(self):
        self.value += 1

fn change(counter: Option[Counter]):
    let result = counter?.add()
    print(result is None)
    print(counter?.value ?? 0)

fn main():
    change(Counter())
    change(None)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "false\n1\ntrue\n0\n", "")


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


@pytest.mark.e2e
def test_native_codegen_dispatches_optional_class_members(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Base:
    pub alias: Option[string] = 'alias'
    pub fn combine(self, suffix: string) -> Option[string]:
        return None

class Label(Base):
    pub override fn combine(self, suffix: string) -> Option[string]:
        return `label-{suffix}`

fn suffix() -> string:
    print('used suffix')
    return 'selected'.upper()

fn present() -> Option[Base]:
    return Label()

fn main():
    let absent: Option[Base] = None
    print(absent?.combine(suffix()) ?? 'missing')
    print(present()?.combine(suffix()) ?? 'missing')
    let maybe = present()
    if maybe is not None:
        print(maybe?.alias ?? 'missing')
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "missing\nused suffix\nlabel-SELECTED\nalias\n",
        "",
    )

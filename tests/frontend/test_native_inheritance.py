"""Compare native class construction, dispatch and snapshots with the reference backend."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_constructs_inherited_fields_in_their_source_modules(
    native_codegen: Path, tmp_path: Path
) -> None:
    (tmp_path / "ancestor.sl").write_text(
        """fn suffix() -> string:
    print('base default')
    return ' :: '
export class Base:
    pub prefix: string
    pub space: string = suffix()
    pub fn new(prefix: string = 'base'):
        self.prefix = prefix
    pub fn label(self) -> string:
        return self.prefix
    pub fn describe(self) -> string:
        return ''.join([self.label(), self.space])
"""
    )
    (tmp_path / "main.sl").write_text(
        """from ancestor import Base

fn suffix() -> string:
    print('derived default')
    return '!'
class Derived(Base):
    pub end: string = suffix()
    pub fn new():
        super(prefix='derived')
    pub override fn label(self) -> string:
        return ''.join([super.label(), self.end])
fn show(value: Base) -> string:
    return value.describe()
fn main():
    let item = Derived()
    print(show(item))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "base default\nderived default\nderived! :: \n", "")


@pytest.mark.e2e
def test_native_codegen_snapshots_the_dynamic_class_behind_a_base(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol Named:
    fn label(self) -> string
abstract class Base:
    pub name: string
    pub fn new(name: string, suffix: string = '.'):
        self.name = ''.join([name, suffix])
    pub fn label(self) -> string:
        pass
class Middle(Base):
    pub override fn label(self) -> string:
        return self.name
class Derived(Middle):
    pub ending: string = '!'
    pub override fn label(self) -> string:
        return ''.join([super.label(), self.ending])
    pub fn to_string(self) -> string:
        return self.label()
fn freeze(item: Base) -> tuple[Base, int32]:
    return (item, 0)
fn show(item: Named) -> string:
    return item.label()
fn through_base(item: Base) -> string:
    return show(item)
fn formatted(item: Base) -> string:
    print(item.label())
    return string(item)
fn main():
    let item = Derived('entry')
    let saved = freeze(item)
    item.ending := '?'
    print(through_base(item))
    print(match saved:
        (frozen, _) => formatted(frozen)
    )
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "entry.?\nentry.!\nentry.!\n", "")

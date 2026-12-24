"""The default of a field can use the object that it is for, also when the class has no `new`."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# `User.make` has a `self` of its own, which the defaults of `Middle` must not take.
PROGRAM = """class Base[T]:
    pub items: list[T] = []
    pub first: Option[T]

    pub fn name(self, mark: string) -> string:
        return `base{mark}`

class Middle(Base[string]):
    pub title: string = `m{self.items.len()}`
    pub label: string = super.name('!')
    pub copy: list[string] = self.items

    pub override fn name(self, mark: string) -> string:
        return `middle{mark}`

    pub own: string = self.name('?')

class Leaf(Middle):
    pub size: int32

    fn new(size: int32):
        self.size = size
        self.items.append('x')

    pub override fn name(self, mark: string) -> string:
        return `leaf{mark}`

class User:
    pub text: string = 'user'

    pub fn make(self) -> string:
        let made = Middle()
        return `{made.title} {made.label} {made.own} {self.text}`

fn main() -> None:
    print(User().make())
    let leaf = Leaf(3)
    print(leaf.title)
    print(leaf.label)
    print(leaf.own)
    print(leaf.copy.len())
"""


def test_a_default_reads_the_object_and_calls_its_methods(tmp_path: Path) -> None:
    run_with_asan(tmp_path, PROGRAM, "m0 base! middle? user\nm0\nbase!\nleaf?\n1\n")


def test_a_default_after_one_that_performs_reads_the_object(tmp_path: Path) -> None:
    source = """effect Ask:
    fn ask() -> int32:
        ...

class Asked:
    pub first: int32 = perform Ask.ask()
    pub second: int32 = self.first + 1

fn main() -> None:
    let second = handle Asked().second:
        effect Ask.ask() => resume 4
    print(second)
"""
    run_with_asan(tmp_path, source, "5\n")

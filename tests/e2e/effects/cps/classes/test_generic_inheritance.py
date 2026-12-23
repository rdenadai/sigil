"""Effectful methods that a class inherits from a generic base."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_method_of_a_generic_base_performs_through_a_derived_class(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/11c-generic-abstract-classes.sl: a class fixes or forwards the base's type.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

class Box[T]:
    value: T
    fn new(value: T) -> Box[T]:
        self.value = value
        return self
    fn label(self) -> string & {Choice}:
        return perform Choice.pick()
    fn swap(self, value: T) -> T & {Choice}:
        print(perform Choice.pick())
        let old: T = self.value
        self.value := value
        return old

class Named[T](Box[T]):
    fn new(value: T) -> Named[T]:
        super(value)
        return self
    fn both(self, value: T) -> T & {Choice}:
        self.label()
        return self.swap(value)

class Text(Box[string]):
    fn new(value: string) -> Text:
        super(value)
        return self
    fn show(self) -> string & {Choice}:
        return `{self.label()} {self.swap('new')}`

fn render(named: Named[string], text: Text) -> string & {Choice}:
    return `{named.label()} {named.both('next')} {named.swap('end')} {text.show()} {text.swap('')}`

fn swap[T](named: Named[T], value: T) -> T & {Choice}:
    return named.swap(value)

fn main() -> None:
    let mark: string = input()
    let rendered: string = handle render(Named(`a{mark}`), Text(`b{mark}`)):
        effect Choice.pick() => resume `p{mark}`
    print(rendered)
    let number: Named[int32] = Named(3)
    let swapped: int32 = handle swap(number, 4):
        effect Choice.pick():
            resume 'one'
            return resume 'two'
    print(swapped)
    let aborted: string = handle Text(`c{mark}`).show():
        effect Choice.pick() => abort `aborted{mark}`
    print(aborted)
""",
        "p?\np?\np?\np?\np? a? next p? b? new\none\ntwo\n4\naborted?\n",
        input_data="?\n",
    )

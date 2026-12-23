"""Inheritance from generic classes, as in docs/examples/03-advanced/20-generics.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_an_inherited_generic_method_uses_self_as_its_base_class(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: `self` is a `Box[T]` in a method of `Box[T]`, also when a subclass runs it.
    run_with_asan(
        tmp_path,
        """class Box[T]:
    pub value: T

    fn new(value: T):
        self.value = value

    fn me(self) -> Box[T]:
        return self

    fn also(self) -> Self:
        return self

    fn opt(self) -> Option[Box[T]]:
        return self

    fn listed(self) -> list[Box[T]]:
        return [self]

    fn pair(self) -> tuple[Box[T], int32]:
        return (self, 1)

    fn loc(self) -> Box[T]:
        let b: Box[T] = self
        return b

    fn pick(self, other: Box[T], n: int32) -> Box[T]:
        return n == 0 ? self : other

    fn res(self) -> Result[Box[T], string]:
        return Ok(self)

    fn give(self) -> T:
        return take[T](self)

    fn name(self) -> string:
        return 'box'

fn take[T](b: Box[T]) -> T:
    return b.value

class Named[T](Box[T]):
    pub tag: string
    fn new(value: T, tag: string):
        super(value)
        self.tag = tag

    override fn name(self) -> string:
        return self.tag

class Fixed(Box[string]):
    fn new():
        super(`f{1}`)

    override fn name(self) -> string:
        return 'fixed'

fn main() -> None:
    let n = Named[int32](4, `t{1}`)
    print(`{n.me().value} {n.me().name()}`)
    print(`{n.also().value} {n.also().name()}`)
    print((n.opt() ?? n).name())
    for b in n.listed():
        print(b.name())
    let (p, k) = n.pair()
    print(`{p.name()} {k}`)
    print(n.loc().name())
    print(`{n.pick(Box[int32](9), 0).name()} {n.pick(Box[int32](9), 1).name()}`)
    match n.res():
        Ok(b) => print(b.name())
        Err(e) => print(e)
    print(n.give())
    print(n.me().me().name())
    let f = Fixed()
    print(`{f.me().value} {f.also().name()} {f.loc().name()} {f.give()}`)
    for b in f.listed():
        print(b.name())
""",
        "4 t1\n4 t1\nt1\nt1\nt1 1\nt1\nt1 box\nt1\n4\nt1\nf1 fixed fixed f1\nfixed\n",
    )


def test_an_inherited_generic_method_returns_self_from_a_task(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: the same for async methods and generators.
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask(q: string) -> int32:
        ...

class Box[T]:
    pub value: T

    fn new(value: T):
        self.value = value

    fn me(self) -> Box[T] & {Ask}:
        let n = perform Ask.ask('q')
        return self

    fn both(self, n: int32) -> Box[T] & {Ask}:
        let k = perform Ask.ask('q')
        let b: Box[T] = self
        return b.keep(b)

    fn keep(self, b: Box[T]) -> Box[T]:
        return b

    async fn later(self) -> Box[T]:
        return self

    fn each(self) -> Iterator[Box[T]]:
        yield self
        yield self

    fn name(self) -> string:
        return 'box'

class Named[T](Box[T]):
    fn new(value: T):
        super(value)

    override fn name(self) -> string:
        return 'named'

fn show(n: Named[string]) -> Result[None, PipelineError]:
    for x in n.each():
        print(x.name())
    return Ok(None)

async fn main() -> None:
    let n = Named[string](`a{1}`)
    let l = await n.later()
    print(`{l.value} {l.name()}`)
    let done = show(n)
""",
        "a1 named\nnamed\nnamed\n",
    )

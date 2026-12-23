"""Methods that call, and construct through, members declared later in their class."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, require_libuv, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_methods_call_later_methods(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/11-classes.sl
    result = run_program(
        tmp_path,
        """class Holder:
    n: int64

    fn new(n: int64):
        self.n = n
        print(`new {self.size()} {self.implicit(1)} {Holder.four()}`)

    fn size() -> int64:
        return self.count() + 1

    fn even(self, left: int32) -> bool:
        if left == 0:
            return true
        return self.odd(left - 1)

    fn odd(self, left: int32) -> bool:
        if left == 0:
            return false
        return self.even(left - 1)

    fn implicit(extra: int64) -> int64:
        return self.n + extra

    static fn four() -> int32:
        return Holder.twice(2)

    static fn twice(value: int32) -> int32:
        return value * 2

    fn text(self) -> string:
        return self.same('text')

    fn same[T](self, value: T) -> T:
        return value

    fn count(self) -> int64:
        return self.n

fn main() -> None:
    let holder = Holder(3)
    print(holder.even(10))
    print(holder.odd(10))
    print(holder.text())
""",
    )

    assert result.stderr == ""
    assert result.stdout.splitlines() == ["new 4 4 4", "true", "false", "text"]


def test_inherited_and_overriding_methods_call_later_methods(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """abstract class Base:
    fn run(self) -> string:
        return `<{self.name()}>`

    fn name(self) -> string:
        pass

class Mid(Base):
    fn go(self) -> string:
        return `{self.run()} {self.later()}`

    override fn name(self) -> string:
        return `mid {self.later()}`

    fn later(self) -> string:
        return 'later'

class Side(Mid):
    fn extra(self) -> string:
        return self.name()

    override fn name(self) -> string:
        return `side {super.name()}`

class Other(Mid):
    fn other(self) -> string:
        return self.later()

class Both(Side, Other):
    fn every(self) -> string:
        return `{self.go()} {self.extra()} {self.other()} {self.tail()}`

    fn tail(self) -> string:
        return 'tail'

fn main() -> None:
    print(Mid().go())
    print(Both().every())
""",
    )

    assert result.stderr == ""
    assert result.stdout.splitlines() == ["<mid later> later", "<side mid later> later side mid later later tail"]


def test_every_specialization_calls_later_methods(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box[T]:
    value: T

    fn new(value: T):
        self.value = value

    fn both(self) -> list[T]:
        return [self.get(), self.same(self.value)]

    fn same(self, value: T) -> T:
        return value

    fn get(self) -> T:
        return self.value

class Named[T](Box[T]):
    fn new(value: T):
        super(value)

    fn first(self) -> T:
        return self.second()

    fn second(self) -> T:
        return self.get()

fn main() -> None:
    print(Box[int32](4).both())
    print(Box[string]('a').both())
    print(Named[string]('n').first())
    print(Named[float64](1.5).first())
""",
    )

    assert result.stderr == ""
    assert result.stdout.splitlines() == ["[4, 4]", "[a, a]", "n", "1.5"]


def test_effectful_methods_perform_through_later_methods(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl
    result = run_program(
        tmp_path,
        """effect Ask:
    fn ask() -> int32:
        ...

class Asker:
    fn outer(self) -> int32 & {Ask}:
        return self.inner() + self.inner()

    fn handled(self) -> int32:
        return handle self.inner():
            effect Ask.ask():
                return resume(5)

    fn inner(self) -> int32 & {Ask}:
        let answer = perform Ask.ask()
        return answer + 1

fn main() -> None:
    let asker = Asker()
    let total = handle asker.outer():
        effect Ask.ask():
            return resume(20)
    print(total)
    print(asker.handled())
""",
    )

    assert result.stderr == ""
    assert result.stdout.splitlines() == ["42", "6"]


def test_async_and_generator_methods_use_later_methods(tmp_path: Path) -> None:
    # docs/examples/04-expert/21b-generators.sl
    require_libuv()
    result = run_program(
        tmp_path,
        """class Work:
    n: int32

    fn new(n: int32):
        self.n = n

    async fn total(self) -> int32:
        let first = await self.part(1)
        return first + await self.part(2)

    async fn part(self, left: int32) -> int32:
        if left == 0:
            return self.n
        return await self.part(left - 1)

    fn items(self) -> Iterator[int32]:
        yield self.n
        yield from self.more()

    fn more(self) -> Iterator[int32]:
        yield 10

async fn main() -> None:
    let work = Work(3)
    print(await work.total())
    match to_list(work.items()):
        Ok(values) => print(values)
        Err(_) => print('error')
""",
    )

    assert result.stderr == ""
    assert result.stdout.splitlines() == ["6", "[3, 10]"]


def test_a_method_constructs_its_class_before_the_constructor(tmp_path: Path) -> None:
    """The method once skipped the constructor, because `new` did not exist yet."""
    run_with_asan(
        tmp_path,
        """class Node:
    name: string

    fn copy(self) -> Node:
        return Node(`{self.name}!`)

    fn new(name: string):
        self.name = name

class Counted:
    fn again(self) -> Counted:
        return Counted()

    fn new():
        print('new')

fn main() -> None:
    Counted().again()
    print(Node('a').copy().copy().name)
""",
        "new\nnew\na!!\n",
    )

"""Functions and methods that use classes and members declared after them."""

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


def test_code_builds_and_calls_a_later_class(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn size_of_later() -> int64:
    let later = Later('a', 2)
    return later.size() + later.n

class First:
    held: Later = Later('field', 1)

    fn text(self) -> string:
        let later = Later('m', 5)
        return `{later} {self.held} {later.name} {Later.label()}`

class Mid(Later):
    fn new():
        super('mid', 9)

    override fn describe(self) -> string:
        return `mid {super.describe()} {self.name}`

class Many[T](One[T]):
    fn new(value: T):
        super(value)

    fn twice(self) -> list[T]:
        return [self.get(), self.value]

class Later:
    pub name: string
    pub n: int64

    fn new(name: string, n: int64):
        self.name = name
        self.n = n

    fn size(self) -> int64:
        return self.n * 2

    fn back(self) -> string:
        return First().text()

    fn describe(self) -> string:
        return 'later'

    static fn label() -> string:
        return 'label'

    fn to_string(self) -> string:
        return `later {self.n}`

class One[T]:
    value: T

    fn new(value: T):
        self.value = value

    fn get(self) -> T:
        return self.value

fn main() -> None:
    print(size_of_later())
    print(Later('q', 1).back())
    print(Mid().describe())
    print(Many[string]('z').twice())
    print(Many[int32](4).twice())
""",
        "6\nlater 5 later 1 m label\nmid later mid\n[z, z]\n[4, 4]\n",
    )


def test_effects_pass_through_a_later_class(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl
    result = run_program(
        tmp_path,
        """effect Ask:
    fn ask() -> int32:
        ...

class First:
    fn call(self) -> int32 & {Ask}:
        return Asker().ask() + 1

    fn construct(self) -> int32 & {Ask}:
        let built = Built(2)
        return built.n

    fn default(self) -> int32 & {Ask}:
        let built = Default()
        return built.n

class Asker:
    fn ask(self) -> int32 & {Ask}:
        return perform Ask.ask()

class Built:
    pub n: int32

    fn new(n: int32) -> Built & {Ask}:
        let more = perform Ask.ask()
        self.n = n + more
        return self

class Default:
    pub n: int32 = perform Ask.ask()

fn main() -> None:
    let first = First()
    let called = handle first.call():
        effect Ask.ask() => resume 40
    let constructed = handle first.construct():
        effect Ask.ask() => resume 40
    let defaulted = handle first.default():
        effect Ask.ask() => resume 40
    print(`{called} {constructed} {defaulted}`)
""",
    )

    assert result.stderr == ""
    assert result.stdout == "41 42 40\n"


def test_async_and_generator_methods_use_a_later_class(tmp_path: Path) -> None:
    # docs/examples/04-expert/21b-generators.sl
    require_libuv()
    result = run_program(
        tmp_path,
        """class Runner:
    async fn go(self) -> int32:
        let work = Work(2)
        return await work.part()

    fn items(self) -> Iterator[int32]:
        yield from Work(4).items()

class Work:
    n: int32

    fn new(n: int32):
        self.n = n

    async fn part(self) -> int32:
        return self.n

    fn items(self) -> Iterator[int32]:
        yield self.n

async fn main() -> None:
    print(await Runner().go())
    match to_list(Runner().items()):
        Ok(values) => print(values)
        Err(_) => print('error')
""",
    )

    assert result.stderr == ""
    assert result.stdout.splitlines() == ["2", "[4]"]


def test_a_program_analyzed_twice_runs(tmp_path: Path) -> None:
    """The loop hides that `later` reads input until its body is analyzed, so the module is analyzed again."""
    result = run_program(
        tmp_path,
        """fn first() -> string:
    return later([Reader('a'), Reader('b')])

class Loud(Reader):
    fn new():
        super('loud')

    override fn read(self) -> string:
        for item in [Reader('c')]:
            return `{self.tag}: {item.read()}`
        return ''

fn later(readers: list[Reader]) -> string:
    for item in readers:
        return item.read()
    return ''

class Reader:
    tag: string

    fn new(tag: string):
        self.tag = tag

    fn read(self) -> string:
        for item in [self]:
            return `{item.tag} {input()}`
        return ''

fn main() -> None:
    let small: int64 = 1
    print(`{first()} {small}`)
    print(Loud().read())
""",
        input_data="one\ntwo\n",
    )

    assert result.stderr == ""
    assert result.stdout.splitlines() == ["a one 1", "loud: c two"]


def test_code_uses_a_protocol_declared_after_it(tmp_path: Path) -> None:
    # docs/examples/03-advanced/16-protocols.sl
    run_with_asan(
        tmp_path,
        """class Tag:
    pub label: string

    fn new(label: string):
        self.label = label

    fn name(self) -> string:
        return `tag {self.label}`

class Shelf[T: Named]:
    pub inner: Named
    pub item: T

    fn new(inner: Named, item: T):
        self.inner = inner
        self.item = item

    fn show(self) -> string:
        return `{self.inner.name()}, {self.item.name()}`

fn build(shelf: Shelf[Tag]) -> Linked:
    print(shelf.show())
    return Link()

class Link:
    fn next(self) -> Named:
        return Tag('linked')

fn main() -> None:
    let link = build(Shelf(Tag('a'), Tag('b')))
    print(link.next().name())

protocol Linked:
    fn next(self) -> Named:
        ...

protocol Named:
    fn name(self) -> string:
        ...
""",
        "tag a, tag b\ntag linked\n",
    )

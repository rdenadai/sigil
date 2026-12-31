"""Native behavior of protocols that extend others, bounds with `&`, and static requirements."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import run_with_asan

# Coverage: docs/examples/03-advanced/16d-protocol-parents.sl

PERSON = """
protocol Named:
    fn name(self, mark: string = 'dflt') -> string
protocol Aged:
    age: int32
protocol Person(Named, Aged):
    fn greet(self) -> string
class Bob:
    pub age: int32 = 4
    text: string
    fn new(text: string):
        self.text = text
    pub fn name(self, mark: string = 'own') -> string:
        return `{self.text}/{mark}`
    pub fn greet(self) -> string:
        return `hi {self.text}`
fn make(text: string) -> Person:
    return Bob(`made {text}`)
"""


def test_child_value_becomes_its_parents(tmp_path: Path) -> None:
    source = (
        PERSON
        + """
class Holder:
    pub item: Named
    fn new(item: Named):
        self.item = item
fn show(item: Named) -> string:
    return item.name()
fn older(item: Aged) -> int32:
    item.age := item.age + 1
    return item.age
fn maybe() -> Option[Named]:
    return make('option')
fn result() -> Result[Named, string]:
    return Ok(make('result'))
fn main() -> None:
    let person = make('one')
    print(person.name())
    print(show(person))
    print(older(person))
    print(person.age)
    let named: Named = person
    print(named.name('two'))
    print(maybe()?.name() ?? '')
    match result():
        Ok(value) => print(value.name())
        Err(error) => print(error)
    let holder = Holder(make('field'))
    holder.item := make('field again')
    print(holder.item.name())
    let all_named: list[Named] = [person, make('three')]
    all_named.append(make('four'))
    print(all_named.get(2).name())
    print(person in all_named)
    let reader: Callable[Named, string] = lambda item => item.name('lambda')
    print(reader(person))
"""
    )
    run_with_asan(
        tmp_path,
        source,
        "made one/dflt\nmade one/dflt\n5\n5\nmade one/two\nmade option/dflt\nmade result/dflt\n"
        "made field again/dflt\nmade four/dflt\ntrue\nmade one/lambda\n",
    )


@pytest.mark.parametrize(
    ("declaration", "use", "expected"),
    [
        ("let held: list[Person] = [make('a'), make('b')]\n    let named: list[Named] = held", "named.get(1)", "b"),
        ("let held: map[string, Person] = {'k': make('c')}\n    let named: map[string, Named] = held", "named.get('k', make('x'))", "c"),
        ("let held: Option[Person] = make('d')\n    let named: Option[Named] = held", "(named ?? make('x'))", "d"),
        ("let held: tuple[Person, int32] = (make('e'), 1)\n    let named: tuple[Named, int32] = held", "first(named)", "e"),
        ("let held: Result[Person, string] = Ok(make('f'))\n    let named: Result[Named, string] = held", "opened(named)", "f"),
    ],
)  # fmt: skip
def test_holders_of_child_values_convert(tmp_path: Path, declaration: str, use: str, expected: str) -> None:
    source = (
        PERSON
        + f"""
fn first(pair: tuple[Named, int32]) -> Named:
    let (item, _) = pair
    return item
fn opened(value: Result[Named, string]) -> Named:
    let other: Named = make('x')
    return match value:
        Ok(item) => item
        Err(error) => other
fn main() -> None:
    {declaration}
    let item: Named = {use}
    print(item.name())
"""
    )
    run_with_asan(tmp_path, source, f"made {expected}/dflt\n")


def test_none_of_a_child_option_becomes_none_of_the_parent(tmp_path: Path) -> None:
    source = (
        PERSON
        + """
fn main() -> None:
    let person: Option[Person] = None
    let named: Option[Named] = person
    print(named?.name() ?? 'nobody')
"""
    )
    run_with_asan(tmp_path, source, "nobody\n")


def test_records_conform_to_child_and_parents(tmp_path: Path) -> None:
    source = """
protocol HasX:
    x: string
protocol HasXY(HasX):
    y: int32
record Point:
    x: string
    y: int32
fn read(value: HasX) -> string:
    return value.x
fn both[T: HasXY](value: T) -> string:
    return `{read(value)} {value.y}`
fn main() -> None:
    let text = `left {1}`
    let value: HasXY = Point { x: text, y: 2 }
    let parent: HasX = value
    print(read(value))
    print(parent == parent)
    print(value == value)
    print(both(Point { x: text, y: 3 }))
"""
    run_with_asan(tmp_path, source, "left 1\ntrue\ntrue\nleft 1 3\n")


def test_generic_parents_and_inherited_classes(tmp_path: Path) -> None:
    source = """
protocol Source[T]:
    fn get(self) -> T
protocol Named:
    fn name(self) -> string
protocol NamedSource[T](Source[T], Named):
    pass
class Base[T]:
    held: T
    fn new(held: T):
        self.held = held
    pub fn get(self) -> T:
        return self.held
class Child[T](Base[T]):
    fn new(held: T):
        super(held)
    pub fn name(self) -> string:
        return 'child'
class Last(Child[string]):
    fn new():
        super(`last {1}`)
    pub override fn name(self) -> string:
        return 'last'
fn through(item: NamedSource[string]) -> string:
    let source: Source[string] = item
    let named: Named = item
    return `{source.get()} {named.name()}`
fn bounded[X: Source[string] & Named](item: X) -> string:
    let named: Named = item
    return `{item.get()} {named.name()}`
fn first[T, S: Source[T]](source: S, other: T) -> T:
    return source.get()
fn main() -> None:
    print(through(Child(`a {2}`)))
    print(through(Last()))
    print(bounded(Last()))
    let child: Child[string] = Last()
    print(bounded(child))
    print(first(Child(7), 1))
"""
    run_with_asan(tmp_path, source, "a 2 child\nlast 1 last\nlast 1 last\nlast 1 last\n7\n")


def test_static_requirement_calls_the_method_of_the_type(tmp_path: Path) -> None:
    source = """
protocol Default:
    static fn default() -> Self
    static fn many(count: int32, extra: string = 'x') -> list[Self]
protocol Shown(Default):
    fn show(self) -> string
class Item:
    text: string
    fn new(text: string):
        self.text = text
    pub static fn default() -> Item:
        return Item(`item {0}`)
    pub static fn many(count: int32, extra: string = 'y') -> list[Item]:
        return [Item(`{count}`), Item(extra)]
    pub fn show(self) -> string:
        return self.text
class Sub(Item):
    pub fn more(self) -> string:
        return 'more'
fn made[T: Shown]() -> string:
    let build: Callable[T] = lambda => T.default()
    return build().show()
fn all_of[T: Shown & Default](first: T) -> string:
    let text = first.show()
    for item in T.many(5):
        text := `{text},{item.show()}`
    return text
class Pool[T: Default]:
    pub items: list[T] = []
    pub fn fill(self) -> T:
        self.items.append(T.default())
        return self.items.get(0)
fn main() -> None:
    print(made[Item]())
    print(all_of(Item('start')))
    print(Pool[Item]().fill().show())
    let default = Item.default()
    print(default.show())
"""
    run_with_asan(tmp_path, source, "item 0\nstart,5,x\nitem 0\nitem 0\n")


def test_static_requirement_in_async_and_effectful_functions(tmp_path: Path) -> None:
    source = """
effect Log:
    fn log(text: string) -> None:
        ...
protocol Loaded:
    static async fn load(text: string) -> Self
    static fn plain(text: string) -> Self
    fn text(self) -> string
class Page:
    held: string
    fn new(held: string):
        self.held = held
    pub static async fn load(text: string) -> Page:
        return Page(`loaded {text}`)
    pub static fn plain(text: string) -> Page:
        return Page(`plain {text}`)
    pub fn text(self) -> string:
        return self.held
async fn load[T: Loaded](text: string) -> string:
    let page = await T.load(text)
    return page.text()
fn logged[T: Loaded]() -> string & {Log}:
    let first = T.plain('a')
    perform Log.log(first.text())
    let second = T.plain('b')
    perform Log.log(second.text())
    return `{first.text()} {second.text()}`
async fn main() -> None:
    print(await load[Page]('x'))
    let text = handle logged[Page]():
        effect Log.log(line):
            print(line)
            return resume None
    print(text)
"""
    run_with_asan(tmp_path, source, "loaded x\nplain a\nplain b\nplain a plain b\n")


SHAPES = """
export protocol Named:
    fn name(self) -> string
export protocol Person(Named):
    fn greet(self) -> string
export protocol Default:
    static fn default() -> Self
export protocol Same:
    fn same(self, other: Self) -> bool
export class Bob:
    text: string = `bob {1}`
    pub fn name(self) -> string:
        return self.text
    pub fn greet(self) -> string:
        return 'hi'
    pub static fn default() -> Bob:
        return Bob()
    pub fn same(self, other: Bob) -> bool:
        return self.text == other.text
export fn show(item: Named) -> string:
    return item.name()
export fn both[T: Person & Default](item: T) -> string:
    let named: Named = item
    return `{item.greet()} {named.name()} {T.default().name()}`
export fn first[S: Source[string]](source: S) -> string:
    return source.get()
export protocol Source[T]:
    fn get(self) -> T
export fn same_as_new(value: Same) -> bool:
    let other: Same = Bob()
    return value.same(other)
"""


def test_parents_and_bounds_across_modules(tmp_path: Path) -> None:
    (tmp_path / "shapes.sl").write_text(SHAPES)
    source = """
import shapes
from shapes import Bob, Default, Named, Person, Same, both, first, same_as_new, show
class Near:
    pub fn name(self) -> string:
        return `near {2}`
    pub fn greet(self) -> string:
        return 'yo'
    pub static fn default() -> Near:
        return Near()
    pub fn shout(self) -> string:
        return 'HEY'
    pub fn get(self) -> string:
        return `got {3}`
protocol Loud(shapes.Person):
    fn shout(self) -> string
fn made[T: Default & Named]() -> string:
    return T.default().name()
fn main() -> None:
    let person: Person = Bob()
    print(show(person))
    let loud: Loud = Near()
    print(show(loud))
    let seen: Person = loud
    print(seen.greet())
    print(both(Near()))
    print(both(Bob()))
    print(made[Bob]())
    print(made[Near]())
    print(first(Near()))
"""
    run_with_asan(tmp_path, source, "bob 1\nnear 2\nyo\nyo near 2 near 2\nhi bob 1 bob 1\nbob 1\nnear 2\ngot 3\n")


def test_self_argument_from_another_module(tmp_path: Path) -> None:
    """Each module had a witness of its own, so the check for one class failed between two modules."""
    (tmp_path / "shapes.sl").write_text(SHAPES)
    source = """
from shapes import Bob, Same, same_as_new
fn main() -> None:
    let value: Same = Bob()
    print(same_as_new(value))
"""
    run_with_asan(tmp_path, source, "true\n")


def test_generic_class_with_another_type_argument(tmp_path: Path) -> None:
    """A witness for `Source[string]` was also written for `Held[int32]`, which does not conform to it."""
    source = """
protocol Source[T]:
    fn get(self) -> T
class Held[T]:
    item: T
    fn new(item: T):
        self.item = item
    pub fn get(self) -> T:
        return self.item
fn read(source: Source[string]) -> string:
    return source.get()
fn main() -> None:
    print(read(Held(`a {1}`)))
    print(Held(3).get())
"""
    run_with_asan(tmp_path, source, "a 1\n3\n")


def test_option_and_result_of_a_class_convert_to_a_protocol(tmp_path: Path) -> None:
    source = (
        PERSON
        + """
class Tag[T]:
    held: T
    fn new(held: T):
        self.held = held
    pub fn name(self, mark: string = 'x') -> string:
        return 'tag'
fn found() -> Result[Bob, string]:
    return Ok(Bob('result'))
fn main() -> None:
    let bob: Option[Bob] = Bob(`bob {1}`)
    let named: Option[Named] = bob
    print(named?.name() ?? 'nobody')
    print(bob?.greet() ?? 'nobody')
    let missing: Option[Bob] = None
    let nobody: Option[Named] = missing
    print(nobody?.name() ?? 'nobody')
    let tag: Option[Tag[int32]] = Tag(3)
    let tagged: Option[Named] = tag
    print(tagged?.name() ?? 'nobody')
    let result: Result[Named, string] = found()
    match result:
        Ok(value) => print(value.name())
        Err(error) => print(error)
"""
    )
    run_with_asan(tmp_path, source, "bob 1/dflt\nhi bob 1\nnobody\ntag\nresult/dflt\n")


def test_protocol_inheriting_stringable_keeps_the_default_class_text(tmp_path: Path) -> None:
    source = """
    protocol Texty(Stringable):
        fn to_string(self) -> string
    protocol Label(Texty):
        ...
    class Box:
        pub n: int32 = 1
    fn text(value: Label) -> string:
        return value.to_string()
    fn render[T: Texty](value: T) -> string:
        return string(value)
    fn main():
        let box = Box()
        print(text(box) == string(box))
        print(render(box) == string(box))
    """
    run_with_asan(tmp_path, source, "true\ntrue\n")

"""A field, a parameter or an operation can have the type None, also when a call that returns nothing gives its value.

Coverage: docs/examples/03-advanced/15-records.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

SAID = """fn said(x: string) -> None:
    print(x)
"""


def test_the_fields_of_records_variants_and_classes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        SAID
        + """
record Pair[T]:
    first: T
    second: int64

record Plain:
    empty: None
    name: string = 'n'
    given: None = said('default')

enum Event:
    Sent { answer: None, name: string }
    Only { answer: None }

enum Held[T]:
    Has { value: T }
    Nothing

class Keeper:
    pub kept: None
    pub name: string
    pub ready: None = said('ready')

    fn new(kept: None, name: string):
        self.kept = kept
        self.name = name

    fn get(self) -> None:
        return self.kept

fn main() -> None:
    let pair = Pair { first: said('a'), second: 1 }
    print(pair)
    print(Pair { ...pair, first: said('b') } == pair)
    let plain = Plain { empty: said('c'), given: None }
    let other = Plain { empty: None }
    print(`{plain} {plain == other}`)
    let counts = {plain: 1}
    print(`{counts} {counts.get(plain)} {hash(plain) == hash(clone(plain))}`)
    let Plain { empty, name, given } = plain
    print(`{(empty, name, given)}`)
    let sent = Event.Sent { answer: said('d'), name: 'e' }
    print((sent, Event.Only { answer: None }, Held.Has { value: said('f') }))
    match sent:
        Event.Sent { answer, name } => print(name)
        _ => print('other')
    let held: Option[Pair[None]] = pair
    print(held?.first)
    let keeper = Keeper(said('g'), 'h')
    keeper.kept := said('i')
    print(`{keeper.name} {keeper.kept == None} {keeper.get() == None}`)
""",
        "a\nPair { first: None, second: 1 }\nb\ntrue\nc\ndefault\nPlain { empty: None, name: n, given: None } true\n"
        "{Plain { empty: None, name: n, given: None }: 1} 1 true\n(None, n, None)\nd\nf\n"
        "(Sent { answer: None, name: e }, Only { answer: None }, Has { value: None })\ne\nNone\ng\nready\ni\nh true true\n",
    )


def test_a_generic_class_its_subclass_and_a_method_with_none(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        SAID
        + """
@derive(Equatable)
class Box[T]:
    pub value: T
    pub last: Option[T] = None
    pub every: list[T] = []

    fn new(value: T):
        self.value = value

    fn put(self, value: T) -> T:
        let old = self.value
        self.value := value
        self.last := value
        self.every.append(value)
        return old

class Named(Box[None]):
    pub name: string

    fn new(name: string, value: None = said('default')):
        super(value)
        self.name = name

fn main() -> None:
    let box = Box(said('a'))
    print(box.put(said('b')) == None)
    print(`{box.last} {box.every} {box == box}`)
    let named = Named('n')
    named.put(said('c'))
    print(`{named.name} {named.value == None} {named.every}`)
    let again = Named('m', value=said('d'))
    print(again.value == None)
""",
        "a\nb\ntrue\nNone [None] true\ndefault\nc\nn true [None]\nd\ntrue\n",
    )


def test_tasks_and_an_object_that_new_makes_with_an_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        SAID
        + """
effect Ask:
    fn tell(text: string) -> None:
        ...
    fn ask(text: string) -> int64:
        ...

record Pair[T]:
    first: T
    second: int64

class Keeper:
    pub kept: None = said('field')
    pub count: int64

    fn new(count: int64) -> None & {Ask}:
        self.kept := perform Ask.tell('new')
        self.count = perform Ask.ask('count') + count

class Plain:
    pub kept: None

    fn new(kept: None):
        self.kept = kept

fn work() -> int64 & {Ask}:
    let pair = Pair { first: perform Ask.tell('a'), second: perform Ask.ask('b') }
    let other = Pair { ...pair, first: perform Ask.tell('c') }
    print(`{pair} {pair == other}`)
    let keeper = Keeper(5)
    keeper.kept := perform Ask.tell('d')
    let plain = Plain(perform Ask.tell('e'))
    print(plain.kept == None)
    print((perform Ask.tell('f'), perform Ask.ask('g')))
    return keeper.count

async fn job(text: string) -> None:
    print(text)

async fn same[T](pair: Pair[T]) -> Pair[T]:
    await job('same')
    return pair

async fn main() -> None:
    print(await same(Pair { first: await job('job'), second: 2 }))
    let plain = Plain(await job('object'))
    plain.kept := await job('again')
    let count = handle work():
        effect Ask.tell(text) => resume print(text)
        effect Ask.ask(text) => resume 7
    print(count)
""",
        "job\nsame\nPair { first: None, second: 2 }\nobject\nagain\na\nc\nPair { first: None, second: 7 } true\nfield\n"
        "new\nd\ne\ntrue\nf\n(None, 7)\n12\n",
    )


def test_a_protocol_value_and_a_bound_with_a_none_field(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        SAID
        + """
protocol Holder:
    kept: None
    name: string

class Keeper:
    pub kept: None
    pub name: string

    fn new(kept: None, name: string):
        self.kept = kept
        self.name = name

record Plain:
    kept: None
    name: string

fn shown(holder: Holder) -> bool:
    print(holder.name)
    return holder.kept == None

fn kept_of[T: Holder](holder: T) -> None:
    return holder.kept

fn main() -> None:
    let keeper = Keeper(None, 'a')
    let holders: list[Holder] = [keeper, Plain { kept: None, name: 'b' }]
    for holder in holders:
        print(shown(holder))
    print(kept_of(keeper) == None)
    let one: Holder = keeper
    one.kept := said('c')
    print(any(one, one).kept == None)
""",
        "a\ntrue\nb\ntrue\ntrue\nc\nany(true, true)\n",
    )


def test_an_operation_with_a_none_parameter(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        SAID
        + """
effect Take:
    fn take(empty: None, name: string) -> string:
        ...
    fn only(empty: None) -> int64:
        ...

fn work() -> string & {Take}:
    let found = ''
    for index in 0..2:
        found := `{found}{perform Take.take(said('a'), 'b')}{perform Take.only(None)}`
    return found

fn main() -> None:
    let first = handle work():
        effect Take.take(empty, name) => resume name
        effect Take.only(empty) => resume 4
    print(first)
    let second = handle work():
        effect Take.take(empty, name):
            let rest: string = resume name
            return empty == None ? `<{rest}>` : rest
        effect Take.only(empty) => resume 5
    print(second)
""",
        "a\na\nb4b4\na\na\n<<b5b5>>\n",
    )


def test_a_field_of_the_objects_of_a_junction(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        SAID
        + """
class Keeper:
    pub kept: None
    pub maybe: Option[None] = None

    fn new(kept: None):
        self.kept = kept

class Owner:
    pub keeper: Keeper

    fn new(keeper: Keeper):
        self.keeper = keeper

fn main() -> None:
    let either = any(Keeper(None), Keeper(None))
    either.kept := said('a')
    either.maybe := said('b')
    print(either.kept == None)
    let nested = any(all(Keeper(None), Keeper(None)), Keeper(None))
    nested.kept := said('c')
    let owners = any(Owner(Keeper(None)), Owner(Keeper(None)))
    owners.keeper.kept := said('d')
    print(owners.keeper.kept == None)
""",
        "a\nb\nany(true, true)\nc\nd\nany(true, true)\n",
    )

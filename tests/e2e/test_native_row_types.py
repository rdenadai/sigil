"""Row types passed, stored, returned and compared as records behind anonymous protocols."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

# Coverage: docs/examples/03-advanced/16c-row-types.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_rows_hold_records_with_managed_fields_in_every_allowed_position(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Tag:
    label: string

record Item[T]:
    name: string
    value: T

record Person:
    name: string
    tags: list[string]
    owner: Tag
    age: int32 = 1

fn names(items: list[{ name: string, ... }]) -> string:
    let text: string = ''
    for item in items:
        text := `{text}{item.name},`
    return text

fn tagged(value: { owner: Tag, tags: list[string], ... }) -> string:
    return `{value.owner.label}:{len(value.tags)}`

fn first(items: list[{ name: string, ... }]) -> Option[{ name: string, ... }]:
    for item in items:
        return item
    return None

fn display(value: { name: string, ... }) -> string:
    return value.name

fn exact(value: { label: string }) -> string:
    return value.label

fn main() -> None:
    let person = Person { name: `Ana`, tags: [`a`, 'b'], owner: Tag { label: `t` } }
    let item = Item[int32] { name: 'box', value: 3 }
    print(names([person, item]))
    print(tagged(person))
    print(first([item, person])?.name ?? 'none')
    let maybe: Option[{ name: string, ... }] = person
    print(maybe?.name ?? 'none')
    let pair: tuple[{ name: string, ... }, int32] = (item, 1)
    let (named, count) = pair
    print(`{named.name}{count}`)
    let render: Callable[{ name: string, ... }, string] = display
    print(render(person))
    let lookup: map[string, { name: string, ... }] = {'p': person}
    print(lookup.get('p', item).name)
    let unique: set[{ name: string, ... }] = {person, person, item}
    print(len(unique))
    let fixed: array[{ name: string, ... }, 2] = ![person, item]
    for entry in fixed:
        print(entry.name)
    print(exact(Tag { label: `x` }))
""",
        "Ana,box,\nt:2\nbox\nAna\nbox1\nAna\nAna\n2\nAna\nbox\nx\n",
    )


def test_row_tails_return_the_callers_record_from_functions_and_methods(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Person:
    name: string
    email: string

class Shelf:
    pub count: int32 = 0
    fn label[R: row](self, item: { name: string, ...R }) -> { name: string, ...R }:
        self.count := self.count + 1
        return item

fn keep[R: row](value: { name: string, ...R }) -> { name: string, ...R }:
    print(value.name)
    return value

fn main() -> None:
    let person: Person = keep(Person { name: `Ana`, email: `a@x` })
    print(person.email)
    let shelf = Shelf()
    let back: Person = shelf.label(person)
    print(back.email)
    print(shelf.count)
    fn inner[R: row](value: { email: string, ...R }) -> { email: string, ...R }:
        return value
    print(inner(person).name)
""",
        "Ana\na@x\na@x\n1\nAna\n",
    )


def test_row_values_compare_by_record_type_and_content(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Person:
    name: string
    age: int32

record Pet:
    name: string

fn same(left: { name: string, ... }, right: { name: string, ... }) -> bool:
    return left == right

fn main() -> None:
    let ana = Person { name: `Ana`, age: 30 }
    print(same(ana, Person { name: 'Ana', age: 30 }))
    print(same(ana, Person { name: 'Ana', age: 31 }))
    print(same(ana, Pet { name: 'Ana' }))
    let a: { name: string, ... } = ana
    let b: { name: string, ... } = Pet { name: `Ana` }
    print(a != b)
""",
        "true\nfalse\nfalse\ntrue\n",
    )


def test_optional_records_convert_to_optional_rows_and_protocols(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """protocol Named:
    name: string

record Person:
    name: string
    age: int32

fn find(flag: bool) -> Option[Person]:
    if flag:
        return Person { name: `Bo`, age: 2 }
    return None

fn label(value: Option[{ name: string, ... }]) -> string:
    return value?.name ?? 'none'

fn main() -> None:
    let o: Option[Person] = Person { name: `Ana`, age: 1 }
    let r: Option[{ name: string, ... }] = o
    let n: Option[Named] = o
    let empty: Option[Person] = None
    let e: Option[Named] = empty
    print(r?.name ?? 'none')
    print(n?.name ?? 'none')
    print(e?.name ?? 'none')
    let f: Option[{ name: string, ... }] = find(true)
    print(f?.name ?? 'none')
    print(label(o))
    print(label(find(true)))
    print(label(find(false)))
    print(o?.name ?? 'none')
""",
        "Ana\nAna\nnone\nBo\nAna\nBo\nnone\nAna\n",
    )


def test_optional_records_widen_to_optional_protocols_in_returns_and_lists(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """protocol Named:
    name: string

record Person:
    name: string
    age: int32

fn widen(value: Option[Person]) -> Option[Named]:
    return value

fn main() -> None:
    let o: Option[Person] = Person { name: `Ana`, age: 1 }
    print(widen(o)?.name ?? 'none')
    let items: list[Option[Named]] = [o, None]
    print(len(items))
    print(o?.name ?? 'none')
""",
        "Ana\n2\nAna\n",
    )


def test_row_values_survive_multi_shot_resume_and_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Person:
    name: string
    age: int32

record Pet:
    name: string

class User:
    name: string = 'x'

protocol Named:
    name: string

effect Choice:
    fn pick() -> int32:
        ...

effect Stop:
    fn stop() -> int32:
        ...

fn greet(v: { name: string, ... }) -> int32:
    return int32(len(v.name))

fn keep[R: row](v: { name: string, ...R }) -> { name: string, ...R }:
    return v

fn choose(p: Person) -> int32 & {Choice}:
    let r: { name: string, ... } = p
    let n: int32 = perform Choice.pick()
    let items: list[{ name: string, ... }] = [p, r]
    let named: Named = p
    let q: Person = keep(p)
    return n + greet(p) + greet(r) + int32(len(items)) + q.age + int32(len(named.name))

fn guarded(p: Person) -> int32 & {Choice, Stop}:
    let r: { name: string, ... } = p
    let n: int32 = perform Choice.pick()
    let named: Named = p
    let s: int32 = perform Stop.stop()
    return n + greet(r) + int32(len(named.name)) + s

fn main() -> None:
    let p = Person { name: `Ana`, age: 1 }
    let total: int32 = handle choose(p):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(total)
    let stopped: int32 = handle guarded(p):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Stop.stop() => abort 7
    print(stopped)
    print(p.name)
""",
        "27\n7\nAna\n",
    )


def test_row_as_an_explicit_type_argument(tmp_path: Path) -> None:
    # docs/examples/03-advanced/16c-row-types.sl
    run_with_asan(
        tmp_path,
        """record User:
    name: string
    age: int32

class Box[T]:
    pub value: T

    fn new(value: T):
        self.value = value

    pub static fn of(value: T) -> Box[T]:
        return Box[T](value)

fn id[T](value: T) -> T:
    return value

fn main() -> None:
    let user = User { name: `Ana`, age: 3 }
    print(id[{ name: string, ... }](user).name)
    let same = id[{ age: int32, ... }]
    print(same(user).age)
    print(Box[{ name: string, ... }].of(user).value.name)
""",
        "Ana\n3\nAna\n",
    )

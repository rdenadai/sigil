"""`sort` with a key, `search` and `pop_first` of a list, for docs/examples/02-intermediate/08e-list-methods.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]

SOURCE = """\
@derive(Cloneable)
class Person:
    pub name: string
    pub age: int32

    fn new(name: string, age: int32):
        self.name = `{name}`
        self.age = age

    pub fn to_string(self) -> string:
        return `{self.name}-{self.age}`

class Version:
    pub major: int32

    fn new(major: int32):
        self.major = major

    pub fn compare(self, other: Version) -> int32:
        return self.major - other.major

fn age_of(person: Person) -> int32:
    return person.age

fn by_key[T, K: Comparable](items: list[T], by: Callable[T, K]) -> None:
    items.sort(by=by, descending=true)

fn main() -> None:
    let people = [Person('Ana', 30), Person('Bia', 25), Person('Caio', 30), Person('Davi', 25)]
    people.sort(by=lambda person => person.age)
    print(people)
    people.sort(by=lambda person => person.age, descending=true)
    print(people)
    people.sort(age_of)
    print(people)
    people.sort(by=lambda person => (person.age * -1, `{person.name}x`))
    print(people)
    people.sort(by=lambda person => Version(person.age))
    print(people)
    by_key(people, lambda person => person.name)
    print(people)
    let words = ['ccc', 'a', 'bb', 'dd']
    words.sort(descending=true)
    print(words)
    words.sort(lambda word => word.len(), true)
    print(words)
    let turn = 10
    let numbers = [12, 9, 10, 31]
    numbers.sort(by=lambda n => abs(n - turn))
    print(numbers)
    numbers.sort()
    print(`{numbers.search(10)} {numbers.search(11)} {numbers.search(31)} {numbers.search(9)}`)
    print([1, 1, 2, 2, 2, 3].search(2) == 2)
    let versions = [Version(1), Version(3), Version(3)]
    print(versions.search(Version(3)))
    versions.sort(descending=true)
    print(versions.get(0).major)
    print(words.pop_first())
    print(words)
    let empty: list[string] = []
    print(empty.pop_first())
    print(empty.search('a'))
    let flags = [true, false, true]
    flags.sort(by=lambda flag => flag ? 1 : 0)
    print(flags)
"""
EXPECTED = """\
[Bia-25, Davi-25, Ana-30, Caio-30]
[Ana-30, Caio-30, Bia-25, Davi-25]
[Bia-25, Davi-25, Ana-30, Caio-30]
[Ana-30, Caio-30, Bia-25, Davi-25]
[Bia-25, Davi-25, Ana-30, Caio-30]
[Davi-25, Caio-30, Bia-25, Ana-30]
[dd, ccc, bb, a]
[ccc, dd, bb, a]
[10, 9, 12, 31]
1 None 3 0
true
1
3
ccc
[dd, bb, a]
None
None
[false, true, true]
"""


def test_every_kind_of_key_and_element(tmp_path) -> None:
    run_asan(tmp_path, SOURCE, EXPECTED)


@pytest.mark.parametrize("change", ["items.append(1)", "items.sort()", "items.clear()"])
def test_the_key_cannot_change_the_list(tmp_path, change: str) -> None:
    source = f"""fn key(items: list[int32], item: int32) -> int32:
    {change}
    return item

fn main() -> None:
    let items = [3, 2, 1]
    items.sort(by=lambda item => key(items, item))
"""
    ran = run_program(tmp_path, source, capture_native_output=True)
    assert ran.returncode != 0
    assert "cannot change a list while a method of its elements runs" in ran.stderr


def test_a_key_is_computed_once_and_a_sort_is_a_change(tmp_path) -> None:
    source = """class Counter:
    pub calls: int32 = 0

    pub fn key(self, value: int32) -> int32:
        self.calls := self.calls + 1
        return value

fn change(items: list[int32]) -> Result[None, PipelineError]:
    for item in iter(items):
        items.sort(by=lambda value => value * -1)
    return Ok(None)

fn main() -> None:
    let counter = Counter()
    let items = [4, 1, 3, 2, 5]
    items.sort(by=lambda value => counter.key(value))
    print(`{items} {counter.calls}`)
    match change(items):
        Ok(_) => print('no error')
        Err(error) => print(error.message)
"""
    run_asan(tmp_path, source, "[1, 2, 3, 4, 5] 5\nsource mutated during iteration\n")

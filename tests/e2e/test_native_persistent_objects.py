"""Objects in persistent collections: one object in every version, and what tuples, protocols, and conversions do.

Coverage programs: docs/examples/02-intermediate/23-persistent-collections.sl and 08i-shared-objects.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]
IMPORT = "from std.collections import PersistentMap, PersistentSet, PersistentVector\n\n"
PERSON = """class Person:
    pub name: string

    fn new(name: string):
        self.name = name

"""


def test_every_version_holds_the_same_object(tmp_path: Path) -> None:
    source = """fn main() -> Result[None, PipelineError]:
    let ana = Person('ana')
    let vector = PersistentVector[Person]([ana])
    let grown = vector
    for i in range(1100):
        grown := grown.append(Person('other'))
    grown := grown.set(1, ana)
    print(`{vector.get(0) is ana} {grown.get(0) is ana} {grown.get(1) is ana} {grown.to_list().get(0) is ana}`)

    let people = PersistentMap[string, Person]({'ana': ana})
    let named = people
    let ages = PersistentMap[Person, int32]({ana: 31})
    let seen = PersistentSet[Person]({ana})
    for i in range(100):
        named := named.set(`p{i}`, Person('other'))
        ages := ages.set(Person('other'), i)
        seen := seen.add(Person('other'))
    ana.name := 'eva'
    print(`{people.get('ana', Person('')) is ana} {named.get('ana', Person('')).name} {named.to_map().get('ana', Person('')) is ana}`)
    print(`{ages.get(ana, 0)} {ages.contains(Person('eva'))} {seen.contains(ana)} {seen.remove(ana).contains(ana)}`)
    for entry in people.iter():
        print(entry.value is ana)
    for person in PersistentSet[Person]({ana}).iter():
        print(person is ana)
    return Ok(None)
"""
    expected = "true true true true\ntrue eva true\n31 false true false\ntrue\ntrue\n"
    run_with_asan(tmp_path, IMPORT + PERSON + source, expected)


CREW = """protocol Crew:
    fn names(self) -> string:
        ...
    fn hire(self, name: string) -> string:
        ...
    fn rename(self, name: string) -> None:
        ...

class Team:
    pub people: PersistentVector[Person]
    pub index: PersistentMap[string, Person]
    pub seen: PersistentSet[Person]

    fn new(people: PersistentVector[Person], index: PersistentMap[string, Person], seen: PersistentSet[Person]):
        self.people = people
        self.index = index
        self.seen = seen

    pub fn names(self) -> string:
        let found: list[string] = []
        for person in self.people.to_list():
            found.append(person.name)
        return `{found.len()} {found.get(0)} {found.get(found.len() - 1)} {self.index.get('a', Person('?')).name}`

    pub fn hire(self, name: string) -> string:
        let larger = self.people.append(Person(name)).set(0, Person('new')).pop().append(Person('last'))
        return `{larger.len()} {larger.get(0).name} {larger.get(larger.len() - 1).name} {self.people.len()}`

    pub fn rename(self, name: string) -> None:
        self.people.get(0).name := name


"""


def test_a_tuple_copies_a_hidden_collection_and_leaves_the_live_one_free(tmp_path: Path) -> None:
    source = """fn main() -> None:
    let ana = Person('ana')
    let people = PersistentVector[Person]([ana])
    for i in range(1100):
        people := people.append(Person(`p{i}`))
    let team = Team(people, PersistentMap[string, Person]({'a': ana}), PersistentSet[Person]({ana}))
    let crew: Crew = team
    let pair: tuple[Crew, int32] = (crew, 1)
    ana.name := 'eva'
    let (held, _) = pair
    print(held.names())
    print(crew.names())
    print(held.hire('x'))
    print(crew.hire('x'))
    people.get(1).name := 'live'
    print(people.append(ana).get(1).name)
    team.people := people.pop()
    print(team.names())
"""
    expected = (
        "1101 ana p1099 ana\n1101 eva p1099 eva\n1102 new last 1101\n1102 new last 1101\nlive\n1100 eva p1098 eva\n"
    )
    run_with_asan(tmp_path, IMPORT + PERSON + CREW + source, expected)
    frozen = run_program(
        tmp_path, IMPORT + PERSON + CREW + source + "    held.rename('no')\n", capture_native_output=True
    )
    assert (frozen.returncode, frozen.stderr) == (1, "cannot change a frozen object\n")


@pytest.mark.parametrize("kind", ["PersistentVector[int32]([1])", "PersistentMap[int32, int32]({1: 1})"])
def test_a_tuple_cannot_hold_a_persistent_collection(tmp_path: Path, kind: str) -> None:
    program = tmp_path / "program.sl"
    program.write_text(f"{IMPORT}fn main() -> None:\n    let pair = ({kind}, 1)\n")
    result = compile_program(program, tmp_path / "build")
    assert result.returncode == 1
    assert "error[E0379]: Recursive class field" in result.stderr


def test_elements_convert_to_protocols_tuples_unions_and_wider_numbers(tmp_path: Path) -> None:
    source = """protocol Named:
    fn label(self) -> string:
        ...

class Dog(Person):
    pub fn label(self) -> string:
        return self.name

fn count(value: Union[PersistentVector[int64], int32]) -> int64:
    return value is PersistentVector[int64] ? len(value) : 0

fn main() -> None:
    let dog = Dog('kim')
    let pets = PersistentVector[Named]([Dog('rex')]).append(dog)
    let people = PersistentVector[Person]([dog]).append(Person('ana'))
    let homes = PersistentMap[string, Named]({'kim': dog})
    let pairs = PersistentVector[tuple[Person, int32]]([(dog, 1)])
    dog.name := 'KIM'
    print(`{pets.get(1).label()} {people.get(0).name} {homes.set('x', dog).get('kim', dog).label()}`)
    let (held, _) = pairs.append((dog, 2)).get(0)
    print(held.name)
    let small: list[int32] = [1, 2]
    let wide = PersistentVector[int64](small)
    print(wide.append(3).pop().equals(wide))
    print(count(wide))
"""
    run_with_asan(tmp_path, IMPORT + PERSON + source, "KIM KIM KIM\nkim\ntrue\n2\n")


def test_a_deep_chain_of_collections_is_released_without_recursion(tmp_path: Path) -> None:
    source = """class Link:
    pub before: PersistentVector[Link]
    fn new(before: PersistentVector[Link]):
        self.before = before

fn main() -> None:
    let last = Link(PersistentVector[Link]([]))
    for i in range(200000):
        last := Link(PersistentVector[Link]([last]))
    print(last.before.len())
"""
    run_with_asan(tmp_path, IMPORT + source, "1\n")

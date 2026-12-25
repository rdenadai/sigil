"""`PersistentVector` against a plain list: random updates, old versions, tree boundaries, elements, and errors.

Coverage program: docs/examples/02-intermediate/23-persistent-collections.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]
IMPORT = "from std.data.collections import PersistentVector\n\n"


def run(tmp_path: Path, source: str) -> str:
    result = run_program(tmp_path, IMPORT + source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_random_updates_match_a_list_and_keep_old_versions(tmp_path: Path) -> None:
    # The sizes move between 1,000 and 1,150 elements, where the tree gains and loses a level.
    source = """
fn main() -> None:
    let model: list[int64] = []
    for i in range(int64(1040)):
        model.append(i)
    let current = PersistentVector[int64](model)
    let versions: list[PersistentVector[int64]] = []
    let models: list[list[int64]] = []
    let seed: int64 = 12345
    for step in range(int64(6000)):
        seed := (seed * 1103515245 + 12345) % 2147483648
        let choice = seed // 65536 % 10
        let at = seed // 7 % model.len()
        if choice < 4:
            current := current.set(at, step)
            model.set(at, step)
        else if choice < 7 and model.len() < 1150 or model.len() < 1000:
            current := current.append(step)
            model.append(step)
        else:
            assert current.last() == model.pop()
            current := current.pop()
        assert current.len() == model.len()
        assert current.get(at % model.len()) == model.get(at % model.len())
        if step % 100 == 0:
            versions.append(current)
            models.append([...model])
    for i in range(versions.len()):
        assert versions.get(i).to_list() == models.get(i)
        assert versions.get(i).equals(PersistentVector[int64](models.get(i)))
    assert current.to_list() == model
    print(versions.len())
"""
    assert run(tmp_path, source) == "60\n"


def test_every_tree_boundary_grows_and_shrinks(tmp_path: Path) -> None:
    # A tail holds 32 elements, so a tree of one, two or three levels is full at 32 more than a power of 32.
    source = """
fn main() -> None:
    let grown = PersistentVector[int64]([])
    let numbers: list[int64] = []
    for edge in [1, 32, 64, 1024, 1056, 32768, 32800]:
        for size in range(int64(edge) - 1, int64(edge) + 2):
            loop numbers.len() < size:
                grown := grown.append(numbers.len())
                numbers.append(numbers.len())
            let built = PersistentVector[int64](numbers)
            if numbers.len() == size:
                assert built.equals(grown) and built.to_list() == numbers and grown.to_list() == numbers
                let longer = built.append(-1)
                assert longer.len() == size + 1 and longer.get(size) == -1 and longer.pop().equals(grown)
                if size > 0:
                    let shorter = grown.pop()
                    assert shorter.len() == size - 1 and shorter.append(size - 1).equals(built)
                    for at in [0, size // 2, size - 1]:
                        let changed = grown.set(at, -7)
                        assert changed.get(at) == -7 and changed.set(at, at).equals(grown)
                        assert not changed.equals(grown) and grown.get(at) == at
    print(grown.len())
    loop grown.len() > 0:
        grown := grown.pop()
        assert grown.len() == 0 or (grown.last() ?? -1) == grown.len() - 1
    print(grown.pop().len())
    print(grown.last() is None)
"""
    assert run(tmp_path, source) == "32801\n0\ntrue\n"


def test_a_vector_ignores_later_changes_of_the_list_it_came_from(tmp_path: Path) -> None:
    source = """
fn main() -> None:
    let items = [1, 2]
    let vector = PersistentVector[int32](items)
    items.append(3)
    vector.to_list().append(4)
    print(vector.to_list())
"""
    assert run(tmp_path, source) == "[1, 2]\n"


def test_iteration_feeds_loops_and_pipelines(tmp_path: Path) -> None:
    source = """
fn main() -> Result[None, PipelineError]:
    let numbers: list[int64] = []
    for i in range(int64(100)):
        numbers.append(i)
    let vector = PersistentVector[int64](numbers)
    let sum: int64 = 0
    for number in vector.iter():
        sum := sum + number
        vector := vector.append(number)
    print(sum)
    print(vector.len())
    print(try vector.iter() |> filter(lambda n => n % 40 == 0) |> to_list())
    return Ok(None)
"""
    assert run(tmp_path, source) == "4950\n200\n[0, 40, 80, 0, 40, 80]\n"


@pytest.mark.parametrize(
    ("call", "message"),
    [
        ("get(3)", "PersistentVector.get: index 3 out of range for length 3"),
        ("get(-1)", "PersistentVector.get: index -1 out of range for length 3"),
        ("set(3, 0)", "PersistentVector.set: index 3 out of range for length 3"),
        ("pop().pop().pop().get(0)", "PersistentVector.get: index 0 out of range for length 0"),
    ],
)
def test_an_index_out_of_range_stops_like_a_list(tmp_path: Path, call: str, message: str) -> None:
    source = f"{IMPORT}fn main() -> None:\n    PersistentVector[int32]([1, 2, 3]).{call}\n"
    result = run_program(tmp_path, source, capture_native_output=True)
    assert (result.returncode, result.stdout, result.stderr) == (1, "", f"Runtime error: {message}\n")


# The updates that build, share, and drop nodes at each level, over elements that own memory.
MANAGED = """
class Person:
    pub name: string

    fn new(name: string):
        self.name = name

fn main() -> Result[None, PipelineError]:
    let items: list[{type}] = []
    for i in range(1060):
        items.append({value})
    let first = PersistentVector[{type}](items)
    let i = 7
    let second = first.set(5, {value}).set(1059, {value})
    let grown = second
    for i in range(70):
        grown := grown.append({value})
    let shrunk = grown
    for step in range(150):
        shrunk := shrunk.pop()
    let count = 0
    for item in shrunk.iter():
        count += 1
        if count == 500:
            break
    print(count)
    print(`{{first.len()}} {{grown.len()}} {{shrunk.len()}}`)
    print(first.equals(first))
    print(first.equals(second))
    let item = second.get(5)
    print({show})
    print(shrunk.last() is None)
    return Ok(None)
"""


@pytest.mark.parametrize(
    ("element", "value", "show", "shown"),
    [
        ("string", "`text {i}`", "item", "text 7"),
        ("Person", "Person(`name {i}`)", "item.name", "name 7"),
        ("list[string]", "[`text {i}`]", "item", "[text 7]"),
        ("PersistentVector[string]", "PersistentVector[string]([`text {i}`])", "item.to_list()", "[text 7]"),
        ("Option[string]", "`text {i}`", "item ?? 'none'", "text 7"),
    ],
)
def test_managed_elements_are_released_once(tmp_path: Path, element: str, value: str, show: str, shown: str) -> None:
    source = IMPORT + MANAGED.format(type=element, value=value, show=show)
    run_with_asan(tmp_path, source, f"500\n1060 1130 980\ntrue\nfalse\n{shown}\nfalse\n")


def test_versions_share_their_elements(tmp_path: Path) -> None:
    source = """
class Person:
    pub name: string

    fn new(name: string):
        self.name = name

fn main() -> None:
    let ana = Person('Ana')
    let first = PersistentVector[Person]([ana])
    let second = first
    for i in range(1100):
        second := second.append(Person('other'))
    second := second.set(1, Person('Bia'))
    second.get(0).name := 'Eva'
    print(`{ana.name} {first.get(0).name} {second.pop().get(0).name}`)
    let lists = PersistentVector[list[int32]]([[1]])
    lists.append([2]).get(0).append(3)
    print(lists.to_list())
"""
    assert run(tmp_path, source) == "Eva Eva Eva\n[[1, 3]]\n"


def test_generic_async_and_inherited_uses(tmp_path: Path) -> None:
    (tmp_path / "history.sl").write_text("""from std.data.collections import PersistentVector

export class History[T]:
    pub states: PersistentVector[PersistentVector[T]]

    fn new(states: PersistentVector[PersistentVector[T]]):
        self.states = states

    pub fn add(self, state: PersistentVector[T]) -> History[T]:
        return History[T](self.states.append(state))

export fn start[T](first: T) -> History[T]:
    return History[T](PersistentVector[PersistentVector[T]]([PersistentVector[T]([first])]))
""")
    source = """
from history import start

class Named(PersistentVector[string]):
    pub fn joined(self) -> string:
        return ', '.join(self.to_list())

async fn extend(vector: PersistentVector[int32]) -> PersistentVector[int32]:
    return vector.append(len(vector) == 1 ? 2 : 3)

async fn main() -> None:
    let vector = await extend(await extend(PersistentVector[int32]([1])))
    print(vector.to_list())
    let history = start(vector).add(PersistentVector[PersistentVector[int32]]([vector, vector]))
    print(history.states.len())
    print(history.states.get(1).get(1).to_list())
    print(Named(['a', 'b']).joined())
    print(Named(['a']).append('c').to_list())
"""
    assert run(tmp_path, source) == "[1, 2, 3]\n2\n[1, 2, 3]\na, b\n[a, c]\n"

"""`PersistentMap` and `PersistentSet` against the builtin map and set: updates, versions, collisions, and elements.

Coverage program: docs/examples/02-intermediate/23-persistent-collections.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]
IMPORT = "from std.data.collections import PersistentMap, PersistentSet\n\n"


def run(tmp_path: Path, source: str) -> str:
    result = run_program(tmp_path, IMPORT + source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    return result.stdout


# The keys of the second case share their low 20 bits, so the first four levels of the tree cannot tell them apart.
@pytest.mark.parametrize("key", ["next % 1500", "(next % 1500) * 1048576", "(next % 1500) - 750"])
def test_random_updates_match_the_builtin_types_and_keep_old_versions(tmp_path: Path, key: str) -> None:
    source = f"""
fn main() -> None:
    let model: map[int64, int64] = {{}}
    let members: set[int64] = {{}}
    let current = PersistentMap[int64, int64](model)
    let seen = PersistentSet[int64](members)
    let versions: list[PersistentMap[int64, int64]] = []
    let models: list[list[int64]] = []
    let seed: int64 = 12345
    for step in range(int64(8000)):
        seed := (seed * 1103515245 + 12345) % 2147483648
        let next = seed // 65536
        let key: int64 = {key}
        if seed // 7 % 5 < 3 and step < 6000:
            current := current.set(key, step)
            seen := seen.add(key)
            model.set(key, step)
            members.add(key)
        else:
            current := current.remove(key)
            seen := seen.remove(key)
            model.remove(key)
            members.remove(key)
        assert current.len() == model.len() and seen.len() == members.len()
        assert current.contains(key) == model.contains(key) and seen.contains(key) == members.contains(key)
        assert current.get(key + 1048576, -1) == model.get(key + 1048576, -1)
        if step % 200 == 0:
            versions.append(current)
            let flat: list[int64] = []
            for known in model.keys():
                flat.append(known)
                flat.append(model.get(known, -1))
            models.append(flat)
    for i in range(versions.len()):
        let version = versions.get(i)
        let flat = models.get(i)
        assert version.len() * 2 == flat.len() and version.to_map().len() == version.len()
        for at in range(0, flat.len(), 2):
            assert version.get(flat.get(at), -2) == flat.get(at + 1)
    assert current.equals(PersistentMap[int64, int64](model))
    assert seen.equals(PersistentSet[int64](members)) and seen.to_set() == members
    print(versions.len())
"""
    assert run(tmp_path, source) == "40\n"


def test_keys_with_equal_hashes_stay_apart(tmp_path: Path) -> None:
    # The hash of a pair is `(start * prime ^ first) * prime ^ second`, so these four pairs share all 64 bits.
    prime, start = 1099511628211, 1469598103934665603

    def pair(first: int) -> str:
        second = ((start * prime ^ first) * prime ^ (start * prime ^ 1) * prime) % 2**64
        return f"({first}, {second - 2**64 if second >= 2**63 else second})"

    source = f"""
fn main() -> None:
    let keys: list[tuple[int64, int64]] = [{pair(1)}, {pair(2)}, {pair(3)}, {pair(4)}]
    let every = PersistentMap[tuple[int64, int64], int64]({{}})
    for i in range(keys.len()):
        every := every.set(keys.get(i), i)
    every := every.set((7, 7), 7).set(keys.get(2), 20)
    let fewer = every.remove(keys.get(0)).remove(keys.get(3))
    for key in keys:
        print(`{{every.get(key, -1)}} {{fewer.get(key, -1)}}`)
    let one = fewer.remove(keys.get(1))
    print(`{{every.len()}} {{fewer.len()}} {{one.len()}} {{one.get(keys.get(2), -1)}} {{one.remove(keys.get(2)).len()}}`)
    print(every.equals(fewer.set(keys.get(3), 3).set(keys.get(0), 0)))
"""
    assert run(tmp_path, source) == "0 -1\n1 1\n20 20\n3 -1\n5 3 2 20 1\ntrue\n"


CROWDED = """
fn copied(rows: map[tuple[int64, int64], string]) -> map[tuple[int64, int64], string]:
    let copy: map[tuple[int64, int64], string] = {}
    for key, value in rows:
        copy.set(key, value)
    return copy

fn main() -> None:
    let seconds: list[int64] = [SECONDS]
    let current = PersistentMap[tuple[int64, int64], string]({})
    let model: map[tuple[int64, int64], string] = {}
    let versions: list[PersistentMap[tuple[int64, int64], string]] = []
    let models: list[map[tuple[int64, int64], string]] = []
    let seed: int64 = 12345
    for step in 0..3000:
        seed := (seed * 1103515245 + 12345) % 2147483648
        let at = seed // 65536 % seconds.len()
        let key = (at, seconds.get(at))
        if seed // 7 % 5 < 3 and step < 2000:
            current := current.set(key, `{step}`)
            model.set(key, `{step}`)
        else:
            current := current.remove(key)
            model.remove(key)
        assert current.len() == model.len() and current.get(key, '') == model.get(key, '')
        if step % 300 == 0:
            versions.append(current)
            models.append(copied(model))
            assert current == PersistentMap[tuple[int64, int64], string](model)
            assert hash(current) == hash(PersistentMap[tuple[int64, int64], string](model))
    for at, version in versions:
        assert version.to_map() == models.get(at)
        for number, second in seconds:
            let key = (number, second)
            assert version.get(key, '') == models.get(at).get(key, '')
            let other = version.set(key, 'new').remove(key)
            assert not other.contains(key) and other.set(key, 'x').len() == version.set(key, 'y').len()
    print('same')
"""


def test_a_crowd_of_equal_hashes_is_a_map_like_every_other(tmp_path: Path) -> None:
    # Every key has one of three hashes, so the tree needs the levels of the second one.
    prime, start = 1099511628211, 1469598103934665603
    seconds = [((start * prime ^ first) * prime ^ first % 3) % 2**64 for first in range(200)]
    numbers = ", ".join(str(second - 2**64 if second >= 2**63 else second) for second in seconds)
    run_with_asan(tmp_path, IMPORT + CROWDED.replace("SECONDS", numbers), "same\n")


def test_iteration_gives_entries_that_share_their_values(tmp_path: Path) -> None:
    source = """
fn main() -> Result[None, PipelineError]:
    let groups = PersistentMap[string, list[int32]]({'a': [1], 'b': [2]})
    for entry in groups.iter():
        entry.value.append(9)
    print(groups.set('c', []).get('a', []))
    let total = try groups.iter() |> transform(lambda entry => entry.value.len()) |> to_list()
    print(total)
    print(try PersistentSet[string]({'x'}).add('x').iter() |> to_list())
    return Ok(None)
"""
    assert run(tmp_path, source) == "[1, 9]\n[2, 2]\n[x]\n"


def test_versions_differ_by_key_and_by_value(tmp_path: Path) -> None:
    source = """
fn main() -> None:
    let first = PersistentMap[string, float64]({'a': 1.0, 'b': 2.0})
    print(first.equals(PersistentMap[string, float64]({'b': 2.0, 'a': 1.0})))
    print(first.equals(first.set('a', 5.0)))
    print(first.equals(first.remove('a').set('c', 1.0)))
    print(first.equals(first.remove('a')))
    print(first.remove('missing').equals(first))
    let letters = PersistentSet[string]({'a'})
    print(`{len(first)} {len(letters)}`)
"""
    assert run(tmp_path, source) == "true\nfalse\nfalse\nfalse\ntrue\n2 1\n"


@pytest.mark.parametrize("kind", ["PersistentSet[list[int32]]", "PersistentMap[list[int32], bool]"])
def test_a_key_must_be_hashable(tmp_path: Path, kind: str) -> None:
    program = tmp_path / "program.sl"
    program.write_text(IMPORT + f"fn main() -> None:\n    print({kind}({{}}).len())\n")
    result = compile_program(program, tmp_path / "build")
    assert result.returncode == 1
    assert "is not hashable" in result.stderr


MANAGED = """
record Point:
    x: int64
    label: string

class Person:
    pub name: string

    fn new(name: string):
        self.name = name

fn main() -> None:
    let first = PersistentMap[{key}, {value}]({{}})
    let seen = PersistentSet[{key}]({{}})
    for i in range(int64(300)):
        first := first.set({make_key}, {make_value})
        seen := seen.add({make_key})
    let second = first
    for i in range(int64(280)):
        second := second.remove({make_key})
        seen := seen.remove({make_key})
    let i: int64 = 290
    second := second.set({make_key}, {make_value})
    print(`{{first.len()}} {{second.len()}} {{seen.len()}} {{first.to_map().len()}} {{seen.to_set().len()}}`)
    let item = second.get({make_key}, {make_value})
    print({show})
"""


@pytest.mark.parametrize(
    ("key", "make_key", "value", "make_value", "show"),
    [
        ("string", "`key {i}`", "string", "`text {i}`", "item"),
        ("Point", "Point { x: i, label: `p{i}` }", "Person", "Person(`text {i}`)", "item.name"),
        (
            "tuple[string, int64]",
            "(`k{i}`, i)",
            "PersistentSet[string]",
            "PersistentSet[string]({`text {i}`})",
            "len(item)",
        ),
        ("Option[string]", "`key {i}`", "list[string]", "[`text {i}`]", "item.get(0)"),
    ],
)
def test_managed_keys_and_values_are_released_once(
    tmp_path: Path, key: str, make_key: str, value: str, make_value: str, show: str
) -> None:
    source = IMPORT + MANAGED.format(key=key, make_key=make_key, value=value, make_value=make_value, show=show)
    shown = "1" if show == "len(item)" else "text 290"
    run_with_asan(tmp_path, source, f"300 20 20 300 20\n{shown}\n")


# `Same` has one hash for groups of keys, so they share a node at the last level.
@pytest.mark.parametrize(
    ("kind", "key"),
    [
        ("int64", "next % 900 - 450"),
        ("int64", "(next % 900) * 1048576"),
        ("string", "`key {next % 900}`"),
        ("float64", "float64(next % 900) / 8.0"),
        ("Same", "Same(next % 300)"),
    ],
)
def test_a_built_collection_is_the_one_that_updates_give(tmp_path: Path, kind: str, key: str) -> None:
    source = f"""{IMPORT}class Same:
    pub value: int64

    fn new(value: int64):
        self.value = value

    pub fn equals(self, other: Same) -> bool:
        return self.value == other.value

    pub fn hash(self) -> int64:
        return self.value % 40

fn main() -> Result[None, PipelineError]:
    let model: map[{kind}, int64] = {{}}
    let members: set[{kind}] = {{}}
    let grown = PersistentMap[{kind}, int64](model)
    let seen = PersistentSet[{kind}](members)
    let seed: int64 = 4242
    for step in range(int64(1200)):
        seed := (seed * 1103515245 + 12345) % 2147483648
        let next = seed // 65536
        let key: {kind} = {key}
        if model.contains(key):
            continue
        model.set(key, step)
        members.add(key)
        grown := grown.set(key, step)
        seen := seen.add(key)
        if model.len() % 97 != 0:
            continue
        let built = PersistentMap[{kind}, int64](model)
        let unique = PersistentSet[{kind}](members)
        assert built.len() == model.len() and unique.len() == model.len()
        assert built == grown and hash(built) == hash(grown) and built.to_map() == model
        assert unique == seen and hash(unique) == hash(seen) and unique.to_set() == members
        let steps: list[int64] = []
        for entry in grown.iter():
            steps.append(entry.value)
        let position: int64 = 0
        for entry in built.iter():
            assert steps.get(position) == entry.value
            position += 1
        assert position == model.len()
        for known in model.keys():
            assert built.get(known, -1) == model.get(known, -1) and unique.contains(known)
        # Updates of the built tree leave it as it was.
        let changed = built.remove(key).set(key, -5)
        assert changed.get(key, 0) == -5 and built.get(key, 0) == step and changed != built
    print(model.len() > 200)
    return Ok(None)
"""
    run_with_asan(tmp_path, source, "true\n")

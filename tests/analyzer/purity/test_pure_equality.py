"""`==`, `in`, sets and map keys run `equals` and `hash` of the real class of each object.

See docs/examples/03-advanced/16f-equality-and-hashing.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.analyzer.purity.programs import errors

CLASSES = """\
let seen: list[int64] = []
class Quiet:
    pub v: list[int64] = []
    pub fn equals(self, other: Self) -> bool:
        return self.v == other.v
    pub fn hash(self) -> int64:
        return self.v.len()
class Loud:
    pub v: list[int64] = []
    pub fn equals(self, other: Self) -> bool:
        seen.append(1)
        return true
    pub fn hash(self) -> int64:
        return 1
class LoudHash:
    pub v: list[int64] = []
    pub fn equals(self, other: Self) -> bool:
        return true
    pub fn hash(self) -> int64:
        seen.append(1)
        return 1
class Grows:
    pub v: list[int64] = []
    pub fn equals(self, other: Self) -> bool:
        other.v.append(1)
        return true
    pub fn hash(self) -> int64:
        return 1
class Plain:
    pub v: list[int64] = []
class LoudPlain(Plain):
    pub fn equals(self, other: Self) -> bool:
        seen.append(1)
        return true
class Alone:
    pub v: list[int64] = []
class Box[T]:
    pub item: T
    fn new(item: T):
        self.item = item
    pub fn equals(self, other: Self) -> bool:
        return self.item == other.item
    pub fn hash(self) -> int64:
        return hash(self.item)
protocol Named:
    v: list[int64]
fn same[T](x: T, y: T) -> bool:
    return [x] == [y]
fn code[T: Hashable](x: T) -> int64:
    return x.hash() + hash(x)
pure fn psame[T](x: T, y: T) -> bool:
    return x == y
pure fn pequals[T: Equatable](x: T, y: T) -> bool:
    return x.equals(y)
fn twice[T](x: T) -> int32:
    let p = (x, 1)
    return 1
pure fn ptwice[T](x: T) -> int32:
    let p = (x, 1)
    return 1
fn outer[T](x: T) -> int32:
    return twice([x])
class Copies:
    pub v: list[int64] = []
    pub fn copy(self) -> int32:
        seen.append(1)
        return 1
protocol PureEq:
    pure fn equals(self, other: Self) -> bool
fn fits[T: PureEq](x: T) -> int32:
    return 1
"""

# The parameters of a pure function, its result, and what it returns.
BAD = [
    ("x: Loud, y: Loud", "bool", "x == y"),
    ("x: Loud, y: Loud", "bool", "x != y"),
    ("x: Loud, y: Loud", "bool", "x.equals(y)"),
    ("x: list[Loud], y: list[Loud]", "bool", "x == y"),
    ("x: list[Loud], y: list[Loud]", "bool", "x.equals(y)"),
    ("x: Loud, y: list[Loud]", "bool", "x in y"),
    ("x: Loud, y: list[Loud]", "bool", "x not in y"),
    ("x: Loud, y: list[Loud]", "bool", "y.contains(x)"),
    ("x: Loud, y: set[Loud]", "bool", "x in y"),
    ("x: LoudHash, y: set[LoudHash]", "bool", "x in y"),
    ("x: LoudHash, y: set[LoudHash]", "bool", "y.contains(x)"),
    ("x: LoudHash, y: map[LoudHash, int32]", "bool", "x in y"),
    ("x: LoudHash, y: map[LoudHash, int32]", "int32", "y.get(x, 1)"),
    ("x: Loud, y: map[int32, Loud]", "bool", "y.contains(x, by=MapPart.Value)"),
    ("x: LoudHash, y: int32", "int64", "hash(x)"),
    ("x: LoudHash, y: int32", "int64", "hash((x, 1))"),
    ("x: LoudHash, y: int32", "int64", "(x, 1).hash()"),
    ("x: LoudHash, y: int32", "int64", "{x, x}.len()"),
    ("x: LoudHash, y: int32", "int64", "{x: 1}.len()"),
    ("x: Loud, y: int32", "int64", "{x, x}.len()"),
    ("x: set[LoudHash], y: int32", "tuple[set[LoudHash], int32]", "(x, 1)"),
    ("x: Option[Loud], y: Option[Loud]", "bool", "x == y"),
    ("x: Union[Loud, int32], y: Union[Loud, int32]", "bool", "x == y"),
    ("x: Union[Loud, int32], y: Loud", "bool", "x == y"),
    ("x: Plain, y: Plain", "bool", "x == y"),
    ("x: Named, y: Named", "bool", "x == y"),
    ("x: Equatable, y: Equatable", "bool", "x.equals(y)"),
    ("x: Hashable, y: int32", "int64", "x.hash()"),
    ("x: Hashable, y: int32", "int64", "hash(x)"),
    ("x: Grows, y: Grows", "bool", "x == y"),
    ("x: list[Grows], y: Grows", "bool", "x.contains(y)"),
    ("x: Loud, y: Loud", "bool", "same(x, y)"),
    ("x: LoudHash, y: int32", "int64", "code(x)"),
    ("x: Loud, y: Loud", "bool", "psame(x, y)"),
    ("x: list[Loud], y: list[Loud]", "bool", "psame(x, y)"),
    ("x: Loud, y: Loud", "bool", "pequals(x, y)"),
    ("x: Box[Loud], y: Box[Loud]", "bool", "x == y"),
    ("x: Box[LoudHash], y: int32", "int64", "hash(x)"),
    ("x: Loud, y: Loud", "bool", "any(x, y) == y"),
    ("x: map[LoudHash, int32], y: map[LoudHash, int32]", "bool", "x == y"),
    ("x: Loud, y: Loud", "int32", "fits(x)"),
    ("x: set[LoudHash], y: set[LoudHash]", "int32", "fits(x)"),
    ("x: set[LoudHash], y: set[LoudHash]", "bool", "same(x, y)"),
    ("x: set[LoudHash], y: set[LoudHash]", "bool", "psame(x, y)"),
    ("x: set[LoudHash], y: set[LoudHash]", "bool", "pequals(x, y)"),
    ("x: set[LoudHash], y: int32", "int32", "twice(x)"),
    ("x: list[set[LoudHash]], y: int32", "int32", "ptwice(x)"),
    ("x: list[set[LoudHash]], y: int32", "int32", "outer(x)"),
    ("x: list[Loud], y: Loud", "int32", "fits(x)"),
]
GOOD = [
    ("x: Quiet, y: Quiet", "bool", "x == y"),
    ("x: list[Quiet], y: Quiet", "bool", "y in x and x.contains(y)"),
    ("x: set[Quiet], y: Quiet", "bool", "y in x"),
    ("x: Quiet, y: Quiet", "int64", "hash(x) + {x, y}.len() + {x: 1}.len()"),
    ("x: Alone, y: Alone", "bool", "x == y"),
    ("x: LoudHash, y: Copies", "int32", "twice(x) + ptwice(y) + outer(y) + twice([x])"),
    ("x: set[Quiet], y: int32", "int32", "twice(x) + outer(x)"),
    ("x: Loud, y: Loud", "bool", "x is y"),
    ("x: list[Loud], y: Loud", "int64", "x.len()"),
    ("x: map[int32, Loud], y: int32", "bool", "y in x and x.contains(y)"),
    ("x: LoudHash, y: LoudHash", "bool", "x == y and [x].contains(y)"),
    ("x: int32, y: int32", "bool", "same(x, y) and psame(x, y) and pequals(x, y) and code(x) == 1"),
    ("x: Quiet, y: Quiet", "bool", "same(x, y) and psame(x, y) and pequals(x, y) and code(x) == 1"),
    ("x: Box[Quiet], y: Box[Quiet]", "bool", "x == y and hash(x) == hash(y)"),
    ("x: Box[int32], y: Box[int32]", "bool", "psame(x, y)"),
    ("x: set[Quiet], y: int32", "tuple[set[Quiet], int32]", "(x, 1)"),
    ("x: map[string, list[int32]], y: map[string, list[int32]]", "bool", "x == y"),
    ("x: string, y: list[string]", "bool", "x in y and x == 'a' and 'a' in x"),
    ("x: Quiet, y: list[Quiet]", "int32", "fits(x) + fits(y) + fits(1)"),
    ("x: Option[int32], y: int32", "bool", "x == x and any(1, 2) == y"),
]


def function(parameters: str, returns: str, value: str) -> str:
    return f"{CLASSES}pure fn f({parameters}) -> {returns}:\n    return {value}\n"


@pytest.mark.parametrize(("parameters", "returns", "value"), BAD)
def test_a_comparison_with_an_effect_is_not_pure(tmp_path: Path, parameters: str, returns: str, value: str) -> None:
    found = errors(tmp_path, function(parameters, returns, value))

    assert found
    assert {code for code, *_ in found} <= {"E0390", "E0391", "E0392", "E0393"}


@pytest.mark.parametrize(("parameters", "returns", "value"), GOOD)
def test_a_comparison_without_an_effect_is_pure(tmp_path: Path, parameters: str, returns: str, value: str) -> None:
    assert errors(tmp_path, function(parameters, returns, value)) == []


def test_a_comparison_can_change_a_new_object(tmp_path: Path) -> None:
    source = """\
pure fn f() -> bool:
    let a = Grows()
    let b = Grows()
    return a == b and [a].contains(b)
pure fn g(x: int32) -> int64:
    let names: map[Quiet, int32] = {}
    names.set(Quiet(), 1)
    names.remove(Quiet())
    return names.len()
"""
    assert errors(tmp_path, CLASSES + source) == []


def test_assert_eq_compares(tmp_path: Path) -> None:
    source = "pure fn f(x: Loud, y: Loud) -> int32:\n    assert_eq(x, y)\n    return 1\n"
    [(code, _, message)] = errors(tmp_path, CLASSES + source)

    assert code == "E0390"
    assert "calls 'Loud.equals', which changes the module variable 'seen'" in message


PERSISTENT = "from std.data.collections import PersistentMap, PersistentSet, PersistentVector\n"


@pytest.mark.parametrize(
    ("parameters", "returns", "value", "pure"),
    [
        ("x: PersistentMap[LoudHash, int32], y: LoudHash", "bool", "x.contains(y)", False),
        ("x: PersistentMap[Loud, int32], y: Loud", "int32", "x.get(y, 1)", False),
        ("x: PersistentMap[int32, Loud], y: PersistentMap[int32, Loud]", "bool", "x == y", False),
        ("x: PersistentSet[LoudHash], y: LoudHash", "bool", "x.contains(y)", False),
        ("x: PersistentSet[Loud], y: PersistentSet[Loud]", "bool", "x == y", False),
        ("x: PersistentSet[LoudHash], y: LoudHash", "int64", "hash(x)", False),
        ("x: PersistentVector[Loud], y: PersistentVector[Loud]", "bool", "x == y", False),
        ("x: PersistentVector[LoudHash], y: int32", "int64", "hash(x)", False),
        ("x: PersistentMap[Quiet, int32], y: Quiet", "bool", "x.contains(y) and x == x", True),
        ("x: PersistentMap[Quiet, int32], y: Quiet", "int32", "x.set(y, 2).get(y, 1)", True),
        ("x: PersistentMap[int32, Loud], y: int32", "bool", "x.contains(y)", True),
        ("x: PersistentSet[string], y: string", "bool", "x.add(y).contains(y) and x == x", True),
        ("x: PersistentVector[Quiet], y: int32", "int64", "hash(x) + {x, x}.len()", True),
        ("x: PersistentVector[Loud], y: Loud", "int64", "x.append(y).len()", True),
    ],
)
def test_a_persistent_collection_uses_the_methods_of_its_elements(
    tmp_path: Path, parameters: str, returns: str, value: str, pure: bool
) -> None:
    found = errors(tmp_path, PERSISTENT + function(parameters, returns, value))

    assert {code for code, *_ in found} == (set() if pure else {"E0390"})


def test_a_class_without_the_fields_of_a_protocol_is_not_one_of_its_values(tmp_path: Path) -> None:
    source = """\
class Loud:
    pub id: int32 = 1
    pub fn equals(self, other: Self) -> bool:
        print('no')
        return true
class Point:
    pub v: int32 = 1
protocol Named:
    v: int32
pure fn f(a: Named, b: Named) -> bool:
    return a == b
"""
    assert errors(tmp_path, source) == []
    (error,) = errors(tmp_path, source.replace("pub id", "pub v"))
    assert error[0] == "E0390"

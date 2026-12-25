"""Where a persistent collection is accepted, and what the errors name.

Coverage program: docs/examples/02-intermediate/23-persistent-collections.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.cli.std_modules import analyze, errors

IMPORT = "from std.data.collections import PersistentMap, PersistentSet, PersistentVector\n\n"
MAIN = "fn main() -> None:\n    print(1)\n"
CELL = "class Cell:\n    pub n: int32 = 0\n\n"


@pytest.mark.parametrize(
    "kind",
    [
        "PersistentVector[int32]",
        "Option[PersistentMap[string, list[int32]]]",
        "Result[PersistentSet[int32], string]",
        "Union[PersistentVector[int32], string]",
        "tuple[PersistentVector[PersistentVector[int32]], int32]",
        "map[PersistentSet[string], PersistentMap[int32, int32]]",
    ],
)
def test_a_record_field_accepts_a_persistent_collection(tmp_path: Path, kind: str) -> None:
    generic = kind.replace("int32", "T")
    analyze(tmp_path, f"{IMPORT}record State:\n    held: {kind}\n\nrecord Box[T]:\n    held: {generic}\n\n{MAIN}")


@pytest.mark.parametrize(
    ("program", "message"),
    [
        (
            f"{CELL}record State:\n    cells: PersistentVector[Cell]\n\n{MAIN}",
            "Record field cannot store 'Cell'",
        ),
        (
            f"record State:\n    old: PersistentVector[State]\n\n{MAIN}",
            "Recursive record field involving 'State'",
        ),
        (
            "class Team:\n    pub kids: PersistentVector[Team] = PersistentVector[Team]([])\n\n"
            "fn main() -> None:\n    let pair = (Team(), 1)\n",
            "Recursive class field involving 'Team'",
        ),
        (
            "fn main() -> None:\n    let keys = {PersistentVector([[1]]): 1}\n",
            "Map key type 'list[int32]' is not hashable",
        ),
        (
            f"record State:\n    rows: PersistentMap[string, list[int32]]\n\nfn use(keys: set[State]) -> None:\n    pass\n\n{MAIN}",
            "Set element type 'list[int32]' is not hashable",
        ),
    ],
)
def test_the_error_names_the_type_that_is_not_accepted(tmp_path: Path, program: str, message: str) -> None:
    found = errors(tmp_path, IMPORT + program)
    assert message in found
    assert "Node" not in found


def test_a_class_of_the_program_with_the_same_shape_gets_the_usual_rules(tmp_path: Path) -> None:
    shape = (
        "class Node[T]:\n    pub children: list[Node[T]] = []\n    pub items: list[T] = []\n\n"
        "class PersistentVector[T]:\n    pub root: Node[T] = Node[T]()\n\n"
    )
    record = f"{shape}record State:\n    held: PersistentVector[int32]\n\n{MAIN}"
    assert "Record field cannot store 'PersistentVector[int32]'" in errors(tmp_path, record)
    pair = f"{shape}fn main() -> None:\n    let pair = (PersistentVector[int32](), 1)\n"
    assert "Recursive class field involving 'Node'" in errors(tmp_path, pair)


@pytest.mark.parametrize(
    "call",
    [
        "PersistentMap[list[int32], int32]({})",
        "PersistentMap[list[int32], int32](\n        {}\n    )",
        "Held[list[int32]]({})",
        "Held[list[int32]](items={})",
    ],
)
def test_a_key_without_a_hash_has_one_error(tmp_path: Path, call: str) -> None:
    held = "class Held[K]:\n    pub items: map[K, int32]\n    fn new(items: map[K, int32]):\n        self.items = items\n\n"
    source = f"{IMPORT}{held}fn main() -> None:\n    let m = {call}\n    print(1)\n"
    assert errors(tmp_path, source).count("Map key type 'list[int32]' is not hashable") == 1


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("let m = MultiMap[list[int32], int32]()", "Map key type 'list[int32]' is not hashable"),
        ("print(MultiMap[string, int32]().get(1, 2))", "Argument 1 expects string, got int32"),
        ("print(MultiMap[string, int32]().get_or('a', 2))", "Cannot access private method 'get_or'"),
        ("print(MultiMap[string, int32]().get('a', 2, 3))", "'get' expects 1 arguments, got 3"),
        ("let keys = {MultiMap[string, int32](): 1}", "is not hashable"),
    ],
)
def test_the_errors_of_a_multimap_are_at_the_call(tmp_path: Path, body: str, message: str) -> None:
    # docs/examples/02-intermediate/29-multi-map.sl
    found = errors(
        tmp_path, f"from std.data.collections import MultiMap\n\nfn main() -> None:\n    {body}\n    print(1)\n"
    )
    assert message in found
    assert "at line 4," in found and "\n" not in found


def test_a_multimap_is_an_object_with_content_that_changes(tmp_path: Path) -> None:
    source = f"from std.data.collections import MultiMap\n\nrecord State:\n    held: MultiMap[string, int32]\n\n{MAIN}"
    assert "Record field cannot store 'MultiMap[string, int32]'" in errors(tmp_path, source)


def test_a_fallback_of_get_needs_a_collection_of_the_library(tmp_path: Path) -> None:
    own = (
        "class Own:\n    pub fn get(self, a: int32) -> int32:\n        return a\n\n"
        "    pub fn get_or(self, a: int32, b: int32) -> int32:\n        return b\n\n"
    )
    found = errors(tmp_path, f"{own}fn main() -> None:\n    print(Own().get(1, 2))\n")
    assert "'get' expects 1 arguments, got 2" in found


def test_every_call_with_a_key_without_a_hash_has_its_error(tmp_path: Path) -> None:
    call = "PersistentMap[list[int32], int32]({})"
    source = f"{IMPORT}fn main() -> None:\n    let a = {call}\n    let b = {call}\n    print(1)\n"
    assert errors(tmp_path, source).count("Map key type 'list[int32]' is not hashable") == 2

"""Parts of values that the check cannot tell apart: a link between two of them must never disappear."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.analyzer.purity import programs

# docs/examples/04-expert/29-pure-functions.sl
HEADER = """class Group:
    pub names: list[int32] = []
class Row:
    pub first: Group = Group()
    pub last: Group = Group()
class Table:
    pub rows: list[Row] = []
class Sheet:
    pub table: Table = Table()
class Book:
    pub sheet: Sheet = Sheet()
class Shelf:
    pub book: Book = Book()
class Room:
    pub shelf: Shelf = Shelf()
class Tree:
    pub left: Option[Tree] = None
    pub kids: list[Tree] = []
    pub names: list[int32] = []
"""


@pytest.fixture
def purity_errors(tmp_path):
    return lambda source: programs.errors(tmp_path, HEADER + source)


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            """pure fn bad(first: list[int32]) -> Result[int32, PipelineError]:
    let groups: map[string, Group] = {}
    let g = Group()
    g.names := first
    groups.set('a', g)
    for entry in iter(groups):
        entry.value.names.append(1)
    return Ok(1)
""",
            id="map-entry",
        ),
        pytest.param(
            """pure fn bad(groups: map[string, Group]) -> Result[int32, PipelineError]:
    for entry in iter(groups):
        entry.value.names.append(1)
    return Ok(1)
""",
            id="map-entry-of-a-parameter",
        ),
        pytest.param(
            """pure fn bad(xs: list[int32]) -> Result[int32, PipelineError]:
    let groups: map[string, Group] = {'a': Group()}
    for e in iter(groups):
        e.value.names := xs
    groups.get('a', Group()).names.append(1)
    return Ok(1)
""",
            id="map-entry-stores",
        ),
        pytest.param(
            """pure fn bad(xs: list[int32]) -> Result[int32, PipelineError]:
    let g = Group()
    g.names := xs
    let groups: map[string, Group] = {'a': g}
    for value in iter(groups) |> transform(lambda e => e.value):
        value.names.append(1)
    return Ok(1)
""",
            id="map-entry-in-a-stage",
        ),
        pytest.param(
            """fn touch(groups: map[string, Group]) -> Result[int32, PipelineError]:
    for entry in iter(groups) |> take(1):
        entry.value.names.append(1)
    return Ok(1)
pure fn bad(xs: list[int32]) -> Result[int32, PipelineError]:
    let g = Group()
    g.names := xs
    return touch({'a': g})
""",
            id="map-entry-in-a-callee",
        ),
        pytest.param(
            """fn close(t: Table) -> None:
    for r in t.rows:
        r.last := r.first
pure fn bad(xs: list[int32]) -> int32:
    let t = Table()
    t.rows.append(Row())
    close(t)
    t.rows.get(0).first.names := xs
    t.rows.get(0).last.names.append(1)
    return 1
""",
            id="linked-parts",
        ),
        pytest.param(
            """fn close(room: Room) -> None:
    for r in room.shelf.book.sheet.table.rows:
        r.last := r.first
pure fn bad(xs: list[int32]) -> int32:
    let room = Room()
    let r = Row()
    room.shelf.book.sheet.table.rows.append(r)
    close(room)
    r.first.names := xs
    r.last.names.append(1)
    return 1
""",
            id="linked-parts-below-the-limit",
        ),
        pytest.param(
            """fn mk() -> Room:
    let room = Room()
    let r = Row()
    r.last := r.first
    room.shelf.book.sheet.table.rows.append(r)
    return room
pure fn bad(xs: list[int32]) -> int32:
    let r = mk().shelf.book.sheet.table.rows.get(0)
    r.first.names := xs
    r.last.names.append(1)
    return 1
""",
            id="linked-parts-of-a-result-below-the-limit",
        ),
        pytest.param(
            """fn share(t: Tree) -> None:
    let g: list[int32] = []
    for a in t.kids:
        for b in a.kids:
            b.names := g
pure fn bad(xs: list[int32]) -> int32:
    let t = Tree()
    let a = Tree()
    let b = Tree()
    let c = Tree()
    a.kids.append(b)
    a.kids.append(c)
    t.kids.append(a)
    share(t)
    b.names := xs
    c.names.append(1)
    t.kids.get(0).kids.get(0).names.append(2)
    return 1
""",
            id="new-object-in-every-part-of-a-tree",
        ),
        pytest.param(
            """pure fn bad(p: list[int32]) -> int32:
    return match ([...p], p):
        (a, b) => push(b)
fn push(b: list[int32]) -> int32:
    b.append(1)
    return 1
""",
            id="match-on-a-tuple",
        ),
        pytest.param(
            """pure fn bad(p: list[int32]) -> int32:
    let x = [1]
    let y = p
    (x, y) := (y, x)
    x.append(1)
    return 1
""",
            id="swap-first",
        ),
        pytest.param(
            """pure fn bad(p: list[int32]) -> int32:
    let x = p
    let y = [1]
    (x, y) := (y, x)
    y.append(1)
    return 1
""",
            id="swap-second",
        ),
        pytest.param(
            """fn pair(p: list[int32]) -> tuple[list[int32], list[int32]]:
    return ([1], p)
pure fn bad(p: list[int32]) -> int32:
    let (a, b) = pair(p)
    b.append(1)
    return 1
""",
            id="tuple-of-a-callee",
        ),
        pytest.param(
            """fn pick(p: list[int32], c: bool) -> list[int32]:
    if c:
        return [1]
    return p
pure fn bad(p: list[int32]) -> int32:
    pick(p, false).append(1)
    return 1
""",
            id="second-returned-value",
        ),
    ],
)
def test_a_link_between_parts_is_kept(purity_errors, source: str) -> None:
    found = purity_errors(source)
    assert found and all(code in {"E0390", "E0391"} for code, *_ in found), found


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            """pure fn good(p: list[int32]) -> int32:
    return match ([...p], p):
        (a, b) => push(a)
fn push(b: list[int32]) -> int32:
    b.append(1)
    return 1
""",
            id="match-on-a-tuple",
        ),
        pytest.param(
            """fn pair(p: list[int32]) -> tuple[list[int32], list[int32]]:
    return ([1], p)
pure fn good(p: list[int32]) -> int32:
    let (a, b) = pair(p)
    a.append(1)
    return 1
""",
            id="tuple-of-a-callee",
        ),
        pytest.param(
            """pure fn good(xs: list[int32]) -> list[int32]:
    if xs.len() == 0:
        return xs
    let out: list[int32] = []
    out.append(0)
    return out
""",
            id="early-return",
        ),
        pytest.param(
            """fn read(room: Room) -> int64:
    let total = room.shelf.book.sheet.table.rows.len()
    for r in room.shelf.book.sheet.table.rows:
        total += r.first.names.len() + r.last.names.len()
    return total
pure fn good(xs: list[int32]) -> int64:
    let r = Row()
    r.first.names := xs
    r.last.names.append(1)
    let room = Room()
    room.shelf.book.sheet.table.rows.append(r)
    return read(room)
""",
            id="reads-below-the-limit",
        ),
    ],
)
def test_parts_that_are_told_apart_stay_pure(purity_errors, source: str) -> None:
    assert purity_errors(source) == []


RECURSIVE = """class N:
    pub v: int32 = 0
    pub kids: list[N] = []
fn f(a: N, b: N, k: int32) -> None:
    if k == 0:
        return None
    f(b, b, k - 1)
    a.v += 1
    g(N(), N(), k - 1)
fn g(a: N, b: N, k: int32) -> None:
    if k == 0:
        return None
    a.kids.append(b)
    f(b, a, k - 1)
pure fn p(x: N) -> int32:
    f(x, N(), 3)
    return 1
let shared: list[N] = []
let other: list[N] = shared
fn put(n: N) -> None:
    shared.append(n)
    other.append(n)
pure fn q(x: N) -> int64:
    put(x)
    return other.len() + shared.len()
"""


def test_a_change_behind_a_recursive_call_is_explained(purity_errors) -> None:
    """The first statement that changes the parameter is the call of the function by itself."""
    source = """fn count(tree: Tree, depth: int32) -> None:
    if depth > 0:
        count(tree, depth - 1)
    tree.names.append(1)
fn both(tree: Tree, depth: int32) -> None:
    if depth > 0:
        both(tree, depth - 1)
        count(tree, depth - 1)
fn take(change: Callable[Tree, int32, None] & {}) -> None:
    change(Tree(), 1)
fn main() -> None:
    take(count)
    take(both)
"""
    assert [code for code, *_ in purity_errors(source)] == ["E0393", "E0393"]


def test_the_order_of_a_hash_changes_no_message(tmp_path: Path) -> None:
    path = tmp_path / "main.sl"
    path.write_text(RECURSIVE)
    outputs = set()
    for seed in range(6):
        result = subprocess.run(
            [sys.executable, "-m", "src.main", str(path), "--check"],
            env={**os.environ, "PYTHONHASHSEED": str(seed)},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        outputs.add(result.stdout + result.stderr)
    assert len(outputs) == 1
    assert "E0391" in outputs.pop()

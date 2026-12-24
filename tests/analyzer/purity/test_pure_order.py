"""When a write runs: before a later statement gives the object to something else, or again after it."""

from __future__ import annotations

import pytest

from tests.analyzer.purity import programs

# docs/examples/04-expert/29-pure-functions.sl
HEADER = """class Leaf:
    pub v: list[int32] = [0]
class Two:
    pub a: Leaf = Leaf()
    pub b: Leaf = Leaf()
class Tree:
    pub left: Option[Tree] = None
    pub right: Option[Tree] = None
    pub leaf: Leaf = Leaf()
    pub kids: list[Tree] = []
"""


@pytest.fixture
def purity_errors(tmp_path):
    return lambda source: programs.errors(tmp_path, HEADER + source)


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            """pure fn bad(p: Leaf) -> int32:
    let k = Two()
    for i in range(2):
        k.a.v.append(1)
        k.a := p
    return 1
""",
            id="write-then-link-in-loop",
        ),
        pytest.param(
            """pure fn bad(p: Leaf) -> int32:
    let kept: list[Leaf] = [Leaf()]
    for i in range(3):
        let k = Two()
        k.a := kept.get(0)
        k.a.v.append(1)
        kept.set(0, p)
    return 1
""",
            id="link-through-a-list-in-loop",
        ),
        pytest.param(
            """fn link(k: Two, p: Leaf) -> int32:
    k.a := p
    return 1
fn no_link(k: Two, p: Leaf) -> int32:
    return 1
pure fn bad(p: Leaf) -> int32:
    let f = no_link
    for i in range(3):
        let k = Two()
        let n = f(k, p)
        k.a.v.append(1)
        f := link
    return 1
""",
            id="value-call-in-loop",
        ),
        pytest.param(
            """fn link(k: Two, p: Leaf) -> int32:
    k.a := p
    return 1
fn no_link(k: Two, p: Leaf) -> int32:
    return 1
class F:
    pub f: Callable[Two, Leaf, int32] = no_link
pure fn bad(p: Leaf) -> int32:
    let r = F()
    let go = lambda n: int32 -> int32 => inner(r, p)
    r.f := link
    return go(1)
fn inner(r: F, p: Leaf) -> int32:
    let k = Two()
    let f = r.f
    let n = f(k, p)
    k.a.v.append(1)
    return n
""",
            id="value-call-in-closure",
        ),
        pytest.param(
            """fn link(k: Two, p: Leaf) -> int32:
    k.a := p
    return 1
fn no_link(k: Two, p: Leaf) -> int32:
    return 1
class F:
    pub f: Callable[Two, Leaf, int32] = no_link
pure fn bad(p: Leaf) -> int32:
    let r = F()
    fn go() -> int32:
        let k = Two()
        let f = r.f
        let n = f(k, p)
        k.a.v.append(1)
        return n
    r.f := link
    return go()
""",
            id="value-call-in-local",
        ),
        pytest.param(
            """async fn fill(t: Two) -> int32:
    t.a.v.append(1)
    return 1
pure async fn bad(p: Leaf) -> int32:
    let k = Two()
    let t = spawn(fill(k))
    k.a := p
    return await t
""",
            id="task-then-store",
        ),
        pytest.param(
            """fn fill(t: Two) -> int32:
    t.a.v.append(1)
    return 1
pure fn bad(p: Leaf) -> Result[int32, PipelineError]:
    let k = Two()
    let s = iter([k]) |> transform(fill)
    k.a := p
    return Ok((try next(s)) ?? 0)
""",
            id="stage-then-store",
        ),
        pytest.param(
            """pure fn bad(p: Leaf) -> int32:
    let last = Two()
    for i in range(3):
        let k = Two()
        last.a.v.append(1)
        k.a := p
        last := k
    return 1
""",
            id="two-iterations",
        ),
        pytest.param(
            """fn deepest(t: Tree) -> Tree:
    let now = t
    loop now.kids.len() > 0:
        now := now.kids.get(0)
    return now
pure fn bad(p: Tree) -> int32:
    deepest(p).leaf.v.append(1)
    return 1
""",
            id="walk-writes",
        ),
        pytest.param(
            """fn deepest(t: Tree) -> Tree:
    let now = t
    loop now.kids.len() > 0:
        now := now.kids.get(0)
    return now
pure fn bad(p: Leaf) -> int32:
    let t = Tree()
    let k = Tree()
    let j = Tree()
    k.kids.append(j)
    t.kids.append(k)
    let d = deepest(t)
    d.leaf := p
    j.leaf.v.append(1)
    return 1
""",
            id="walk-links",
        ),
        pytest.param(
            """fn deep_kids(t: Tree) -> list[Tree]:
    let now = t
    loop now.kids.len() > 0:
        now := now.kids.get(0)
    return now.kids
pure fn bad(p: Tree) -> int32:
    let t = Tree()
    let k = Tree()
    let j = Tree()
    k.kids.append(j)
    t.kids.append(k)
    deep_kids(t).append(p)
    j.kids.get(0).leaf.v.append(1)
    return 1
""",
            id="walk-list",
        ),
        pytest.param(
            """fn both(t: Tree, u: Tree, c: bool) -> list[Tree]:
    let now = c ? t : u
    loop now.kids.len() > 0:
        now := now.kids.get(0)
    return now.kids
pure fn bad(p: Tree) -> int32:
    let t = Tree()
    let k = Tree()
    k.kids.append(p)
    t.kids.append(k)
    both(Tree(), t, false).append(Tree())
    return 1
""",
            id="two-params-walk",
        ),
    ],
)
def test_a_write_that_can_run_after_a_store_is_an_error(purity_errors, source: str) -> None:
    found = purity_errors(source)
    assert found and all(code in {"E0390", "E0391"} for code, *_ in found), found


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            """fn chunks(xs: list[Leaf]) -> Iterator[list[Leaf]]:
    let c: list[Leaf] = []
    for x in xs:
        c.append(x)
        if c.len() > 2:
            yield c
            c := []
    yield c
pure fn good(xs: list[Leaf]) -> Result[list[list[Leaf]], PipelineError]:
    let out: list[list[Leaf]] = []
    for c in chunks(xs):
        c.reverse()
        out.append(c)
    out.get(0).append(Leaf())
    return Ok(out)
""",
            id="chunk-objects",
        ),
        pytest.param(
            """fn leaves(t: Tree) -> Iterator[Leaf]:
    yield t.leaf
    for k in t.kids:
        yield from leaves(k)
pure fn good(t: Tree) -> Result[list[Leaf], PipelineError]:
    let out: list[Leaf] = []
    for l in leaves(t):
        if l.v.len() > 1:
            out.append(l)
    return Ok(out)
""",
            id="generator-of-params",
        ),
        pytest.param(
            """fn insert(t: Tree, l: Leaf) -> Tree:
    let made = Tree()
    made.leaf := t.leaf
    made.kids := [...t.kids]
    let k = Tree()
    k.leaf := l
    made.kids.append(k)
    return made
pure fn good(t: Tree, xs: list[Leaf]) -> Tree:
    let now = t
    for x in xs:
        now := insert(now, x)
    return now
""",
            id="tree-insert",
        ),
        pytest.param(
            """fn put(t: Tree, l: Leaf) -> None:
    let now = t
    loop now.kids.len() > 0:
        now := now.kids.get(0)
    let k = Tree()
    k.leaf := l
    now.kids.append(k)
pure fn good(xs: list[Leaf]) -> Tree:
    let root = Tree()
    for x in xs:
        put(root, x)
    return root
""",
            id="own-tree",
        ),
        pytest.param(
            """fn visit(t: Tree, seen: list[Leaf], out: list[int64]) -> None:
    seen.append(t.leaf)
    out.append(t.leaf.v.len())
    for k in t.kids:
        visit(k, seen, out)
pure fn good(t: Tree) -> list[int64]:
    let seen: list[Leaf] = []
    let out: list[int64] = []
    visit(t, seen, out)
    return out
""",
            id="graph-visited",
        ),
        pytest.param(
            """pure fn good(xs: list[Leaf]) -> list[Leaf]:
    let out = [...xs]
    let one = Leaf()
    one.v.append(1)
    out.append(one)
    return out
""",
            id="new-item-in-a-copied-list",
        ),
        pytest.param(
            """pure fn good(xs: list[Leaf]) -> list[Leaf]:
    let out = [...xs]
    for i in range(3):
        let one = Leaf()
        one.v := [1]
        one.v.append(i)
        out.append(one)
    return out
""",
            id="new-items-in-a-loop",
        ),
    ],
)
def test_a_new_object_can_change_before_it_is_stored(purity_errors, source: str) -> None:
    assert purity_errors(source) == []

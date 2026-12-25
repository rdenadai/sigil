"""Changes that happen after a function returned: in a generator, a lazy stage or a task, whose object the caller has."""

from __future__ import annotations

import pytest

from tests.analyzer.purity import programs

# docs/examples/04-expert/29-pure-functions.sl
HEADER = """class Box:
    pub v: list[int32] = []
class Two:
    pub a: Box = Box()
    pub b: Box = Box()
fn boxes() -> Iterator[Box]:
    let b = Box()
    yield b
    b.v.append(1)
    yield b
fn grow(b: Box) -> Iterator[int32]:
    yield 1
    b.v.append(1)
    yield 2
fn bump(b: Box) -> Box:
    b.v.append(1)
    return b
async fn later(b: Box) -> int32:
    b.v.append(1)
    return 1
"""


@pytest.fixture
def purity_errors(tmp_path):
    return lambda source: programs.errors(tmp_path, HEADER + source)


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            """pure fn bad(xs: list[int32]) -> Result[int32, PipelineError]:
    for b in boxes():
        b.v := xs
    return Ok(1)
""",
            id="generator",
        ),
        pytest.param(
            """class Maker:
    pub n: int32 = 0
    pub fn boxes(self) -> Iterator[Box]:
        let b = Box()
        yield b
        b.v.append(self.n)
        yield b
pure fn bad(xs: list[int32]) -> Result[int32, PipelineError]:
    let m = Maker()
    for b in m.boxes():
        b.v := xs
    return Ok(1)
""",
            id="generator-method",
        ),
        pytest.param(
            """fn every() -> Iterator[Box]:
    yield from boxes()
pure fn bad(xs: list[int32]) -> Result[int32, PipelineError]:
    for b in every():
        b.v := xs
    return Ok(1)
""",
            id="generator-of-a-generator",
        ),
        pytest.param(
            """fn twos() -> Iterator[Two]:
    let t = Two()
    yield t
    t.b.v.append(1)
    yield t
pure fn bad(xs: list[int32]) -> Result[int32, PipelineError]:
    for t in twos():
        t.b.v := xs
    return Ok(1)
""",
            id="generator-part-of-a-part",
        ),
        pytest.param(
            """fn twos() -> Iterator[Two]:
    let t = Two()
    yield t
    t.b.v.append(1)
    yield t
pure fn bad(other: Box) -> Result[int32, PipelineError]:
    for t in twos():
        t.b := other
    return Ok(1)
""",
            id="generator-object-above",
        ),
        pytest.param(
            """fn give(b: Box, xs: list[int32]) -> None:
    b.v := xs
pure fn bad(xs: list[int32]) -> Result[int32, PipelineError]:
    for b in boxes():
        give(b, xs)
    return Ok(1)
""",
            id="generator-stored-by-a-callee",
        ),
        pytest.param(
            """class Keep:
    pub box: Box = Box()
    pub it: Iterator[int32] = grow(Box())
fn keep() -> Keep:
    let k = Keep()
    let b = Box()
    k.box := b
    k.it := grow(b)
    return k
pure fn bad(xs: list[int32]) -> Result[int32, PipelineError]:
    let k = keep()
    k.box.v := xs
    let sum = 0
    for n in k.it:
        sum += n
    return Ok(sum)
""",
            id="object-with-its-own-generator",
        ),
        pytest.param(
            """fn stages() -> Iterator[Box]:
    let b = Box()
    return iter([b, b]) |> transform(bump)
pure fn bad(xs: list[int32]) -> Result[int64, PipelineError]:
    let it = stages()
    let b = (try next(it)) ?? Box()
    b.v := xs
    let c = (try next(it)) ?? Box()
    return Ok(c.v.len())
""",
            id="lazy-stage",
        ),
        pytest.param(
            """fn stages() -> Iterator[Box]:
    let b = Box()
    return iter([1, 2]) |> transform(lambda n: int32 => bump(b))
pure fn bad(xs: list[int32]) -> Result[int64, PipelineError]:
    let it = stages()
    let b = (try next(it)) ?? Box()
    b.v := xs
    let c = (try next(it)) ?? Box()
    return Ok(c.v.len())
""",
            id="lazy-stage-with-a-captured-object",
        ),
        pytest.param(
            """async fn mk() -> Box:
    let b = Box()
    let t = spawn(later(b))
    return b
pure async fn bad(xs: list[int32]) -> int32:
    let b = await mk()
    b.v := xs
    return 1
""",
            id="spawned-task",
        ),
        pytest.param(
            """class Work:
    pub box: Box = Box()
    pub task: Task[int32] = later(Box())
fn mk() -> Work:
    let w = Work()
    let b = Box()
    w.box := b
    w.task := later(b)
    return w
pure async fn bad(xs: list[int32]) -> int32:
    let w = mk()
    w.box.v := xs
    return await w.task
""",
            id="cold-task",
        ),
        pytest.param(
            """fn hold(t: Two) -> Result[None, PipelineError]:
    for b in boxes():
        t.a := b
    return Ok(None)
pure fn bad(xs: list[int32]) -> int32:
    let t = Two()
    let _ = hold(t)
    t.a.v := xs
    return 1
""",
            id="object-put-in-a-parameter",
        ),
        pytest.param(
            """pure fn bad(make: Callable[int32, Iterator[Box]] & {}, xs: list[int32]) -> Result[int32, PipelineError]:
    for b in make(1):
        b.v := xs
    return Ok(1)
""",
            id="generator-known-by-its-type",
        ),
    ],
)
def test_a_later_change_of_a_stored_parameter_is_an_error(purity_errors, source: str) -> None:
    found = purity_errors(source)
    assert {code for code, *_ in found} & {"E0390", "E0391"}, found
    assert all(code in {"E0390", "E0391"} for code, *_ in found), found


def test_a_generator_can_call_what_its_caller_stored(purity_errors) -> None:
    source = """fn noisy(x: int32) -> int32:
    print(x)
    return x
fn quiet(x: int32) -> int32:
    return x
class Run:
    pub f: Callable[int32, int32] = quiet
fn runs() -> Iterator[Run]:
    let r = Run()
    yield r
    let f = r.f
    let n = f(1)
    yield r
pure fn bad() -> Result[int32, PipelineError]:
    for r in runs():
        r.f := noisy
    return Ok(1)
"""
    assert [code for code, *_ in purity_errors(source)] == ["E0390"]


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            """pure fn chunks(xs: list[int32], size: int64) -> Iterator[list[int32]]:
    let chunk: list[int32] = []
    for x in xs:
        chunk.append(x)
        if chunk.len() == size:
            yield chunk
            chunk := []
    if chunk.len() > 0:
        yield chunk
pure fn longest(xs: list[int32]) -> Result[list[int32], PipelineError]:
    let best = xs
    let kept: list[list[int32]] = []
    for chunk in chunks(xs, 3):
        kept.append(chunk)
        if chunk.len() > best.len():
            best := chunk
    return Ok(best)
""",
            id="chunks",
        ),
        pytest.param(
            """pure fn sizes(xs: list[int32]) -> Result[list[int64], PipelineError]:
    let out: list[int64] = []
    for b in boxes():
        out.append(b.v.len())
    return Ok(out)
""",
            id="only-reads-the-objects",
        ),
        pytest.param(
            """pure fn grown(xs: list[int32]) -> Result[list[int32], PipelineError]:
    let b = Box()
    for n in grow(b):
        b.v.append(n)
    return Ok([...b.v, ...xs])
""",
            id="own-object",
        ),
        pytest.param(
            """pure async fn wait(xs: list[int32]) -> int32:
    let b = Box()
    let n = await later(b)
    b.v := [...xs]
    return n
""",
            id="own-task",
        ),
    ],
)
def test_a_later_change_of_a_new_object_stays_pure(purity_errors, source: str) -> None:
    assert purity_errors(source) == []


def test_a_store_in_a_collapsed_part_of_a_generator_is_changed_later(tmp_path) -> None:
    """The caller stores in the same collapsed part that the generator changes after the next `next`."""
    source = """class Leaf:
    pub xs: list[int32] = [0]
class Tree:
    pub leaf: Leaf = Leaf()
    pub kids: list[Tree] = []
fn last(t: Tree) -> Tree:
    let found = t
    for kid in t.kids:
        found := kid
    return found
fn leaves() -> Iterator[Leaf]:
    let tree = Tree()
    yield tree.leaf
    last(tree).leaf.xs.append(1)
    yield tree.leaf
pure fn bad(values: list[int32]) -> Result[None, PipelineError]:
    let source = leaves()
    let first = (try next(source)) ?? Leaf()
    first.xs := values
    let second = (try next(source)) ?? Leaf()
    return Ok(None)
"""
    assert [code for code, *_ in programs.errors(tmp_path, source)] == ["E0391"]

"""Records that hold many other records inline; coverage program: docs/examples/03-advanced/15-records.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# A `Page` has far more parts than MAX_INLINE_PARTS, so its owners call the shared functions.
RECORDS = """record Leaf:
    name: string
    tags: list[string]
    extra: EXTRA
record Row:
    a: Option[Leaf]
    b: Result[Leaf, string]
    c: tuple[Leaf, Option[string], int32]
    d: Union[string, int32, Leaf]
    e: map[string, list[int32]]
record Page:
    first: Option[Row]
    second: Result[Row, Leaf]
    both: tuple[Row, Option[Row]]
record Book[T]:
    page: Page
    more: Option[Page]
    mark: T
fn leaf(s: string) -> Leaf:
    return Leaf { name: `{s}!`, tags: [`{s}1`, `{s}2`], extra: VALUE }
fn row(s: string, full: bool) -> Row:
    if full:
        return Row { a: leaf(s), b: Ok(leaf(`{s}b`)), c: (leaf(`{s}c`), `{s}o`, 1), d: leaf(`{s}d`), e: {s: [1]} }
    return Row { a: None, b: Err(`{s}e`), c: (leaf(`{s}c`), None, 2), d: `{s}u`, e: {} }
fn page(s: string, full: bool) -> Page:
    let other: Result[Row, Leaf] = Err(leaf(`{s}x`))
    if full:
        return Page { first: row(s, true), second: Ok(row(s, false)), both: (row(s, false), row(s, true)) }
    return Page { first: None, second: other, both: (row(s, true), None) }
"""
# A collection cannot hold a complex value.
LISTED = """    let pile = [a, b, c]
    pile.append(v)
    pile.set(0, b)
    print(pile.contains(v))
    let last: Option[Page] = v
    print(pile.pop() == last)
"""
PROGRAM = """class Shelf:
    pub book: Book[string]
    fn new(book: Book[string]):
        self.book = book
fn choose(p: Page, q: Page, first: bool) -> Page:
    return first ? p : q
fn load(ok: bool) -> Result[Book[string], Page]:
    if not ok:
        return Err(page('bad', true))
    return Ok(Book { page: page('ok', true), more: page('m', false), mark: `m{1}` })
fn twice(ok: bool) -> Result[string, Page]:
    let kept = page('kept', true)
    let book = try load(ok)
    let (_, last) = kept.both
    let end = last?.a?.name ?? 'none'
    return Ok(`{book.mark}{end}`)
fn pages(n: int32) -> Iterator[Page]:
    for i in range(n):
        let p = page(`g{i}`, i % 2 == 0)
        yield p
fn name(p: Page) -> string:
    let start = p.first?.a?.name
    let other = match p.second:
        Err(l) => l.name
        Ok(_) => 'other'
    return start ?? other
fn show(r: Result[string, Page]) -> None:
    match r:
        Ok(s) => print(s)
        Err(p) => print(name(p))
effect Pick:
    fn pick(p: Page) -> Page:
        ...
fn performs() -> string & {Pick}:
    let p = perform Pick.pick(page('e', true))
    return name(p)
fn main() -> Result[None, PipelineError]:
    let a = page('a', true)
    let b = page('b', false)
    let c = choose(a, b, false)
    print(`{name(a)} {name(b)} {name(c)}`)
    print(a == a and a != b and b == c)
    let v = a
    v := b
    v := page('v', true)
    print(name(v))
    let shelf = Shelf(Book { page: a, more: None, mark: 'x' })
    shelf.book := Book { ...shelf.book, more: b }
    print(name(shelf.book.more ?? a))
LISTED    for p in pages(3):
        if name(p) == 'g1x!':
            continue
        print(name(p))
    show(twice(true))
    show(twice(false))
    let f: Callable[int32, string] = lambda n => name(a)
    print(f(1))
    let h = handle performs():
        effect Pick.pick(p) => resume p
    print(h)
    let g = handle performs():
        effect Pick.pick(p) => abort name(b)
    print(g)
    return Ok(None)
"""


@pytest.mark.parametrize(
    ("extra", "value"),
    [("int32", "7"), ("complex", "1.0 + 2.0i")],
    ids=["plain", "complex"],
)
def test_large_records_keep_and_release_each_part(tmp_path: Path, extra: str, value: str) -> None:
    listed = LISTED if extra != "complex" else "    print(true)\n    print(true)\n"
    source = RECORDS.replace("EXTRA", extra).replace("VALUE", value) + PROGRAM.replace("LISTED", listed)
    expected = "a! bx! bx!\ntrue\nv!\nbx!\ntrue\ntrue\ng0!\ng2!\nm1kept!\nbad!\na!\ne!\nbx!\n"
    run_with_asan(tmp_path, source, expected)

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


# `Row`, `Page` and `Tower` are too large for a field, so a record stores them in cells that its copies share.
TOWERS = """record Leaf:
    name: string
    tags: tuple[string, ...]
    size: int64
record Row[T]:
    a: Leaf
    b: Option[Leaf]
    c: Result[Leaf, string]
    mark: T
record Page:
    rows: Row[string]
    size: int32 = 3
    back: Option[Row[string]] = None
    side: Union[string, Row[string]] = 'side'
    pair: tuple[Row[string], int32]
record Rest:
    size: int32
    back: Option[Row[string]]
    pair: tuple[Row[string], int32]
record Tower:
    page: Page
    top: Option[Page]
    also: Result[Page, string]
record Styled:
    row: Row[string] = Row[string] { a: leaf('d'), b: None, c: Err('d'), mark: 'default' }
    n: int32
protocol HasRow:
    row: Row[string]
class Desk:
    pub tower: Tower
    fn new(tower: Tower):
        self.tower = tower
fn leaf(s: string) -> Leaf:
    return Leaf { name: `{s}!`, tags: (`{s}1`, s), size: len(s) }
fn row(s: string) -> Row[string]:
    return Row[string] { a: leaf(s), b: leaf(`{s}b`), c: Err(`{s}e`), mark: `m{s}` }
fn page(s: string) -> Page:
    return Page { rows: row(s), pair: (row(`{s}p`), 1) }
fn tower(s: string) -> Tower:
    return Tower { page: page(s), top: page(`{s}t`), also: Ok(page(`{s}o`)) }
fn wrap[T](value: T, base: Leaf) -> Row[T]:
    return Row[T] { a: base, b: None, c: Ok(base), mark: value }
fn pair_name(p: Page) -> string:
    let (first, _) = p.pair
    return first.a.name
fn row_name(it: HasRow) -> string:
    return it.row.mark
fn describe(t: Tower) -> string:
    return match t:
        Tower { page: Page { rows: Row { mark: 'mx', a, ..._ }, ..._ }, ..._ } => `x {a.name}`
        Tower { top: Page { pair: (Row { mark, ..._ }, n), ..._ }, ..._ } if n > 0 => `top {mark}`
        _ => 'none'
fn main() -> None:
    let a = tower('a')
    let b = Tower { ...a, top: None }
    print(a == a and a != b and b == Tower { ...b })
    let c = Tower { ...a, page: Page { ...a.page, size: 4 } }
    print(`{c.page.size} {a.page.size} {c.page.rows.mark} {pair_name(c.page)}`)
    print(describe(a))
    print(describe(tower('x')))
    print(describe(b))
    let seen: map[Tower, int32] = {a: 1, b: 2, c: 3}
    print(seen.get(tower('a'), 0))
    print(seen.get(Tower { ...tower('a'), top: None }, 0))
    print(a.page.rows)
    let Tower { page: Page { rows, side, ...left: Rest }, top, ..._ } = tower('q')
    print(`{rows.mark} {len(left.pair)} {left.size} {top?.rows?.mark ?? 'no'}`)
    print(side)
    let held = rows
    Page { rows: held, ..._ } := page('z')
    print(`{held.mark} {rows.mark}`)
    print(row_name(Styled { n: 1 }))
    print(row_name(Styled { row: held, n: 1 }))
    let views: list[HasRow] = [Styled { n: 1 }, Styled { n: 2, row: rows }]
    for view in views:
        print(view.row.a.name)
    let desk = Desk(a)
    desk.tower := c
    desk.tower := Tower { ...desk.tower, top: Page { ...page('w'), side: rows } }
    match desk.tower.top?.side:
        Row { mark } => print(mark)
        _ => print('no')
    print(wrap(wrap(5, leaf('g')), leaf('h')).mark.mark)
    let pages = [a.page, b.page]
    pages.append(c.page)
    print(len(pages))
    print(pages.get(2) == c.page)
"""
TOWERS_OUTPUT = """true
4 3 ma ap!
top matp
x x!
none
1
2
Row { a: Leaf { name: a!, tags: (a1, a), size: 1 }, b: Leaf { name: ab!, tags: (ab1, ab), size: 2 }, c: Err(ae), mark: ma }
mq 2 3 mqt
side
mz mq
default
mz
d!
q!
mq
5
3
true
"""  # noqa: E501


def test_records_that_share_the_cells_of_large_fields_stay_apart(tmp_path: Path) -> None:
    run_with_asan(tmp_path, TOWERS, TOWERS_OUTPUT)


def test_a_large_field_keeps_a_copy_of_a_list(tmp_path: Path) -> None:
    source = """record Leaf:
    names: list[string]
    first: Option[string]
    other: Result[string, string]
record Row:
    a: Leaf
    b: Leaf
    c: Leaf
record Page:
    row: Row
    note: string
fn main() -> None:
    let names = [`a{1}`]
    let leaf = Leaf { names: names, first: `f{1}`, other: Ok('o') }
    let row = Row { a: leaf, b: leaf, c: Leaf { ...leaf, first: None } }
    let page = Page { row: row, note: 'n' }
    names.append('b')
    let pages = [page, Page { ...page, note: 'm' }]
    let second = Page { row: Row { ...row, c: Leaf { names: names, first: None, other: Err('e') } }, note: 'n' }
    pages.append(second)
    for one in pages:
        print(`{one.note} {one.row.a.names} {one.row.c.names} {one.row.c.first ?? 'none'}`)
    print(pages.get(0) == page and pages.get(0) != second)
"""
    run_with_asan(tmp_path, source, "n [a1] [a1] none\nm [a1] [a1] none\nn [a1] [a1, b] none\ntrue\n")


def test_variants_of_an_enum_and_objects_hold_large_records(tmp_path: Path) -> None:
    source = """enum Deep:
    Leaf
    One { row: Row, next: Deep }
    Two { row: Row, more: Option[Row], n: int32 }
record Small:
    a: Option[string]
    b: Result[string, string]
    c: Option[int64]
record Row:
    x: Small
    y: Small
    z: Small
protocol Named:
    fn name(self) -> string:
        ...
class Cat:
    pub row: Row
    fn new(row: Row):
        self.row = row
    fn name(self) -> string:
        return self.row.x.a ?? 'none'
fn small(s: string) -> Small:
    return Small { a: `{s}!`, b: Err(s), c: None }
fn row(s: string) -> Row:
    return Row { x: small(s), y: small(`{s}y`), z: small(`{s}z`) }
fn text(d: Deep) -> string:
    return match d:
        Leaf => 'leaf'
        One { row, next } => `{row.y.a ?? 'no'} {text(next)}`
        Two { row, more, ..._ } => `{row.z.a ?? 'no'} {more?.x?.a ?? 'no'}`
fn main() -> None:
    let d = Deep.One { row: row('a'), next: Deep.Two { row: row('b'), more: row('c'), n: 1 } }
    print(text(d))
    print(d == Deep.One { row: row('a'), next: Deep.Two { row: row('b'), more: None, n: 1 } })
    print(d)
    let cat: Named = Cat(row('q'))
    print(cat.name())
"""

    def row(name: str) -> str:
        parts = (f"{key}: Small {{ a: {text}!, b: Err({text}), c: None }}" for key, text in zip("xyz", texts(name)))
        return f"Row {{ {', '.join(parts)} }}"

    def texts(name: str) -> tuple[str, ...]:
        return name, f"{name}y", f"{name}z"

    deep = f"One {{ row: {row('a')}, next: Two {{ row: {row('b')}, more: {row('c')}, n: 1 }} }}"
    run_with_asan(tmp_path, source, f"ay! bz! c!\nfalse\n{deep}\nq!\n")


def test_modules_and_tasks_agree_on_the_cells_of_a_record(tmp_path: Path) -> None:
    (tmp_path / "shapes.sl").write_text(
        """export record Small[T]:
    a: Option[T]
    b: Result[T, string]
    c: Option[string]
export record Row:
    x: Small[string]
    y: Small[int32]
    z: Small[string]
    w: Small[int32]
export record Page:
    row: Row
    more: Option[Row]
export fn row(s: string) -> Row:
    let text = Small[string] { a: `{s}!`, b: Err(s), c: None }
    let number = Small[int32] { a: 1, b: Ok(2), c: s }
    return Row { x: text, y: number, z: text, w: number }
export fn first(p: Page) -> string:
    return `{p.row.x.a ?? 'no'} {p.more?.w?.c ?? 'no'}`
"""
    )
    source = """import std.files.io as io
import std.chrono.time as time
from shapes import Page, Row, first, row
async fn later(p: Page) -> Page:
    await time.sleep(time.milliseconds(1))
    return Page { ...p, more: row('later') }
async fn main() -> None:
    let p = Page { row: row('a'), more: None }
    let q = await later(p)
    print(first(p))
    print(first(q))
    print(q.row == p.row and q == Page { row: row('a'), more: row('later') })
"""
    run_with_asan(tmp_path, source, "a! no\na! later\ntrue\n")


def test_a_type_of_the_program_can_have_the_name_cell(tmp_path: Path) -> None:
    source = """enum cell[T]:
    One { v: T }
record Big:
    a: tuple[string, string, string, string, string, string]
    b: tuple[string, string, string, string, string, string]
    c: tuple[string, string, string, string, string, string]
record Holder:
    big: Big
    box: cell[Big]
fn big(s: string) -> Big:
    let t = (`{s}1`, 'b', 'c', 'd', 'e', 'f')
    return Big { a: t, b: t, c: t }
fn main() -> None:
    let first = Holder { big: big('x'), box: cell.One { v: big('y') } }
    let same = Holder { big: big('x'), box: cell.One { v: big('y') } }
    print(first == same)
    let seen: map[Holder, int32] = {first: 1}
    print(seen.get(same, 0))
"""
    run_with_asan(tmp_path, source, "true\n1\n")


def test_an_operand_that_fails_and_a_second_resume_keep_the_cells(tmp_path: Path) -> None:
    source = """record Big:
    s: string
    a: tuple[string, string, string, string, string, string]
    b: tuple[string, string, string, string, string, string]
    c: tuple[string, string, string, string, string, string]
record Two:
    x: Big
    y: Big
    n: int32
effect Ask:
    fn n(b: Big) -> int32:
        ...
fn big(s: string) -> Big:
    let t = (`{s}1`, 'b', 'c', 'd', 'e', 'f')
    return Big { s: `{s}0`, a: t, b: t, c: t }
fn number(good: bool) -> Result[int32, string]:
    return good ? Ok(1) : Err('no')
fn two(good: bool) -> Result[Two, string]:
    return Ok(Two { x: big('x'), y: big('y'), n: try number(good) })
fn work() -> string & {Ask}:
    let kept = big('k')
    let t = Two { x: kept, y: big('z'), n: perform Ask.n(kept) }
    return `{t.x.s}{t.y.s}{t.n}`
fn main() -> None:
    match two(false):
        Ok(_) => print('made')
        Err(e) => print(e)
    print(two(true) == two(true))
    print(handle work():
        effect Ask.n(b):
            let first = resume 1
            let second = resume 2
            return `{first}|{second}|{b.s}`)
"""
    run_with_asan(tmp_path, source, "no\ntrue\nk0z01|k0z02|k0\n")


def test_order_equality_and_hash_read_the_content_of_a_shared_cell(tmp_path: Path) -> None:
    names = [f"f{index}" for index in range(18)]
    fields = "\n".join(f"    {name}: int64" for name in names[:-1])
    source = f"""@derive(Comparable)
record Large:
{fields}
    f17: string
@derive(Comparable)
record Middle:
    first: Large
    second: Large
@derive(Comparable)
record Outer:
    id: int32
    left: Middle
    right: Middle
@derive(Comparable)
enum Item:
    None0
    Held {{ outer: Outer, last: Large }}

fn large(n: int64) -> Large:
    return Large {{ {", ".join(f"{name}: 7" for name in names[:-2])}, f16: n, f17: `t{{n}}` }}

fn outer(n: int64) -> Outer:
    return Outer {{ id: 1, left: Middle {{ first: large(0), second: large(0) }}, right: Middle {{ first: large(0), second: large(n) }} }}

fn item(n: int64) -> Item:
    return Item.Held {{ outer: outer(0), last: large(n) }}

fn compare[T: Comparable](a: T, b: T) -> string:
    return `{{a < b}} {{a <= b}} {{a > b}} {{a >= b}}`

fn main() -> None:
    for n in [1, 2, 3]:
        print(compare(outer(2), outer(n)))
        print(compare(item(2), item(n)))
        print(compare((1, outer(2)), (1, outer(n))))
        print(`{{outer(2) == outer(n)}} {{item(2) == item(n)}}`)
    let xs = [outer(3), outer(1), outer(2), outer(1)]
    xs.sort()
    print(`{{xs.get(0) == outer(1)}} {{xs.get(1) == outer(1)}} {{xs.get(2) == outer(2)}} {{xs.get(3) == outer(3)}}`)
    print(`{{min(outer(2), outer(1)) == outer(1)}} {{max(outer(2), outer(1)) == outer(2)}}`)
    print({{outer(1), outer(2), outer(1)}}.len())
    print({{item(1): 'one'}}.get(item(1), 'none'))
"""
    greater, equal, less = "false false true true", "false true false true", "true true false false"
    expected = "".join(
        f"{order}\n" * 3 + f"{same} {same}\n" for order, same in ((greater, "false"), (equal, "true"), (less, "false"))
    )
    run_with_asan(tmp_path, source, expected + "true true true true\ntrue true\n2\none\n")

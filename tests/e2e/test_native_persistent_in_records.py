"""Persistent collections in records, enums and tuples: what is shared, what is copied, and how they compare.

Coverage program: docs/examples/02-intermediate/23-persistent-collections.sl.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, asan_binary, compile_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]
IMPORT = "from std.data.collections import PersistentMap, PersistentSet, PersistentVector\n\n"


def test_a_record_shares_elements_that_cannot_change(tmp_path: Path) -> None:
    source = """record State:
    numbers: PersistentVector[int32]
    rows: PersistentVector[tuple[string, list[int32]]]
    lists: PersistentVector[list[int32]]

fn main() -> None:
    let numbers = PersistentVector([1])
    let rows = PersistentVector([('a', [1])])
    let lists = PersistentVector([[1]])
    let state = State { numbers: numbers, rows: rows, lists: lists }
    print(`{state.numbers is numbers} {state.rows is rows} {state.lists is lists}`)
    let next = State { ...state, numbers: numbers.append(2) }
    print(`{next.rows is rows} {next.lists is state.lists} {next.numbers.len()}`)
"""
    run_with_asan(tmp_path, IMPORT + source, "true true false\ntrue true 2\n")


def test_tuples_generic_records_unions_and_protocols(tmp_path: Path) -> None:
    source = """class Person:
    pub name: string
    fn new(name: string):
        self.name = name

protocol Sized2:
    fn len(self) -> int64:
        ...

class Other:
    pub fn len(self) -> int64:
        return 1

fn show(value: tuple[PersistentVector[Person], int32]) -> string:
    let (people, n) = value
    return `{people.get(0).name} {n}`

fn pair[A, B](a: A, b: B) -> tuple[A, B]:
    return (a, b)

record Box[T]:
    items: PersistentVector[T]
    extra: Union[PersistentSet[int32], string]
    result: Result[PersistentMap[string, int32], string]

fn grow[T](box: Box[T], item: T) -> Box[T]:
    return Box { ...box, items: box.items.append(item) }

fn main() -> None:
    let ana = Person('ana')
    let people = PersistentVector([ana])
    let held = (people, 1)
    ana.name := 'eva'
    print(show(held))
    print(people.get(0).name)
    let again = (held, 2)
    let (inner, _) = again
    print(show(inner))
    let (alive, _) = held
    print(alive.append(Person('new')).get(1).name)
    let a: Sized2 = PersistentVector([1, 2])
    let b: Sized2 = PersistentVector([1, 2])
    let c: Sized2 = Other()
    let d: Sized2 = PersistentVector([2])
    print(`{a == b} {a == c} {c == c} {a == d} {c == a}`)
    let ps: set[Sized2] = {a, b, c, d}
    print(ps.len())
    let box = Box[int32] { items: PersistentVector([1]), extra: PersistentSet({1}), result: Ok(PersistentMap({'a': 1})) }
    let more = grow(box, 2)
    print(more == grow(box, 2))
    print(more == box)
    print(more)
    match more.extra:
        s: PersistentSet[int32] => print(s.len())
        s: string => print(s)
    match more.result:
        Ok(m) => print(m.get('a', 0))
        Err(e) => print(e)
    let (p, q) = pair(more.items, 'x')
    print(`{p.len()} {q}`)
    let nested = PersistentVector([PersistentVector([1]), PersistentVector([2])])
    let t = (nested, 0)
    print(t == (PersistentVector([PersistentVector([1]), PersistentVector([2])]), 0))
    print({t: 5}.get((nested.append(PersistentVector([3])).pop(), 0), -1))
    let j = any(more, box)
    print(j == box)
"""
    expected = (
        "ana 1\neva\nana 1\nnew\ntrue false true false false\n3\ntrue\nfalse\n"
        "Box { items: PersistentVector, extra: PersistentSet, result: Ok(PersistentMap) }\n"
        "1\n1\n2 x\ntrue\n5\nany(false, true)\n"
    )
    run_with_asan(tmp_path, IMPORT + source, expected)


def test_module_variables_effects_generators_and_async(tmp_path: Path) -> None:
    source = """record State:
    log: PersistentVector[string] = PersistentVector(['start'])
    count: int32 = 0

const FIRST: State = State {}
let current: State = State {}

effect Choose:
    fn pick() -> int32:
        ...

fn step(state: State) -> list[State] & {Choose}:
    let n = perform Choose.pick()
    return [State { ...state, log: state.log.append(`n{n}`), count: state.count + n }]

fn both(state: State) -> list[State]:
    return handle step(state):
        effect Choose.pick():
            let one = resume 1
            let two = resume 2
            return [...one, ...two]

fn states(start: State) -> Iterator[State]:
    let state = start
    for i in range(3):
        state := State { ...state, log: state.log.append(`{i}`) }
        yield state

async fn later(state: State) -> State:
    return State { ...state, log: state.log.append('async') }

async fn main() -> Result[None, PipelineError]:
    current := State { ...current, log: current.log.append('main') }
    print(current.log.to_list())
    print(FIRST.log.to_list())
    for s in both(current):
        print(s.log.to_list())
    for s in states(current):
        print(s.log.len())
    let done = await later(current)
    print(done.log.to_list())
    let undo = [current, done]
    let last = undo.pop()
    print(undo.contains(current))
    let f = lambda => done.log.len()
    print(f())
    return Ok(None)
"""
    expected = "[start, main]\n[start]\n[start, main, n1]\n[start, main, n2]\n3\n4\n5\n[start, main, async]\ntrue\n3\n"
    run_with_asan(tmp_path, IMPORT + source, expected)


def test_collections_of_them_and_elements_that_change(tmp_path: Path) -> None:
    source = """class P:
    pub n: int32
    fn new(n: int32):
        self.n = n
    pub fn state(self) -> S:
        let v = PersistentVector([self.n])
        return S { v: v, ts: (v,) }

record S:
    v: PersistentVector[int32]
    fs: list[PersistentVector[int32]] = []
    ts: tuple[PersistentVector[int32], ...]
    m: map[string, PersistentVector[int32]] = {}
    u: Union[int32, PersistentVector[int32], PersistentVector[string]] = 1
    k: map[PersistentSet[int32], int32] = {}

fn twice[T](x: T) -> tuple[T, T]:
    return (x, x)

fn main() -> None:
    let s = P(3).state()
    let l = [s.v, s.v.append(4)]
    let r = S { ...s, fs: l, ts: (s.v, s.v), m: {'a': s.v}, u: s.v, k: {PersistentSet({1}): 2} }
    l.append(s.v)
    print(r.fs.len())
    print(r.ts.len())
    print(r == S { ...s, fs: [s.v, s.v.append(4)], ts: (s.v, s.v), m: {'a': s.v}, u: s.v, k: {PersistentSet({1}): 2} })
    print(r.k.get(PersistentSet({1}), 0))
    match r.u:
        v: PersistentVector[int32] => print(v.get(0))
        w: PersistentVector[string] => print(w.get(0))
        n: int32 => print(n)
    let (a, b) = twice(r)
    print(a == b)
    let ps = [P(1)]
    let live2 = PersistentVector([ps])
    let t = twice(live2)
    ps.get(0).n := 9
    ps.append(P(2))
    let (c, d) = t
    print(`{c.get(0).len()} {c.get(0).get(0).n} {live2.get(0).get(0).n}`)
    let e = c.append([P(7)])
    e.get(1).append(P(8))
    print(e.get(1).len())
    let t2 = (e, c)
    let (g, h) = t2
    print(`{g.get(1).get(1).n} {g == e}`)
    let o: Option[PersistentMap[string, list[P]]] = PersistentMap({'a': ps})
    let to = (o, 1)
    ps.append(P(3))
    let (oo, _) = to
    print((oo ?? PersistentMap({})).get('a', []).len())
    let nan = float64('nan')
    let fv = PersistentVector([nan])
    print(fv == fv)
"""
    expected = "2\n2\ntrue\n2\n3\ntrue\n1 1 9\n2\n8 true\n2\nfalse\n"
    run_with_asan(tmp_path, IMPORT + source, expected)


def test_a_subclass_is_copied_because_its_fields_can_change(tmp_path: Path) -> None:
    source = """class MyVec(PersistentVector[int32]):
    pub tag: int32 = 1
    fn new(items: list[int32]):
        super(items)

record R:
    v: PersistentVector[int32]

class Team:
    pub kids: PersistentVector[Team]
    pub name: string
    fn new(name: string, kids: PersistentVector[Team]):
        self.kids = kids
        self.name = name

fn main() -> None:
    let v = MyVec([1])
    let r = R { v: v }
    v.tag := 2
    print(r.v.len())
    let t: tuple[MyVec, int32] = (v, 1)
    let (w, _) = t
    v.tag := 3
    print(`{w.tag} {w.append(2).len()}`)
    print(r == R { v: v })
    print(r == R { v: PersistentVector([1]) })
    print({r: 1}.get(R { v: PersistentVector([1]) }, 0))
    let team = Team('a', PersistentVector([Team('b', PersistentVector([]))]))
    print(team.kids.get(0).name)
"""
    run_with_asan(tmp_path, IMPORT + source, "1\n2 2\ntrue\ntrue\n1\nb\n")


def test_fields_rows_patterns_try_and_nested_keys(tmp_path: Path) -> None:
    source = """record S:
    v: PersistentVector[string]
    n: int32 = 0

class Store:
    static first: S = S { v: PersistentVector(['static']) }
    pub state: S
    fn new(state: S):
        self.state = state
    pub fn put(self, text: string) -> None:
        self.state := S { ...self.state, v: self.state.v.append(text) }

protocol HasV:
    v: PersistentVector[string]

fn rows(x: { v: PersistentVector[string], ... }) -> int64:
    return x.v.len()

fn proto(x: HasV) -> int64:
    return x.v.len()

fn load(ok: bool) -> Result[S, string]:
    if not ok:
        return Err('no')
    return Ok(S { v: PersistentVector(['ok']) })

fn first(ok: bool) -> Result[tuple[S, PersistentSet[int32]], string]:
    let s = try load(ok)
    return Ok((s, PersistentSet({1})))

fn main() -> Result[None, PipelineError]:
    let store = Store(S { v: PersistentVector(['a']) })
    let old = store.state
    store.put('b')
    store.put('c')
    print(`{old.v.len()} {store.state.v.len()} {Store.first.v.get(0)}`)
    print(`{rows(old)} {proto(store.state)}`)
    for t in store.state.v.iter() |> filter(lambda t => t != 'b'):
        print(t)
    match store.state:
        S { v, n: 0 } => print(v.last() ?? 'none')
        _ => print('other')
    match first(true):
        Ok((s, k)) => print(`{s.v.get(0)} {k.len()}`)
        Err(e) => print(e)
    match first(false):
        Ok(_) => print('ok')
        Err(e) => print(e)
    let S { v: taken, ..._ } = store.state
    print(taken.len())
    let holder: tuple[Store, int32] = (store, 1)
    store.put('d')
    let (copy, _) = holder
    print(`{copy.state.v.len()} {store.state.v.len()}`)
    let queue: list[S] = []
    loop queue.len() < 3:
        queue.append(S { v: store.state.v.append(`q{queue.len()}`), n: int32(queue.len()) })
    print(queue.contains(S { v: store.state.v.append('q1'), n: 1 }))
    let a: Option[S] = None
    print(((a ?? queue.get(0)).v.len()))
    let m: PersistentMap[S, PersistentMap[string, S]] = PersistentMap({old: PersistentMap({'x': old})})
    print(m == m.set(old, PersistentMap({'x': S { v: PersistentVector(['a']) }})))
    print(m.get(S { v: PersistentVector(['a']) }, PersistentMap({})).get('x', store.state).v.len())
    let deep = PersistentSet({PersistentSet({PersistentSet({1})})})
    print(deep.contains(PersistentSet({PersistentSet({1})})))
    print(old == old and (old, deep) == (old, deep) and old != store.state)
    return Ok(None)
"""
    expected = "1 3 static\n1 3\na\nc\nc\nok 1\nno\n3\n3 4\ntrue\n5\ntrue\n1\ntrue\ntrue\n"
    run_with_asan(tmp_path, IMPORT + source, expected)


def test_enums(tmp_path: Path) -> None:
    source = """enum Doc:
    Text { value: string }
    Group { items: PersistentVector[Doc], names: PersistentMap[string, int32] }
    Nothing

enum Tree[T]:
    Leaf { value: T }
    Branch { kids: PersistentVector[Tree[T]] }

record Page:
    doc: Doc
    docs: PersistentVector[Doc]

fn count(doc: Doc) -> int64:
    return match doc:
        Text { value } => value.len()
        Group { items, names } => total(items) + int64(names.get('n', 0))
        Nothing => 0

fn total(items: PersistentVector[Doc]) -> int64:
    let sum: int64 = 0
    for item in items.to_list():
        sum := sum + count(item)
    return sum

fn main() -> None:
    let g = Doc.Group { items: PersistentVector[Doc]([Doc.Text { value: 'ab' }, Doc.Nothing]), names: PersistentMap({'n': 3}) }
    print(count(g))
    let page = Page { doc: g, docs: PersistentVector[Doc]([g, Doc.Nothing]) }
    print(total(page.docs))
    print(page == Page { ...page, doc: Doc.Group { items: PersistentVector[Doc]([Doc.Text { value: 'ab' }, Doc.Nothing]), names: PersistentMap({'n': 3}) } })
    print({page: 1}.get(page, 0))
    print(page.doc)
    let t: Tree[int32] = Tree.Branch { kids: PersistentVector[Tree[int32]]([Tree.Leaf { value: 1 }]) }
    print(t == Tree.Branch { kids: PersistentVector[Tree[int32]]([Tree.Leaf { value: 1 }]) })
"""
    expected = "5\n5\ntrue\n1\nGroup { items: PersistentVector, names: PersistentMap }\ntrue\n"
    run_with_asan(tmp_path, IMPORT + source, expected)


def test_a_deep_enum_defaults_and_keys(tmp_path: Path) -> None:
    source = """enum Doc:
    Group { items: PersistentVector[Doc] }
    Rows { rows: PersistentVector[list[int32]] = PersistentVector([[1]]) }
    Empty

fn main() -> None:
    let doc = Doc.Empty
    for i in range(200000):
        doc := Doc.Group { items: PersistentVector[Doc]([doc]) }
    match doc:
        Group { items } => print(items.len())
        Rows { rows } => print(rows.len())
        Empty => print('empty')
    let live2 = [1]
    let r = Doc.Rows { rows: PersistentVector([live2]) }
    live2.append(2)
    print(r == Doc.Rows {})
    let t = (r, PersistentMap({'a': r}))
    let (x, m) = t
    print(m.get('a', Doc.Empty) == x)
    let keys: set[PersistentVector[bool]] = {PersistentVector([true])}
    print(PersistentVector([true]) in keys)
"""
    run_with_asan(tmp_path, IMPORT + source, "1\ntrue\ntrue\ntrue\n")


def test_enums_of_another_module_that_no_value_fills(tmp_path: Path) -> None:
    (tmp_path / "shapes.sl").write_text("""module shapes
from std.data.collections import PersistentVector
export X, G, make, empty

enum X:
    A { v: Option[PersistentVector[char]] }
    B

enum G[T]:
    P { v: Option[PersistentVector[T]] }
    Q { v: PersistentVector[list[T]] }

fn make() -> X:
    return X.A { v: None }

fn empty() -> G[float64]:
    return G.P { v: None }
""")
    run_with_asan(
        tmp_path,
        """import shapes
from shapes import X, G

fn main() -> None:
    let x = shapes.make()
    print((x, 1) == (shapes.make(), 1))
    let g = shapes.empty()
    match g:
        P { v } => print(v is None)
        Q { v } => print(v.len())
    print([g, g].len())
""",
        "true\ntrue\n2\n",
    )


def test_records_of_another_module(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text("""module state
from std.data.collections import PersistentMap, PersistentVector

export State, Pair, start, add, plain

record State:
    totals: PersistentMap[string, int64] = PersistentMap[string, int64]({})
    history: PersistentVector[PersistentMap[string, int64]] = PersistentVector[PersistentMap[string, int64]]([])

record Pair[A, B]:
    a: PersistentVector[A]
    b: Option[PersistentMap[A, B]]

record Hidden:
    v: PersistentVector[float64]

fn start() -> State:
    return State {}

fn plain() -> Pair[string, int32]:
    return Pair { a: PersistentVector(['x']), b: PersistentMap({'x': 1}) }

fn add(state: State, name: string, amount: int64) -> State:
    let totals = state.totals.set(name, state.totals.get(name, 0) + amount)
    return State { totals: totals, history: state.history.append(state.totals) }
""")
    program = tmp_path / "main.sl"
    program.write_text("""import state
from state import State

fn main() -> None:
    let s = state.add(state.add(state.start(), 'a', 1), 'b', 2)
    print(s.totals.get('b', 0))
    print(s.history.len())
    print(s == state.add(state.add(State {}, 'a', 1), 'b', 2))
    let p = state.plain()
    print(p)
    let q = (p, s)
    print(q == (state.plain(), s))
    let seen = {q}
    print((state.plain(), s) in seen)
""")
    compiled = compile_program(program, tmp_path / "build")
    assert compiled.returncode == 0, compiled.stdout + compiled.stderr
    result = subprocess.run([asan_binary(tmp_path, tmp_path / "build" / "main.ll")], capture_output=True, text=True)
    assert (result.returncode, result.stderr) == (0, "")
    assert result.stdout == "2\n2\ntrue\nPair { a: PersistentVector, b: PersistentMap }\ntrue\ntrue\n"


def test_a_record_copies_matrices(tmp_path: Path) -> None:
    source = """record Box:
    items: PersistentVector[Matrix[int32]]

fn main() -> None:
    let m: Matrix[int32] = m![1, 2]
    let items = PersistentVector([m])
    let box = Box { items: items }
    m.set([0], 9)
    print(`{items.get(0)} {box.items.get(0)} {box.items is items}`)
"""
    run_with_asan(tmp_path, IMPORT + source, "[9, 2] [1, 2] false\n")

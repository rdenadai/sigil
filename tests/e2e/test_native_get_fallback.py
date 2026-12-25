"""`get` with a fallback and without one, for each collection, natively and under AddressSanitizer.

Coverage program: docs/examples/02-intermediate/08j-get-and-remove.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

BUILTIN = """class Dog:
    name: string
    fn new(name: string):
        self.name = name
    pub fn call(self) -> string:
        return self.name

record Pair:
    left: string
    right: list[int32]

fn find[K, V](m: map[K, V], k: K) -> Option[V]:
    return m.get(k)

fn at[T](items: list[T], i: int64, other: T) -> T:
    return items.get(i, other)

effect Ask:
    fn number() -> int32:
        ...

fn asked(items: list[string], m: map[int32, string]) -> string & {Ask}:
    let a = items.get(perform Ask.number(), `f{perform Ask.number()}`)
    return `{a} {m.get(perform Ask.number())}`

fn added(items: list[string]) -> string:
    items.append('later')
    return 'too late'

fn main() -> None:
    let n = 7
    let stock = {'pen': 3}
    print(stock.get('pen'))
    print(stock.get('ink'))
    print(stock.get('ink', 0))
    print(stock.get(key='pen') ?? 9)
    let items = [10, 20]
    print(items.get(1))
    print(items.get(5, 0))
    print(items.get(-1, 0))
    print(items.get(index=1, fallback=0))
    let texts = [`a{n}`, `b{n}`]
    let other = `c{n}`
    print(texts.get(0, other))
    print(texts.get(4, other))
    print(texts.get(1, `d{n}`))
    print(texts.get(2, `d{n}`))
    let fixed: array[string, 2] = ![`x{n}`, `y{n}`]
    print(fixed.get(1, 'z'))
    print(fixed.get(2, `z{n}`))
    let many: tuple[string, ...] = (`t{n}`, `u{n}`)
    print(many.get(1, 'no'))
    print(many.get(2, 'no'))
    let dogs = [Dog(`rex{n}`)]
    print(dogs.get(0, Dog('none')).call())
    print(dogs.get(1, Dog(`none{n}`)).call())
    let named = {'a': Dog(`ana{n}`)}
    print(named.get('a')?.call())
    print(named.get('b')?.call())
    let pairs = {1: Pair { left: `l{n}`, right: [1, n] }}
    print(pairs.get(1))
    print(pairs.get(2))
    let plist = [Pair { left: `l{n}`, right: [1, n] }]
    print(plist.get(0, Pair { left: 'q', right: [] }))
    print(plist.get(3, Pair { left: `q{n}`, right: [n] }))
    print(find({'k': `v{n}`}, 'k'))
    print(find({'k': `v{n}`}, 'j'))
    print(at(texts, 9, other))
    print(at([true], 0, false))
    print(at([true], 3, true))
    let maybe: map[string, Option[int32]] = {'a': 1, 'b': None}
    print(maybe.get('a'))
    print(maybe.get('b'))
    let bools = {'t': true}
    print(bools.get('t'))
    print(bools.get('x'))
    let deep = {'d': [[`w{n}`]]}
    print(deep.get('d')?.get(0, [])?.get(4, 'end'))
    match stock.get('pen'):
        None => print('none')
        count: int32 => print(count + 1)
    if stock.get('pen') == 3:
        print('three')
    let empty: list[string] = []
    print(empty.get(0, 'empty'))
    print(handle asked(texts, {7: 'seven'}):
        effect Ask.number() => resume 7)
    let index = byte(1)
    print(items.get(index, 5))
    let wide: list[float64] = [1.5]
    print(wide.get(3, 2) + 0.25)
    let results: list[Result[int32, string]] = [Ok(n)]
    print(results.get(0, Err('none')))
    print(results.get(1, Err(`none{n}`)))
    let joined: tuple[string, int64] = (`k{n}`, 1)
    print([joined].get(3, joined))
    print({joined: `v{n}`}.get(joined))
    let changed = [`one{n}`]
    print(changed.get(1, added(changed)))
"""
BUILTIN_LINES = [
    "3",
    "None",
    "0",
    "3",
    "20",
    "0",
    "0",
    "20",
    "a7",
    "c7",
    "b7",
    "d7",
    "y7",
    "z7",
    "u7",
    "no",
    "rex7",
    "none7",
    "ana7",
    "None",
    "Pair { left: l7, right: [1, 7] }",
    "None",
    "Pair { left: l7, right: [1, 7] }",
    "Pair { left: q7, right: [7] }",
    "v7",
    "None",
    "c7",
    "true",
    "true",
    "1",
    "None",
    "true",
    "None",
    "end",
    "4",
    "three",
    "empty",
    "f7 seven",
    "20",
    "2.25",
    "Ok(7)",
    "Err(none7)",
    "(k7, 1)",
    "v7",
    "later",
]

LIBRARY = """from std.data.collections import MultiMap, PersistentMap, PersistentVector

pure fn known(m: PersistentMap[string, string]) -> Option[string]:
    return m.get('a')

fn main() -> None:
    let n = 7
    let m = PersistentMap({'a': `x{n}`})
    print(m.get('a'))
    print(m.get('z'))
    print(m.get('z', `f{n}`))
    print(m.get(key='a', fallback='f'))
    print(known(m))
    let v = PersistentVector([`p{n}`, `q{n}`])
    print(v.get(1))
    print(v.get(1, 'no'))
    print(v.get(2, `no{n}`))
    print(v.get(-1, 'no'))
    let options: map[string, Option[string]] = {'a': `o{n}`, 'b': None}
    let o = PersistentMap(options)
    print(o.get('a'))
    print(o.get('b'))
    print(o.get(key='c') ?? 'c')
    let same: Option[string] = o.get('a')
    print(same)
    let many: MultiMap[string, Option[int32]] = MultiMap()
    many.add('a', 1)
    let first: Option[int32] = many.get('a')
    print(first)
"""
LIBRARY_LINES = [
    "x7",
    "None",
    "f7",
    "x7",
    "x7",
    "q7",
    "q7",
    "no7",
    "no",
    "o7",
    "None",
    "c",
    "o7",
    "1",
]

SUSPENDED = """effect Ask:
    fn number() -> int32:
        ...

async fn later(n: int64) -> int64:
    return n

fn counted(items: list[list[int32]]) -> int32 & {Ask}:
    let total = 0
    for i in -1..3:
        total += items.get(i, [perform Ask.number()]).get(1, perform Ask.number())
    return total

pure fn around(row: array[int32, 3], i: int64) -> int32:
    return row.get(i - 1, 0) + row.get(i + 1, 0)

async fn main() -> None:
    print(handle counted([[1, 2], [3]]):
        effect Ask.number() => resume 10)
    print(around(![1, 2, 4], 0) + around(![1, 2, 4], 2))
    let words = {'a': `x{1}`}
    print(words.get(`a`) ?? 'none')
    print(['p'].get(await later(4), `w{await later(4)}`))
    let maybe: Option[map[string, string]] = words
    print(maybe?.get('a'))
    print(maybe?.get('b'))
    print('a' |> words.get)
"""
SUSPENDED_LINES = [
    "32",
    "4",
    "x1",
    "w4",
    "x1",
    "None",
    "x1",
]


@pytest.mark.parametrize(
    ("source", "lines"),
    [(BUILTIN, BUILTIN_LINES), (LIBRARY, LIBRARY_LINES), (SUSPENDED, SUSPENDED_LINES)],
    ids=["builtin", "library", "suspended"],
)
def test_get_gives_the_value_or_what_stands_for_it(tmp_path: Path, source: str, lines: list[str]) -> None:
    run_with_asan(tmp_path, source, "".join(f"{line}\n" for line in lines))

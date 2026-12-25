"""Loops over maps and patterns in `for`, for docs/examples/01-basics/06b-loops-over-pairs.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

BASIC = """record Point:
    x: int32
    y: int32

fn total[K, V](m: map[K, V]) -> int32:
    let n = 0
    for _, _ in m:
        n += 1
    return n

fn keys_of[K, V](m: map[K, V]) -> list[K]:
    let r: list[K] = []
    for k in m:
        r.append(k)
    return r

fn make() -> map[string, int32]:
    return {'x': 1, 'y': 2}

fn main() -> None:
    let ages = {'ana': 31, 'bia': 27}
    for name in ages:
        print(name)
    for name, age in ages:
        print(`{name} {age}`)
    for name, age in make():
        if name == 'x':
            continue
        print(`{name} {age}`)
    let pairs = [('a', 1), ('b', 2)]
    for (a, b) in pairs:
        print(`{a} {b}`)
    for index, (a, _) in pairs:
        print(`{index} {a}`)
    for (a, (b, c)) in [(1, (true, 'z'))]:
        print(`{a} {b} {c}`)
    for (first, ...rest) in [(1, 2, 3)]:
        print(`{first} {rest}`)
    for Point { x, y } in [Point { x: 1, y: 2 }]:
        print(x + y)
    for key, (a, b) in {'k': (1, 2)}:
        print(`{key} {a} {b}`)
    for (a, b) in {(1, 2): 'v'}:
        print(a + b)
    let lists = {'l': [1]}
    for name, values in lists:
        values.append(7)
        values := []
    print(lists)
    let bools = {true: false, false: true}
    for k, v in bools:
        print(k != v)
    print(total(lists))
    print(keys_of(ages))
    for k, v in {1: 1.5}:
        print(v + float32(k))
    let empty: map[string, int32] = {}
    for k, v in empty:
        print(k)
    for name, age in ages:
        for other, _ in ages:
            if other == 'bia':
                break
            print(`{name} {other}`)
    for index, (key, value) in [(1, 2)]:
        print(index + int64(key + value))
    let show = lambda m: map[string, int32] -> None => print(m)
    show(ages)
"""

CHANGE = """fn main() -> None:
    let m = {1: 'a', 2: 'b', 3: 'c'}
    for k, v in m:
        print(`{k} {v}`)
        if k == 1:
            m.remove(1)
            m.set(9, 'z')
    print(m)
    for k in m:
        m.set(k, 'new')
    print(m)
    for k, v in m:
        m := {5: 'other'}
        print(`{k} {v}`)
"""

CLASSES = """from std.data.collections import SortedMap, MultiMap, LruCache, PersistentMap

class Shelf:
    items: map[string, int32]

    pub fn new(items: map[string, int32]) -> Shelf:
        self.items = items

    pub fn iter(self) -> Iterator[Entry[string, int32]]:
        for name, count in self.items:
            yield (name, count)

fn both[S: Iterable[Entry[string, int32]]](s: S) -> Result[None, PipelineError]:
    for k, v in s:
        print(`{k}={v}`)
    return Ok(None)

fn value(s: Iterable[Entry[string, int32]]) -> Result[None, PipelineError]:
    for k, v in s:
        print(`{k}:{v}`)
    for k in s:
        print(k)
    return Ok(None)

fn main() -> Result[None, PipelineError]:
    let s: SortedMap[string, int32] = SortedMap({'b': 2, 'a': 1})
    for k, v in s:
        print(`{k} {v}`)
    for _, v in s:
        print(v)
    for k in s:
        print(k)
    for e in s.iter():
        print(e)
    for index, (k, v) in iter(s):
        print(`{index} {k} {v}`)
    for index, e in iter({'q': 1}):
        print(`{index} {e.key}`)
    let mm: MultiMap[string, int32] = MultiMap({'a': [1, 2]})
    for k, v in mm:
        print(`{k} {v}`)
    let p: PersistentMap[string, int32] = PersistentMap({'p': 1})
    for k, v in p:
        print(`{k} {v}`)
    let c: LruCache[string, int32] = LruCache(3)
    c.set('c', 9)
    for k, v in c:
        print(`{k} {v}`)
    for k in c:
        print(k)
    for k in p:
        print(k)
    for _ in mm:
        print('one key')
    for k, v in Shelf({'z': 1}):
        print(`{k} {v}`)
    try both(s)
    try value(Shelf({'w': 1}))
    return Ok(None)
"""

EFF = """effect Ask:
    fn ask() -> int32:
        ...

fn source() -> map[string, int32] & {Ask}:
    return {'s': perform Ask.ask()}

fn f(m: map[string, list[int32]], pairs: list[tuple[int32, string]]) -> int32 & {Ask}:
    let sum = 0
    for k in m:
        sum += perform Ask.ask()
        print(k)
    for k, v in m:
        let got = perform Ask.ask()
        v.append(got)
        if k == 'a':
            continue
        print(`{k} {v}`)
        sum += got
    for (n, text) in pairs:
        sum += n * perform Ask.ask()
        print(text)
    for index, (n, _) in pairs:
        sum += perform Ask.ask() + n
        print(index)
    for k, v in source():
        print(`{k} {v}`)
        m := {}
    for k, (a, b) in {'t': (1, 2)}:
        sum += a + b + perform Ask.ask()
    for k, v in {true: false}:
        sum += perform Ask.ask()
        print(k != v)
        break
    return sum

fn main() -> None:
    let r = handle f({'a': [1], 'b': [2]}, [(1, 'one'), (2, 'two')]):
        effect Ask.ask():
            return resume 1
    print(r)
    let multi = handle f({'a': [1], 'b': [2]}, [(1, 'one')]):
        effect Ask.ask():
            let one = resume 1
            return one
    print(multi)
"""

ASYNC = """async fn one(n: int32) -> int32:
    return n

async fn main() -> None:
    let m = {'a': 1, 'b': 2}
    for k, v in m:
        print(await one(v))
        print(k)
    for (a, b) in [(1, 2)]:
        print(await one(a + b))
"""

PROGRAMS = {
    "names and patterns": (
        BASIC,
        """ana
bia
ana 31
bia 27
y 2
a 1
b 2
0 a
1 b
1 true z
1 (2, 3)
3
k 1 2
3
{l: [1, 7]}
true
true
1
[ana, bia]
2.5
ana ana
bia ana
3
{ana: 31, bia: 27}
""",
    ),
    "changes": (
        CHANGE,
        """1 a
3 c
9 z
{2: b, 3: c, 9: z}
{2: new, 3: new, 9: new}
2 new
3 new
9 new
""",
    ),
    "maps of classes": (
        CLASSES,
        """a 1
b 2
1
2
a
b
(a, 1)
(b, 2)
0 a 1
1 b 2
0 q
a 1
a 2
p 1
c 9
c
p
one key
z 1
a=1
b=2
w:1
w
""",
    ),
    "effects": (
        EFF,
        """a
b
b [2, 1]
one
two
0
1
s 1
true
16
a
b
b [2, 1]
one
0
s 1
true
11
""",
    ),
    "async": (
        ASYNC,
        """1
a
2
b
3
""",
    ),
}

GENERATORS = """fn names(m: map[string, int32]) -> Iterator[string]:
    for name in m:
        yield name

fn texts[K, V](m: map[K, V]) -> Iterator[string]:
    for k, v in m:
        yield `{k}-{v}`

fn firsts(pairs: list[tuple[int32, string]]) -> Iterator[string]:
    for (_, s) in pairs:
        yield s

fn quiet(m: map[string, int32]) -> Iterator[int32]:
    let sum = 0
    for _, v in m:
        sum += v
    yield sum

fn main() -> Result[None, PipelineError]:
    let m = {'a': 1, 'b': 2}
    print(try to_list(names(m)))
    print(try to_list(texts(m)))
    print(try to_list(firsts([(1, 'x')])))
    print(try to_list(quiet(m)))
    let rest = names(m)
    print(try next(rest))
    m.set('c', 3)
    match next(rest):
        Ok(name) => print(name)
        Err(error) => print(error.code)
    return Ok(None)
"""

# The body changes the map that the loop reads, with keys and values that own memory.
CHANGED = """effect Ask:
    fn ask() -> int64:
        ...

class Node:
    pub text: string

    pub fn new(text: string) -> Node:
        self.text = text

fn made(count: int64) -> map[string, tuple[list[string], Node]]:
    let entries: map[string, tuple[list[string], Node]] = {}
    for i in 0..count:
        entries.set(`key {i}`, ([`value {i}`], Node(`node {i}`)))
    return entries

fn change(way: string, entries: map[string, tuple[list[string], Node]], key: string, step: int64) -> None:
    if way == 'current':
        entries.remove(key)
    else if way == 'others':
        for i in 0..40:
            if `key {i}` != key:
                entries.remove(`key {i}`)
    else if way == 'clear':
        entries.clear()
    else if way == 'grow' and step < 300:
        entries.set(`new {step}`, ([`text {step}`], Node(`grown {step}`)))
    else if way == 'replace':
        entries.set(key, (['other'], Node('other')))
    else if way == 'refill':
        entries.clear()
        if step < 100:
            for i in 0..=step:
                entries.set(`again {step} {i}`, ([`a {i}`], Node(`b {i}`)))

fn plain(way: string) -> string:
    let entries = made(40)
    let step: int64 = 0
    let read: int64 = 0
    for key, (texts, node) in entries:
        change(way, entries, key, step)
        step += 1
        read += key.len() + texts.get(0).len() + node.text.len()
    for key in entries:
        change(way, entries, key, step)
        step += 1
        read += key.len()
    return `{way}: {step} steps, {entries.len()} left, {read}`

fn effectful(way: string) -> string & {Ask}:
    let entries = made(40)
    let step: int64 = 0
    let read: int64 = 0
    for key, (texts, node) in entries:
        change(way, entries, key, step)
        step += perform Ask.ask()
        read += key.len() + texts.get(0).len() + node.text.len()
    for key in entries:
        change(way, entries, key, step)
        step += perform Ask.ask()
        read += key.len()
    return `{way}: {step} steps, {entries.len()} left, {read}`

fn main() -> None:
    for way in ['current', 'others', 'clear', 'grow', 'replace', 'refill']:
        let expected = plain(way)
        print(expected)
        let found = handle effectful(way):
            effect Ask.ask():
                return resume 1
        print(found == expected)
"""
CHANGED_LINES = [
    "current: 30 steps, 10 left, 462",
    "others: 2 steps, 1 left, 23",
    "clear: 1 steps, 0 left, 18",
    "grow: 680 steps, 340 left, 9900",
    "replace: 80 steps, 40 left, 1040",
    "refill: 101 steps, 0 left, 1098",
]


@pytest.mark.parametrize("name", PROGRAMS)
def test_a_loop_over_pairs(tmp_path, name: str) -> None:
    source, expected = PROGRAMS[name]
    run_with_asan(tmp_path, source, expected)


def test_a_generator_that_yields_in_a_loop_over_a_map_reports_a_change(tmp_path) -> None:
    run_with_asan(tmp_path, GENERATORS, "[a, b]\n[a-1, b-2]\n[x]\n[3]\na\nsource_mutated\n")


def test_a_body_that_changes_its_map_reads_no_freed_memory(tmp_path) -> None:
    run_with_asan(tmp_path, CHANGED, "\ntrue\n".join(CHANGED_LINES) + "\ntrue\n")

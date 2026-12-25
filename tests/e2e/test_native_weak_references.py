"""Weak references: `Weak[T]` of std.language.weak, natively and under AddressSanitizer, which also finds the leaks.

docs/examples/02-intermediate/11e-weak-references.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan
from tests.e2e.workers.programs import run_everywhere

pytestmark = [pytest.mark.e2e, E2E_SKIP]

NODE = """from std.language.weak import Weak

class Node:
    pub n: int32
    pub next: Option[Node] = None
    pub back: Weak[Node] = Weak[Node]()

    fn new(n: int32):
        self.n = n

fn state(weak: Weak[Node]) -> string:
    return match weak.get():
        node: Node => `{node.n}`
        None => 'gone'

"""


def test_objects_that_refer_back_are_freed(tmp_path: Path) -> None:
    source = f"""{NODE}fn chain(length: int32, seen: list[Weak[Node]]) -> Node:
    let first = Node(0)
    let last = first
    for n in 1..length:
        let added = Node(n)
        added.back := Weak(last)
        last.next := added
        seen.append(added.back)
        last := added
    print(state(last.back))
    return first

fn main() -> None:
    let seen: list[Weak[Node]] = []
    for _ in 0..3:
        let first = chain(20000, seen)
        print(first.n)
    let left = 0
    for weak in seen:
        if weak.get() is Node:
            left += 1
    print(left)
    print(len(seen))
"""
    run_with_asan(tmp_path, source, "19998\n0\n" * 3 + "0\n59997\n")


def test_a_new_object_at_the_address_of_an_old_one(tmp_path: Path) -> None:
    source = f"""{NODE}fn old(n: int32) -> Weak[Node]:
    return Weak(Node(n))

fn main() -> None:
    let wrong = 0
    for n in 0..1000:
        let weak = old(n)
        let fresh = Node(n)
        let other = Weak(fresh)
        if weak.get() is Node or weak == other or hash(weak) == hash(other) or state(other) != `{{n}}`:
            wrong += 1
    print(wrong)
    # The last Weak of an object that lives ends, and the next one is equal to those before.
    let node = Node(1)
    let number = hash(Weak(node))
    print(hash(Weak(node)) == number)
"""
    run_with_asan(tmp_path, source, "0\ntrue\n")


def test_what_get_gives_keeps_the_object(tmp_path: Path) -> None:
    source = f"""{NODE}fn first_of(weak: Weak[Node]) -> int32:
    let held = weak.get()
    if held is Node:
        held.next := None
        held.n := held.n + 1
        return held.n
    return -1

fn main() -> None:
    let one: Option[Node] = Node(1)
    let weak = Weak(Node(0))
    if one is Node:
        weak := Weak(one)
    let held = weak.get()
    one := None
    print(first_of(weak))
    print(held is None)
    held := None
    print(first_of(weak))
"""
    run_with_asan(tmp_path, source, "2\nfalse\n-1\n")


def test_sets_maps_subclasses_generic_classes_and_tuples(tmp_path: Path) -> None:
    source = """from std.language.weak import Weak
from std.data.collections import Deque

class Node:
    pub n: int32
    pub back: Weak[Node] = Weak()

    fn new(n: int32):
        self.n = n

class Leaf(Node):
    pub x: int32 = 9
    fn new(n: int32):
        super(n)

class Tree[T]:
    pub value: T
    pub up: Weak[Tree[T]] = Weak[Tree[T]]()
    fn new(value: T):
        self.value = value

fn watch(weak: Weak[Node]) -> int32:
    return match weak.get():
        node: Node => node.n
        None => -1

fn main() -> None:
    let seen: set[Weak[Node]] = {}
    let names: map[Weak[Node], string] = {}
    let kept = Node(1)
    seen.add(Weak(kept))
    seen.add(Weak(kept))
    names.set(Weak(kept), 'kept')
    for i in 0..3:
        let gone = Node(i)
        seen.add(Weak(gone))
    print(`{len(seen)} {names.get(Weak(kept))}`)
    let leaf: Weak[Node] = Weak(Leaf(5))
    print(watch(leaf))
    let held = Leaf(6)
    let base: Weak[Node] = Weak(held)
    print(watch(base))
    let frozen = (kept, Weak(kept))
    let (copy, weak) = frozen
    print(`{watch(weak)} {copy.n} {weak == Weak(kept)} {Weak(copy) == weak}`)
    kept.n := 7
    print(`{watch(weak)} {copy.n}`)
    let t = Tree(3)
    let c = Tree(4)
    c.up := Weak(t)
    let u = match c.up.get():
        up: Tree[int32] => up.value
        None => 0
    print(u)
    let q = Deque([1, 2])
    let w = Weak(q)
    let l = match w.get():
        d: Deque[int32] => d.len()
        None => 0
    print(l)
    print(`{Weak[Node]() == Weak[Node]()} {clone(weak) == weak} {hash(weak) == hash(clone(weak))}`)
"""
    expected = "4 kept\n-1\n6\n1 1 true true\n7 1\n3\n2\ntrue true true\n"
    run_with_asan(tmp_path, source, expected)


def test_records_and_copies_refer_to_the_same_object(tmp_path: Path) -> None:
    source = """from std.language.weak import Weak

class N:
    pub n: int32 = 1

record P:
    a: Weak[N]
    b: list[Weak[N]]

fn main() -> None:
    let n = N()
    let p = P { a: Weak(n), b: [Weak(n), Weak(N())] }
    let q = clone(p)
    print(p == q)
    print({(p.a, 1): 1}.get((q.a, 1)))
    let m = p.a.get()
    if m is N:
        m.n := 5
    print(n.n)
    print(q.b.get(1).get() is None)
    print(clone(p.b) == p.b)
    let t = (n, p.a)
    let (o, w) = t
    print(w == Weak(n))
    print(o.n)
"""
    run_with_asan(tmp_path, source, "true\n1\n5\ntrue\ntrue\ntrue\n5\n")


def test_code_that_runs_while_an_object_is_freed_does_not_get_it(tmp_path: Path) -> None:
    source = """from std.language.weak import Weak

class Seen:
    pub all: list[Weak[Node]] = []

class Node:
    pub n: int32

    fn new(n: int32, seen: Seen):
        self.n = n
        seen.all.append(Weak(self))

class Job:
    pub me: Weak[Job] = Weak[Job]()
    pub work: Option[Iterator[int32]] = None

fn state(weak: Weak[Node]) -> string:
    return match weak.get():
        node: Node => `{node.n}`
        None => 'gone'

fn alive(weak: Weak[Job]) -> string:
    return match weak.get():
        _: Job => 'alive'
        None => 'gone'

fn steps(weak: Weak[Job]) -> Iterator[int32]:
    try:
        yield 1
        yield 2
    finally:
        print(`closed: {alive(weak)}`)

fn begin(weak: Weak[Job]) -> Iterator[int32]:
    let work = steps(weak)
    print(next(work))
    return work

fn start() -> None:
    let node = Job()
    node.me := Weak(node)
    # Only the object holds the generator, so its `finally` runs while the object is freed.
    node.work := begin(node.me)
    print(alive(node.me))

fn change(weak: Weak[Node]) -> None:
    let node = weak.get()
    if node is Node:
        node.n := node.n + 1
    print(state(weak))

fn main() -> None:
    let seen = Seen()
    let pair = (Node(1, seen), 2)
    let p = (Node(2, seen), Node(8, seen))
    let l = [Node(3, seen)]
    for w in seen.all:
        change(w)
    let (first, _) = pair
    let (second, _) = p
    print(first.n + second.n)
    print(state(Weak(first)))
    start()
"""
    # A tuple stores a frozen copy, so the object that its constructor announced is gone.
    run_with_asan(tmp_path, source, "gone\ngone\ngone\n4\n3\n1\nOk(1)\nalive\nclosed: gone\n")


def test_a_lambda_that_captures_a_weak(tmp_path: Path) -> None:
    source = """from std.language.weak import Weak

class Folder:
    pub name: string
    pub parent: Weak[Folder] = Weak[Folder]()
    pub on_change: Callable[string, None] = lambda text => print(text)

    fn new(name: string):
        self.name = name

    pub fn listen(self) -> None:
        let me = Weak(self)
        self.on_change := lambda text => rename(me, text)

    pub fn listen_up(self) -> None:
        let up = self.parent
        self.on_change := lambda text => rename(up, text)

fn rename(folder: Weak[Folder], text: string) -> None:
    let found = folder.get()
    if found is Folder:
        found.name := text
    else:
        print(`gone {text}`)

fn make() -> Callable[string, None]:
    let f = Folder('a')
    f.listen()
    let call = f.on_change
    call('b')
    print(f.name)
    return call

fn main() -> None:
    let g = make()
    g('c')
"""
    run_with_asan(tmp_path, source, "b\ngone c\n")


def test_a_computation_that_resumes_twice(tmp_path: Path) -> None:
    source = f"""{NODE}effect Choice:
    fn pick() -> int32:
        ...

fn work(node: Node) -> int32 & {{Choice}}:
    let weak = Weak(node)
    let own = Weak(Node(9))
    let picked: int32 = perform Choice.pick()
    print(`{{state(weak)}} {{state(own)}} {{picked}}`)
    return picked

fn main() -> None:
    let node = Node(3)
    let total = handle work(node):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(total)
    print(state(Weak(node)))
"""
    run_with_asan(tmp_path, source, "3 gone 1\n3 gone 2\n3\n3\n")


def test_each_worker_has_its_own_objects(tmp_path: Path) -> None:
    source = f"""{NODE}fn count(n: int32) -> int32:
    let kept: list[Node] = []
    let seen: list[Weak[Node]] = []
    for i in 0..500:
        let node = Node(i)
        seen.append(Weak(node))
        if i % 2 == 0:
            kept.append(node)
    let left = 0
    for weak in seen:
        if weak.get() is Node:
            left += 1
    return left + n

async fn main() -> Result[None, WorkerError]:
    let one = try worker.spawn(count, 0)
    let two = try worker.spawn(count, 1)
    print(count(2))
    print(try await worker.join(one))
    print(try await worker.join(two))
    return Ok(None)
"""
    run_everywhere(tmp_path, source, "252\n250\n251\n")

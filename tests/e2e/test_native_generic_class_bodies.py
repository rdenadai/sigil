"""Classes that specialized bodies build, as in docs/examples/03-advanced/20-generics.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_a_generic_function_calls_one_of_another_module(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: `plain.twice[T]` takes the type argument of the caller.
    (tmp_path / "plain.sl").write_text(
        """export fn twice[T](v: T) -> list[T]:
    return [v, v]
"""
    )
    run_with_asan(
        tmp_path,
        """import plain
fn use[T](v: T) -> list[T]:
    return plain.twice[T](v)
fn main() -> None:
    print(use(3))
    print(use(`x{1}`))
""",
        "[3, 3]\n[x1, x1]\n",
    )


def test_a_record_literal_keeps_the_type_parameters_of_its_body_apart(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: both the record and the function name a parameter T.
    run_with_asan(
        tmp_path,
        """record R[T]:
    v: T
    n: Option[T]
fn g[T, U](v: T, u: U) -> tuple[R[list[T]], R[U]]:
    return (R[list[T]] { v: [v], n: [v] }, R[U] { v: u, n: None })
fn main() -> None:
    let t = g(1, `x{1}`)
    let (a, b) = t
    print(a.v)
    print(b.v)
""",
        "[1]\nx1\n",
    )


def test_a_recursive_call_with_a_fixed_deeper_type_ends(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: `deep[list[string]]` calls itself with the same type.
    run_with_asan(
        tmp_path,
        """fn deep[T](v: T, n: int32) -> int32:
    if n == 0:
        return 0
    return 1 + deep[list[string]](['a'], n - 1)
fn main() -> None:
    print(deep(1, 3))
""",
        "3\n",
    )


def test_a_generic_class_keeps_managed_values_in_other_generic_classes(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: a queue of stacks of linked nodes.
    run_with_asan(
        tmp_path,
        """class Node[T]:
    pub v: T
    pub next: Option[Node[T]]
    fn new(v: T, next: Option[Node[T]] = None):
        self.v = v
        self.next = next
class Stack[T]:
    head: Option[Node[T]]
    pub size: int32 = 0
    fn new():
        self.head = None
    fn push(self, v: T) -> None:
        self.head := Node[T](v, self.head)
        self.size := self.size + 1
    fn pop(self) -> Option[T]:
        return match self.head:
            None => None
            node: Node[T] => self.take(node)
    fn take(self, node: Node[T]) -> T:
        self.head := node.next
        self.size := self.size - 1
        return node.v
    fn copy(self) -> Stack[T]:
        let s = Stack[T]()
        s.head := self.head
        s.size := self.size
        return s
class Queue[T]:
    a: Stack[T] = Stack[T]()
    b: Stack[T] = Stack[T]()
    fn put(self, v: T) -> None:
        self.a.push(v)
    fn move(self) -> None:
        match self.a.pop():
            None => print('empty')
            v: T => self.b.push(v)
    fn get(self) -> Option[T]:
        if self.b.size == 0:
            loop self.a.size > 0:
                self.move()
        return self.b.pop()
fn main() -> None:
    let q = Queue[string]()
    for i in range(0, 3):
        q.put(`s{i}`)
    print(q.get() ?? '-')
    q.put('last')
    print(q.get() ?? '-')
    print(q.get() ?? '-')
    print(q.get() ?? '-')
    print(q.get() ?? '-')
    let n = Queue[list[int32]]()
    n.put([1, 2])
    print(n.get() ?? [])
""",
        "s0\ns1\ns2\nlast\n-\n[1, 2]\n",
    )


def test_generic_code_builds_classes_of_another_module(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: functions and methods build `plain.Box[T]` and `Empty[T]`.
    (tmp_path / "plain.sl").write_text(
        """export class Box[T]:
    pub value: T
    fn new(value: T):
        self.value = value
    pub static fn of(value: T) -> Box[T]:
        return Box[T](value)
export class Empty[T]:
    pub items: list[T] = []
    pub count: int32 = 2
    pub fn add(self, v: T) -> int32:
        self.items.append(v)
        return self.count
export fn id[T](v: T) -> T:
    return v
export fn boxed[T](v: T) -> Box[T]:
    return Box[T](v)
"""
    )
    run_with_asan(
        tmp_path,
        """import plain
from plain import Empty

fn build[T](v: T) -> T:
    let b = plain.Box[T](plain.id[T](v))
    let e = plain.Empty[T]()
    e.add(v)
    let f = plain.id[T]
    return plain.Box[T].of(f(plain.boxed(b.value).value)).value

fn empty[T](v: T) -> int32:
    let e = Empty[T]()
    return e.add(v) + e.add(v) + int32(len(e.items))

class User[A, B]:
    pub a: A
    pub b: B
    fn new(a: A, b: B):
        self.a = a
        self.b = b
    fn swap(self) -> User[B, A]:
        return User[B, A](self.b, self.a)
    fn wrap(self) -> plain.Box[B]:
        let e = plain.Empty[A]()
        e.add(self.a)
        return plain.Box[B](self.b)
    fn nested(self) -> plain.Box[plain.Box[A]]:
        return plain.boxed(plain.Box[A](self.a))

fn main() -> None:
    print(build(3))
    print(build(`x{1}`))
    print(empty('a'))
    let u = User[int32, string](1, `y{1}`)
    print(u.swap().a)
    print(u.wrap().value)
    print(u.nested().value.value)
    print(u.swap().nested().value.value)
""",
        "3\nx1\n6\ny1\ny1\n1\ny1\n",
    )


def test_two_modules_specialize_one_class_of_a_third(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: each specialization exists once.
    (tmp_path / "core.sl").write_text(
        """export class Cell[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    pub fn pair(self) -> Two[T, T]:
        return Two[T, T](self.v, self.v)
export class Two[A, B]:
    pub a: A
    pub b: B
    fn new(a: A, b: B):
        self.a = a
        self.b = b
"""
    )
    (tmp_path / "left.sl").write_text(
        """from core import Cell
export class L[T]:
    pub c: Cell[T]
    fn new(c: Cell[T]):
        self.c = c
    pub static fn make(v: T) -> L[T]:
        return L[T](Cell[T](v))
export fn lcell[T](v: T) -> Cell[T]:
    return Cell[T](v)
"""
    )
    (tmp_path / "right.sl").write_text(
        """import core
export class R[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    pub fn cell(self) -> core.Cell[T]:
        return core.Cell[T](self.v)
    pub fn cells(self) -> list[core.Cell[Option[T]]]:
        return [core.Cell[Option[T]](self.v)]
"""
    )
    run_with_asan(
        tmp_path,
        """from left import L, lcell
from right import R
fn main() -> None:
    let a = L[string].make(`l{1}`).c
    let b = R[string](`r{1}`).cell()
    let c = lcell(`f{1}`)
    let every = [a, b, c]
    for x in every:
        print(x.v)
        print(x.pair().b)
    for y in R[int32](5).cells():
        print(y.v ?? 0)
""",
        "l1\nl1\nr1\nr1\nf1\nf1\n5\n",
    )


def test_a_module_uses_classes_it_gets_as_type_arguments(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: a bounded T calls a method of a class of the caller.
    (tmp_path / "plain.sl").write_text(
        """export protocol Named:
    fn name(self) -> string:
        ...
export class Show[T: Named]:
    v: T
    fn new(v: T):
        self.v = v
    pub fn show(self) -> string:
        return self.v.name()
export fn show[T: Named](v: T) -> string:
    return v.name()
export class Holder[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    pub fn again(self) -> Holder[T]:
        return Holder[T](self.v)
"""
    )
    run_with_asan(
        tmp_path,
        """import plain
class Item[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    pub fn name(self) -> string:
        return 'item'
class Plain:
    pub fn name(self) -> string:
        return 'plain'
class Use[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn go(self) -> string:
        return plain.Holder[Item[T]](Item[T](self.v)).again().v.name()
fn main() -> None:
    print(plain.show(Plain()))
    print(plain.show(Item[int32](1)))
    print(plain.Show[Item[string]](Item[string]('q')).show())
    print(Use[int32](1).go())
""",
        "plain\nitem\nitem\nitem\n",
    )


def test_an_imported_class_may_have_another_name(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: `Base` is a `Box` of another module.
    (tmp_path / "base.sl").write_text(
        """export class Box[T]:
    pub value: T
    fn new(value: T):
        self.value = value
    pub fn to_string(self) -> string:
        return 'base'
    pub fn get(self) -> T:
        return self.value
    pub fn me(self) -> Box[T]:
        return self
    pub static fn of(v: T) -> Box[T]:
        return Box[T](v)
"""
    )
    run_with_asan(
        tmp_path,
        """from base import Box as Base
class Box[T](Base[list[T]]):
    pub own: T
    fn new(own: T):
        super([own])
        self.own = own
class Use[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn go(self) -> list[T]:
        let a = Box[T](self.v)
        let b = Base[list[T]](a.get())
        return b.me().get()
fn wrap[T](v: T) -> T:
    return Base[T](v).get()
fn main() -> None:
    let b = Box[string](`a{1}`)
    print(`{b}`)
    print(b.me().value)
    print(b.own)
    print(Use[string]('u').go())
    print(wrap(3))
    print(Box[int32].of([4]).get())
""",
        "base\n[a1]\na1\n[u]\n3\n[4]\n",
    )


def test_methods_with_effects_tasks_and_generators_build_generic_classes(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: type arguments also change their order.
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask(q: string) -> int32:
        ...
class Inner[A, B]:
    pub a: A
    pub b: B
    fn new(a: A, b: B):
        self.a = a
        self.b = b
    pub static fn of(b: B, a: A) -> Inner[A, B]:
        return Inner[A, B](a, b)
    pub async fn later(self) -> Inner[B, A]:
        return Inner[B, A](self.b, self.a)
class Outer[T, U]:
    t: T
    u: U
    fn new(t: T, u: U):
        self.t = t
        self.u = u
    fn ask(self) -> Inner[U, T] & {Ask}:
        let n = perform Ask.ask('q')
        return Inner[U, T](self.u, self.t)
    fn stat(self) -> Inner[U, list[T]]:
        return Inner[U, list[T]].of([self.t], self.u)
    async fn job(self) -> Inner[T, U]:
        let i = await Inner[U, T](self.u, self.t).later()
        return i
    fn gen(self) -> Iterator[Inner[T, T]]:
        yield Inner[T, T](self.t, self.t)
fn show(o: Outer[string, int32]) -> Result[None, PipelineError]:
    for i in o.gen():
        print(i.b)
    return Ok(None)
async fn main() -> None:
    let o = Outer[string, int32](`t{1}`, 7)
    let r = handle o.ask():
        effect Ask.ask(q) => resume 1
    print(r.a)
    print(r.b)
    print(o.stat().b)
    let j = await o.job()
    print(j.a)
    print(j.b)
    let done = show(o)
""",
        "7\nt1\n[t1]\nt1\n7\nt1\n",
    )


def test_built_classes_override_methods_and_meet_protocols(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: `to_string` runs in an interpolation.
    run_with_asan(
        tmp_path,
        """protocol Named:
    fn name(self) -> string:
        ...
class Leaf[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn name(self) -> string:
        return 'leaf'
    fn to_string(self) -> string:
        return self.name()
class Big[T](Leaf[T]):
    fn new(v: T):
        super(v)
    override fn name(self) -> string:
        return 'big'
class Factory[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn make(self) -> Leaf[T]:
        return Leaf[T](self.v)
    fn proto(self) -> Named:
        return Big[T](self.v)
    fn text(self) -> string:
        let b = Big[T](self.v)
        return `<{b}>`
class SubF[T](Factory[T]):
    fn new(v: T):
        super(v)
    override fn make(self) -> Leaf[T]:
        return Big[T](self.v)
class StrF(SubF[string]):
    fn new():
        super(`s{1}`)
fn main() -> None:
    let fs: list[Factory[string]] = [SubF[string]('a')]
    for f in fs:
        print(f.make().name())
        print(f.proto().name())
        print(f.text())
    print(StrF().make().v)
    let base: Factory[string] = StrF()
    print(base.make().name())
""",
        "big\nbig\n<big>\ns1\nbig\n",
    )


def test_generic_methods_build_classes_of_their_own_type_parameters(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: one generic method calls another with a wider type.
    run_with_asan(
        tmp_path,
        """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn conv[U](self, f: Callable[T, U]) -> Box[U]:
        return Box[U](f(self.v))
    fn a[U](self, u: U) -> int32:
        return self.b[list[U]]([u])
    fn b[V](self, v: V) -> int32:
        let h = Hold[V, T](v, self.v)
        return h.n
class Hold[A, B]:
    pub a: A
    pub b: B
    pub n: int32 = 9
    fn new(a: A, b: B):
        self.a = a
        self.b = b
fn main() -> None:
    let b = Box[int32](4).conv(lambda x: int32 => `m{x}`)
    print(b.v)
    print(b.a('k'))
""",
        "m4\n9\n",
    )


def test_field_defaults_build_generic_classes(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: a subclass names the type parameters in its own way.
    run_with_asan(
        tmp_path,
        """class Inn[T]:
    pub l: list[T] = []
class Outt[T]:
    pub i: Inn[T] = Inn[T]()
    fn new(v: T):
        let t = Inn[T]()
        t.l.append(v)
        self.i := t
class Sub[T](Outt[Option[T]]):
    fn new(v: T):
        super(v)
class Bag[A]:
    pub i: Inn[A] = Inn[A]()
class Net[T, A](Bag[tuple[A, T]]):
    pub j: Inn[T] = Inn[T]()
class Wide[T](Net[T, string]):
    pub k: T
    fn new(k: T):
        self.k = k
fn bag[T](v: T) -> Net[int32, T]:
    return Net[int32, T]()
fn main() -> None:
    let n = bag('a')
    n.i.l.append((`x{1}`, 2))
    n.j.l.append(3)
    print(n.i.l)
    print(n.j.l)
    let w = Wide[string]('w')
    w.i.l.append((w.k, `y{3}`))
    print(w.i.l)
    print(w.j.l)
    print(Outt[string](`o{1}`).i.l)
    print(len(Sub[string](`o{1}`).i.l))
""",
        "[(x1, 2)]\n[3]\n[(w, y3)]\n[]\n[o1]\n1\n",
    )


def test_local_functions_build_generic_classes(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: a local function uses the T around it.
    run_with_asan(
        tmp_path,
        """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v
fn outer[T](v: T) -> T:
    fn inner(x: T) -> Box[T]:
        return Box[T](x)
    return inner(v).v
class C[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn go(self) -> T:
        fn inner(x: T) -> Box[T]:
            return Box[T](x)
        return inner(self.v).v
fn main() -> None:
    print(outer('a'))
    print(C[int32](2).go())
""",
        "a\n2\n",
    )


def test_generic_classes_build_generic_records(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: records and classes specialize each other.
    run_with_asan(
        tmp_path,
        """record R[X]:
    v: X
    b: Option[X]
record S[A, B]:
    a: R[A]
    b: B
class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn r(self) -> R[T]:
        return R[T] { v: self.v, b: self.v }
    fn r2(self) -> S[list[T], T]:
        let r = R[list[T]] { v: [self.v], b: [self.v] }
        return S[list[T], T] { a: r, b: self.v }
class Outer[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn b(self) -> Box[R[T]]:
        return Box[R[T]](R[T] { v: self.v, b: self.v })
fn main() -> None:
    let r = Outer[string](`q{1}`).b()
    print(r.v.v)
    let s = Box[string]('z').r2()
    print(s.a.v)
    print(s.b)
""",
        "q1\n[z]\nz\n",
    )


def test_generic_classes_return_other_specializations(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: each chain of types comes to an end.
    run_with_asan(
        tmp_path,
        """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn to[U](self, u: U) -> Box[U]:
        return Box[U](u)
    fn swap[U](self, u: U) -> Pair[U, T]:
        return Pair[U, T](u, self.v)
class Pair[A, B]:
    pub a: A
    pub b: B
    fn new(a: A, b: B):
        self.a = a
        self.b = b
    fn swap(self) -> Pair[B, A]:
        return Pair[B, A](self.b, self.a)
fn main() -> None:
    let b = Box[int32](1)
    print(b.to('x').to(true).to(2).v)
    print(b.swap('k').swap().b)
    print(b.to('x').swap('k').b)
""",
        "2\nk\nx\n",
    )


def test_a_generic_function_builds_classes_inside_try(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: the body of a `try` is not a child of its node.
    run_with_asan(
        tmp_path,
        """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v
fn f[T](v: T) -> Result[list[T], string]:
    try:
        let b = Box[list[T]]([v])
        return Ok(b.v)
    finally:
        print('end')
class U[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn go(self) -> Result[T, string]:
        try:
            return Ok(Box[T](self.v).v)
        finally:
            print('end')
fn main() -> None:
    match f('a'):
        Ok(l) => print(l)
        Err(e) => print(e)
    match U[int32](3).go():
        Ok(l) => print(l)
        Err(e) => print(e)
""",
        "end\n[a]\nend\n3\n",
    )

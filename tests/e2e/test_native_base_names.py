"""Names of base classes across modules, as in docs/examples/02-intermediate/12-modules-and-imports.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_a_hidden_base_keeps_its_name_apart_from_a_local_class(tmp_path):
    # docs/examples/02-intermediate/12-modules-and-imports.sl: the subclass is also called `Base`.
    (tmp_path / "m1.sl").write_text(
        """class Base:
    pub a: int32 = 1
    pub fn fa(self) -> int32:
        return self.a
export class L1(Base):
    pub l1: int32 = 11
"""
    )
    run_with_asan(
        tmp_path,
        """from m1 import L1
class Base(L1):
    pub b: int32 = 5
fn main() -> None:
    let b = Base()
    print(b.fa())
    print(b.a)
    print(b.b)
""",
        "1\n1\n5\n",
    )


def test_a_base_class_may_name_its_module(tmp_path):
    # docs/examples/02-intermediate/12-modules-and-imports.sl: `shapes.Box` as a base, like any other type.
    (tmp_path / "shapes.sl").write_text("export class Box:\n    pub n: int32 = 1\n")
    run_with_asan(
        tmp_path,
        """import shapes

class Sub(shapes.Box):
    pub m: int32 = 2

fn main() -> None:
    let base: shapes.Box = Sub()
    print(base.n)
    print(Sub().n + Sub().m)
""",
        "1\n3\n",
    )


def test_a_generic_hidden_base_is_not_an_unrelated_local_class(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: an unrelated local class has the name of the base.
    (tmp_path / "m1.sl").write_text(
        """class Base[U]:
    pub a: U
    fn new(a: U):
        self.a = a
    pub fn fa(self) -> U:
        return self.a
    pub fn ge[T](self, t: T) -> T:
        return t
export class L1[V](Base[V]):
    fn new(a: V):
        super(a)
"""
    )
    run_with_asan(
        tmp_path,
        """from m1 import L1
class Base:
    pub z: string = 'local'
    pub fn fa(self) -> string:
        return 'wrong'
    pub fn ge[T](self, t: T) -> string:
        return 'wrong'
class D(L1[int32]):
    pub d: int32
    fn new(d: int32):
        super(d + 1)
        self.d = d
class E(Base):
    pub d: int32 = 1
fn main() -> None:
    let d = D(5)
    print(d.fa())
    print(d.ge('t'))
    print(d.a)
""",
        "6\nt\n6\n",
    )


def test_two_hidden_bases_with_one_name(tmp_path):
    # docs/examples/02-intermediate/12-modules-and-imports.sl: both modules call their base `Base`.
    (tmp_path / "m1.sl").write_text(
        """class Base:
    pub a: int32 = 1
    pub fn fa(self) -> int32:
        return self.a
export class L1(Base):
    pub l1: int32 = 11
"""
    )
    (tmp_path / "m2.sl").write_text(
        """class Base:
    pub b: string = 'b'
    pub fn fb(self) -> string:
        return self.b
export class L2(Base):
    pub l2: int32 = 22
"""
    )
    run_with_asan(
        tmp_path,
        """from m1 import L1
from m2 import L2
class D(L1, L2):
    pub d: int32 = 3
fn main() -> None:
    let d = D()
    print(d.fa())
    print(d.fb())
    let x: L2 = d
    print(x.fb())
""",
        "1\nb\nb\n",
    )


def test_one_base_under_two_names(tmp_path):
    # docs/examples/02-intermediate/12-modules-and-imports.sl: one module imports the shared base with `as`.
    (tmp_path / "box.sl").write_text(
        """export class Box:
    pub a: int32 = 1
    pub fn n(self) -> string:
        return 'box'
"""
    )
    (tmp_path / "l.sl").write_text(
        """from box import Box as Parent
export class L(Parent):
    pub l: int32 = 2
    pub override fn n(self) -> string:
        return `{super.n()} l`
"""
    )
    run_with_asan(
        tmp_path,
        """from box import Box
from l import L
class R(Box):
    pub r: int32 = 3
    pub override fn n(self) -> string:
        return `{super.n()} r`
class D(L, R):
    pub d: int32 = 4
fn main() -> None:
    let d = D()
    print(d.n())
    let b: Box = d
    print(b.a)
    print(b.n())
""",
        "box r l\n1\nbox r l\n",
    )


def test_bases_written_through_their_module(tmp_path):
    # docs/examples/02-intermediate/12-modules-and-imports.sl: generic, abstract, and re-exported bases.
    (tmp_path / "shapes.sl").write_text(
        """export class Box[T]:
    pub n: T
    fn new(n: T):
        self.n = n
    pub fn get(self) -> T:
        return self.n
    pub fn d(self) -> string:
        return 'box'
    pub static fn st() -> int32:
        return 8
export abstract class Abs:
    pub fn q(self) -> int32:
        ...
export class Tag:
    pub t: string = 'tag'
    pub fn d(self) -> string:
        return 'tag'
"""
    )
    (tmp_path / "lib.sl").write_text(
        """import shapes
export shapes
export class Deep(shapes.Box[string]):
    fn new():
        super('deep')
    pub override fn d(self) -> string:
        return `{super.d()} deep`
"""
    )
    run_with_asan(
        tmp_path,
        """import shapes
import lib
import shapes as sh
class Box:
    pub z: int32 = 1
class Sub(shapes.Box[int32]):
    pub m: int32 = 2
    fn new(n: int32):
        super(n)
    pub override fn d(self) -> string:
        return `{super.d()} sub`
class Two[X](shapes.Tag, shapes.Box[X]):
    fn new(n: X):
        super(n=n)
    pub override fn d(self) -> string:
        return `{super.d()} two`
class Via(lib.Deep):
    fn new():
        super()
class Con(shapes.Abs):
    pub override fn q(self) -> int32:
        return 5
class Dot(lib.shapes.Tag):
    pub e: int32 = 1
fn main() -> None:
    let s = Sub(4)
    print(s.n)
    print(s.get())
    print(s.d())
    let b: shapes.Box[int32] = s
    print(b.d())
    let t = Two[string]('x')
    let tb: sh.Box[string] = t
    print(tb.get())
    print(tb.d())
    print(t.t)
    print(Via().d())
    print(Via().get())
    let c: shapes.Abs = Con()
    print(c.q())
    print(Sub.st())
    print(Dot().t)
    let tg: shapes.Tag = t
    print(tg.t)
""",
        "4\n4\nbox sub\nbox sub\nx\ntag two\ntag\nbox deep\ndeep\n5\n8\ntag\ntag\n",
    )


def test_modules_that_name_a_base_differently_share_its_generic_method(tmp_path):
    # docs/examples/02-intermediate/12-modules-and-imports.sl: `Box` and `shapes.Box` are one class.
    (tmp_path / "shapes.sl").write_text(
        """export class Box:
    pub n: int32 = 1
    pub fn ge[T](self, t: T) -> list[T]:
        return [t]
export fn call(b: Box) -> list[string]:
    return b.ge('m')
"""
    )
    run_with_asan(
        tmp_path,
        """import shapes
class Tag:
    pub t: int32 = 7
class Sub(Tag, shapes.Box):
    pub m: int32 = 2
    pub override fn ge[T](self, t: T) -> list[T]:
        return [t, t]
class Low(Sub):
    pub k: int32 = 2
fn main() -> None:
    let s = Sub()
    print(s.ge(1))
    let b: shapes.Box = s
    print(b.ge(2))
    print(shapes.call(s))
    print(shapes.call(Low()))
    print(shapes.call(shapes.Box()))
    let t: tuple[shapes.Box, int32] = (Low(), 1)
    let (q, _) = t
    print(q.n)
    print(q.ge('z'))
    let g: Tag = Low()
    print(g.t)
""",
        "[1, 1]\n[2, 2]\n[m, m]\n[m, m]\n[m]\n1\n[z, z]\n7\n",
    )

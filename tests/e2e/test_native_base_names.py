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

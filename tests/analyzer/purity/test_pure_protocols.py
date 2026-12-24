"""A pure requirement of a parent, of a joined bound and of a static method. See docs/examples/03-advanced/16d-protocol-parents.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.analyzer.purity.programs import errors

TYPES = """\
let seen: list[int64] = []
class Good:
    pub v: list[int64] = []
    pub fn size(self) -> int64:
        return self.v.len()
    pub fn name(self) -> string:
        return 'g'
    pub static fn make() -> Good:
        return Good()
class Bad:
    pub v: list[int64] = []
    pub fn size(self) -> int64:
        seen.append(1)
        return 1
    pub fn name(self) -> string:
        return 'g'
    pub static fn make() -> Bad:
        seen.append(1)
        return Bad()
class Base:
    pub fn name(self) -> string:
        return 'g'
    pub fn size(self) -> int64:
        return 1
class Sub(Base):
    pub override fn size(self) -> int64:
        seen.append(1)
        return 1
protocol PureSize:
    pure fn size(self) -> int64
protocol Size:
    fn size(self) -> int64
protocol Named:
    fn name(self) -> string
protocol Child(PureSize):
    fn name(self) -> string
protocol Again(PureSize):
    fn size(self) -> int64
protocol Stronger(Size):
    pure fn size(self) -> int64
protocol Both(Size, PureSize):
    fn name(self) -> string
protocol Grand(Child):
    ...
protocol Maker:
    static fn make() -> Self
protocol PureMaker:
    static pure fn make() -> Self
protocol Many(Maker, PureMaker):
    ...
"""

BAD = {
    "PureSize-value-Bad": """\
pure fn f(x: PureSize) -> int64:
    return x.size()
fn use(b: Bad) -> int64:
    return f(b)
""",
    "PureSize-value-Base": """\
pure fn f(x: PureSize) -> int64:
    return x.size()
fn use(b: Base) -> int64:
    return f(b)
""",
    "PureSize-bound-Bad": """\
pure fn f[T: PureSize](x: T) -> int64:
    return x.size()
fn use(b: Bad) -> int64:
    return f(b)
""",
    "PureSize-bound-Base": """\
pure fn f[T: PureSize](x: T) -> int64:
    return x.size()
fn use(b: Base) -> int64:
    return f(b)
""",
    "Child-value-Bad": """\
pure fn f(x: Child) -> int64:
    return x.size()
fn use(b: Bad) -> int64:
    return f(b)
""",
    "Child-value-Base": """\
pure fn f(x: Child) -> int64:
    return x.size()
fn use(b: Base) -> int64:
    return f(b)
""",
    "Child-bound-Bad": """\
pure fn f[T: Child](x: T) -> int64:
    return x.size()
fn use(b: Bad) -> int64:
    return f(b)
""",
    "Child-bound-Base": """\
pure fn f[T: Child](x: T) -> int64:
    return x.size()
fn use(b: Base) -> int64:
    return f(b)
""",
    "Again-value-Bad": """\
pure fn f(x: Again) -> int64:
    return x.size()
fn use(b: Bad) -> int64:
    return f(b)
""",
    "Again-value-Base": """\
pure fn f(x: Again) -> int64:
    return x.size()
fn use(b: Base) -> int64:
    return f(b)
""",
    "Again-bound-Bad": """\
pure fn f[T: Again](x: T) -> int64:
    return x.size()
fn use(b: Bad) -> int64:
    return f(b)
""",
    "Again-bound-Base": """\
pure fn f[T: Again](x: T) -> int64:
    return x.size()
fn use(b: Base) -> int64:
    return f(b)
""",
    "Stronger-value-Bad": """\
pure fn f(x: Stronger) -> int64:
    return x.size()
fn use(b: Bad) -> int64:
    return f(b)
""",
    "Stronger-value-Base": """\
pure fn f(x: Stronger) -> int64:
    return x.size()
fn use(b: Base) -> int64:
    return f(b)
""",
    "Stronger-bound-Bad": """\
pure fn f[T: Stronger](x: T) -> int64:
    return x.size()
fn use(b: Bad) -> int64:
    return f(b)
""",
    "Stronger-bound-Base": """\
pure fn f[T: Stronger](x: T) -> int64:
    return x.size()
fn use(b: Base) -> int64:
    return f(b)
""",
    "Both-value-Bad": """\
pure fn f(x: Both) -> int64:
    return x.size()
fn use(b: Bad) -> int64:
    return f(b)
""",
    "Both-value-Base": """\
pure fn f(x: Both) -> int64:
    return x.size()
fn use(b: Base) -> int64:
    return f(b)
""",
    "Both-bound-Bad": """\
pure fn f[T: Both](x: T) -> int64:
    return x.size()
fn use(b: Bad) -> int64:
    return f(b)
""",
    "Both-bound-Base": """\
pure fn f[T: Both](x: T) -> int64:
    return x.size()
fn use(b: Base) -> int64:
    return f(b)
""",
    "Grand-value-Bad": """\
pure fn f(x: Grand) -> int64:
    return x.size()
fn use(b: Bad) -> int64:
    return f(b)
""",
    "Grand-value-Base": """\
pure fn f(x: Grand) -> int64:
    return x.size()
fn use(b: Base) -> int64:
    return f(b)
""",
    "Grand-bound-Bad": """\
pure fn f[T: Grand](x: T) -> int64:
    return x.size()
fn use(b: Bad) -> int64:
    return f(b)
""",
    "Grand-bound-Base": """\
pure fn f[T: Grand](x: T) -> int64:
    return x.size()
fn use(b: Base) -> int64:
    return f(b)
""",
    "Size & PureSizeBad": """\
pure fn f[T: Size & PureSize](x: T) -> int64:
    return x.size()
fn use(b: Bad) -> int64:
    return f(b)
""",
    "Size & PureSizeBase": """\
pure fn f[T: Size & PureSize](x: T) -> int64:
    return x.size()
fn use(b: Base) -> int64:
    return f(b)
""",
    "PureSize & SizeBad": """\
pure fn f[T: PureSize & Size](x: T) -> int64:
    return x.size()
fn use(b: Bad) -> int64:
    return f(b)
""",
    "PureSize & SizeBase": """\
pure fn f[T: PureSize & Size](x: T) -> int64:
    return x.size()
fn use(b: Base) -> int64:
    return f(b)
""",
    "PureSize & NamedBad": """\
pure fn f[T: PureSize & Named](x: T) -> int64:
    return x.size()
fn use(b: Bad) -> int64:
    return f(b)
""",
    "PureSize & NamedBase": """\
pure fn f[T: PureSize & Named](x: T) -> int64:
    return x.size()
fn use(b: Base) -> int64:
    return f(b)
""",
    "Named & AgainBad": """\
pure fn f[T: Named & Again](x: T) -> int64:
    return x.size()
fn use(b: Bad) -> int64:
    return f(b)
""",
    "Named & AgainBase": """\
pure fn f[T: Named & Again](x: T) -> int64:
    return x.size()
fn use(b: Base) -> int64:
    return f(b)
""",
    "Size & Named & PureSizeBad": """\
pure fn f[T: Size & Named & PureSize](x: T) -> int64:
    return x.size()
fn use(b: Bad) -> int64:
    return f(b)
""",
    "Size & Named & PureSizeBase": """\
pure fn f[T: Size & Named & PureSize](x: T) -> int64:
    return x.size()
fn use(b: Base) -> int64:
    return f(b)
""",
    "unmarked-both": """\
pure fn f[T: Size & Named](x: T) -> int64:
    return x.size()
fn use(b: Bad) -> int64:
    return f(b)
""",
    "unmarked-value": """\
pure fn f(x: Size) -> int64:
    return x.size()
""",
    "parent-of-child-value": """\
fn up(x: Stronger) -> Size:
    return x
pure fn f(x: Size) -> int64:
    return x.size()
""",
    "generic-class": """\
class W[T: PureSize]:
    pub item: T
    fn new(item: T):
        self.item = item
    pub pure fn size(self) -> int64:
        return self.item.size()
fn u(b: Bad) -> int64:
    return W(b).size()
""",
    "static-PureMaker": """\
pure fn f[T: PureMaker]() -> T:
    return T.make()
fn u() -> Bad:
    return f[Bad]()
""",
    "static-Many": """\
pure fn f[T: Many]() -> T:
    return T.make()
fn u() -> Bad:
    return f[Bad]()
""",
    "static-Maker & PureMaker": """\
pure fn f[T: Maker & PureMaker]() -> T:
    return T.make()
fn u() -> Bad:
    return f[Bad]()
""",
    "static-unmarked": """\
pure fn f[T: Maker]() -> T:
    return T.make()
fn u() -> Bad:
    return f[Bad]()
""",
    "static-unmarked-pure-caller": """\
fn f[T: Maker]() -> T:
    return T.make()
pure fn u() -> Bad:
    return f[Bad]()
""",
    "static-class": """\
class S:
    pub static pure fn m() -> int64:
        seen.append(1)
        return 1
""",
    "static-shared": """\
let keep = Good()
class K:
    pub v: int32 = 0
    pub static fn make() -> Good:
        return keep
protocol GM:
    static fn make() -> Good
pure fn f[T: GM]() -> int64:
    let g = T.make()
    g.v.append(1)
    return 1
fn u() -> int64:
    return f[K]()
""",
    "static-arg": """\
class K:
    pub v: int32 = 0
    pub static fn fill(xs: list[int64]) -> int64:
        xs.append(1)
        return 1
protocol GM:
    static fn fill(xs: list[int64]) -> int64
pure fn f[T: GM](xs: list[int64]) -> int64:
    return T.fill(xs)
fn u() -> int64:
    return f[K]([])
""",
    "generic-subclass": """\
class A:
    pub v: int32 = 0
    pub fn go(self) -> string:
        return 'a'
class L:
    pub fn to_string(self) -> string:
        seen.append(1)
        return 'l'
class G[T](A):
    pub item: T
    fn new(item: T):
        self.item = item
    pub override fn go(self) -> string:
        return `{self.item}`
pure fn f(a: A) -> string:
    return a.go()
""",
}

GOOD = {
    "PureSize-value": """\
pure fn f(x: PureSize) -> int64:
    return x.size()
fn use(b: Good) -> int64:
    return f(b)
""",
    "PureSize-bound": """\
pure fn f[T: PureSize](x: T) -> int64:
    return x.size()
fn use(b: Good) -> int64:
    return f(b)
""",
    "Child-value": """\
pure fn f(x: Child) -> int64:
    return x.size()
fn use(b: Good) -> int64:
    return f(b)
""",
    "Child-bound": """\
pure fn f[T: Child](x: T) -> int64:
    return x.size()
fn use(b: Good) -> int64:
    return f(b)
""",
    "Again-value": """\
pure fn f(x: Again) -> int64:
    return x.size()
fn use(b: Good) -> int64:
    return f(b)
""",
    "Again-bound": """\
pure fn f[T: Again](x: T) -> int64:
    return x.size()
fn use(b: Good) -> int64:
    return f(b)
""",
    "Stronger-value": """\
pure fn f(x: Stronger) -> int64:
    return x.size()
fn use(b: Good) -> int64:
    return f(b)
""",
    "Stronger-bound": """\
pure fn f[T: Stronger](x: T) -> int64:
    return x.size()
fn use(b: Good) -> int64:
    return f(b)
""",
    "Both-value": """\
pure fn f(x: Both) -> int64:
    return x.size()
fn use(b: Good) -> int64:
    return f(b)
""",
    "Both-bound": """\
pure fn f[T: Both](x: T) -> int64:
    return x.size()
fn use(b: Good) -> int64:
    return f(b)
""",
    "Grand-value": """\
pure fn f(x: Grand) -> int64:
    return x.size()
fn use(b: Good) -> int64:
    return f(b)
""",
    "Grand-bound": """\
pure fn f[T: Grand](x: T) -> int64:
    return x.size()
fn use(b: Good) -> int64:
    return f(b)
""",
    "Size & PureSize": """\
pure fn f[T: Size & PureSize](x: T) -> int64:
    return x.size()
fn use(b: Good) -> int64:
    return f(b)
""",
    "PureSize & Size": """\
pure fn f[T: PureSize & Size](x: T) -> int64:
    return x.size()
fn use(b: Good) -> int64:
    return f(b)
""",
    "PureSize & Named": """\
pure fn f[T: PureSize & Named](x: T) -> int64:
    return x.size()
fn use(b: Good) -> int64:
    return f(b)
""",
    "Named & Again": """\
pure fn f[T: Named & Again](x: T) -> int64:
    return x.size()
fn use(b: Good) -> int64:
    return f(b)
""",
    "Size & Named & PureSize": """\
pure fn f[T: Size & Named & PureSize](x: T) -> int64:
    return x.size()
fn use(b: Good) -> int64:
    return f(b)
""",
    "unmarked-both": """\
pure fn f[T: Size & Named](x: T) -> int64:
    return x.size()
fn use(b: Good) -> int64:
    return f(b)
""",
    "child-to-parent": """\
pure fn g(x: PureSize) -> int64:
    return x.size()
pure fn f(x: Grand) -> int64:
    return g(x)
""",
    "static-PureMaker": """\
pure fn f[T: PureMaker]() -> T:
    return T.make()
fn u() -> Good:
    return f[Good]()
""",
    "static-Many": """\
pure fn f[T: Many]() -> T:
    return T.make()
fn u() -> Good:
    return f[Good]()
""",
    "static-Maker & PureMaker": """\
pure fn f[T: Maker & PureMaker]() -> T:
    return T.make()
fn u() -> Good:
    return f[Good]()
""",
    "static-unmarked": """\
pure fn f[T: Maker]() -> T:
    return T.make()
fn u() -> Good:
    return f[Good]()
""",
    "static-unmarked-pure-caller": """\
fn f[T: Maker]() -> T:
    return T.make()
pure fn u() -> Good:
    let g = f[Good]()
    g.v.append(1)
    return g
""",
    "static-class": """\
class S:
    pub static pure fn m() -> int64:
        return 1
pure fn f() -> int64:
    return S.m()
""",
}


@pytest.mark.parametrize("program", BAD.values(), ids=BAD)
def test_protocol_with_an_effect_is_not_pure(tmp_path: Path, program: str) -> None:
    found = errors(tmp_path, TYPES + program)

    assert found
    assert {code for code, *_ in found} <= {"E0390", "E0391", "E0392", "E0393"}


@pytest.mark.parametrize("program", GOOD.values(), ids=GOOD)
def test_protocol_without_an_effect_is_pure(tmp_path: Path, program: str) -> None:
    assert errors(tmp_path, TYPES + program) == []


@pytest.mark.parametrize(("effect", "codes"), [("", []), ("seen.append(1)\n        ", ["E0393"])])
def test_a_program_without_a_pure_function_checks_its_protocols(tmp_path: Path, effect: str, codes: list[str]) -> None:
    source = f"""let seen: list[int32] = []
protocol Shape:
    pure fn area(self) -> int32
class Square:
    pub fn area(self) -> int32:
        {effect}return 4
fn show(shape: Shape) -> None:
    print(shape.area())
show(Square())
"""

    assert [code for code, *_ in errors(tmp_path, source)] == codes

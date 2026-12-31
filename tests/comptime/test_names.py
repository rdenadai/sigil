"""Which names a `comptime` expression reads, as in docs/examples/04-expert/33-comptime.sl.

A name that is something else than a variable must not lead to a constant of the same name, and a change of anything
that a value depends on must give a new value.
"""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from src import build_cache
from src.comptime.runner import Runner
from src.comptime.values import VALUE
from src.module_compiler import analyze_module_graph
from src.specialization.nodes import _walk_ast_nodes
from tests.comptime.programs import constants, errors, graph_of

MAIN = "\nfn main() -> None:\n    print(1)\n"

# In each program `f` gives 4, and `T` is no variable of the module.
OTHER_THINGS = {
    "type param of function": """
fn g[T](x: T) -> T:
    let y: T = x
    return y
fn f() -> int64:
    return g[int64](4)
""",
    "type param of enum": """
enum Val[T]:
    P { a: T, b: list[T] }
    Q
fn f() -> int64:
    let v: Val[int64] = Val.P { a: 4, b: [] }
    return match v:
        P { a: n } => n
        _ => 0
""",
    "type param of gadt": """
enum Val[T]:
    P { a: int64 } -> Val[int64]
    L { a: list[T] } -> Val[list[T]]
fn f() -> int64:
    let v = Val.P { a: 4 }
    return match v:
        P { a: n } => n
""",
    "type param of record": """
record Rec[T]:
    a: T
    b: list[T]
fn f() -> int64:
    let v: Rec[int64] = Rec { a: 4, b: [] }
    return v.a
""",
    "type param of class": """
class Box[T]:
    pub a: T
    fn new(self, a: T) -> None:
        self.a = a
    fn get(self) -> T:
        return self.a
fn f() -> int64:
    return Box(int64(4)).get()
""",
    "type param of method": """
class Box:
    pub a: int64 = 4
    fn get[T](self, x: T) -> T:
        return x
fn f() -> int64:
    return Box().get(int64(4))
""",
    "type param of protocol": """
protocol Get[T]:
    fn get(self) -> T
class Box:
    pub a: int64 = 4
    fn get(self) -> int64:
        return self.a
fn g[S: Get[int64]](x: S) -> int64:
    return x.get()
fn f() -> int64:
    return g(Box())
""",
    "associated type": """
protocol Get:
    type T
    pure fn get(self) -> T
class Box:
    pub a: int64 = 4
    fn get(self) -> int64:
        return self.a
fn g(x: Get[T = int64]) -> int64:
    return x.get()
fn f() -> int64:
    return g(Box())
""",
    "local": """
fn f() -> int64:
    let T: int64 = 4
    return T
""",
    "local const": """
fn f() -> int64:
    const T: int64 = 4
    return T
""",
    "local of a block": """
fn f() -> int64:
    let r: int64 = 0
    if r == 0:
        let T: int64 = 4
        r := T
    return r
""",
    "parameter": """
fn g(T: int64) -> int64:
    return T
fn f() -> int64:
    return g(4)
""",
    "default reads a parameter": """
fn g(T: int64, y: int64 = T) -> int64:
    return y
fn f() -> int64:
    return g(4)
""",
    "method parameter": """
class Box:
    pub a: int64 = 4
    fn get(self, T: int64) -> int64:
        return T
fn f() -> int64:
    return Box().get(4)
""",
    "lambda parameter": """
fn f() -> int64:
    let g = lambda T: int64 => T + 1
    return g(3)
""",
    "nested function": """
fn f() -> int64:
    fn T(x: int64) -> int64:
        return x
    return T(4)
""",
    "loop variable": """
fn f() -> int64:
    let r: int64 = 0
    for T in [int64(1), 3]:
        r += T
    return r
""",
    "field of record": """
record Rec:
    T: int64
fn f() -> int64:
    let v = Rec { T: 4 }
    return v.T
""",
    "field in a pattern": """
record Rec:
    T: int64
fn f() -> int64:
    let v = Rec { T: 4 }
    return match v:
        Rec { T: n } => n
        _ => 0
""",
    "short field in a pattern": """
record Rec:
    T: int64
fn f() -> int64:
    let v = Rec { T: 4 }
    return match v:
        Rec { T } => T
        _ => 0
""",
    "field that an invariant reads": """
record Rec:
    T: int64
    invariant T > 0
fn f() -> int64:
    let v = Rec { T: 4 }
    return v.T
""",
    "attribute": """
class Box:
    pub T: int64 = 4
fn f() -> int64:
    let b = Box()
    b.T := 4
    return b.T
""",
    "static attribute": """
class Box:
    pub static T: int64 = 4
fn f() -> int64:
    return Box.T
""",
    "method": """
class Box:
    pub a: int64 = 4
    fn T(self) -> int64:
        return self.a
fn f() -> int64:
    return Box().T()
""",
    "named argument=": """
fn g(T: int64) -> int64:
    return 4
fn f() -> int64:
    return g(T=4)
""",
    "variant": """
enum Val:
    T
    Other
fn f() -> int64:
    let v = Val.T
    return v == Val.T ? 4 : 0
""",
    "variant with fields": """
enum Val:
    T { a: int64 }
    Other
fn f() -> int64:
    let v = Val.T { a: 4 }
    return match v:
        T { a } => a
        _ => 0
""",
    "variant in a pattern": """
enum Val:
    T
    Other
fn f() -> int64:
    let v = Val.T
    return match v:
        T => 4
        _ => 0
""",
    "qualified variant in a pattern": """
enum Val:
    T { a: int64 }
    Other
fn f() -> int64:
    let v = Val.T { a: 4 }
    return match v:
        Val.T { a } => a
        Val.Other => 0
""",
    "or pattern": """
enum Val:
    T { a: int64 }
    Other { a: int64 }
fn f() -> int64:
    let v = Val.T { a: 4 }
    return match v:
        T { a } or Other { a } => a
""",
    "or pattern binding": """
enum Val:
    A { a: int64 }
    B { a: int64 }
fn f() -> int64:
    let v = Val.A { a: 4 }
    return match v:
        A { a: T } or B { a: T } => T
""",
    "name in a pattern": """
fn f() -> int64:
    return match int64(4):
        T if T > 0 => T
        _ => 0
""",
    "name of a type pattern": """
fn f() -> int64:
    let v: Union[int64, string] = int64(4)
    return match v:
        T: int64 => T
        _ => 0
""",
    "name in a guard": """
fn f() -> int64:
    return match int64(4):
        T if T > 2 => 4
        _ => 0
""",
    "rest in a pattern": """
fn f() -> int64:
    return match [int64(1), 2]:
        [x, ...T] => int64(len(T)) + 3
        _ => 0
""",
    "list pattern": """
fn f() -> int64:
    return match [int64(1), 4]:
        [_, T] => T
        _ => 0
""",
    "destructuring": """
fn f() -> int64:
    let (T, x) = (int64(4), 2)
    return T
""",
    "destructuring record": """
record Rec:
    a: int64
fn f() -> int64:
    let Rec { a: T } = Rec { a: 4 }
    return T
""",
    "pattern in a lambda": """
enum Val:
    A { a: int64 }
    B
fn f() -> int64:
    let g = lambda v: Val => match v:
        A { a: T } => T
        B => 0
    return g(Val.A { a: 4 })
""",
    "pattern in an argument": """
enum Val:
    A { a: int64 }
    B
fn g(x: int64) -> int64:
    return x
fn f() -> int64:
    let v = Val.A { a: 4 }
    return g(match v:
        A { a: T } => T
        B => 0
    )
""",
    "catch": """
fn g(x: int64) -> Result[int64, int64]:
    return Err(4)
fn h() -> Result[int64, int64]:
    try:
        return Ok(try g(1))
    catch Err(T):
        return Ok(T)
fn f() -> int64:
    return match h():
        Ok(v) => v
        Err(_) => 0
""",
    "handler parameter": """
effect Ask:
    fn next(n: int64) -> int64:
        ...
fn g() -> int64 & {Ask}:
    return perform Ask.next(2)
fn f() -> int64:
    return handle g():
        effect Ask.next(T):
            return resume T * 2
""",
    "effect operation": """
effect Ask:
    fn T(n: int64) -> int64:
        ...
fn g() -> int64 & {Ask}:
    return perform Ask.T(2)
fn f() -> int64:
    return handle g():
        effect Ask.T(n):
            return resume n * 2
""",
    "operation parameter": """
effect Ask:
    fn next(T: int64) -> int64:
        ...
fn g() -> int64 & {Ask}:
    return perform Ask.next(2)
fn f() -> int64:
    return handle g():
        effect Ask.next(n):
            return resume n * 2
""",
    "name of a contract": """
fn g(T: int64) -> int64:
    requires T > 0
    ensures result == T
    return T
fn f() -> int64:
    return g(4)
""",
    "literal suffix": """
record Meter:
    value: int64
literal T: Meter = Meter { value: $value }
fn f() -> int64:
    return 4T.value
""",
    "row field": """
fn g[S: { T: int64 }](x: S) -> int64:
    return x.T
record Rec:
    T: int64
fn f() -> int64:
    return g(Rec { T: 4 })
""",
    "map key text": """
fn f() -> int64:
    return {'T': int64(4)}.get('T', 0)
""",
}


@pytest.mark.parametrize("name", OTHER_THINGS)
def test_another_thing_with_the_name_of_a_constant(tmp_path: Path, runner: Runner, name: str) -> None:
    source = OTHER_THINGS[name]
    assert constants(tmp_path, runner, f"{source}const T = comptime f()\n{MAIN}") == {"T": "4"}
    module = source.replace("fn f(", "export fn f(") + "export let T: int64 = 1\n"
    assert constants(tmp_path, runner, f"import lib\nconst T = comptime lib.f()\n{MAIN}", lib=module) == {"T": "4"}


VAL = "export enum Val:\n    B\n    C { a: int64 }\n"
POINT = """export record Point:
    size: int64
export let size: int64 = 9
export fn make() -> Point:
    return Point { size: 4 }
export fn same(x: int64) -> int64:
    return x
"""


@pytest.mark.parametrize(
    "source",
    [
        # The name of a variant alone looks like a new name, so what the arm reads can be the constant.
        f"{VAL}const B: int64 = 4\nfn f(v: Val) -> int64:\n    return match v:\n        B => B\n        _ => 0\n"
        "const VALUE = comptime f(Val.B)\n",
        f"{VAL}const B: int64 = 4\nfn f(v: Val) -> int64:\n    return match v:\n        B if B > 3 => 4\n        _ => 0\n"
        "const VALUE = comptime f(Val.B)\n",
        "from lib import Val\nconst B: int64 = 4\nfn f(v: Val) -> int64:\n    return match v:\n        B => B\n"
        "        _ => 0\nconst VALUE = comptime f(Val.B)\n",
        f"{VAL}const B: int64 = 1\nfn f(v: int64) -> int64:\n    return match v:\n        B if B > 0 => B\n"
        "        _ => 0\nconst VALUE = comptime f(4)\n",
        # A default sees the parameters before it, and no other.
        "const b: int64 = 4\nfn f(a: int64 = b, b: int64 = 1) -> int64:\n    return a\nconst VALUE = comptime f()\n",
        "const a: int64 = 4\nfn f(a: int64 = a) -> int64:\n    return a\nconst VALUE = comptime f()\n",
        "const n: int64 = 4\nfn f() -> int64:\n    let r = n\n    let n: int64 = 1\n    return r + n - 1\n"
        "const VALUE = comptime f()\n",
        "const N = 4\nfn f() -> int64:\n    let x: array[bool, N] = ![true, true, true, true]\n    return len(x)\n"
        "const VALUE = comptime f()\n",
        "const n: int64 = 4\nfn f() -> int64:\n    for n in [n]:\n        return n\n    return 0\n"
        "const VALUE = comptime f()\n",
        # A suffix, a function and an effect operation do not share the names of the variables.
        "record Meter:\n    value: int64\nliteral m: Meter = Meter { value: $value }\nconst m: int64 = 2\n"
        "fn f() -> int64:\n    return 2m.value + m\nconst VALUE = comptime f()\n",
        "effect Ask:\n    fn n(x: int64) -> int64:\n        ...\nconst n: int64 = 2\nfn g() -> int64 & {Ask}:\n"
        "    return perform Ask.n(n)\nfn f() -> int64:\n    return handle g():\n        effect Ask.n(x):\n"
        "            return resume x * n\nconst VALUE = comptime f()\n",
        # A field is not a member of the module that gives the value.
        "import lib\nfn f() -> int64:\n    return lib.same(lib.make().size)\nconst VALUE = comptime f()\n",
        "import lib as other\nfn f() -> int64:\n    return other.make().size\nconst VALUE = comptime f()\n",
        "import lib as a\nfn g[a](x: a) -> a:\n    return x\nconst VALUE = comptime g(int64(4))\n",
        "from lib import same as size2, make as size\nconst VALUE = comptime size2(size().size)\n",
    ],
)
def test_a_name_leads_to_what_it_stands_for(tmp_path: Path, runner: Runner, source: str) -> None:
    assert constants(tmp_path, runner, source + MAIN, lib=VAL + POINT)["VALUE"] == "4"


def values(folder: Path, runner: Runner, source: str, **modules: str) -> list[object]:
    """The value of each `comptime` expression inside the functions of a program."""
    graph = graph_of(folder, source, **modules)
    analyze_module_graph(graph, runner)
    nodes = _walk_ast_nodes(graph.modules[graph.root_name].ast)
    return [node.metadata[VALUE].value for node in nodes if VALUE in node.metadata]


@pytest.mark.parametrize(
    "body",
    [
        # Two constants with one name, of which the second one reads the first one.
        "const n: int64 = 1\n    if true:\n        const n: int64 = n + 1\n        return comptime same(n + 2)",
        "const a: int64 = B\n    let B: int64 = 9\n    return comptime same(a)",
        "const n: int64 = 3\n    return comptime ap(lambda n: int64 => n + 1, n)",
        "const n: int64 = 2\n    return comptime ((match int64(2):\n        n if n > 0 => n\n        _ => 0\n    ) + n)",
        "const a: int64 = 1\n    return comptime (match Val.C { a: 3 }:\n        C { a: x } => x + a\n        _ => 0\n    )",
        "const C: int64 = 9\n    return comptime (match Val.C { a: 4 }:\n        C { a } => a\n        _ => 0\n    )",
        "let C: int64 = 9\n    return comptime (match Val.C { a: 4 }:\n        C { a } => a\n        _ => 0\n    )",
        "let a: int64 = 9\n    return comptime (match Val.C { a: 4 }:\n        C { a } => a\n        _ => 0\n    )",
        "const size: int64 = 4\n    return comptime (Point { size: size }).size",
        "let size: int64 = 9\n    return comptime (Point { size: 4 }).size",
    ],
)
def test_the_names_of_the_function_around_an_expression(tmp_path: Path, runner: Runner, body: str) -> None:
    source = f"""{VAL}{POINT}
const B: int64 = 4
fn ap(g: Callable[int64, int64] & {{}}, n: int64) -> int64:
    return g(n)
fn f() -> int64:
    {body}
"""
    if "if true" in body:
        source += "    return 0\n"
    assert values(tmp_path, runner, source + MAIN) == [struct.pack("<q", 4).hex()]


@pytest.mark.parametrize("around", ["", "const B: int64 = 1\n    "])
def test_a_name_that_may_be_a_variant_has_no_value(tmp_path: Path, runner: Runner, around: str) -> None:
    """Only the types tell which `B` the arm reads, and a wrong guess would give a wrong value."""
    operand = "comptime (match n:\n        B => B\n        _ => 0\n    )" if around else "0"
    body = (
        around + f"return {operand}"
        if around
        else "return match n:\n        B if B > 0 => comptime same(B)\n        _ => 0"
    )
    source = f"{VAL}{POINT}const B: int64 = 1\nfn f(n: int64) -> int64:\n    {body}\n"
    (error, *_) = errors(tmp_path, runner, source.replace("match n", "match 4") + MAIN)
    assert (error.code, error.message) == ("E0405", "the value of 'B' is not known at compile time")


def test_an_operand_that_writes_a_variable_of_the_module(tmp_path: Path, runner: Runner) -> None:
    source = "let n: int64 = 1\nfn f() -> int64:\n    n := 2\n    return 4\nconst VALUE = comptime f()\n"
    (error,) = errors(tmp_path, runner, source + MAIN)
    assert error.message == "`comptime` cannot read 'n', because a `let` of a module can change"


# Each program gives 4, and 5 when `4` is written `5` in one of its modules.
DEPENDENCIES = {
    "function": "fn f() -> int64:\n    return 4\n",
    "function of a function": "fn g() -> int64:\n    return 4\nfn f() -> int64:\n    return g()\n",
    "function as a value": "fn g() -> int64:\n    return 4\nfn f() -> int64:\n    let h = g\n    return h()\n",
    "function in a pipe": "fn g(x: int64) -> int64:\n    return x + 4\nfn f() -> int64:\n    return int64(0) |> g\n",
    "nested function": "fn f() -> int64:\n    fn g() -> int64:\n        return 4\n    return g()\n",
    "constant": "const N: int64 = 4\nfn f() -> int64:\n    return N\n",
    "constants of a destructuring": "const (N, M) = (int64(4), 1)\nfn f() -> int64:\n    return N\n",
    "constant with a value of its own": "fn g() -> int64:\n    return 4\nconst N = comptime g()\nfn f() -> int64:\n    return N\n",
    "constant in the arm of a variant": f"{VAL}const B: int64 = 4\nfn f() -> int64:\n    return match Val.B:\n        B => B\n        _ => 0\n",
    "constant in a template": "const N: int64 = 4\nfn f() -> int64:\n    return int64(`{N}`)\n",
    "default of a parameter": "const N: int64 = 4\nfn g(n: int64 = N) -> int64:\n    return n\nfn f() -> int64:\n    return g()\n",
    "constant in a lambda": "const N: int64 = 4\nfn f() -> int64:\n    let g = lambda x: int64 => x + N\n    return g(0)\n",
    "default of a record field": "record R:\n    n: int64 = 4\nfn f() -> int64:\n    return (R {}).n\n",
    "constant of a record field": "const N: int64 = 4\nrecord R:\n    n: int64 = N\nfn f() -> int64:\n    return (R {}).n\n",
    "default of an attribute": "class C:\n    pub n: int64 = 4\nfn f() -> int64:\n    return C().n\n",
    "static attribute": "class C:\n    pub static const n: int64 = 4\nfn f() -> int64:\n    return C.n\n",
    "method": "class C:\n    fn g(self) -> int64:\n        return 4\nfn f() -> int64:\n    return C().g()\n",
    "method of a base class": "class A:\n    fn g(self) -> int64:\n        return 4\nclass C(A):\n    pub n: int64 = 1\nfn f() -> int64:\n    return C().g()\n",
    "method that an operator runs": "class C:\n    fn compare(self, other: C) -> int32:\n        return 4 - 5\n    fn g(self) -> int64:\n        return self < C() ? 3 + 1 : 5\nfn f() -> int64:\n    return C().g()\n",
    "default of the field of a variant": "enum E:\n    A { n: int64 = 4 }\n    B\nfn f() -> int64:\n    return match E.A {}:\n        A { n } => n\n        _ => 0\n",
    "generic function": "fn g[T](x: T) -> int64:\n    return 4\nfn f() -> int64:\n    return g('a')\n",
    "protocol and its class": "protocol P:\n    pure fn g(self) -> int64\nclass C:\n    fn g(self) -> int64:\n        return 4\nfn h(p: P) -> int64:\n    return p.g()\nfn f() -> int64:\n    return h(C())\n",
    "numeric literal": "record M:\n    n: int64\nliteral m: M = M { n: $value + 4 }\nfn m() -> int64:\n    return 0\nfn f() -> int64:\n    return 0m.n + m()\n",
    "handler": "effect Ask:\n    fn n() -> int64:\n        ...\nfn g() -> int64 & {Ask}:\n    return perform Ask.n()\nfn f() -> int64:\n    return handle g():\n        effect Ask.n():\n            return resume 4\n",
    "contract": "const N: int64 = 4\nfn g(x: int64) -> int64:\n    requires x == N\n    return x\nfn f() -> int64:\n    return g(4)\n",
    "refinement": "const N: int64 = 4\ntype P = int64 where value <= N\nfn f() -> int64:\n    return match P.from(int64(5)):\n        Ok(_) => 5\n        Err(_) => 3 + 1\n",
    "imported function": ("from lib import f\n", {"lib": "export fn f() -> int64:\n    return 4\n"}),
    "imported name": (
        "from lib import g as h\nfn f() -> int64:\n    return h()\n",
        {"lib": "export fn g() -> int64:\n    return 4\n"},
    ),
    "imported constant": (
        "from lib import N\nfn f() -> int64:\n    return N\n",
        {"lib": "export const N: int64 = 4\n"},
    ),
    "imported literal": (
        "from lib import m as k\nfn f() -> int64:\n    return 0k.n\n",
        {"lib": "export record M:\n    n: int64\nexport literal m: M = M { n: $value + 4 }\n"},
    ),
    "member of a module": (
        "import lib\nfn f() -> int64:\n    return lib.g()\n",
        {"lib": "export fn g() -> int64:\n    return 4\n"},
    ),
    "constant of a module": (
        "import lib as l\nfn f() -> int64:\n    return l.N\n",
        {"lib": "export const N: int64 = 4\n"},
    ),
    "type of a module": (
        "import lib\nfn f() -> int64:\n    let r: lib.R = lib.make()\n    return r.n\n",
        {"lib": "export record R:\n    n: int64 = 4\nexport fn make() -> R:\n    return R {}\n"},
    ),
    "name that a module exports again": (
        "from lib import g\nfn f() -> int64:\n    return g()\n",
        {"lib": "from low import g\nexport g\n", "low": "export fn g() -> int64:\n    return 4\n"},
    ),
    "function behind a module": (
        "import lib\nfn f() -> int64:\n    return lib.g()\n",
        {
            "lib": "import low\nexport fn g() -> int64:\n    return low.h()\n",
            "low": "export fn h() -> int64:\n    return 4\n",
        },
    ),
}


@pytest.mark.parametrize("name", DEPENDENCIES)
def test_a_change_gives_a_new_value(tmp_path: Path, runner: Runner, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setattr(build_cache, "_STARTED", 1 << 62)  # Values are kept from the first build on.
    entry = DEPENDENCIES[name]
    source, modules = entry if isinstance(entry, tuple) else (entry, {})
    source += f"const VALUE = comptime f()\n{MAIN}"
    changed = {module: text.replace("4", "5") for module, text in modules.items()}
    new = source if modules else source.replace("4", "5").replace("int65", "int64")
    changed = {module: text.replace("int65", "int64") for module, text in changed.items()}
    for text, others, value in ((source, modules, "4"), (new, changed, "5"), (source, modules, "4")):
        assert constants(tmp_path, runner, text, **others)["VALUE"] == value


def test_a_member_of_a_module_in_a_folder(tmp_path: Path, runner: Runner) -> None:
    (tmp_path / "app").mkdir()
    (tmp_path / "app/math.sl").write_text("export fn g() -> int64:\n    return 4\nexport let h: int64 = 1\n")
    (tmp_path / "app/text.sl").write_text("export fn h() -> int64:\n    return 0\nexport let g: int64 = 1\n")
    source = "import app.math\nimport app.text\nconst VALUE = comptime (app.math.g() + app.text.h())\n"
    assert constants(tmp_path, runner, source + MAIN) == {"VALUE": "4"}


@pytest.mark.parametrize("body", ["n + 1", "loud(n)"])
def test_check_comptime_pure_callback_shadowing_a_local_constant(tmp_path: Path, body: str) -> None:
    source = f"""fn loud(n: int64) -> int64:
    print(n)
    return n
fn ap(g: Callable[int64, int64] & {{}}, n: int64) -> int64:
    return g(n)
pure fn f() -> int64:
    const n: int64 = 3
    return comptime ap(lambda n: int64 => {body}, n)
"""
    found = errors(tmp_path, Runner(tmp_path, check=True), source + MAIN, check=True)
    if body == "loud(n)":
        assert [(error.code, error.line) for error in found] == [("E0405", 8)]
        assert "calls 'loud', which prints" in found[0].message
    else:
        assert found == []

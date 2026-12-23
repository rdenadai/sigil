"""Specializations that grow without end, for docs/examples/03-advanced/20-generics.sl."""

from pathlib import Path

import pytest

from src.analyzer.schema import TypeMismatchError
from src.lexer import Lexer
from src.module_compiler import analyze_module_graph
from src.module_graph import load_module_graph
from src.parser import Parser


def check(tmp_path: Path, files: dict[str, str]):
    for name, source in files.items():
        (tmp_path / name).write_text(source, encoding="utf-8")
    entry = tmp_path / "main.sl"
    source = files["main.sl"]
    ast = Parser(Lexer(filename=entry.name, lines=source.splitlines()).tokenize()).parse()
    return analyze_module_graph(load_module_graph(entry, ast, 10 * 1024 * 1024))


def growth_error(tmp_path: Path, files: dict[str, str]) -> TypeMismatchError:
    with pytest.raises((TypeMismatchError, ExceptionGroup)) as raised:
        check(tmp_path, files)
    [error] = getattr(raised.value, "exceptions", [raised.value])
    assert error.code == "E0379"
    assert "recursively expands type arguments" in error.message or "Recursive class field" in error.message
    return error


@pytest.mark.parametrize(
    ("files", "filename", "line"),
    [
        pytest.param(
            {
                "main.sl": """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn grow(self) -> Box[Box[T]]:
        return Box[Box[T]](self)
fn main() -> None:
    print(Box[int32](1).grow().v.v)
""",
            },
            "main.sl",
            6,
            id="direct",
        ),
        pytest.param(
            {
                "main.sl": """class A[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn b(self) -> int32:
        let b = B[T](self.v)
        return 1
class B[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn a(self) -> int32:
        let a = A[list[T]]([self.v])
        return 1
fn main() -> None:
    print(A[int32](1).b())
""",
            },
            "main.sl",
            6,
            id="via_class",
        ),
        pytest.param(
            {
                "main.sl": """class A[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn b(self) -> int32:
        return f(self.v)
fn f[T](v: T) -> int32:
    return g[T](v)
fn g[T](v: T) -> int32:
    let a = A[Option[T]](v)
    return 1
fn main() -> None:
    print(A[int32](1).b())
""",
            },
            "main.sl",
            6,
            id="via_fn",
        ),
        pytest.param(
            {
                "main.sl": """class Node[T]:
    pub next: Option[Node[list[T]]]
    fn new():
        self.next = None
fn main() -> None:
    let n = Node[int32]()
    print(1)
""",
            },
            "main.sl",
            2,
            id="field",
        ),
        pytest.param(
            {
                "main.sl": """fn outer[Q](q: Q) -> int32:
    fn f[T](v: T, n: int32) -> int32:
        if n == 0:
            return 0
        return f([v], n - 1)
    return f(q, 2)
fn main() -> None:
    print(outer(1))
""",
            },
            "main.sl",
            5,
            id="local_function",
        ),
        pytest.param(
            {
                "main.sl": """class Pair[A, B]:
    pub a: A
    pub b: B
    fn new(a: A, b: B):
        self.a = a
        self.b = b
    fn dup(self) -> int32:
        let p = Pair[Pair[A, B], Pair[A, B]](self, self)
        return 1
fn main() -> None:
    print(Pair[int32, string](1, 'a').dup())
""",
            },
            "main.sl",
            8,
            id="pairdouble",
        ),
        pytest.param(
            {
                "main.sl": """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn dup(self) -> int32:
        let a = Box[list[T]]([self.v])
        let b = Box[Option[T]](self.v)
        let c = Box[tuple[T, T]]((self.v, self.v))
        return 1
fn main() -> None:
    print(Box[int32](1).dup())
""",
            },
            "main.sl",
            6,
            id="twoway",
        ),
        pytest.param(
            {
                "one.sl": """import two
export class A[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    pub fn go(self) -> int32:
        return two.go[T](self.v)
""",
                "two.sl": """export class C[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    pub fn go(self) -> int32:
        let c = C[C[T]](self)
        return 1
export fn go[T](v: T) -> int32:
    return C[T](v).go()
""",
                "main.sl": """from one import A
fn main() -> None:
    print(A[int32](1).go())
""",
            },
            "two.sl",
            6,
            id="mods",
        ),
        pytest.param(
            {
                "main.sl": """class Base[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn sub(self) -> int32:
        let s = Sub[T](self.v)
        return 1
class Sub[T](Base[list[T]]):
    fn new(v: T):
        super([v])
fn main() -> None:
    print(Sub[int32](1).v)
""",
            },
            "main.sl",
            8,
            id="inherit",
        ),
        pytest.param(
            {
                "main.sl": """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn zip[U](self, u: U) -> Box[tuple[T, U]]:
        return Box[tuple[T, U]]((self.v, u))
fn main() -> None:
    print(Box[int32](1).zip('a').v)
""",
            },
            "main.sl",
            8,
            id="method_grow",
        ),
        pytest.param(
            {
                "main.sl": """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn go(self, n: int32) -> int32:
        return helper[T](self.v, n)

fn helper[T](value: T, n: int32) -> int32:
    if n == 0:
        return 0
    return Box[Box[T]](Box[T](value)).go(n - 1)

fn main() -> None:
    print(helper(1, 3))
""",
            },
            "main.sl",
            11,
            id="constructor_in_function",
        ),
        pytest.param(
            {
                "main.sl": """fn f[T](v: T, n: int32) -> int32:
    return f[Callable[T, T]](lambda x: T => x, n - 1)
fn main() -> None:
    print(f(1, 2))
""",
            },
            "main.sl",
            2,
            id="callable_in_function",
        ),
        pytest.param(
            {
                "main.sl": """class A[T]:
    pub n: int32 = 1
    fn go(self) -> int32:
        return A[Callable[T, T]]().go()
fn main() -> None:
    print(A[int32]().go())
""",
            },
            "main.sl",
            4,
            id="callable_in_class",
        ),
        pytest.param(
            {
                "main.sl": """class A:
    fn go[T](self, n: int32) -> int32:
        return self.go[Callable[Callable[T, T], T]](n)
fn main() -> None:
    print(A().go[int32](1))
""",
            },
            "main.sl",
            3,
            id="callable_in_method",
        ),
        pytest.param(
            {
                "main.sl": """class A[T]:
    pub n: int32 = 1
    fn go(self) -> int32:
        return A[tuple[T, T, T]]().go() + A[map[string, T]]().go()
fn main() -> None:
    print(A[int32]().go())
""",
            },
            "main.sl",
            4,
            id="wide_types",
        ),
        pytest.param(
            {
                "main.sl": """fn g[T](n: int32 = g[list[T]]()) -> int32:
    return n
fn main() -> None:
    print(g[int32]())
""",
            },
            "main.sl",
            1,
            id="default_argument",
        ),
        pytest.param(
            {
                "main.sl": """class Box[T]:
    pub v: list[T] = []
    fn n(self, k: int32 = h[Box[T]](1)) -> int32:
        return k
fn h[T](n: int32) -> int32:
    return Box[T]().n()
fn main() -> None:
    print(h[int32](1))
""",
            },
            "main.sl",
            3,
            id="default_argument_of_method",
        ),
        pytest.param(
            {
                "main.sl": """class Node[T]:
    pub n: list[Node[list[T]]] = []
fn main() -> None:
    let a: list[Node[int32]] = []
    print(1)
""",
            },
            "main.sl",
            4,
            id="nested_field",
        ),
    ],
)
def test_growing_class_types_end_with_a_position(tmp_path: Path, files, filename: str, line: int) -> None:
    error = growth_error(tmp_path, files)

    assert (error.filename or "main.sl", error.line) == (filename, line)


def cycle(kind: str, length: int) -> str:
    """Bodies that call the next one in a circle; the first of them wraps the type once more."""
    parts = []
    for index in range(length):
        following = (index + 1) % length
        if kind == "functions":
            call = "v" if index else "[v]"
            argument = "T" if index else "list[T]"
            parts.append(f"fn f{index}[T](v: T) -> int32:\n    return f{following}[{argument}]({call})\n")
        else:
            argument = "T" if index else "Option[T]"
            parts.append(
                f"class C{index}[T]:\n    fn go(self) -> int32:\n"
                f"        let c = C{following}[{argument}]()\n        return 1\n"
            )
    start = "f0(1)" if kind == "functions" else "C0[int32]().go()"
    return "".join(parts) + f"fn main() -> None:\n    print({start})\n"


@pytest.mark.parametrize("kind", ["functions", "classes"])
def test_a_long_circle_that_grows_does_not_overflow_the_stack(tmp_path: Path, kind: str) -> None:
    growth_error(tmp_path, {"main.sl": cycle(kind, 40)})


def test_a_long_chain_of_generic_calls_does_not_overflow_the_stack(tmp_path: Path) -> None:
    length = 1200
    calls = "".join(f"fn f{index}[T](v: T) -> int32:\n    return f{index + 1}[T](v)\n" for index in range(length))
    source = f"{calls}fn f{length}[T](v: T) -> int32:\n    return 5\nfn main() -> None:\n    print(f0(1))\n"

    [analysis] = check(tmp_path, {"main.sl": source}).values()

    assert len(analysis["module_generic_specializations"]) == length + 1


def test_nested_applications_of_one_class_are_not_growth(tmp_path: Path) -> None:
    # `Outt` holds a `Box[Inn]`, and `Inn` a `Box[list[int32]]`: a deeper type inside a field comes to an end.
    check(
        tmp_path,
        {
            "main.sl": """class Box[T]:
    pub v: list[T] = []
class Inn:
    pub b: Box[list[int32]] = Box[list[int32]]()
    pub m: list[Box[list[int32]]] = []
class Outt:
    pub b: list[Box[Inn]] = []
record R[T]:
    v: T
record R1:
    a: R[list[int32]]
record R2:
    b: R[R1]
fn main() -> None:
    let o = Outt()
    o.b.append(Box[Inn]())
    print(len(o.b))
    let r = R2 { b: R[R1] { v: R1 { a: R[list[int32]] { v: [1] } } } }
    print(r.b.v.a.v)
"""
        },
    )

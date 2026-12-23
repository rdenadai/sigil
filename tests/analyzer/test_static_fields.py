"""Static fields belong to the class, and instance members to an instance."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticExceptionGroup
from src.lexer import Lexer
from src.parser import Parser

CLASSES = """class Counter:
    pub static total: int32 = 0
    pub static const limit: int32 = 10
    pub static last: Option[string]
    pub n: int32 = 1

    fn read(self) -> int32:
        return self.n + Counter.total

class Child(Counter):
    pub m: int32 = 1

"""


def errors(source: str) -> list[tuple[str | None, str]]:
    ast = Parser(Lexer("static.sl", source.splitlines()).tokenize()).parse()
    try:
        SemanticAnalyzer(ast).analyze()
    except SemanticExceptionGroup as group:
        return [(error.code, error.message) for error in group.exceptions]
    return []


def in_main(statement: str) -> list[tuple[str | None, str]]:
    return errors(f"{CLASSES}fn main() -> None:\n    let counter = Counter()\n    {statement}\n")


@pytest.mark.parametrize(
    "statement",
    [
        "print(Counter.total)",
        "Counter.total := 2",
        "Counter.total += 2",
        "Child.total++",
        "print(Counter.limit)",
        "Counter.last := 'x'",
    ],
)
def test_a_static_field_is_used_on_its_class(statement: str) -> None:
    # docs/examples/02-intermediate/11-classes.sl
    assert in_main(statement) == []


@pytest.mark.parametrize(
    ("statement", "code", "message"),
    [
        ("print(Counter.n)", "E0368", "Field 'n' must be used on an instance of 'Counter'"),
        ("Counter.n := 2", "E0368", "Field 'n' must be used on an instance of 'Counter'"),
        ("print(Child.n)", "E0368", "Field 'n' must be used on an instance of 'Child'"),
        ("print(Counter.read())", "E0368", "Method 'read' must be called on an instance of 'Counter'"),
        ("print(counter.total)", "E0368", "Static field 'total' must be used on its class"),
        ("counter.total := 2", "E0368", "Static field 'total' must be used on its class"),
        ("print(Counter.other)", "E0362", "Unknown member 'other' on 'Counter'"),
        ("Counter.limit := 2", "E0366", "Cannot assign to constant member 'limit'"),
        ("Counter.limit++", "E0366", "Postfix increment requires mutable target"),
        ("Counter.total := 'x'", "E0300", "Cannot assign string to int32"),
        ("Counter.total = 1", "E0367", "Cannot initialize an initialized variable with '='"),
    ],
)
def test_an_invalid_use_of_a_member_through_its_class(statement: str, code: str, message: str) -> None:
    assert in_main(statement) == [(code, message)]


@pytest.mark.parametrize(
    ("declaration", "code"),
    [
        ("class A:\n    static x: int32\n", "E0367"),
        ("class A:\n    static x: int32 = 'x'\n", "E0300"),
        ("class A:\n    static x: int32 = 1\n    static x: int32 = 2\n", "E0360"),
        ("class A:\n    static x: int32 = 1\n    x: int32 = 2\n", "E0360"),
        ("class A:\n    static x: int32 = 1\n\n    fn x() -> int32:\n        return 1\n", "E0360"),
        (f"{CLASSES}class A(Counter):\n    static total: int32 = 1\n", "E0377"),
        (f"{CLASSES}class A(Counter):\n    static n: int32 = 1\n", "E0377"),
        (f"{CLASSES}class A(Counter):\n    total: int32 = 1\n", "E0377"),
        ("class A[T]:\n    static x: int32 = 1\n", "E0381"),
        ("class A:\n    y: int32 = 1\n    static x: int32 = self.y\n", "E0361"),
    ],
)
def test_an_invalid_static_field_declaration(declaration: str, code: str) -> None:
    assert [found for found, _ in errors(declaration)] == [code]


READER = "fn read() -> string:\n    return A.name\n\n"
MAKER = "fn make() -> string:\n    return `made {1}`\n\n"


@pytest.mark.parametrize(
    ("above", "initializer"),
    [
        ("let early = read()\n", "make()"),
        ("let early = A.name\n", "make()"),
        ("let early = B().go()\n", "make()"),
        ("print(read())\n", "make()"),
        ("", "A.name"),
        ("", "A.later"),
    ],
)
def test_a_statement_cannot_reach_a_static_field_before_its_initializer(above: str, initializer: str) -> None:
    source = f"""{READER}{MAKER}class B:
    fn go(self) -> string:
        return read()

{above}class A:
    static name: string = {initializer}
    static later: string = make()
"""
    assert [code for code, _ in errors(source)] == ["E0367"]


def test_a_statement_can_reach_a_static_field_that_is_ready() -> None:
    literal = "let early = read()\nclass A:\n    static name: string = 'a'\n"
    assert errors(READER + literal) == []
    below = "class A:\n    static name: string = make()\nlet late = read()\n"
    assert errors(READER + MAKER + below) == []
    decorated = f"fn same(f: Callable[string]) -> Callable[string]:\n    return f\n\n@same\n{READER}"
    assert errors(f"{decorated}{MAKER}class A:\n    static name: string = make()\n") == []
    tested = "test 'name':\n    assert A.name == 'x'\n\nclass A:\n    static name: string = make()\n"
    assert errors(MAKER + tested) == []


def test_only_code_that_runs_reaches_a_static_field() -> None:
    # A type names the class, and a field and a local have the name of a function that uses it.
    assert (
        errors(
            """fn g() -> string:
    return `{1}`
let a: Option[Shop] = None
class Bill:
    pub total: int32 = 4
let b = Bill()
let c = b.total
print(b.total)
fn total() -> string:
    return Shop.made
fn loc() -> int32:
    let total = 3
    return total
let d = loc()
fn typed(s: Option[Shop]) -> int32:
    return 1
let e = typed(None)
class Shop:
    pub static last: Option[Shop]
    pub static made: string = g()
    pub static many: list[Option[Shop]] = [a]
    fn new():
        Shop.last := self
"""
        )
        == []
    )


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            """fn g() -> string:
    return `{1}`
class Base:
    fn go(self) -> string:
        return Shop.made
class Kid(Base):
    pub k: int32 = 1
let kid = Kid()
let e = kid.go()
class Shop:
    pub static made: string = g()
""",
            id="inherited_method",
        ),
        pytest.param(
            """class L:
    pub n: int32 = 1
fn mk() -> L:
    return L()
fn deco(f: Callable[int32]) -> Callable[int32]:
    fn w() -> int32:
        return Shop.leaf.n
    return w
@deco
fn dd() -> int32:
    return 1
let e = dd()
class Shop:
    pub static leaf: L = mk()
""",
            id="decorator_wrapper",
        ),
    ],
)
def test_a_static_field_is_reached_through_other_declarations(source: str) -> None:
    assert [code for code, _ in errors(source)] == ["E0367"]

"""Type names that no declaration gives, wherever a type is written.

Coverage program: docs/examples/02-intermediate/08-collections.sl.
"""

from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    return SemanticAnalyzer(Parser(Lexer("types.sl", dedent(source).splitlines()).tokenize()).parse()).analyze()


def errors(source: str) -> set[tuple[str, int, int]]:
    with pytest.raises((ExceptionGroup, SemanticError)) as error:
        analyze(source)
    found = getattr(error.value, "exceptions", [error.value])
    assert {item.code for item in found} == {"E0361"}
    return {(item.message, item.line, item.column) for item in found}


@pytest.mark.parametrize(
    ("source", "column"),
    [
        ("fn f(x: list[Nope]) -> None:\n    print(1)", 14),
        ("fn f() -> list[Nope]:\n    return []", 16),
        ("fn f(x: Callable[Nope, int32]) -> None:\n    print(1)", 18),
        ("fn f(x: array[Nope, 3]) -> None:\n    print(1)", 15),
        ("fn f(x: list[Option[Nope]]) -> None:\n    print(1)", 21),
        ("let x: list[Nope] = []", 13),
    ],
    ids=["parameter", "result", "callable", "array", "nested", "variable"],
)
def test_an_unknown_name_inside_a_type(source: str, column: int) -> None:
    assert errors(source) == {("Unknown type 'Nope'", 1, column)}


@pytest.mark.parametrize(
    ("source", "column"),
    [
        ("record R:\n    x: list[Nope]", 13),
        ("class C:\n    x: list[Nope]", 13),
        ("enum E:\n    A { x: list[Nope] }\n    B", 17),
        ("protocol P:\n    x: list[Nope]", 13),
        ("protocol P:\n    x: Nope", 8),
        ("protocol P:\n    fn m(self, x: list[Nope]) -> None:\n        ...", 24),
        ("protocol P:\n    fn m(self) -> Nope:\n        ...", 19),
        ("class C:\n    fn m(self, x: list[Nope]) -> None:\n        print(1)", 24),
        ("class C:\n    fn m[T](self, x: T, y: list[Nope]) -> None:\n        print(1)", 33),
        ("class C:\n    fn new(x: list[Nope]):\n        print(1)", 20),
        ("fn f() -> None:\n    let x: list[Nope] = []\n    print(1)", 17),
        ("fn f() -> None:\n    let g = lambda x: list[Nope] -> int32 => 1\n    print(1)", 28),
        ("fn f() -> None:\n    fn g(x: list[Nope]) -> None:\n        print(1)\n    print(1)", 18),
    ],
    ids=[
        "record",
        "class",
        "enum",
        "protocol-field",
        "plain-protocol-field",
        "protocol-method",
        "plain-protocol-method",
        "method",
        "generic-method",
        "constructor",
        "local",
        "lambda",
        "local-function",
    ],
)
def test_an_unknown_name_inside_a_declaration(source: str, column: int) -> None:
    assert errors(source) == {("Unknown type 'Nope'", 2, column)}


def test_every_unknown_name_of_a_module_is_reported() -> None:
    source = """fn f(x: list[A], y: map[string, B]) -> Option[C]:
    return None
fn g(z: list[A]) -> None:
    print(1)
"""
    assert errors(source) == {
        ("Unknown type 'A'", 1, 14),
        ("Unknown type 'B'", 1, 33),
        ("Unknown type 'C'", 1, 47),
        ("Unknown type 'A'", 3, 14),
    }


@pytest.mark.parametrize(("name", "kind"), [("size", "a function"), ("count", "a variable"), ("Log", "an effect")])
@pytest.mark.parametrize("written", ["{}", "list[{}]"])
def test_the_name_of_another_thing_is_not_a_type(name: str, kind: str, written: str) -> None:
    source = f"""let count = 3
fn size() -> int32:
    return 1
effect Log:
    fn put(x: int32) -> None:
        ...
fn f(x: {written.format(name)}) -> None:
    print(1)
"""
    assert {message for message, _, _ in errors(source)} == {f"'{name}' is {kind}, not a type"}


@pytest.mark.parametrize("written", ["x: list[Nope]) -> None", "x: int32) -> list[Nope]"])
def test_an_operation_of_an_effect_names_the_type_it_does_not_know(written: str) -> None:
    source = f"effect E:\n    fn w({written}:\n        ..."
    assert errors(source) == {("Unknown type 'list[Nope]'", 2, 5)}


def test_a_declaration_can_come_after_the_types_that_name_it() -> None:
    analyze("""let count = 3
fn f(a: list[C], b: Option[R], c: tuple[P, int32], d: array[C, count]) -> map[string, E]:
    return {}
class C:
    x: list[D] = []
class D:
    y: Option[C] = None
record R:
    e: list[E]
enum E:
    A { x: list[R] }
    B
protocol P:
    fn m(self) -> list[C]:
        ...
""")


@pytest.mark.parametrize(
    ("written", "code", "message"),
    [
        ("Option", "E0372", "Type 'Option' needs type arguments, as in `Option[int32]`"),
        ("list[Option]", "E0372", "Type 'Option' needs type arguments, as in `Option[int32]`"),
        ("list[Union]", "E0372", "Type 'Union' needs type arguments, as in `Union[int32, string]`"),
        ("list[Callable]", "E0372", "Type 'Callable' needs type arguments, as in `Callable[int32, string]`"),
        ("list[Task]", "E0374", "Task requires a result type: Task[T]"),
        ("list[Option[int32, int32]]", "E0372", "Generic type 'Option' expects 1 argument(s), got 2"),
        ("map[string]", "E0372", "Generic type 'map' expects 2 argument(s), got 1"),
        ("list[Self]", "E0371", "'Self' is only valid inside a class"),
    ],
)
def test_a_built_in_type_that_is_not_complete(written: str, code: str, message: str) -> None:
    with pytest.raises((ExceptionGroup, SemanticError)) as error:
        analyze(f"fn f(x: {written}) -> None:\n    print(1)\n")
    [found] = getattr(error.value, "exceptions", [error.value])
    assert (found.code, found.message) == (code, message)

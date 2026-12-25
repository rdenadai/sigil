"""Generic declarations that take a record with bounded type parameters, for docs/examples/03-advanced/20-generics.sl."""

import pytest

from src.analyzer import SemanticAnalyzer, SemanticError
from src.lexer import Lexer
from src.parser import Parser

DECLARATIONS = """protocol Priced:
    cost: int32

protocol Tagged[T]:
    tag: T

protocol Source:
    type Item

    fn first(self) -> Item:
        ...

record Shown[T: Stringable]:
    value: T

record Both[T: Stringable & Priced]:
    value: T

record Tags[A, T: Tagged[A]]:
    value: T

record Feed[S: Source]:
    name: string

record Outer[T: Stringable]:
    inner: Shown[T]

"""


def analyze(source: str) -> None:
    SemanticAnalyzer(Parser(Lexer("bounds.sl", (DECLARATIONS + source).splitlines()).tokenize()).parse()).analyze()


@pytest.mark.parametrize(
    "source",
    [
        "fn f[T: Stringable](s: Shown[T]) -> string:\n    return s.value.to_string()\n",
        "fn f[T: Stringable](value: T) -> Shown[T]:\n    return Shown { value: value }\n",
        "fn f[T: Stringable](o: Outer[T]) -> Shown[T]:\n    return o.inner\n",
        "fn f[T: Priced & Stringable](b: Both[T]) -> int32:\n    return b.value.cost\n",
        "fn f[T: Stringable & Priced](s: Shown[T]) -> string:\n    return s.value.to_string()\n",
        "fn f[A, T: Tagged[A]](s: Tags[A, T]) -> A:\n    return s.value.tag\n",
        "fn f[S: Source](feed: Feed[S]) -> string:\n    return feed.name\n",
        "fn f[T, S: Source[Item=T]](feed: Feed[S]) -> string:\n    return feed.name\n",
        "fn f[T: Stringable](g: Callable[Shown[T], string], items: list[Shown[T]]) -> int64:\n    return len(items)\n",
        "class K:\n    fn f[T: Stringable](self, s: Shown[T]) -> Shown[T]:\n        return s\n",
        "class K[T: Stringable]:\n    pub shown: Shown[T]\n\n    fn new(shown: Shown[T]):\n        self.shown = shown\n",
        "protocol P[T: Stringable]:\n    fn f(self, s: Shown[T]) -> string:\n        ...\n",
        "fn main() -> None:\n    fn f[T: Stringable](s: Shown[T]) -> Shown[T]:\n        return s\n    print(f(Shown { value: 1 }))\n",
    ],
)
def test_a_bound_reaches_the_records_of_a_signature(source: str) -> None:
    analyze(source)


@pytest.mark.parametrize(
    ("source", "protocol"),
    [
        ("fn f[T](s: Shown[T]) -> int32:\n    return 1\n", "Stringable"),
        ("fn f[T: Priced](s: Shown[T]) -> int32:\n    return 1\n", "Stringable"),
        ("fn f[T: Stringable](b: Both[T]) -> int32:\n    return 1\n", "Priced"),
        (
            "fn f[S: Source](s: S) -> int32:\n    return 1\n\nfn g[S: Priced](s: S) -> int32:\n    return f(s)\n",
            "Source",
        ),
        ("fn f[A, T: Tagged[string]](s: Tags[A, T]) -> int32:\n    return 1\n", "Tagged"),
        ("record Plain[T]:\n    inner: Shown[T]\n", "Stringable"),
        ("class K[T: Stringable]:\n    fn f[U](self, s: Shown[U]) -> int32:\n        return 1\n", "Stringable"),
        (
            "fn outer[T: Stringable](t: T) -> None:\n    fn f[T](s: Shown[T]) -> int32:\n        return 1\n    print(t)\n",
            "Stringable",
        ),
    ],
)
def test_a_missing_bound_is_still_an_error(source: str, protocol: str) -> None:
    with pytest.raises((SemanticError, ExceptionGroup)) as raised:
        analyze(source)
    error = raised.value.exceptions[0] if isinstance(raised.value, ExceptionGroup) else raised.value
    assert error.code == "E0304"
    assert f"does not conform to protocol '{protocol}'" in str(error)


def test_a_bound_can_name_a_type_that_is_declared_later(parse) -> None:
    source = """
protocol Row[T: Show[Cell]]:
    fn put(self, item: T) -> None

record Kept[T: Show[Cell]]:
    items: list[T]

protocol Show[T]:
    fn show(self) -> T

class Cell:
    pub n: int32 = 1

fn main() -> None:
    print(1)
"""
    SemanticAnalyzer(parse(source)).analyze()
    with pytest.raises(SemanticError, match="Unknown type 'Cell'"):
        SemanticAnalyzer(parse(source.replace("class Cell", "class Other"))).analyze()

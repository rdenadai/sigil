"""A class without `new` runs the constructors of its bases and takes the values that they require."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError, SemanticExceptionGroup
from src.lexer import Lexer
from src.parser import Parser

BASES = """effect Ask:
    fn ask() -> int32:
        ...

class Plain:
    pub plain: int32 = 1

    fn new():
        self.plain := 2

class Named:
    pub name: string

    fn new(name: string, times: int32 = 2):
        self.name = name

class Sized:
    pub size: int32

    fn new(size: int32, scale: int32 = 1):
        self.size = size

class Renamed:
    pub other: int32 = 0

    fn new(name: int32):
        self.other := name

class Reads:
    pub line: string = ''

    fn new():
        self.line := input()

class Asks:
    pub answer: int32 = 0

    fn new() & {Ask}:
        self.answer := perform Ask.ask()

class AsksByDefault:
    pub answer: int32 = 0

    fn new(answer: int32 = perform Ask.ask()):
        self.answer := answer

class Unset:
    pub unset: int32

class Box[T]:
    pub item: T

    fn new(item: T):
        self.item = item

"""


def errors(source: str) -> list[tuple[str | None, str]]:
    ast = Parser(Lexer("bases.sl", (BASES + source).splitlines()).tokenize()).parse()
    try:
        SemanticAnalyzer(ast).analyze()
    except SemanticExceptionGroup as group:
        return [(error.code, error.message) for error in group.exceptions]
    except SemanticError as error:
        return [(error.code, error.message)]
    return []


def built(bases: str, call: str, signature: str = "fn main() -> None") -> list[tuple[str | None, str]]:
    return errors(f"class Child({bases}):\n    pub own: int32 = 1\n\n{signature}:\n    let child = {call}\n")


@pytest.mark.parametrize(
    ("bases", "call"),
    [
        ("Plain", "Child()"),
        ("Named", "Child('a')"),
        ("Named", "Child(name='a')"),
        ("Plain, Named", "Child('a')"),
        ("Named, Sized", "Child(size=1, name='a')"),
        ("Box[int32]", "Child(1)"),
        ("AsksByDefault, Named", "Child('a')"),
    ],
)
def test_a_class_takes_the_required_values_of_its_bases(bases: str, call: str) -> None:
    # docs/examples/02-intermediate/15-constructors-and-c3.sl
    signature = "fn main() -> None" if "Asks" not in bases else "fn ask() -> None & {Ask}"
    assert built(bases, call, signature) == []


@pytest.mark.parametrize(
    ("bases", "call", "code", "message"),
    [
        ("Named", "Child()", "E0306", "'Child' expects 1 arguments, got 0: missing 'name'"),
        ("Named", "Child(1)", "E0307", "Argument 1 expects string, got int32"),
        ("Named", "Child('a', 3)", "E0306", "'Child' expects 1 arguments, got 2"),
        ("Named", "Child('a', times=3)", "E0363", "Unknown argument 'times'"),
        ("Box[int32]", "Child('a')", "E0307", "Argument 1 expects int32, got string"),
        ("Unset", "Child()", "E0378", "Class 'Child' has required fields but no constructor"),
        ("Plain, Unset", "Child()", "E0378", "Class 'Child' has required fields but no constructor"),
        ("Asks", "Child()", "E0375", "Unhandled effect 'Ask'"),
        ("AsksByDefault", "Child()", "E0375", "Unhandled effect 'Ask'"),
    ],
)
def test_a_call_that_does_not_fit_the_bases(bases: str, call: str, code: str, message: str) -> None:
    [(found, text)] = built(bases, call)
    assert (found, text) == (code, message)


def test_a_class_cannot_combine_constructors_that_share_a_required_name() -> None:
    assert built("Named, Renamed", "Child('a')") == [
        ("E0378", "Class 'Child' cannot combine the constructors of 'Named' and 'Renamed': both take 'name'")
    ]


@pytest.mark.parametrize("above", [True, False])
def test_the_blocking_constructor_of_a_base_is_seen_at_the_call(above: bool) -> None:
    classes = "class Child(Reads):\n    pub own: int32 = 1\n\nclass Grand(Child):\n    pub more: int32 = 1\n\n"
    use = "async fn build() -> None:\n    let grand = Grand()\n\n"
    source = use + classes if above else classes + use
    assert [code for code, _ in errors(source)] == ["E0374"]


def test_every_level_passes_the_values_on() -> None:
    source = """class Middle(Named):
    pub middle: int32 = 1

class Other(Named):
    pub other: int32 = 1

class Diamond(Middle, Other):
    pub diamond: int32 = 1

class Generic[T](Box[list[T]]):
    pub generic: int32 = 1

class Last(Generic[string]):
    pub last: int32 = 1

fn main() -> None:
    let diamond = Diamond('a')
    let last = Last(['a'])
"""
    assert errors(source) == []


def test_an_abstract_class_passes_the_values_on() -> None:
    source = """abstract class Shape(Named):
    fn area(self) -> int32:
        ...

class Square(Shape):
    override fn area(self) -> int32:
        return 1

fn main() -> None:
    let square = Square('a')
"""
    assert errors(source) == []

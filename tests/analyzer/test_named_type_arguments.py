"""A name in type arguments binds an associated type of a protocol; type parameters are given by position.

docs/examples/03-advanced/16b-generic-protocol-specializations.sl
"""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError, SemanticExceptionGroup

DECLARATIONS = """class Box[T]:
    pub v: T

    pub fn new(self, v: T) -> None:
        self.v = v

    pub static fn make(v: T) -> Self:
        return Box(v)

    pub fn first[U](self, u: U) -> U:
        return u

record Pair[A, B]:
    a: A
    b: B

enum Tree[T]:
    Leaf { value: T }
    Empty

fn two[A, B](a: A, b: B) -> A:
    return a

fn main() -> None:
    let r = """


@pytest.mark.parametrize(
    ("value", "argument"),
    [
        ("Box[T=int32](1)", "T=int32"),
        ("Box[T=int32].make(1)", "T=int32"),
        ("Box(1).first[U=string]('a')", "U=string"),
        ("two[int32, B=string](1, 'a')", "B=string"),
        ("two[B=string, A=list[int32]](1, 'a')", "B=string"),
        ("two[int32, B=string]", "B=string"),
        ("Pair[A=int32, B=string]{a: 1, b: 'x'}", "A=int32"),
        ("Tree[T=int32].Leaf { value: 1 }", "T=int32"),
        ("Tree[T=int32].Empty", "T=int32"),
    ],
)
def test_a_type_parameter_is_not_given_by_name(parse, value: str, argument: str) -> None:
    with pytest.raises(SemanticExceptionGroup) as caught:
        SemanticAnalyzer(parse(DECLARATIONS + value + "\n")).analyze()

    (error,) = caught.value.exceptions
    assert error.code == "E0372"
    assert error.message.startswith(f"Type argument '{argument}' has a name, but only the associated types")


@pytest.mark.parametrize("annotation", ["Pair[int32, string, C=bool]", "list[int32, T=string]", "Tree[T=int32]"])
def test_a_name_in_an_annotation_is_not_dropped(parse, annotation: str) -> None:
    source = DECLARATIONS.replace("    let r = ", f"    return\n\nfn use(value: {annotation}) -> None:\n    return\n")
    with pytest.raises(SemanticError, match="has a name, but only the associated types"):
        SemanticAnalyzer(parse(source)).analyze()


def test_a_type_argument_still_binds_an_associated_type(parse) -> None:
    source = """protocol Producer:
    type Item
    fn get(self) -> Item:
        ...

class One:
    pub fn get(self) -> int32:
        return 1

fn same[T](value: T) -> T:
    return value

fn main() -> None:
    print(same[Producer[Item=int32]](One()).get())
"""
    SemanticAnalyzer(parse(source)).analyze()


@pytest.mark.parametrize("name", ["Pair", "Tree"])
@pytest.mark.parametrize(
    "use",
    [
        "record Holder:\n    part: {}",
        "enum Holder:\n    One {{ part: {} }}",
        "enum Holder[T]:\n    One {{ part: {} }} -> Holder[int64]",
        "class Holder:\n    pub part: {}",
        "let make = lambda part: {} => 1",
    ],
)
def test_a_generic_type_needs_its_arguments_everywhere(parse, name: str, use: str) -> None:
    declarations = DECLARATIONS.partition("fn main")[0]
    with pytest.raises(SemanticExceptionGroup) as caught:
        SemanticAnalyzer(parse(f"{declarations}{use.format(name)}\n")).analyze()

    count = 2 if name == "Pair" else 1
    found = [(error.code, error.message) for error in caught.value.exceptions]
    assert found == [("E0372", f"Generic type '{name}' expects {count} argument(s), got 0")]


def test_a_generic_enum_cannot_contain_itself_without_arguments(parse) -> None:
    source = "enum Chain[T]:\n    Link { value: T, next: Chain }\n    End\n"
    with pytest.raises(SemanticExceptionGroup) as caught:
        SemanticAnalyzer(parse(source)).analyze()
    assert [error.code for error in caught.value.exceptions] == ["E0372"]


@pytest.mark.parametrize("name", ["list", "set", "map", "tuple", "array"])
@pytest.mark.parametrize(
    "use",
    [
        "fn take(part: {}) -> None:\n    print(1)",
        "fn make(part: int32) -> {}:\n    return part",
        "let make = lambda part: {} => 1",
        "let part: list[{}] = 1",
        "record Holder:\n    part: {}",
        "enum Holder:\n    One {{ part: {} }}",
        "class Holder:\n    pub part: {}",
        "class Holder:\n    pub fn take(self, part: {}) -> None:\n        print(1)",
        "protocol Holder:\n    part: {}",
        "protocol Holder:\n    fn take(self, part: {}) -> None:\n        ...",
        "effect Log:\n    fn take(part: {}) -> None:\n        ...",
    ],
)
def test_a_collection_type_needs_its_arguments(parse, name: str, use: str) -> None:
    with pytest.raises((SemanticError, SemanticExceptionGroup)) as caught:
        SemanticAnalyzer(parse(use.format(name) + "\n")).analyze()

    (error,) = getattr(caught.value, "exceptions", [caught.value])
    assert (error.code, error.line is not None) == ("E0372", True)
    assert error.message.startswith(f"Type '{name}' needs type arguments, as in `{name}[")


@pytest.mark.parametrize(("name", "kind"), [("print", "function"), ("string_of", "function"), ("limit", "variable")])
@pytest.mark.parametrize(
    "use",
    [
        "fn take(part: {}) -> None:\n    print(1)",
        "fn give() -> {}:\n    return 1",
        "class Holder:\n    pub fn take(self, part: {}) -> None:\n        print(1)",
        "record Holder:\n    part: {}",
        "let make = lambda part: {} => 1",
        "let part: {} = 1",
    ],
)
def test_the_name_of_a_value_is_not_a_type(parse, name: str, kind: str, use: str) -> None:
    values = "let limit = 3\nfn string_of(value: int32) -> string:\n    return 'a'\n"
    with pytest.raises((SemanticError, SemanticExceptionGroup)) as caught:
        SemanticAnalyzer(parse(f"{values}{use.format(name)}\n")).analyze()

    found = getattr(caught.value, "exceptions", [caught.value])
    assert [(error.code, error.message) for error in found] == [("E0361", f"'{name}' is a {kind}, not a type")]
    assert found[0].line >= 4

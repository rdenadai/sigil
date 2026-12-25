"""Which types have `default`, `parse`, `lowest` and `highest`, and the errors of the rest."""

from pathlib import Path

import pytest

from src.analyzer.schema import SemanticError
from tests.analyzer.purity.programs import analyze, errors
from tests.analyzer.test_clone_and_derive import MAIN, in_main

# Coverage: docs/examples/03-advanced/16k-default-parse-bounds.sl

TYPES = """type Port = int32 where value > 0
type Even = int32 where value % 2 == 0 and value < 9
type Count = int32 where value >= 0
type Few = Count where value < 10
type Name = string where len(value) > 1
class Plain:
    pub x: int32 = 1
class Zero:
    pub x: int32 = 1
    pub static fn default() -> Self:
        return Zero()
class Later(Zero):
    pub y: int32 = 1
record Bare:
    x: int32
@derive(Default)
record Point:
    x: int32
    port: Port = 80
@derive(Default)
record Pair[A, B]:
    a: A
    b: B
@derive(Default)
class Box[T]:
    pub value: T
enum Color:
    Red
"""
MAKE = "fn make[T: Default]() -> T:\n    return T.default()\n\n"
READ = "fn read[T: Parsable](text: string) -> Result[T, string]:\n    return T.parse(text)\n\n"
ENDS = "fn ends[T: Bounded]() -> tuple[T, T]:\n    return (T.lowest(), T.highest())\n\n"
ALL = TYPES + MAKE + READ + ENDS


def failure(folder: Path, source: str) -> SemanticError:
    with pytest.raises(ExceptionGroup) as caught:
        analyze(folder, source)
    [error] = caught.value.exceptions
    assert isinstance(error, SemanticError)
    return error


@pytest.mark.parametrize(
    "statement",
    [
        *(f"let a: {kind} = {kind}.default()" for kind in ("int8", "byte", "float32", "complex", "bool", "char")),
        *(
            f"let a: {kind} = {kind}.default()\n    let b: {kind} = make[{kind}]()"
            for kind in (
                "string",
                "list[Plain]",
                "set[int32]",
                "map[string, Plain]",
                "Option[Plain]",
                "tuple[int32, Zero]",
                "array[string, 3]",
                "array[Plain, 0]",
                "Count",
                "Few",
                "Even",
                "Zero",
                "Point",
                "Pair[int32, Point]",
                "Box[string]",
            )
        ),
        "let a: Result[int32, string] = int32.parse('1')",
        "let a: Result[Port, string] = Port.parse('1')",
        "let a: Result[Name, string] = Name.parse('1')",
        "let a: Result[bool, string] = read[bool]('true')",
        "let a: Result[string, string] = string.parse('')",
        "let a: byte = byte.lowest()",
        "let a: char = char.highest()",
        "let a: tuple[float32, float32] = ends[float32]()",
        "let a = lambda => int32.default()",
    ],
)
def test_types_that_have_the_method(tmp_path: Path, statement: str) -> None:
    analyze(tmp_path, in_main(ALL, statement))


@pytest.mark.parametrize(
    ("expression", "message", "note"),
    [
        ("Port.default()", "The type 'Port' has no 'default'", "The default of int32 breaks its condition: Port"),
        ("Name.default()", "The type 'Name' has no 'default'", "The default of string breaks its condition: Name"),
        ("Bare.default()", "The type 'Bare' has no 'default'", "The record 'Bare' does not derive it"),
        ("tuple[int32, Port].default()", "The type 'tuple[int32, Port]' has no 'default'", "The default of int32"),
        ("array[Plain, 2].default()", "The type 'array[Plain, 2]' has no 'default'", "The class 'Plain' has no static"),
        ("tuple[int32, Later].default()", "The type 'tuple[int32, Later]'", "'Zero.default' is"),
        ("tuple[int32, ...].default()", "The type 'tuple[int32, ...]' has no 'default'", "one element or more"),
        ("Result[int32, string].default()", "The type 'Result[int32, string]'", "no value that is a natural default"),
        ("Matrix[float64].default()", "The type 'Matrix[float64]' has no", "A matrix needs its number of rows"),
        ("Pair[int32, Port].default()", "The type 'Pair[int32, Port]' has no", "Field 'Pair.b': The default of int32"),
        ("Box[Port].default()", "'Box[Port]' has no 'default'", "Field 'Box.value': The default of int32"),
        ("Port.lowest()", "The type 'Port' has no 'lowest'", "The ends of int32 can break the condition"),
        ("string.highest()", "The type 'string' has no 'highest'", None),
        ("complex.parse('1')", "The type 'complex' has no 'parse'", None),
        ("int32.max()", "The type 'int32' has no static method 'max'", None),
        ("int32.parse", "The method 'parse' of a type has to be called", None),
        ("list[Missing].default()", "Unknown type 'Missing'", None),
    ],
)
def test_types_without_the_method(tmp_path: Path, expression: str, message: str, note: str | None) -> None:
    error = failure(tmp_path, in_main(ALL, f"let a = {expression}"))
    assert message in str(error)
    assert note is None and error.note is None or note in str(error.note)


@pytest.mark.parametrize(
    ("expression", "note"),
    [
        ("make[Port]()", "The default of int32 breaks its condition"),
        ("make[Bare]()", "The record 'Bare' does not derive it"),
        ("make[Later]()", None),
        ("make[Plain]()", None),
        ("make[Box[Plain]]()", "Field 'Box.value'"),
        ("make[Color]()", None),
        ("read[Count]('1')", "Generic code for 'Count' is that of int32"),
        ("ends[Count]()", "Generic code for 'Count' is that of int32"),
        ("read[complex]('1')", None),
        ("ends[string]()", None),
    ],
)
def test_type_arguments_without_the_protocol(tmp_path: Path, expression: str, note: str | None) -> None:
    error = failure(tmp_path, in_main(ALL, f"let a = {expression}"))
    assert error.code == "E0304"
    assert note is None or note in str(error.note)


def test_a_condition_that_only_a_run_decides_gives_no_default(tmp_path: Path) -> None:
    source = "fn small(x: int32) -> bool:\n    return x < 5\n\ntype Small = int32 where small(value)\n\n"
    assert "is not known to meet its condition" in str(
        failure(tmp_path, in_main(source, "let a = Small.default()")).note
    )


@pytest.mark.parametrize(
    ("declaration", "message"),
    [
        ("@derive(Default)\nenum E:\n    A\n", "An enum cannot derive Default"),
        ("@derive(Default)\nabstract class A:\n    pub x: int32\n", "'A' is abstract"),
        ("@derive(Default)\nclass A:\n    pub p: Port\n", "the field 'p' does not have it"),
        ("@derive(Default)\nrecord A:\n    r: Result[int32, string]\n", "the field 'r' does not have it"),
        (
            "@derive(Default)\nclass A(Box[int32]):\n    pub x: int32\n",
            "'A' cannot derive 'default', which it inherits",
        ),
        ("@derive(Default)\nclass A:\n    pub next: A\n", "the field 'next' does not have it"),
    ],
)
def test_what_cannot_derive_a_default(tmp_path: Path, declaration: str, message: str) -> None:
    error = failure(tmp_path, TYPES + declaration + "\n" + MAIN)
    assert (error.code, message in str(error)) == ("E0410", True)


def test_a_field_with_a_default_of_its_own_needs_none_from_its_type(tmp_path: Path) -> None:
    analyze(tmp_path, TYPES + "@derive(Default)\nclass A:\n    pub port: Port = 80\n    pub next: Option[A]\n\n" + MAIN)


def test_defaults_that_need_each_other_have_no_end(tmp_path: Path) -> None:
    source = "@derive(Default)\nclass A:\n    pub b: B\n@derive(Default)\nclass B:\n    pub a: A\n\n" + MAIN
    assert [error[0] for error in errors(tmp_path, source)] == ["E0410", "E0410"]
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, source)
    assert "needs another 'B', without an end" in str(caught.value.exceptions[0].note)  # type: ignore[attr-defined]


NOISY = """fn noisy() -> int32:
    print('x')
    return 1
class Loud:
    pub static fn default() -> Self:
        print('x')
        return Loud()
@derive(Default)
class Held:
    pub loud: Loud
@derive(Default)
class Filled:
    pub x: int32 = noisy()
@derive(Default)
record Kept:
    x: int32 = noisy()
pure fn make[T: Default]() -> T:
    return T.default()
"""


@pytest.mark.parametrize(
    "kind", ["Loud", "Held", "Filled", "Kept", "tuple[int32, Loud]", "array[Loud, 2]", "tuple[Kept, int32]"]
)
@pytest.mark.parametrize("call", ["{0}.default()", "make[{0}]()"])
def test_purity_follows_the_defaults_of_the_parts(tmp_path: Path, kind: str, call: str) -> None:
    source = NOISY + f"pure fn f() -> int32:\n    let a = {call.format(kind)}\n    return 1\n" + MAIN
    assert "E0390" in {code for code, _, _ in errors(tmp_path, source)}


@pytest.mark.parametrize("kind", ["int32", "list[Loud]", "Option[Loud]", "map[int32, Loud]"])
def test_a_default_that_makes_no_object_is_pure(tmp_path: Path, kind: str) -> None:
    source = f"pure fn f() -> int32:\n    let a = make[{kind}]()\n    let b = {kind}.default()\n    return 1\n"
    assert errors(tmp_path, NOISY + source + MAIN) == []


@pytest.mark.parametrize("kind", ["Loud", "Kept", "tuple[Kept, int32]"])
def test_a_type_argument_can_break_a_pure_requirement(tmp_path: Path, kind: str) -> None:
    source = f"""{NOISY}protocol Maker:
    pure fn run(self) -> int32
class Box[T: Default]:
    pub pure fn run(self) -> int32:
        let a = T.default()
        return 1
pure fn go(maker: Maker) -> int32:
    return maker.run()
fn main() -> None:
    print(go(Box[int32]()))
    print(go(Box[{kind}]()))
"""
    [found] = errors(tmp_path, source)
    assert (found[0], found[1]) == ("E0393", source.count(chr(10)))


@pytest.mark.parametrize(
    ("fields", "code"),
    [("    a: bool = 'x'\n    b: int32\n", "E0303"), ("    a: int32\n    a: int32\n    b: int32\n", "E0360")],
)
def test_a_wrong_field_is_the_only_error_of_a_derived_default(tmp_path: Path, fields: str, code: str) -> None:
    source = f"@derive(Default)\nrecord Wrong:\n{fields}fn main() -> None:\n    print(Wrong.default())\n"
    assert [found[0] for found in errors(tmp_path, source)] == [code]


@pytest.mark.parametrize("part", ["Endless", "tuple[Endless, int32]"])
def test_an_endless_record_has_no_default(tmp_path: Path, part: str) -> None:
    source = f"@derive(Default)\nrecord Endless:\n    part: {part}\nfn main() -> None:\n    print(Endless.default())\n"
    assert [(found[0], found[1]) for found in errors(tmp_path, source)] == [("E0410", 3), ("E0362", 5)]

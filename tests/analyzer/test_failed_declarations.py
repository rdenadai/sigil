"""Analyzer coverage for docs/examples/01-basics/02-variables.sl: a declaration that fails still declares its name."""

import pytest

from src.analyzer import SemanticAnalyzer

UNDEFINED = "Undefined variable 'missing'"
GENERICS = """fn same[T](value: T) -> T:
    return value

fn first[T](values: list[T]) -> T:
    return values.get(0)

record Box[T]:
    value: T

class Cell[T]:
    pub value: T

    fn new(value: T) -> Cell[T]:
        self.value = value
        return self

"""


def _errors(parse, body: str, declarations: str = "") -> list[str]:
    lines = "\n".join(f"    {line}" for line in body.split("\n"))
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(parse(f"{declarations}fn main() -> None:\n{lines}\n")).analyze()
    return [item.message for item in error.value.exceptions]


@pytest.mark.parametrize(
    ("declaration", "message"),
    [
        ("let x: int32 = 'a'", "Cannot assign string to int32"),
        ("const x: int32 = 'a'", "Cannot assign string to int32"),
        ("let x: int8 = 300", "Value 300 out of range for int8"),
        ("let x: Nope = 1", "Unknown type 'Nope'"),
        ("let x: Nope[int32] = 1", "Unknown generic type 'Nope'"),
        ("let x: list[Nope] = [1]", "Unknown type in declaration 'x'"),
        ("let x: array[int32, 2] = ![1]", "Array literal has length 1, expected 2"),
        ("let x: Callable = 1", "Bare Callable is not supported for variable declarations; use Callable[...]"),
        ("let x = []", "Cannot infer the type of 'x' from an empty literal"),
        ("let x = missing", UNDEFINED),
        ("let (x, y) = (1, missing)", UNDEFINED),
        ("let (x, y) = (1, 2, 3)", "Tuple pattern does not match subject tuple"),
        ("let (x, ...rest) = 5", "Tuple pattern does not match subject tuple"),
    ],
)
def test_failed_declaration_is_the_only_error(parse, declaration, message):
    assert _errors(parse, f"{declaration}\nprint(x)\nlet z = x") == [message]


def test_failed_module_declaration_is_the_only_error(parse):
    assert _errors(parse, "print(x + 1)", "let x: int32 = 'a'\n") == ["Cannot assign string to int32"]


def test_failed_declaration_keeps_its_annotated_type(parse):
    assert _errors(parse, "let x: int32 = 'a'\nprint(x + 1)\nprint(x + 'b')") == [
        "Cannot assign string to int32",
        "Cannot perform operation '+' between int32 and string",
    ]


def test_array_length_from_a_failed_constant_is_not_another_error(parse):
    body = "const size: int32 = 'a'\nlet x: array[int32, size] = ![1]\nprint(x)"
    assert _errors(parse, body) == ["Cannot assign string to int32"]


def test_failed_constant_stays_constant(parse):
    assert _errors(parse, "const x: int32 = 'a'\nx := 3") == [
        "Cannot assign string to int32",
        "Cannot assign to constant variable 'x'",
    ]


@pytest.mark.parametrize(
    "use",
    [
        "x.size",
        "x.push(1)",
        "x(1)",
        "x += 1",
        "x.size := 1",
        "x[0]",
        "print(float64(x))",
        "print(`{x}`)",
        "print(len(x))",
        "print(abs(x))",
        "print(max(x, 1))",
        "print(x ?? 1)",
        "print(same(x))",
        "print(first(x))",
        "let y = Box { value: x }",
        "let y = Cell(x)",
        "let y = [...x, 1]",
        "print(any(x, 1))",
        "let y: array[int32, x] = ![1]",
        "print(x?.size)",
        "print(1 in [x])",
        "assert(x)",
        "let y = x + 1\nlet z: int32 = y",
        "let y = [x, 1]\ny.append(2)",
        "let (y, z) = x\nprint(y)",
        "let y = 1\nlet z = 2\n(y, z) := x",
        "for item in x:\n    print(item)",
        "for item in 0..x:\n    print(item)",
        "for item in range(x):\n    print(item)",
        "x |> transform(lambda v: int32 -> int32 => v)",
    ],
)
def test_value_without_a_type_reports_no_other_error(parse, use):
    assert _errors(parse, f"let x = missing\n{use}", GENERICS) == [UNDEFINED]


@pytest.mark.parametrize(
    ("use", "message"),
    [
        ("for item in x:\n    print(1 + 'a')", "Cannot perform operation '+' between int32 and string"),
        ("print(x + other)", "Undefined variable 'other'"),
        ("let y = []", "Cannot infer the type of 'y' from an empty literal"),
        ("let y: array[int32, other] = ![1]", "Array length must be a non-negative compile-time integer"),
        ("print(same())", "Could not infer type parameter 'T'"),
        ("let y = Ok(1)", "Inferred value has no concrete type (Unknown)"),
        ("print(two(x, 'a'))", "Argument 2 expects int32, got string"),
        ("print(two(x, 1, 2))", "'two' expects 2 arguments, got 3"),
        ("let x = 1", "Variable 'x' already declared in this scope"),
    ],
)
def test_other_errors_are_still_reported(parse, use, message):
    two = GENERICS + "fn two(a: int32, b: int32) -> int32:\n    return a\n\n"
    assert _errors(parse, f"let x = missing\n{use}", two) == [UNDEFINED, message]

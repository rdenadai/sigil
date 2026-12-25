"""A number literal takes the type that the values beside it decide (docs/examples/03-advanced/20-generics.sl)."""

import pytest

from src.analyzer import SemanticAnalyzer


PROGRAM = """record P[T]:
    a: T
    b: T

class C[T]:
    pub a: T
    pub b: T
    fn new(a: T, b: T) -> None:
        self.a = a
        self.b = b
    fn pick[U](self, a: U, b: U) -> U:
        return a

fn first[T](a: T, b: T) -> T:
    return a

fn held[T](a: list[T], b: T) -> T:
    return b

fn apply[T](a: T, b: T, f: Callable[T, T]) -> T:
    return f(a)

fn show(x: float64, l: int64, s: int8, c: C[float64]) -> None:
    let found: %s = %s
"""

CHOICE = """match l:
        1 => %s
        _ => %s
    """


def errors(parse, source: str) -> list[str]:
    try:
        SemanticAnalyzer(parse(source)).analyze()
    except ExceptionGroup as group:
        # `TypeMismatchError: text at line 1, column 2` becomes the code and the text.
        return [f"{error.code} {str(error).split(': ', 1)[1].split(' at line')[0]}" for error in group.exceptions]
    return []


@pytest.mark.parametrize(
    ("kind", "left", "right"),
    [
        ("float64", "x", "3.0"),
        ("float64", "x", "-3.0"),
        ("float64", "x", "3"),
        ("float64", "x", "1.0 + 2.0"),
        ("float64", "x", "1 + 2"),
        ("float64", "x", "1e300"),
        ("int64", "l", "3"),
        ("int64", "l", "1 + 2"),
        ("int8", "s", "-128"),
        ("int8", "s", "1 + 2"),
        ("float32", "2.5", "3"),
        ("int64", "5000000000", "3"),
    ],
)
@pytest.mark.parametrize("call", ["first({}, {})", "min({}, {})", "c.pick({}, {})", "{} |> first({})"])
def test_the_order_of_the_arguments_does_not_matter(parse, kind: str, left: str, right: str, call: str) -> None:
    wanted = f"list[{kind}]"  # A list does not widen, so its element is the exact type.
    for values in ((left, right), (right, left)):
        assert errors(parse, PROGRAM % (wanted, f"[{call.format(*values)}]")) == []
        assert errors(parse, PROGRAM % ("string", call.format(*values))) == [f"E0300 Cannot assign {kind} to string"]


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        ("int64", "first(true ? 3 : 4, l)"),
        ("list[float64]", "first([1, 2.5], [x])"),
        ("list[int8]", "first([1, 2], [s])"),
        ("list[list[float64]]", "first([[1]], [[x]])"),
        ("tuple[string, float64]", "first(('a', 3), ('b', x))"),
        ("map[string, float64]", "first({'a': 1.0}, {'a': x})"),
        ("float64", "held([3.0], x)"),
        ("list[float64]", "[held([x], 3)]"),
        ("float64", "first(b=x, a=3.0)"),
        ("P[float64]", "P { a: 3, b: x }"),
        ("P[int8]", "P { a: s, b: 3 }"),
        ("P[list[float64]]", "P { a: [3.0], b: [x] }"),
        ("P[list[float64]]", "P { a: [2], b: [x, 3.0] }"),
        ("P[map[string, float64]]", "P { a: {'a': 3.0}, b: {'b': x} }"),
        ("P[int64]", "P { a: 3, b: 5000000000 }"),
        ("C[float64]", "C(3.0, x)"),
        ("C[int8]", "C(3, s)"),
        ("list[float64]", "[apply(3, x, lambda v => v * 2)]"),
        ("list[int64]", f"[first({CHOICE % (3, 4)}, l)]"),
        ("list[int8]", f"[first(s, {CHOICE % (3, -4)})]"),
        ("list[int8]", f"[first(s, -({CHOICE % (128, 4)}))]"),
        ("list[int8]", "[first(-(l > 1 ? 128 : l > 0 ? 3 : 4), s)]"),
        ("list[int8]", "[first(- -(l > 1 ? 127 : -128), s)]"),
        ("list[float64]", f"[first({CHOICE % (0.5, 4)}, x)]"),
        ("list[int64]", f"[first({CHOICE % (3, 5000000000)}, 4)]"),
        ("list[float64]", f"[min({CHOICE % (3, 'true ? 4 : 5')}, x)]"),
        ("list[list[float64]]", f"[first([{CHOICE % (3, 4)}], [x])]"),
        ("P[int64]", f"P {{ a: {CHOICE % (3, 4)}, b: l }}"),
        ("C[float64]", f"C({CHOICE % (0.5, 1.5)}, x)"),
    ],
)
def test_other_places(parse, kind: str, value: str) -> None:
    # No declared type may help: the annotation of a second variable has it.
    source = PROGRAM % (kind, "value")
    source = source.replace("    let found", f"    let value = {value}\n    let found")
    assert errors(parse, source) == []


@pytest.mark.parametrize(
    ("value", "error"),
    [
        ("first(s, 300)", "E0380 Value 300 out of range for int8"),
        ("first(300, s)", "E0380 Value 300 out of range for int8"),
        ("min(300, s)", "E0380 Value 300 out of range for int8"),
        ("first(s, 100 + 100)", "E0380 Value 200 out of range for int8"),
        ("first([1, 200], [s])", "E0380 Value 200 out of range for int8"),
        ("P { a: 300, b: s }.a", "E0380 Value 300 out of range for int8"),
        ("C(300, s).a", "E0380 Value 300 out of range for int8"),
        (f"first({CHOICE % (3, 300)}, s)", "E0380 Value 300 out of range for int8"),
        ("first(-(l > 1 ? 129 : 4), s)", "E0380 Value -129 out of range for int8"),
        (f"first({CHOICE % (3, 's')}, l)", "E0373 Conflicting inference for type parameter 'T': int32 and int64"),
        ("first(s, 3.0)", "E0373 Conflicting inference for type parameter 'T': int8 and float32"),
        ("first(3, 'a')", "E0373 Conflicting inference for type parameter 'T': int32 and string"),
        ("first(l, s)", "E0373 Conflicting inference for type parameter 'T': int64 and int8"),
        ("min(l, s)", "E0307 min expects arguments with the same type"),
        ("min(s, 3.0)", "E0307 min expects arguments with the same type"),
    ],
)
def test_a_value_that_does_not_fit(parse, value: str, error: str) -> None:
    source = (PROGRAM % ("int8", value)).replace("found: int8", "found")
    assert errors(parse, source) == [error]


def test_elements_without_a_declared_type_still_have_a_common_type(parse) -> None:
    assert errors(parse, PROGRAM % ("string", "[s, 300]")) == ["E0300 Cannot assign list[int32] to string"]

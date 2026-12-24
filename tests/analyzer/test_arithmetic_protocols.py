"""Which values `+`, `-`, `*`, `/` and the methods of the arithmetic protocols accept, and the errors of the rest."""

from pathlib import Path

import pytest

from tests.analyzer.purity.programs import errors
from tests.analyzer.test_clone_and_derive import MAIN, in_main
from tests.analyzer.test_core_protocols import analyze, failure

# Coverage: docs/examples/03-advanced/16j-arithmetic-protocols.sl

MONEY = """class Money:
    pub cents: int64 = 1
    pub fn add(self, other: Money) -> Money:
        return Money()
    pub fn negate(self) -> Self:
        return Money()

"""
PLAIN = "class Plain:\n    pub x: int32 = 1\n\n"
POINT = "@derive(Addable, Negatable)\nrecord Point[T]:\n    x: T\n\n"
WRONG = "class Wrong:\n    pub fn add(self, x: int32) -> int32:\n        return x\n\n"
SUM = "fn sum[T: Addable](a: T, b: T) -> T:\n    return a + b\n\n"
HALF = "fn half[T: Divisible](a: T, b: T) -> T:\n    return a / b\n\n"
MINUS = "fn minus[T: Negatable](a: T) -> T:\n    return -a\n\n"
PERCENT = "type Percent = int32 where value <= 100\n\n"


@pytest.mark.parametrize(
    "statement",
    [
        "let a: Money = Money() + -Money()",
        "let a: Money = sum(Money(), minus(Money()))",
        "let a: int8 = sum(int8(1), int8(2))",
        "let a: byte = sum(byte(1), byte(2)).multiply(byte(3))",
        "let a: int32 = byte(1) + byte(2)",
        "let a: float32 = half(1.5, 2.0)",
        "let a: complex = half(complex(1.0, 1.0), minus(complex(1.0, 1.0))).subtract(complex(1.0, 1.0))",
        "let a: Point[int32] = sum(Point[int32] { x: 1 }, -Point[int32] { x: 1 })",
        "let a: int32 = (1).add(other=2).negate()",
    ],
)
def test_values_with_arithmetic(statement: str) -> None:
    analyze(MONEY + POINT + SUM + HALF + MINUS + in_main("", statement))


@pytest.mark.parametrize(
    ("before", "expression", "note", "help"),
    [
        (PLAIN, "Plain() + Plain()", "'Plain' has no method 'add'", "Declare `{}` in 'Plain'"),
        (
            WRONG,
            "Wrong() + Wrong()",
            "'Wrong.add' does not have the signature that the operator calls",
            "Declare it as `{}`, or call the method",
        ),
        (
            POINT,
            "Point[string] { x: 'a' } + Point[string] { x: 'b' }",
            "Field 'Point.x': Values of type string have no 'add'",
            None,
        ),
        (
            "record Pair:\n    x: int32\n\n",
            "Pair { x: 1 } + Pair { x: 1 }",
            None,
            "Write `@derive(Addable)` before 'Pair'",
        ),
        ("record Pair:\n    x: int32\n\n", "Pair { x: 1 } / Pair { x: 1 }", None, None),
        (MONEY, "1 + Money()", None, None),
        ("", "'a' + 'b'", None, None),
        ("", "[1] + [2]", None, None),
        (PLAIN, "-Plain()", "'Plain' has no method 'negate'", "Declare `fn negate(self) -> Self` in 'Plain'"),
    ],
)
def test_an_operator_that_the_left_operand_does_not_have(
    before: str, expression: str, note: str | None, help: str | None
) -> None:
    error = failure(before + in_main("", f"print({expression})"))
    help = help and help.format("fn add(self, other: Self) -> Self")
    assert (error.code, error.note, error.help) == ("E0300", note, help)


@pytest.mark.parametrize(
    ("bound", "note", "help"),
    [
        ("[T]", "'T' can be a type without 'add'", "Declare it as [T: Addable]"),
        ("[T: Subtractable]", "'T' can be a type without 'add'", "Declare it as [T: Addable]"),
    ],
)
def test_a_type_parameter_needs_the_bound(bound: str, note: str, help: str) -> None:
    error = failure(f"fn sum{bound}(a: T, b: T) -> T:\n    return a + b\n\n{MAIN}")
    assert (error.code, error.note, error.help) == ("E0300", note, help)


@pytest.mark.parametrize(
    ("protocol", "body"),
    [
        ("Addable", "print(a + a == a)"),
        ("Comparable", "print(a < a)"),
        ("Cloneable", "clone(a)"),
        ("Iterable", "for x in a:\n        print(1)"),
    ],
)
def test_the_help_does_not_name_a_protocol_that_the_module_hides(protocol: str, body: str) -> None:
    function = f"fn use[T](a: T) -> None:\n    {body}\n\n"
    assert f"[T: {protocol}" in str(failure(function + MAIN).help)
    hidden = f"protocol {protocol}:\n    fn other(self) -> int32\n\n"
    assert failure(hidden + function + MAIN).help is None


def test_two_protocol_values_have_no_arithmetic() -> None:
    error = failure(f"fn sum(a: Addable, b: Addable) -> None:\n    a + b\n\n{MAIN}")
    assert (error.code, error.note) == (
        "E0300",
        "Two values of 'Addable' can have different types, which have no 'add' together",
    )
    analyze(MONEY + in_main("", "let value: Addable = Money()"))
    error = failure(POINT + in_main("", "let value: Addable = Point[int32] { x: 1 }"))
    assert (error.code, error.note) == (
        "E0305",
        "Two protocol values can have different types, so their protocol gives no arithmetic",
    )


@pytest.mark.parametrize(
    "call",
    [
        "sum('a', 'b')",
        "sum([1], [2])",
        "sum(true, false)",
        "sum((1, 2), (1, 2))",
        "half(1, 2)",
        "minus(byte(1))",
        "sum(Point[string] { x: 'a' }, Point[string] { x: 'a' })",
        "sum(Wrong(), Wrong())",
    ],
)
def test_types_without_a_bound(call: str) -> None:
    error = failure(WRONG + POINT + SUM + HALF + MINUS + in_main("", f"let a = {call}"))
    assert error.code == "E0304"


@pytest.mark.parametrize(
    ("statement", "code"),
    [
        ("let a = Money()\n    a += Money()\n    a += a + a", None),
        ("let a = Holder()\n    a.money += Money()", None),
        ("let a = [Holder()]\n    a.get(0).money += Money()", None),
        ("const a = Money()\n    a += Money()", "E0366"),
        ("linear let a = Money()\n    a += Money()", "E0395"),
        ("affine let a = Money()\n    a += Money()", "E0395"),
        ("let a = Money()\n    a += 1", "E0307"),
        ("let a = Money()\n    a -= Money()", "E0300"),
        ("let a: Option[Money] = Money()\n    a += Money()", "E0300"),
        ("let a = Child()\n    a += Child()", "E0300"),
    ],
)
def test_a_compound_assignment_is_a_new_value(statement: str, code: str | None) -> None:
    source = f"{MONEY}class Holder:\n    pub money: Money = Money()\n\nclass Child(Money):\n    pub y: int32 = 1\n\n"
    if code is None:
        analyze(source + in_main("", statement))
    else:
        assert failure(source + in_main("", statement)).code == code


def test_a_refinement_takes_part_as_its_base_type(tmp_path: Path) -> None:
    source = f"{PERCENT}{SUM}fn main() -> None:\n    let a: Percent = 5\n    let b: int32 = "
    assert errors(tmp_path, f"{source}a.add(a) + sum(a, a) + -a\n") == []
    [found] = errors(tmp_path, f"{source}sum[Percent](a, a)\n")
    assert found[0] == "E0304"


@pytest.mark.parametrize(
    ("expression", "code"),
    [
        ("sum(a, a).multiply(m![3]).add(a * a)", None),
        ("half(m![1.0], m![2.0])", None),
        ("half(a, a)", "E0304"),
        ("minus(a)", "E0304"),
    ],
)
def test_a_matrix_takes_part_with_its_own_operators(tmp_path: Path, expression: str, code: str | None) -> None:
    source = SUM + HALF + MINUS + in_main("", "let a: Matrix[int32] = m![1]", f"let b = {expression}")
    assert [error[0] for error in errors(tmp_path, source)] == ([code] if code else [])


def test_an_inherited_operator_gives_the_type_of_its_signature() -> None:
    source = f"{MONEY}class Child(Money):\n    pub y: int32 = 1\n\n"
    analyze(source + in_main("", "let a: Money = Child() + Child()"))
    assert failure(source + in_main("", "let a: Child = Child() + Child()")).code == "E0300"


def test_an_operator_performs_the_effects_of_its_method() -> None:
    source = (
        "effect Log:\n    fn log(x: int64) -> None:\n        ...\n\n"
        "class Noisy:\n    pub fn add(self, other: Noisy) -> Noisy & {Log}:\n"
        "        perform Log.log(1)\n        return Noisy()\n\n"
    )
    analyze(f"{source}fn both(a: Noisy) -> Noisy & {{Log}}:\n    return a + a\n\n{MAIN}")
    error = failure(f"{source}fn both(a: Noisy) -> Noisy:\n    return a + a\n\n{MAIN}")
    assert (error.code, error.message) == ("E0375", "Unhandled effect 'Log'")


@pytest.mark.parametrize(
    ("method", "code"),
    [
        ("add(self, other: Self) -> Self", "a + b"),
        ("subtract(self, other: Self) -> Self", "a - b"),
        ("multiply(self, other: Self) -> Self", "a * b"),
        ("divide(self, other: Self) -> Self", "a / b"),
        ("negate(self) -> Self", "-a"),
    ],
)
def test_an_operator_cannot_finish_its_object(method: str, code: str) -> None:
    error = failure(f"class A:\n    @finishes\n    pub fn {method}:\n        return A()\n\n{MAIN}")
    name = method.partition("(")[0]
    assert (error.code, error.message) == (
        "E0411",
        f"'{name}' cannot have @finishes, because `{code}` calls it",
    )
    analyze(f"class A:\n    @finishes\n    pub fn {name}(self, x: int32) -> int32:\n        return x\n\n{MAIN}")


@pytest.mark.parametrize(
    ("source", "message", "note"),
    [
        (
            "@derive(Addable)\nclass A:\n    x: string = 'a'\n",
            "'A' cannot derive Addable: the field 'x' does not have it",
            "Values of type string have no 'add'",
        ),
        (
            "@derive(Negatable)\nrecord A:\n    x: byte\n",
            "'A' cannot derive Negatable: the field 'x' does not have it",
            "Values of type byte have no 'negate'",
        ),
        (
            "@derive(Addable)\nenum A:\n    B\n",
            "An enum cannot derive Addable",
            "Two values can hold different variants, which have no common fields",
        ),
        (
            "@derive(Multipliable)\nrecord A:\n    x: int32\n",
            "'Multipliable' cannot be derived",
            "A type decides what the product or the quotient of two of its values is",
        ),
        (
            "@derive(Addable)\nabstract class A:\n    x: int32 = 1\n",
            "'A' is abstract, so 'add' cannot make an object of it",
            None,
        ),
        (
            f"{MONEY}@derive(Addable)\nclass A(Money):\n    x: int32 = 1\n",
            "'A' cannot derive 'add', which it inherits from 'Money'",
            "The inherited 'add' gives an object of 'Money', and an override keeps its signature",
        ),
    ],
)
def test_arithmetic_that_cannot_be_derived(source: str, message: str, note: str | None) -> None:
    error = failure(f"{source}\n{MAIN}")
    assert (error.code, error.message, error.note) == ("E0410", message, note)


def test_a_written_method_wins_over_a_derived_one() -> None:
    analyze(MONEY.replace("class Money", "@derive(Addable, Negatable, Subtractable)\nclass Money") + MAIN)


@pytest.mark.parametrize(
    ("function", "found"),
    [
        ("pure fn f(a: Money) -> Money:\n    return a + a", 1),
        ("pure fn f(a: Money) -> Money:\n    return -a", 0),
        ("pure fn f(a: int32) -> int32:\n    return twice(a) + a.add(a)", 0),
        ("pure fn f(a: Box[int32]) -> Box[int32]:\n    return a + a", 0),
        ("pure fn f(a: Box[Money]) -> Box[Money]:\n    return a + a", 1),
        ("pure fn f(a: Matrix[int32]) -> Matrix[int32]:\n    let b = a\n    b += a\n    return twice(b)", 0),
        ("pure fn f(a: Point[int32]) -> Point[int32]:\n    return twice(a + a)", 0),
    ],
)
def test_a_pure_function_needs_a_pure_operator(tmp_path: Path, function: str, found: int) -> None:
    source = (
        MONEY.replace("        return Money()\n", "        print('add')\n        return Money()\n", 1)
        + POINT
        + "@derive(Addable)\nclass Box[T]:\n    pub value: T\n    pub fn new(value: T):\n        self.value = value\n\n"
        + "pure fn twice[T: Addable](a: T) -> T:\n    return a + a\n\n"
    )
    assert len(errors(tmp_path, f"{source}{function}\n\n{MAIN}")) == found

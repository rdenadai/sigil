"""Variants with a result type, for docs/examples/03-advanced/15h-gadts.sl."""

from pathlib import Path

import pytest

from src.analyzer import SemanticAnalyzer, SemanticError
from src.lexer import Lexer
from src.parser import Parser
from tests.analyzer.purity.programs import errors

EXPR = """enum Expr[T]:
    IntLit { value: int64 } -> Expr[int64]
    BoolLit { value: bool } -> Expr[bool]
    Small { small: int32 } -> Expr[int32]
    Names { names: list[string] } -> Expr[list[string]]
    Cond { cond: Expr[bool], then: Expr[T], other: Expr[T] } -> Expr[T]

"""
REFINED = f"{EXPR.rstrip()}\n    Old {{ age: Age }} -> Expr[Age]\n\ntype Age = int32 where value >= 0\n\n"


def errors_of(source: str) -> list[tuple[str | None, str]]:
    try:
        SemanticAnalyzer(Parser(Lexer("gadts.sl", source.splitlines()).tokenize()).parse()).analyze()
    except (SemanticError, ExceptionGroup) as raised:
        errors = raised.exceptions if isinstance(raised, ExceptionGroup) else [raised]
        return [(error.code, f"{error} {error.note} {error.help}") for error in errors]  # type: ignore[attr-defined]
    return []


def assert_errors(source: str, *expected: tuple[str, str]) -> None:
    found = errors_of(source)
    assert [code for code, _ in found] == [code for code, _ in expected], found
    for (_, text), (_, part) in zip(found, expected, strict=True):
        assert part in text


def match(parameters: str, returns: str, subject: str, *arms: str) -> str:
    lines = "".join(f"        {arm}\n" for arm in arms)
    return f"{EXPR}fn f{parameters} -> {returns}:\n    return match {subject}:\n{lines}"


GENERIC = "[T](a: Expr[T], x: T)"


@pytest.mark.parametrize(
    ("variants", "text"),
    [
        ("X { value: T } -> E[int32]", "Field 'value' of 'E.X' uses T, which its result type leaves out"),
        ("X { value: list[T] } -> E[int32]", "Use int32 in the field, or T in the result type"),
        ("X -> E[Union[T, bool]]", "has Union[T, bool], which does not say what its type parameters are"),
        ("X -> E[list[Callable[T, T]]]", "has a function type, which does not say what its type parameters are"),
        ("X -> Other[T]", "Variant 'E.X' must build its own enum"),
        ("X -> E", "Write `-> E[T]`"),
        ("X -> int32", "Write `-> E[T]`"),
    ],
)
def test_a_result_type_that_is_not_allowed(variants: str, text: str) -> None:
    assert_errors(f"enum Other[T]:\n    Y\nenum E[T]:\n    {variants}\n", ("E0435", text))


def test_an_argument_of_a_result_type_can_be_any_type() -> None:
    source = (
        "enum P[A, B]:\n    X { b: B } -> P[int64, B]\n    Y { a: A } -> P[B, A]\n    Z { a: A } -> P[A, A]\n"
        "    V { a: A, b: B } -> P[map[B, A], list[tuple[A, B]]]\n"
    )
    assert errors_of(source) == []
    assert_errors("enum P[A, B]:\n    X { a: A } -> P[B, list[B]]\n", ("E0435", "Field 'a' of 'P.X' uses A"))


def test_an_enum_without_type_parameters_takes_no_result_type() -> None:
    assert_errors("enum E:\n    X -> E\n", ("E0435", "enum 'E' has no type parameters"))


def test_the_type_arguments_of_a_result_type_are_checked() -> None:
    assert_errors("enum E[T]:\n    X -> E[int32, string]\n", ("E0372", "expects 1 argument(s), got 2"))
    assert_errors("enum E[T]:\n    X -> E[Nope]\n", ("E0361", "Unknown type 'Nope'"))
    named = "protocol Named:\n    fn name(self) -> string\n"
    assert_errors(f"{named}enum E[T: Named]:\n    X -> E[int32]\n", ("E0304", "does not conform to protocol 'Named'"))


def test_a_result_type_can_name_a_later_type() -> None:
    source = "enum E[T]:\n    X { at: Point } -> E[Point]\n    Y -> E[E[Point]]\nrecord Point:\n    x: int32\n"
    assert errors_of(f"{source}let e: E[Point] = E.X {{ at: Point {{ x: 1 }} }}\n") == []


@pytest.mark.parametrize(
    "statement",
    [
        "let x: Expr[bool] = Expr.IntLit { value: 1 }",
        "let x = Expr[bool].IntLit { value: 1 }",
        "let x = Expr.Cond { cond: Expr.IntLit { value: 1 }, then: Expr.Small { small: 1 }, "
        "other: Expr.Small { small: 1 } }",
        "let x: list[Expr[bool]] = [Expr.IntLit { value: 1 }]",
    ],
)
def test_a_variant_builds_only_its_result_type(statement: str) -> None:
    assert_errors(f"{EXPR}{statement}\n", ("E0300", "Expr.IntLit builds Expr[int64], expected Expr[bool]"))


# docs/examples/04-expert/31-refinement-types.sl: no enum converts to that of the base type.
@pytest.mark.parametrize(
    ("source", "code", "text"),
    [
        ("let x: Expr[int32] = Expr.Old { age: 1 }\n", "E0300", "Expr.Old builds Expr[Age], expected Expr[int32]"),
        (
            "fn f(e: Expr[int32]) -> None:\n    print(1)\nlet held = Expr.Old { age: 1 }\nf(held)\n",
            "E0307",
            "Argument 1 expects Expr[int32], got Expr[Age]",
        ),
        (
            "enum Held[T]:\n    Some { value: T }\nfn f(e: Held[int32]) -> None:\n    print(1)\nlet held = Held[Age].Some { value: 1 }\nf(held)\n",
            "E0307",
            "Argument 1 expects Held[int32], got Held[Age]",
        ),
        (
            "fn f(e: Expr[int32]) -> int32:\n    return match e:\n        Old { age } => age\n        _ => 1\n",
            "E0321",
            "Old builds Expr[Age], so it never matches a value of Expr[int32]",
        ),
        (
            "fn f[T](e: Expr[T], x: T) -> T:\n    return match e:\n        Old => -5\n        _ => x\n",
            "E0401",
            "-5 is not a valid Age",
        ),
        (
            "fn f[T](e: Expr[T], n: int32, x: T) -> T:\n    return match e:\n        Old => n\n        _ => x\n",
            "E0300",
            "Cannot use int32 as Age without a check",
        ),
    ],
)
def test_a_refinement_is_not_its_base(tmp_path: Path, source: str, code: str, text: str) -> None:
    found = errors(tmp_path, REFINED + source)
    assert [item[0] for item in found] == [code], found
    assert text in found[0][2]


def test_a_literal_in_the_arm_of_a_refinement_is_checked(tmp_path: Path) -> None:
    source = "fn f[T](e: Expr[T], x: T) -> T:\n    return match e:\n        Old => 5\n        _ => x\n"
    assert errors(tmp_path, REFINED + source) == []


def test_each_arm_has_its_own_type() -> None:
    arms = ("IntLit { value } => value + x", "BoolLit { value } => value", "Names => x", "_ => x")
    assert errors_of(match(GENERIC, "T", "a", *arms)) == []
    assert (
        errors_of(
            match(
                GENERIC,
                "Option[T]",
                "a",
                *arms,
            )
        )
        == []
    )
    assert errors_of(match(GENERIC, "list[T]", "a", "IntLit { value } => [value, x, 1]", "_ => [x]")) == []


def test_a_value_of_the_wrong_arm_is_an_error() -> None:
    assert_errors(
        match(GENERIC, "T", "a", "IntLit => true", "Cond => 1", "_ => x"),
        ("E0300", "This arm gives bool, and the match has the type int64 here"),
        ("E0300", "This arm gives int32, and the match has the type T here"),
    )


def test_an_equality_ends_with_its_arm() -> None:
    source = (
        f"{EXPR}fn f[T](a: Expr[T], x: T) -> int64:\n"
        "    let y = match a:\n        IntLit { value } => x + value\n        _ => int64(1)\n"
        "    return x + 1\n"
    )
    assert_errors(source, ("E0300", "between T and int32"))


def test_an_equality_ends_with_an_arm_that_has_an_error() -> None:
    source = match(GENERIC, "T", "a", "IntLit { value } if 3 => value", "_ => x")
    assert_errors(f"{source}fn g[T](a: Expr[T], x: T) -> T:\n    return x\n", ("E0300", "Match guard requires bool"))


@pytest.mark.parametrize(("kind", "other", "accepted"), [("", "x", False), (": T", "x", True), ("", "int64(1)", True)])
def test_arms_need_an_expected_type_when_they_differ(kind: str, other: str, accepted: bool) -> None:
    source = (
        f"{EXPR}fn f[T](a: Expr[T], x: T) -> None:\n"
        f"    let y{kind} = match a:\n        IntLit => x\n        _ => {other}\n"
    )
    if accepted:
        assert errors_of(source) == []
    else:
        assert_errors(source, ("E0373", "The arms of this match have different types: int64, T"))


def test_only_the_variants_that_fit_need_an_arm() -> None:
    subject = "(a: Expr[bool])"
    assert errors_of(match(subject, "bool", "a", "BoolLit { value } => value", "Cond { cond } => f(cond)")) == []
    missing = errors_of(match(subject, "bool", "a", "BoolLit { value } => value"))
    assert [code for code, _ in missing] == ["E0320"]
    assert "missing variant: Cond " in missing[0][1]
    assert_errors(
        match(subject, "bool", "a", "BoolLit => true", "Cond => false", "_ => true"), ("E0321", "can never match")
    )
    assert_errors(
        match("[T](a: Expr[T])", "int32", "a", "IntLit => 1"),
        ("E0320", "missing variants: BoolLit, Small, Names, Cond"),
    )


@pytest.mark.parametrize(
    "arms",
    [
        ("IntLit { value } => value > 1", "_ => false"),
        ("IntLit or BoolLit => true", "_ => false"),
        ("Cond { cond: IntLit } => true", "_ => false"),
    ],
)
def test_an_arm_for_a_variant_that_never_fits(arms: tuple[str, ...]) -> None:
    text = "IntLit builds Expr[int64], so it never matches a value of Expr[bool]"
    assert_errors(match("(a: Expr[bool])", "bool", "a", *arms), ("E0321", text))


def test_equalities_that_contradict_each_other() -> None:
    text = "BoolLit builds Expr[bool], so it never matches a value of Expr[int64]"
    pair = "[T](a: Expr[T], b: Expr[T])"
    assert_errors(match(pair, "int32", "(a, b)", "(IntLit, BoolLit) => 1", "_ => 2"), ("E0321", text))
    nested = ("IntLit => match b:", "    BoolLit => 1", "    _ => 2", "_ => 3")
    assert_errors(match(pair, "int32", "a", *nested), ("E0321", text))
    complete = ("IntLit => match b:", "    IntLit => 1", "    Cond => 2", "_ => 3")
    assert errors_of(match(pair, "int32", "a", *complete)) == []


def test_alternatives_share_an_equality_only_when_all_have_it() -> None:
    assert errors_of(match(GENERIC, "T", "a", "IntLit or IntLit => x + 1", "_ => x")) == []
    assert_errors(match(GENERIC, "T", "a", "IntLit or BoolLit => x + 1", "_ => x"), ("E0300", "between T and int32"))


def test_an_equality_holds_after_its_variant_in_a_pattern() -> None:
    assert errors_of(match(GENERIC, "bool", "(a, x)", "(Small, 5) => true", "_ => false")) == []


def test_a_union_with_an_unknown_part_gives_no_equality() -> None:
    enum = "enum E[T]:\n    X -> E[Union[int64, bool]]\n    Y { value: T }\n"
    source = "fn f[T](e: E[Union[T, bool]], x: T) -> T:\n    return match e:\n        X => {}\n        Y => x\n"
    assert errors_of(enum + source.format("x")) == []
    assert_errors(enum + source.format("1"), ("E0300", "Union["))


CLASS = """class Holder[T]:
    held: Expr[T]

    fn new(self, held: Expr[T]):
        self.held = held

    fn get(self, spare: T) -> {}:
        return match self.held:
            IntLit {{ value }} => {}
            _ => {}
"""


def test_the_parameters_of_a_class_get_no_equalities() -> None:
    assert errors_of(EXPR + CLASS.format("string", "`{value}`", "'other'")) == []
    assert_errors(EXPR + CLASS.format("T", "value", "spare"), ("E0373", "Move the match to a function"))


def test_a_specialization_skips_the_arms_that_it_never_runs() -> None:
    source = (
        "enum E[T]:\n    X -> E[int64]\n    Y { held: T }\n"
        "fn make[U](u: U) -> int64:\n    return len({u})\n"
        "fn f[T, U](e: E[T], u: U) -> int64:\n    return match e:\n        X => make(u)\n        _ => 1\n"
    )
    assert errors_of(f"{source}print(f(E.Y {{ held: 'a' }}, [1]))\n") == []
    assert_errors(f"{source}let e: E[int64] = E.X\nprint(f(e, [1]))\n", ("E0305", "is not hashable"))


def test_a_type_that_grows_only_in_a_dead_arm() -> None:
    enum = "enum E[T]:\n    X -> E[int64]\n    Y { held: T }\nlet e: E[int64] = E.X\n"
    dead = "fn f[T, U](e: E[T], u: U) -> int32:\n    return match e:\n        X => f(E.Y { held: true }, [u])\n        _ => 1\n"
    assert errors_of(f"{enum}{dead}print(f(e, 1))\n") == []
    grows = "fn f[T](e: E[T]) -> int32:\n    return match e:\n        X => 1\n        Y { held } => f(E.Y { held: [held] })\n"
    assert_errors(f"{enum}{grows}print(f(e))\n", ("E0379", "recursively expands type arguments"))

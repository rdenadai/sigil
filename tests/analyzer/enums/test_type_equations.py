"""The unification rules of variants with a result type, for docs/examples/03-advanced/15h-gadts.sl."""

import pytest

from src.analyzer.type_equations import solve
from src.analyzer.types import (
    BOOL,
    INT32,
    INT64,
    STRING,
    CollectionType,
    MapType,
    OptionType,
    PartType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
)

T, U, A, B = map(TypeParameterType, "TUAB")


def listed(kind: SemanticType) -> CollectionType:
    return CollectionType("list", kind)


def pair(*kinds: SemanticType) -> TupleType:
    return TupleType(kinds)


@pytest.mark.parametrize(
    ("result", "subject", "parameters", "equalities"),
    [
        (listed(A), listed(INT64), {"A": INT64}, {}),
        (listed(A), listed(T), {"A": T}, {}),
        (MapType(A, listed(B)), MapType(STRING, listed(INT32)), {"A": STRING, "B": INT32}, {}),
        (pair(A, A), pair(T, U), {"A": T}, {"U": T}),
        (pair(A, A), pair(T, INT64), {"A": INT64}, {"T": INT64}),
        (pair(A, A), pair(INT64, T), {"A": INT64}, {"T": INT64}),
        (pair(A, listed(A)), pair(INT64, T), {"A": INT64}, {"T": listed(INT64)}),
        (pair(INT64, A), pair(T, listed(T)), {"A": listed(INT64)}, {"T": INT64}),
        (pair(A, A), pair(listed(T), listed(U)), {"A": listed(T)}, {"U": T}),
        (OptionType(INT64), OptionType(T), {}, {"T": INT64}),
    ],
)
def test_types_that_can_be_equal(
    result: SemanticType, subject: SemanticType, parameters: dict[str, SemanticType], equalities: dict
) -> None:
    solution = solve(("A", "B"), (result,), (subject,))
    assert solution is not None
    assert (solution.parameters, solution.equalities) == (parameters, equalities)


@pytest.mark.parametrize(
    ("result", "subject"),
    [
        (INT64, INT32),
        (listed(A), CollectionType("set", INT64)),
        (listed(A), OptionType(T)),
        (listed(INT64), listed(BOOL)),
        (pair(A, A), pair(INT64, BOOL)),
        (pair(A, B), pair(INT64, INT64, INT64)),
        (pair(A, B, A), pair(T, T)),
        # The occurs check: no type is a list of itself.
        (pair(A, A), pair(T, listed(T))),
        (pair(A, listed(A)), pair(T, T)),
    ],
)
def test_types_that_are_never_equal(result: SemanticType, subject: SemanticType) -> None:
    assert solve(("A", "B"), (result,), (subject,)) is None


def test_a_type_parameter_gets_the_form_of_the_result_type() -> None:
    solution = solve(("A", "B"), (MapType(A, listed(B)),), (T,))
    assert solution is not None
    key, value = PartType(T, "key"), PartType(PartType(T, "value"), "element")
    assert solution.parameters == {"A": key, "B": value}
    assert solution.equalities == {"T": MapType(key, listed(value))}
    assert solution.parts == {"T.key": "A", "T.value.element": "B"}


def test_a_type_that_two_choices_can_give_teaches_nothing() -> None:
    solution = solve(("A",), (UnionType((A, BOOL)), INT64), (UnionType((INT64, BOOL)), T))
    assert solution is not None
    assert "A" not in solution.parameters or solution.parameters["A"] != INT64
    assert solution.equalities == {"T": INT64}


def test_a_type_parameter_of_a_class_keeps_its_name() -> None:
    solution = solve(("A",), (A, A), (T, U), shared=("T",))
    assert solution is not None and solution.equalities == {"U": T}
    solution = solve(("A",), (A, A), (T, U), shared=("U",))
    assert solution is not None and solution.equalities == {"T": U}

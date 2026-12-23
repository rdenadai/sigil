"""Tests with parameters, and effect operations named like a builtin type.

Coverage program: docs/examples/02-intermediate/20b-property-tests.sl.
"""

import pytest

from src.parser import ASTType, ParserError


def test_a_test_takes_typed_parameters(parse):
    [test] = parse("test 'x'(a: int32, b: list[int64]):\n    assert true\n")["body"]
    assert test.type == ASTType.TEST_DECLARATION and len(test.children) == 1
    assert [param.name for param in test.children[0].value.params] == ["a", "b"]


def test_an_explicit_generator_becomes_a_function_that_handles_draw(parse):
    [test] = parse("test 'x'(a: int32, b: Point from points(1)):\n    assert true\n")["body"]
    _, generator = test.children
    assert generator.value.name == "test 'x' from 'b'"
    assert (generator.value.params, generator.value.return_type_name) == ([], "Point")
    [handled] = generator.children[0].children
    source, *clauses = handled.children
    assert (handled.type, source.value) == (ASTType.HANDLE_EXPRESSION, "points")
    assert [clause.value[1] for clause in clauses] == ["int32", "int64", "float64", "bool", "size", "choice"]


def test_empty_parentheses_make_an_ordinary_test(parse):
    [test] = parse("test 'x'():\n    assert true\n")["body"]
    assert test.children[0].value.params == []


@pytest.mark.parametrize(
    ("parameters", "message"),
    [
        ("a", "Test parameter 'a' needs a type"),
        ("a from numbers()", "Test parameter 'a' needs a type"),
        ("a: int32 = 3", "Expected ')' but got '='"),
        ("a: int32,", "Expected a name"),
    ],
)
def test_a_parameter_needs_a_type_and_has_no_default(parse, parameters, message):
    with pytest.raises(ExceptionGroup) as caught:
        parse(f"test 'x'({parameters}):\n    assert true\n")
    [error] = caught.value.exceptions
    assert isinstance(error, ParserError) and message in str(error)


def test_an_effect_operation_can_have_the_name_of_a_builtin_type(parse):
    source = (
        "effect Draw:\n    fn int32(low: int32) -> int32:\n        ...\n\n"
        "fn f() -> int32 & {Draw}:\n    return perform Draw.int32(1)\n\n"
        "fn g() -> int32:\n    return handle f():\n        effect Draw.int32(low) => resume low\n"
    )
    effect, perform, handler = parse(source)["body"]
    assert effect.children[0].value.name == "int32"
    assert perform.children[0].children[0].value == ("Draw", "int32")
    assert handler.children[0].children[0].children[1].value[1] == "int32"

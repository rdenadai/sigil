"""Analyzer tests for `test` declarations and the `assert_eq`/`assert_ne` builtins.

Coverage program: docs/examples/02-intermediate/20-tests.sl
"""

from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.types import BOOL, INT64, NONE
from src.lexer import Lexer
from src.parser import ASTType, Parser


def analyze(source: str):
    tokens = Lexer("tests.sl", dedent(source).splitlines()).tokenize()
    return SemanticAnalyzer(Parser(tokens).parse()).analyze()


def errors(source: str) -> list[str]:
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    return [str(item) for item in error.value.exceptions]


def test_test_body_can_call_module_functions_and_return() -> None:
    analysis = analyze(
        """
        let base = 10

        fn add(a: int32, b: int32) -> int32:
            return a + b

        test 'adds':
            assert add(1, 2) == 3
            assert_eq(add(base, 2), 12)
            return
        """
    )
    test = next(node for node in analysis["body"] if node.type == ASTType.TEST_DECLARATION)
    symbol = analysis["symbols"][test.children[0].value.name]
    assert symbol.type.returns == NONE
    assert symbol.codegen_name == "sigil__test.0"


def test_test_body_is_checked_like_a_none_function() -> None:
    found = errors(
        """
        test 'returns a value':
            return 3
        """
    )
    assert any("Cannot return int32 from function returning none" in item for item in found)


def test_test_body_cannot_leak_an_effect() -> None:
    found = errors(
        """
        effect Log:
            fn write(message: string) -> None:
                ...

        test 'logs':
            perform Log.write('x')
        """
    )
    assert any("Unhandled effect 'Log'" in item for item in found)


def test_duplicate_test_names_are_rejected() -> None:
    found = errors(
        """
        test 'same':
            assert true

        test 'same':
            assert true
        """
    )
    assert any("Duplicate test name 'same'" in item for item in found)


def test_test_name_is_not_a_callable_symbol() -> None:
    found = errors(
        """
        test 'hidden':
            assert true

        fn main():
            hidden()
        """
    )
    assert any("hidden" in item for item in found)


def test_assert_eq_adopts_literal_types_like_equality() -> None:
    analysis = analyze(
        """
        fn main():
            let wide: int64 = 5
            assert_eq(wide, 5)
        """
    )
    call = analysis["body"][0].children[1]
    assert analysis["node_types"][id(call)] == NONE
    assert analysis["node_types"][id(call.children[1])] == INT64
    assert analysis["node_types"][id(call.metadata["assert_comparison"])] == BOOL


@pytest.mark.parametrize("call", ["assert_eq(1, 'x')", "assert_ne(1, 'x')"])
def test_assert_comparison_rejects_incomparable_operands(call: str) -> None:
    found = errors(
        f"""
        fn main():
            {call}
        """
    )
    assert any("Cannot compare int32 with string" in item for item in found)


@pytest.mark.parametrize("call", ["assert_eq(1)", "assert_eq(1, 2, 3)", "assert_ne(actual=1, expected=1)"])
def test_assert_comparison_takes_two_positional_arguments(call: str) -> None:
    found = errors(
        f"""
        fn main():
            {call}
        """
    )
    assert any("expects two positional arguments" in item for item in found)


def test_program_function_replaces_the_assert_builtin() -> None:
    analysis = analyze(
        """
        fn assert_eq(value: int32) -> int32:
            return value

        fn main():
            print(assert_eq(1))
        """
    )
    call = analysis["body"][1].children[0].children[0]
    assert "assert_comparison" not in call.metadata


def test_assert_matches_checks_the_pattern_against_the_value() -> None:
    analysis = analyze(
        """
        fn parse(text: string) -> Result[int32, string]:
            return Ok(1)

        test 'parses':
            assert_matches(parse('1'), Ok(1) or Err(_))
        """
    )
    call = analysis["body"][1].children[0].children[0]
    assert analysis["node_types"][id(call)] == NONE
    assert analysis["node_types"][id(call.metadata["assert_pattern"].children[0])] is not None


@pytest.mark.parametrize(
    ("call", "message"),
    [
        ("assert_matches(1, Ok(_))", "Result pattern requires a Result value"),
        ("assert_matches('a', [1])", "List pattern requires a list subject"),
        ("assert_matches((1, 2), (_, _, _))", "Tuple pattern does not match subject tuple"),
    ],
)
def test_assert_matches_rejects_a_pattern_of_another_type(call: str, message: str) -> None:
    found = errors(
        f"""
        fn main():
            {call}
        """
    )
    assert any(message in item for item in found)


def test_assert_matches_bindings_do_not_escape() -> None:
    found = errors(
        """
        fn main():
            assert_matches(1, n)
            print(n)
        """
    )
    assert any("Undefined variable 'n'" in item for item in found)


def test_program_cannot_call_its_own_assert_matches() -> None:
    found = errors(
        """
        fn assert_matches(a: int32, b: int32) -> None:
            print(a + b)

        fn main():
            assert_matches(1, 2)
        """
    )
    assert any("assert_matches is a builtin that takes a pattern" in item for item in found)


@pytest.mark.parametrize("pattern", ["`{perform Log.write('a')}`", "`{tag()}`"])
def test_assert_matches_pattern_cannot_perform_an_effect(pattern: str) -> None:
    found = errors(
        f"""
        effect Log:
            fn write(message: string) -> string:
                ...

        fn tag() -> string & {{Log}}:
            return perform Log.write('t')

        fn logged() -> int32 & {{Log}}:
            assert_matches('a!', {pattern})
            return 1
        """
    )
    assert any("An assert_matches pattern cannot perform an effect" in item for item in found)


@pytest.mark.parametrize("stage", ["assert_matches(_, Ok(_))", "assert_matches"])
def test_assert_matches_cannot_be_a_pipe_stage(stage: str) -> None:
    found = errors(
        f"""
        fn main():
            let value: Result[int32, string] = Ok(1)
            value |> {stage}
        """
    )
    assert any("assert_matches cannot be a pipe stage" in item for item in found)

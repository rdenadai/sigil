from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer, TokenAnnotationTypes
from src.lexer.token import TokenAnnotationTypes
from src.parser import Parser

# def test_simple_analyzer_var_declaration():
#     code = dedent(
#         """\
#         fn main() -> none:
#             let a: int32 = 3
#         """
#     )

#     lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
#     tokens = lexer.tokenize()

#     parser = Parser(tokens=tokens)
#     ast = parser.parse()

#     analyzer = SemanticAnalyzer(ast=ast)
#     analyzer.analyze()

#     scope = analyzer.scopes[0]
#     assert scope.lookup("a").name == "a"
#     assert scope.lookup("a").type == TokenAnnotationTypes.INT32
#     assert scope.lookup("a").value == "3"
#     assert scope.lookup("a").is_mutable is True
#     assert scope.lookup("a").is_initialized is True


# def test_simple_analyzer_const_declaration():
#     code = dedent(
#         """\
#         fn main() -> none:
#             const a: int32 = 3
#         """
#     )

#     lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
#     tokens = lexer.tokenize()

#     parser = Parser(tokens=tokens)
#     ast = parser.parse()

#     analyzer = SemanticAnalyzer(ast=ast)
#     analyzer.analyze()

#     scope = analyzer.scopes[0]
#     assert scope.lookup("a").name == "a"
#     assert scope.lookup("a").type == TokenAnnotationTypes.INT32
#     assert scope.lookup("a").value == "3"
#     assert scope.lookup("a").is_mutable is False
#     assert scope.lookup("a").is_initialized is True


# @pytest.mark.parametrize(
#     "code, error_message",
#     [
#         (
#             dedent(
#                 """\
#             fn main() -> none:
#                 let a: int8 = 300
#             """
#             ),
#             "SemanticError: Value 300 out of range for int8 at line 2, column 8",
#         ),
#         (
#             dedent(
#                 """\
#             fn main() -> none:
#                 let a: int32 = 3000000000
#             """
#             ),
#             "SemanticError: Value 3000000000 out of range for int32 at line 2, column 8",
#         ),
#         (
#             dedent(
#                 """\
#             fn main() -> none:
#                 let a: int64 = 10000000000000000000
#             """
#             ),
#             "SemanticError: Value 10000000000000000000 out of range for int64 at line 2, column 8",
#         ),
#         (
#             dedent(
#                 """\
#             fn main() -> none:
#                 let a: int32 = 3.5
#             """
#             ),
#             "TypeMismatchError: Cannot assign float32 to int32 at line 2, column 8",
#         ),
#     ],
# )
# def test_simple_analyzer_var_declaration_check_types(code, error_message):
#     lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
#     tokens = lexer.tokenize()

#     parser = Parser(tokens=tokens)
#     ast = parser.parse()

#     analyzer = SemanticAnalyzer(ast=ast)
#     with pytest.raises(Exception) as excinfo:
#         analyzer.analyze()

#     assert str(excinfo.value) == error_message


# @pytest.mark.parametrize(
#     "code, error_message",
#     [
#         (
#             dedent(
#                 """\
#             fn main() -> none:
#                 let a: int32 = 3.5
#             """
#             ),
#             "TypeMismatchError: Cannot assign float32 to int32 at line 2, column 8",
#         ),
#         (
#             dedent(
#                 """\
#             fn main() -> none:
#                 let a: int8 = 3.5
#             """
#             ),
#             "TypeMismatchError: Cannot assign float32 to int8 at line 2, column 8",
#         ),
#         (
#             dedent(
#                 """\
#             fn main() -> none:
#                 let a: float64 = 1.8e309
#             """
#             ),
#             "SemanticError: Value 1.8e309 out of range for float64 at line 2, column 8",
#         ),
#         (
#             dedent(
#                 """\
#             fn main() -> none:
#                 let a: float32 = 3
#             """
#             ),
#             "TypeMismatchError: Cannot assign int32 to float32 at line 2, column 8",
#         ),
#         (
#             dedent(
#                 """\
#             fn main() -> none:
#                 let a: float32 = 3.5e39
#             """
#             ),
#             "SemanticError: Value 3.5e39 out of range for float32 at line 2, column 8",
#         ),
#     ],
# )
# def test_simple_analyzer_var_declaration_float_types(code, error_message):
#     lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
#     tokens = lexer.tokenize()

#     parser = Parser(tokens=tokens)
#     ast = parser.parse()

#     analyzer = SemanticAnalyzer(ast=ast)
#     with pytest.raises(Exception) as excinfo:
#         analyzer.analyze()

#     assert str(excinfo.value) == error_message


# def test_simple_analyzer_var_declaration_more_then_one():
#     code = dedent(
#         """\
#         fn main() -> none:
#             let a: int32 = 3
#             let b: float64 = 3.5
#             const c: int8 = 100
#         """
#     )

#     lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
#     tokens = lexer.tokenize()

#     parser = Parser(tokens=tokens)
#     ast = parser.parse()

#     analyzer = SemanticAnalyzer(ast=ast)
#     analyzer.analyze()

#     scope = analyzer.scopes[0]
#     assert scope.lookup("a").name == "a"
#     assert scope.lookup("a").type == TokenAnnotationTypes.INT32
#     assert scope.lookup("a").value == "3"
#     assert scope.lookup("a").is_mutable is True
#     assert scope.lookup("a").is_initialized is True

#     assert scope.lookup("b").name == "b"
#     assert scope.lookup("b").type == TokenAnnotationTypes.FLOAT64
#     assert scope.lookup("b").value == "3.5"
#     assert scope.lookup("b").is_mutable is True
#     assert scope.lookup("b").is_initialized is True

#     assert scope.lookup("c").name == "c"
#     assert scope.lookup("c").type == TokenAnnotationTypes.INT8
#     assert scope.lookup("c").value == "100"
#     assert scope.lookup("c").is_mutable is False
#     assert scope.lookup("c").is_initialized is True


# def test_simple_analyzer_var_declaration_sample_var_more_than_one_error():
#     code = dedent(
#         """\
#         fn main() -> none:
#             let a: int32 = 3
#             let a: float64 = 3.5
#         """
#     )

#     lexer = Lexer(filename="simple_analyzer_var_declaration.sigil", lines=code.splitlines())
#     tokens = lexer.tokenize()

#     parser = Parser(tokens=tokens)
#     ast = parser.parse()

#     analyzer = SemanticAnalyzer(ast=ast)
#     with pytest.raises(Exception) as excinfo:
#         analyzer.analyze()

#     assert str(excinfo.value) == "SemanticError: Variable 'a' already declared in this scope at line 3, column 8"


# def test_simple_analyzer_const_declaration_assign_after_declaration_error():
#     code = dedent(
#         """\
#         fn main() -> none:
#             const a: int32 = 3
#             a = 5
#         """
#     )

#     lexer = Lexer(
#         filename="simple_analyzer_const_declaration_assign_after_declaration_error.sigil", lines=code.splitlines()
#     )
#     tokens = lexer.tokenize()

#     parser = Parser(tokens=tokens)
#     ast = parser.parse()

#     analyzer = SemanticAnalyzer(ast=ast)
#     with pytest.raises(Exception) as excinfo:
#         analyzer.analyze()

#     assert str(excinfo.value) == "SemanticError: Cannot assign to constant variable 'a' at line 3, column 4"


def test_simple_analyzer_assignment_to_undefined_variable_error():
    code = dedent(
        """\
        fn main() -> none:
            a = 5
        """
    )

    lexer = Lexer(filename="simple_analyzer_assignment_to_undefined_variable_error.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    with pytest.raises(Exception) as excinfo:
        analyzer.analyze()

    assert str(excinfo.value) == "SemanticError: Undefined variable 'a' at line 2, column 4"


def test_simple_analyzer_assignment_add_int_operation():
    code = dedent(
        """\
        fn main() -> none:
            let a: int32 = 3
            a = a + 2
        """
    )

    lexer = Lexer(filename="simple_analyzer_assignment_add_int_operation.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    analyzer.analyze()

    scope = analyzer.scopes[0]
    assert scope.lookup("a").name == "a"
    assert scope.lookup("a").type == "INT32"
    assert scope.lookup("a").value == "3"
    assert scope.lookup("a").is_mutable is True
    assert scope.lookup("a").is_initialized is True
    assert scope


def test_analyzer_multi_var_declaration_and_add_operation():
    code = dedent(
        """\
        fn main() -> none:
            let a: int32 = 3
            let b: int32 = 5
            a = a + b
        """
    )

    lexer = Lexer(filename="analyzer_multi_var_declaration_and_add_operation.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    analyzer.analyze()

    scope = analyzer.scopes[0]
    assert scope.lookup("a").name == "a"
    assert scope.lookup("a").type == "INT32"
    assert scope.lookup("a").value == "3"
    assert scope.lookup("a").is_mutable is True
    assert scope.lookup("a").is_initialized is True

    assert scope.lookup("b").name == "b"
    assert scope.lookup("b").type == "INT32"
    assert scope.lookup("b").value == "5"
    assert scope.lookup("b").is_mutable is True
    assert scope.lookup("b").is_initialized is True


def test_analyzer_multi_float_var_declaration_and_add_operation():
    code = dedent(
        """\
        fn main() -> none:
            let a: float32 = 3.5
            let b: float32 = 5.5
            a = a + b
        """
    )

    lexer = Lexer(filename="analyzer_multi_float_var_declaration_and_add_operation.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    analyzer.analyze()

    scope = analyzer.scopes[0]
    assert scope.lookup("a").name == "a"
    assert scope.lookup("a").type == "FLOAT32"
    assert scope.lookup("a").value == "3.5"
    assert scope.lookup("a").is_mutable is True
    assert scope.lookup("a").is_initialized is True

    assert scope.lookup("b").name == "b"
    assert scope.lookup("b").type == "FLOAT32"
    assert scope.lookup("b").value == "5.5"
    assert scope.lookup("b").is_mutable is True
    assert scope.lookup("b").is_initialized is True


def test_analyzer_var_declaration_and_add_int_float_operation_success():
    code = dedent(
        """\
        fn main() -> none:
            let a: float32 = 3.5
            let b: int32 = 5
            a = a + b
        """
    )

    lexer = Lexer(
        filename="analyzer_var_declaration_and_add_int_float_operation_success.sigil", lines=code.splitlines()
    )
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    analyzer.analyze()

    scope = analyzer.scopes[0]
    assert scope.lookup("a").name == "a"
    assert scope.lookup("a").type == "FLOAT32"
    assert scope.lookup("a").value == "3.5"
    assert scope.lookup("a").is_mutable is True
    assert scope.lookup("a").is_initialized is True

    assert scope.lookup("b").name == "b"
    assert scope.lookup("b").type == "INT32"
    assert scope.lookup("b").value == "5"
    assert scope.lookup("b").is_mutable is True
    assert scope.lookup("b").is_initialized is True


def test_analyzer_var_declaration_and_add_int_float_operation_success_2():
    code = dedent(
        """\
        fn main() -> none:
            let a: int32 = 5
            let b: float32 = 3.5
            b = a + b
        """
    )

    lexer = Lexer(
        filename="analyzer_var_declaration_and_add_int_float_operation_success_2.sigil", lines=code.splitlines()
    )
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    analyzer.analyze()

    scope = analyzer.scopes[0]
    assert scope.lookup("a").name == "a"
    assert scope.lookup("a").type == "INT32"
    assert scope.lookup("a").value == "5"
    assert scope.lookup("a").is_mutable is True
    assert scope.lookup("a").is_initialized is True

    assert scope.lookup("b").name == "b"
    assert scope.lookup("b").type == "FLOAT32"
    assert scope.lookup("b").value == "3.5"
    assert scope.lookup("b").is_mutable is True
    assert scope.lookup("b").is_initialized is True


@pytest.mark.parametrize(
    "code, error_message",
    [
        (
            dedent(
                """\
        fn main() -> none:
            let a: int8 = 3
            let b: string = 'Hello'
            a = a + b
        """
            ),
            "TypeMismatchError: Cannot perform operation '+' between int8 and string at line 4, column 10",
        ),
        (
            dedent(
                """\
        fn main() -> none:
            let a: int32 = 256
            let b: string = 'World'
            a = a + b
        """
            ),
            "TypeMismatchError: Cannot perform operation '+' between int32 and string at line 4, column 10",
        ),
        (
            dedent(
                """\
        fn main() -> none:
            let a: int64 = 3000000000
            let b: string = 'Sigil'
            a = a + b
        """
            ),
            "TypeMismatchError: Cannot perform operation '+' between int64 and string at line 4, column 10",
        ),
    ],
)
def test_analyzer_multi_var_declaration_concat_int_types_with_string_failure(code, error_message):
    lexer = Lexer(
        filename="analyzer_multi_var_declaration_concat_int_types_with_string_failure.sigil",
        lines=code.splitlines(),
    )
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    with pytest.raises(Exception) as excinfo:
        analyzer.analyze()

    assert str(excinfo.value) == error_message


@pytest.mark.parametrize(
    "code, error_message",
    [
        (
            dedent(
                """\
        fn main() -> none:
            let a: float32 = 1_000.5
            let b: string = 'Hello'
            a = a - b
        """
            ),
            "TypeMismatchError: Cannot perform operation '-' between float32 and string at line 4, column 10",
        ),
        (
            dedent(
                """\
        fn main() -> none:
            let a: float64 = 1.8e30
            let b: string = 'World'
            a = a - b
        """
            ),
            "TypeMismatchError: Cannot perform operation '-' between float64 and string at line 4, column 10",
        ),
    ],
)
def test_analyzer_multi_var_declaration_concat_float_types_with_string_failure(code, error_message):
    lexer = Lexer(
        filename="analyzer_multi_var_declaration_concat_float_types_with_string_failure.sigil",
        lines=code.splitlines(),
    )
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    with pytest.raises(Exception) as excinfo:
        analyzer.analyze()

    assert str(excinfo.value) == error_message


@pytest.mark.parametrize(
    "code, error_message",
    [
        (
            dedent(
                """\
        fn main() -> none:
            let a: int32 = 3
            let b: float32 = 3.5
            let c = none
            a = a + b + c
        """
            ),
            "TypeMismatchError: Cannot perform operation '+' between float32 and none at line 5, column 14",
        ),
        (
            dedent("""\
        fn main() -> none:
            let a: float32 = 3.5
            let b: int32 = 3
            let c = none
            a = (a + b) + c
        """),
            "TypeMismatchError: Cannot perform operation '+' between float32 and none at line 5, column 16",
        ),
    ],
)
def test_analyzer_multi_var_declaration_add_numeric_types_with_none_failure(code, error_message):
    lexer = Lexer(
        filename="analyzer_multi_var_declaration_add_numeric_types_with_none_failure.sigil",
        lines=code.splitlines(),
    )
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    with pytest.raises(Exception) as excinfo:
        analyzer.analyze()

    assert str(excinfo.value) == error_message


def test_analyzer_multi_complex_number_operations():
    code = dedent(
        """\
        fn main() -> none:
            let a: complex = 3 + 2i
            let b: complex = 5 + 4i
            a = a + b
        """
    )

    lexer = Lexer(filename="analyzer_multi_complex_number_operations.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    analyzer.analyze()

    scope = analyzer.scopes[0]
    assert scope.lookup("a").name == "a"
    assert scope.lookup("a").type == TokenAnnotationTypes.COMPLEX
    assert scope.lookup("a").value == ["3", "+", "2i"]
    assert scope.lookup("a").is_mutable is True
    assert scope.lookup("a").is_initialized is True

    assert scope.lookup("b").name == "b"
    assert scope.lookup("b").type == TokenAnnotationTypes.COMPLEX
    assert scope.lookup("b").value == ["5", "+", "4i"]
    assert scope.lookup("b").is_mutable is True
    assert scope.lookup("b").is_initialized is True


def test_analyzer_multi_complex_number_operations_subtraction():
    code = dedent(
        """\
        fn main() -> none:
            let a: complex = 3 - 2i
            let b: complex = 5 - 4i
            a = a - b
        """
    )

    lexer = Lexer(filename="analyzer_multi_complex_number_operations_subtraction.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens=tokens)
    ast = parser.parse()

    analyzer = SemanticAnalyzer(ast=ast)
    analyzer.analyze()

    scope = analyzer.scopes[0]
    assert scope.lookup("a").name == "a"
    assert scope.lookup("a").type == TokenAnnotationTypes.COMPLEX
    assert scope.lookup("a").value == ["3", "-", "2i"]
    assert scope.lookup("a").is_mutable is True
    assert scope.lookup("a").is_initialized is True

    assert scope.lookup("b").name == "b"
    assert scope.lookup("b").type == TokenAnnotationTypes.COMPLEX
    assert scope.lookup("b").value == ["5", "-", "4i"]
    assert scope.lookup("b").is_mutable is True
    assert scope.lookup("b").is_initialized is True

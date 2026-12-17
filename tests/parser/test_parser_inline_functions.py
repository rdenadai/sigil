from textwrap import dedent
from typing import Any

import pytest

from src.lexer import (
    Lexer,
    Token,
    TokenAnnotationTypes,
    TokenIdentifier,
    TokenKeyword,
    TokenKeywordSpecial,
    TokenLiteral,
    TokenOperator,
)
from src.parser import ASTDeclaration, ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue, Parser


def test_parser_simple_inline_function():
    code = dedent(
        """
        fn sum(a: int32, b: int32) -> int32:
            return a + b

        fn main() -> None:
            let total: int32 = sum(3, 3)
        """
    )

    lexer = Lexer(filename="simple_inline_function.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.FUNCTION_DECLARATION,
                value=ASTFunctionDeclaration(
                    name="sum",
                    params=[
                        ASTTypeValue(name="a", value=TokenAnnotationTypes.INT32),
                        ASTTypeValue(name="b", value=TokenAnnotationTypes.INT32),
                    ],
                    return_type=TokenAnnotationTypes.INT32,
                ),
                token=Token("simple_inline_function.sigil", 2, 1, TokenKeyword.FN, "fn"),
                children=[
                    ASTNode(
                        type=ASTType.RETURN_STATEMENT,
                        value=TokenKeyword.RETURN,
                        token=Token("simple_inline_function.sigil", 3, 5, TokenKeyword.RETURN, "return"),
                        children=[
                            ASTNode(
                                type=ASTType.BINARY_EXPRESSION,
                                value=TokenOperator.PLUS,
                                token=Token("simple_inline_function.sigil", 3, 14, TokenOperator.PLUS, "+"),
                                children=[
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="a",
                                        token=Token(
                                            "simple_inline_function.sigil",
                                            3,
                                            12,
                                            TokenIdentifier.IDENTIFIER,
                                            "a",
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="b",
                                        token=Token(
                                            "simple_inline_function.sigil",
                                            3,
                                            16,
                                            TokenIdentifier.IDENTIFIER,
                                            "b",
                                        ),
                                    ),
                                ],
                            ),
                        ],
                    ),
                ],
            ),
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(
                    name="main",
                    params=[],
                    return_type=TokenAnnotationTypes.NONE,
                ),
                token=Token("simple_inline_function.sigil", 5, 1, TokenKeyword.FN, "fn"),
                children=[
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="total", var_type=TokenAnnotationTypes.INT32),
                        token=Token(
                            "simple_inline_function.sigil",
                            6,
                            9,
                            TokenIdentifier.IDENTIFIER,
                            "total",
                        ),
                        children=[
                            ASTNode(
                                type=ASTType.CALL_EXPRESSION,
                                value="sum",
                                token=Token(
                                    "simple_inline_function.sigil",
                                    6,
                                    24,
                                    TokenIdentifier.IDENTIFIER,
                                    "sum",
                                ),
                                children=[
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="3",
                                        token=Token(
                                            "simple_inline_function.sigil",
                                            6,
                                            28,
                                            TokenLiteral.INTEGER,
                                            "3",
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="3",
                                        token=Token(
                                            "simple_inline_function.sigil",
                                            6,
                                            31,
                                            TokenLiteral.INTEGER,
                                            "3",
                                        ),
                                    ),
                                ],
                            ),
                        ],
                    ),
                ],
            ),
        ],
    }
    assert ast == expected_ast


def test_parser_inline_function_no_params():
    code = dedent(
        """
        fn get_five() -> int32:
            return 5
        fn main() -> None:
            let value: int32 = get_five()
        """
    )

    lexer = Lexer(filename="inline_function_no_params.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.FUNCTION_DECLARATION,
                value=ASTFunctionDeclaration(
                    name="get_five",
                    params=[],
                    return_type=TokenAnnotationTypes.INT32,
                ),
                token=Token("inline_function_no_params.sigil", 2, 1, TokenKeyword.FN, "fn"),
                children=[
                    ASTNode(
                        type=ASTType.RETURN_STATEMENT,
                        value=TokenKeyword.RETURN,
                        token=Token("inline_function_no_params.sigil", 3, 5, TokenKeyword.RETURN, "return"),
                        children=[
                            ASTNode(
                                type=ASTType.INTEGER_LITERAL,
                                value="5",
                                token=Token("inline_function_no_params.sigil", 3, 12, TokenLiteral.INTEGER, "5"),
                            ),
                        ],
                    ),
                ],
            ),
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(
                    name="main",
                    params=[],
                    return_type=TokenAnnotationTypes.NONE,
                ),
                token=Token("inline_function_no_params.sigil", 4, 1, TokenKeyword.FN, "fn"),
                children=[
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="value", var_type=TokenAnnotationTypes.INT32),
                        token=Token(
                            "inline_function_no_params.sigil",
                            5,
                            9,
                            TokenIdentifier.IDENTIFIER,
                            "value",
                        ),
                        children=[
                            ASTNode(
                                type=ASTType.CALL_EXPRESSION,
                                value="get_five",
                                children=[],
                                token=Token(
                                    "inline_function_no_params.sigil",
                                    5,
                                    24,
                                    TokenIdentifier.IDENTIFIER,
                                    "get_five",
                                ),
                            ),
                        ],
                    ),
                ],
            ),
        ],
    }
    assert ast == expected_ast


def test_parser_inline_function_complex_types():
    code = dedent(
        """
        fn create_complex(real: float64, imag: float64) -> complex:
            return complex_new(real, imag)

        fn main() -> None:
            let c: complex = create_complex(1.0, 2.0)
            if c.real == 1.0 and c.imag == 2.0:
                print('Complex number created successfully!')
        """
    )

    lexer = Lexer(filename="inline_function_complex_types.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.FUNCTION_DECLARATION,
                value=ASTFunctionDeclaration(
                    name="create_complex",
                    params=[
                        ASTTypeValue(name="real", value=TokenAnnotationTypes.FLOAT64),
                        ASTTypeValue(name="imag", value=TokenAnnotationTypes.FLOAT64),
                    ],
                    return_type=TokenAnnotationTypes.COMPLEX,
                ),
                token=Token("inline_function_complex_types.sigil", 2, 1, TokenKeyword.FN, "fn"),
                children=[
                    ASTNode(
                        type=ASTType.RETURN_STATEMENT,
                        value=TokenKeyword.RETURN,
                        token=Token("inline_function_complex_types.sigil", 3, 5, TokenKeyword.RETURN, "return"),
                        children=[
                            ASTNode(
                                type=ASTType.CALL_EXPRESSION,
                                value="complex_new",
                                token=Token(
                                    "inline_function_complex_types.sigil",
                                    3,
                                    12,
                                    TokenIdentifier.IDENTIFIER,
                                    "complex_new",
                                ),
                                children=[
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="real",
                                        token=Token(
                                            "inline_function_complex_types.sigil",
                                            3,
                                            24,
                                            TokenIdentifier.IDENTIFIER,
                                            "real",
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="imag",
                                        token=Token(
                                            "inline_function_complex_types.sigil",
                                            3,
                                            30,
                                            TokenIdentifier.IDENTIFIER,
                                            "imag",
                                        ),
                                    ),
                                ],
                            ),
                        ],
                    ),
                ],
            ),
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(
                    name="main",
                    params=[],
                    return_type=TokenAnnotationTypes.NONE,
                ),
                token=Token("inline_function_complex_types.sigil", 5, 1, TokenKeyword.FN, "fn"),
                children=[
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="c", var_type=TokenAnnotationTypes.COMPLEX),
                        token=Token("inline_function_complex_types.sigil", 6, 9, TokenIdentifier.IDENTIFIER, "c"),
                        children=[
                            ASTNode(
                                type=ASTType.CALL_EXPRESSION,
                                value="create_complex",
                                token=Token(
                                    "inline_function_complex_types.sigil",
                                    6,
                                    22,
                                    TokenIdentifier.IDENTIFIER,
                                    "create_complex",
                                ),
                                children=[
                                    ASTNode(
                                        type=ASTType.FLOAT_LITERAL,
                                        value="1.0",
                                        token=Token(
                                            "inline_function_complex_types.sigil", 6, 37, TokenLiteral.FLOAT, "1.0"
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.FLOAT_LITERAL,
                                        value="2.0",
                                        token=Token(
                                            "inline_function_complex_types.sigil", 6, 42, TokenLiteral.FLOAT, "2.0"
                                        ),
                                    ),
                                ],
                            ),
                        ],
                    ),
                    ASTNode(
                        type=ASTType.CONDITIONAL_STATEMENT,
                        value=None,
                        token=Token("inline_function_complex_types.sigil", 7, 5, TokenKeyword.IF, "if"),
                        children=[
                            ASTNode(
                                type=ASTType.IF_STATEMENT,
                                value=ASTNode(
                                    type=ASTType.LOGICAL_EXPRESSION,
                                    value=TokenKeyword.AND,
                                    token=Token("inline_function_complex_types.sigil", 7, 22, TokenKeyword.AND, "and"),
                                    children=[
                                        ASTNode(
                                            type=ASTType.LOGICAL_EXPRESSION,
                                            value=TokenOperator.EQUAL_EQUAL,
                                            token=Token(
                                                "inline_function_complex_types.sigil",
                                                7,
                                                15,
                                                TokenOperator.EQUAL_EQUAL,
                                                "==",
                                            ),
                                            children=[
                                                ASTNode(
                                                    type=ASTType.CLASS_MEMBER_ACCESS,
                                                    value="c",
                                                    token=Token(
                                                        "inline_function_complex_types.sigil",
                                                        7,
                                                        8,
                                                        TokenIdentifier.IDENTIFIER,
                                                        "c",
                                                    ),
                                                    children=[
                                                        ASTNode(
                                                            type=ASTType.CLASS_MEMBER_ACCESS,
                                                            value="real",
                                                            token=Token(
                                                                "inline_function_complex_types.sigil",
                                                                7,
                                                                10,
                                                                TokenIdentifier.IDENTIFIER,
                                                                "real",
                                                            ),
                                                        ),
                                                    ],
                                                ),
                                                ASTNode(
                                                    type=ASTType.FLOAT_LITERAL,
                                                    value="1.0",
                                                    token=Token(
                                                        "inline_function_complex_types.sigil",
                                                        7,
                                                        18,
                                                        TokenLiteral.FLOAT,
                                                        "1.0",
                                                    ),
                                                ),
                                            ],
                                        ),
                                        ASTNode(
                                            type=ASTType.LOGICAL_EXPRESSION,
                                            value=TokenOperator.EQUAL_EQUAL,
                                            token=Token(
                                                "inline_function_complex_types.sigil",
                                                7,
                                                33,
                                                TokenOperator.EQUAL_EQUAL,
                                                "==",
                                            ),
                                            children=[
                                                ASTNode(
                                                    type=ASTType.CLASS_MEMBER_ACCESS,
                                                    value="c",
                                                    token=Token(
                                                        "inline_function_complex_types.sigil",
                                                        7,
                                                        26,
                                                        TokenIdentifier.IDENTIFIER,
                                                        "c",
                                                    ),
                                                    children=[
                                                        ASTNode(
                                                            type=ASTType.CLASS_MEMBER_ACCESS,
                                                            value="imag",
                                                            token=Token(
                                                                "inline_function_complex_types.sigil",
                                                                7,
                                                                28,
                                                                TokenIdentifier.IDENTIFIER,
                                                                "imag",
                                                            ),
                                                        ),
                                                    ],
                                                ),
                                                ASTNode(
                                                    type=ASTType.FLOAT_LITERAL,
                                                    value="2.0",
                                                    token=Token(
                                                        "inline_function_complex_types.sigil",
                                                        7,
                                                        36,
                                                        TokenLiteral.FLOAT,
                                                        "2.0",
                                                    ),
                                                ),
                                            ],
                                        ),
                                    ],
                                ),
                                token=Token("inline_function_complex_types.sigil", 7, 5, TokenKeyword.IF, "if"),
                                children=[
                                    ASTNode(
                                        type=ASTType.CALL_EXPRESSION,
                                        value="print",
                                        token=Token(
                                            "inline_function_complex_types.sigil",
                                            8,
                                            9,
                                            TokenIdentifier.IDENTIFIER,
                                            "print",
                                        ),
                                        children=[
                                            ASTNode(
                                                type=ASTType.STRING_LITERAL,
                                                value="Complex number created successfully!",
                                                token=Token(
                                                    "inline_function_complex_types.sigil",
                                                    8,
                                                    15,
                                                    TokenLiteral.STRING,
                                                    "Complex number created successfully!",
                                                ),
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                        ],
                    ),
                ],
            ),
        ],
    }
    assert ast == expected_ast


@pytest.mark.parametrize("lambda_symbol", ["λ", "lambda"])
def test_parser_simple_lambda_function(lambda_symbol: str):
    code = dedent(
        f"""
        const sum = {lambda_symbol} x, y => x + y

        fn main() -> None:
            const total = sum(2, 2)
        """
    )

    lexer = Lexer(filename="simple_lambda_function.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    lambda_token_type = TokenKeywordSpecial.LAMBDA_SPECIAL if lambda_symbol == "λ" else TokenKeyword.LAMBDA
    lambda_offset = len(lambda_symbol) - 1

    expected_ast: dict[str, Any] = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.CONSTANT_DECLARATION,
                value=ASTDeclaration(name="sum", var_type=TokenAnnotationTypes.NONE),
                token=Token("simple_lambda_function.sigil", 2, 7, TokenIdentifier.IDENTIFIER, "sum"),
                children=[
                    ASTNode(
                        type=ASTType.LAMBDA_EXPRESSION,
                        value=ASTFunctionDeclaration(
                            name="<lambda>",
                            params=[
                                ASTTypeValue(name="x", value=TokenAnnotationTypes.NONE),
                                ASTTypeValue(name="y", value=TokenAnnotationTypes.NONE),
                            ],
                            return_type=TokenAnnotationTypes.NONE,
                        ),
                        token=Token("simple_lambda_function.sigil", 2, 13, lambda_token_type, lambda_symbol),
                        children=[
                            ASTNode(
                                type=ASTType.BINARY_EXPRESSION,
                                value=TokenOperator.PLUS,
                                token=Token(
                                    "simple_lambda_function.sigil", 2, 25 + lambda_offset, TokenOperator.PLUS, "+"
                                ),
                                children=[
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="x",
                                        token=Token(
                                            "simple_lambda_function.sigil",
                                            2,
                                            23 + lambda_offset,
                                            TokenIdentifier.IDENTIFIER,
                                            "x",
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="y",
                                        token=Token(
                                            "simple_lambda_function.sigil",
                                            2,
                                            27 + lambda_offset,
                                            TokenIdentifier.IDENTIFIER,
                                            "y",
                                        ),
                                    ),
                                ],
                            ),
                        ],
                    ),
                ],
            ),
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(
                    name="main",
                    params=[],
                    return_type=TokenAnnotationTypes.NONE,
                ),
                token=Token("simple_lambda_function.sigil", 4, 1, TokenKeyword.FN, "fn"),
                children=[
                    ASTNode(
                        type=ASTType.CONSTANT_DECLARATION,
                        value=ASTDeclaration(name="total", var_type=TokenAnnotationTypes.NONE),
                        token=Token("simple_lambda_function.sigil", 5, 11, TokenIdentifier.IDENTIFIER, "total"),
                        children=[
                            ASTNode(
                                type=ASTType.CALL_EXPRESSION,
                                value="sum",
                                token=Token("simple_lambda_function.sigil", 5, 19, TokenIdentifier.IDENTIFIER, "sum"),
                                children=[
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="2",
                                        token=Token("simple_lambda_function.sigil", 5, 23, TokenLiteral.INTEGER, "2"),
                                    ),
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="2",
                                        token=Token("simple_lambda_function.sigil", 5, 26, TokenLiteral.INTEGER, "2"),
                                    ),
                                ],
                            ),
                        ],
                    ),
                ],
            ),
        ],
    }
    assert ast == expected_ast


@pytest.mark.parametrize("lambda_symbol", ["λ", "lambda"])
def test_parser_lambda_function(lambda_symbol: str):
    code = dedent(
        f"""
        const sum = {lambda_symbol} x: int32, y: int32 -> int32 => x + y

        fn main() -> None:
            const total = sum(2, 2)
        """
    )

    lexer = Lexer(filename="lambda_function.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()
    lambda_token_type = TokenKeywordSpecial.LAMBDA_SPECIAL if lambda_symbol == "λ" else TokenKeyword.LAMBDA

    # Calculate offset for column numbers based on lambda_symbol length
    # The base columns in expected_ast are for 'λ' (length 1)
    lambda_offset = len(lambda_symbol) - 1

    expected_ast: dict[str, Any] = {  # Fixed type hint
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.CONSTANT_DECLARATION,
                value=ASTDeclaration(name="sum", var_type=TokenAnnotationTypes.NONE),
                token=Token("lambda_function.sigil", 2, 7, TokenIdentifier.IDENTIFIER, "sum"),
                children=[
                    ASTNode(
                        type=ASTType.LAMBDA_EXPRESSION,
                        value=ASTFunctionDeclaration(
                            name="<lambda>",
                            params=[
                                ASTTypeValue(name="x", value=TokenAnnotationTypes.INT32),
                                ASTTypeValue(name="y", value=TokenAnnotationTypes.INT32),
                            ],
                            return_type=TokenAnnotationTypes.INT32,
                        ),
                        token=Token("lambda_function.sigil", 2, 13, lambda_token_type, lambda_symbol),
                        children=[
                            ASTNode(
                                type=ASTType.BINARY_EXPRESSION,
                                value=TokenOperator.PLUS,
                                token=Token(
                                    "lambda_function.sigil", 2, 48 + lambda_offset, TokenOperator.PLUS, "+"
                                ),  # Adjusted column
                                children=[
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="x",
                                        token=Token(
                                            "lambda_function.sigil",
                                            2,
                                            46 + lambda_offset,
                                            TokenIdentifier.IDENTIFIER,
                                            "x",
                                        ),  # Adjusted column
                                    ),
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="y",
                                        token=Token(
                                            "lambda_function.sigil",
                                            2,
                                            50 + lambda_offset,
                                            TokenIdentifier.IDENTIFIER,
                                            "y",
                                        ),  # Adjusted column
                                    ),
                                ],
                            ),
                        ],
                    ),
                ],
            ),
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(
                    name="main",
                    params=[],
                    return_type=TokenAnnotationTypes.NONE,
                ),
                token=Token("lambda_function.sigil", 4, 1, TokenKeyword.FN, "fn"),
                children=[
                    ASTNode(
                        type=ASTType.CONSTANT_DECLARATION,
                        value=ASTDeclaration(name="total", var_type=TokenAnnotationTypes.NONE),
                        token=Token("lambda_function.sigil", 5, 11, TokenIdentifier.IDENTIFIER, "total"),
                        children=[
                            ASTNode(
                                type=ASTType.CALL_EXPRESSION,
                                value="sum",
                                token=Token("lambda_function.sigil", 5, 19, TokenIdentifier.IDENTIFIER, "sum"),
                                children=[
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="2",
                                        token=Token("lambda_function.sigil", 5, 23, TokenLiteral.INTEGER, "2"),
                                    ),
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="2",
                                        token=Token("lambda_function.sigil", 5, 26, TokenLiteral.INTEGER, "2"),
                                    ),
                                ],
                            ),
                        ],
                    ),
                ],
            ),
        ],
    }
    assert ast == expected_ast

from textwrap import dedent

from src.lexer import (
    Lexer,
    Token,
    TokenAnnotationTypes,
    TokenIdentifier,
    TokenKeyword,
    TokenLiteral,
    TokenOperator,
)
from src.parser import ASTDeclaration, ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue, Parser


def test_parser_simple_declaration_expression():
    code = "let x = 42".strip()

    lexer = Lexer(filename="simple_declaration.sigil", lines=[code])
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.VARIABLE_DECLARATION,
                value=ASTDeclaration(name="x", var_type=TokenAnnotationTypes.INT32),
                children=[
                    ASTNode(
                        type=ASTType.INTEGER_LITERAL,
                        value="42",
                        token=Token(
                            filename="simple_declaration.sigil", line=1, column=9, type=TokenLiteral.INTEGER, value="42"
                        ),
                    ),
                ],
                token=Token(
                    filename="simple_declaration.sigil", line=1, column=5, type=TokenIdentifier.IDENTIFIER, value="x"
                ),
            ),
        ],
    }

    assert ast == expected_ast


def test_parser_multiple_statements():
    code = dedent(
        """\
        let x = 10
        let y = 20
        let z = x + y
        """
    )

    lexer = Lexer(filename="multiple_statements.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.VARIABLE_DECLARATION,
                value=ASTDeclaration(name="x", var_type=TokenAnnotationTypes.INT32),
                children=[
                    ASTNode(
                        type=ASTType.INTEGER_LITERAL,
                        value="10",
                        token=Token(
                            filename="multiple_statements.sigil",
                            line=1,
                            column=9,
                            type=TokenLiteral.INTEGER,
                            value="10",
                        ),
                    ),
                ],
                token=Token(
                    filename="multiple_statements.sigil",
                    line=1,
                    column=5,
                    type=TokenIdentifier.IDENTIFIER,
                    value="x",
                ),
            ),
            ASTNode(
                type=ASTType.VARIABLE_DECLARATION,
                value=ASTDeclaration(name="y", var_type=TokenAnnotationTypes.INT32),
                children=[
                    ASTNode(
                        type=ASTType.INTEGER_LITERAL,
                        value="20",
                        token=Token(
                            filename="multiple_statements.sigil",
                            line=2,
                            column=9,
                            type=TokenLiteral.INTEGER,
                            value="20",
                        ),
                    ),
                ],
                token=Token(
                    filename="multiple_statements.sigil",
                    line=2,
                    column=5,
                    type=TokenIdentifier.IDENTIFIER,
                    value="y",
                ),
            ),
            ASTNode(
                type=ASTType.VARIABLE_DECLARATION,
                value=ASTDeclaration(name="z", var_type=TokenAnnotationTypes.NONE),
                children=[
                    ASTNode(
                        type=ASTType.BINARY_EXPRESSION,
                        children=[
                            ASTNode(
                                type=ASTType.IDENTIFIER,
                                value="x",
                                token=Token(
                                    filename="multiple_statements.sigil",
                                    line=3,
                                    column=9,
                                    type=TokenIdentifier.IDENTIFIER,
                                    value="x",
                                ),
                            ),
                            ASTNode(
                                type=ASTType.IDENTIFIER,
                                value="y",
                                token=Token(
                                    filename="multiple_statements.sigil",
                                    line=3,
                                    column=13,
                                    type=TokenIdentifier.IDENTIFIER,
                                    value="y",
                                ),
                            ),
                        ],
                        value=TokenOperator.PLUS,
                        token=Token(
                            filename="multiple_statements.sigil",
                            line=3,
                            column=11,
                            type=TokenOperator.PLUS,
                            value="+",
                        ),
                    ),
                ],
                token=Token(
                    filename="multiple_statements.sigil",
                    line=3,
                    column=5,
                    type=TokenIdentifier.IDENTIFIER,
                    value="z",
                ),
            ),
        ],
    }
    assert ast == expected_ast


def test_parser_multiple_statements_with_parentheses():
    code = dedent(
        """\
        let x = (10 + 5) * 2
        let y = x / 3 - 4
        """
    )

    lexer = Lexer(filename="multiple_statements_parentheses.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.VARIABLE_DECLARATION,
                value=ASTDeclaration(name="x", var_type=TokenAnnotationTypes.NONE),
                children=[
                    ASTNode(
                        type=ASTType.BINARY_EXPRESSION,
                        value=TokenOperator.MULTIPLY,
                        children=[
                            ASTNode(
                                type=ASTType.BINARY_EXPRESSION,
                                value=TokenOperator.PLUS,
                                children=[
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="10",
                                        token=Token(
                                            filename="multiple_statements_parentheses.sigil",
                                            line=1,
                                            column=10,
                                            type=TokenLiteral.INTEGER,
                                            value="10",
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="5",
                                        token=Token(
                                            filename="multiple_statements_parentheses.sigil",
                                            line=1,
                                            column=15,
                                            type=TokenLiteral.INTEGER,
                                            value="5",
                                        ),
                                    ),
                                ],
                                token=Token(
                                    filename="multiple_statements_parentheses.sigil",
                                    line=1,
                                    column=13,
                                    type=TokenOperator.PLUS,
                                    value="+",
                                ),
                            ),
                            ASTNode(
                                type=ASTType.INTEGER_LITERAL,
                                value="2",
                                token=Token(
                                    filename="multiple_statements_parentheses.sigil",
                                    line=1,
                                    column=20,
                                    type=TokenLiteral.INTEGER,
                                    value="2",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="multiple_statements_parentheses.sigil",
                            line=1,
                            column=18,
                            type=TokenOperator.MULTIPLY,
                            value="*",
                        ),
                    ),
                ],
                token=Token(
                    filename="multiple_statements_parentheses.sigil",
                    line=1,
                    column=5,
                    type=TokenIdentifier.IDENTIFIER,
                    value="x",
                ),
            ),
            ASTNode(
                type=ASTType.VARIABLE_DECLARATION,
                value=ASTDeclaration(name="y", var_type=TokenAnnotationTypes.NONE),
                children=[
                    ASTNode(
                        type=ASTType.BINARY_EXPRESSION,
                        value=TokenOperator.MINUS,
                        children=[
                            ASTNode(
                                type=ASTType.BINARY_EXPRESSION,
                                value=TokenOperator.DIVIDE,
                                children=[
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="x",
                                        token=Token(
                                            filename="multiple_statements_parentheses.sigil",
                                            line=2,
                                            column=9,
                                            type=TokenIdentifier.IDENTIFIER,
                                            value="x",
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="3",
                                        token=Token(
                                            filename="multiple_statements_parentheses.sigil",
                                            line=2,
                                            column=13,
                                            type=TokenLiteral.INTEGER,
                                            value="3",
                                        ),
                                    ),
                                ],
                                token=Token(
                                    filename="multiple_statements_parentheses.sigil",
                                    line=2,
                                    column=11,
                                    type=TokenOperator.DIVIDE,
                                    value="/",
                                ),
                            ),
                            ASTNode(
                                type=ASTType.INTEGER_LITERAL,
                                value="4",
                                token=Token(
                                    filename="multiple_statements_parentheses.sigil",
                                    line=2,
                                    column=17,
                                    type=TokenLiteral.INTEGER,
                                    value="4",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="multiple_statements_parentheses.sigil",
                            line=2,
                            column=15,
                            type=TokenOperator.MINUS,
                            value="-",
                        ),
                    ),
                ],
                token=Token(
                    filename="multiple_statements_parentheses.sigil",
                    line=2,
                    column=5,
                    type=TokenIdentifier.IDENTIFIER,
                    value="y",
                ),
            ),
        ],
    }
    assert ast == expected_ast


def test_parser_complex_statements_with_parentheses():
    code = dedent(
        """\
        let result = (5 + 3) * (10 - 2) / 4
        let final = result + (result * 2) - 1
        """
    )

    lexer = Lexer(filename="complex_statements_parentheses.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.VARIABLE_DECLARATION,
                value=ASTDeclaration(name="result", var_type=TokenAnnotationTypes.NONE),
                children=[
                    ASTNode(
                        type=ASTType.BINARY_EXPRESSION,
                        value=TokenOperator.DIVIDE,
                        children=[
                            ASTNode(
                                type=ASTType.BINARY_EXPRESSION,
                                value=TokenOperator.MULTIPLY,
                                children=[
                                    ASTNode(
                                        type=ASTType.BINARY_EXPRESSION,
                                        value=TokenOperator.PLUS,
                                        children=[
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="5",
                                                token=Token(
                                                    filename="complex_statements_parentheses.sigil",
                                                    line=1,
                                                    column=15,
                                                    type=TokenLiteral.INTEGER,
                                                    value="5",
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="3",
                                                token=Token(
                                                    filename="complex_statements_parentheses.sigil",
                                                    line=1,
                                                    column=19,
                                                    type=TokenLiteral.INTEGER,
                                                    value="3",
                                                ),
                                            ),
                                        ],
                                        token=Token(
                                            filename="complex_statements_parentheses.sigil",
                                            line=1,
                                            column=17,
                                            type=TokenOperator.PLUS,
                                            value="+",
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.BINARY_EXPRESSION,
                                        value=TokenOperator.MINUS,
                                        children=[
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="10",
                                                token=Token(
                                                    filename="complex_statements_parentheses.sigil",
                                                    line=1,
                                                    column=25,
                                                    type=TokenLiteral.INTEGER,
                                                    value="10",
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="2",
                                                token=Token(
                                                    filename="complex_statements_parentheses.sigil",
                                                    line=1,
                                                    column=30,
                                                    type=TokenLiteral.INTEGER,
                                                    value="2",
                                                ),
                                            ),
                                        ],
                                        token=Token(
                                            filename="complex_statements_parentheses.sigil",
                                            line=1,
                                            column=28,
                                            type=TokenOperator.MINUS,
                                            value="-",
                                        ),
                                    ),
                                ],
                                token=Token(
                                    filename="complex_statements_parentheses.sigil",
                                    line=1,
                                    column=22,
                                    type=TokenOperator.MULTIPLY,
                                    value="*",
                                ),
                            ),
                            ASTNode(
                                type=ASTType.INTEGER_LITERAL,
                                value="4",
                                token=Token(
                                    filename="complex_statements_parentheses.sigil",
                                    line=1,
                                    column=35,
                                    type=TokenLiteral.INTEGER,
                                    value="4",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="complex_statements_parentheses.sigil",
                            line=1,
                            column=33,
                            type=TokenOperator.DIVIDE,
                            value="/",
                        ),
                    ),
                ],
                token=Token(
                    filename="complex_statements_parentheses.sigil",
                    line=1,
                    column=5,
                    type=TokenIdentifier.IDENTIFIER,
                    value="result",
                ),
            ),
            ASTNode(
                type=ASTType.VARIABLE_DECLARATION,
                value=ASTDeclaration(name="final", var_type=TokenAnnotationTypes.NONE),
                children=[
                    ASTNode(
                        type=ASTType.BINARY_EXPRESSION,
                        value=TokenOperator.MINUS,
                        children=[
                            ASTNode(
                                type=ASTType.BINARY_EXPRESSION,
                                value=TokenOperator.PLUS,
                                children=[
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="result",
                                        token=Token(
                                            filename="complex_statements_parentheses.sigil",
                                            line=2,
                                            column=13,
                                            type=TokenIdentifier.IDENTIFIER,
                                            value="result",
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.BINARY_EXPRESSION,
                                        value=TokenOperator.MULTIPLY,
                                        children=[
                                            ASTNode(
                                                type=ASTType.IDENTIFIER,
                                                value="result",
                                                token=Token(
                                                    filename="complex_statements_parentheses.sigil",
                                                    line=2,
                                                    column=23,
                                                    type=TokenIdentifier.IDENTIFIER,
                                                    value="result",
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="2",
                                                token=Token(
                                                    filename="complex_statements_parentheses.sigil",
                                                    line=2,
                                                    column=32,
                                                    type=TokenLiteral.INTEGER,
                                                    value="2",
                                                ),
                                            ),
                                        ],
                                        token=Token(
                                            filename="complex_statements_parentheses.sigil",
                                            line=2,
                                            column=30,
                                            type=TokenOperator.MULTIPLY,
                                            value="*",
                                        ),
                                    ),
                                ],
                                token=Token(
                                    filename="complex_statements_parentheses.sigil",
                                    line=2,
                                    column=20,
                                    type=TokenOperator.PLUS,
                                    value="+",
                                ),
                            ),
                            ASTNode(
                                type=ASTType.INTEGER_LITERAL,
                                value="1",
                                token=Token(
                                    filename="complex_statements_parentheses.sigil",
                                    line=2,
                                    column=37,
                                    type=TokenLiteral.INTEGER,
                                    value="1",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="complex_statements_parentheses.sigil",
                            line=2,
                            column=35,
                            type=TokenOperator.MINUS,
                            value="-",
                        ),
                    ),
                ],
                token=Token(
                    filename="complex_statements_parentheses.sigil",
                    line=2,
                    column=5,
                    type=TokenIdentifier.IDENTIFIER,
                    value="final",
                ),
            ),
        ],
    }
    assert ast == expected_ast


def test_parser_main_and_complex_numbers():
    code = dedent(
        """\
        fn main() -> None:
            let x: complex = 10 + 2i
            let y: complex = 2 - 5i
            let sum: complex = x + y
            const total = 12 - 3i
            if sum == total:
                print('Equal')
        """
    )

    lexer = Lexer(filename="main_and_complex_numbers.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(name="main", params=[], return_type=TokenAnnotationTypes.NONE),
                children=[
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="x", var_type=TokenAnnotationTypes.COMPLEX),
                        children=[
                            ASTNode(
                                type=ASTType.BINARY_EXPRESSION,
                                value=TokenOperator.PLUS,
                                children=[
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="10",
                                        token=Token(
                                            filename="main_and_complex_numbers.sigil",
                                            line=2,
                                            column=22,
                                            type=TokenLiteral.INTEGER,
                                            value="10",
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.COMPLEX_LITERAL,
                                        value="2i",
                                        token=Token(
                                            filename="main_and_complex_numbers.sigil",
                                            line=2,
                                            column=27,
                                            type=TokenLiteral.COMPLEX,
                                            value="2i",
                                        ),
                                    ),
                                ],
                                token=Token(
                                    filename="main_and_complex_numbers.sigil",
                                    line=2,
                                    column=25,
                                    type=TokenOperator.PLUS,
                                    value="+",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="main_and_complex_numbers.sigil",
                            line=2,
                            column=9,
                            type=TokenIdentifier.IDENTIFIER,
                            value="x",
                        ),
                    ),
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="y", var_type=TokenAnnotationTypes.COMPLEX),
                        children=[
                            ASTNode(
                                type=ASTType.BINARY_EXPRESSION,
                                value=TokenOperator.MINUS,
                                children=[
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="2",
                                        token=Token(
                                            filename="main_and_complex_numbers.sigil",
                                            line=3,
                                            column=22,
                                            type=TokenLiteral.INTEGER,
                                            value="2",
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.COMPLEX_LITERAL,
                                        value="5i",
                                        token=Token(
                                            filename="main_and_complex_numbers.sigil",
                                            line=3,
                                            column=26,
                                            type=TokenLiteral.COMPLEX,
                                            value="5i",
                                        ),
                                    ),
                                ],
                                token=Token(
                                    filename="main_and_complex_numbers.sigil",
                                    line=3,
                                    column=24,
                                    type=TokenOperator.MINUS,
                                    value="-",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="main_and_complex_numbers.sigil",
                            line=3,
                            column=9,
                            type=TokenIdentifier.IDENTIFIER,
                            value="y",
                        ),
                    ),
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="sum", var_type=TokenAnnotationTypes.COMPLEX),
                        children=[
                            ASTNode(
                                type=ASTType.BINARY_EXPRESSION,
                                value=TokenOperator.PLUS,
                                children=[
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="x",
                                        token=Token(
                                            filename="main_and_complex_numbers.sigil",
                                            line=4,
                                            column=24,
                                            type=TokenIdentifier.IDENTIFIER,
                                            value="x",
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="y",
                                        token=Token(
                                            filename="main_and_complex_numbers.sigil",
                                            line=4,
                                            column=28,
                                            type=TokenIdentifier.IDENTIFIER,
                                            value="y",
                                        ),
                                    ),
                                ],
                                token=Token(
                                    filename="main_and_complex_numbers.sigil",
                                    line=4,
                                    column=26,
                                    type=TokenOperator.PLUS,
                                    value="+",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="main_and_complex_numbers.sigil",
                            line=4,
                            column=9,
                            type=TokenIdentifier.IDENTIFIER,
                            value="sum",
                        ),
                    ),
                    ASTNode(
                        type=ASTType.CONSTANT_DECLARATION,
                        value=ASTDeclaration(name="total", var_type=TokenAnnotationTypes.NONE),
                        children=[
                            ASTNode(
                                type=ASTType.BINARY_EXPRESSION,
                                value=TokenOperator.MINUS,
                                children=[
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="12",
                                        token=Token(
                                            filename="main_and_complex_numbers.sigil",
                                            line=5,
                                            column=19,
                                            type=TokenLiteral.INTEGER,
                                            value="12",
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.COMPLEX_LITERAL,
                                        value="3i",
                                        token=Token(
                                            filename="main_and_complex_numbers.sigil",
                                            line=5,
                                            column=24,
                                            type=TokenLiteral.COMPLEX,
                                            value="3i",
                                        ),
                                    ),
                                ],
                                token=Token(
                                    filename="main_and_complex_numbers.sigil",
                                    line=5,
                                    column=22,
                                    type=TokenOperator.MINUS,
                                    value="-",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="main_and_complex_numbers.sigil",
                            line=5,
                            column=11,
                            type=TokenIdentifier.IDENTIFIER,
                            value="total",
                        ),
                    ),
                    ASTNode(
                        type=ASTType.CONDITIONAL_STATEMENT,
                        value=None,
                        children=[
                            ASTNode(
                                type=ASTType.IF_STATEMENT,
                                value=ASTNode(
                                    type=ASTType.LOGICAL_EXPRESSION,
                                    value=TokenOperator.EQUAL_EQUAL,
                                    children=[
                                        ASTNode(
                                            type=ASTType.IDENTIFIER,
                                            value="sum",
                                            token=Token(
                                                filename="main_and_complex_numbers.sigil",
                                                line=6,
                                                column=8,
                                                type=TokenIdentifier.IDENTIFIER,
                                                value="sum",
                                            ),
                                        ),
                                        ASTNode(
                                            type=ASTType.IDENTIFIER,
                                            value="total",
                                            token=Token(
                                                filename="main_and_complex_numbers.sigil",
                                                line=6,
                                                column=15,
                                                type=TokenIdentifier.IDENTIFIER,
                                                value="total",
                                            ),
                                        ),
                                    ],
                                    token=Token(
                                        filename="main_and_complex_numbers.sigil",
                                        line=6,
                                        column=12,
                                        type=TokenOperator.EQUAL_EQUAL,
                                        value="==",
                                    ),
                                ),
                                children=[
                                    ASTNode(
                                        type=ASTType.CALL_EXPRESSION,
                                        value="print",
                                        children=[
                                            ASTNode(
                                                type=ASTType.STRING_LITERAL,
                                                value="Equal",
                                                token=Token(
                                                    filename="main_and_complex_numbers.sigil",
                                                    line=7,
                                                    column=15,
                                                    type=TokenLiteral.STRING,
                                                    value="Equal",
                                                ),
                                            ),
                                        ],
                                        token=Token(
                                            filename="main_and_complex_numbers.sigil",
                                            line=7,
                                            column=9,
                                            type=TokenIdentifier.IDENTIFIER,
                                            value="print",
                                        ),
                                    ),
                                ],
                                token=Token(
                                    filename="main_and_complex_numbers.sigil",
                                    line=6,
                                    column=5,
                                    type=TokenKeyword.IF,
                                    value="if",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="main_and_complex_numbers.sigil",
                            line=6,
                            column=5,
                            type=TokenKeyword.IF,
                            value="if",
                        ),
                    ),
                ],
                token=Token(
                    filename="main_and_complex_numbers.sigil", line=1, column=1, type=TokenKeyword.FN, value="fn"
                ),
            ),
        ],
    }
    assert ast == expected_ast


def test_parser_if_with_more_logical_checks():
    code = dedent(
        """\
        fn main() -> None:
            let x: string = 'a'
            let y: int32 = 2
            let z: bool = true
            if x == 'a' and y != 3 or z:
                print('Equal')
        """
    )

    lexer = Lexer(filename="if_with_more_logical_checks.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(name="main", params=[], return_type=TokenAnnotationTypes.NONE),
                children=[
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="x", var_type=TokenAnnotationTypes.STRING),
                        children=[
                            ASTNode(
                                type=ASTType.STRING_LITERAL,
                                value="a",
                                token=Token(
                                    filename="if_with_more_logical_checks.sigil",
                                    line=2,
                                    column=21,
                                    type=TokenLiteral.STRING,
                                    value="a",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="if_with_more_logical_checks.sigil",
                            line=2,
                            column=9,
                            type=TokenIdentifier.IDENTIFIER,
                            value="x",
                        ),
                    ),
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="y", var_type=TokenAnnotationTypes.INT32),
                        children=[
                            ASTNode(
                                type=ASTType.INTEGER_LITERAL,
                                value="2",
                                token=Token(
                                    filename="if_with_more_logical_checks.sigil",
                                    line=3,
                                    column=20,
                                    type=TokenLiteral.INTEGER,
                                    value="2",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="if_with_more_logical_checks.sigil",
                            line=3,
                            column=9,
                            type=TokenIdentifier.IDENTIFIER,
                            value="y",
                        ),
                    ),
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="z", var_type=TokenAnnotationTypes.BOOL),
                        children=[
                            ASTNode(
                                type=ASTType.BOOLEAN_LITERAL,
                                value="true",
                                token=Token(
                                    filename="if_with_more_logical_checks.sigil",
                                    line=4,
                                    column=19,
                                    type=TokenLiteral.BOOLEAN,
                                    value="true",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="if_with_more_logical_checks.sigil",
                            line=4,
                            column=9,
                            type=TokenIdentifier.IDENTIFIER,
                            value="z",
                        ),
                    ),
                    ASTNode(
                        type=ASTType.CONDITIONAL_STATEMENT,
                        value=None,
                        children=[
                            ASTNode(
                                type=ASTType.IF_STATEMENT,
                                value=ASTNode(
                                    type=ASTType.LOGICAL_EXPRESSION,
                                    value=TokenKeyword.OR,
                                    children=[
                                        ASTNode(
                                            type=ASTType.LOGICAL_EXPRESSION,
                                            value=TokenKeyword.AND,
                                            children=[
                                                ASTNode(
                                                    type=ASTType.LOGICAL_EXPRESSION,
                                                    value=TokenOperator.EQUAL_EQUAL,
                                                    children=[
                                                        ASTNode(
                                                            type=ASTType.IDENTIFIER,
                                                            value="x",
                                                            token=Token(
                                                                filename="if_with_more_logical_checks.sigil",
                                                                line=5,
                                                                column=8,
                                                                type=TokenIdentifier.IDENTIFIER,
                                                                value="x",
                                                            ),
                                                        ),
                                                        ASTNode(
                                                            type=ASTType.STRING_LITERAL,
                                                            value="a",
                                                            token=Token(
                                                                filename="if_with_more_logical_checks.sigil",
                                                                line=5,
                                                                column=13,
                                                                type=TokenLiteral.STRING,
                                                                value="a",
                                                            ),
                                                        ),
                                                    ],
                                                    token=Token(
                                                        filename="if_with_more_logical_checks.sigil",
                                                        line=5,
                                                        column=10,
                                                        type=TokenOperator.EQUAL_EQUAL,
                                                        value="==",
                                                    ),
                                                ),
                                                ASTNode(
                                                    type=ASTType.LOGICAL_EXPRESSION,
                                                    value=TokenOperator.NOT_EQUAL,
                                                    children=[
                                                        ASTNode(
                                                            type=ASTType.IDENTIFIER,
                                                            value="y",
                                                            token=Token(
                                                                filename="if_with_more_logical_checks.sigil",
                                                                line=5,
                                                                column=21,
                                                                type=TokenIdentifier.IDENTIFIER,
                                                                value="y",
                                                            ),
                                                        ),
                                                        ASTNode(
                                                            type=ASTType.INTEGER_LITERAL,
                                                            value="3",
                                                            token=Token(
                                                                filename="if_with_more_logical_checks.sigil",
                                                                line=5,
                                                                column=26,
                                                                type=TokenLiteral.INTEGER,
                                                                value="3",
                                                            ),
                                                        ),
                                                    ],
                                                    token=Token(
                                                        filename="if_with_more_logical_checks.sigil",
                                                        line=5,
                                                        column=23,
                                                        type=TokenOperator.NOT_EQUAL,
                                                        value="!=",
                                                    ),
                                                ),
                                            ],
                                            token=Token(
                                                filename="if_with_more_logical_checks.sigil",
                                                line=5,
                                                column=17,
                                                type=TokenKeyword.AND,
                                                value="and",
                                            ),
                                        ),
                                        ASTNode(
                                            type=ASTType.IDENTIFIER,
                                            value="z",
                                            token=Token(
                                                filename="if_with_more_logical_checks.sigil",
                                                line=5,
                                                column=31,
                                                type=TokenIdentifier.IDENTIFIER,
                                                value="z",
                                            ),
                                        ),
                                    ],
                                    token=Token(
                                        filename="if_with_more_logical_checks.sigil",
                                        line=5,
                                        column=28,
                                        type=TokenKeyword.OR,
                                        value="or",
                                    ),
                                ),
                                children=[
                                    ASTNode(
                                        type=ASTType.CALL_EXPRESSION,
                                        value="print",
                                        children=[
                                            ASTNode(
                                                type=ASTType.STRING_LITERAL,
                                                value="Equal",
                                                token=Token(
                                                    filename="if_with_more_logical_checks.sigil",
                                                    line=6,
                                                    column=15,
                                                    type=TokenLiteral.STRING,
                                                    value="Equal",
                                                ),
                                            ),
                                        ],
                                        token=Token(
                                            filename="if_with_more_logical_checks.sigil",
                                            line=6,
                                            column=9,
                                            type=TokenIdentifier.IDENTIFIER,
                                            value="print",
                                        ),
                                    ),
                                ],
                                token=Token(
                                    filename="if_with_more_logical_checks.sigil",
                                    line=5,
                                    column=5,
                                    type=TokenKeyword.IF,
                                    value="if",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="if_with_more_logical_checks.sigil",
                            line=5,
                            column=5,
                            type=TokenKeyword.IF,
                            value="if",
                        ),
                    ),
                ],
                token=Token(
                    filename="if_with_more_logical_checks.sigil", line=1, column=1, type=TokenKeyword.FN, value="fn"
                ),
            ),
        ],
    }
    assert ast == expected_ast


def test_parser_function_call():
    code = dedent(
        """\
        fn main() -> None:
            let result = add(5, 10)
            print(result)
        """
    )

    lexer = Lexer(filename="function_call.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(name="main", params=[], return_type=TokenAnnotationTypes.NONE),
                children=[
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="result", var_type=TokenAnnotationTypes.NONE),
                        children=[
                            ASTNode(
                                type=ASTType.CALL_EXPRESSION,
                                value="add",
                                children=[
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="5",
                                        token=Token(
                                            filename="function_call.sigil",
                                            line=2,
                                            column=22,
                                            type=TokenLiteral.INTEGER,
                                            value="5",
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="10",
                                        token=Token(
                                            filename="function_call.sigil",
                                            line=2,
                                            column=25,
                                            type=TokenLiteral.INTEGER,
                                            value="10",
                                        ),
                                    ),
                                ],
                                token=Token(
                                    filename="function_call.sigil",
                                    line=2,
                                    column=18,
                                    type=TokenIdentifier.IDENTIFIER,
                                    value="add",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="function_call.sigil",
                            line=2,
                            column=9,
                            type=TokenIdentifier.IDENTIFIER,
                            value="result",
                        ),
                    ),
                    ASTNode(
                        type=ASTType.CALL_EXPRESSION,
                        value="print",
                        children=[
                            ASTNode(
                                type=ASTType.IDENTIFIER,
                                value="result",
                                token=Token(
                                    filename="function_call.sigil",
                                    line=3,
                                    column=11,
                                    type=TokenIdentifier.IDENTIFIER,
                                    value="result",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="function_call.sigil",
                            line=3,
                            column=5,
                            type=TokenIdentifier.IDENTIFIER,
                            value="print",
                        ),
                    ),
                ],
                token=Token(
                    filename="function_call.sigil",
                    line=1,
                    column=1,
                    type=TokenKeyword.FN,
                    value="fn",
                ),
            ),
        ],
    }
    assert ast == expected_ast


def test_parser_function_call_no_args():
    code = dedent(
        """\
        fn main() -> None:
            greet()
        """
    )

    lexer = Lexer(filename="function_call_no_args.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(name="main", params=[], return_type=TokenAnnotationTypes.NONE),
                children=[
                    ASTNode(
                        type=ASTType.CALL_EXPRESSION,
                        value="greet",
                        children=[],
                        token=Token(
                            filename="function_call_no_args.sigil",
                            line=2,
                            column=5,
                            type=TokenIdentifier.IDENTIFIER,
                            value="greet",
                        ),
                    ),
                ],
                token=Token(
                    filename="function_call_no_args.sigil",
                    line=1,
                    column=1,
                    type=TokenKeyword.FN,
                    value="fn",
                ),
            ),
        ],
    }
    assert ast == expected_ast


def test_parser_function_call_nested():
    code = dedent(
        """\
        fn main() -> None:
            let result = multiply(add(2, 3), 4)
            print(result)
        """
    )

    lexer = Lexer(filename="function_call_nested.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(name="main", params=[], return_type=TokenAnnotationTypes.NONE),
                children=[
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="result", var_type=TokenAnnotationTypes.NONE),
                        children=[
                            ASTNode(
                                type=ASTType.CALL_EXPRESSION,
                                value="multiply",
                                children=[
                                    ASTNode(
                                        type=ASTType.CALL_EXPRESSION,
                                        value="add",
                                        children=[
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="2",
                                                token=Token(
                                                    filename="function_call_nested.sigil",
                                                    line=2,
                                                    column=31,
                                                    type=TokenLiteral.INTEGER,
                                                    value="2",
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="3",
                                                token=Token(
                                                    filename="function_call_nested.sigil",
                                                    line=2,
                                                    column=34,
                                                    type=TokenLiteral.INTEGER,
                                                    value="3",
                                                ),
                                            ),
                                        ],
                                        token=Token(
                                            filename="function_call_nested.sigil",
                                            line=2,
                                            column=27,
                                            type=TokenIdentifier.IDENTIFIER,
                                            value="add",
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="4",
                                        token=Token(
                                            filename="function_call_nested.sigil",
                                            line=2,
                                            column=38,
                                            type=TokenLiteral.INTEGER,
                                            value="4",
                                        ),
                                    ),
                                ],
                                token=Token(
                                    filename="function_call_nested.sigil",
                                    line=2,
                                    column=18,
                                    type=TokenIdentifier.IDENTIFIER,
                                    value="multiply",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="function_call_nested.sigil",
                            line=2,
                            column=9,
                            type=TokenIdentifier.IDENTIFIER,
                            value="result",
                        ),
                    ),
                    ASTNode(
                        type=ASTType.CALL_EXPRESSION,
                        value="print",
                        children=[
                            ASTNode(
                                type=ASTType.IDENTIFIER,
                                value="result",
                                token=Token(
                                    filename="function_call_nested.sigil",
                                    line=3,
                                    column=11,
                                    type=TokenIdentifier.IDENTIFIER,
                                    value="result",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="function_call_nested.sigil",
                            line=3,
                            column=5,
                            type=TokenIdentifier.IDENTIFIER,
                            value="print",
                        ),
                    ),
                ],
                token=Token(
                    filename="function_call_nested.sigil",
                    line=1,
                    column=1,
                    type=TokenKeyword.FN,
                    value="fn",
                ),
            ),
        ],
    }
    assert ast == expected_ast


def test_parser_function_call_with_expression_args():
    code = dedent(
        """\
        fn main() -> None:
            let result = add(5 * 2, 10 - 3)
            print(result)
        """
    )

    lexer = Lexer(filename="function_call_with_expression_args.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(name="main", params=[], return_type=TokenAnnotationTypes.NONE),
                children=[
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="result", var_type=TokenAnnotationTypes.NONE),
                        children=[
                            ASTNode(
                                type=ASTType.CALL_EXPRESSION,
                                value="add",
                                children=[
                                    ASTNode(
                                        type=ASTType.BINARY_EXPRESSION,
                                        value=TokenOperator.MULTIPLY,
                                        children=[
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="5",
                                                token=Token(
                                                    filename="function_call_with_expression_args.sigil",
                                                    line=2,
                                                    column=22,
                                                    type=TokenLiteral.INTEGER,
                                                    value="5",
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="2",
                                                token=Token(
                                                    filename="function_call_with_expression_args.sigil",
                                                    line=2,
                                                    column=26,
                                                    type=TokenLiteral.INTEGER,
                                                    value="2",
                                                ),
                                            ),
                                        ],
                                        token=Token(
                                            filename="function_call_with_expression_args.sigil",
                                            line=2,
                                            column=24,
                                            type=TokenOperator.MULTIPLY,
                                            value="*",
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.BINARY_EXPRESSION,
                                        value=TokenOperator.MINUS,
                                        children=[
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="10",
                                                token=Token(
                                                    filename="function_call_with_expression_args.sigil",
                                                    line=2,
                                                    column=29,
                                                    type=TokenLiteral.INTEGER,
                                                    value="10",
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="3",
                                                token=Token(
                                                    filename="function_call_with_expression_args.sigil",
                                                    line=2,
                                                    column=34,
                                                    type=TokenLiteral.INTEGER,
                                                    value="3",
                                                ),
                                            ),
                                        ],
                                        token=Token(
                                            filename="function_call_with_expression_args.sigil",
                                            line=2,
                                            column=32,
                                            type=TokenOperator.MINUS,
                                            value="-",
                                        ),
                                    ),
                                ],
                                token=Token(
                                    filename="function_call_with_expression_args.sigil",
                                    line=2,
                                    column=18,
                                    type=TokenIdentifier.IDENTIFIER,
                                    value="add",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="function_call_with_expression_args.sigil",
                            line=2,
                            column=9,
                            type=TokenIdentifier.IDENTIFIER,
                            value="result",
                        ),
                    ),
                    ASTNode(
                        type=ASTType.CALL_EXPRESSION,
                        value="print",
                        children=[
                            ASTNode(
                                type=ASTType.IDENTIFIER,
                                value="result",
                                token=Token(
                                    filename="function_call_with_expression_args.sigil",
                                    line=3,
                                    column=11,
                                    type=TokenIdentifier.IDENTIFIER,
                                    value="result",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="function_call_with_expression_args.sigil",
                            line=3,
                            column=5,
                            type=TokenIdentifier.IDENTIFIER,
                            value="print",
                        ),
                    ),
                ],
                token=Token(
                    filename="function_call_with_expression_args.sigil",
                    line=1,
                    column=1,
                    type=TokenKeyword.FN,
                    value="fn",
                ),
            ),
        ],
    }
    assert ast == expected_ast


def test_parser_create_multiple_functions():
    code = dedent(
        """\
        fn add(a: int32, b: int32) -> int32:
            return a + b
        
        fn main() -> None:
            let result = add(5, 10)
            print(result)
        """
    )

    lexer = Lexer(filename="create_multiple_functions.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.FUNCTION_DECLARATION,
                value=ASTFunctionDeclaration(
                    name="add",
                    params=[
                        ASTTypeValue(name="a", value=TokenAnnotationTypes.INT32),
                        ASTTypeValue(name="b", value=TokenAnnotationTypes.INT32),
                    ],
                    return_type=TokenAnnotationTypes.INT32,
                ),
                children=[
                    ASTNode(
                        type=ASTType.RETURN_STATEMENT,
                        value=TokenKeyword.RETURN,
                        children=[
                            ASTNode(
                                type=ASTType.BINARY_EXPRESSION,
                                value=TokenOperator.PLUS,
                                children=[
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="a",
                                        token=Token(
                                            filename="create_multiple_functions.sigil",
                                            line=2,
                                            column=12,
                                            type=TokenIdentifier.IDENTIFIER,
                                            value="a",
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="b",
                                        token=Token(
                                            filename="create_multiple_functions.sigil",
                                            line=2,
                                            column=16,
                                            type=TokenIdentifier.IDENTIFIER,
                                            value="b",
                                        ),
                                    ),
                                ],
                                token=Token(
                                    filename="create_multiple_functions.sigil",
                                    line=2,
                                    column=14,
                                    type=TokenOperator.PLUS,
                                    value="+",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="create_multiple_functions.sigil",
                            line=2,
                            column=5,
                            type=TokenKeyword.RETURN,
                            value="return",
                        ),
                    ),
                ],
                token=Token(
                    filename="create_multiple_functions.sigil",
                    line=1,
                    column=1,
                    type=TokenKeyword.FN,
                    value="fn",
                ),
            ),
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(name="main", params=[], return_type=TokenAnnotationTypes.NONE),
                children=[
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="result", var_type=TokenAnnotationTypes.NONE),
                        children=[
                            ASTNode(
                                type=ASTType.CALL_EXPRESSION,
                                value="add",
                                children=[
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="5",
                                        token=Token(
                                            filename="create_multiple_functions.sigil",
                                            line=5,
                                            column=22,
                                            type=TokenLiteral.INTEGER,
                                            value="5",
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="10",
                                        token=Token(
                                            filename="create_multiple_functions.sigil",
                                            line=5,
                                            column=25,
                                            type=TokenLiteral.INTEGER,
                                            value="10",
                                        ),
                                    ),
                                ],
                                token=Token(
                                    filename="create_multiple_functions.sigil",
                                    line=5,
                                    column=18,
                                    type=TokenIdentifier.IDENTIFIER,
                                    value="add",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="create_multiple_functions.sigil",
                            line=5,
                            column=9,
                            type=TokenIdentifier.IDENTIFIER,
                            value="result",
                        ),
                    ),
                    ASTNode(
                        type=ASTType.CALL_EXPRESSION,
                        value="print",
                        children=[
                            ASTNode(
                                type=ASTType.IDENTIFIER,
                                value="result",
                                token=Token(
                                    filename="create_multiple_functions.sigil",
                                    line=6,
                                    column=11,
                                    type=TokenIdentifier.IDENTIFIER,
                                    value="result",
                                ),
                            ),
                        ],
                        token=Token(
                            filename="create_multiple_functions.sigil",
                            line=6,
                            column=5,
                            type=TokenIdentifier.IDENTIFIER,
                            value="print",
                        ),
                    ),
                ],
                token=Token(
                    filename="create_multiple_functions.sigil",
                    line=4,
                    column=1,
                    type=TokenKeyword.FN,
                    value="fn",
                ),
            ),
        ],
    }
    assert ast == expected_ast

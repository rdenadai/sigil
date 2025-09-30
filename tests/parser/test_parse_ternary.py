from textwrap import dedent

from src.lexer import (
    Lexer,
    Token,
    TokenAnnotationTypes,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenLiteral,
    TokenOperator,
)
from src.parser import ASTDeclaration, ASTFunctionDeclaration, ASTNode, ASTType, Parser


def test_parse_simple_ternary():
    code = dedent(
        """
        fn main() -> none:
            let a: int32 = 3
            let total: int32 = a ? a <= 3 : 10
        """
    )

    lexer = Lexer(filename="simple_ternary.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.NEWLINE,
                token=Token("simple_ternary.sigil", 1, 1, TokenIndentation.NEWLINE, "\n"),
            ),
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(
                    name=TokenKeyword.MAIN,
                    params=[],
                    return_type=TokenAnnotationTypes.NONE,
                ),
                children=[
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_ternary.sigil", 2, 17, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.INDENT,
                        token=Token("simple_ternary.sigil", 3, 1, TokenIndentation.INDENT, "    "),
                    ),
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="a", var_type=TokenAnnotationTypes.INT32),
                        children=[
                            ASTNode(
                                type=ASTType.INTEGER_LITERAL,
                                value="3",
                                token=Token("simple_ternary.sigil", 3, 19, TokenLiteral.INTEGER, "3"),
                            )
                        ],
                        token=Token("simple_ternary.sigil", 3, 8, TokenIdentifier.IDENTIFIER, "a"),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_ternary.sigil", 3, 19, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="total", var_type=TokenAnnotationTypes.INT32),
                        children=[
                            ASTNode(
                                type=ASTType.TERNARY_EXPRESSION,
                                value=None,
                                children=[
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="a",
                                        token=Token("simple_ternary.sigil", 4, 23, TokenIdentifier.IDENTIFIER, "a"),
                                    ),
                                    ASTNode(
                                        type=ASTType.LOGICAL_EXPRESSION,
                                        value=TokenOperator.LESS_EQUAL,
                                        children=[
                                            ASTNode(
                                                type=ASTType.IDENTIFIER,
                                                value="a",
                                                token=Token(
                                                    "simple_ternary.sigil", 4, 27, TokenIdentifier.IDENTIFIER, "a"
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="3",
                                                token=Token("simple_ternary.sigil", 4, 32, TokenLiteral.INTEGER, "3"),
                                            ),
                                        ],
                                        token=Token("simple_ternary.sigil", 4, 29, TokenOperator.LESS_EQUAL, "<="),
                                    ),
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="10",
                                        token=Token("simple_ternary.sigil", 4, 36, TokenLiteral.INTEGER, "10"),
                                    ),
                                    ASTNode(
                                        type=ASTType.NEWLINE,
                                        token=Token("simple_ternary.sigil", 4, 37, TokenIndentation.NEWLINE, "\n"),
                                    ),
                                    ASTNode(
                                        type=ASTType.DEDENT,
                                        token=Token("simple_ternary.sigil", 4, 1, TokenIndentation.DEDENT, ""),
                                    ),
                                ],
                                token=Token("simple_ternary.sigil", 4, 25, TokenOperator.QUESTION, "?"),
                            ),
                        ],
                        token=Token("simple_ternary.sigil", 4, 8, TokenIdentifier.IDENTIFIER, "total"),
                    ),
                ],
                token=Token("simple_ternary.sigil", 2, 0, TokenKeyword.FN, "fn"),
            ),
            ASTNode(
                type=ASTType.EOF,
                token=Token("simple_ternary.sigil", 4, 1, TokenIndentation.EOF, ""),
            ),
        ],
    }
    assert ast == expected_ast


def test_parse_complex_ternary():
    code = dedent(
        """
        fn main() -> none:
            let a: int32 = 3
            let total: int32 = a ? a <= 3 ? 5 : 10 : 20

            if a <= 3:
                print('a is less than or equal to 3')
        """
    )

    lexer = Lexer(filename="complex_ternary.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.NEWLINE,
                token=Token("complex_ternary.sigil", 1, 1, TokenIndentation.NEWLINE, "\n"),
            ),
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(
                    name=TokenKeyword.MAIN,
                    params=[],
                    return_type=TokenAnnotationTypes.NONE,
                ),
                children=[
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("complex_ternary.sigil", 2, 17, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.INDENT,
                        token=Token("complex_ternary.sigil", 3, 1, TokenIndentation.INDENT, "    "),
                    ),
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="a", var_type=TokenAnnotationTypes.INT32),
                        children=[
                            ASTNode(
                                type=ASTType.INTEGER_LITERAL,
                                value="3",
                                token=Token("complex_ternary.sigil", 3, 19, TokenLiteral.INTEGER, "3"),
                            )
                        ],
                        token=Token("complex_ternary.sigil", 3, 8, TokenIdentifier.IDENTIFIER, "a"),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("complex_ternary.sigil", 3, 19, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="total", var_type=TokenAnnotationTypes.INT32),
                        children=[
                            ASTNode(
                                type=ASTType.TERNARY_EXPRESSION,
                                value=None,
                                children=[
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="a",
                                        token=Token("complex_ternary.sigil", 4, 23, TokenIdentifier.IDENTIFIER, "a"),
                                    ),
                                    ASTNode(
                                        type=ASTType.TERNARY_EXPRESSION,
                                        value=None,
                                        children=[
                                            ASTNode(
                                                type=ASTType.LOGICAL_EXPRESSION,
                                                value=TokenOperator.LESS_EQUAL,
                                                children=[
                                                    ASTNode(
                                                        type=ASTType.IDENTIFIER,
                                                        value="a",
                                                        token=Token(
                                                            "complex_ternary.sigil",
                                                            4,
                                                            27,
                                                            TokenIdentifier.IDENTIFIER,
                                                            "a",
                                                        ),
                                                    ),
                                                    ASTNode(
                                                        type=ASTType.INTEGER_LITERAL,
                                                        value="3",
                                                        token=Token(
                                                            "complex_ternary.sigil", 4, 32, TokenLiteral.INTEGER, "3"
                                                        ),
                                                    ),
                                                ],
                                                token=Token(
                                                    "complex_ternary.sigil", 4, 29, TokenOperator.LESS_EQUAL, "<="
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="5",
                                                token=Token("complex_ternary.sigil", 4, 36, TokenLiteral.INTEGER, "5"),
                                            ),
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="10",
                                                token=Token("complex_ternary.sigil", 4, 40, TokenLiteral.INTEGER, "10"),
                                            ),
                                        ],
                                        token=Token("complex_ternary.sigil", 4, 34, TokenOperator.QUESTION, "?"),
                                    ),
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="20",
                                        token=Token("complex_ternary.sigil", 4, 45, TokenLiteral.INTEGER, "20"),
                                    ),
                                    ASTNode(
                                        type=ASTType.NEWLINE,
                                        token=Token("complex_ternary.sigil", 4, 46, TokenIndentation.NEWLINE, "\n"),
                                    ),
                                    ASTNode(
                                        type=ASTType.NEWLINE,
                                        token=Token("complex_ternary.sigil", 5, 1, TokenIndentation.NEWLINE, "\n"),
                                    ),
                                ],
                                token=Token("complex_ternary.sigil", 4, 25, TokenOperator.QUESTION, "?"),
                            ),
                        ],
                        token=Token("complex_ternary.sigil", 4, 8, TokenIdentifier.IDENTIFIER, "total"),
                    ),
                    ASTNode(
                        type=ASTType.CONDITIONAL_STATEMENT,
                        value=None,
                        children=[
                            ASTNode(
                                type=ASTType.IF_STATEMENT,
                                value=ASTNode(
                                    type=ASTType.LOGICAL_EXPRESSION,
                                    value=TokenOperator.LESS_EQUAL,
                                    children=[
                                        ASTNode(
                                            type=ASTType.IDENTIFIER,
                                            value="a",
                                            token=Token("complex_ternary.sigil", 6, 7, TokenIdentifier.IDENTIFIER, "a"),
                                        ),
                                        ASTNode(
                                            type=ASTType.INTEGER_LITERAL,
                                            value="3",
                                            token=Token("complex_ternary.sigil", 6, 12, TokenLiteral.INTEGER, "3"),
                                        ),
                                    ],
                                    token=Token("complex_ternary.sigil", 6, 9, TokenOperator.LESS_EQUAL, "<="),
                                ),
                                children=[
                                    ASTNode(
                                        type=ASTType.INDENT,
                                        token=Token("complex_ternary.sigil", 7, 1, TokenIndentation.INDENT, "        "),
                                    ),
                                    ASTNode(
                                        type=ASTType.CALL_EXPRESSION,
                                        value="print",
                                        children=[
                                            ASTNode(
                                                type=ASTType.STRING_LITERAL,
                                                value="a is less than or equal to 3",
                                                token=Token(
                                                    "complex_ternary.sigil",
                                                    7,
                                                    14,
                                                    TokenLiteral.STRING,
                                                    "a is less than or equal to 3",
                                                ),
                                            )
                                        ],
                                        token=Token("complex_ternary.sigil", 7, 8, TokenIdentifier.IDENTIFIER, "print"),
                                    ),
                                    ASTNode(
                                        type=ASTType.NEWLINE,
                                        token=Token("complex_ternary.sigil", 7, 44, TokenIndentation.NEWLINE, "\n"),
                                    ),
                                    ASTNode(
                                        type=ASTType.DEDENT,
                                        token=Token("complex_ternary.sigil", 7, 1, TokenIndentation.DEDENT, ""),
                                    ),
                                ],
                                token=Token("complex_ternary.sigil", 6, 4, TokenKeyword.IF, "if"),
                            )
                        ],
                        token=Token("complex_ternary.sigil", 6, 4, TokenKeyword.IF, "if"),
                    ),
                    ASTNode(
                        type=ASTType.DEDENT,
                        token=Token("complex_ternary.sigil", 7, 1, TokenIndentation.DEDENT, ""),
                    ),
                ],
                token=Token("complex_ternary.sigil", 2, 0, TokenKeyword.FN, "fn"),
            ),
            ASTNode(
                type=ASTType.EOF,
                token=Token("complex_ternary.sigil", 7, 1, TokenIndentation.EOF, ""),
            ),
        ],
    }
    assert ast == expected_ast


def test_parse_multi_line_complex_ternary():
    code = dedent(
        """
        fn main() -> none:
            let a: int32 = 3
            let total: int32 = a ? 
                a <= 3 ? 5 
                    : 10 
                : 20
            if a <= 3:
                print('a is less than or equal to 3')
        """
    )

    lexer = Lexer(filename="complex_ternary.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.NEWLINE,
                token=Token("complex_ternary.sigil", 1, 1, TokenIndentation.NEWLINE, "\n"),
            ),
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(
                    name=TokenKeyword.MAIN,
                    params=[],
                    return_type=TokenAnnotationTypes.NONE,
                ),
                children=[
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("complex_ternary.sigil", 2, 17, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.INDENT,
                        token=Token("complex_ternary.sigil", 3, 1, TokenIndentation.INDENT, "    "),
                    ),
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="a", var_type=TokenAnnotationTypes.INT32),
                        children=[
                            ASTNode(
                                type=ASTType.INTEGER_LITERAL,
                                value="3",
                                token=Token("complex_ternary.sigil", 3, 19, TokenLiteral.INTEGER, "3"),
                            )
                        ],
                        token=Token("complex_ternary.sigil", 3, 8, TokenIdentifier.IDENTIFIER, "a"),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("complex_ternary.sigil", 3, 19, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="total", var_type=TokenAnnotationTypes.INT32),
                        children=[
                            ASTNode(
                                type=ASTType.TERNARY_EXPRESSION,
                                value=None,
                                children=[
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="a",
                                        token=Token("complex_ternary.sigil", 4, 23, TokenIdentifier.IDENTIFIER, "a"),
                                    ),
                                    ASTNode(
                                        type=ASTType.NEWLINE,
                                        token=Token("complex_ternary.sigil", 4, 26, TokenIndentation.NEWLINE, "\n"),
                                    ),
                                    ASTNode(
                                        type=ASTType.INDENT,
                                        token=Token("complex_ternary.sigil", 5, 1, TokenIndentation.INDENT, "        "),
                                    ),
                                    ASTNode(
                                        type=ASTType.TERNARY_EXPRESSION,
                                        value=None,
                                        children=[
                                            ASTNode(
                                                type=ASTType.LOGICAL_EXPRESSION,
                                                value=TokenOperator.LESS_EQUAL,
                                                children=[
                                                    ASTNode(
                                                        type=ASTType.IDENTIFIER,
                                                        value="a",
                                                        token=Token(
                                                            "complex_ternary.sigil",
                                                            5,
                                                            8,
                                                            TokenIdentifier.IDENTIFIER,
                                                            "a",
                                                        ),
                                                    ),
                                                    ASTNode(
                                                        type=ASTType.INTEGER_LITERAL,
                                                        value="3",
                                                        token=Token(
                                                            "complex_ternary.sigil", 5, 13, TokenLiteral.INTEGER, "3"
                                                        ),
                                                    ),
                                                ],
                                                token=Token(
                                                    "complex_ternary.sigil", 5, 10, TokenOperator.LESS_EQUAL, "<="
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="5",
                                                token=Token("complex_ternary.sigil", 5, 17, TokenLiteral.INTEGER, "5"),
                                            ),
                                            ASTNode(
                                                type=ASTType.NEWLINE,
                                                token=Token(
                                                    "complex_ternary.sigil", 5, 18, TokenIndentation.NEWLINE, "\n"
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.INDENT,
                                                token=Token(
                                                    "complex_ternary.sigil",
                                                    6,
                                                    1,
                                                    TokenIndentation.INDENT,
                                                    "            ",
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="10",
                                                token=Token("complex_ternary.sigil", 6, 14, TokenLiteral.INTEGER, "10"),
                                            ),
                                            ASTNode(
                                                type=ASTType.NEWLINE,
                                                token=Token(
                                                    "complex_ternary.sigil", 6, 16, TokenIndentation.NEWLINE, "\n"
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.DEDENT,
                                                token=Token("complex_ternary.sigil", 7, 1, TokenIndentation.DEDENT, ""),
                                            ),
                                        ],
                                        token=Token("complex_ternary.sigil", 5, 15, TokenOperator.QUESTION, "?"),
                                    ),
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="20",
                                        token=Token("complex_ternary.sigil", 7, 10, TokenLiteral.INTEGER, "20"),
                                    ),
                                    ASTNode(
                                        type=ASTType.NEWLINE,
                                        token=Token("complex_ternary.sigil", 7, 11, TokenIndentation.NEWLINE, "\n"),
                                    ),
                                    ASTNode(
                                        type=ASTType.DEDENT,
                                        token=Token("complex_ternary.sigil", 8, 1, TokenIndentation.DEDENT, ""),
                                    ),
                                ],
                                token=Token("complex_ternary.sigil", 4, 25, TokenOperator.QUESTION, "?"),
                            ),
                        ],
                        token=Token("complex_ternary.sigil", 4, 8, TokenIdentifier.IDENTIFIER, "total"),
                    ),
                    ASTNode(
                        type=ASTType.CONDITIONAL_STATEMENT,
                        value=None,
                        children=[
                            ASTNode(
                                type=ASTType.IF_STATEMENT,
                                value=ASTNode(
                                    type=ASTType.LOGICAL_EXPRESSION,
                                    value=TokenOperator.LESS_EQUAL,
                                    children=[
                                        ASTNode(
                                            type=ASTType.IDENTIFIER,
                                            value="a",
                                            token=Token("complex_ternary.sigil", 8, 7, TokenIdentifier.IDENTIFIER, "a"),
                                        ),
                                        ASTNode(
                                            type=ASTType.INTEGER_LITERAL,
                                            value="3",
                                            token=Token("complex_ternary.sigil", 8, 12, TokenLiteral.INTEGER, "3"),
                                        ),
                                    ],
                                    token=Token("complex_ternary.sigil", 8, 9, TokenOperator.LESS_EQUAL, "<="),
                                ),
                                children=[
                                    ASTNode(
                                        type=ASTType.INDENT,
                                        token=Token("complex_ternary.sigil", 9, 1, TokenIndentation.INDENT, "        "),
                                    ),
                                    ASTNode(
                                        type=ASTType.CALL_EXPRESSION,
                                        value="print",
                                        children=[
                                            ASTNode(
                                                type=ASTType.STRING_LITERAL,
                                                value="a is less than or equal to 3",
                                                token=Token(
                                                    "complex_ternary.sigil",
                                                    9,
                                                    14,
                                                    TokenLiteral.STRING,
                                                    "a is less than or equal to 3",
                                                ),
                                            )
                                        ],
                                        token=Token("complex_ternary.sigil", 9, 8, TokenIdentifier.IDENTIFIER, "print"),
                                    ),
                                    ASTNode(
                                        type=ASTType.NEWLINE,
                                        token=Token("complex_ternary.sigil", 9, 44, TokenIndentation.NEWLINE, "\n"),
                                    ),
                                    ASTNode(
                                        type=ASTType.DEDENT,
                                        token=Token("complex_ternary.sigil", 9, 1, TokenIndentation.DEDENT, ""),
                                    ),
                                ],
                                token=Token("complex_ternary.sigil", 8, 4, TokenKeyword.IF, "if"),
                            )
                        ],
                        token=Token("complex_ternary.sigil", 8, 4, TokenKeyword.IF, "if"),
                    ),
                    ASTNode(
                        type=ASTType.DEDENT,
                        token=Token("complex_ternary.sigil", 9, 1, TokenIndentation.DEDENT, ""),
                    ),
                ],
                token=Token("complex_ternary.sigil", 2, 0, TokenKeyword.FN, "fn"),
            ),
            ASTNode(
                type=ASTType.EOF,
                token=Token("complex_ternary.sigil", 9, 1, TokenIndentation.EOF, ""),
            ),
        ],
    }
    assert ast == expected_ast

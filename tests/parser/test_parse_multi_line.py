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
from src.parser import ASTDeclaration, ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue, Parser


def test_parse_simple_multi_line_ifs():
    code = dedent(
        """
        fn main() -> none:
            let a: int32 = 3
            if a <= 3:
                print('a is less than or equal to 3')
            else:
                if a > 5:
                    print('a is greater than 5')
                else:
                    print('a is between 4 and 5')

            let b: int32 = 10
            if b < 5:
                print('b is less than 5')
        """
    )

    lexer = Lexer(filename="simple_multi_line_ifs.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.NEWLINE,
                token=Token("simple_multi_line_ifs.sigil", 1, 1, TokenIndentation.NEWLINE, "\n"),
            ),
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(
                    name=TokenKeyword.MAIN,
                    params=[],
                    return_type=TokenAnnotationTypes.NONE,
                ),
                token=Token("simple_multi_line_ifs.sigil", 2, 0, TokenKeyword.FN, "fn"),
                children=[
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_multi_line_ifs.sigil", 2, 17, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.INDENT,
                        token=Token("simple_multi_line_ifs.sigil", 3, 1, TokenIndentation.INDENT, "    "),
                    ),
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="a", var_type=TokenAnnotationTypes.INT32),
                        children=[
                            ASTNode(
                                type=ASTType.INTEGER_LITERAL,
                                value="3",
                                token=Token("simple_multi_line_ifs.sigil", 3, 19, TokenLiteral.INTEGER, "3"),
                            )
                        ],
                        token=Token("simple_multi_line_ifs.sigil", 3, 8, TokenIdentifier.IDENTIFIER, "a"),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_multi_line_ifs.sigil", 3, 19, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.CONDITIONAL_STATEMENT,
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
                                            token=Token(
                                                "simple_multi_line_ifs.sigil", 4, 7, TokenIdentifier.IDENTIFIER, "a"
                                            ),
                                        ),
                                        ASTNode(
                                            type=ASTType.INTEGER_LITERAL,
                                            value="3",
                                            token=Token(
                                                "simple_multi_line_ifs.sigil", 4, 12, TokenLiteral.INTEGER, "3"
                                            ),
                                        ),
                                    ],
                                    token=Token("simple_multi_line_ifs.sigil", 4, 9, TokenOperator.LESS_EQUAL, "<="),
                                ),
                                children=[
                                    ASTNode(
                                        type=ASTType.INDENT,
                                        token=Token(
                                            "simple_multi_line_ifs.sigil", 5, 1, TokenIndentation.INDENT, "        "
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.CALL_EXPRESSION,
                                        value="print",
                                        children=[
                                            ASTNode(
                                                type=ASTType.STRING_LITERAL,
                                                value="a is less than or equal to 3",
                                                token=Token(
                                                    "simple_multi_line_ifs.sigil",
                                                    5,
                                                    14,
                                                    TokenLiteral.STRING,
                                                    "a is less than or equal to 3",
                                                ),
                                            )
                                        ],
                                        token=Token(
                                            "simple_multi_line_ifs.sigil", 5, 8, TokenIdentifier.IDENTIFIER, "print"
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.NEWLINE,
                                        token=Token(
                                            "simple_multi_line_ifs.sigil", 5, 44, TokenIndentation.NEWLINE, "\n"
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.DEDENT,
                                        token=Token("simple_multi_line_ifs.sigil", 6, 1, TokenIndentation.DEDENT, ""),
                                    ),
                                ],
                                token=Token("simple_multi_line_ifs.sigil", 4, 4, TokenKeyword.IF, "if"),
                            ),
                            ASTNode(
                                type=ASTType.ELSE_STATEMENT,
                                children=[
                                    ASTNode(
                                        type=ASTType.INDENT,
                                        token=Token(
                                            "simple_multi_line_ifs.sigil", 7, 1, TokenIndentation.INDENT, "        "
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.CONDITIONAL_STATEMENT,
                                        # token added to match parser output
                                        token=Token("simple_multi_line_ifs.sigil", 7, 8, TokenKeyword.IF, "if"),
                                        children=[
                                            ASTNode(
                                                type=ASTType.IF_STATEMENT,
                                                value=ASTNode(
                                                    type=ASTType.LOGICAL_EXPRESSION,
                                                    value=TokenOperator.GREATER,
                                                    children=[
                                                        ASTNode(
                                                            type=ASTType.IDENTIFIER,
                                                            value="a",
                                                            token=Token(
                                                                "simple_multi_line_ifs.sigil",
                                                                7,
                                                                11,
                                                                TokenIdentifier.IDENTIFIER,
                                                                "a",
                                                            ),
                                                        ),
                                                        ASTNode(
                                                            type=ASTType.INTEGER_LITERAL,
                                                            value="5",
                                                            token=Token(
                                                                "simple_multi_line_ifs.sigil",
                                                                7,
                                                                15,
                                                                TokenLiteral.INTEGER,
                                                                "5",
                                                            ),
                                                        ),
                                                    ],
                                                    token=Token(
                                                        "simple_multi_line_ifs.sigil", 7, 13, TokenOperator.GREATER, ">"
                                                    ),
                                                ),
                                                children=[
                                                    ASTNode(
                                                        type=ASTType.INDENT,
                                                        token=Token(
                                                            "simple_multi_line_ifs.sigil",
                                                            8,
                                                            1,
                                                            TokenIndentation.INDENT,
                                                            "            ",
                                                        ),
                                                    ),
                                                    ASTNode(
                                                        type=ASTType.CALL_EXPRESSION,
                                                        value="print",
                                                        children=[
                                                            ASTNode(
                                                                type=ASTType.STRING_LITERAL,
                                                                value="a is greater than 5",
                                                                token=Token(
                                                                    "simple_multi_line_ifs.sigil",
                                                                    8,
                                                                    18,
                                                                    TokenLiteral.STRING,
                                                                    "a is greater than 5",
                                                                ),
                                                            )
                                                        ],
                                                        token=Token(
                                                            "simple_multi_line_ifs.sigil",
                                                            8,
                                                            12,
                                                            TokenIdentifier.IDENTIFIER,
                                                            "print",
                                                        ),
                                                    ),
                                                    ASTNode(
                                                        type=ASTType.NEWLINE,
                                                        token=Token(
                                                            "simple_multi_line_ifs.sigil",
                                                            8,
                                                            39,
                                                            TokenIndentation.NEWLINE,
                                                            "\n",
                                                        ),
                                                    ),
                                                    ASTNode(
                                                        type=ASTType.DEDENT,
                                                        token=Token(
                                                            "simple_multi_line_ifs.sigil",
                                                            9,
                                                            1,
                                                            TokenIndentation.DEDENT,
                                                            "",
                                                        ),
                                                    ),
                                                ],
                                                token=Token("simple_multi_line_ifs.sigil", 7, 8, TokenKeyword.IF, "if"),
                                            ),
                                            ASTNode(
                                                type=ASTType.ELSE_STATEMENT,
                                                children=[
                                                    ASTNode(
                                                        type=ASTType.INDENT,
                                                        token=Token(
                                                            "simple_multi_line_ifs.sigil",
                                                            10,
                                                            1,
                                                            TokenIndentation.INDENT,
                                                            "            ",
                                                        ),
                                                    ),
                                                    ASTNode(
                                                        type=ASTType.CALL_EXPRESSION,
                                                        value="print",
                                                        children=[
                                                            ASTNode(
                                                                type=ASTType.STRING_LITERAL,
                                                                value="a is between 4 and 5",
                                                                token=Token(
                                                                    "simple_multi_line_ifs.sigil",
                                                                    10,
                                                                    18,
                                                                    TokenLiteral.STRING,
                                                                    "a is between 4 and 5",
                                                                ),
                                                            )
                                                        ],
                                                        token=Token(
                                                            "simple_multi_line_ifs.sigil",
                                                            10,
                                                            12,
                                                            TokenIdentifier.IDENTIFIER,
                                                            "print",
                                                        ),
                                                    ),
                                                    ASTNode(
                                                        type=ASTType.NEWLINE,
                                                        token=Token(
                                                            "simple_multi_line_ifs.sigil",
                                                            10,
                                                            40,
                                                            TokenIndentation.NEWLINE,
                                                            "\n",
                                                        ),
                                                    ),
                                                    ASTNode(
                                                        type=ASTType.NEWLINE,
                                                        token=Token(
                                                            "simple_multi_line_ifs.sigil",
                                                            11,
                                                            1,
                                                            TokenIndentation.NEWLINE,
                                                            "\n",
                                                        ),
                                                    ),
                                                    ASTNode(
                                                        type=ASTType.DEDENT,
                                                        token=Token(
                                                            "simple_multi_line_ifs.sigil",
                                                            12,
                                                            1,
                                                            TokenIndentation.DEDENT,
                                                            "",
                                                        ),
                                                    ),
                                                ],
                                                token=Token(
                                                    "simple_multi_line_ifs.sigil", 9, 8, TokenKeyword.ELSE, "else"
                                                ),
                                            ),
                                        ],
                                    ),
                                    ASTNode(
                                        type=ASTType.DEDENT,
                                        token=Token("simple_multi_line_ifs.sigil", 12, 1, TokenIndentation.DEDENT, ""),
                                    ),
                                ],
                                token=Token("simple_multi_line_ifs.sigil", 6, 4, TokenKeyword.ELSE, "else"),
                            ),
                        ],
                        token=Token("simple_multi_line_ifs.sigil", 4, 4, TokenKeyword.IF, "if"),
                    ),
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="b", var_type=TokenAnnotationTypes.INT32),
                        children=[
                            ASTNode(
                                type=ASTType.INTEGER_LITERAL,
                                value="10",
                                token=Token("simple_multi_line_ifs.sigil", 12, 19, TokenLiteral.INTEGER, "10"),
                            )
                        ],
                        token=Token("simple_multi_line_ifs.sigil", 12, 8, TokenIdentifier.IDENTIFIER, "b"),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_multi_line_ifs.sigil", 12, 20, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.CONDITIONAL_STATEMENT,
                        children=[
                            ASTNode(
                                type=ASTType.IF_STATEMENT,
                                value=ASTNode(
                                    type=ASTType.LOGICAL_EXPRESSION,
                                    value=TokenOperator.LESS,
                                    children=[
                                        ASTNode(
                                            type=ASTType.IDENTIFIER,
                                            value="b",
                                            token=Token(
                                                "simple_multi_line_ifs.sigil", 13, 7, TokenIdentifier.IDENTIFIER, "b"
                                            ),
                                        ),
                                        ASTNode(
                                            type=ASTType.INTEGER_LITERAL,
                                            value="5",
                                            token=Token(
                                                "simple_multi_line_ifs.sigil", 13, 11, TokenLiteral.INTEGER, "5"
                                            ),
                                        ),
                                    ],
                                    token=Token("simple_multi_line_ifs.sigil", 13, 9, TokenOperator.LESS, "<"),
                                ),
                                children=[
                                    ASTNode(
                                        type=ASTType.INDENT,
                                        token=Token(
                                            "simple_multi_line_ifs.sigil", 14, 1, TokenIndentation.INDENT, "        "
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.CALL_EXPRESSION,
                                        value="print",
                                        children=[
                                            ASTNode(
                                                type=ASTType.STRING_LITERAL,
                                                value="b is less than 5",
                                                token=Token(
                                                    "simple_multi_line_ifs.sigil",
                                                    14,
                                                    14,
                                                    TokenLiteral.STRING,
                                                    "b is less than 5",
                                                ),
                                            ),
                                        ],
                                        token=Token(
                                            "simple_multi_line_ifs.sigil", 14, 8, TokenIdentifier.IDENTIFIER, "print"
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.NEWLINE,
                                        token=Token(
                                            "simple_multi_line_ifs.sigil", 14, 32, TokenIndentation.NEWLINE, "\n"
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.DEDENT,
                                        token=Token("simple_multi_line_ifs.sigil", 14, 1, TokenIndentation.DEDENT, ""),
                                    ),
                                ],
                                token=Token("simple_multi_line_ifs.sigil", 13, 4, TokenKeyword.IF, "if"),
                            )
                        ],
                        token=Token("simple_multi_line_ifs.sigil", 13, 4, TokenKeyword.IF, "if"),
                    ),
                    ASTNode(
                        type=ASTType.DEDENT,
                        token=Token("simple_multi_line_ifs.sigil", 14, 1, TokenIndentation.DEDENT, ""),
                    ),
                ],
            ),
            ASTNode(
                type=ASTType.EOF,
                token=Token("simple_multi_line_ifs.sigil", 14, 1, TokenIndentation.EOF, ""),
            ),
        ],
    }
    assert ast == expected_ast


def test_parse_simple_multi_line_ifs_with_internal_assignments():
    code = dedent(
        """
        fn main() -> none:
            let a: int32 = 3
            let total: int32 = 0
            if a <= 3:
                total = 10
            else:
                if a > 3:
                    total = 20
                else:
                    total = 30
        """
    )

    lexer = Lexer(filename="simple_multi_line_ifs.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.NEWLINE,
                token=Token("simple_multi_line_ifs.sigil", 1, 1, TokenIndentation.NEWLINE, "\n"),
            ),
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(
                    name=TokenKeyword.MAIN,
                    params=[],
                    return_type=TokenAnnotationTypes.NONE,
                ),
                token=Token("simple_multi_line_ifs.sigil", 2, 0, TokenKeyword.FN, "fn"),
                children=[
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_multi_line_ifs.sigil", 2, 17, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.INDENT,
                        token=Token("simple_multi_line_ifs.sigil", 3, 1, TokenIndentation.INDENT, "    "),
                    ),
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="a", var_type=TokenAnnotationTypes.INT32),
                        token=Token("simple_multi_line_ifs.sigil", 3, 8, TokenIdentifier.IDENTIFIER, "a"),
                        children=[
                            ASTNode(
                                type=ASTType.INTEGER_LITERAL,
                                value="3",
                                token=Token("simple_multi_line_ifs.sigil", 3, 19, TokenLiteral.INTEGER, "3"),
                            )
                        ],
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_multi_line_ifs.sigil", 3, 19, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="total", var_type=TokenAnnotationTypes.INT32),
                        token=Token("simple_multi_line_ifs.sigil", 4, 8, TokenIdentifier.IDENTIFIER, "total"),
                        children=[
                            ASTNode(
                                type=ASTType.INTEGER_LITERAL,
                                value="0",
                                token=Token("simple_multi_line_ifs.sigil", 4, 23, TokenLiteral.INTEGER, "0"),
                            )
                        ],
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_multi_line_ifs.sigil", 4, 23, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.CONDITIONAL_STATEMENT,
                        token=Token("simple_multi_line_ifs.sigil", 5, 4, TokenKeyword.IF, "if"),
                        children=[
                            ASTNode(
                                type=ASTType.IF_STATEMENT,
                                value=ASTNode(
                                    type=ASTType.LOGICAL_EXPRESSION,
                                    value=TokenOperator.LESS_EQUAL,
                                    token=Token("simple_multi_line_ifs.sigil", 5, 9, TokenOperator.LESS_EQUAL, "<="),
                                    children=[
                                        ASTNode(
                                            type=ASTType.IDENTIFIER,
                                            value="a",
                                            token=Token(
                                                "simple_multi_line_ifs.sigil", 5, 7, TokenIdentifier.IDENTIFIER, "a"
                                            ),
                                        ),
                                        ASTNode(
                                            type=ASTType.INTEGER_LITERAL,
                                            value="3",
                                            token=Token(
                                                "simple_multi_line_ifs.sigil", 5, 12, TokenLiteral.INTEGER, "3"
                                            ),
                                        ),
                                    ],
                                ),
                                token=Token("simple_multi_line_ifs.sigil", 5, 4, TokenKeyword.IF, "if"),
                                children=[
                                    ASTNode(
                                        type=ASTType.INDENT,
                                        token=Token(
                                            "simple_multi_line_ifs.sigil", 6, 1, TokenIndentation.INDENT, "        "
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.ASSIGNMENT_EXPRESSION,
                                        token=Token("simple_multi_line_ifs.sigil", 6, 14, TokenOperator.EQUAL, "="),
                                        children=[
                                            ASTNode(
                                                type=ASTType.IDENTIFIER,
                                                value="total",
                                                token=Token(
                                                    "simple_multi_line_ifs.sigil",
                                                    6,
                                                    8,
                                                    TokenIdentifier.IDENTIFIER,
                                                    "total",
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="10",
                                                token=Token(
                                                    "simple_multi_line_ifs.sigil", 6, 16, TokenLiteral.INTEGER, "10"
                                                ),
                                            ),
                                        ],
                                    ),
                                    ASTNode(
                                        type=ASTType.NEWLINE,
                                        token=Token(
                                            "simple_multi_line_ifs.sigil", 6, 17, TokenIndentation.NEWLINE, "\n"
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.DEDENT,
                                        token=Token("simple_multi_line_ifs.sigil", 7, 1, TokenIndentation.DEDENT, ""),
                                    ),
                                ],
                            ),
                            ASTNode(
                                type=ASTType.ELSE_STATEMENT,
                                token=Token("simple_multi_line_ifs.sigil", 7, 4, TokenKeyword.ELSE, "else"),
                                children=[
                                    ASTNode(
                                        type=ASTType.INDENT,
                                        token=Token(
                                            "simple_multi_line_ifs.sigil", 8, 1, TokenIndentation.INDENT, "        "
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.CONDITIONAL_STATEMENT,
                                        token=Token("simple_multi_line_ifs.sigil", 8, 8, TokenKeyword.IF, "if"),
                                        children=[
                                            ASTNode(
                                                type=ASTType.IF_STATEMENT,
                                                value=ASTNode(
                                                    type=ASTType.LOGICAL_EXPRESSION,
                                                    value=TokenOperator.GREATER,
                                                    token=Token(
                                                        "simple_multi_line_ifs.sigil", 8, 13, TokenOperator.GREATER, ">"
                                                    ),
                                                    children=[
                                                        ASTNode(
                                                            type=ASTType.IDENTIFIER,
                                                            value="a",
                                                            token=Token(
                                                                "simple_multi_line_ifs.sigil",
                                                                8,
                                                                11,
                                                                TokenIdentifier.IDENTIFIER,
                                                                "a",
                                                            ),
                                                        ),
                                                        ASTNode(
                                                            type=ASTType.INTEGER_LITERAL,
                                                            value="3",
                                                            token=Token(
                                                                "simple_multi_line_ifs.sigil",
                                                                8,
                                                                15,
                                                                TokenLiteral.INTEGER,
                                                                "3",
                                                            ),
                                                        ),
                                                    ],
                                                ),
                                                token=Token("simple_multi_line_ifs.sigil", 8, 8, TokenKeyword.IF, "if"),
                                                children=[
                                                    ASTNode(
                                                        type=ASTType.INDENT,
                                                        token=Token(
                                                            "simple_multi_line_ifs.sigil",
                                                            9,
                                                            1,
                                                            TokenIndentation.INDENT,
                                                            "            ",
                                                        ),
                                                    ),
                                                    ASTNode(
                                                        type=ASTType.ASSIGNMENT_EXPRESSION,
                                                        token=Token(
                                                            "simple_multi_line_ifs.sigil",
                                                            9,
                                                            18,
                                                            TokenOperator.EQUAL,
                                                            "=",
                                                        ),
                                                        children=[
                                                            ASTNode(
                                                                type=ASTType.IDENTIFIER,
                                                                value="total",
                                                                token=Token(
                                                                    "simple_multi_line_ifs.sigil",
                                                                    9,
                                                                    12,
                                                                    TokenIdentifier.IDENTIFIER,
                                                                    "total",
                                                                ),
                                                            ),
                                                            ASTNode(
                                                                type=ASTType.INTEGER_LITERAL,
                                                                value="20",
                                                                token=Token(
                                                                    "simple_multi_line_ifs.sigil",
                                                                    9,
                                                                    20,
                                                                    TokenLiteral.INTEGER,
                                                                    "20",
                                                                ),
                                                            ),
                                                        ],
                                                    ),
                                                    ASTNode(
                                                        type=ASTType.NEWLINE,
                                                        token=Token(
                                                            "simple_multi_line_ifs.sigil",
                                                            9,
                                                            21,
                                                            TokenIndentation.NEWLINE,
                                                            "\n",
                                                        ),
                                                    ),
                                                    ASTNode(
                                                        type=ASTType.DEDENT,
                                                        token=Token(
                                                            "simple_multi_line_ifs.sigil",
                                                            10,
                                                            1,
                                                            TokenIndentation.DEDENT,
                                                            "",
                                                        ),
                                                    ),
                                                ],
                                            ),
                                            ASTNode(
                                                type=ASTType.ELSE_STATEMENT,
                                                token=Token(
                                                    "simple_multi_line_ifs.sigil", 10, 8, TokenKeyword.ELSE, "else"
                                                ),
                                                children=[
                                                    ASTNode(
                                                        type=ASTType.INDENT,
                                                        token=Token(
                                                            "simple_multi_line_ifs.sigil",
                                                            11,
                                                            1,
                                                            TokenIndentation.INDENT,
                                                            "            ",
                                                        ),
                                                    ),
                                                    ASTNode(
                                                        type=ASTType.ASSIGNMENT_EXPRESSION,
                                                        token=Token(
                                                            "simple_multi_line_ifs.sigil",
                                                            11,
                                                            18,
                                                            TokenOperator.EQUAL,
                                                            "=",
                                                        ),
                                                        children=[
                                                            ASTNode(
                                                                type=ASTType.IDENTIFIER,
                                                                value="total",
                                                                token=Token(
                                                                    "simple_multi_line_ifs.sigil",
                                                                    11,
                                                                    12,
                                                                    TokenIdentifier.IDENTIFIER,
                                                                    "total",
                                                                ),
                                                            ),
                                                            ASTNode(
                                                                type=ASTType.INTEGER_LITERAL,
                                                                value="30",
                                                                token=Token(
                                                                    "simple_multi_line_ifs.sigil",
                                                                    11,
                                                                    20,
                                                                    TokenLiteral.INTEGER,
                                                                    "30",
                                                                ),
                                                            ),
                                                        ],
                                                    ),
                                                    ASTNode(
                                                        type=ASTType.NEWLINE,
                                                        token=Token(
                                                            "simple_multi_line_ifs.sigil",
                                                            11,
                                                            21,
                                                            TokenIndentation.NEWLINE,
                                                            "\n",
                                                        ),
                                                    ),
                                                    ASTNode(
                                                        type=ASTType.DEDENT,
                                                        token=Token(
                                                            "simple_multi_line_ifs.sigil",
                                                            11,
                                                            1,
                                                            TokenIndentation.DEDENT,
                                                            "",
                                                        ),
                                                    ),
                                                ],
                                            ),
                                        ],
                                    ),
                                    ASTNode(
                                        type=ASTType.DEDENT,
                                        token=Token("simple_multi_line_ifs.sigil", 11, 1, TokenIndentation.DEDENT, ""),
                                    ),
                                ],
                            ),
                        ],
                    ),
                    ASTNode(
                        type=ASTType.DEDENT,
                        token=Token("simple_multi_line_ifs.sigil", 11, 1, TokenIndentation.DEDENT, ""),
                    ),
                ],
            ),
            ASTNode(
                type=ASTType.EOF,
                token=Token("simple_multi_line_ifs.sigil", 11, 1, TokenIndentation.EOF, ""),
            ),
        ],
    }
    assert ast == expected_ast


def test_parse_simple_multi_line_functions():
    code = dedent(
        """
        fn add(a: int32, b: int32) -> int32:
            return a + b


        fn main() -> none:
            if add(2, 3) == 5:
                print('2 + 3 is 5')
        """
    )

    lexer = Lexer(filename="simple_multi_line_functions.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.NEWLINE,
                token=Token("simple_multi_line_functions.sigil", 1, 1, TokenIndentation.NEWLINE, "\n"),
            ),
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
                token=Token("simple_multi_line_functions.sigil", 2, 0, TokenKeyword.FN, "fn"),
                children=[
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_multi_line_functions.sigil", 2, 35, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.INDENT,
                        token=Token("simple_multi_line_functions.sigil", 3, 1, TokenIndentation.INDENT, "    "),
                    ),
                    ASTNode(
                        type=ASTType.RETURN_STATEMENT,
                        value=TokenKeyword.RETURN,
                        token=Token("simple_multi_line_functions.sigil", 3, 4, TokenKeyword.RETURN, "return"),
                        children=[
                            ASTNode(
                                type=ASTType.BINARY_EXPRESSION,
                                value="+",
                                token=Token("simple_multi_line_functions.sigil", 3, 13, TokenOperator.PLUS, "+"),
                                children=[
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="a",
                                        token=Token(
                                            "simple_multi_line_functions.sigil", 3, 11, TokenIdentifier.IDENTIFIER, "a"
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="b",
                                        token=Token(
                                            "simple_multi_line_functions.sigil", 3, 15, TokenIdentifier.IDENTIFIER, "b"
                                        ),
                                    ),
                                ],
                            )
                        ],
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_multi_line_functions.sigil", 3, 15, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_multi_line_functions.sigil", 4, 1, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_multi_line_functions.sigil", 5, 1, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.DEDENT,
                        token=Token("simple_multi_line_functions.sigil", 6, 1, TokenIndentation.DEDENT, ""),
                    ),
                ],
            ),
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(
                    name=TokenKeyword.MAIN,
                    params=[],
                    return_type=TokenAnnotationTypes.NONE,
                ),
                token=Token("simple_multi_line_functions.sigil", 6, 0, TokenKeyword.FN, "fn"),
                children=[
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_multi_line_functions.sigil", 6, 17, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.INDENT,
                        token=Token("simple_multi_line_functions.sigil", 7, 1, TokenIndentation.INDENT, "    "),
                    ),
                    ASTNode(
                        type=ASTType.CONDITIONAL_STATEMENT,
                        children=[
                            ASTNode(
                                type=ASTType.IF_STATEMENT,
                                value=ASTNode(
                                    type=ASTType.LOGICAL_EXPRESSION,
                                    value=TokenOperator.EQUAL_EQUAL,
                                    token=Token(
                                        "simple_multi_line_functions.sigil", 7, 17, TokenOperator.EQUAL_EQUAL, "=="
                                    ),
                                    children=[
                                        ASTNode(
                                            type=ASTType.CALL_EXPRESSION,
                                            value="add",
                                            token=Token(
                                                "simple_multi_line_functions.sigil",
                                                7,
                                                7,
                                                TokenIdentifier.IDENTIFIER,
                                                "add",
                                            ),
                                            children=[
                                                ASTNode(
                                                    type=ASTType.INTEGER_LITERAL,
                                                    value="2",
                                                    token=Token(
                                                        "simple_multi_line_functions.sigil",
                                                        7,
                                                        11,
                                                        TokenLiteral.INTEGER,
                                                        "2",
                                                    ),
                                                ),
                                                ASTNode(
                                                    type=ASTType.INTEGER_LITERAL,
                                                    value="3",
                                                    token=Token(
                                                        "simple_multi_line_functions.sigil",
                                                        7,
                                                        14,
                                                        TokenLiteral.INTEGER,
                                                        "3",
                                                    ),
                                                ),
                                            ],
                                        ),
                                        ASTNode(
                                            type=ASTType.INTEGER_LITERAL,
                                            value="5",
                                            token=Token(
                                                "simple_multi_line_functions.sigil", 7, 20, TokenLiteral.INTEGER, "5"
                                            ),
                                        ),
                                    ],
                                ),
                                token=Token("simple_multi_line_functions.sigil", 7, 4, TokenKeyword.IF, "if"),
                                children=[
                                    ASTNode(
                                        type=ASTType.INDENT,
                                        token=Token(
                                            "simple_multi_line_functions.sigil",
                                            8,
                                            1,
                                            TokenIndentation.INDENT,
                                            "        ",
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.CALL_EXPRESSION,
                                        value="print",
                                        token=Token(
                                            "simple_multi_line_functions.sigil",
                                            8,
                                            8,
                                            TokenIdentifier.IDENTIFIER,
                                            "print",
                                        ),
                                        children=[
                                            ASTNode(
                                                type=ASTType.STRING_LITERAL,
                                                value="2 + 3 is 5",
                                                token=Token(
                                                    "simple_multi_line_functions.sigil",
                                                    8,
                                                    14,
                                                    TokenLiteral.STRING,
                                                    "2 + 3 is 5",
                                                ),
                                            )
                                        ],
                                    ),
                                    ASTNode(
                                        type=ASTType.NEWLINE,
                                        token=Token(
                                            "simple_multi_line_functions.sigil", 8, 26, TokenIndentation.NEWLINE, "\n"
                                        ),
                                    ),
                                    ASTNode(
                                        type=ASTType.DEDENT,
                                        token=Token(
                                            "simple_multi_line_functions.sigil", 8, 1, TokenIndentation.DEDENT, ""
                                        ),
                                    ),
                                ],
                            )
                        ],
                        token=Token("simple_multi_line_functions.sigil", 7, 4, TokenKeyword.IF, "if"),
                    ),
                    ASTNode(
                        type=ASTType.DEDENT,
                        token=Token("simple_multi_line_functions.sigil", 8, 1, TokenIndentation.DEDENT, ""),
                    ),
                ],
            ),
            ASTNode(
                type=ASTType.EOF,
                token=Token("simple_multi_line_functions.sigil", 8, 1, TokenIndentation.EOF, ""),
            ),
        ],
    }
    assert ast == expected_ast

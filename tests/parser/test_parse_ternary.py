from textwrap import dedent

import pytest

from src.lexer import (
    Lexer,
    Token,
    TokenAnnotationTypes,
    TokenIdentifier,
    TokenKeyword,
    TokenLiteral,
    TokenOperator,
)
from src.parser import ASTDeclaration, ASTFunctionDeclaration, ASTNode, ASTType, Parser


def test_ternary_try_keeps_following_function_at_module_scope():
    source = """effect Choice:
    fn check() -> Result[int32, int32]:
        ...

fn choose(flag: bool) -> Result[int32, int32] & {Choice}:
    return flag ? Ok(try perform Choice.check()) : Ok(9)

fn main() -> None:
    print(1)
"""
    ast = Parser(Lexer("ternary_try.sl", source.splitlines()).tokenize()).parse()

    assert [node.type for node in ast["body"]] == [
        ASTType.EFFECT_DECLARATION,
        ASTType.FUNCTION_DECLARATION,
        ASTType.MAIN_DECLARATION,
    ]
    assert len(ast["body"][1].children) == 1


def test_parse_simple_ternary():
    code = dedent(
        """
        fn main() -> None:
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
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(
                    name="main",
                    params=[],
                    return_type=TokenAnnotationTypes.NONE,
                ),
                children=[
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
                                ],
                                token=Token("simple_ternary.sigil", 4, 25, TokenOperator.QUESTION, "?"),
                            ),
                        ],
                        token=Token("simple_ternary.sigil", 4, 8, TokenIdentifier.IDENTIFIER, "total"),
                    ),
                ],
                token=Token("simple_ternary.sigil", 2, 0, TokenKeyword.FN, "fn"),
            ),
        ],
    }
    assert ast == expected_ast


def test_parse_complex_ternary():
    code = dedent(
        """
        fn main() -> None:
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
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(
                    name="main",
                    params=[],
                    return_type=TokenAnnotationTypes.NONE,
                ),
                children=[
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
                                ],
                                token=Token("complex_ternary.sigil", 6, 4, TokenKeyword.IF, "if"),
                            )
                        ],
                        token=Token("complex_ternary.sigil", 6, 4, TokenKeyword.IF, "if"),
                    ),
                ],
                token=Token("complex_ternary.sigil", 2, 0, TokenKeyword.FN, "fn"),
            ),
        ],
    }
    assert ast == expected_ast


def test_multiline_ternary_preserves_outer_block(parse):
    # docs/examples/01-basics/04-operators.sl: continuation indentation cannot extend a block.
    ast = parse(
        "fn main() -> int32:\n    if false:\n        let x: int32 = (true ?\n            1 : 2\n    )\n    return 7\n"
    )
    assert [statement.type for statement in ast["body"][0].children] == [
        ASTType.CONDITIONAL_STATEMENT,
        ASTType.RETURN_STATEMENT,
    ]


def test_multiline_ternary_preserves_following_function(parse):
    # docs/examples/01-basics/04-operators.sl: delimiter layout does not nest the next function.
    ast = parse("fn first() -> int32:\n    return (true ?\n        1 : 2\n)\nfn main() -> int32:\n    return first()\n")
    assert [statement.type for statement in ast["body"]] == [ASTType.FUNCTION_DECLARATION, ASTType.MAIN_DECLARATION]


@pytest.mark.parametrize(
    "expression",
    [
        "print(true ?\n        1 : 2\n    )",
        "let x = [true ?\n        1 : 2\n    ]",
        "let x = (0, true ?\n        1 : 2\n    )",
    ],
)
def test_multiline_ternary_in_delimiters(parse, expression):
    # docs/examples/01-basics/04-operators.sl: grouped ternaries retain their enclosing delimiters.
    parse("fn main() -> None:\n    " + expression + "\n")


def test_grouped_multiline_ternary_with_dedented_closing_parenthesis(parse):
    # docs/examples/01-basics/03-control-flow.sl: grouped expressions can span lines.
    parse("fn main() -> int32:\n    return (true ?\n        1 : 2\n    )\n")


def test_parse_multi_line_complex_ternary():
    code = dedent(
        """
        fn main() -> None:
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
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(
                    name="main",
                    params=[],
                    return_type=TokenAnnotationTypes.NONE,
                ),
                children=[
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
                                                type=ASTType.INTEGER_LITERAL,
                                                value="10",
                                                token=Token("complex_ternary.sigil", 6, 14, TokenLiteral.INTEGER, "10"),
                                            ),
                                        ],
                                        token=Token("complex_ternary.sigil", 5, 15, TokenOperator.QUESTION, "?"),
                                    ),
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="20",
                                        token=Token("complex_ternary.sigil", 7, 10, TokenLiteral.INTEGER, "20"),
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
                                ],
                                token=Token("complex_ternary.sigil", 8, 4, TokenKeyword.IF, "if"),
                            )
                        ],
                        token=Token("complex_ternary.sigil", 8, 4, TokenKeyword.IF, "if"),
                    ),
                ],
                token=Token("complex_ternary.sigil", 2, 0, TokenKeyword.FN, "fn"),
            ),
        ],
    }
    assert ast == expected_ast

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
                                token=Token("simple_ternary.sigil", 3, 20, TokenLiteral.INTEGER, "3"),
                            )
                        ],
                        token=Token("simple_ternary.sigil", 3, 9, TokenIdentifier.IDENTIFIER, "a"),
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
                                        token=Token("simple_ternary.sigil", 4, 24, TokenIdentifier.IDENTIFIER, "a"),
                                    ),
                                    ASTNode(
                                        type=ASTType.LOGICAL_EXPRESSION,
                                        value=TokenOperator.LESS_EQUAL,
                                        children=[
                                            ASTNode(
                                                type=ASTType.IDENTIFIER,
                                                value="a",
                                                token=Token(
                                                    "simple_ternary.sigil", 4, 28, TokenIdentifier.IDENTIFIER, "a"
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="3",
                                                token=Token("simple_ternary.sigil", 4, 33, TokenLiteral.INTEGER, "3"),
                                            ),
                                        ],
                                        token=Token("simple_ternary.sigil", 4, 30, TokenOperator.LESS_EQUAL, "<="),
                                    ),
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="10",
                                        token=Token("simple_ternary.sigil", 4, 37, TokenLiteral.INTEGER, "10"),
                                    ),
                                ],
                                token=Token("simple_ternary.sigil", 4, 26, TokenOperator.QUESTION, "?"),
                            ),
                        ],
                        token=Token("simple_ternary.sigil", 4, 9, TokenIdentifier.IDENTIFIER, "total"),
                    ),
                ],
                token=Token("simple_ternary.sigil", 2, 1, TokenKeyword.FN, "fn"),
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
                                token=Token("complex_ternary.sigil", 3, 20, TokenLiteral.INTEGER, "3"),
                            )
                        ],
                        token=Token("complex_ternary.sigil", 3, 9, TokenIdentifier.IDENTIFIER, "a"),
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
                                        token=Token("complex_ternary.sigil", 4, 24, TokenIdentifier.IDENTIFIER, "a"),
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
                                                            28,
                                                            TokenIdentifier.IDENTIFIER,
                                                            "a",
                                                        ),
                                                    ),
                                                    ASTNode(
                                                        type=ASTType.INTEGER_LITERAL,
                                                        value="3",
                                                        token=Token(
                                                            "complex_ternary.sigil", 4, 33, TokenLiteral.INTEGER, "3"
                                                        ),
                                                    ),
                                                ],
                                                token=Token(
                                                    "complex_ternary.sigil", 4, 30, TokenOperator.LESS_EQUAL, "<="
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="5",
                                                token=Token("complex_ternary.sigil", 4, 37, TokenLiteral.INTEGER, "5"),
                                            ),
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="10",
                                                token=Token("complex_ternary.sigil", 4, 41, TokenLiteral.INTEGER, "10"),
                                            ),
                                        ],
                                        token=Token("complex_ternary.sigil", 4, 35, TokenOperator.QUESTION, "?"),
                                    ),
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="20",
                                        token=Token("complex_ternary.sigil", 4, 46, TokenLiteral.INTEGER, "20"),
                                    ),
                                ],
                                token=Token("complex_ternary.sigil", 4, 26, TokenOperator.QUESTION, "?"),
                            ),
                        ],
                        token=Token("complex_ternary.sigil", 4, 9, TokenIdentifier.IDENTIFIER, "total"),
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
                                            token=Token("complex_ternary.sigil", 6, 8, TokenIdentifier.IDENTIFIER, "a"),
                                        ),
                                        ASTNode(
                                            type=ASTType.INTEGER_LITERAL,
                                            value="3",
                                            token=Token("complex_ternary.sigil", 6, 13, TokenLiteral.INTEGER, "3"),
                                        ),
                                    ],
                                    token=Token("complex_ternary.sigil", 6, 10, TokenOperator.LESS_EQUAL, "<="),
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
                                                    15,
                                                    TokenLiteral.STRING,
                                                    "a is less than or equal to 3",
                                                ),
                                            )
                                        ],
                                        token=Token("complex_ternary.sigil", 7, 9, TokenIdentifier.IDENTIFIER, "print"),
                                    ),
                                ],
                                token=Token("complex_ternary.sigil", 6, 5, TokenKeyword.IF, "if"),
                            )
                        ],
                        token=Token("complex_ternary.sigil", 6, 5, TokenKeyword.IF, "if"),
                    ),
                ],
                token=Token("complex_ternary.sigil", 2, 1, TokenKeyword.FN, "fn"),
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
                                token=Token("complex_ternary.sigil", 3, 20, TokenLiteral.INTEGER, "3"),
                            )
                        ],
                        token=Token("complex_ternary.sigil", 3, 9, TokenIdentifier.IDENTIFIER, "a"),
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
                                        token=Token("complex_ternary.sigil", 4, 24, TokenIdentifier.IDENTIFIER, "a"),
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
                                                            9,
                                                            TokenIdentifier.IDENTIFIER,
                                                            "a",
                                                        ),
                                                    ),
                                                    ASTNode(
                                                        type=ASTType.INTEGER_LITERAL,
                                                        value="3",
                                                        token=Token(
                                                            "complex_ternary.sigil", 5, 14, TokenLiteral.INTEGER, "3"
                                                        ),
                                                    ),
                                                ],
                                                token=Token(
                                                    "complex_ternary.sigil", 5, 11, TokenOperator.LESS_EQUAL, "<="
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="5",
                                                token=Token("complex_ternary.sigil", 5, 18, TokenLiteral.INTEGER, "5"),
                                            ),
                                            ASTNode(
                                                type=ASTType.INTEGER_LITERAL,
                                                value="10",
                                                token=Token("complex_ternary.sigil", 6, 15, TokenLiteral.INTEGER, "10"),
                                            ),
                                        ],
                                        token=Token("complex_ternary.sigil", 5, 16, TokenOperator.QUESTION, "?"),
                                    ),
                                    ASTNode(
                                        type=ASTType.INTEGER_LITERAL,
                                        value="20",
                                        token=Token("complex_ternary.sigil", 7, 11, TokenLiteral.INTEGER, "20"),
                                    ),
                                ],
                                token=Token("complex_ternary.sigil", 4, 26, TokenOperator.QUESTION, "?"),
                            ),
                        ],
                        token=Token("complex_ternary.sigil", 4, 9, TokenIdentifier.IDENTIFIER, "total"),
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
                                            token=Token("complex_ternary.sigil", 8, 8, TokenIdentifier.IDENTIFIER, "a"),
                                        ),
                                        ASTNode(
                                            type=ASTType.INTEGER_LITERAL,
                                            value="3",
                                            token=Token("complex_ternary.sigil", 8, 13, TokenLiteral.INTEGER, "3"),
                                        ),
                                    ],
                                    token=Token("complex_ternary.sigil", 8, 10, TokenOperator.LESS_EQUAL, "<="),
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
                                                    15,
                                                    TokenLiteral.STRING,
                                                    "a is less than or equal to 3",
                                                ),
                                            )
                                        ],
                                        token=Token("complex_ternary.sigil", 9, 9, TokenIdentifier.IDENTIFIER, "print"),
                                    ),
                                ],
                                token=Token("complex_ternary.sigil", 8, 5, TokenKeyword.IF, "if"),
                            )
                        ],
                        token=Token("complex_ternary.sigil", 8, 5, TokenKeyword.IF, "if"),
                    ),
                ],
                token=Token("complex_ternary.sigil", 2, 1, TokenKeyword.FN, "fn"),
            ),
        ],
    }
    assert ast == expected_ast

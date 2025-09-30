from textwrap import dedent

from src.lexer import (
    Lexer,
    Token,
    TokenAnnotationTypes,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenLiteral,
)
from src.parser import ASTDeclaration, ASTFunctionDeclaration, ASTNode, ASTType, Parser


def test_parser_simple_strings():
    code = dedent(
        """
        fn main() -> none:
            let greeting: string = 'Hello, World!'
        """
    )

    lexer = Lexer(filename="simple_strings.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.NEWLINE,
                token=Token("simple_strings.sigil", 1, 1, TokenIndentation.NEWLINE, "\n"),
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
                        token=Token("simple_strings.sigil", 2, 17, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.INDENT,
                        token=Token("simple_strings.sigil", 3, 1, TokenIndentation.INDENT, "    "),
                    ),
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="greeting", var_type=TokenAnnotationTypes.STRING),
                        children=[
                            ASTNode(
                                type=ASTType.STRING_LITERAL,
                                value="Hello, World!",
                                token=Token("simple_strings.sigil", 3, 27, TokenLiteral.STRING, "Hello, World!"),
                            ),
                        ],
                        token=Token("simple_strings.sigil", 3, 8, TokenIdentifier.IDENTIFIER, "greeting"),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_strings.sigil", 3, 41, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.DEDENT,
                        token=Token("simple_strings.sigil", 3, 1, TokenIndentation.DEDENT, ""),
                    ),
                ],
                token=Token("simple_strings.sigil", 2, 0, TokenKeyword.FN, "fn"),
            ),
            ASTNode(
                type=ASTType.EOF,
                token=Token("simple_strings.sigil", 3, 1, TokenIndentation.EOF, ""),
            ),
        ],
    }
    assert ast == expected_ast


def test_parser_empty_string():
    code = dedent(
        """
        fn main() -> string:
            let empty: string = ''
            return empty
        """
    )

    lexer = Lexer(filename="empty_string.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.NEWLINE,
                token=Token("empty_string.sigil", 1, 1, TokenIndentation.NEWLINE, "\n"),
            ),
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(
                    name=TokenKeyword.MAIN,
                    params=[],
                    return_type=TokenAnnotationTypes.STRING,
                ),
                children=[
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("empty_string.sigil", 2, 19, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.INDENT,
                        token=Token("empty_string.sigil", 3, 1, TokenIndentation.INDENT, "    "),
                    ),
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="empty", var_type=TokenAnnotationTypes.STRING),
                        children=[
                            ASTNode(
                                type=ASTType.STRING_LITERAL,
                                value="",
                                token=Token("empty_string.sigil", 3, 24, TokenLiteral.STRING, ""),
                            ),
                        ],
                        token=Token("empty_string.sigil", 3, 8, TokenIdentifier.IDENTIFIER, "empty"),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("empty_string.sigil", 3, 25, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.RETURN_STATEMENT,
                        value=TokenKeyword.RETURN,
                        children=[
                            ASTNode(
                                type=ASTType.IDENTIFIER,
                                value="empty",
                                token=Token("empty_string.sigil", 4, 11, TokenIdentifier.IDENTIFIER, "empty"),
                            ),
                        ],
                        token=Token("empty_string.sigil", 4, 4, TokenKeyword.RETURN, "return"),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("empty_string.sigil", 4, 15, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.DEDENT,
                        token=Token("empty_string.sigil", 4, 1, TokenIndentation.DEDENT, ""),
                    ),
                ],
                token=Token("empty_string.sigil", 2, 0, TokenKeyword.FN, "fn"),
            ),
            ASTNode(
                type=ASTType.EOF,
                token=Token("empty_string.sigil", 4, 1, TokenIndentation.EOF, ""),
            ),
        ],
    }
    assert ast == expected_ast


def test_parser_return_string_literal():
    code = dedent(
        """
        fn main() -> string:
            return 'Direct return'
        """
    )

    lexer = Lexer(filename="return_literal.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.NEWLINE,
                token=Token("return_literal.sigil", 1, 1, TokenIndentation.NEWLINE, "\n"),
            ),
            ASTNode(
                type=ASTType.MAIN_DECLARATION,
                value=ASTFunctionDeclaration(
                    name=TokenKeyword.MAIN,
                    params=[],
                    return_type=TokenAnnotationTypes.STRING,
                ),
                children=[
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("return_literal.sigil", 2, 19, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.INDENT,
                        token=Token("return_literal.sigil", 3, 1, TokenIndentation.INDENT, "    "),
                    ),
                    ASTNode(
                        type=ASTType.RETURN_STATEMENT,
                        value=TokenKeyword.RETURN,
                        children=[
                            ASTNode(
                                type=ASTType.STRING_LITERAL,
                                value="Direct return",
                                token=Token("return_literal.sigil", 3, 11, TokenLiteral.STRING, "Direct return"),
                            ),
                        ],
                        token=Token("return_literal.sigil", 3, 4, TokenKeyword.RETURN, "return"),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("return_literal.sigil", 3, 25, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.DEDENT,
                        token=Token("return_literal.sigil", 3, 1, TokenIndentation.DEDENT, ""),
                    ),
                ],
                token=Token("return_literal.sigil", 2, 0, TokenKeyword.FN, "fn"),
            ),
            ASTNode(
                type=ASTType.EOF,
                token=Token("return_literal.sigil", 3, 1, TokenIndentation.EOF, ""),
            ),
        ],
    }
    assert ast == expected_ast


# def test_parser_string_interpolation():
#     code = dedent(
#         """
#         fn main() -> string:
#             let part1: string = 'Hello, '
#             let part2: string = 'World!'
#             let full: string = `{part1} {part2}`
#             return full
#         """
#     )

#     lexer = Lexer(filename="string_concat.sigil", lines=code.splitlines())
#     tokens = lexer.tokenize()

#     parser = Parser(tokens)
#     ast = parser.parse()

#     expected_ast = {
#         "type": ASTType.PROGRAM,
#         "body": [
#             ASTNode(
#                 type=ASTType.MAIN_DECLARATION,
#                 value=ASTFunctionDeclaration(
#                     name=TokenKeyword.MAIN,
#                     params=[],
#                     return_type=TokenAnnotationTypes.STRING,
#                 ),
#                 children=[
#                     ASTNode(
#                         type=ASTType.VARIABLE_DECLARATION,
#                         value=ASTDeclaration(name="part1", var_type=TokenAnnotationTypes.STRING),
#                         children=[
#                             ASTNode(type=ASTType.STRING_LITERAL, value="Hello, "),
#                         ],
#                     ),
#                     ASTNode(type=ASTType.NEWLINE),
#                     ASTNode(
#                         type=ASTType.VARIABLE_DECLARATION,
#                         value=ASTDeclaration(name="part2", var_type=TokenAnnotationTypes.STRING),
#                         children=[
#                             ASTNode(type=ASTType.STRING_LITERAL, value="World!"),
#                         ],
#                     ),
#                     ASTNode(type=ASTType.NEWLINE),
#                     ASTNode(
#                         type=ASTType.VARIABLE_DECLARATION,
#                         value=ASTDeclaration(name="full", var_type=TokenAnnotationTypes.STRING),
#                         children=[
#                             ASTNode(
#                                 type=ASTType.STRING_CONCATENATION,
#                                 children=[
#                                     ASTNode(type=ASTType.IDENTIFIER, value="part1"),
#                                     ASTNode(type=ASTType.STRING_LITERAL, value=" "),
#                                     ASTNode(type=ASTType.IDENTIFIER, value="part2"),
#                                 ],
#                             ),
#                         ],
#                     ),
#                     ASTNode(type=ASTType.NEWLINE),
#                     ASTNode(
#                         type=ASTType.RETURN_STATEMENT,
#                         value=TokenKeyword.RETURN,
#                         children=[
#                             ASTNode(type=ASTType.IDENTIFIER, value="full"),
#                         ],
#                     ),
#                     ASTNode(type=ASTType.NEWLINE),
#                 ],
#             ),
#             ASTNode(type=ASTType.EOF),
#         ],
#     }
#     assert ast == expected_ast

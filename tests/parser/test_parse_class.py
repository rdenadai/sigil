from textwrap import dedent

from src.lexer import (
    Lexer,
    Token,
    TokenAnnotationTypes,
    TokenDelimiter,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenLiteral,
    TokenOperator,
)
from src.parser import (
    ASTClassAttribute,
    ASTClassMethod,
    ASTDeclaration,
    ASTFunctionDeclaration,
    ASTNode,
    ASTType,
    ASTTypeValue,
    Parser,
)


def test_parse_simple_class_example():
    code = dedent(
        """
        class Point:
            pub x: float64
            pub y: float64

            fn new(x: float64, y: float64) -> Point:
                self.x = x
                self.y = y

            fn move(dx: float64, dy: float64) -> none:
                self.x = self.x + dx
                self.y = self.y + dy
        
            fn display() -> none:
                print(`Point({self.x}, {self.y})`)
        
        fn main() -> none:
            let p: Point = Point(3.0, 4.0)
            p.move(1.0, 2.0)
            p.display()
        """
    )

    lexer = Lexer(filename="simple_class_example.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.NEWLINE,
                token=Token("simple_class_example.sigil", 1, 1, TokenIndentation.NEWLINE, "\n"),
            ),
            ASTNode(
                type=ASTType.CLASS_DECLARATION,
                value="Point",
                children=[
                    ASTNode(
                        type=ASTType.INDENT,
                        token=Token("simple_class_example.sigil", 3, 1, TokenIndentation.INDENT, "    "),
                    ),
                    ASTNode(
                        type=ASTType.CLASS_ATTRIBUTE,
                        value=ASTClassAttribute(
                            name="x",
                            attr_type=TokenAnnotationTypes.FLOAT64,
                            is_static=False,
                            is_pub=True,
                            is_const=False,
                        ),
                        children=[ASTNode(type=ASTType.NONE_LITERAL)],
                        token=Token("simple_class_example.sigil", 3, 8, TokenIdentifier.IDENTIFIER, "x"),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_class_example.sigil", 3, 17, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.CLASS_ATTRIBUTE,
                        value=ASTClassAttribute(
                            name="y",
                            attr_type=TokenAnnotationTypes.FLOAT64,
                            is_static=False,
                            is_pub=True,
                            is_const=False,
                        ),
                        children=[ASTNode(type=ASTType.NONE_LITERAL)],
                        token=Token("simple_class_example.sigil", 4, 8, TokenIdentifier.IDENTIFIER, "y"),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_class_example.sigil", 4, 17, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_class_example.sigil", 5, 1, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.CLASS_METHOD,
                        value=ASTClassMethod(
                            fn=ASTFunctionDeclaration(
                                name="new",
                                params=[
                                    ASTTypeValue(name="x", value=TokenAnnotationTypes.FLOAT64),
                                    ASTTypeValue(name="y", value=TokenAnnotationTypes.FLOAT64),
                                ],
                                return_type=TokenAnnotationTypes.OBJECT,
                            ),
                            is_static=False,
                            is_pub=False,
                        ),
                        children=[
                            ASTNode(
                                type=ASTType.NEWLINE,
                                token=Token("simple_class_example.sigil", 6, 43, TokenIndentation.NEWLINE, "\n"),
                            ),
                            ASTNode(
                                type=ASTType.INDENT,
                                token=Token("simple_class_example.sigil", 7, 1, TokenIndentation.INDENT, "        "),
                            ),
                            ASTNode(
                                type=ASTType.ASSIGNMENT_EXPRESSION,
                                children=[
                                    ASTNode(
                                        type=ASTType.CLASS_MEMBER_ACCESS,
                                        value="self",
                                        children=[
                                            ASTNode(
                                                type=ASTType.CLASS_MEMBER_ACCESS,
                                                value="x",
                                                token=Token(
                                                    "simple_class_example.sigil", 7, 13, TokenIdentifier.IDENTIFIER, "x"
                                                ),
                                            )
                                        ],
                                        token=Token("simple_class_example.sigil", 7, 8, TokenKeyword.SELF, "self"),
                                    ),
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="x",
                                        token=Token(
                                            "simple_class_example.sigil", 7, 17, TokenIdentifier.IDENTIFIER, "x"
                                        ),
                                    ),
                                ],
                                token=Token("simple_class_example.sigil", 7, 15, TokenOperator.EQUAL, "="),
                            ),
                            ASTNode(
                                type=ASTType.NEWLINE,
                                token=Token("simple_class_example.sigil", 7, 17, TokenIndentation.NEWLINE, "\n"),
                            ),
                            ASTNode(
                                type=ASTType.ASSIGNMENT_EXPRESSION,
                                children=[
                                    ASTNode(
                                        type=ASTType.CLASS_MEMBER_ACCESS,
                                        value="self",
                                        children=[
                                            ASTNode(
                                                type=ASTType.CLASS_MEMBER_ACCESS,
                                                value="y",
                                                token=Token(
                                                    "simple_class_example.sigil", 8, 13, TokenIdentifier.IDENTIFIER, "y"
                                                ),
                                            )
                                        ],
                                        token=Token("simple_class_example.sigil", 8, 8, TokenKeyword.SELF, "self"),
                                    ),
                                    ASTNode(
                                        type=ASTType.IDENTIFIER,
                                        value="y",
                                        token=Token(
                                            "simple_class_example.sigil", 8, 17, TokenIdentifier.IDENTIFIER, "y"
                                        ),
                                    ),
                                ],
                                token=Token("simple_class_example.sigil", 8, 15, TokenOperator.EQUAL, "="),
                            ),
                            ASTNode(
                                type=ASTType.NEWLINE,
                                token=Token("simple_class_example.sigil", 8, 17, TokenIndentation.NEWLINE, "\n"),
                            ),
                            ASTNode(
                                type=ASTType.NEWLINE,
                                token=Token("simple_class_example.sigil", 9, 1, TokenIndentation.NEWLINE, "\n"),
                            ),
                            ASTNode(
                                type=ASTType.DEDENT,
                                token=Token("simple_class_example.sigil", 10, 1, TokenIndentation.DEDENT, ""),
                            ),
                        ],
                        token=Token("simple_class_example.sigil", 6, 4, TokenKeyword.FN, "fn"),
                    ),
                    ASTNode(
                        type=ASTType.CLASS_METHOD,
                        value=ASTClassMethod(
                            fn=ASTFunctionDeclaration(
                                name="move",
                                params=[
                                    ASTTypeValue(name="dx", value=TokenAnnotationTypes.FLOAT64),
                                    ASTTypeValue(name="dy", value=TokenAnnotationTypes.FLOAT64),
                                ],
                                return_type=TokenAnnotationTypes.NONE,
                            ),
                            is_static=False,
                            is_pub=False,
                        ),
                        children=[
                            ASTNode(
                                type=ASTType.NEWLINE,
                                token=Token("simple_class_example.sigil", 10, 45, TokenIndentation.NEWLINE, "\n"),
                            ),
                            ASTNode(
                                type=ASTType.INDENT,
                                token=Token("simple_class_example.sigil", 11, 1, TokenIndentation.INDENT, "        "),
                            ),
                            ASTNode(
                                type=ASTType.ASSIGNMENT_EXPRESSION,
                                children=[
                                    ASTNode(
                                        type=ASTType.CLASS_MEMBER_ACCESS,
                                        value="self",
                                        children=[
                                            ASTNode(
                                                type=ASTType.CLASS_MEMBER_ACCESS,
                                                value="x",
                                                token=Token(
                                                    "simple_class_example.sigil",
                                                    11,
                                                    13,
                                                    TokenIdentifier.IDENTIFIER,
                                                    "x",
                                                ),
                                            )
                                        ],
                                        token=Token("simple_class_example.sigil", 11, 8, TokenKeyword.SELF, "self"),
                                    ),
                                    ASTNode(
                                        type=ASTType.BINARY_EXPRESSION,
                                        value="+",
                                        children=[
                                            ASTNode(
                                                type=ASTType.CLASS_MEMBER_ACCESS,
                                                value="self",
                                                children=[
                                                    ASTNode(
                                                        type=ASTType.CLASS_MEMBER_ACCESS,
                                                        value="x",
                                                        token=Token(
                                                            "simple_class_example.sigil",
                                                            11,
                                                            22,
                                                            TokenIdentifier.IDENTIFIER,
                                                            "x",
                                                        ),
                                                    )
                                                ],
                                                token=Token(
                                                    "simple_class_example.sigil", 11, 17, TokenKeyword.SELF, "self"
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.IDENTIFIER,
                                                value="dx",
                                                token=Token(
                                                    "simple_class_example.sigil",
                                                    11,
                                                    26,
                                                    TokenIdentifier.IDENTIFIER,
                                                    "dx",
                                                ),
                                            ),
                                        ],
                                        token=Token("simple_class_example.sigil", 11, 24, TokenOperator.PLUS, "+"),
                                    ),
                                ],
                                token=Token("simple_class_example.sigil", 11, 15, TokenOperator.EQUAL, "="),
                            ),
                            ASTNode(
                                type=ASTType.NEWLINE,
                                token=Token("simple_class_example.sigil", 11, 27, TokenIndentation.NEWLINE, "\n"),
                            ),
                            ASTNode(
                                type=ASTType.ASSIGNMENT_EXPRESSION,
                                children=[
                                    ASTNode(
                                        type=ASTType.CLASS_MEMBER_ACCESS,
                                        value="self",
                                        children=[
                                            ASTNode(
                                                type=ASTType.CLASS_MEMBER_ACCESS,
                                                value="y",
                                                token=Token(
                                                    "simple_class_example.sigil",
                                                    12,
                                                    13,
                                                    TokenIdentifier.IDENTIFIER,
                                                    "y",
                                                ),
                                            )
                                        ],
                                        token=Token("simple_class_example.sigil", 12, 8, TokenKeyword.SELF, "self"),
                                    ),
                                    ASTNode(
                                        type=ASTType.BINARY_EXPRESSION,
                                        value="+",
                                        children=[
                                            ASTNode(
                                                type=ASTType.CLASS_MEMBER_ACCESS,
                                                value="self",
                                                children=[
                                                    ASTNode(
                                                        type=ASTType.CLASS_MEMBER_ACCESS,
                                                        value="y",
                                                        token=Token(
                                                            "simple_class_example.sigil",
                                                            12,
                                                            22,
                                                            TokenIdentifier.IDENTIFIER,
                                                            "y",
                                                        ),
                                                    )
                                                ],
                                                token=Token(
                                                    "simple_class_example.sigil", 12, 17, TokenKeyword.SELF, "self"
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.IDENTIFIER,
                                                value="dy",
                                                token=Token(
                                                    "simple_class_example.sigil",
                                                    12,
                                                    26,
                                                    TokenIdentifier.IDENTIFIER,
                                                    "dy",
                                                ),
                                            ),
                                        ],
                                        token=Token("simple_class_example.sigil", 12, 24, TokenOperator.PLUS, "+"),
                                    ),
                                ],
                                token=Token("simple_class_example.sigil", 12, 15, TokenOperator.EQUAL, "="),
                            ),
                            ASTNode(
                                type=ASTType.NEWLINE,
                                token=Token("simple_class_example.sigil", 12, 27, TokenIndentation.NEWLINE, "\n"),
                            ),
                            ASTNode(
                                type=ASTType.NEWLINE,
                                token=Token("simple_class_example.sigil", 13, 1, TokenIndentation.NEWLINE, "\n"),
                            ),
                            ASTNode(
                                type=ASTType.DEDENT,
                                token=Token("simple_class_example.sigil", 14, 1, TokenIndentation.DEDENT, ""),
                            ),
                        ],
                        token=Token("simple_class_example.sigil", 10, 4, TokenKeyword.FN, "fn"),
                    ),
                    ASTNode(
                        type=ASTType.CLASS_METHOD,
                        value=ASTClassMethod(
                            fn=ASTFunctionDeclaration(
                                name="display",
                                params=[],
                                return_type=TokenAnnotationTypes.NONE,
                            ),
                            is_static=False,
                            is_pub=False,
                        ),
                        children=[
                            ASTNode(
                                type=ASTType.NEWLINE,
                                token=Token("simple_class_example.sigil", 14, 24, TokenIndentation.NEWLINE, "\n"),
                            ),
                            ASTNode(
                                type=ASTType.INDENT,
                                token=Token("simple_class_example.sigil", 15, 1, TokenIndentation.INDENT, "        "),
                            ),
                            ASTNode(
                                type=ASTType.CALL_EXPRESSION,
                                value="print",
                                children=[
                                    ASTNode(
                                        type=ASTType.STRING_TEMPLATE,
                                        children=[
                                            ASTNode(
                                                type=ASTType.STRING_LITERAL,
                                                value="Point(",
                                                token=Token(
                                                    "simple_class_example.sigil", 15, 9, TokenLiteral.STRING, "Point("
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.CLASS_MEMBER_ACCESS,
                                                value="self",
                                                children=[
                                                    ASTNode(
                                                        type=ASTType.CLASS_MEMBER_ACCESS,
                                                        value="x",
                                                        token=Token(
                                                            "simple_class_example.sigil",
                                                            15,
                                                            14,
                                                            TokenIdentifier.IDENTIFIER,
                                                            "x",
                                                        ),
                                                    )
                                                ],
                                                token=Token(
                                                    "simple_class_example.sigil", 15, 9, TokenKeyword.SELF, "self"
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.STRING_LITERAL,
                                                value=", ",
                                                token=Token(
                                                    "simple_class_example.sigil", 15, 22, TokenLiteral.STRING, ", "
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.CLASS_MEMBER_ACCESS,
                                                value="self",
                                                children=[
                                                    ASTNode(
                                                        type=ASTType.CLASS_MEMBER_ACCESS,
                                                        value="y",
                                                        token=Token(
                                                            "simple_class_example.sigil",
                                                            15,
                                                            27,
                                                            TokenIdentifier.IDENTIFIER,
                                                            "y",
                                                        ),
                                                    )
                                                ],
                                                token=Token(
                                                    "simple_class_example.sigil", 15, 22, TokenKeyword.SELF, "self"
                                                ),
                                            ),
                                            ASTNode(
                                                type=ASTType.STRING_LITERAL,
                                                value=")",
                                                token=Token(
                                                    "simple_class_example.sigil", 15, 32, TokenLiteral.STRING, ")"
                                                ),
                                            ),
                                        ],
                                        token=Token(
                                            "simple_class_example.sigil", 15, 14, TokenDelimiter.BACKSTICK, "`"
                                        ),
                                    )
                                ],
                                token=Token("simple_class_example.sigil", 15, 8, TokenIdentifier.IDENTIFIER, "print"),
                            ),
                            ASTNode(
                                type=ASTType.NEWLINE,
                                token=Token("simple_class_example.sigil", 15, 41, TokenIndentation.NEWLINE, "\n"),
                            ),
                            ASTNode(
                                type=ASTType.NEWLINE,
                                token=Token("simple_class_example.sigil", 16, 1, TokenIndentation.NEWLINE, "\n"),
                            ),
                            ASTNode(
                                type=ASTType.DEDENT,
                                token=Token("simple_class_example.sigil", 17, 1, TokenIndentation.DEDENT, ""),
                            ),
                        ],
                        token=Token("simple_class_example.sigil", 14, 4, TokenKeyword.FN, "fn"),
                    ),
                    ASTNode(
                        type=ASTType.DEDENT,
                        token=Token("simple_class_example.sigil", 17, 1, TokenIndentation.DEDENT, ""),
                    ),
                ],
                token=Token("simple_class_example.sigil", 2, 0, TokenKeyword.CLASS, "class"),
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
                        token=Token("simple_class_example.sigil", 17, 17, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.INDENT,
                        token=Token("simple_class_example.sigil", 18, 1, TokenIndentation.INDENT, "    "),
                    ),
                    ASTNode(
                        type=ASTType.VARIABLE_DECLARATION,
                        value=ASTDeclaration(name="p", var_type=TokenAnnotationTypes.OBJECT),
                        children=[
                            ASTNode(
                                type=ASTType.CALL_EXPRESSION,
                                value="Point",
                                children=[
                                    ASTNode(
                                        type=ASTType.FLOAT_LITERAL,
                                        value="3.0",
                                        token=Token("simple_class_example.sigil", 18, 25, TokenLiteral.FLOAT, "3.0"),
                                    ),
                                    ASTNode(
                                        type=ASTType.FLOAT_LITERAL,
                                        value="4.0",
                                        token=Token("simple_class_example.sigil", 18, 30, TokenLiteral.FLOAT, "4.0"),
                                    ),
                                ],
                                token=Token("simple_class_example.sigil", 18, 19, TokenIdentifier.IDENTIFIER, "Point"),
                            ),
                        ],
                        token=Token("simple_class_example.sigil", 18, 8, TokenIdentifier.IDENTIFIER, "p"),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_class_example.sigil", 18, 33, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.CLASS_MEMBER_ACCESS,
                        value="p",
                        children=[
                            ASTNode(
                                type=ASTType.CALL_EXPRESSION,
                                value="move",
                                children=[
                                    ASTNode(
                                        type=ASTType.FLOAT_LITERAL,
                                        value="1.0",
                                        token=Token("simple_class_example.sigil", 19, 11, TokenLiteral.FLOAT, "1.0"),
                                    ),
                                    ASTNode(
                                        type=ASTType.FLOAT_LITERAL,
                                        value="2.0",
                                        token=Token("simple_class_example.sigil", 19, 16, TokenLiteral.FLOAT, "2.0"),
                                    ),
                                ],
                                token=Token("simple_class_example.sigil", 19, 6, TokenIdentifier.IDENTIFIER, "move"),
                            )
                        ],
                        token=Token("simple_class_example.sigil", 19, 4, TokenIdentifier.IDENTIFIER, "p"),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_class_example.sigil", 19, 19, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.CLASS_MEMBER_ACCESS,
                        value="p",
                        children=[
                            ASTNode(
                                type=ASTType.CALL_EXPRESSION,
                                value="display",
                                children=[],
                                token=Token("simple_class_example.sigil", 20, 6, TokenIdentifier.IDENTIFIER, "display"),
                            )
                        ],
                        token=Token("simple_class_example.sigil", 20, 4, TokenIdentifier.IDENTIFIER, "p"),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token("simple_class_example.sigil", 20, 14, TokenIndentation.NEWLINE, "\n"),
                    ),
                    ASTNode(
                        type=ASTType.DEDENT,
                        token=Token("simple_class_example.sigil", 20, 1, TokenIndentation.DEDENT, ""),
                    ),
                ],
                token=Token("simple_class_example.sigil", 17, 0, TokenKeyword.FN, "fn"),
            ),
            ASTNode(type=ASTType.EOF, token=Token("simple_class_example.sigil", 20, 1, TokenIndentation.EOF, "")),
        ],
    }

    assert ast == expected_ast


def test_parse_class_with_static_and_const_attributes():
    code = dedent(
        """
        class Config:
            static MAX_CONNECTIONS: int32 = 100
            pub const API_URL: string = 'https://api.example.com'

            fn get_max_connections() -> int32:
                return Config.MAX_CONNECTIONS

            fn get_api_url() -> string:
                return Config.API_URL
        """
    )

    lexer = Lexer(filename="class_with_static_and_const_attributes.sigil", lines=code.splitlines())
    tokens = lexer.tokenize()

    parser = Parser(tokens)
    ast = parser.parse()

    expected_ast = {
        "type": ASTType.PROGRAM,
        "body": [
            ASTNode(
                type=ASTType.NEWLINE,
                token=Token("class_with_static_and_const_attributes.sigil", 1, 1, TokenIndentation.NEWLINE, "\n"),
            ),
            ASTNode(
                type=ASTType.CLASS_DECLARATION,
                value="Config",
                children=[
                    ASTNode(
                        type=ASTType.INDENT,
                        token=Token(
                            "class_with_static_and_const_attributes.sigil", 3, 1, TokenIndentation.INDENT, "    "
                        ),
                    ),
                    ASTNode(
                        type=ASTType.CLASS_ATTRIBUTE,
                        value=ASTClassAttribute(
                            name="MAX_CONNECTIONS",
                            attr_type=TokenAnnotationTypes.INT32,
                            is_static=True,
                            is_pub=False,
                            is_const=False,
                        ),
                        children=[
                            ASTNode(
                                type=ASTType.INTEGER_LITERAL,
                                value="100",
                                token=Token(
                                    "class_with_static_and_const_attributes.sigil", 3, 36, TokenLiteral.INTEGER, "100"
                                ),
                            )
                        ],
                        token=Token(
                            "class_with_static_and_const_attributes.sigil",
                            3,
                            11,
                            TokenIdentifier.IDENTIFIER,
                            "MAX_CONNECTIONS",
                        ),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token(
                            "class_with_static_and_const_attributes.sigil", 3, 38, TokenIndentation.NEWLINE, "\n"
                        ),
                    ),
                    ASTNode(
                        type=ASTType.CLASS_ATTRIBUTE,
                        value=ASTClassAttribute(
                            name="API_URL",
                            attr_type=TokenAnnotationTypes.STRING,
                            is_static=False,
                            is_pub=True,
                            is_const=True,
                        ),
                        children=[
                            ASTNode(
                                type=ASTType.STRING_LITERAL,
                                value="https://api.example.com",
                                token=Token(
                                    "class_with_static_and_const_attributes.sigil",
                                    4,
                                    32,
                                    TokenLiteral.STRING,
                                    "https://api.example.com",
                                ),
                            )
                        ],
                        token=Token(
                            "class_with_static_and_const_attributes.sigil", 4, 14, TokenIdentifier.IDENTIFIER, "API_URL"
                        ),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token(
                            "class_with_static_and_const_attributes.sigil", 4, 56, TokenIndentation.NEWLINE, "\n"
                        ),
                    ),
                    ASTNode(
                        type=ASTType.NEWLINE,
                        token=Token(
                            "class_with_static_and_const_attributes.sigil", 5, 1, TokenIndentation.NEWLINE, "\n"
                        ),
                    ),
                    ASTNode(
                        type=ASTType.CLASS_METHOD,
                        value=ASTClassMethod(
                            fn=ASTFunctionDeclaration(
                                name="get_max_connections",
                                params=[],
                                return_type=TokenAnnotationTypes.INT32,
                            ),
                            is_static=False,
                            is_pub=False,
                        ),
                        children=[
                            ASTNode(
                                type=ASTType.NEWLINE,
                                token=Token(
                                    "class_with_static_and_const_attributes.sigil",
                                    6,
                                    37,
                                    TokenIndentation.NEWLINE,
                                    "\n",
                                ),
                            ),
                            ASTNode(
                                type=ASTType.INDENT,
                                token=Token(
                                    "class_with_static_and_const_attributes.sigil",
                                    7,
                                    1,
                                    TokenIndentation.INDENT,
                                    "        ",
                                ),
                            ),
                            ASTNode(
                                type=ASTType.RETURN_STATEMENT,
                                value=TokenKeyword.RETURN,
                                children=[
                                    ASTNode(
                                        type=ASTType.CLASS_MEMBER_ACCESS,
                                        value="Config",
                                        children=[
                                            ASTNode(
                                                type=ASTType.CLASS_MEMBER_ACCESS,
                                                value="MAX_CONNECTIONS",
                                                token=Token(
                                                    "class_with_static_and_const_attributes.sigil",
                                                    7,
                                                    22,
                                                    TokenIdentifier.IDENTIFIER,
                                                    "MAX_CONNECTIONS",
                                                ),
                                            )
                                        ],
                                        token=Token(
                                            "class_with_static_and_const_attributes.sigil",
                                            7,
                                            15,
                                            TokenIdentifier.IDENTIFIER,
                                            "Config",
                                        ),
                                    )
                                ],
                                token=Token(
                                    "class_with_static_and_const_attributes.sigil", 7, 8, TokenKeyword.RETURN, "return"
                                ),
                            ),
                            ASTNode(
                                type=ASTType.NEWLINE,
                                token=Token(
                                    "class_with_static_and_const_attributes.sigil",
                                    7,
                                    36,
                                    TokenIndentation.NEWLINE,
                                    "\n",
                                ),
                            ),
                            ASTNode(
                                type=ASTType.NEWLINE,
                                token=Token(
                                    "class_with_static_and_const_attributes.sigil", 8, 1, TokenIndentation.NEWLINE, "\n"
                                ),
                            ),
                            ASTNode(
                                type=ASTType.DEDENT,
                                token=Token(
                                    "class_with_static_and_const_attributes.sigil", 9, 1, TokenIndentation.DEDENT, ""
                                ),
                            ),
                        ],
                        token=Token("class_with_static_and_const_attributes.sigil", 6, 4, TokenKeyword.FN, "fn"),
                    ),
                    ASTNode(
                        type=ASTType.CLASS_METHOD,
                        value=ASTClassMethod(
                            fn=ASTFunctionDeclaration(
                                name="get_api_url",
                                params=[],
                                return_type=TokenAnnotationTypes.STRING,
                            ),
                            is_static=False,
                            is_pub=False,
                        ),
                        children=[
                            ASTNode(
                                type=ASTType.NEWLINE,
                                token=Token(
                                    "class_with_static_and_const_attributes.sigil",
                                    9,
                                    30,
                                    TokenIndentation.NEWLINE,
                                    "\n",
                                ),
                            ),
                            ASTNode(
                                type=ASTType.INDENT,
                                token=Token(
                                    "class_with_static_and_const_attributes.sigil",
                                    10,
                                    1,
                                    TokenIndentation.INDENT,
                                    "        ",
                                ),
                            ),
                            ASTNode(
                                type=ASTType.RETURN_STATEMENT,
                                value=TokenKeyword.RETURN,
                                children=[
                                    ASTNode(
                                        type=ASTType.CLASS_MEMBER_ACCESS,
                                        value="Config",
                                        children=[
                                            ASTNode(
                                                type=ASTType.CLASS_MEMBER_ACCESS,
                                                value="API_URL",
                                                token=Token(
                                                    "class_with_static_and_const_attributes.sigil",
                                                    10,
                                                    22,
                                                    TokenIdentifier.IDENTIFIER,
                                                    "API_URL",
                                                ),
                                            )
                                        ],
                                        token=Token(
                                            "class_with_static_and_const_attributes.sigil",
                                            10,
                                            15,
                                            TokenIdentifier.IDENTIFIER,
                                            "Config",
                                        ),
                                    )
                                ],
                                token=Token(
                                    "class_with_static_and_const_attributes.sigil", 10, 8, TokenKeyword.RETURN, "return"
                                ),
                            ),
                            ASTNode(
                                type=ASTType.NEWLINE,
                                token=Token(
                                    "class_with_static_and_const_attributes.sigil",
                                    10,
                                    28,
                                    TokenIndentation.NEWLINE,
                                    "\n",
                                ),
                            ),
                            ASTNode(
                                type=ASTType.DEDENT,
                                token=Token(
                                    "class_with_static_and_const_attributes.sigil", 10, 1, TokenIndentation.DEDENT, ""
                                ),
                            ),
                        ],
                        token=Token("class_with_static_and_const_attributes.sigil", 9, 4, TokenKeyword.FN, "fn"),
                    ),
                    ASTNode(
                        type=ASTType.DEDENT,
                        token=Token("class_with_static_and_const_attributes.sigil", 10, 1, TokenIndentation.DEDENT, ""),
                    ),
                ],
                token=Token("class_with_static_and_const_attributes.sigil", 2, 0, TokenKeyword.CLASS, "class"),
            ),
            ASTNode(
                type=ASTType.EOF,
                token=Token("class_with_static_and_const_attributes.sigil", 10, 1, TokenIndentation.EOF, ""),
            ),
        ],
    }
    assert ast == expected_ast

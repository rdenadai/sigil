"""Module-level parser constants used across the parser mixins.

Kept in a separate module so the cursor, expression, and statement mixins
can import them without dragging the public ``Parser`` class (and its
mixin imports) into a cycle.
"""

from src.lexer import (
    TokenAnnotationTypes,
    TokenIdentifier,
    TokenKeyword,
    TokenLiteral,
    TokenOperator,
)
from src.parser.schema import ASTNode, ASTType

COMPARISON_OPERATORS = {
    TokenOperator.EQUAL_EQUAL,
    TokenOperator.NOT_EQUAL,
    TokenOperator.LESS,
    TokenOperator.LESS_EQUAL,
    TokenOperator.GREATER,
    TokenOperator.GREATER_EQUAL,
}
COMPOUND_ASSIGNMENT_OPERATORS = {
    TokenOperator.PLUS_EQUAL,
    TokenOperator.MINUS_EQUAL,
    TokenOperator.MULTIPLY_EQUAL,
    TokenOperator.DIV_EQUAL,
    TokenOperator.FLOOR_DIV_EQUAL,
    TokenOperator.POWER_EQUAL,
    TokenOperator.MOD_EQUAL,
    TokenOperator.AND_EQUAL,
    TokenOperator.OR_EQUAL,
    TokenOperator.XOR_EQUAL,
    TokenOperator.SHIFT_LEFT_EQUAL,
    TokenOperator.SHIFT_RIGHT_EQUAL,
}
TERM_OPERATORS = {
    TokenOperator.MULTIPLY,
    TokenOperator.DIVIDE,
    TokenOperator.FLOOR_DIV,
    TokenOperator.MOD,
}
COLLECTION_ANNOTATIONS = {
    TokenAnnotationTypes.ARRAY,
    TokenAnnotationTypes.LIST,
    TokenAnnotationTypes.TUPLE,
    TokenAnnotationTypes.SET,
    TokenAnnotationTypes.MAP,
    TokenAnnotationTypes.CALLABLE,
}
TYPE_ANNOTATIONS = set(TokenAnnotationTypes)
# These compare equal to the token types of `string`, `char`, `byte` and `complex`, so look at the class too.
LITERALS_EQUAL_TO_TYPES = {TokenLiteral.STRING, TokenLiteral.CHAR, TokenLiteral.BYTE, TokenLiteral.COMPLEX}
# These are types, and also methods: `set` changes one element of a list, an array, or a map, and `rng.float()` and
# `rng.bool()` draw a value of their type. A migration starts with `migrate`, which no method does.
METHOD_NAMES: set[str] = {
    TokenIdentifier.IDENTIFIER,
    TokenIdentifier.PLACEHOLDER,
    TokenAnnotationTypes.SET,
    TokenAnnotationTypes.FLOAT32,
    TokenAnnotationTypes.BOOL,
    TokenKeyword.MIGRATE,
}
# After a dot no type, junction or declaration can start, so these words are names there: `mask.all()`, `m.var()`, or
# `Port.from(x)` of a refinement type.
MEMBER_NAMES: set[str] = (
    METHOD_NAMES | TYPE_ANNOTATIONS | {TokenKeyword.ALL, TokenKeyword.ANY, TokenKeyword.VAR, TokenKeyword.FROM}
)
TYPE_DEFAULT_FACTORIES = {
    TokenAnnotationTypes.BOOL: lambda: ASTNode(type=ASTType.BOOLEAN_LITERAL, value="false", token=None),
    TokenAnnotationTypes.BYTE: lambda: ASTNode(type=ASTType.BYTE_LITERAL, value="0b0", token=None),
    TokenAnnotationTypes.INT8: lambda: ASTNode(type=ASTType.INTEGER_LITERAL, value="0", token=None),
    TokenAnnotationTypes.INT32: lambda: ASTNode(type=ASTType.INTEGER_LITERAL, value="0", token=None),
    TokenAnnotationTypes.INT64: lambda: ASTNode(type=ASTType.INTEGER_LITERAL, value="0", token=None),
    TokenAnnotationTypes.FLOAT32: lambda: ASTNode(type=ASTType.FLOAT_LITERAL, value="0.0", token=None),
    TokenAnnotationTypes.FLOAT64: lambda: ASTNode(type=ASTType.FLOAT_LITERAL, value="0.0", token=None),
    TokenAnnotationTypes.COMPLEX: lambda: ASTNode(type=ASTType.COMPLEX_LITERAL, value="0i", token=None),
    TokenAnnotationTypes.STRING: lambda: ASTNode(type=ASTType.STRING_LITERAL, value="", token=None),
    TokenAnnotationTypes.CHAR: lambda: ASTNode(type=ASTType.CHAR_LITERAL, value="\\0", token=None),
    TokenAnnotationTypes.NONE: lambda: ASTNode(type=ASTType.NONE_LITERAL, value=None, token=None),
    TokenAnnotationTypes.ELLIPSIS: lambda: ASTNode(type=ASTType.ELLIPSIS_LITERAL, value="...", token=None),
    TokenAnnotationTypes.OBJECT: lambda: ASTNode(type=ASTType.OBJECT_LITERAL, value=None, token=None),
    TokenAnnotationTypes.CALLABLE: lambda: ASTNode(type=ASTType.CALLABLE_LITERAL, value=None, token=None),
}
TYPE_PARSE = {
    ASTType.BOOLEAN_LITERAL: TokenAnnotationTypes.BOOL,
    ASTType.BYTE_LITERAL: TokenAnnotationTypes.BYTE,
    ASTType.CHAR_LITERAL: TokenAnnotationTypes.CHAR,
    ASTType.INTEGER_LITERAL: TokenAnnotationTypes.INT32,
    ASTType.FLOAT_LITERAL: TokenAnnotationTypes.FLOAT32,
    ASTType.COMPLEX_LITERAL: TokenAnnotationTypes.COMPLEX,
    ASTType.STRING_LITERAL: TokenAnnotationTypes.STRING,
    ASTType.NONE_LITERAL: TokenAnnotationTypes.NONE,
    ASTType.ELLIPSIS_LITERAL: TokenAnnotationTypes.ELLIPSIS,
    ASTType.OBJECT_LITERAL: TokenAnnotationTypes.OBJECT,
    ASTType.CALLABLE_LITERAL: TokenAnnotationTypes.CALLABLE,
}

__all__ = [
    "COLLECTION_ANNOTATIONS",
    "COMPARISON_OPERATORS",
    "COMPOUND_ASSIGNMENT_OPERATORS",
    "TERM_OPERATORS",
    "MEMBER_NAMES",
    "LITERALS_EQUAL_TO_TYPES",
    "TYPE_ANNOTATIONS",
    "TYPE_DEFAULT_FACTORIES",
    "TYPE_PARSE",
]

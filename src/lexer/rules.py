"""Lexer lookup tables: operators, keywords, type annotations, aliases.

Pure data tables built once at import time. ``Lexer`` references them
directly; no instance-level rebuild is needed.
"""

from src.lexer.token import (
    TokenAnnotationTypes,
    TokenDelimiter,
    TokenKeyword,
    TokenKeywordSpecial,
    TokenLiteral,
    TokenOperator,
)

# Map lexemes to TokenOperator/TokenDelimiter (include longest first-safe set)
OP_MAP: dict[str, TokenOperator | TokenDelimiter | TokenLiteral] = {
    "//=": TokenOperator.FLOOR_DIV_EQUAL,
    "**=": TokenOperator.POWER_EQUAL,
    "<<=": TokenOperator.SHIFT_LEFT_EQUAL,
    ">>=": TokenOperator.SHIFT_RIGHT_EQUAL,
    "..=": TokenOperator.RANGE_INCLUSIVE,
    "..": TokenOperator.RANGE,
    "++": TokenOperator.INCREMENT,
    "--": TokenOperator.DECREMENT,
    "**": TokenOperator.POWER,
    "//": TokenOperator.FLOOR_DIV,
    "+=": TokenOperator.PLUS_EQUAL,
    "-=": TokenOperator.MINUS_EQUAL,
    "*=": TokenOperator.MULTIPLY_EQUAL,
    "/=": TokenOperator.DIV_EQUAL,
    "%=": TokenOperator.MOD_EQUAL,
    "&=": TokenOperator.AND_EQUAL,
    "|=": TokenOperator.OR_EQUAL,
    "^=": TokenOperator.XOR_EQUAL,
    "==": TokenOperator.EQUAL_EQUAL,
    "!=": TokenOperator.NOT_EQUAL,
    "<=": TokenOperator.LESS_EQUAL,
    ">=": TokenOperator.GREATER_EQUAL,
    "->": TokenOperator.ARROW,
    "=>": TokenOperator.DOUBLE_ARROW,
    "|>": TokenOperator.PIPE,
    "<<": TokenOperator.SHIFT_LEFT,
    ">>": TokenOperator.SHIFT_RIGHT,
    ":=": TokenOperator.WALRUS,
    "??": TokenOperator.COALESCE,
    "?.": TokenOperator.SAFE_DOT,
    "+": TokenOperator.PLUS,
    "-": TokenOperator.MINUS,
    "*": TokenOperator.MULTIPLY,
    "/": TokenOperator.DIVIDE,
    "%": TokenOperator.MOD,
    "=": TokenOperator.EQUAL,
    "<": TokenOperator.LESS,
    ">": TokenOperator.GREATER,
    "&": TokenOperator.AMPERSAND,
    "|": TokenOperator.BAR,
    "@": TokenOperator.AT,
    "$": TokenOperator.DOLLAR,
    "^": TokenOperator.CARET,
    "!": TokenOperator.EXCLAMATION,
    "?": TokenOperator.QUESTION,
    "~": TokenOperator.TILDE,
    ",": TokenDelimiter.COMMA,
    ";": TokenDelimiter.SEMICOLON,
    ".": TokenDelimiter.DOT,
    ":": TokenDelimiter.COLON,
    "(": TokenDelimiter.LPAREN,
    ")": TokenDelimiter.RPAREN,
    "{": TokenDelimiter.LBRACE,
    "}": TokenDelimiter.RBRACE,
    "[": TokenDelimiter.LBRACKET,
    "]": TokenDelimiter.RBRACKET,
    "`": TokenDelimiter.BACKSTICK,
    "...": TokenLiteral.ELLIPSIS,
}


KEYWORD_LEXEMES: dict[str, TokenKeyword] = {
    kw.name.lower(): kw for kw in TokenKeyword.__members__.values() if kw != TokenKeyword.SELF_TYPE
}
KEYWORD_LEXEMES["fn"] = TokenKeyword.FN
KEYWORD_LEXEMES["function"] = TokenKeyword.FUNCTION
KEYWORD_LEXEMES["Self"] = TokenKeyword.SELF_TYPE

_TITLED_TYPES = {
    TokenAnnotationTypes.NONE: "None",
    TokenAnnotationTypes.ELLIPSIS: "Ellipsis",
    TokenAnnotationTypes.OBJECT: "Object",
    TokenAnnotationTypes.CALLABLE: "Callable",
}
TYPE_LEXEMES: dict[str, TokenAnnotationTypes] = {
    annotation.name.lower(): annotation for annotation in TokenAnnotationTypes if annotation not in _TITLED_TYPES
}
TYPE_LEXEMES.update({name: annotation for annotation, name in _TITLED_TYPES.items()})
TYPE_LEXEMES["int"] = TokenAnnotationTypes.INT32
TYPE_LEXEMES["float"] = TokenAnnotationTypes.FLOAT32
# The right spelling of each reserved word, by its letters in lower case. Of `self` and `Self`, the first one wins.
KEYWORD_CASEFOLD = {key.lower(): key for key in reversed(KEYWORD_LEXEMES)}
TYPE_CASEFOLD = {key.lower(): key for key in TYPE_LEXEMES}

# Map special keywords (non-ASCII) to their existing keyword tokens.
KEYWORD_SPECIAL_MAP: dict[str, TokenKeyword | TokenKeywordSpecial] = {
    "λ": TokenKeywordSpecial.LAMBDA_SPECIAL,
    "Λ": TokenKeywordSpecial.LAMBDA_SPECIAL,
    "∈": TokenKeyword.IN,
    "∧": TokenKeyword.AND,
    "∨": TokenKeyword.OR,
    "¬": TokenKeyword.NOT,
    "∃": TokenKeyword.ANY,
    "∀": TokenKeyword.ALL,
}


# Derived lookup tables, built once at import and reused by every Lexer
# instance. Longest-match sort keeps the previous per-instance behavior.
OPERATORS_BY_START: dict[str, list[str]] = {}
for _operator in sorted(OP_MAP, key=len, reverse=True):
    OPERATORS_BY_START.setdefault(_operator[0], []).append(_operator)
KEYWORDS_SPECIAL_SORTED: list[str] = sorted(KEYWORD_SPECIAL_MAP.keys(), key=len, reverse=True)


__all__ = [
    "KEYWORD_LEXEMES",
    "KEYWORD_CASEFOLD",
    "KEYWORD_SPECIAL_MAP",
    "KEYWORDS_SPECIAL_SORTED",
    "OP_MAP",
    "OPERATORS_BY_START",
    "TYPE_LEXEMES",
    "TYPE_CASEFOLD",
]

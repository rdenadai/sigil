"""Parser helpers for custom numeric literal syntax."""

from src.lexer.scanners import match_float_literal, split_custom_numeric_literal
from src.lexer.token import Token, TokenIdentifier
from src.parser.schema import ASTNode, ASTType, ParserError


class NumericLiteralParserMixin:
    def _parse_custom_numeric_literal(self, token: Token) -> ASTNode:
        self._advance()  # type: ignore[attr-defined]
        number, suffix = split_custom_numeric_literal(token.value)
        number_type = ASTType.FLOAT_LITERAL if match_float_literal(number) is not None else ASTType.INTEGER_LITERAL
        payload = ASTNode(type=number_type, value=number, token=token)
        return ASTNode(type=ASTType.CUSTOM_NUMERIC_LITERAL, value=suffix, children=[payload], token=token)

    def _parse_numeric_value_placeholder(self, token: Token) -> ASTNode:
        self._advance()  # type: ignore[attr-defined]
        placeholder = self._match({TokenIdentifier.IDENTIFIER})  # type: ignore[attr-defined]
        if placeholder.value != "value":
            raise ParserError(
                "Only '$value' is supported in literal declarations",
                placeholder.type,
                placeholder.value,
                placeholder.line,
                placeholder.column,
            )
        return ASTNode(type=ASTType.NUMERIC_VALUE_PLACEHOLDER, value=placeholder.value, token=token)


__all__ = ["NumericLiteralParserMixin"]

"""Parser for irrefutable tuple and record binding patterns."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.lexer import TokenDelimiter, TokenIdentifier, TokenLiteral, TokenOperator
from src.parser.schema import ASTNode, ASTType, ParserError

if TYPE_CHECKING:
    from src.parser.parser import Parser


class DestructuringParserMixin:
    def _starts_destructuring(self: Parser) -> bool:  # type: ignore[misc]
        token = self._current_token()
        next_token = self._next_token()
        return bool(
            token
            and (
                token.type == TokenDelimiter.LPAREN
                or (
                    token.type == TokenIdentifier.IDENTIFIER and next_token and next_token.type == TokenDelimiter.LBRACE
                )
            )
        )

    def _destructuring_declaration(self: Parser) -> ASTNode:  # type: ignore[misc]
        pattern = self._destructuring_pattern()
        self._match({TokenOperator.EQUAL})
        value = self._expression()
        return ASTNode(type=ASTType.DESTRUCTURING_DECLARATION, children=[value, pattern], token=pattern.token)

    def _destructuring_pattern(self: Parser) -> ASTNode:  # type: ignore[misc]
        token = self._current_token()
        if token and token.type == TokenDelimiter.LPAREN:
            self._advance()
            items = []
            has_comma = False
            while (current := self._current_token()) and current.type != TokenDelimiter.RPAREN:
                if rest := self._accept({TokenLiteral.ELLIPSIS}):
                    name = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
                    items.append(ASTNode(type=ASTType.REST_PATTERN, value=name.value, token=rest))
                    has_comma = bool(self._accept({TokenDelimiter.COMMA})) or has_comma
                    break
                items.append(self._destructuring_pattern())
                if not self._accept({TokenDelimiter.COMMA}):
                    break
                has_comma = True
            self._match({TokenDelimiter.RPAREN})
            if len(items) == 1 and not has_comma:
                if items[0].type == ASTType.REST_PATTERN:
                    raise ParserError(
                        "Rest-only tuple pattern requires a comma", token.type, token.value, token.line, token.column
                    )
                return items[0]
            return ASTNode(type=ASTType.TUPLE_PATTERN, children=items, token=token)
        name = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
        if name.type == TokenIdentifier.PLACEHOLDER:
            return ASTNode(type=ASTType.WILDCARD_PATTERN, token=name)
        if not self._accept({TokenDelimiter.LBRACE}):
            return ASTNode(type=ASTType.IDENTIFIER_PATTERN, value=name.value, token=name)
        fields = []
        while (current := self._current_token()) and current.type != TokenDelimiter.RBRACE:
            field = self._match({TokenIdentifier.IDENTIFIER})
            child = (
                self._destructuring_pattern()
                if self._accept({TokenDelimiter.COLON})
                else ASTNode(type=ASTType.IDENTIFIER_PATTERN, value=field.value, token=field)
            )
            fields.append(ASTNode(type=ASTType.MAP_ENTRY, value=field.value, children=[child], token=field))
            if not self._accept({TokenDelimiter.COMMA}):
                break
        self._match({TokenDelimiter.RBRACE})
        return ASTNode(type=ASTType.STRUCT_PATTERN, value=name.value, children=fields, token=name)

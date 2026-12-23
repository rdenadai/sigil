"""Parser for irrefutable tuple and record binding patterns."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.lexer import (
    TokenAnnotationTypes,
    TokenDelimiter,
    TokenIdentifier,
    TokenKeyword,
    TokenLiteral,
    TokenOperator,
)
from src.parser.schema import ASTNode, ASTType, ParserError

if TYPE_CHECKING:
    from src.parser.parser import Parser


class DestructuringParserMixin:
    def _safe_member_expression(self: Parser, receiver: ASTNode) -> ASTNode:  # type: ignore[misc]
        token = self._match({TokenOperator.SAFE_DOT})
        member = self._match({TokenIdentifier.IDENTIFIER, TokenAnnotationTypes.SET})
        type_arguments: tuple[ASTNode, ...] = ()
        if (current := self._current_token()) and current.type == TokenDelimiter.LBRACKET:
            if self._looks_like_valid_type_application():
                type_arguments = self._parse_type_arguments()
        access = ASTNode(type=ASTType.CLASS_MEMBER_ACCESS, value=member.value, token=member)
        if self._accept({TokenDelimiter.LPAREN}):
            arguments = []
            if (current := self._current_token()) and current.type != TokenDelimiter.RPAREN:
                arguments.append(self._call_argument())
                while self._accept({TokenDelimiter.COMMA}):
                    arguments.append(self._call_argument())
            self._match({TokenDelimiter.RPAREN})
            access = ASTNode(type=ASTType.CALL_EXPRESSION, value=member.value, children=arguments, token=member)
        if type_arguments:
            access.metadata["type_arguments"] = type_arguments
        return ASTNode(type=ASTType.SAFE_MEMBER_EXPRESSION, children=[receiver, access], token=token)

    def _coalesce_expression(self: Parser) -> ASTNode:  # type: ignore[misc]
        operand = self._comparison_expression()
        if not (token := self._accept({TokenOperator.COALESCE})):
            return operand
        chain = []
        while token:
            chain.append((operand, token))
            operand = self._comparison_expression()
            token = self._accept({TokenOperator.COALESCE})
        for left, operator in reversed(chain):
            operand = ASTNode(type=ASTType.COALESCE_EXPRESSION, children=[left, operand], token=operator)
        return operand

    def _list_literal_element(self: Parser) -> ASTNode:  # type: ignore[misc]
        current = self._current_token()
        following = self._next_token()
        if (
            current is not None
            and current.type == TokenLiteral.ELLIPSIS
            and following is not None
            and following.type
            not in {
                TokenDelimiter.COMMA,
                TokenDelimiter.RBRACKET,
                TokenOperator.EQUAL_EQUAL,
                TokenOperator.NOT_EQUAL,
                TokenOperator.LESS,
                TokenOperator.LESS_EQUAL,
                TokenOperator.GREATER,
                TokenOperator.GREATER_EQUAL,
                TokenOperator.PIPE,
                TokenKeyword.IS,
                TokenKeyword.IN,
                TokenKeyword.NOT,
            }
        ):
            token = self._accept({TokenLiteral.ELLIPSIS})
            return ASTNode(type=ASTType.SPREAD_EXPRESSION, children=[self._expression()], token=token)
        return self._expression()

    def _tuple_match_pattern(self: Parser) -> ASTNode:  # type: ignore[misc]
        token = self._match({TokenDelimiter.LPAREN})
        items = []
        comma = False
        while (current := self._current_token()) and current.type != TokenDelimiter.RPAREN:
            if rest := self._accept({TokenLiteral.ELLIPSIS}):
                name = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
                items.append(ASTNode(type=ASTType.REST_PATTERN, value=name.value, token=rest))
                comma = bool(self._accept({TokenDelimiter.COMMA})) or comma
                break
            items.append(self._match_pattern())
            if not self._accept({TokenDelimiter.COMMA}):
                break
            comma = True
        self._match({TokenDelimiter.RPAREN})
        if len(items) == 1 and not comma:
            if items[0].type == ASTType.WILDCARD_PATTERN:
                raise ParserError(
                    "Match wildcard '_' must appear bare; group '_' inside parens is rejected",
                    token.type,
                    token.value,
                    token.line,
                    token.column,
                )
            if items[0].type == ASTType.REST_PATTERN:
                raise ParserError("Invalid grouped match pattern", token.type, token.value, token.line, token.column)
            return items[0]
        return ASTNode(type=ASTType.TUPLE_PATTERN, children=items, token=token)

    def _record_rest_pattern(self: Parser) -> ASTNode:  # type: ignore[misc]
        token = self._match({TokenLiteral.ELLIPSIS})
        name = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
        if name.type == TokenIdentifier.PLACEHOLDER:
            return ASTNode(type=ASTType.REST_PATTERN, value="_", token=token)
        self._match({TokenDelimiter.COLON})
        return ASTNode(
            type=ASTType.REST_PATTERN, value=name.value, token=token, metadata={"record_rest_type": self._parse_type()}
        )

    def _list_match_pattern(self: Parser) -> ASTNode:  # type: ignore[misc]
        token = self._match({TokenDelimiter.LBRACKET})
        items = []
        while (current := self._current_token()) and current.type != TokenDelimiter.RBRACKET:
            if rest := self._accept({TokenLiteral.ELLIPSIS}):
                name = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
                items.append(ASTNode(type=ASTType.REST_PATTERN, value=name.value, token=rest))
                self._accept({TokenDelimiter.COMMA})
                break
            items.append(self._match_pattern())
            if not self._accept({TokenDelimiter.COMMA}):
                break
        self._match({TokenDelimiter.RBRACKET})
        return ASTNode(type=ASTType.LIST_PATTERN, children=items, token=token)

    def _try_destructuring_assignment(self: Parser) -> ASTNode | None:  # type: ignore[misc]
        if not self._starts_destructuring():
            return None
        position: int = self.pos
        try:
            pattern = self._destructuring_pattern()
        except ParserError:
            setattr(self, "pos", position)
            return None
        if pattern.type == ASTType.IDENTIFIER_PATTERN:
            setattr(self, "pos", position)
            return None
        token = self._accept({TokenOperator.WALRUS})
        if token is None:
            setattr(self, "pos", position)
            return None
        return ASTNode(type=ASTType.DESTRUCTURING_ASSIGNMENT, children=[self._expression(), pattern], token=token)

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

    def _destructuring_declaration(self: Parser, *, is_const: bool = False) -> ASTNode:  # type: ignore[misc]
        pattern = self._destructuring_pattern()
        self._match({TokenOperator.EQUAL})
        value = self._expression()
        return ASTNode(
            type=ASTType.DESTRUCTURING_DECLARATION,
            children=[value, pattern],
            token=pattern.token,
            metadata={"is_const": True} if is_const else {},
        )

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
            if current.type == TokenLiteral.ELLIPSIS:
                fields.append(self._record_rest_pattern())
                self._accept({TokenDelimiter.COMMA})
                break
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

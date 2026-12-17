"""Grammar for match statements, match expressions, and their patterns."""

from src.lexer import (
    TokenDelimiter,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenLiteral,
    TokenOperator,
)
from src.parser.base import ParserBase
from src.parser.schema import ASTNode, ASTType, ParserError


# A head followed by ``:`` is a type pattern such as ``n: int32`` or ``Point { x }: Point``.
TYPE_PATTERN_HEADS = {
    ASTType.IDENTIFIER_PATTERN,
    ASTType.WILDCARD_PATTERN,
    ASTType.TUPLE_PATTERN,
    ASTType.LIST_PATTERN,
    ASTType.STRUCT_PATTERN,
}


class MatchParserMixin(ParserBase):
    """Parse match arms and patterns, including patterns shared with catch."""

    def _match_pattern_atom(self, *, allow_type: bool = True) -> ASTNode:
        head = self._match_pattern_head()
        if (
            allow_type
            and head.type in TYPE_PATTERN_HEADS
            and (colon := self._accept({TokenDelimiter.COLON})) is not None
        ):
            return ASTNode(
                type=ASTType.TYPE_PATTERN,
                children=[head],
                token=head.token or colon,
                metadata={"pattern_type": self._parse_type(allow_effects=False)},  # type: ignore[attr-defined]
            )
        return head

    def _match_pattern_head(self) -> ASTNode:
        token = self._current_token()
        if token is None:
            raise ParserError("Match pattern expected before end of input", None, None, None, None)

        if token.type == TokenIdentifier.PLACEHOLDER:
            self._advance()
            return ASTNode(type=ASTType.WILDCARD_PATTERN, token=token)

        if token.type == TokenDelimiter.LBRACKET:
            return self._list_match_pattern()  # type: ignore[attr-defined]

        if token.type == TokenDelimiter.LPAREN:
            return self._tuple_match_pattern()  # type: ignore[attr-defined]

        if token.type in {TokenIdentifier.IDENTIFIER, TokenKeyword.SELF}:
            self._advance()
            if token.value in {"Ok", "Err"} and self._accept({TokenDelimiter.LPAREN}):
                payload = self._match_pattern()
                self._match({TokenDelimiter.RPAREN})
                return ASTNode(type=ASTType.RESULT_PATTERN, value=token.value, children=[payload], token=token)
            if self._accept({TokenDelimiter.LBRACE}):
                fields: list[ASTNode] = []
                while (field := self._current_token()) and field.type != TokenDelimiter.RBRACE:
                    if field.type == TokenLiteral.ELLIPSIS:
                        fields.append(self._record_rest_pattern())  # type: ignore[attr-defined]
                        self._accept({TokenDelimiter.COMMA})
                        break
                    name = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
                    if self._accept({TokenDelimiter.COLON}):
                        value = self._match_pattern()
                    else:
                        value = ASTNode(type=ASTType.IDENTIFIER_PATTERN, value=name.value, token=name)
                    fields.append(ASTNode(type=ASTType.MAP_ENTRY, value=name.value, children=[value], token=name))
                    if not self._accept({TokenDelimiter.COMMA}):
                        break
                self._match({TokenDelimiter.RBRACE})
                return ASTNode(type=ASTType.STRUCT_PATTERN, value=token.value, children=fields, token=token)
            return ASTNode(type=ASTType.IDENTIFIER_PATTERN, value=token.value, token=token)

        return self._unary()

    def _match_pattern(self, *, allow_type: bool = True) -> ASTNode:
        """Parse a pattern; ``allow_type=False`` keeps a following colon for the caller, as in ``catch e:``."""
        left = self._match_pattern_atom(allow_type=allow_type)
        operator = None
        if (operator := self._current_token()) and operator.type in {
            TokenOperator.RANGE,
            TokenOperator.RANGE_INCLUSIVE,
        }:
            self._advance()
            right = self._match_pattern_atom()
            left = ASTNode(type=ASTType.RANGE_PATTERN, value=operator.type, children=[left, right], token=operator)

        alternatives = [left]
        while self._accept({TokenKeyword.OR}):
            alternatives.append(self._match_pattern_atom(allow_type=allow_type))
            if (op2 := self._current_token()) and op2.type in {
                TokenOperator.RANGE,
                TokenOperator.RANGE_INCLUSIVE,
            }:
                self._advance()
                right_atom = self._match_pattern_atom()
                alternatives[-1] = ASTNode(
                    type=ASTType.RANGE_PATTERN,
                    value=op2.type,
                    children=[alternatives[-1], right_atom],
                    token=op2,
                )
        if len(alternatives) > 1:
            left = ASTNode(type=ASTType.OR_PATTERN, children=alternatives, token=operator or left.token)

        if self._accept({TokenKeyword.AS}):
            binding = self._match({TokenIdentifier.IDENTIFIER})
            return ASTNode(type=ASTType.BINDING_PATTERN, value=binding.value, children=[left], token=binding)
        return left

    def _match_pattern_has_wildcard(self, pattern: ASTNode) -> bool:
        if pattern.type == ASTType.WILDCARD_PATTERN:
            return True
        if pattern.type in {ASTType.LIST_PATTERN, ASTType.TYPE_PATTERN}:
            return False
        if pattern.type == ASTType.TUPLE_PATTERN and any(
            child.type == ASTType.REST_PATTERN for child in pattern.children
        ):
            return False
        return any(isinstance(child, ASTNode) and self._match_pattern_has_wildcard(child) for child in pattern.children)

    def _parse_match(self, expression: bool) -> ASTNode:
        outer_depth = self._indentation_depth()
        token = self._match({TokenKeyword.MATCH})
        subject = self._expression()
        self._match({TokenDelimiter.COLON})
        self._match({TokenIndentation.NEWLINE})
        self._match({TokenIndentation.INDENT})
        arms: list[ASTNode] = []
        try:
            while (current := self._current_token()) and current.type not in {
                TokenIndentation.DEDENT,
                TokenIndentation.EOF,
            }:
                if current.type == TokenIndentation.NEWLINE:
                    self._advance()
                    continue
                pattern = self._match_pattern()
                guard = None
                if self._accept({TokenKeyword.IF}):
                    guard = self._expression()
                self._match({TokenOperator.DOUBLE_ARROW})
                result = self._expression()
                children = [pattern, result] if guard is None else [pattern, guard, result]
                arms.append(ASTNode(type=ASTType.MATCH_ARM, children=children, token=current))
                self._accept({TokenIndentation.NEWLINE})

            self._match({TokenIndentation.DEDENT})
            if not arms:
                raise ParserError(
                    "Match block requires at least one arm", token.type, token.value, token.line, token.column
                )
            for arm in arms[:-1]:
                if self._match_pattern_has_wildcard(arm.children[0]):
                    raise ParserError(
                        "Match wildcard '_' is only valid as the final arm",
                        token.type,
                        token.value,
                        token.line,
                        token.column,
                    )
        except ParserError:
            if outer_depth > 0:
                self._synchronize_nested_block(outer_depth)
            raise
        node_type = ASTType.MATCH_EXPRESSION if expression else ASTType.MATCH_STATEMENT
        return ASTNode(type=node_type, value=subject, children=arms, token=token)

    def _match_statement(self) -> ASTNode:
        """Parse an indented match statement with expression arms."""
        return self._parse_match(expression=False)

    def _match_expression(self) -> ASTNode:
        """Parse a match expression in an expression position."""
        return self._parse_match(expression=True)

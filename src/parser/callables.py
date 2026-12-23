"""Callable expression grammar for the parser."""

from typing import Any

from src.lexer import (
    TokenAnnotationTypes,
    TokenDelimiter,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenKeywordSpecial,
    TokenLiteral,
    TokenOperator,
)
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType, ParserError


class CallableParserMixin:
    """Parse function calls, call arguments, and lambda expressions."""

    def _call_expression(self) -> ASTNode:
        start = self.pos  # type: ignore[attr-defined]
        identifier_token = self._match(
            {TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER, TokenAnnotationTypes.COMPLEX, TokenKeyword.SUPER}
        )
        type_arguments = []
        if self._accept({TokenDelimiter.LBRACKET}):
            type_arguments.append(self._parse_type())
            while self._accept({TokenDelimiter.COMMA}):
                type_arguments.append(self._parse_type())
            self._match({TokenDelimiter.RBRACKET})
        self._match({TokenDelimiter.LPAREN})
        if identifier_token.value == "assert_matches" and not type_arguments:
            return self._assert_matches_call(start, identifier_token)
        args = []
        if (token_i := self._current_token()) and token_i.type != TokenDelimiter.RPAREN:
            args.append(self._call_argument())
            while (token_k := self._current_token()) and token_k.type == TokenDelimiter.COMMA:
                self._match({TokenDelimiter.COMMA})
                args.append(self._call_argument())
        self._match({TokenDelimiter.RPAREN})
        if (next_token := self._current_token()) and next_token.type == TokenDelimiter.LPAREN:
            raise ParserError(
                "Callable expression chaining is not supported",
                next_token.type,
                next_token.value,
                next_token.line,
                next_token.column,
            )
        node = ASTNode(
            type=ASTType.CALL_EXPRESSION, value=identifier_token.value, children=args, token=identifier_token
        )
        if type_arguments:
            node.metadata["type_arguments"] = tuple(type_arguments)
        if identifier_token.value in {"assert_eq", "assert_ne"}:
            text = self._source_text(start)  # type: ignore[attr-defined]
            if text is not None:
                node.metadata["source_text"] = text
        return node

    def _assert_matches_call(self, start: int, identifier_token: Any) -> ASTNode:
        """Parse `assert_matches(value, pattern)`: the second argument is a match pattern, kept out of `children`."""
        value = self._expression()  # type: ignore[attr-defined]
        if (token := self._current_token()) and token.type == TokenDelimiter.RPAREN:  # type: ignore[attr-defined]
            raise ParserError(
                "assert_matches expects a value and a pattern", token.type, token.value, token.line, token.column
            )
        self._match({TokenDelimiter.COMMA})  # type: ignore[attr-defined]
        pattern_start = self.pos  # type: ignore[attr-defined]
        pattern = self._match_pattern()  # type: ignore[attr-defined]
        pattern_text = self._source_text(pattern_start)  # type: ignore[attr-defined]
        if (token := self._current_token()) and token.type == TokenKeyword.IF:  # type: ignore[attr-defined]
            raise ParserError("assert_matches takes no match guard", token.type, token.value, token.line, token.column)
        self._match({TokenDelimiter.RPAREN})  # type: ignore[attr-defined]
        node = ASTNode(type=ASTType.CALL_EXPRESSION, value="assert_matches", children=[value], token=identifier_token)
        node.metadata["assert_pattern"] = pattern
        if pattern_text is not None:
            node.metadata["pattern_text"] = pattern_text
        if (text := self._source_text(start)) is not None:  # type: ignore[attr-defined]
            node.metadata["source_text"] = text
        return node

    def _call_argument(self) -> ASTNode:
        """Parse a positional or named call argument."""
        token = self._current_token()
        next_token = self._next_token()
        if (
            token is not None
            and token.type == TokenLiteral.ELLIPSIS
            and next_token is not None
            and next_token.type
            not in {
                TokenDelimiter.COMMA,
                TokenDelimiter.RPAREN,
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
            self._advance()  # type: ignore[attr-defined]
            return ASTNode(type=ASTType.SPREAD_EXPRESSION, children=[self._expression()], token=token)  # type: ignore[attr-defined]
        if (
            token is not None
            and token.type in {TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER}
            and next_token is not None
            and next_token.type == TokenOperator.EQUAL
        ):
            self._advance()
            self._match({TokenOperator.EQUAL})
            return ASTNode(type=ASTType.NAMED_ARGUMENT, value=token.value, children=[self._expression()], token=token)
        return self._expression()

    def _lambda_expression(self, token: Any) -> ASTNode:
        self._match({TokenKeyword.LAMBDA, TokenKeywordSpecial.LAMBDA_SPECIAL})
        params: list[Any]
        # None when the lambda has no return type: an unwritten one is inferred, a written `None` is not.
        return_type_token: TokenAnnotationTypes | None = None
        return_type_name = None
        return_type_node = None
        cur = self._current_token()
        if cur is not None and cur.type in {TokenOperator.DOUBLE_ARROW, TokenOperator.ARROW, TokenOperator.AMPERSAND}:
            params = []
        else:
            params = self._get_wrapped_params()
        if self._accept({TokenOperator.ARROW}):
            if self._accept({TokenDelimiter.LPAREN}):
                return_type_node = self._parse_type()
                self._match({TokenDelimiter.RPAREN})
                return_type_token = TokenAnnotationTypes.OBJECT
                return_type_name = str(return_type_node.value)
            elif self._looks_like_generic_type():
                return_type_node = self._parse_type(allow_effects=False)
            else:
                return_type_token, return_type_name = self._define_attribute_type()
        effects = self._effect_clause()
        self._match({TokenOperator.DOUBLE_ARROW})
        body = (
            self._get_wrapped_block()
            if (token_n := self._next_token()) and token_n.type == TokenIndentation.INDENT
            else [self._expression()]
        )
        return ASTNode(
            type=ASTType.LAMBDA_EXPRESSION,
            value=ASTFunctionDeclaration(
                name="<lambda>",
                params=params,
                return_type=return_type_token,
                return_type_name=return_type_name,
                return_type_node=return_type_node,
                effects=effects,
            ),
            children=body,
            token=token,
        )


__all__ = ["CallableParserMixin"]

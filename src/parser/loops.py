"""Loops: `loop` and `for`."""

from typing import Any

from src.lexer import TokenDelimiter, TokenKeyword
from src.parser.base import ParserBase
from src.parser.contracts import LOOP_CLAUSES
from src.parser.schema import ASTNode, ASTType, ParserError


class LoopParserMixin(ParserBase):
    def _loop_statement(self) -> ASTNode:
        token = self._match({TokenKeyword.LOOP})
        outer_depth = self._indentation_depth()
        metadata: dict[str, Any] = {}
        try:
            current = self._current_token()
            condition = self._expression() if current and current.type != TokenDelimiter.COLON else None  # type: ignore[attr-defined]
            self._match({TokenDelimiter.COLON})
            body = self._loop_body(metadata)
        except ParserError:
            self._synchronize_nested_block(outer_depth)
            raise
        return ASTNode(type=ASTType.LOOP_STATEMENT, value=condition, children=body, token=token, metadata=metadata)

    def _for_statement(self) -> ASTNode:
        token = self._match({TokenKeyword.FOR})
        outer_depth = self._indentation_depth()
        metadata: dict[str, Any] = {}
        try:
            taken_apart: list[ASTNode] = []
            iterators = [self._loop_binding(taken_apart)]
            if self._accept({TokenDelimiter.COMMA}):
                iterators.append(self._loop_binding(taken_apart))
            self._match({TokenKeyword.IN})
            iterable = self._expression()  # type: ignore[attr-defined]
            self._match({TokenDelimiter.COLON})
            body = taken_apart + self._loop_body(metadata)
        except ParserError:
            self._synchronize_nested_block(outer_depth)
            raise
        return ASTNode(
            type=ASTType.FOR_STATEMENT,
            value=iterators,
            children=iterators + [iterable] + body,
            token=token,
            metadata=metadata,
        )

    def _loop_binding(self, taken_apart: list[ASTNode]) -> ASTNode:
        """Read a name of a `for`. A pattern gets a name of its own, which `let` takes apart when the body starts."""
        pattern = self._destructuring_pattern()  # type: ignore[attr-defined]
        token = pattern.token
        if pattern.type == ASTType.IDENTIFIER_PATTERN:
            return ASTNode(type=ASTType.IDENTIFIER, value=pattern.value, token=token)
        if pattern.type == ASTType.WILDCARD_PATTERN:
            return ASTNode(type=ASTType.IDENTIFIER, value="_", token=token)
        # Not an identifier, so no name of the program can clash.
        name = f".for.{token.line}.{token.column}"
        value = ASTNode(type=ASTType.IDENTIFIER, value=name, token=token)
        taken_apart.append(ASTNode(type=ASTType.DESTRUCTURING_DECLARATION, children=[value, pattern], token=token))
        return ASTNode(type=ASTType.IDENTIFIER, value=name, token=token)

    def _loop_body(self, metadata: dict[str, Any]) -> list[ASTNode]:
        clauses: list[ASTNode] = []
        body: list[ASTNode] = self._get_wrapped_block(clauses, LOOP_CLAUSES)  # type: ignore[attr-defined]
        if clauses:
            self._ast["loop_contracts"] = True
            self._take_clauses(metadata, clauses, body, "loop")  # type: ignore[attr-defined]
        return body

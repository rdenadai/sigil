"""Contract clauses: `requires` and `ensures` of a function, and `invariant` of a record."""

from src.lexer import TokenDelimiter, TokenIdentifier, TokenIndentation, TokenLiteral, TokenOperator
from src.parser.base import ParserBase
from src.parser.schema import ASTNode, ASTType, ParserError

# After a name, these continue a statement about a variable of that name.
_AFTER_VARIABLE = {
    TokenDelimiter.COLON,
    TokenDelimiter.COMMA,
    TokenDelimiter.DOT,
    TokenDelimiter.LBRACKET,
    TokenIndentation.NEWLINE,
    TokenIndentation.EOF,
}


class ContractParserMixin(ParserBase):
    def _starts_contract_clause(self, kinds: set[str]) -> bool:
        """The words are keywords only as the first word of a line in these places, so they stay usable as names."""
        token, following = self._current_token(), self._next_token()
        return (
            token is not None
            and token.type == TokenIdentifier.IDENTIFIER
            and token.value in kinds
            and following is not None
            and following.type not in _AFTER_VARIABLE
            and (not isinstance(following.type, TokenOperator) or following.type == TokenOperator.MINUS)
        )

    def _contract_clause(self) -> ASTNode:
        start = self.pos
        token = self._match({TokenIdentifier.IDENTIFIER})
        condition = self._expression()  # type: ignore[attr-defined]
        metadata = {"source_text": self._source_text(start) or token.value}
        if self._accept({TokenDelimiter.COMMA}):
            metadata["message"] = str(self._match({TokenLiteral.STRING}).value)
        return ASTNode(ASTType.CONTRACT_CLAUSE, token.value, [condition], token, metadata)

    def _reject_field_after_invariant(self) -> None:
        token = self._current_token()
        raise ParserError(
            "The fields of a record go before its invariants",
            line=token.line if token else None,
            column=token.column if token else None,
            code="E0400",
        )

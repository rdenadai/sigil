"""Contract clauses of functions, records, loops, and refinement types."""

from collections.abc import Set
from typing import Any

from src.lexer import (
    TokenAnnotationTypes,
    TokenDelimiter,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenLiteral,
    TokenOperator,
)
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


FUNCTION_CLAUSES = frozenset({"requires", "ensures", "decreases"})
LOOP_CLAUSES = frozenset({"invariant", "decreases"})


class ContractParserMixin(ParserBase):
    def _starts_contract_clause(self, kinds: Set[str]) -> bool:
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
        if token.value != "decreases" and self._accept({TokenDelimiter.COMMA}):
            metadata["message"] = str(self._match({TokenLiteral.STRING}).value)
        return ASTNode(ASTType.CONTRACT_CLAUSE, token.value, [condition], token, metadata)

    def _take_clauses(self, metadata: dict[str, Any], clauses: list[ASTNode], body: list[ASTNode], owner: str) -> None:
        """Keep the clauses that a block started with, which do not replace its statements."""
        if not clauses:
            return
        metadata["contract"] = tuple(clauses)
        if not body:
            token = clauses[-1].token
            raise ParserError(
                f"A {owner} needs a statement after its contract",
                line=token.line if token else None,
                column=token.column if token else None,
                code="E0400",
            )

    def _lemma_declaration(self) -> ASTNode:
        """Parse `lemma fn name(...) -> None:`, a pure function that is only a proof of its `ensures`."""
        start = self._match({TokenIdentifier.IDENTIFIER})

        def error(message: str, help: str | None = None) -> ParserError:
            return ParserError(message, line=start.line, column=start.column, code="E0436", help=help)

        if self._indentation_depth() != 0:  # type: ignore[attr-defined]
            raise error("A lemma goes at the top of a file", "Move it out of the function")
        lemma: ASTNode = self._function_statement()  # type: ignore[attr-defined]
        if lemma.type != ASTType.FUNCTION_DECLARATION:
            raise error("`main` cannot be a lemma, because no program runs a lemma")
        function = lemma.value
        if function.type_parameters:
            raise error("A lemma takes no type parameters", "Write a lemma for each type that needs one")
        if function.return_type_node is not None or function.return_type != TokenAnnotationTypes.NONE:
            raise error(
                "A lemma returns nothing", "Say what it proves in its `ensures`, and end the line with `-> None:`"
            )
        if not any(clause.value == "ensures" for clause in lemma.metadata.get("contract", ())):
            raise error(f"The lemma '{function.name}' has no `ensures`, so it proves nothing")
        function.is_pure = function.is_lemma = True
        return lemma

    def _type_declaration(self) -> ASTNode:
        """Parse `type Port = int32 where value > 0`, or the alias `type Names = list[string]`.

        `where` is a keyword only here.
        """
        start = self._match({TokenKeyword.TYPE})
        name = self._match({TokenIdentifier.IDENTIFIER})
        if (token := self._current_token()) is not None and token.type == TokenDelimiter.LBRACKET:
            raise ParserError(
                f"The type '{name.value}' cannot have parameters",
                line=token.line,
                column=token.column,
                code="E0400",
                help="Write the whole type after the `=`, or declare a record, an enum or a class with parameters",
            )
        self._match({TokenOperator.EQUAL})
        base = self._parse_type()  # type: ignore[attr-defined]
        where = self._current_token()
        if where is None or where.type != TokenIdentifier.IDENTIFIER or where.value != "where":
            return ASTNode(ASTType.TYPE_ALIAS_DECLARATION, name.value, [], start, {"base": base})
        self._advance()
        first = self.pos
        condition = self._expression()  # type: ignore[attr-defined]
        source = self._source_text(first) or "the condition of the type"
        clause = ASTNode(ASTType.CONTRACT_CLAUSE, "where", [condition], where, {"source_text": source})
        return ASTNode(ASTType.REFINEMENT_DECLARATION, name.value, [], start, {"base": base, "where": clause})

    def _reject_field_after_invariant(self) -> None:
        token = self._current_token()
        raise ParserError(
            "The fields of a record go before its invariants",
            line=token.line if token else None,
            column=token.column if token else None,
            code="E0400",
        )

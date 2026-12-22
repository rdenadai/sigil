"""C foreign function declarations: `extern 'C' fn ...`."""

from src.lexer import Token, TokenDelimiter, TokenIdentifier, TokenKeyword, TokenLiteral
from src.parser.base import ParserBase
from src.parser.schema import ASTNode, ASTType, ParserError


class ExternParserMixin(ParserBase):
    def _starts_extern_declaration(self) -> bool:
        """`extern` is a keyword only when a string literal follows it, so it stays usable as a name."""
        token = self._current_token()
        next_token = self._next_token()
        return (
            token is not None
            and token.type == TokenIdentifier.IDENTIFIER
            and token.value == "extern"
            and next_token is not None
            and next_token.type == TokenLiteral.STRING
        )

    def _starts_unsafe_block(self) -> bool:
        """`unsafe` is a keyword only when a colon follows it, so it stays usable as a name."""
        token = self._current_token()
        next_token = self._next_token()
        return (
            token is not None
            and token.type == TokenIdentifier.IDENTIFIER
            and token.value == "unsafe"
            and next_token is not None
            and next_token.type == TokenDelimiter.COLON
        )

    def _unsafe_block(self) -> ASTNode:
        """Parse `unsafe:` and its block; the statements join the enclosing block, so it opens no scope."""
        token = self._match({TokenIdentifier.IDENTIFIER})
        self._match({TokenDelimiter.COLON})
        self._unsafe_blocks += 1
        try:
            body = self._get_wrapped_block()  # type: ignore[attr-defined]
        finally:
            self._unsafe_blocks -= 1
        for statement in body:
            statement.metadata["unsafe"] = True
        return ASTNode(type=ASTType.UNSAFE_BLOCK, value=None, children=body, token=token)

    def _top_level_error(self, declarations: str, token: Token) -> ParserError:
        """C sees these declarations, so they sit at module top level; `unsafe:` would not change that."""
        where = "cannot appear inside 'unsafe:'" if self._unsafe_blocks else "are only allowed at module top level"
        return ParserError(f"{declarations} {where}", token.type, token.value, token.line, token.column)

    def _extern_declaration(self) -> ASTNode:
        """Parse `extern 'C' [as 'c_name'] fn name(params) -> type`, with a body for a C export.

        A declaration without a body imports a C function and becomes an
        ``EXTERN_DECLARATION``; one with a body stays a function declaration
        marked ``c_export``. Both keep the ABI string in ``extern_abi``, and
        an explicit C name in ``c_name``.
        """
        top_level = self._indentation_depth() == 0
        token = self._match({TokenIdentifier.IDENTIFIER})
        abi = self._match({TokenLiteral.STRING})
        c_name = None
        if (as_token := self._current_token()) is not None and as_token.type == TokenKeyword.AS:
            self._advance()
            c_name = self._match({TokenLiteral.STRING}).value
        current = self._current_token()
        if current is None or current.type not in {TokenKeyword.FN, TokenKeyword.FUNCTION}:
            found = current if current is not None else abi
            raise ParserError(
                "extern ABI string must be followed by 'fn'", found.type, found.value, found.line, found.column
            )
        function = self._function_statement(extern=True)  # type: ignore[attr-defined]
        if not top_level:
            raise self._top_level_error("extern declarations", token)
        function.metadata["extern_abi"] = abi.value
        if c_name is not None:
            function.metadata["c_name"] = c_name
        if function.type != ASTType.EXTERN_DECLARATION:
            function.metadata["c_export"] = True
        return function


__all__ = ["ExternParserMixin"]

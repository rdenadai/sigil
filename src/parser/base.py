"""Parser cursor, layout, and error-recovery base.

``ParserBase`` owns the token cursor and the indentation-aware recovery
helpers that every grammar rule relies on. Expression and statement
mixins compose on top of it; the public ``Parser`` class inherits from
all three.
"""

from typing import Any

from src.lexer import (
    Token,
    TokenAnnotationTypes,
    TokenDelimiter,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenLiteral,
)
from src.parser.schema import ASTType, ParserError


class ParserBase:
    """Token cursor, layout helpers, and statement-level recovery.

    Subclasses (``ExpressionParserMixin``, ``StatementParserMixin``) are
    composed at runtime via multiple inheritance; the public ``Parser``
    wires the mixins together.
    """

    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.pos = 0
        self._ast: dict[str, Any] = {"type": ASTType.PROGRAM, "body": []}
        self._errors: list[ParserError] = []

        # _ast_type_annotations stays per-instance: a module-level equivalent
        # would duplicate the enum iteration, and the one-pass set
        # construction is cheap. The set is read-only after construction.
        self._ast_type_annotations = {kw.name for kw in TokenAnnotationTypes}

    @property
    def ast(self) -> dict[str, Any]:
        """The root AST node (Program) built by ``parse()``, available after parsing."""
        return self._ast

    def _current_token(self) -> Token | None:
        """Returns the token at the cursor, or None past the end."""
        if self.pos < len(self.tokens):
            return self.tokens[self.pos]
        return None

    def _previous_token(self) -> Token | None:
        """Returns the token before the cursor, or None at the start."""
        return self.tokens[self.pos - 1] if self.pos - 1 >= 0 else None

    def _next_token(self) -> Token | None:
        """Returns the token after the cursor, or None past the end."""
        return self.tokens[self.pos + 1] if self.pos + 1 < len(self.tokens) else None

    def _advance(self):
        """Moves the cursor forward by one token."""
        self.pos += 1

    def _rewind(self):
        """Moves the cursor back by one token (clamped to zero)."""
        self.pos -= 1
        self.pos = max(self.pos, 0)

    def _match(self, expected_types: set[str]) -> Token:
        """Consume token if it matches expected_type, else raise SyntaxError."""
        if expected_types & {TokenDelimiter.RPAREN, TokenDelimiter.RBRACKET, TokenDelimiter.RBRACE}:
            end = self.pos
            while end < len(self.tokens) and self.tokens[end].type in {
                TokenIndentation.NEWLINE,
                TokenIndentation.DEDENT,
            }:
                end += 1
            if end < len(self.tokens) and self.tokens[end].type in expected_types:
                self.pos = end
        token = self._current_token()
        if token and token.type in expected_types:
            self._advance()
            return token
        raise ParserError(
            f"Expected one of {expected_types} but got {token.type if token else 'EOF'}",
            token.type if token else None,
            token.value if token else None,
            token.line if token else None,
            token.column if token else None,
        )

    def _accept(self, expected_types: Any) -> Token | None:
        """Consumes and returns the current token if its type matches, else None."""
        token = self._current_token()
        if token and token.type in expected_types:
            self._advance()
            return token
        return None

    def _match_signature_stub(self) -> None:
        self._match({TokenDelimiter.COLON})
        self._match({TokenIndentation.NEWLINE})
        while self._accept({TokenIndentation.NEWLINE}):
            pass
        self._match({TokenIndentation.INDENT})
        marker = self._current_token()
        if marker is None or not (
            marker.type == TokenLiteral.ELLIPSIS or marker.type == TokenIdentifier.IDENTIFIER and marker.value == "pass"
        ):
            raise ParserError(
                "Signature body must contain only '...' or 'pass'",
                line=getattr(marker, "line", None),
                column=getattr(marker, "column", None),
            )
        self._advance()
        self._match({TokenIndentation.NEWLINE})
        while self._accept({TokenIndentation.NEWLINE}):
            pass
        self._match({TokenIndentation.DEDENT})

    def _get_blocks(self) -> list[Any]:
        """Consume a sequence of layout tokens (NEWLINE/INDENT/DEDENT/EOF).

        Layout tokens are NOT part of the AST. They live only in the
        token stream; consumers that need them (debuggers, error reporting,
        source maps) can still inspect the token list. This method returns
        an empty list and advances the cursor.
        """
        while (token := self._current_token()) and token.type in {
            TokenIndentation.NEWLINE,
            TokenIndentation.INDENT,
            TokenIndentation.DEDENT,
            TokenIndentation.EOF,
        }:
            self._advance()
        return []

    def _indentation_depth(self) -> int:
        """Number of ``INDENT`` tokens minus ``DEDENT`` tokens before cursor."""
        depth = 0
        for token in self.tokens[: self.pos]:
            if token.type == TokenIndentation.INDENT:
                depth += 1
            elif token.type == TokenIndentation.DEDENT:
                depth = max(0, depth - 1)
        return depth

    def _synchronize_to_depth(self, target_depth: int) -> None:
        """Stop at the next sibling statement boundary.

        Used by ``_get_wrapped_block`` after a sibling statement error so we
        move past the malformed statement without consuming the next one. A
        statement at the caller's depth is identified by its leading token
        being a statement-starting keyword (the lexical cues parsed by
        ``_statement``) or a NEWLINE that terminates the current line.
        """
        depth = self._indentation_depth()
        while (token := self._current_token()) is not None:
            if token.type == TokenIndentation.EOF:
                return
            if token.type == TokenIndentation.NEWLINE:
                return
            if token.type == TokenIndentation.DEDENT and depth <= target_depth:
                return
            # Sibling statement at our depth — stop now and let the outer
            # loop re-issue ``_statement``.
            if depth == target_depth and token.type in {
                TokenKeyword.LET,
                TokenKeyword.CONST,
                TokenKeyword.FN,
                TokenKeyword.FUNCTION,
                TokenKeyword.IF,
                TokenKeyword.LOOP,
                TokenKeyword.FOR,
                TokenKeyword.RETURN,
                TokenKeyword.CLASS,
            }:
                return
            self._advance()
            if token.type == TokenIndentation.INDENT:
                depth += 1
            elif token.type == TokenIndentation.DEDENT:
                depth -= 1

    def _synchronize_nested_block(self, target_depth: int) -> None:
        """Skip the indented body of a malformed nested statement, if present.

        When recovery starts in the header, look for the body's INDENT
        after the line break. Without one, leave the line break for the
        caller so a sibling statement or enclosing DEDENT stays untouched.
        """
        depth = self._indentation_depth()
        if depth <= target_depth:
            if getattr(self._previous_token(), "type", None) == TokenIndentation.DEDENT:
                return
            self._synchronize()
            header_end = self.pos
            while self._accept({TokenIndentation.NEWLINE}):
                pass
            if not self._accept({TokenIndentation.INDENT}):
                self.pos = header_end
                return
            depth += 1

        while (token := self._current_token()) is not None:
            if token.type == TokenIndentation.EOF:
                return
            self._advance()
            if token.type == TokenIndentation.INDENT:
                depth += 1
            elif token.type == TokenIndentation.DEDENT:
                depth -= 1
                if depth <= target_depth:
                    if (next_t := self._current_token()) and next_t.type == TokenIndentation.NEWLINE:
                        self._advance()
                    return

    def _synchronize(self) -> None:
        """Skip tokens to the next statement boundary after a parse error.

        Stops at NEWLINE / DEDENT / EOF without consuming the boundary; the
        normal statement flow consumes it, so progress is always made.

        Limitation: a malformed block-opening statement (e.g. ``if true``
        missing its body opener) escapes its enclosing block and may leak
        subsequent statements to the parent before the block's DEDENT is
        reached. Truly indentation-aware recovery is future work.
        """
        while (token := self._current_token()) and token.type not in {
            TokenIndentation.NEWLINE,
            TokenIndentation.DEDENT,
            TokenIndentation.EOF,
        }:
            self._advance()

    def parse(self) -> dict[str, Any]:
        """Parses the token stream and returns the root Program AST node.

        Parse errors are collected and reported together as an
        ``ExceptionGroup`` at the end (matching the lexer's contract);
        statements after an error are still parsed when possible.

        Returns:
            A dict with ``type`` (ASTType.PROGRAM) and ``body`` (top-level nodes).

        Raises:
            ExceptionGroup: wrapping every ``ParserError`` found, if any.
        """
        while self._current_token():
            try:
                if stmt := self._statement():
                    self._ast["body"].append(stmt)
            except ParserError as error:
                self._errors.append(error)
                self._synchronize()
        if self._errors:
            raise ExceptionGroup("Parsing errors occurred", self._errors)
        return self._ast


__all__ = ["ParserBase"]

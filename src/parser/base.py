"""Parser cursor, layout, and error-recovery base.

``ParserBase`` owns the token cursor and the indentation-aware recovery
helpers that every grammar rule relies on. Expression and statement
mixins compose on top of it; the public ``Parser`` class inherits from
all three.
"""

import sys
from dataclasses import is_dataclass
from typing import TYPE_CHECKING, Any

from src.lexer import (
    Token,
    TokenAnnotationTypes,
    TokenDelimiter,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenLiteral,
)
from src.lexer.layout import CLOSING_BRACKETS, OPENING_BRACKETS
from src.parser import schema
from src.parser.constants import METHOD_NAMES
from src.parser.schema import ASTNode, ASTType, ParserError


_TOKEN_NAMES: dict[str, str] = {
    TokenIdentifier.IDENTIFIER: "a name",
    TokenIndentation.NEWLINE: "a new line",
    TokenIndentation.INDENT: "an indented block",
    TokenIndentation.DEDENT: "the end of the block",
    TokenIndentation.EOF: "the end of the file",
    TokenKeyword.FN: "'fn'",
    TokenLiteral.ELLIPSIS: "'...'",
    TokenLiteral.STRING: "a string",
}


_LAYOUT_TOKENS = frozenset(TokenIndentation)

# The passes after the parser visit the tree by recursion, with up to 21 calls for each level.
_MAX_DEPTH = 2_000
_RECURSION_LIMIT = 50_000

# The values of nodes that are not nodes, but hold types and defaults.
_NODE_HOLDERS = frozenset(kind for name, kind in vars(schema).items() if name.startswith("AST") and is_dataclass(kind))
_LEAVES = frozenset({str, bool, int, type(None)})


def _too_deep(token: Token | None) -> ParserError:
    return ParserError(
        "Source nests too deeply",
        line=token.line if token else None,
        column=token.column if token else None,
        code="E0415",
        help="Give a part of the expression a name, or move a part of the code to a function",
    )


def _reject_deep_tree(body: list[ASTNode]) -> None:
    """Raise a ParserError at the first node that is more than `_MAX_DEPTH` levels below a statement."""
    pending: list[tuple[Any, int, Token | None]] = [(node, 1, None) for node in reversed(body)]
    visited: dict[int, int] = {}  # Metadata can name a node that is also a child.
    while pending:
        value, depth, token = pending.pop()
        if isinstance(value, ASTNode):
            if visited.get(id(value), 0) >= depth:
                continue
            visited[id(value)] = depth
            token = value.token or token
            if depth > _MAX_DEPTH:
                raise _too_deep(token)
            if type(value.value) not in _LEAVES:
                pending.append((value.value, depth + 1, token))
            if value.metadata:
                pending += [(item, depth + 1, token) for item in value.metadata.values() if type(item) not in _LEAVES]
            value = value.children
        elif isinstance(value, dict):
            value = value.values()
        elif type(value) in _NODE_HOLDERS:
            value = [getattr(value, name) for name in type(value).__slots__]
        if value and isinstance(value, (list, tuple, type({}.values()))):
            pending += [(item, depth + 1, token) for item in value if type(item) not in _LEAVES]


def _describe_expected(expected: set[Any]) -> str:
    """Name the expected tokens as they are written in a program, in a stable order."""
    if expected >= METHOD_NAMES:
        return "a name"
    if TokenAnnotationTypes.INT32 in expected:
        return "a type"
    if TokenIdentifier.IDENTIFIER in expected:
        expected = expected - {TokenIdentifier.PLACEHOLDER}
    names = sorted(
        _TOKEN_NAMES.get(kind)
        or (f"'{kind.lower()}'" if isinstance(kind, TokenKeyword) else f"'{kind}'" if len(kind) < 4 else str(kind))
        for kind in expected
    )
    return names[0] if len(names) == 1 else f"one of {', '.join(names)}"


def _describe_token(token: Token | None) -> str:
    if token is None:
        return _TOKEN_NAMES[TokenIndentation.EOF]
    return _TOKEN_NAMES[token.type] if token.type in _LAYOUT_TOKENS else f"'{token.value}'"


def _starts_operand(token: Token) -> bool:
    return isinstance(token.type, TokenIdentifier | TokenLiteral | TokenAnnotationTypes) or token.type in {
        TokenDelimiter.LBRACE,
        TokenDelimiter.BACKSTICK,
        TokenKeyword.SELF,
        TokenKeyword.AWAIT,
        TokenKeyword.COMPTIME,
    }


class ParserBase:
    """Token cursor, layout helpers, and statement-level recovery.

    Subclasses (``ExpressionParserMixin``, ``StatementParserMixin``) are
    composed at runtime via multiple inheritance; the public ``Parser``
    wires the mixins together.
    """

    if TYPE_CHECKING:
        # Grammar hooks supplied by the composed parser.
        def _expression(self) -> ASTNode:
            raise NotImplementedError

        def _unary(self) -> ASTNode:
            raise NotImplementedError

        def _match_expression(self) -> ASTNode:
            raise NotImplementedError

        def _try_expression(self) -> ASTNode:
            raise NotImplementedError

        def _await_expression(self) -> ASTNode:
            raise NotImplementedError

        def _perform_expression(self) -> ASTNode:
            raise NotImplementedError

        def _handler_expression(self) -> ASTNode:
            raise NotImplementedError

        def _starts_pure_function(self) -> bool:
            raise NotImplementedError

        def _starts_lemma(self) -> bool:
            raise NotImplementedError

        def _accept_pure(self) -> bool:
            raise NotImplementedError

        def _effect_action(self) -> ASTNode:
            raise NotImplementedError

        def _parse_type_arguments(self) -> tuple[ASTNode, ...]:
            raise NotImplementedError

        def _looks_like_direct_type_application(self) -> bool:
            raise NotImplementedError

        def _looks_like_explicit_application(self) -> bool:
            raise NotImplementedError

        def _looks_like_multiple_type_arguments(self) -> bool:
            raise NotImplementedError

        def _looks_like_type_arguments(self) -> bool:
            raise NotImplementedError

        def _looks_like_valid_type_application(self) -> bool:
            raise NotImplementedError

    def __init__(self, tokens: list[Token], source_lines: list[str] | None = None):
        self.tokens = tokens
        self.pos = 0
        # Source lines let assertions report the text of their expression.
        self._source_lines = source_lines
        self._ast: dict[str, Any] = {"type": ASTType.PROGRAM, "body": []}
        self._errors: list[ParserError] = []
        # Open `unsafe:` blocks, so a declaration C must see can say why it cannot sit there.
        self._unsafe_blocks = 0
        # The name and the type parameters of the class whose body is read, which `Self` stands for.
        self._own_class: tuple[str, tuple[str, ...]] | None = None
        # Depth before each token (and at end of input), even after a cursor jump.
        self._indentation_depths = [0]
        depth = 0
        for token in tokens:
            if token.type == TokenIndentation.INDENT:
                depth += 1
            elif token.type == TokenIndentation.DEDENT:
                depth = max(0, depth - 1)
            self._indentation_depths.append(depth)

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

    def _source_text(self, start: int) -> str | None:
        """Return the source text from the token at ``start`` to the last consumed token, on one line."""
        if self._source_lines is None or start >= self.pos:
            return None
        first, last = self.tokens[start], self.tokens[self.pos - 1]
        if last.end_column is None or last.line > len(self._source_lines):
            return None
        lines = self._source_lines[first.line - 1 : last.line]
        lines[-1] = lines[-1][: last.end_column - 1]
        lines[0] = lines[0][first.column - 1 :]
        return " ".join(line.strip() for line in lines)

    def _reserved_keyword_error(self, token: Token | None) -> ParserError | None:
        reserved = {
            "var",
            "struct",
            "with",
            "defer",
            "region",
            "alloc",
            "to_heap",
            "to_region",
            "linear",
            "affine",
            "until",
            "errdefer",
            "migrate",
            "goto",
            "impl",
            "implements",
            "macro",
        }
        if token is None or not isinstance(token.type, TokenKeyword) or token.value not in reserved:
            return None
        message = f"Keyword '{token.value}' is reserved"
        if token.value in {"linear", "affine"}:
            message = f"'{token.value}' goes only before 'let' or 'const'"
        if token.value == "var":
            message += ". Use 'let' to declare a variable and ':=' to reassign it"
        return ParserError(message, token.type, token.value, token.line, token.column)

    def _match(self, expected_types: set[str]) -> Token:
        """Consume token if it matches expected_type, else raise SyntaxError."""
        token = self._current_token()
        if token and token.type in expected_types:
            self._advance()
            return token
        if error := self._reserved_keyword_error(token):
            raise error
        expected = _describe_expected(expected_types)
        advice = ", a reserved word: choose another name" if expected == "a name" and self._is_taken_name(token) else ""
        raise ParserError(
            f"Expected {expected} but got {_describe_token(token)}{advice}",
            token.type if token else None,
            token.value if token else None,
            token.line if token else None,
            token.column if token else None,
        )

    def _is_taken_name(self, token: Token | None) -> bool:
        """Report whether a word of the language stands where a program gives a name, as in `let set = 1`."""
        return (
            token is not None
            and str(token.value).isidentifier()
            and token.type not in {TokenIdentifier.IDENTIFIER, TokenKeyword.SELF}
            # A string literal compares equal to the type `string`; see LITERALS_EQUAL_TO_TYPES.
            and (type(token.type) is not TokenLiteral or token.type == TokenLiteral.NONE)
            and getattr(self._next_token(), "type", None) != TokenIdentifier.IDENTIFIER
        )

    def _method_name(self) -> Token:
        """Consume the name of a method after `fn`, which can be a reserved word."""
        token = self._current_token()
        # Some literals compare equal to the type of the same name; see LITERALS_EQUAL_TO_TYPES.
        return self._match({TokenIdentifier.IDENTIFIER} if token and type(token.type) is TokenLiteral else METHOD_NAMES)

    def _starts_named_field(self) -> bool:
        """Report whether a colon follows the current word, which then names a field, also when it is reserved."""
        return getattr(self._next_token(), "type", None) == TokenDelimiter.COLON

    def _field_name(self, others: set[Any] | None = None) -> Token:
        """Consume the name of a field. It can be a reserved word where a colon follows, as in `type: string`."""
        if self._starts_named_field():
            return self._method_name()
        return self._match({TokenIdentifier.IDENTIFIER} | (others or set()))

    def _indentation_error(self, token: Token | None) -> ParserError:
        return ParserError(
            "Unexpected indentation",
            token.type if token else None,
            token.value if token else None,
            token.line if token else None,
            token.column if token else None,
            code="E0389",
            help="Only a line that ends with ':' opens a block. Start this line where its block starts",
        )

    def _skip_unexpected_indentation(self, depth: int) -> bool:
        """Report lines that are deeper than their block at ``depth``, and skip them so each group is one error.

        A line after a statement that spans several lines can be too deep without an INDENT of its own.
        """
        token = self._current_token()
        if token is None or token.type != TokenIndentation.INDENT and self._indentation_depth() <= depth:
            return False
        self._errors.append(
            self._indentation_error(self._next_token() if token.type == TokenIndentation.INDENT else token)
        )
        self._advance()
        while self._indentation_depth() > depth and self._current_token() is not None:
            self._advance()
        return True

    def _skip_lambda_block(self) -> bool:
        """Report an indented body after `=>`, and skip it up to its end or to a bracket opened before the lambda."""
        depth, start = self._indentation_depth(), self.pos
        while self._accept({TokenIndentation.NEWLINE}):
            pass
        if self.pos == start or not self._accept({TokenIndentation.INDENT}):
            self.pos = start
            return False
        first = self.tokens[self.pos]
        self._errors.append(
            ParserError(
                "A lambda body is one expression on the line of its '=>', not a block",
                first.type,
                first.value,
                first.line,
                first.column,
                code="E0389",
                help="Declare a local function with 'fn' for a body with statements, and use its name here",
            )
        )
        brackets = 0
        while self._indentation_depth() > depth:
            token = self.tokens[self.pos]
            brackets += (token.type in OPENING_BRACKETS) - (token.type in CLOSING_BRACKETS)
            if brackets < 0:
                break
            self._advance()
        return True

    def _open_block(self) -> int | None:
        """Enter the indented block after a header, past blank and comment lines, and return its depth.

        None: the body was there but not indented; it is reported and skipped.
        """
        # Leave the header's newline available for recovery if no body follows.
        header_end = self.pos
        self._match({TokenIndentation.NEWLINE})
        while self._accept({TokenIndentation.NEWLINE}):
            pass
        try:
            self._match({TokenIndentation.INDENT})
        except ParserError as error:
            if not self._skip_misplaced_block_line():
                self.pos = header_end
                raise
            self._errors.append(error)
            return None
        return self._indentation_depth()

    def _skip_misplaced_block_line(self) -> bool:
        """Skip a first body line that is not indented, together with the deeper lines after it.

        They are the body when the line does not open a block of its own. A line that closes a bracket of the header
        belongs to it too.
        """
        depth, start = self._indentation_depth(), self.pos
        brackets = 0
        while (token := self.tokens[self.pos]).type not in _LAYOUT_TOKENS:
            brackets += (token.type in OPENING_BRACKETS) - (token.type in CLOSING_BRACKETS)
            if brackets < 0:
                return True
            self._advance()
        opens_block = self.pos == start or self.tokens[self.pos - 1].type == TokenDelimiter.COLON
        while self._accept({TokenIndentation.NEWLINE}):
            pass
        if opens_block or not self._accept({TokenIndentation.INDENT}):
            return False
        while self._indentation_depth() > depth:
            self._advance()
        return True

    def _next_block_line(self, depth: int | None) -> Token | None:
        """Move to the next line of the block at ``depth`` and return its first token, or leave the block: None."""
        if depth is None:
            return None
        while (token := self._current_token()) and token.type != TokenIndentation.EOF:
            if token.type == TokenIndentation.DEDENT and self._indentation_depth(self.pos + 1) < depth:
                self._advance()
                return None
            # An inner DEDENT ends the lines of a ternary that spans several lines.
            if token.type in {TokenIndentation.NEWLINE, TokenIndentation.DEDENT}:
                self._advance()
            elif not self._skip_unexpected_indentation(depth):
                return token
        return None

    def _accept(self, expected_types: Any) -> Token | None:
        """Consumes and returns the current token if its type matches, else None."""
        token = self._current_token()
        if token and token.type in expected_types:
            self._advance()
            return token
        return None

    def _match_signature_stub(self) -> None:
        self._match({TokenDelimiter.COLON})
        depth = self._open_block()
        if depth is None:
            return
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
        while self._accept({TokenIndentation.NEWLINE}) or self._skip_unexpected_indentation(depth):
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

    def _expect_line_end(self, statement: ASTNode | None) -> None:
        """Report text that follows a statement on its line, and skip it.

        A statement that ends with an indented block has already consumed its line break.
        """
        token, previous = self._current_token(), self._previous_token()
        if token is None or token.type in _LAYOUT_TOKENS or previous is None or previous.type in _LAYOUT_TOKENS:
            return
        depth = self._indentation_depth()
        self._synchronize()
        error = self._reserved_keyword_error(token)
        if error is None:
            last = statement
            while last is not None and last.children:
                last = last.children[-1]
            help_text = "Write each statement on its own line"
            if token.type in {TokenDelimiter.RPAREN, TokenDelimiter.RBRACKET, TokenDelimiter.RBRACE}:
                help_text = f"This '{token.value}' has no opening bracket"
            elif token.type == TokenDelimiter.COMMA:
                help_text = "A tuple needs parentheses: `(first, second)`"
            elif previous.value in {"requires", "ensures", "invariant", "decreases"}:
                help_text = (
                    "A contract goes before the other statements of a function or a loop, and after the fields of a "
                    "record"
                )
            elif last is not None and last.token is previous and last.type == ASTType.IDENTIFIER:
                if getattr(self._previous_token(), "type", None) == TokenDelimiter.COLON:
                    help_text = f"'{previous.value}' does not start a block"
                elif _starts_operand(token):
                    help_text = f"To call '{previous.value}', put its arguments in parentheses: `{previous.value}(...)`"
            error = ParserError(
                f"Expected a new line after the statement but got {_describe_token(token)}",
                token.type,
                token.value,
                token.line,
                token.column,
                code="E0388",
                help=help_text,
            )
        self._errors.append(error)
        self._synchronize_nested_block(depth)

    def _indentation_depth(self, position: int | None = None) -> int:
        """Indentation depth before the given token position or current cursor."""
        return self._indentation_depths[self.pos if position is None else position]

    def _synchronize_to_depth(self, target_depth: int) -> None:
        """Stop at the next sibling statement boundary.

        Used by ``_get_wrapped_block`` after a sibling statement error so we
        move past the malformed statement without consuming the next one. A
        statement at the caller's depth is identified by its leading token
        being a statement-starting keyword (the lexical cues parsed by
        ``_statement``) or a NEWLINE that terminates the current line.
        """
        while (token := self._current_token()) is not None:
            if token.type == TokenIndentation.EOF:
                return
            if token.type == TokenIndentation.NEWLINE:
                return
            depth = self._indentation_depth()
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

    def _synchronize_nested_block(self, target_depth: int) -> None:
        """Skip the indented body of a malformed nested statement, if present.

        When recovery starts in the header, look for the body's INDENT
        after the line break. Without one, leave the line break for the
        caller so a sibling statement or enclosing DEDENT stays untouched.
        """
        if self._indentation_depth() <= target_depth:
            if getattr(self._previous_token(), "type", None) == TokenIndentation.DEDENT:
                return
            self._synchronize()
            header_end = self.pos
            while self._accept({TokenIndentation.NEWLINE}):
                pass
            if not self._accept({TokenIndentation.INDENT}):
                self.pos = header_end
                return

        while (token := self._current_token()) is not None:
            if token.type == TokenIndentation.EOF:
                return
            self._advance()
            if token.type == TokenIndentation.DEDENT and self._indentation_depth() <= target_depth:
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
        sys.setrecursionlimit(max(sys.getrecursionlimit(), _RECURSION_LIMIT))
        malformed = False
        while token := self._current_token():
            if malformed:
                # The lines of a statement that failed to parse are not reported as unexpected indentation.
                malformed = token.type in _LAYOUT_TOKENS or self._indentation_depth() > 0
            elif token.type not in {TokenIndentation.NEWLINE, TokenIndentation.DEDENT}:
                if self._skip_unexpected_indentation(0):
                    continue
            try:
                if (stmt := self._statement()) and stmt.type == ASTType.UNSAFE_BLOCK:
                    self._ast["body"].extend(stmt.children)
                elif stmt:
                    self._ast["body"].append(stmt)
                self._expect_line_end(stmt)
            except (ParserError, RecursionError) as error:
                self._errors.append(error if isinstance(error, ParserError) else _too_deep(self._current_token()))
                self._synchronize()
                malformed = True
        if not self._errors and len(self.tokens) > _MAX_DEPTH:  # A level needs a token.
            try:
                _reject_deep_tree(self._ast["body"])
            except ParserError as error:
                self._errors.append(error)
        if self._errors:
            self._locate_error_ends()
            raise ExceptionGroup("Parsing errors occurred", self._errors)
        if any(token.value == "Matrix" and token.type == TokenIdentifier.IDENTIFIER for token in self.tokens):
            self._ast["uses_matrix"] = True
        if any(token.value == "RefinementError" for token in self.tokens):
            self._ast["names_refinement_error"] = True
        return self._ast

    def _locate_error_ends(self) -> None:
        """Give each error the end of the token it was reported at; only runs on failure."""
        tokens: dict[tuple[int | None, int | None], Token] = {
            (token.line, token.column): token for token in self.tokens
        }
        for error in self._errors:
            token = tokens.get((error.line, error.column))
            if token is not None and token.end_column is not None:
                error.end_line = token.line
                error.end_column = token.end_column


__all__ = ["ParserBase"]

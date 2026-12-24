"""Matrix literals: ``m![1, 2]`` and ``m![[1, 2], [3, 4]]``."""

from src.lexer import Token, TokenDelimiter, TokenIdentifier, TokenLiteral, TokenOperator
from src.parser.base import ParserBase
from src.parser.schema import ASTNode, ASTType, ParserError

# Kept in step with SIGIL_MATRIX_MAX_RANK in src/runtime/matrix/matrix.h.
MAX_MATRIX_RANK = 32


def _touches(left: Token, right: Token) -> bool:
    return left.line == right.line and left.end_column == right.column


class MatrixLiteralParserMixin(ParserBase):
    """Parse the matrix literal into one flat node.

    The children are the elements in row-major order and the value is the shape, so later stages
    see an ordinary sequence of expressions.
    """

    def _starts_matrix_literal(self, token: Token) -> bool:
        """Report whether the cursor is at ``m![`` written without spaces. ``m`` alone stays a name."""
        if token.type != TokenIdentifier.IDENTIFIER or token.value != "m" or self.pos + 2 >= len(self.tokens):
            return False
        bang, bracket = self.tokens[self.pos + 1 : self.pos + 3]
        return (
            bang.type == TokenOperator.EXCLAMATION
            and bracket.type == TokenDelimiter.LBRACKET
            and _touches(token, bang)
            and _touches(bang, bracket)
        )

    def _matrix_literal(self) -> ASTNode:
        token = self._match({TokenIdentifier.IDENTIFIER})
        self._match({TokenOperator.EXCLAMATION})
        elements: list[ASTNode] = []
        shape = self._matrix_row(elements, 1)
        self._ast["uses_matrix"] = True
        return ASTNode(type=ASTType.MATRIX_LITERAL, value=shape, children=elements, token=token)

    def _matrix_row(self, elements: list[ASTNode], depth: int) -> tuple[int, ...]:
        """Read one bracketed row, append its elements, and return its shape."""
        bracket = self._match({TokenDelimiter.LBRACKET})
        if depth > MAX_MATRIX_RANK:
            raise self._matrix_error(bracket, f"A matrix literal has at most {MAX_MATRIX_RANK} dimensions")
        inner: tuple[int, ...] | None = None
        length = 0
        while (token := self._current_token()) and token.type != TokenDelimiter.RBRACKET:
            if token.type == TokenLiteral.ELLIPSIS:
                raise self._matrix_error(
                    token,
                    "A matrix literal cannot spread a value",
                    "Write every element, or build the matrix with `matrix.from_rows` or `matrix.from_nested`",
                )
            if token.type == TokenDelimiter.LBRACKET:
                shape = self._matrix_row(elements, depth + 1)
            else:
                elements.append(self._expression())
                shape = ()
            if inner is None:
                inner = shape
            elif shape != inner:
                raise self._ragged_error(token, inner, shape)
            length += 1
            if not self._accept({TokenDelimiter.COMMA}):
                break
        self._match({TokenDelimiter.RBRACKET})
        return (length, *(inner or ()))

    def _ragged_error(self, token: Token, first: tuple[int, ...], found: tuple[int, ...]) -> ParserError:
        if bool(first) != bool(found):
            return self._matrix_error(
                token,
                "A matrix literal cannot mix elements and rows at one level",
                "Put every element at the same depth, as in `m![[1, 2], [3, 4]]`",
            )
        if len(first) != len(found):
            message = f"The depth of this row is {len(found)}, but the depth of the first row is {len(first)}"
        elif first[0] != found[0]:
            message = f"This row has length {found[0]}, but the first row has length {first[0]}"
        else:
            message = f"This row has shape {list(found)}, but the first row has shape {list(first)}"
        return self._matrix_error(token, message, "Every row of a matrix has the same shape")

    @staticmethod
    def _matrix_error(token: Token, message: str, help_text: str | None = None) -> ParserError:
        return ParserError(message, token.type, token.value, token.line, token.column, code="E0397", help=help_text)

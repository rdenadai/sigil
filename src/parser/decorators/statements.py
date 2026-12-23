"""Decorator declaration parsing."""

from src.lexer import TokenIndentation, TokenOperator
from src.parser.schema import ASTNode, ASTType, ParserError


class DecoratorParserMixin:
    def _decorated_statement(self) -> ASTNode:
        token = self._match({TokenOperator.AT})
        decorator = self._expression()
        self._match({TokenIndentation.NEWLINE})
        while self._accept({TokenIndentation.NEWLINE}):  # type: ignore[attr-defined]
            pass
        if getattr(self._current_token(), "type", None) == TokenIndentation.INDENT:  # type: ignore[attr-defined]
            raise self._indentation_error(self._next_token())  # type: ignore[attr-defined]
        declaration = self._statement()
        if declaration is None:
            raise ParserError("Decorator must precede a declaration", token.type, token.value, token.line, token.column)
        record = declaration.children[0] if declaration.type == ASTType.EXPORT_DECLARATION else declaration
        if record.type == ASTType.RECORD_DECLARATION:
            # A record takes no decorator; `@repr(C)` is a compiler attribute that gives it C struct layout.
            argument = (
                decorator.children[0] if decorator.type == ASTType.CALL_EXPRESSION and decorator.children else None
            )
            if not (
                decorator.value == "repr"
                and len(decorator.children) == 1
                and argument is not None
                and argument.type == ASTType.IDENTIFIER
                and argument.value == "C"
            ):
                raise ParserError(
                    "A record takes only the @repr(C) attribute", token.type, token.value, token.line, token.column
                )
            if self._indentation_depth() != 0:  # type: ignore[attr-defined]
                raise self._top_level_error("@repr(C) records", token)  # type: ignore[attr-defined]
            record.metadata["repr_c"] = True
            return declaration
        if declaration.type == ASTType.MAIN_DECLARATION:
            raise ParserError("Decorators cannot be applied to main", token.type, token.value, token.line, token.column)
        if declaration.type not in {ASTType.CLASS_DECLARATION, ASTType.FUNCTION_DECLARATION, ASTType.DECORATOR}:
            raise ParserError(
                "Decorators may only precede function or class declarations",
                token.type,
                token.value,
                token.line,
                token.column,
            )
        return ASTNode(
            type=ASTType.DECORATOR,
            value=decorator,
            children=[declaration],
            token=token,
        )

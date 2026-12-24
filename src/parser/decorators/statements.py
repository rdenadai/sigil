"""Decorator declaration parsing."""

from src.lexer import Token, TokenIndentation, TokenOperator
from src.parser.schema import ASTNode, ASTType, ParserError


# A compiler attribute like `@repr(C)`: the call ends the value of a `linear` or `affine` variable.
FINISHES = "finishes"
# The metadata of a function with the attribute `@verify(strict)`: a build fails without a proof of its checks.
VERIFY_STRICT = "verify_strict"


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
        if decorator.value == FINISHES and decorator.type in {ASTType.IDENTIFIER, ASTType.CALL_EXPRESSION}:
            return self._finishing_function(decorator, declaration, token)
        if self._is_verify_strict(decorator):
            return self._strict_function(declaration, token)
        if FINISHES in declaration.metadata:
            raise self._finishes_error("A function with @finishes takes no other decorator", token)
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

    @staticmethod
    def _is_verify_strict(decorator: ASTNode) -> bool:
        """`@verify(strict)`. A decorator of the program can still have the name `verify`, with other arguments."""
        return (
            decorator.type == ASTType.CALL_EXPRESSION
            and decorator.value == "verify"
            and [(child.type, child.value) for child in decorator.children] == [(ASTType.IDENTIFIER, "strict")]
        )

    def _strict_function(self, declaration: ASTNode, token: Token) -> ASTNode:
        function = declaration.children[0] if declaration.type == ASTType.EXPORT_DECLARATION else declaration
        if function.type not in {ASTType.FUNCTION_DECLARATION, ASTType.MAIN_DECLARATION}:
            raise self._finishes_error("@verify(strict) goes only before a function", token)
        if self._indentation_depth() != 0:  # type: ignore[attr-defined]
            raise self._top_level_error("@verify(strict) functions", token)  # type: ignore[attr-defined]
        function.metadata[VERIFY_STRICT] = True
        return declaration

    @staticmethod
    def _finishes_error(message: str, token: Token) -> ParserError:
        return ParserError(message, token.type, token.value, token.line, token.column)

    def _finishing_function(self, attribute: ASTNode, declaration: ASTNode, token: Token) -> ASTNode:
        """Mark a function with the parameter that `@finishes(parameter)` names."""
        function = declaration.children[0] if declaration.type == ASTType.EXPORT_DECLARATION else declaration
        if function.type == ASTType.DECORATOR or FINISHES in function.metadata:
            raise self._finishes_error("A function with @finishes takes no other decorator", token)
        if function.type not in {ASTType.FUNCTION_DECLARATION, ASTType.EXTERN_DECLARATION}:
            raise self._finishes_error("@finishes goes only before a function or a method", token)
        names = attribute.children if attribute.type == ASTType.CALL_EXPRESSION else []
        if len(names) != 1 or names[0].type != ASTType.IDENTIFIER:
            raise self._finishes_error("Before a function, @finishes names one parameter: @finishes(name)", token)
        if names[0].value not in {parameter.name for parameter in function.value.params}:
            raise self._finishes_error(f"'{function.value.name}' has no parameter '{names[0].value}'", names[0].token)
        function.metadata[FINISHES] = names[0].value
        return declaration

    def _finishes_method(self) -> Token | None:
        """Read `@finishes` before a class or protocol member; a method takes no other `@`."""
        token = self._accept({TokenOperator.AT})  # type: ignore[attr-defined]
        if token is None:
            return None
        attribute = self._expression()  # type: ignore[attr-defined]
        if attribute.value != FINISHES or attribute.type not in {ASTType.IDENTIFIER, ASTType.CALL_EXPRESSION}:
            raise self._finishes_error("A method takes no decorator, only @finishes", token)
        if attribute.type == ASTType.CALL_EXPRESSION:
            raise self._finishes_error("Before a method, @finishes takes no name: it ends the object", token)
        self._match({TokenIndentation.NEWLINE})  # type: ignore[attr-defined]
        while self._accept({TokenIndentation.NEWLINE}):  # type: ignore[attr-defined]
            pass
        return token

    def _mark_finishing(self, method: ASTNode, token: Token | None) -> ASTNode:
        """Mark a method that ends its object."""
        if token is None:
            return method
        if method.type not in {ASTType.CLASS_METHOD, ASTType.PROTOCOL_METHOD}:
            raise self._finishes_error("@finishes goes only before a function or a method", token)
        name = method.value.fn.name
        if name == "new" or getattr(method.value, "is_static", False):
            raise self._finishes_error(f"@finishes ends an object, and '{name}' is not called on one", token)
        method.metadata[FINISHES] = "self"
        return method

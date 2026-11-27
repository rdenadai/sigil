"""Grammar for effect declarations, operations, and handlers."""

from src.lexer import (
    TokenDelimiter,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenOperator,
)
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType, ParserError


class EffectsParserMixin:
    def _effect_clause(self) -> tuple[str, ...]:
        if not self._accept({TokenOperator.AMPERSAND}):
            return ()
        self._match({TokenDelimiter.LBRACE})
        names = [self._match({TokenIdentifier.IDENTIFIER}).value]
        while self._accept({TokenDelimiter.COMMA}):
            names.append(self._match({TokenIdentifier.IDENTIFIER}).value)
        self._match({TokenDelimiter.RBRACE})
        return tuple(names)

    def _effect_declaration(self) -> ASTNode:
        token = self._match({TokenKeyword.EFFECT})
        name = self._match({TokenIdentifier.IDENTIFIER}).value
        self._match({TokenDelimiter.COLON})
        self._match({TokenIndentation.NEWLINE})
        self._match({TokenIndentation.INDENT})
        operations = []
        while (current := self._current_token()) and current.type != TokenIndentation.DEDENT:
            if current.type == TokenIndentation.NEWLINE:
                self._advance()
                continue
            operation_token = self._match({TokenKeyword.FN, TokenKeyword.FUNCTION})
            operation_name = self._match({TokenIdentifier.IDENTIFIER})
            self._match({TokenDelimiter.LPAREN})
            params = []
            if self._current_token() and self._current_token().type != TokenDelimiter.RPAREN:
                params = self._get_wrapped_params()
            self._match({TokenDelimiter.RPAREN})
            if any(param.default is not None or not param.has_annotation for param in params):
                raise ParserError("Effect operation parameters require types and cannot have defaults")
            self._match({TokenOperator.ARROW})
            result_type = self._parse_type()
            self._match_signature_stub()  # type: ignore[attr-defined]
            operations.append(
                ASTNode(
                    type=ASTType.EFFECT_OPERATION,
                    value=ASTFunctionDeclaration(
                        operation_name.value,
                        params,
                        result_type.value,
                        return_type_node=result_type,
                    ),
                    token=operation_token,
                )
            )
        self._match({TokenIndentation.DEDENT})
        return ASTNode(type=ASTType.EFFECT_DECLARATION, value=name, children=operations, token=token)

    def _perform_expression(self) -> ASTNode:
        token = self._match({TokenKeyword.PERFORM})
        effect = self._match({TokenIdentifier.IDENTIFIER}).value
        self._match({TokenDelimiter.DOT})
        operation = self._match({TokenIdentifier.IDENTIFIER}).value
        self._match({TokenDelimiter.LPAREN})
        arguments = []
        if self._current_token() and self._current_token().type != TokenDelimiter.RPAREN:
            arguments.append(self._expression())
            while self._accept({TokenDelimiter.COMMA}):
                arguments.append(self._expression())
        self._match({TokenDelimiter.RPAREN})
        return ASTNode(type=ASTType.PERFORM_EXPRESSION, value=(effect, operation), children=arguments, token=token)

    def _handler_expression(self) -> ASTNode:
        token = self._match({TokenKeyword.HANDLE})
        computation = self._expression()
        self._match({TokenDelimiter.COLON})
        self._match({TokenIndentation.NEWLINE})
        self._match({TokenIndentation.INDENT})
        clauses = []
        while (current := self._current_token()) and current.type != TokenIndentation.DEDENT:
            if current.type == TokenIndentation.NEWLINE:
                self._advance()
                continue
            clause_token = self._match({TokenKeyword.EFFECT})
            effect = self._match({TokenIdentifier.IDENTIFIER}).value
            self._match({TokenDelimiter.DOT})
            operation = self._match({TokenIdentifier.IDENTIFIER}).value
            self._match({TokenDelimiter.LPAREN})
            bindings = []
            if self._current_token() and self._current_token().type != TokenDelimiter.RPAREN:
                bindings.append(self._match({TokenIdentifier.IDENTIFIER}).value)
                while self._accept({TokenDelimiter.COMMA}):
                    bindings.append(self._match({TokenIdentifier.IDENTIFIER}).value)
            self._match({TokenDelimiter.RPAREN})
            short_form = bool(self._accept({TokenOperator.DOUBLE_ARROW}))
            if short_form:
                action = self._effect_action()
                self._match({TokenIndentation.NEWLINE})
                body = [action]
            else:
                self._match({TokenDelimiter.COLON})
                self._match({TokenIndentation.NEWLINE})
                while self._current_token() and self._current_token().type == TokenIndentation.NEWLINE:
                    self._advance()
                self._match({TokenIndentation.INDENT})
                body = self._get_wrapped_block()
            clauses.append(
                ASTNode(
                    type=ASTType.HANDLER_CLAUSE,
                    value=(effect, operation, tuple(bindings)),
                    children=body,
                    token=clause_token,
                    metadata={"short_form": short_form},
                )
            )
        self._match({TokenIndentation.DEDENT})
        return ASTNode(type=ASTType.HANDLE_EXPRESSION, children=[computation, *clauses], token=token)

    def _effect_action(self) -> ASTNode:
        token = self._match({TokenKeyword.RESUME, TokenKeyword.ABORT})
        value = self._expression()
        kind = ASTType.RESUME_EXPRESSION if token.type == TokenKeyword.RESUME else ASTType.ABORT_EXPRESSION
        return ASTNode(type=kind, children=[value], token=token)


__all__ = ["EffectsParserMixin"]

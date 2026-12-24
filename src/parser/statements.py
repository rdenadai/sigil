"""Statement and declaration grammar for the parser.

``StatementParserMixin`` owns declarations, control-flow statements,
function and class definitions, and the top-level
statement dispatch. It composes on top of ``ParserBase`` via multiple
inheritance; the public ``Parser`` wires this mixin together with
``ExpressionParserMixin`` and ``ParserBase``.
"""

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
from src.lexer.scanners import decode_integer_literal, is_custom_numeric_suffix
from src.parser.constants import (
    COLLECTION_ANNOTATIONS,
    METHOD_NAMES,
    TYPE_DEFAULT_FACTORIES,
    TYPE_PARSE,
)
from src.parser.contracts import ContractParserMixin
from src.parser.declarations import DeclarationStatementParserMixin, ExternParserMixin
from src.parser.matching import MatchParserMixin
from src.parser.properties import generator_function
from src.parser.schema import (
    ASTDeclaration,
    ASTFunctionDeclaration,
    ASTNode,
    ASTType,
    ASTTypeValue,
    ParserError,
)


class StatementParserMixin(ContractParserMixin, DeclarationStatementParserMixin, ExternParserMixin, MatchParserMixin):
    """Statement-level grammar: declarations, control flow, and classes."""

    def _assignment(self) -> ASTNode:
        """Parses variable declarations and assignments."""
        token_c = self._match({TokenKeyword.LET, TokenKeyword.CONST})
        is_const = token_c.type == TokenKeyword.CONST if token_c else False
        if self._starts_destructuring():  # type: ignore[attr-defined]
            return self._destructuring_declaration(is_const=is_const)  # type: ignore[attr-defined]
        identifier_token = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})

        attr_type = None
        type_name = None
        declared_type: ASTNode | None = None
        if (token := self._current_token()) and token.type == TokenDelimiter.COLON:
            self._match({TokenDelimiter.COLON})
            # Peek the next token to decide scalar/custom vs. generic parser.
            # A generic annotation always follows its base with ``[``.
            if (next_t := self._current_token()) and (
                next_t.type in COLLECTION_ANNOTATIONS or self._looks_like_generic_type()  # type: ignore[attr-defined]
            ):
                declared_type = self._parse_type()
                attr_type = (
                    declared_type.value
                    if declared_type.value in COLLECTION_ANNOTATIONS
                    else TokenAnnotationTypes.OBJECT
                )
                type_name = declared_type.value if declared_type.value not in COLLECTION_ANNOTATIONS else None
            elif next_t is not None and next_t.type == TokenLiteral.NONE:
                # Keep an explicit `None` annotation apart from an inferred binding, which reads `None` as Option.
                declared_type = self._parse_type()  # type: ignore[attr-defined]
                attr_type = TokenAnnotationTypes.NONE
            else:
                attr_type, type_name = self._define_attribute_type()

        token_assign = self._accept({TokenOperator.EQUAL})
        if token_assign:
            value: ASTNode = self._expression()
            if attr_type is None:
                attr_type = TYPE_PARSE.get(value.type, TokenAnnotationTypes.NONE)
                if value.type == ASTType.INTEGER_LITERAL:
                    try:
                        fits_int32 = decode_integer_literal(str(value.value)) < 2**31
                    except ValueError:
                        fits_int32 = False
                    if not fits_int32:
                        # Let the analyzer infer a wider type or report overflow.
                        attr_type = TokenAnnotationTypes.NONE
        elif attr_type == TokenAnnotationTypes.NONE:
            value = ASTNode(type=ASTType.NONE_LITERAL, value=None, token=None)
        else:
            value = TYPE_DEFAULT_FACTORIES.get(attr_type, TYPE_DEFAULT_FACTORIES.get(TokenAnnotationTypes.NONE))()

        return ASTNode(
            ASTType.CONSTANT_DECLARATION if is_const else ASTType.VARIABLE_DECLARATION,
            value=ASTDeclaration(
                name=identifier_token.value,
                var_type=TokenAnnotationTypes.NONE if attr_type is None else attr_type,
                type_name=type_name,
                declared_type=declared_type,
            ),
            children=[value],
            token=identifier_token,
        )

    def _linear_or_affine(self) -> ASTNode:
        """Parse `linear` or `affine` before a declaration of one name, whose value the analyzer follows."""
        next_token = self._next_token()
        if next_token is None or next_token.type not in {TokenKeyword.LET, TokenKeyword.CONST}:
            self._match({TokenKeyword.LET})  # Reports the misplaced word.
        word = self._match({TokenKeyword.LINEAR, TokenKeyword.AFFINE})
        declaration = self._assignment()
        problem = None
        if declaration.type == ASTType.DESTRUCTURING_DECLARATION:
            problem = "declares one name, not a pattern"
        elif declaration.value.name == "_":
            problem = "needs a name, and '_' is not one"
        elif declaration.children[0].token is None:
            problem = "needs a value"
        if problem is not None:
            raise ParserError(f"'{word.value}' {problem}", word.type, word.value, word.line, word.column)
        declaration.metadata["ownership"] = word.value
        return declaration

    def _get_wrapped_block(self, clauses: list[ASTNode] | None = None) -> list[ASTNode]:
        """Parse a block of statements wrapped in indentation.

        Recovers from individual malformed statements via
        ``_synchronize_to_depth``; the rest of the block keeps parsing. The
        block-level recovery keeps siblings inside the enclosing block
        instead of bubbling the error up and dropping the whole function;
        see tests/parser/test_parser_recovery.py.

        The contract clauses at the start of a function body go to ``clauses``.
        """
        body: list[ASTNode] = []
        block_depth = self._open_block()
        if block_depth is None:
            return body
        malformed = False
        while self._indentation_depth() >= block_depth:
            token = self._current_token()
            if token is None or token.type == TokenIndentation.EOF:
                break
            # A DEDENT whose *post-consume* depth falls below our block
            # closes the block. Inner DEDENTs (closing nested blocks) keep
            # us parsing siblings.
            if token.type == TokenIndentation.DEDENT and self._indentation_depth(self.pos + 1) < block_depth:
                break
            # Layout tokens between statements are silently consumed.
            if token.type in {TokenIndentation.DEDENT, TokenIndentation.NEWLINE}:
                self._advance()
                continue
            if malformed:
                # The lines of a statement that failed to parse are not reported as unexpected indentation.
                malformed = token.type == TokenIndentation.INDENT or self._indentation_depth() > block_depth
            elif self._skip_unexpected_indentation(block_depth):
                continue
            try:
                if clauses is not None and not body and self._starts_contract_clause({"requires", "ensures"}):
                    clauses.append(self._contract_clause())
                    self._expect_line_end(clauses[-1])
                    continue
                stmt = self._statement()
            except ParserError as error:
                self._errors.append(error)
                self._synchronize_to_depth(block_depth)
                malformed = True
                continue
            if stmt and stmt.type == ASTType.UNSAFE_BLOCK:
                body.extend(stmt.children)
            elif stmt:
                body.append(stmt)
            self._expect_line_end(stmt)

        # Consume trailing DEDENT/EOF but do not emit it.
        token = self._current_token()
        if token is not None and token.type in {TokenIndentation.DEDENT, TokenIndentation.EOF}:
            self._advance()
        return body

    def _get_wrapped_params(self, *, allow_self: bool = False) -> list[ASTTypeValue]:
        """Parses a comma-separated parameter list (name[: type][= default]).

        ``self`` is accepted only when the caller identifies an instance
        method. Callers check for an empty parameter list before calling.
        """
        return self._parse_params(allow_self=allow_self, allow_variadic=False)[0]

    def _parse_params(
        self, *, allow_self: bool, allow_variadic: bool, generators: dict[str, ASTNode] | None = None
    ) -> tuple[list[ASTTypeValue], bool]:
        """Parse a parameter list; with ``allow_variadic`` a trailing ``...`` ends it and the flag is True.

        With ``generators`` it is the list of a test: each parameter has a type and no default, and the expression
        after its ``from`` goes to ``generators``.
        """
        params: list[ASTTypeValue] = []
        while True:
            if allow_variadic and params and self._accept({TokenLiteral.ELLIPSIS}):
                return params, True
            accepted_names = {TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER}
            if allow_self:
                accepted_names.add(TokenKeyword.SELF)
            param_name = self._match(accepted_names)
            attr_type = TokenAnnotationTypes.NONE
            type_name = None
            declared_type = None
            has_annotation = bool((token_m := self._current_token()) and token_m.type == TokenDelimiter.COLON)
            if has_annotation:
                self._match({TokenDelimiter.COLON})
                if self._looks_like_generic_type():
                    declared_type = self._parse_type()
                    if declared_type.value in COLLECTION_ANNOTATIONS:
                        attr_type = declared_type.value
                    else:
                        attr_type = TokenAnnotationTypes.OBJECT
                        type_name = str(declared_type.value)
                else:
                    attr_type, type_name = self._define_attribute_type()
            default = None
            if generators is None:
                default = self._expression() if self._accept({TokenOperator.EQUAL}) else None
            elif not has_annotation:
                raise ParserError(
                    f"Test parameter '{param_name.value}' needs a type",
                    param_name.type,
                    param_name.value,
                    param_name.line,
                    param_name.column,
                )
            elif self._accept({TokenKeyword.FROM}):
                generators[param_name.value] = self._expression()

            params.append(
                ASTTypeValue(
                    name=param_name.value,
                    value=attr_type,
                    type_name=type_name,
                    declared_type=declared_type,
                    default=default,
                    has_annotation=has_annotation,
                )
            )

            if (token_t := self._current_token()) and token_t.type == TokenDelimiter.COMMA:
                self._match({TokenDelimiter.COMMA})
            else:
                break
        return params, False

    def _conditional_statement(self) -> ASTNode:
        """Parses if, match, loop, and for statements.

        When the block header parse fails (e.g. ``if true`` missing ``:``),
        the indented body of the malformed block is consumed via
        ``_synchronize_nested_block`` so siblings stay inside the enclosing
        function instead of leaking past the function body's dedent. The
        error is re-raised so the outer ``_get_wrapped_block`` records it.
        """
        token = self._current_token()
        if not token:
            raise ParserError("Unexpected end of input in conditional")

        if token.type == TokenKeyword.IF:
            outer_depth = self._indentation_depth()
            try:
                self._match({TokenKeyword.IF})
                condition = self._expression()
                self._match({TokenDelimiter.COLON})
                body = self._get_wrapped_block()
            except ParserError:
                self._synchronize_nested_block(outer_depth)
                raise
            if_node = ASTNode(type=ASTType.IF_STATEMENT, value=condition, children=body, token=token)

            nodes = [if_node]
            while (token_m := self._current_token()) and token_m.type == TokenKeyword.ELSE:
                self._advance()
                if (token_k := self._current_token()) and token_k.type == TokenKeyword.IF:
                    self._advance()
                    else_if_condition = self._expression()
                    self._match({TokenDelimiter.COLON})
                    body = self._get_wrapped_block()
                    else_if_node = ASTNode(
                        type=ASTType.ELSE_IF_STATEMENT, value=else_if_condition, children=body, token=token_k
                    )
                    nodes.append(else_if_node)
                else:
                    self._match({TokenDelimiter.COLON})
                    body = self._get_wrapped_block()
                    nodes.append(ASTNode(type=ASTType.ELSE_STATEMENT, children=body, token=token_m))
                    break
            return ASTNode(type=ASTType.CONDITIONAL_STATEMENT, children=nodes, token=token)

        if token.type == TokenKeyword.MATCH:
            return self._match_statement()

        if token.type == TokenKeyword.LOOP:
            outer_depth = self._indentation_depth()
            try:
                self._match({TokenKeyword.LOOP})
                current = self._current_token()
                loop_condition = self._expression() if current and current.type != TokenDelimiter.COLON else None
                self._match({TokenDelimiter.COLON})
                body = self._get_wrapped_block()
            except ParserError:
                self._synchronize_nested_block(outer_depth)
                raise
            return ASTNode(type=ASTType.LOOP_STATEMENT, value=loop_condition, children=body, token=token)

        if token.type == TokenKeyword.FOR:
            outer_depth = self._indentation_depth()
            try:
                self._match({TokenKeyword.FOR})
                iterator = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
                iterators = [ASTNode(type=ASTType.IDENTIFIER, value=iterator.value, token=iterator)]
                if self._accept({TokenDelimiter.COMMA}):
                    item = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
                    iterators.append(ASTNode(type=ASTType.IDENTIFIER, value=item.value, token=item))
                self._match({TokenKeyword.IN})
                iterable = self._expression()
                self._match({TokenDelimiter.COLON})
                body = self._get_wrapped_block()
            except ParserError:
                self._synchronize_nested_block(outer_depth)
                raise
            return ASTNode(
                type=ASTType.FOR_STATEMENT,
                value=iterators,
                children=iterators + [iterable] + body,
                token=token,
            )

        raise ParserError("Unexpected token in conditional", token.type, token.value, token.line, token.column)

    def _try_statement(self) -> ASTNode:
        """Parse a ``try:`` block with ``catch`` clauses and ``finally``."""
        outer_depth = self._indentation_depth()
        token = self._match({TokenKeyword.TRY})
        try:
            self._match({TokenDelimiter.COLON})
            body = self._get_wrapped_block()
            clauses: list[ASTNode] = []
            while (current := self._current_token()) and current.type == TokenKeyword.CATCH:
                catch_token = self._advance()
                pattern = None
                if (current := self._current_token()) and current.type == TokenKeyword.AS:
                    self._advance()
                    identifier = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
                    pattern = ASTNode(type=ASTType.IDENTIFIER, value=identifier.value, token=identifier)
                elif current and current.type != TokenDelimiter.COLON:
                    pattern = self._match_pattern(allow_type=False)
                    if self._accept({TokenKeyword.AS}):
                        identifier = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
                        pattern = ASTNode(
                            type=ASTType.BINDING_PATTERN,
                            value=identifier.value,
                            children=[pattern],
                            token=identifier,
                        )
                self._match({TokenDelimiter.COLON})
                clauses.append(
                    ASTNode(
                        type=ASTType.CATCH_CLAUSE,
                        value=pattern,
                        children=self._get_wrapped_block(),
                        token=catch_token,
                    )
                )
            if (current := self._current_token()) and current.type == TokenKeyword.FINALLY:
                finally_token = self._advance()
                self._match({TokenDelimiter.COLON})
                clauses.append(
                    ASTNode(
                        type=ASTType.FINALLY_CLAUSE,
                        children=self._get_wrapped_block(),
                        token=finally_token,
                    )
                )
            if not clauses:
                raise ParserError(
                    "try statement requires catch or finally", token.type, token.value, token.line, token.column
                )
            return ASTNode(type=ASTType.TRY_STATEMENT, value=body, children=clauses, token=token)
        except ParserError:
            if outer_depth > 0:
                self._synchronize_nested_block(outer_depth)
            raise

    def _function_statement(self, *, allow_self: bool = False, extern: bool = False, method: bool = False) -> ASTNode:
        """Parse a function or method declaration.

        With ``extern`` the parameters may end with ``...`` and the body is
        optional: a declaration without one imports a C function.
        """
        is_pure = self._accept_pure()
        is_async = bool(self._accept({TokenKeyword.ASYNC}))
        token_f = self._match({TokenKeyword.FN, TokenKeyword.FUNCTION})

        # Bypass main function here to avoid conflict
        is_main = getattr(self._current_token(), "type", None) == TokenKeyword.MAIN
        if is_main:
            self._match({TokenKeyword.MAIN})
        else:
            # Regular function parsing
            func_name_token = self._match(
                METHOD_NAMES if method else {TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER}
            )

        type_parameters = ()
        type_parameter_bounds = ()
        if self._current_token() and self._current_token().type == TokenDelimiter.LBRACKET:
            type_parameters, type_parameter_bounds = self._parse_type_parameters()

        self._match({TokenDelimiter.LPAREN})

        params: list[ASTTypeValue] = []
        variadic = False
        if (token := self._current_token()) and token.type != TokenDelimiter.RPAREN:
            params, variadic = self._parse_params(allow_self=allow_self, allow_variadic=extern)

        self._match({TokenDelimiter.RPAREN})

        attr_type = TokenAnnotationTypes.NONE
        return_type_name = None
        return_type_node = None
        if (token_an := self._current_token()) and token_an.type == TokenOperator.ARROW:
            self._match({TokenOperator.ARROW})
            if token_an := self._current_token():
                grouped_return = bool(self._accept({TokenDelimiter.LPAREN}))
                if grouped_return:
                    return_type_node = self._parse_type()
                    self._match({TokenDelimiter.RPAREN})
                    attr_type = TokenAnnotationTypes.OBJECT
                    return_type_name = str(return_type_node.value)
                else:
                    token_an = self._current_token()
                is_junction_type = token_an.type in {TokenKeyword.ANY, TokenKeyword.ALL}
                is_generic = self._looks_like_generic_type()  # type: ignore[attr-defined]
                if not grouped_return and (token_an.type in COLLECTION_ANNOTATIONS or is_generic or is_junction_type):
                    return_type_node = self._parse_type(allow_effects=False)
                    if return_type_node.value in COLLECTION_ANNOTATIONS:
                        attr_type = return_type_node.value
                    elif return_type_node.type == ASTType.JUNCTION_TYPE:
                        attr_type = TokenAnnotationTypes.OBJECT
                    else:
                        attr_type = TokenAnnotationTypes.OBJECT
                        return_type_name = str(return_type_node.value)
                elif not grouped_return:
                    attr_type, return_type_name = self._define_attribute_type()

        effects = self._effect_clause()
        has_body = not extern or getattr(self._current_token(), "type", None) == TokenDelimiter.COLON
        body = []
        clauses: list[ASTNode] = []
        if has_body:
            self._match({TokenDelimiter.COLON})
            body = self._get_wrapped_block(clauses)
        metadata: dict[str, Any] = {"extern_variadic": True} if variadic else {}
        if clauses:
            metadata["contract"] = tuple(clauses)
            if not body:
                raise ParserError(
                    "A function needs a statement after its contract",
                    line=clauses[-1].token.line,
                    column=clauses[-1].token.column,
                    code="E0400",
                )

        function = ASTNode(
            type=(
                ASTType.MAIN_DECLARATION
                if is_main
                else ASTType.FUNCTION_DECLARATION
                if has_body
                else ASTType.EXTERN_DECLARATION
            ),
            value=ASTFunctionDeclaration(
                name="main" if is_main else func_name_token.value,
                params=params,
                return_type=attr_type,
                return_type_name=return_type_name,
                return_type_node=return_type_node,
                type_parameters=type_parameters,
                type_parameter_bounds=type_parameter_bounds,
                effects=effects or (),
                is_async=is_async,
                is_pure=is_pure or effects == (),
            ),
            children=body,
            token=token_f,
            metadata=metadata,
        )
        if clauses:
            self._ast.setdefault("contracts", []).append(function)
        return function

    def _return_statement(self) -> ASTNode:
        """Parses return statements; the expression is optional."""
        token = self._match({TokenKeyword.RETURN})
        expr: ASTNode | None = None
        if self._has_expression_ahead():
            expr = self._expression()
            if expr.type == ASTType.ABORT_EXPRESSION:
                return expr  # `abort` is already terminal, so `return` adds nothing.
        return ASTNode(
            type=ASTType.RETURN_STATEMENT,
            value=TokenKeyword.RETURN,
            children=[expr] if expr is not None else [],
            token=token,
        )

    def _yield_statement(self) -> ASTNode:
        """Parse `yield value` or `yield from source`; a bare `yield` has no meaning."""
        token = self._match({TokenKeyword.YIELD})
        delegated = self._current_token() is not None and self._current_token().type == TokenKeyword.FROM
        if delegated:
            self._advance()
        if not self._has_expression_ahead():  # type: ignore[attr-defined]
            raise ParserError("yield requires a value", token.type, token.value, token.line, token.column)
        return ASTNode(
            type=ASTType.YIELD_FROM_STATEMENT if delegated else ASTType.YIELD_STATEMENT,
            children=[self._expression()],
            token=token,
        )

    def _break_statement(self) -> ASTNode:
        token = self._match({TokenKeyword.BREAK})
        return ASTNode(type=ASTType.BREAK_STATEMENT, token=token)

    def _continue_statement(self) -> ASTNode:
        token = self._match({TokenKeyword.CONTINUE})
        return ASTNode(type=ASTType.CONTINUE_STATEMENT, token=token)

    def _assert_statement(self) -> ASTNode:
        """Parse `assert <expression>`; the expression must be bool."""
        start = self.pos
        token = self._match({TokenKeyword.ASSERT})
        if not self._has_expression_ahead():
            raise ParserError("assert requires a condition", token.type, token.value, token.line, token.column)
        condition = self._expression()
        node = ASTNode(
            type=ASTType.ASSERT_STATEMENT,
            value=TokenKeyword.ASSERT,
            children=[condition],
            token=token,
        )
        if (text := self._source_text(start)) is not None:
            node.metadata["source_text"] = text
        return node

    def _starts_test_declaration(self) -> bool:
        """`test` is a keyword only when a string literal follows it, so it stays usable as a name."""
        token = self._current_token()
        next_token = self._next_token()
        return (
            token is not None
            and token.type == TokenIdentifier.IDENTIFIER
            and token.value == "test"
            and next_token is not None
            and next_token.type == TokenLiteral.STRING
        )

    def _unit_test(self) -> ASTNode:
        """Parse `test 'name':` or `test 'name'(parameters):` and its block.

        The body is a function that returns None and has no name a program can call. Each explicit generator is one
        more such function, which draws the value of its parameter.
        """
        top_level = self._indentation_depth() == 0
        token = self._match({TokenIdentifier.IDENTIFIER})
        name = self._match({TokenLiteral.STRING})
        params: list[ASTTypeValue] = []
        generators: dict[str, ASTNode] = {}
        if self._accept({TokenDelimiter.LPAREN}):
            if self._current_token() and self._current_token().type != TokenDelimiter.RPAREN:
                params, _ = self._parse_params(allow_self=False, allow_variadic=False, generators=generators)
            self._match({TokenDelimiter.RPAREN})
        self._match({TokenDelimiter.COLON})
        body = self._get_wrapped_block()
        if not top_level:
            raise ParserError(
                "test declarations are only allowed at module top level",
                token.type,
                token.value,
                token.line,
                token.column,
            )
        function = ASTNode(
            type=ASTType.FUNCTION_DECLARATION,
            value=ASTFunctionDeclaration(
                name=f"test '{name.value}'", params=params, return_type=TokenAnnotationTypes.NONE
            ),
            children=body,
            token=token,
        )
        drawn = [
            generator_function(function.value.name, param, generators[param.name], token)
            for param in params
            if param.name in generators
        ]
        return ASTNode(type=ASTType.TEST_DECLARATION, value=name.value, children=[function, *drawn], token=token)

    def _import_statement(self) -> ASTNode:
        """Parse `import module` and `from module import name as alias`.

        The AST keeps the module in ``value`` and imported names in children;
        aliases are represented as ``(name, alias)`` child values.
        """
        token = self._match({TokenKeyword.IMPORT, TokenKeyword.FROM})
        if token.type == TokenKeyword.IMPORT:
            module = self._match({TokenIdentifier.IDENTIFIER})
            parts = [module.value]
            while self._accept({TokenDelimiter.DOT}):
                parts.append(self._match({TokenIdentifier.IDENTIFIER}).value)
            alias = self._match({TokenIdentifier.IDENTIFIER}).value if self._accept({TokenKeyword.AS}) else None
            return ASTNode(
                type=ASTType.IMPORT_STATEMENT,
                value=".".join(parts),
                token=token,
                metadata={"alias": alias} if alias is not None else {},
            )

        module = self._match({TokenIdentifier.IDENTIFIER})
        module_parts = [module.value]
        while self._accept({TokenDelimiter.DOT}):
            module_parts.append(self._match({TokenIdentifier.IDENTIFIER}).value)
        self._match({TokenKeyword.IMPORT})
        names = []
        while True:
            name = self._match({TokenIdentifier.IDENTIFIER})
            alias = name.value
            if self._accept({TokenKeyword.AS}):
                alias = self._match({TokenIdentifier.IDENTIFIER}).value
            names.append(ASTNode(type=ASTType.IDENTIFIER, value=(name.value, alias), token=name))
            if not self._accept({TokenDelimiter.COMMA}):
                break
        return ASTNode(type=ASTType.IMPORT_STATEMENT, value=".".join(module_parts), children=names, token=token)

    def _module_declaration(self) -> ASTNode:
        token = self._match({TokenKeyword.MODULE})
        module = self._match({TokenIdentifier.IDENTIFIER})
        parts = [module.value]
        while self._accept({TokenDelimiter.DOT}):
            parts.append(self._match({TokenIdentifier.IDENTIFIER}).value)
        return ASTNode(type=ASTType.MODULE_DECLARATION, value=".".join(parts), token=token)

    def _literal_declaration(self) -> ASTNode:
        token = self._match({TokenKeyword.LITERAL})
        suffix = self._match({TokenIdentifier.IDENTIFIER})
        if not is_custom_numeric_suffix(suffix.value):
            raise ParserError(
                "Numeric literal suffix must use identifier characters",
                suffix.type,
                suffix.value,
                suffix.line,
                suffix.column,
            )
        self._match({TokenDelimiter.COLON})
        declared_type = self._parse_type()  # type: ignore[attr-defined]
        self._match({TokenOperator.EQUAL})
        expression = self._expression()  # type: ignore[attr-defined]
        return ASTNode(
            type=ASTType.LITERAL_DECLARATION,
            value=suffix.value,
            children=[declared_type, expression],
            token=token,
            metadata={"suffix_token": suffix},
        )

    def _export_declaration(self) -> ASTNode:
        token = self._match({TokenKeyword.EXPORT})
        if (
            self._current_token()
            and self._current_token().type == TokenIdentifier.IDENTIFIER
            and not self._starts_extern_declaration()
            and not self._starts_pure_function()
        ):
            names = []
            while True:
                name = self._match({TokenIdentifier.IDENTIFIER})
                names.append(ASTNode(type=ASTType.IDENTIFIER, value=name.value, token=name))
                if not self._accept({TokenDelimiter.COMMA}):
                    break
            return ASTNode(type=ASTType.EXPORT_DECLARATION, value="names", children=names, token=token)

        declaration = self._statement()
        exportable = {
            ASTType.FUNCTION_DECLARATION,
            ASTType.EXTERN_DECLARATION,
            ASTType.CLASS_DECLARATION,
            ASTType.RECORD_DECLARATION,
            ASTType.REFINEMENT_DECLARATION,
            ASTType.ENUM_DECLARATION,
            ASTType.PROTOCOL_DECLARATION,
            ASTType.VARIABLE_DECLARATION,
            ASTType.DESTRUCTURING_DECLARATION,
            ASTType.CONSTANT_DECLARATION,
            ASTType.LITERAL_DECLARATION,
        }
        if declaration is None or declaration.type not in exportable:
            raise ParserError(
                "export must wrap a declaration or list of names", token.type, token.value, token.line, token.column
            )
        return ASTNode(type=ASTType.EXPORT_DECLARATION, value="declaration", children=[declaration], token=token)

    def _decorated_statement(self) -> ASTNode:
        token = self._match({TokenOperator.AT})
        decorator = self._expression()
        self._match({TokenIndentation.NEWLINE})
        declaration = self._statement()
        if declaration is None:
            raise ParserError("Decorator must precede a declaration", token.type, token.value, token.line, token.column)
        return ASTNode(
            type=ASTType.DECORATOR,
            value=decorator.value,
            children=[declaration],
            token=token,
        )

    def _statement(self) -> ASTNode | None:
        """General statement parser."""
        token = self._current_token()
        if not token:
            return None

        if token.type in {TokenKeyword.LET, TokenKeyword.CONST}:
            return self._assignment()
        if token.type in {TokenKeyword.LINEAR, TokenKeyword.AFFINE}:
            return self._linear_or_affine()
        if token.type == TokenKeyword.LITERAL:
            return self._literal_declaration()
        if token.type == TokenKeyword.EFFECT:
            return self._effect_declaration()
        if token.type == TokenKeyword.HANDLE:
            return self._handler_expression()
        if (
            token.type == TokenKeyword.TRY
            and self._next_token() is not None
            and self._next_token().type == TokenDelimiter.COLON
        ):
            return self._try_statement()
        if self._starts_pure_function():
            return self._function_statement()
        if token.type in {TokenKeyword.FN, TokenKeyword.FUNCTION} or (
            token.type == TokenKeyword.ASYNC
            and getattr(self._next_token(), "type", None) in {TokenKeyword.FN, TokenKeyword.FUNCTION}
        ):
            return self._function_statement()
        if token.type in {TokenKeyword.IF, TokenKeyword.MATCH, TokenKeyword.LOOP, TokenKeyword.FOR}:
            return self._conditional_statement()
        if token.type == TokenKeyword.RETURN:
            return self._return_statement()
        if token.type == TokenKeyword.YIELD:
            return self._yield_statement()
        if token.type == TokenKeyword.BREAK:
            return self._break_statement()
        if token.type == TokenKeyword.CONTINUE:
            return self._continue_statement()
        if token.type == TokenKeyword.ASSERT:
            return self._assert_statement()
        if self._starts_test_declaration():
            return self._unit_test()
        if self._starts_extern_declaration():
            return self._extern_declaration()
        if self._starts_unsafe_block():
            return self._unsafe_block()
        if token.type == TokenKeyword.MODULE:
            return self._module_declaration()
        if token.type == TokenKeyword.EXPORT:
            return self._export_declaration()
        if token.type in {TokenKeyword.IMPORT, TokenKeyword.FROM}:
            return self._import_statement()
        if token.type == TokenOperator.AT:
            return self._decorated_statement()
        if token.type in {TokenKeyword.CLASS, TokenKeyword.ABSTRACT}:
            return self._class_statement()
        if token.type == TokenKeyword.PROTOCOL:
            return self._protocol_statement()
        if token.type == TokenKeyword.RECORD:
            return self._record_statement()
        if token.type in {TokenKeyword.ENUM, TokenKeyword.TYPE}:
            return self._enum_statement() if token.type == TokenKeyword.ENUM else self._refinement_declaration()

        # Consume layout tokens silently before falling back to expression.
        if token.type in {
            TokenIndentation.NEWLINE,
            TokenIndentation.INDENT,
            TokenIndentation.DEDENT,
            TokenIndentation.EOF,
        }:
            self._advance()
            return None

        return self._try_destructuring_assignment() or self._expression()  # type: ignore[attr-defined]


__all__ = ["StatementParserMixin"]

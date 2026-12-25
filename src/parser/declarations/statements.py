"""Class, protocol, record, and enum declaration parsing."""

from src.lexer import (
    Token,
    TokenAnnotationTypes,
    TokenDelimiter,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenLiteral,
    TokenOperator,
)
from src.parser.base import ParserBase
from src.parser.schema import (
    ASTClassAttribute,
    ASTClassMethod,
    ASTFunctionDeclaration,
    ASTNode,
    ASTProtocolAssociatedType,
    ASTProtocolDeclaration,
    ASTProtocolField,
    ASTProtocolMethod,
    ASTRecordField,
    ASTType,
    ParserError,
)


class DeclarationStatementParserMixin(ParserBase):
    def _class_attribute_definition(self, is_static: bool, is_pub: bool, is_const: bool) -> ASTNode:
        """Parse a class attribute declaration and optional initializer."""
        identifier_token = self._field_name({TokenIdentifier.PLACEHOLDER})

        attr_type = TokenAnnotationTypes.NONE
        type_name = None
        type_token = None
        declared_type = None
        if (token := self._current_token()) and token.type == TokenDelimiter.COLON:
            self._match({TokenDelimiter.COLON})
            if self._looks_like_generic_type():
                declared_type = self._parse_type()
                attr_type = TokenAnnotationTypes.OBJECT
                type_name = str(declared_type.value)
            elif (token := self._current_token()) and token.type == TokenLiteral.NONE:
                # Keep a written `None` apart from a missing type, which has no node.
                declared_type = self._parse_type()  # type: ignore[attr-defined]
            else:
                attr_type, type_name, type_token = self._define_attribute_type()

        value = ASTNode(type=ASTType.NONE_LITERAL, value=None, token=None)
        if (token := self._current_token()) and token.type == TokenOperator.EQUAL:
            self._advance()
            value = self._expression()

        return ASTNode(
            ASTType.CLASS_ATTRIBUTE,
            value=ASTClassAttribute(
                name=identifier_token.value,
                attr_type=attr_type,
                is_static=is_static,
                is_pub=is_pub,
                is_const=is_const,
                type_name=type_name,
                declared_type=declared_type,
                type_token=type_token,
            ),
            children=[value],
            token=identifier_token,
        )

    def _class_statement(self) -> ASTNode:
        """Parse class declarations with inheritance and members."""
        is_abstract = bool(self._accept({TokenKeyword.ABSTRACT}))
        token_c = self._match({TokenKeyword.CLASS})
        class_name = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})

        type_parameters = ()
        type_parameter_bounds = ()
        if self._current_token() and self._current_token().type == TokenDelimiter.LBRACKET:
            type_parameters, type_parameter_bounds = self._parse_type_parameters()

        inheritance = self._parent_list()
        self._match({TokenDelimiter.COLON})
        self._own_class = (str(class_name.value), type_parameters)
        try:
            members = self._class_members(is_abstract)
        finally:
            self._own_class = None

        return ASTNode(
            type=ASTType.CLASS_DECLARATION,
            value=class_name.value,
            children=members,
            token=token_c,
            metadata={
                "bases": tuple(type_node.value for type_node in inheritance),
                "base_type_arguments": inheritance,
                "is_abstract": is_abstract,
                "type_parameters": type_parameters,
                "type_parameter_bounds": type_parameter_bounds,
            },
        )

    def _class_members(self, is_abstract: bool) -> list[ASTNode]:
        depth = self._open_block()
        members: list[ASTNode] = []
        while self._next_block_line(depth):
            if self._skip_empty_member():
                continue
            finishes = self._finishes_method()  # type: ignore[attr-defined]
            modifiers = self._member_modifiers()
            is_override = TokenKeyword.OVERRIDE in modifiers
            is_static = TokenKeyword.STATIC in modifiers
            is_pub = TokenKeyword.PUB in modifiers
            is_const = TokenKeyword.CONST in modifiers

            token_n = self._current_token()
            if token_n and token_n.type == TokenKeyword.ASYNC:
                token_n = self._next_token()
            is_method = not self._starts_named_field() and (
                self._starts_pure_function()
                or bool(token_n and token_n.type in {TokenKeyword.FN, TokenKeyword.FUNCTION})
            )
            misplaced = TokenKeyword.CONST if is_method else TokenKeyword.OVERRIDE
            if misplaced in modifiers:
                place = modifiers[misplaced]
                target = "a method" if is_method else "an attribute"
                raise ParserError(
                    f"'{place.value}' cannot modify {target}", place.type, place.value, place.line, place.column
                )
            if is_method:
                func = self._function_statement(allow_self=not is_static, method=True)
                members.append(
                    ASTNode(
                        type=ASTType.CLASS_METHOD,
                        value=ASTClassMethod(
                            fn=func.value,
                            is_static=is_static,
                            is_pub=is_pub,
                            is_override=is_override,
                            is_abstract=is_abstract and self._is_abstract_stub(func.children),
                            is_abstract_stub=self._is_abstract_stub(func.children),
                        ),
                        children=func.children,
                        token=func.token,
                        metadata=func.metadata,
                    )
                )
            else:
                members.append(self._class_attribute_definition(is_static, is_pub, is_const))
                self._expect_line_end(members[-1])
            self._mark_finishing(members[-1], finishes)  # type: ignore[attr-defined]
        return members

    def _skip_empty_member(self) -> bool:
        """Consume `pass` or `...` alone on its line, which declares no member."""
        token, following = self._current_token(), self._next_token()
        if token is None or token.value != "pass" and token.type != TokenLiteral.ELLIPSIS:
            return False
        if following is not None and following.type not in {TokenIndentation.NEWLINE, TokenIndentation.DEDENT}:
            return False
        self._advance()
        return True

    def _parent_list(self) -> tuple[ASTNode, ...]:
        """Parse the optional ``(A, B[int32])`` of a class or a protocol."""
        parents: list[ASTNode] = []
        if self._accept({TokenDelimiter.LPAREN}):
            parents.append(self._parse_type())
            while self._accept({TokenDelimiter.COMMA}):
                parents.append(self._parse_type())
            self._match({TokenDelimiter.RPAREN})
        return tuple(parents)

    def _member_modifiers(self) -> dict[str, Token]:
        """Read class member modifiers, in any order and each at most once."""
        kinds = {TokenKeyword.OVERRIDE, TokenKeyword.STATIC, TokenKeyword.PUB, TokenKeyword.CONST}
        modifiers: dict[str, Token] = {}
        while not self._starts_named_field() and (token := self._accept(kinds)):
            if token.type in modifiers:
                raise ParserError(
                    f"Duplicate modifier '{token.value}'", token.type, token.value, token.line, token.column
                )
            modifiers[token.type] = token
        return modifiers

    @staticmethod
    def _is_abstract_stub(body: list[ASTNode]) -> bool:
        """Recognize explicit no-body markers allowed in abstract methods."""
        if len(body) != 1:
            return False
        statement = body[0]
        return (
            (statement.type == ASTType.IDENTIFIER and statement.value == "pass")
            or statement.type == ASTType.ELLIPSIS_LITERAL
            or (statement.type == ASTType.RETURN_STATEMENT and not statement.children)
        )

    def _protocol_method_signature(self) -> ASTNode:
        """Parse a bodyless protocol method signature."""
        is_static = bool(self._accept({TokenKeyword.STATIC}))
        is_pure = self._accept_pure()
        is_async = bool(self._accept({TokenKeyword.ASYNC}))
        token_f = self._match({TokenKeyword.FN, TokenKeyword.FUNCTION})
        name = self._method_name()  # type: ignore[attr-defined]
        self._match({TokenDelimiter.LPAREN})
        params = []
        if (token := self._current_token()) and token.type != TokenDelimiter.RPAREN:
            params = self._get_wrapped_params(allow_self=not is_static)
        self._match({TokenDelimiter.RPAREN})

        return_type = TokenAnnotationTypes.NONE
        return_type_name = None
        return_type_token = None
        return_type_node = None
        if self._accept({TokenOperator.ARROW}):
            if self._accept({TokenDelimiter.LPAREN}):
                return_type_node = self._parse_type()
                self._match({TokenDelimiter.RPAREN})
                return_type = TokenAnnotationTypes.OBJECT
                return_type_name = str(return_type_node.value)
            elif self._looks_like_generic_type():
                return_type_node = self._parse_type(allow_effects=False)
                return_type = TokenAnnotationTypes.OBJECT
                return_type_name = str(return_type_node.value)
            else:
                return_type, return_type_name, return_type_token = self._define_attribute_type()
        effects = self._effect_clause()
        if not self._accept({TokenIndentation.NEWLINE}):
            self._match_signature_stub()
        return ASTNode(
            type=ASTType.PROTOCOL_METHOD,
            value=ASTProtocolMethod(
                fn=ASTFunctionDeclaration(
                    name=name.value,
                    params=params,
                    return_type=return_type,
                    return_type_name=return_type_name,
                    return_type_node=return_type_node,
                    return_type_token=return_type_token,
                    effects=effects or (),
                    is_async=is_async,
                    is_pure=is_pure or effects == (),
                ),
                is_static=is_static,
            ),
            token=token_f,
        )

    def _protocol_field(self) -> ASTNode:
        """Parse a typed protocol field requirement."""
        name = self._field_name({TokenIdentifier.PLACEHOLDER})
        self._match({TokenDelimiter.COLON})
        if self._looks_like_generic_type():
            declared_type = self._parse_type()
            attr_type = TokenAnnotationTypes.OBJECT
            type_name = str(declared_type.value)
            type_token = None
        else:
            declared_type = None
            attr_type, type_name, type_token = self._define_attribute_type()
        self._match({TokenIndentation.NEWLINE})
        return ASTNode(
            type=ASTType.PROTOCOL_FIELD,
            value=ASTProtocolField(name.value, attr_type, type_name, declared_type, type_token),
            token=name,
        )

    def _protocol_statement(self) -> ASTNode:
        """Parse a protocol declaration and its indented requirements."""
        token_p = self._match({TokenKeyword.PROTOCOL})
        name = self._match({TokenIdentifier.IDENTIFIER, TokenIdentifier.PLACEHOLDER})
        type_parameters = ()
        type_parameter_bounds = ()
        if self._current_token() and self._current_token().type == TokenDelimiter.LBRACKET:
            type_parameters, type_parameter_bounds = self._parse_type_parameters()
        parents = self._parent_list()
        self._match({TokenDelimiter.COLON})
        depth = self._open_block()

        members: list[ASTNode] = []
        while token := self._next_block_line(depth):
            finishes = self._finishes_method()  # type: ignore[attr-defined]
            token = self._current_token() or token
            if self._starts_named_field():
                members.append(self._protocol_field())
            elif self._starts_pure_function() or token.type in {
                TokenKeyword.FN,
                TokenKeyword.FUNCTION,
                TokenKeyword.ASYNC,
                TokenKeyword.STATIC,
            }:
                members.append(self._protocol_method_signature())
            elif token.type == TokenLiteral.ELLIPSIS or (
                token.type == TokenIdentifier.IDENTIFIER
                and token.value == "pass"
                and getattr(self._next_token(), "type", None) == TokenIndentation.NEWLINE
            ):
                # A protocol that only joins its parents.
                if finishes is not None:
                    raise self._attribute_error("@finishes goes only before a function or a method", finishes)  # type: ignore[attr-defined]
                self._advance()
                self._match({TokenIndentation.NEWLINE})
                continue
            elif token.type == TokenKeyword.TYPE:
                self._advance()
                associated_name = self._match({TokenIdentifier.IDENTIFIER})
                self._match({TokenIndentation.NEWLINE})
                members.append(
                    ASTNode(
                        type=ASTType.PROTOCOL_ASSOCIATED_TYPE,
                        value=ASTProtocolAssociatedType(associated_name.value),
                        token=associated_name,
                    )
                )
            else:
                members.append(self._protocol_field())
            self._mark_finishing(members[-1], finishes)  # type: ignore[attr-defined]
        return ASTNode(
            type=ASTType.PROTOCOL_DECLARATION,
            value=ASTProtocolDeclaration(name.value, type_parameters, type_parameter_bounds, parents),
            children=members,
            token=token_p,
            metadata={"type_parameter_bounds": type_parameter_bounds},
        )

    def _record_statement(self) -> ASTNode:
        """Parse an immutable record declaration and its fields."""
        token_r = self._match({TokenKeyword.RECORD})
        name = self._match({TokenIdentifier.IDENTIFIER})
        type_parameters = ()
        type_parameter_bounds = ()
        if self._current_token() and self._current_token().type == TokenDelimiter.LBRACKET:
            type_parameters, type_parameter_bounds = self._parse_type_parameters()
        self._match({TokenDelimiter.COLON})
        depth = self._open_block()

        fields: list[ASTNode] = []
        invariants: list[ASTNode] = []
        while self._next_block_line(depth):
            if self._starts_contract_clause({"invariant"}):  # type: ignore[attr-defined]
                invariants.append(self._contract_clause())  # type: ignore[attr-defined]
                self._expect_line_end(invariants[-1])
                continue
            if invariants:
                self._reject_field_after_invariant()  # type: ignore[attr-defined]
            fields.append(self._record_field())
            self._match({TokenIndentation.NEWLINE})
        record = ASTNode(
            type=ASTType.RECORD_DECLARATION,
            value=name.value,
            children=fields,
            token=token_r,
            metadata={
                "type_parameters": type_parameters,
                "type_parameter_bounds": type_parameter_bounds,
            },
        )
        if invariants:
            record.metadata["contract"] = tuple(invariants)
            self._ast.setdefault("contracts", []).append(record)
        return record

    def _record_field(self) -> ASTNode:
        """Parse one field of a record or of an enum variant."""
        field_token = self._field_name()
        attr_type = TokenAnnotationTypes.NONE
        type_name = None
        type_token = None
        declared_type = None
        if self._accept({TokenDelimiter.COLON}):
            if self._looks_like_generic_type():
                declared_type = self._parse_type()
                attr_type = TokenAnnotationTypes.OBJECT
                type_name = str(declared_type.value)
            elif (token := self._current_token()) and token.type == TokenLiteral.NONE:
                # Keep a written `None` apart from a missing type, which has no node.
                declared_type = self._parse_type()  # type: ignore[attr-defined]
            else:
                attr_type, type_name, type_token = self._define_attribute_type()
        default = None
        if self._accept({TokenOperator.EQUAL}):
            default = self._expression()
        return ASTNode(
            type=ASTType.RECORD_FIELD,
            value=ASTRecordField(field_token.value, attr_type, type_name, declared_type, default, type_token),
            children=[default] if default is not None else [],
            token=field_token,
        )

    def _enum_statement(self) -> ASTNode:
        """Parse an enum. Each variant is a record declaration named ``Enum.Variant``."""
        token = self._match({TokenKeyword.ENUM})
        name = self._match({TokenIdentifier.IDENTIFIER})
        type_parameters = ()
        type_parameter_bounds = ()
        if (current := self._current_token()) and current.type == TokenDelimiter.LBRACKET:
            type_parameters, type_parameter_bounds = self._parse_type_parameters()  # type: ignore[attr-defined]
        self._match({TokenDelimiter.COLON})
        depth = self._open_block()
        metadata = {"type_parameters": type_parameters, "type_parameter_bounds": type_parameter_bounds}

        variants: list[ASTNode] = []
        while self._next_block_line(depth):
            variant = self._match({TokenIdentifier.IDENTIFIER})
            if variant.value == "pass":
                raise ParserError(
                    f"'pass' cannot name a variant: enum '{name.value}' needs at least one",
                    variant.type,
                    variant.value,
                    variant.line,
                    variant.column,
                    help="Write each variant by its name: an enum without variants has no values",
                )
            fields: list[ASTNode] = []
            if brace := self._accept({TokenDelimiter.LBRACE}):
                while (current := self._current_token()) and current.type != TokenDelimiter.RBRACE:
                    fields.append(self._record_field())
                    if not self._accept({TokenDelimiter.COMMA}):
                        break
                self._match({TokenDelimiter.RBRACE})
                if not fields:
                    raise ParserError(
                        f"Variant '{variant.value}' has no fields",
                        brace.type,
                        brace.value,
                        brace.line,
                        brace.column,
                        help=f"Write a variant without fields as a plain name: `{variant.value}`",
                    )
            result_type = self._parse_type() if self._accept({TokenOperator.ARROW}) else None  # type: ignore[attr-defined]
            self._match({TokenIndentation.NEWLINE})
            variants.append(
                ASTNode(
                    type=ASTType.RECORD_DECLARATION,
                    value=f"{name.value}.{variant.value}",
                    children=fields,
                    token=variant,
                    metadata={**metadata, "enum": name.value, "result_type": result_type},
                )
            )
        return ASTNode(
            type=ASTType.ENUM_DECLARATION, value=name.value, children=variants, token=token, metadata=dict(metadata)
        )

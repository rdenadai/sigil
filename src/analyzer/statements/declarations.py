"""Declarations of variables and constants, and the integers that the compiler knows."""

from __future__ import annotations

from src.analyzer.base import ANNOTATION_TYPES, JOINED_VALUES, AnalyzerBase
from src.analyzer.comptime import UNKNOWN_INTEGER
from src.analyzer.contracts.folding import constant
from src.analyzer.expressions.comparisons import is_protocol_value
from src.analyzer.matrix.elements import matrix_element_context
from src.analyzer.place_help import place_help
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.symbols import FunctionSymbol, VariableSymbol, discard_name, linkable_codegen_name
from src.analyzer.types import (
    INT8,
    INT32,
    INT64,
    UNKNOWN,
    ArrayType,
    ClassType,
    CollectionType,
    EnumType,
    FunctionType,
    GenericType,
    MapType,
    OptionType,
    RecordType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
    UnknownType,
)
from src.lexer.scanners import decode_integer_literal
from src.lexer.token import TokenAnnotationTypes, TokenOperator
from src.parser.constants import TYPE_DEFAULT_FACTORIES
from src.parser.generics import type_place
from src.parser.schema import ASTNode, ASTType

INTEGER_LIMITS: dict[SemanticType, tuple[int, int]] = {
    INT8: (-128, 127),
    INT32: (-2147483648, 2147483647),
    INT64: (-9223372036854775808, 9223372036854775807),
}

# What the parser writes for a declaration without a value, when its type is not a basic one.
NO_DEFAULTS = {ASTType.OBJECT_LITERAL, ASTType.NONE_LITERAL, ASTType.CALLABLE_LITERAL}


class DeclarationAnalyzerMixin(AnalyzerBase):
    """Checks what a name is declared with."""

    def _visit_VariableDeclaration(self, node: ASTNode) -> None:
        self._visit_binding(node, is_mutable=True)

    def _visit_ConstantDeclaration(self, node: ASTNode) -> None:
        self._visit_binding(node, is_mutable=False)

    def _visit_LiteralDeclaration(self, node: ASTNode) -> None:
        if id(node) not in getattr(self, "_predeclared_numeric_literal_nodes", set()):
            self._raise_error("Numeric literal declarations must be at module scope", node, code="E0371")

    def _visit_binding(self, node: ASTNode, *, is_mutable: bool) -> None:
        """Analyze a variable or constant declaration, which declares its name even when it fails."""
        try:
            self._visit_declaration(node, is_mutable=is_mutable)
        except SemanticError:
            self._declare_failed(node.value.name, self._failed_declaration_type(node), is_mutable=is_mutable)
            raise

    def _failed_declaration_type(self, node: ASTNode) -> SemanticType:
        """Return the type a declaration names, or an unknown type when it names none that can be used."""
        declaration = node.value
        if (declaration.declared_type, declaration.type_name, declaration.var_type) == (
            None,
            None,
            TokenAnnotationTypes.NONE,
        ):
            return UNKNOWN
        try:
            if declaration.type_name and declaration.declared_type is None:
                declared = self._validate_named_type(declaration.type_name, type_place(declaration, node))
            else:
                declared = self._declared_type(declaration, node)
        except SemanticError:
            return UNKNOWN
        return UNKNOWN if self._contains_unknown(declared) else declared

    def _default_value(self, node: ASTNode, declared: SemanticType) -> ASTNode:
        """Return the value of a declaration without one: only an alias of a basic type has it."""
        for annotation, factory in TYPE_DEFAULT_FACTORIES.items():
            if annotation != TokenAnnotationTypes.OBJECT and declared == ANNOTATION_TYPES.get(annotation):
                return factory()
        if self._contains_unknown(declared):
            return node.children[0]
        self._raise_error(
            f"'{node.value.name}' needs a value: a name of type {declared} cannot start without one",
            node,
            TypeMismatchError,
            code="E0300",
            help="Write a value that satisfies its condition"
            if declared.wide is not None
            else "Write `= None` to start without one"
            if isinstance(declared, OptionType)
            else None,
        )

    def _visit_declaration(self, node: ASTNode, *, is_mutable: bool) -> None:
        """Analyze and register a variable or constant declaration."""
        if "ownership" in node.metadata:
            self._follow_ownership(node)  # type: ignore[attr-defined]
        name = node.value.name
        if self.current_scope.contains_local(name):
            existing = self.current_scope.lookup(name)
            if not (isinstance(existing, FunctionSymbol) and existing.is_builtin):
                self._raise_error(f"Variable '{name}' already declared in this scope", node, code="E0360")

        value_node = node.children[0] if node.children else ASTNode(type=ASTType.NONE_LITERAL, token=node.token)
        previous_expected = self._expected_expression_type
        annotated = node.value.declared_type is not None or node.value.type_name is not None
        # Without a type, a declaration reads as one of type None.
        declared_hint = (
            self._declared_type(node.value, node)
            if annotated or node.value.var_type != TokenAnnotationTypes.NONE
            else None
        )
        self._expected_expression_type = (
            declared_hint
            if isinstance(declared_hint, FunctionType)
            or declared_hint is not None
            and declared_hint.wide is not None
            or isinstance(declared_hint, ResultType)
            or isinstance(declared_hint, OptionType)
            or isinstance(declared_hint, (ArrayType, CollectionType, MapType, TupleType, TypeParameterType))
            or self._nested_result_context(declared_hint) is not None
            or matrix_element_context(declared_hint) is not None
            or value_node.type in {ASTType.TRY_EXPRESSION, ASTType.HANDLE_EXPRESSION}
            or declared_hint is not None
            and value_node.type in JOINED_VALUES
            and is_protocol_value(declared_hint)
            or isinstance(declared_hint, EnumType)
            or isinstance(declared_hint, UnionType)
            or (isinstance(declared_hint, GenericType) and isinstance(declared_hint.base, (RecordType, ClassType)))
            else None
        )
        self._declare_wide_literal(value_node, declared_hint)
        # A static field starts without a value as any field does.
        if (
            declared_hint is not None
            and value_node.token is None
            and value_node.type in NO_DEFAULTS
            and not node.metadata.get("static_field")
        ):
            value_node = self._default_value(node, declared_hint)
        try:
            value = self._safe_visit(value_node)
        finally:
            self._expected_expression_type = previous_expected
        node.children[0] = value
        value_type = self._value_type(value)
        declared = self._declared_type(node.value, node)
        if node.value.type_name and node.value.declared_type is None:
            declared = self._validate_named_type(node.value.type_name, type_place(node.value, node))
        if (
            node.value.declared_type is None
            and node.value.var_type == TokenAnnotationTypes.NONE
            and node.value.type_name is None
        ):
            # Only a None literal starts an Option whose payload a later assignment infers.
            declared = (
                OptionType(UnknownType("none initializer"))
                if value_type == self._annotation_type(TokenAnnotationTypes.NONE)
                and value.type == ASTType.NONE_LITERAL
                and name != "_"
                else value_type
            )
        if node.value.declared_type is not None and self._contains_unknown(declared):
            self._raise_error(f"Unknown type in declaration '{name}'", node, code="E0361")
        if isinstance(declared, OptionType) or value.type in {
            ASTType.TUPLE_LITERAL,
            ASTType.SET_LITERAL,
            ASTType.LIST_LITERAL,
            ASTType.MAP_LITERAL,
            ASTType.MATRIX_LITERAL,
            ASTType.TERNARY_EXPRESSION,
            ASTType.MATCH_EXPRESSION,
        }:
            self._contextualize_literal(value, declared)  # type: ignore[attr-defined]
        value_type = self._placed_type(value, declared)  # type: ignore[attr-defined]
        if isinstance(declared, OptionType) and value.type == ASTType.NONE_LITERAL:
            self._record_type(value, declared)
        if (
            isinstance(declared, ResultType)
            and value.type == ASTType.CALL_EXPRESSION
            and value.value == "Ok"
            or (isinstance(declared, ResultType) and value.type == ASTType.CALL_EXPRESSION and value.value == "Err")
        ):
            self._record_type(value, declared)
        if (
            node.value.declared_type is None
            and self._contains_unknown(value_type)
            and value.type != ASTType.NONE_LITERAL
            and id(value) not in self._error_nodes
        ):
            self._require_known_parts(value, node.value.name)
            self._raise_error("Inferred value has no concrete type (Unknown)", node, code="E0373")
        if isinstance(declared, ArrayType) and value.type == ASTType.ARRAY_LITERAL:
            if len(value.children) != declared.length:
                self._raise_error(
                    f"Array literal has length {len(value.children)}, expected {declared.length}", node, code="E0380"
                )
            for element in value.children:
                element_type = self._placed_type(element, declared.element)  # type: ignore[attr-defined]
                constant_narrowing = False
                if declared.element in INTEGER_LIMITS and element_type in {INT8, INT32, INT64}:
                    number = self._constant_integer(element)
                    lower, upper = INTEGER_LIMITS[declared.element]
                    constant_narrowing = number is not None and lower <= number <= upper
                if not self._is_assignable(declared.element, element_type, element) and not constant_narrowing:
                    self._raise_error(
                        f"Cannot assign {element_type} to {declared.element}",
                        element,
                        TypeMismatchError,
                        code="E0300",
                        help=place_help(element, element_type, declared.element, None),
                    )
            self._record_type(value, declared)
            value_type = declared

        constant_narrowing = False
        if declared in INTEGER_LIMITS and value_type in {INT8, INT32, INT64}:
            number = self._constant_integer(value)
            if number is not None:
                self._validate_literal_range(declared, value, node)
                constant_narrowing = self._fold_integer(value, declared)
        if not self._is_assignable(declared, value_type, node) and not constant_narrowing:
            self._raise_error(
                f"Cannot assign {value_type} to {declared}",
                node,
                TypeMismatchError,
                code="E0300",
                note=f"The declaration requires {declared}",
                help=place_help(value, value_type, declared, f"Provide a value of type {declared}"),
            )
        source_binding = value.metadata.get("resolved_symbol")
        if (
            isinstance(declared, FunctionType)
            and isinstance(source_binding, VariableSymbol)
            and source_binding.is_mutable
        ):
            declared = FunctionType(
                declared.name,
                declared.parameters,
                declared.returns,
                declared.parameter_names,
                effects=declared.effects,
                pure=declared.pure,
            )
        elif isinstance(declared, FunctionType) and isinstance(value_type, FunctionType) and value_type.defaults:
            declared = FunctionType(
                declared.name,
                declared.parameters,
                declared.returns,
                value_type.parameter_names,
                value_type.defaults,
                declared.effects,
                value_type.default_effects,
                declared.pure,
            )
        self._validate_literal_range(declared, value, node)
        compile_time_integer = self._constant_integer(value)
        callable_target = value.metadata.get("resolved_symbol") if value.type == ASTType.IDENTIFIER else None
        if isinstance(callable_target, VariableSymbol) and not callable_target.is_mutable:
            callable_target = callable_target.callable_target
        if name == "_":
            # A discard binds no name, so it can repeat.
            name = node.value.name = discard_name(node.token.line, node.token.column)
        symbol = VariableSymbol(
            name=name,
            type=declared,
            value=value.value,
            compile_time_integer=compile_time_integer,
            compile_time_value=None if is_mutable else constant(value, {}),
            is_mutable=is_mutable,
            is_const=not is_mutable,
            is_initialized=True,
            callable_target=callable_target if not is_mutable and isinstance(callable_target, FunctionSymbol) else None,
        )
        if isinstance(declared, FunctionType) and self._function_body_stack:
            self._callable_binding_bodies[id(symbol)] = self._function_body_stack[-1]
        if not self._function_return_types:
            symbol.codegen_name = linkable_codegen_name(getattr(self, "_module_namespace", None), name)
        self._track_receiver_aliases([(symbol, value)])
        self.current_scope.define(name, symbol)
        node.metadata["declared_symbol"] = symbol
        self._record_type(node, declared)
        if isinstance(declared, OptionType) and isinstance(declared.inner, UnknownType):
            owned_nodes = {id(node)}
            if value.type == ASTType.NONE_LITERAL:
                owned_nodes.add(id(value))
            self._option_inference_nodes[id(symbol)] = owned_nodes
            self.open_option_declarations[id(symbol)] = node
        self._convert_storage(value, declared)

    def _validate_literal_range(
        self,
        declared: SemanticType,
        value: ASTNode,
        node: ASTNode,
        *,
        integer_snapshot: tuple[int | None] | None = None,
    ) -> None:
        value_type = self._node_type(value)
        if declared in INTEGER_LIMITS and value_type in {INT8, INT32, INT64}:
            number = integer_snapshot[0] if integer_snapshot is not None else self._constant_integer(value)
            if number is None:
                return
            lower, upper = INTEGER_LIMITS[declared]
            if not lower <= number <= upper:
                self._raise_error(
                    f"Value {self._display_value(value, number)} out of range for {declared}", node, code="E0380"
                )

    def _display_value(self, node: ASTNode, value: int) -> str:
        """Format a constant value for diagnostic output."""
        if node.type == ASTType.INTEGER_LITERAL:
            return str(node.value)
        return str(value)

    def _fold_integer(self, value: ASTNode, declared: SemanticType) -> bool:
        """Give a constant expression its value in another declared type, unless a variable could change it."""
        if self._node_type(value) == declared:
            return True
        number = self._constant_integer(value)
        if number is None or not self._is_fixed_integer(value):
            return False
        value.metadata["folded_integer"] = number
        self._record_type(value, declared)
        return True

    def _is_fixed_integer(self, node: ASTNode) -> bool:
        if node.type == ASTType.IDENTIFIER:
            symbol = self.current_scope.lookup(str(node.value))
            return not (isinstance(symbol, VariableSymbol) and symbol.is_mutable)
        return all(self._is_fixed_integer(child) for child in node.children)

    def _constant_integer(self, node: ASTNode) -> int | None:
        if node.type == ASTType.UNARY_EXPRESSION and "postfix_integer" in node.metadata:
            return node.metadata["postfix_integer"]
        if node.type == ASTType.COMPTIME_EXPRESSION:
            return self._comptime_integer(node)  # type: ignore[attr-defined]
        if node.type == ASTType.SPREAD_EXPRESSION and "destructuring_integer" in node.metadata:
            return node.metadata["destructuring_integer"]
        if node.type == ASTType.INTEGER_LITERAL:
            try:
                return decode_integer_literal(str(node.value))
            except ValueError:
                self._raise_error("Integer literal is out of range", node, code="E0380")
                return None
        if node.type == ASTType.IDENTIFIER:
            if self._signature_constants is not None:
                return self._signature_constants.get(str(node.value))
            symbol = self.current_scope.lookup(str(node.value))
            if isinstance(symbol, VariableSymbol):
                return symbol.compile_time_integer
            return self._top_level_compile_time_values.get(str(node.value))
        if node.type == ASTType.UNARY_EXPRESSION and len(node.children) == 1:
            value = self._constant_integer(node.children[0])
            if value is None:
                return None
            if node.value == TokenOperator.MINUS:
                return -value
            if node.value == TokenOperator.PLUS:
                return value
            return None
        if node.type != ASTType.BINARY_EXPRESSION or len(node.children) != 2:
            return None
        operands = node.metadata.get("operand_integers")
        if operands is None:
            left = self._constant_integer(node.children[0])
            right = self._constant_integer(node.children[1])
        else:
            left, right = operands
        if left is None or right is None:
            return None
        if UNKNOWN_INTEGER in (left, right):
            return UNKNOWN_INTEGER
        if isinstance(node.value, list) and len(node.value) == 3:
            operator = str(node.value[1])
        else:
            operator = node.value.value if hasattr(node.value, "value") else str(node.value)
        if operator == "+":
            return left + right
        if operator == "-":
            return left - right
        if operator == "*":
            result = left * right
        elif operator in {"//", "%"}:
            # A fold must not remove a trap at the expression's own width
            # even when its result will be stored in a wider type.
            limits = INTEGER_LIMITS.get(self.node_types.get(id(node), INT64))
            if right == 0 or limits is None:
                return None
            quotient, remainder = divmod(left, right)
            result = quotient if operator == "//" else remainder
            lower, upper = limits
            return result if lower <= result <= upper else None
        else:
            return None
        if not INTEGER_LIMITS[INT64][0] <= result <= INTEGER_LIMITS[INT64][1]:
            return None
        return result


__all__ = ["INTEGER_LIMITS", "DeclarationAnalyzerMixin"]

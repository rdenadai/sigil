"""Semantic visitors for declarations, functions, and control flow."""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import replace

from src.analyzer.base import BEFORE_OBJECT_HELP, JOINED_VALUES
from src.analyzer.classes import ClassStatementAnalyzerMixin
from src.analyzer.comptime import UNKNOWN_INTEGER, merged_integer
from src.analyzer.contracts.folding import constant
from src.analyzer.contracts.loops import EARLY_CHECKS
from src.analyzer.expressions.comparisons import is_protocol_value
from src.analyzer.matrix.elements import matrix_element_context
from src.analyzer.place_help import place_help
from src.analyzer.renamed_names import renamed_member_help
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.shadowing import rename_hidden_names
from src.analyzer.symbols import (
    ClassSymbol,
    FunctionSymbol,
    ModuleSymbol,
    NumericLiteralSymbol,
    Symbol,
    VariableSymbol,
    linkable_codegen_name,
)
from src.analyzer.type_system.resolution import spelled
from src.analyzer.types import (
    BOOL,
    CALLABLE,
    CHAR,
    INT8,
    INT32,
    INT64,
    NONE,
    STRING,
    UNKNOWN,
    ArrayType,
    ClassType,
    CollectionType,
    EnumType,
    FunctionType,
    GenericType,
    IteratorType,
    JunctionType,
    MapType,
    OptionType,
    PrimitiveType,
    RangeType,
    RecordType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
    UnknownType,
)
from src.lexer.scanners import decode_integer_literal, is_custom_numeric_suffix
from src.lexer.token import TokenAnnotationTypes, TokenOperator
from src.parser.schema import ASTNode, ASTType

INTEGER_LIMITS: dict[SemanticType, tuple[int, int]] = {
    INT8: (-128, 127),
    INT32: (-2147483648, 2147483647),
    INT64: (-9223372036854775808, 9223372036854775807),
}


class StatementAnalyzerMixin(ClassStatementAnalyzerMixin):
    """Statement visitors mixed into ``SemanticAnalyzer``."""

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
                declared = self._validate_named_type(declaration.type_name, node)
            else:
                declared = self._declared_type(declaration)
        except SemanticError:
            return UNKNOWN
        return UNKNOWN if declared == CALLABLE or self._contains_unknown(declared) else declared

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
            self._declared_type(node.value) if annotated or node.value.var_type != TokenAnnotationTypes.NONE else None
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
            and self._selects_generic_class(declared_hint)
            or (isinstance(declared_hint, GenericType) and isinstance(declared_hint.base, (RecordType, ClassType)))
            else None
        )
        self._declare_wide_literal(value_node, declared_hint)
        try:
            value = self._safe_visit(value_node)
        finally:
            self._expected_expression_type = previous_expected
        node.children[0] = value
        value_type = self._value_type(value)
        declared = self._declared_type(node.value)
        if node.value.type_name and node.value.declared_type is None:
            declared = self._validate_named_type(node.value.type_name, node)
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
        if isinstance(declared, PrimitiveType) and declared == "Callable":
            self._raise_error(
                "Bare Callable is not supported for variable declarations; use Callable[...]",
                node,
                code="E0381",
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
        if declared.wide is not None and value.type == ASTType.OBJECT_LITERAL and value.token is None:
            self._raise_error(
                f"'{node.value.name}' needs a value: {declared} has no default",
                node,
                code="E0300",
                help="Write a value that satisfies its condition",
            )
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
            # A discard binds no name, so it can repeat; it keeps its value under a name that no source can write.
            name = node.value.name = f"_.{node.token.line}.{node.token.column}"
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

    def _visit_FunctionDeclaration(self, node: ASTNode) -> None:
        self._validate_async_declaration(node.value, node)  # type: ignore[attr-defined]
        if self._function_return_types:
            self._register_local_function(node)
        previous_finally = self._in_finally
        previous_handlers = self._effect_handlers
        self._effect_handlers = []
        self._in_finally = False
        try:
            self._visit_function_body(node)
        finally:
            self._effect_handlers = previous_handlers
            self._in_finally = previous_finally

    def _visit_MainDeclaration(self, node: ASTNode) -> None:
        if self._function_return_types:
            self._raise_error("Nested main declarations are not allowed", node, code="E0371")
        self._validate_async_declaration(node.value, node)  # type: ignore[attr-defined]
        if self._canonical_effects(node.value.effects) - {"Blocking"}:
            self._raise_error("User effects cannot escape the program entry point", node, code="E0375")
        self._visit_function_body(node)

    def _register_local_function(self, node: ASTNode) -> None:
        """Register a local function before analyzing its body for recursion."""
        name = node.value.name
        if self.current_scope.contains_local(name):
            self._raise_error(f"Function '{name}' already declared", node, code="E0360")
        type_parameters = self._type_parameter_names(node.value.type_parameters, node)
        if type_parameters:
            enclosing = tuple(dict.fromkeys(kind.name for scope in self._type_parameters for kind in scope.values()))
            type_parameters = self._distinct_type_parameters(type_parameters, enclosing)
            node.value.type_parameters = type_parameters
            node.metadata["enclosing_type_parameters"] = enclosing
            self._local_generic_functions[id(node)] = node
        self._push_type_parameters(type_parameters, node.value.type_parameter_bounds)
        try:
            parameters = tuple(
                self._type_from_ast(param.declared_type)
                if param.declared_type is not None
                else self._annotation_type(param.value, param.type_name)
                for param in node.value.params
            )
            returns = (
                self._type_from_ast(node.value.return_type_node)
                if node.value.return_type_node is not None
                else self._annotation_type(node.value.return_type, node.value.return_type_name)
            )
        finally:
            self._pop_type_parameters()
        returns = self._task_returns(node.value, returns)  # type: ignore[attr-defined]
        symbol = FunctionSymbol(
            name,
            FunctionType(
                name,
                parameters,
                returns,
                tuple(param.name for param in node.value.params),
                tuple(param.default for param in node.value.params),
                self._canonical_effects(node.value.effects),
                pure=node.value.is_pure,
            ),
            declaration=node,
            type_parameters=type_parameters,
            type_parameter_bounds=node.value.type_parameter_bounds,
        )
        node.metadata["local_function"] = True
        self._has_local_defaults |= any(param.default is not None for param in node.value.params)
        self.current_scope.define(name, symbol)
        self._record_type(node, symbol.type)
        try:
            self._validate_type_parameter_bound_names(symbol, node)  # type: ignore[attr-defined]
        except SemanticError:
            # The declaration has the error; its calls do not repeat it.
            symbol.type_parameter_bounds = (None,) * len(type_parameters)
            raise

    def _visit_parameter_default(self, param, parameter_type: SemanticType) -> frozenset[str]:
        """Analyze the default of a parameter and return the effects that evaluating it needs."""
        previous_collecting = self._collecting_default_effects
        self._inferred_effects.append(set())
        self._collecting_default_effects = True
        try:
            default = self._visit_declared(param.default, parameter_type)
        finally:
            self._collecting_default_effects = previous_collecting
            effects = frozenset(self._inferred_effects.pop())
        self._contextualize_literal(default, parameter_type)  # type: ignore[attr-defined]
        if not self._is_assignable(parameter_type, self._placed_type(default, parameter_type), param.default):  # type: ignore[attr-defined]
            self._raise_error(
                f"Default for parameter '{param.name}' expects {parameter_type}, got {self._node_type(default)}",
                param.default,
                TypeMismatchError,
                code="E0300",
                help=place_help(default, self._node_type(default), parameter_type, None),
            )
        self._convert_storage(default, parameter_type)
        return effects

    def _visit_function_body(self, node: ASTNode) -> None:
        previous_snapshot = self._function_integer_snapshot
        writes: dict[int, tuple[VariableSymbol, int | None]] = {}
        self._function_integer_snapshot = (self.current_scope, writes)
        self._function_body_stack.append(node)
        self._async_contexts.append(node.value.is_async)
        previous_handle_depth = self._handle_depth
        self._handle_depth = 0
        # An error in the header leaves the body's scope and stacks pushed; later declarations must not see them.
        saved_state = (
            self.current_scope,
            self._current_effects,
            self._effect_clauses,
            self._current_function_name,
            self._main_returns_status,
            self._constructor_initialized_fields,
            self._constructor_assigned_fields,
            self._constructor_explicit_fields,
            self._loop_depth,
        )
        saved_return_types = self._function_return_types.copy()
        saved_type_parameters = self._type_parameters.copy()
        saved_inferred_effects = self._inferred_effects.copy()
        saved_yield_contexts = self._yield_contexts.copy()
        try:
            self._analyze_function_body(node)
        except Exception:
            self._yield_contexts = saved_yield_contexts
            (
                self.current_scope,
                self._current_effects,
                self._effect_clauses,
                self._current_function_name,
                self._main_returns_status,
                self._constructor_initialized_fields,
                self._constructor_assigned_fields,
                self._constructor_explicit_fields,
                self._loop_depth,
            ) = saved_state
            self._function_return_types = saved_return_types
            self._type_parameters = saved_type_parameters
            self._inferred_effects = saved_inferred_effects
            raise
        finally:
            self._function_body_stack.pop()
            self._async_contexts.pop()
            self._handle_depth = previous_handle_depth
            self._function_integer_snapshot = previous_snapshot
            # A nested body restores its own writes without adding them to the parent's snapshot.
            for symbol, value in writes.values():
                symbol.compile_time_integer = value

    def _analyze_function_body(self, node: ASTNode) -> None:
        """Analyze a function body within its local scope."""
        previous_scope = self.current_scope
        previous_effects = self._current_effects
        self._current_effects = self._canonical_effects(node.value.effects)
        previous_clauses = self._effect_clauses
        self._effect_clauses = []
        self._inferred_effects.append(set())
        previous_function = self._current_function_name
        previous_main_status = self._main_returns_status
        previous_initialized = self._constructor_initialized_fields
        previous_assigned = self._constructor_assigned_fields
        previous_explicit = self._constructor_explicit_fields
        previous_loop_depth = self._loop_depth
        self._loop_depth = 0
        # A local function sees them through the method around it, where a closer parameter can hide them.
        in_method = self._class_stack and len(self._function_body_stack) == 1
        class_parameters = tuple(self._class_stack[-1].type_parameters) if in_method else ()
        type_parameters = self._type_parameter_names(node.value.type_parameters, node)
        self._enter_scope().is_function = True
        self._push_type_parameters(class_parameters + type_parameters)
        for name in class_parameters + type_parameters:
            parameter = self._lookup_type_parameter(spelled(name))
            if parameter is not None:
                self.current_scope.define(spelled(name), VariableSymbol(spelled(name), parameter))
        self._current_function_name = node.value.name
        self._main_returns_status = node.type == ASTType.MAIN_DECLARATION and (
            node.value.return_type_name is not None
            or node.value.return_type_node is not None
            or node.value.return_type == TokenAnnotationTypes.INT32
        )
        return_type = (
            self._type_from_ast(node.value.return_type_node)
            if node.value.return_type_node is not None
            else self._annotation_type(node.value.return_type, node.value.return_type_name)
        )
        if node.type == ASTType.MAIN_DECLARATION:
            is_pipeline_result = (
                isinstance(return_type, ResultType)
                and return_type.success == NONE
                and isinstance(return_type.error, ClassType)
                and return_type.error.name == "PipelineError"
            ) or self._is_std_main_result(node, return_type)  # type: ignore[attr-defined]
            if not is_pipeline_result and return_type not in {NONE, INT32}:
                self._raise_error(self._main_return_error(node), node, code="E0369")  # type: ignore[attr-defined]
            self._main_returns_status = return_type == INT32 or is_pipeline_result
            # Code generation runs the body of `async main` as a Task that returns this type.
            node.metadata["declared_return_type"] = return_type
            if not is_pipeline_result:
                return_type = INT32
        elif self._class_stack and node.value.name == "new":
            class_type = self._class_stack[-1].type
            if self._class_stack[-1].type_parameters:
                class_type = GenericType(
                    class_type,
                    tuple(TypeParameterType(name) for name in self._class_stack[-1].type_parameters),
                )
            if (
                node.value.return_type_node is None
                and node.value.return_type_name is None
                or node.value.return_type_name == "Self"
            ):
                return_type = class_type
            elif return_type != class_type:
                self._raise_error("Constructor 'new' must return its class type", node, code="E0378")
        if node.value.return_type_name and node.value.return_type_node is None:
            return_type = self._validate_named_type(node.value.return_type_name, node)
        return_type = self._enter_generator_body(node, return_type)  # type: ignore[attr-defined]
        self._function_return_types.append(return_type)
        if self._class_stack and node.value.name == "new":
            self._constructor_initialized_fields = {
                name
                for name, field in self._class_stack[-1].attributes.items()
                if field.is_initialized or isinstance(field.type, OptionType)
            }
            self._constructor_assigned_fields = {
                name for name, field in self._class_stack[-1].attributes.items() if field.is_initialized
            }
            self._constructor_explicit_fields = set()
        default_effects = []
        for param in node.value.params:
            parameter_type = (
                self._type_from_ast(param.declared_type)
                if param.declared_type is not None
                else self._annotation_type(param.value, param.type_name)
            )
            if isinstance(parameter_type, PrimitiveType) and parameter_type == "Callable":
                self._raise_error(
                    "Bare Callable is not supported for parameters; use Callable[...]",
                    node,
                    code="E0381",
                )
            if param.type_name and param.declared_type is None:
                parameter_type = self._validate_named_type(param.type_name, node)
            if param.name == "self" and self._class_stack:
                parameter_type = self._class_stack[-1].type
                if class_parameters:
                    parameter_type = GenericType(
                        parameter_type,
                        tuple(TypeParameterType(name) for name in class_parameters),
                    )
            if self.current_scope.contains_local(param.name):
                self._raise_error(f"Parameter '{param.name}' already declared", node, code="E0360")
            if param.default is not None:
                constructor = self._class_stack and node.value.name == "new"
                with self._without_object(BEFORE_OBJECT_HELP) if constructor else nullcontext():
                    default_effects.append(self._visit_parameter_default(param, parameter_type))
            else:
                default_effects.append(frozenset())
            self.current_scope.define(
                param.name,
                VariableSymbol(param.name, parameter_type, is_mutable=True, is_initialized=True),
            )
        if self._class_stack and node.value.name == "new" and self._class_stack[-1].bases:
            effective = [
                child for child in node.children if child.type != ASTType.NEWLINE and "contract" not in child.metadata
            ]
            super_calls = []

            def collect_super_calls(current: ASTNode) -> None:
                """Collect super constructor calls from a subtree."""
                if current.type == ASTType.CALL_EXPRESSION and current.value == "super":
                    super_calls.append(current)
                for child in current.children:
                    collect_super_calls(child)

            for child in effective:
                collect_super_calls(child)
            if super_calls and effective[0] is not super_calls[0]:
                self._raise_error("super(...) must be the first constructor statement", super_calls[0], code="E0371")
            if len(super_calls) > 1:
                self._raise_error("Constructor can call super(...) only once", super_calls[1], code="E0371")
            if not super_calls:
                for ancestor_name in self._class_stack[-1].mro[1:]:
                    ancestor = self._class_stack[-1].base_symbols.get(ancestor_name)
                    if not isinstance(ancestor, ClassSymbol):
                        continue
                    for field_name, field in ancestor.attributes.items():
                        if not field.is_initialized and not isinstance(field.type, OptionType):
                            self._raise_error(
                                f"Constructor must call super(...) for required parent field '{field_name}'",
                                node,
                                code="E0378",
                            )
                    constructor = ancestor.methods.get("new")
                    if constructor is not None:
                        required_parameters = {
                            parameter.name
                            for parameter in constructor.declaration.value.fn.params
                            if parameter.default is None
                        }
                        if required_parameters - set(ancestor.attributes):
                            self._raise_error(
                                "Constructor must call super(...) for parent constructor arguments", node, code="E0378"
                            )
                        self._check_effects(
                            constructor.type.effects | frozenset().union(*constructor.type.default_effects), node
                        )
                    self._constructor_initialized_fields.update(ancestor.attributes)
                    if self._constructor_assigned_fields is not None:
                        self._constructor_assigned_fields.update(ancestor.attributes)
                    if self._constructor_explicit_fields is not None:
                        self._constructor_explicit_fields.update(ancestor.attributes)
            elif super_calls:
                for ancestor_name in self._class_stack[-1].mro[1:]:
                    ancestor = self._class_stack[-1].owner(ancestor_name)
                    if not isinstance(ancestor, ClassSymbol):
                        continue
                    self._constructor_initialized_fields.update(ancestor.attributes)
                    if self._constructor_assigned_fields is not None:
                        self._constructor_assigned_fields.update(ancestor.attributes)
                    if self._constructor_explicit_fields is not None:
                        self._constructor_explicit_fields.update(ancestor.attributes)
        for child in node.children:
            self._safe_visit(child)
        implicit_return = node.type == ASTType.MAIN_DECLARATION or (self._class_stack and node.value.name == "new")
        implicit_return = implicit_return or "generator_element" in node.metadata
        if return_type != NONE and not implicit_return and not self._block_guarantees_return(node.children):
            self._raise_error(
                f"Function '{node.value.name}' must return {return_type} on all paths", node, code="E0369"
            )
        inferred = self._inferred_effects.pop()
        self._leave_generator_body(node, inferred)  # type: ignore[attr-defined]
        self._apply_inferred_effects(node, previous_scope, inferred, tuple(default_effects))
        self._function_return_types.pop()
        if self._class_stack and node.value.name == "new":
            missing = {
                name
                for name, field in self._class_stack[-1].attributes.items()
                if not isinstance(field.type, OptionType)
                and not field.is_initialized
                and name not in (self._constructor_explicit_fields or set())
            }
            if missing:
                self._raise_error(
                    f"Constructor does not initialize field(s): {', '.join(sorted(missing))}", node, code="E0367"
                )
        self._constructor_initialized_fields = previous_initialized
        self._constructor_assigned_fields = previous_assigned
        self._constructor_explicit_fields = previous_explicit
        self._pop_type_parameters()
        self._current_function_name = previous_function
        self._main_returns_status = previous_main_status
        self._loop_depth = previous_loop_depth
        self._current_effects = previous_effects
        self._effect_clauses = previous_clauses
        self._leave_scope(previous_scope)

    def _block_guarantees_return(self, nodes: list[ASTNode]) -> bool:
        return any(self._statement_guarantees_return(node) for node in nodes)

    def _statement_guarantees_return(self, node: ASTNode) -> bool:
        if node.type in {ASTType.RETURN_STATEMENT, ASTType.ABORT_EXPRESSION}:
            return True
        if node.type == ASTType.TRY_STATEMENT:
            catches = [child for child in node.children if child.type == ASTType.CATCH_CLAUSE]
            protected_returns = self._block_guarantees_return(node.value)
            if not catches:
                return protected_returns
            return protected_returns and all(self._block_guarantees_return(catch.children) for catch in catches)
        if node.type == ASTType.MATCH_STATEMENT:
            arms = node.children
            return bool(
                arms
                and len(arms[-1].children) == 2
                and self._is_irrefutable_pattern(arms[-1].children[0])
                and all(self._statement_guarantees_return(arm.children[-1]) for arm in arms)
            )
        if node.type != ASTType.CONDITIONAL_STATEMENT:
            if node.type == ASTType.LOOP_STATEMENT and node.value is None:
                return not node.metadata["loop_can_break"]
            return False
        branches = node.children
        if not branches or branches[-1].type != ASTType.ELSE_STATEMENT:
            return False
        return all(self._block_guarantees_return(branch.children) for branch in branches)

    def _loop_body_exits(self, statements: list[ASTNode]) -> set[str | None]:
        """Collect reachable exits from a block; None means the next statement can run."""
        exits: set[str | None] = {None}
        for statement in statements:
            if None not in exits:
                break
            exits.remove(None)
            exits.update(self._loop_statement_exits(statement))
        return exits

    def _loop_statement_exits(self, node: ASTNode) -> set[str | None]:
        if node.type in {
            ASTType.BREAK_STATEMENT,
            ASTType.CONTINUE_STATEMENT,
            ASTType.RETURN_STATEMENT,
            ASTType.ABORT_EXPRESSION,
        }:
            return {node.type}
        if node.type == ASTType.CONDITIONAL_STATEMENT:
            exits: set[str | None] = set()
            for branch in node.children:
                condition = branch.value
                if condition is not None and condition.type == ASTType.BOOLEAN_LITERAL:
                    if str(condition.value).lower() == "false":
                        continue
                exits.update(self._loop_body_exits(branch.children))
                if branch.type == ASTType.ELSE_STATEMENT or (
                    condition is not None and condition.type == ASTType.BOOLEAN_LITERAL
                ):
                    return exits
            return exits | {None}
        if node.type == ASTType.TRY_STATEMENT:
            exits = self._loop_body_exits(node.value)
            for clause in node.children:
                clause_exits = self._loop_body_exits(clause.children)
                if clause.type == ASTType.FINALLY_CLAUSE:
                    if None not in clause_exits:
                        return clause_exits
                    clause_exits.remove(None)
                exits.update(clause_exits)
            return exits
        if node.type == ASTType.MATCH_STATEMENT:
            return set().union(*(self._loop_statement_exits(arm.children[-1]) for arm in node.children))
        if node.type == ASTType.LOOP_STATEMENT and node.value is None and not node.metadata["loop_can_break"]:
            return set()
        # A break in a nested loop belongs to that loop.
        return {None}

    def _visit_TryStatement(self, node: ASTNode) -> None:
        """Analyze protected, catch, and finally blocks in separate scopes."""

        def catches_all(pattern: ASTNode | None) -> bool:
            if pattern is None or pattern.type in {
                ASTType.IDENTIFIER,
                ASTType.IDENTIFIER_PATTERN,
                ASTType.WILDCARD_PATTERN,
            }:
                return True
            if pattern.type == ASTType.BINDING_PATTERN:
                return catches_all(pattern.children[0])
            if pattern.type == ASTType.RESULT_PATTERN and pattern.value == "Err":
                return catches_all(pattern.children[0])
            if pattern.type == ASTType.OR_PATTERN:
                return any(catches_all(child) for child in pattern.children)
            return False

        catches_cleanup_error = self._in_finally and any(
            clause.type == ASTType.CATCH_CLAUSE and catches_all(clause.value) for clause in node.children
        )
        if catches_cleanup_error:
            self._finally_catch_depth += 1
        symbols = self._written_constant_symbols(  # type: ignore[attr-defined]
            [*node.value, *(statement for clause in node.children for statement in clause.children)]
        )
        failures: list[list[int | None]] = []
        frames = getattr(self, "_try_failure_frames", [])
        self._try_failure_frames = frames
        frames.append((symbols, failures))
        try:
            self._visit_try_block(node.value, {})
        finally:
            if catches_cleanup_error:
                self._finally_catch_depth -= 1
            frames.pop()
        success = [symbol.compile_time_integer for symbol in symbols]
        caught_states = []

        if self._function_return_types and isinstance(self._function_return_types[-1], ResultType):
            error_type = self._function_return_types[-1].error
        else:
            error_types = self._try_error_types(node.value)
            error_type = error_types[0] if error_types else UnknownType("unknown Result error")
            if (
                not error_types
                and self._current_function_name != "<handler>"
                and any(clause.type == ASTType.CATCH_CLAUSE for clause in node.children)
            ):
                # Outside a handler clause, no try expression can fail here, so the catch could never run.
                self._raise_error(
                    "catch requires the enclosing function to return Result",
                    node,
                    TypeMismatchError,
                    code="E0300",
                    help="Return a Result from the function, or remove the catch clause",
                )
        for clause in node.children:
            if clause.type == ASTType.CATCH_CLAUSE:
                if failures:
                    for index, symbol in enumerate(symbols):
                        values = [failure[index] for failure in failures]
                        self._set_compile_time_integer(symbol, merged_integer(*values))
                bindings = {}
                if clause.value is not None:
                    if clause.value.type == ASTType.IDENTIFIER:
                        bindings = {clause.value.value: error_type}
                    else:
                        bindings = self._analyze_catch_pattern(clause.value, error_type)
                self._visit_try_block(clause.children, bindings)
                caught_states.append([symbol.compile_time_integer for symbol in symbols])
            else:
                if caught_states or failures:
                    for index, symbol in enumerate(symbols):
                        values = [success[index], *(state[index] for state in caught_states + failures)]
                        self._set_compile_time_integer(symbol, merged_integer(*values))
                previous_finally = self._in_finally
                previous_catch_depth = self._finally_catch_depth
                self._in_finally = True
                if not previous_finally:
                    self._finally_catch_depth = 0
                try:
                    self._visit_try_block(clause.children, {})
                finally:
                    self._in_finally = previous_finally
                    self._finally_catch_depth = previous_catch_depth
                caught_states = []
        if caught_states:
            for index, symbol in enumerate(symbols):
                values = [success[index], *(state[index] for state in caught_states)]
                self._set_compile_time_integer(symbol, merged_integer(*values))
        self._record_type(node, NONE)

    def _visit_try_block(self, statements: list[ASTNode], bindings: dict[str, SemanticType]) -> None:
        """Analyze a protected, catch or finally block in a scope of its own, which first gets the catch bindings."""
        previous_scope = self.current_scope
        scope = self._enter_scope()
        for name, kind in bindings.items():
            scope.define(name, VariableSymbol(name, kind, is_mutable=False, is_initialized=True))
        self._renamed_locals.update(
            rename_hidden_names(
                statements, lambda name: scope.lookup(name) is not None and not scope.contains_local(name)
            )
        )
        for statement in statements:
            self._safe_visit(statement)
        self._leave_scope(previous_scope)

    def _analyze_catch_pattern(self, pattern: ASTNode, error_type: SemanticType) -> dict[str, SemanticType]:
        if pattern.type == ASTType.RESULT_PATTERN:
            if pattern.value != "Err":
                return {}
            return self._analyze_catch_pattern(pattern.children[0], error_type)
        if pattern.type == ASTType.BINDING_PATTERN:
            bindings = self._analyze_catch_pattern(pattern.children[0], error_type)
            self._add_pattern_binding(bindings, str(pattern.value), error_type, pattern)
            return bindings
        if pattern.type == ASTType.OR_PATTERN:
            alternatives = [self._analyze_catch_pattern(child, error_type) for child in pattern.children]
            first = alternatives[0]
            if any(candidate != first for candidate in alternatives[1:]):
                self._raise_error("OR pattern alternatives must define the same bindings", pattern, code="E0376")
            return first
        return self._analyze_pattern(pattern, error_type)

    def _try_error_types(self, nodes: list[ASTNode]) -> list[SemanticType]:
        result: list[SemanticType] = []
        pending = list(nodes)
        while pending:
            current = pending.pop()
            if not isinstance(current, ASTNode):
                continue
            if current.type == ASTType.TRY_EXPRESSION and current.children:
                source_type = self.node_types.get(id(current.children[0]))
                if isinstance(source_type, ResultType) and source_type.error not in result:
                    result.append(source_type.error)
            pending.extend(child for child in current.children if isinstance(child, ASTNode))
        return result

    def _visit_ReturnStatement(self, node: ASTNode) -> None:
        """Validate a return statement against its enclosing function."""
        if self._in_finally:
            self._raise_error("return is not allowed inside finally", node, code="E0370")
        if not self._function_return_types:
            self._raise_error("Return outside function", node, code="E0370")
        expected = self._function_return_types[-1]
        actual = NONE
        if self._class_stack and node.children == [] and expected == self._class_stack[-1].type:
            actual = expected
        if node.children:
            value = self._visit_expecting(node.children[0], expected)
            self._contextualize_literal(value, expected)  # type: ignore[attr-defined]
            actual = self._placed_type(value, expected)  # type: ignore[attr-defined]
        if self._current_function_name == "main" and not self._main_returns_status:
            valid_return = actual == NONE
        else:
            valid_return = (
                actual == expected
                if self._class_stack and self._current_function_name == "new"
                else self._is_assignable(expected, actual, node)
            )
        if not valid_return and "contract_clause" in node.metadata:
            self._raise_error(
                f"`{node.metadata['contract_clause']}` takes a bool, not {actual}",
                node.children[0],
                TypeMismatchError,
                code="E0300",
            )
        if not valid_return:
            self._raise_error(
                f"Cannot return {actual} from function returning {expected}",
                node,
                TypeMismatchError,
                code="E0300",
                note=f"The function is declared to return {expected}",
                help=place_help(
                    node.children[0] if node.children else None, actual, expected, f"Return a value of type {expected}"
                ),
            )
        if node.children:
            self._convert_storage(value, expected)
        if self._class_stack and self._current_function_name == "new":
            missing = {
                name
                for name, field in self._class_stack[-1].attributes.items()
                if not isinstance(field.type, OptionType)
                and not field.is_initialized
                and name not in (self._constructor_explicit_fields or set())
            }
            if missing:
                self._raise_error(
                    f"Constructor does not initialize field(s): {', '.join(sorted(missing))}", node, code="E0367"
                )
        self._record_type(node, actual)

    def _visit_ConditionalStatement(self, node: ASTNode) -> None:
        """Analyze conditional branches and constructor field initialization."""
        in_constructor = self._constructor_initialized_fields is not None
        if in_constructor:
            initial = set(self._constructor_initialized_fields or set())
            assigned_initial = set(self._constructor_assigned_fields or set())
            explicit_initial = set(self._constructor_explicit_fields or set())
            aliases_initial = dict(self._receiver_aliases)
            aliases = dict(aliases_initial)
            branch_states = []
            assigned_states = []
            explicit_states = []
        conditions = [branch.value for branch in node.children if branch.type != ASTType.ELSE_STATEMENT]
        symbols = self._written_constant_symbols([*node.children, *conditions])  # type: ignore[attr-defined]
        remaining_values = [symbol.compile_time_integer for symbol in symbols]
        outcomes = []
        remaining = True
        for branch in node.children:
            if in_constructor:
                self._constructor_initialized_fields = set(initial)
                self._constructor_assigned_fields = set(assigned_initial)
                self._constructor_explicit_fields = set(explicit_initial)
                self._receiver_aliases = dict(aliases_initial)
            for symbol, value in zip(symbols, remaining_values, strict=True):
                self._set_compile_time_integer(symbol, value)
            condition = branch.value if branch.type != ASTType.ELSE_STATEMENT else None
            if condition is not None:
                checked = self._safe_visit(condition)
                condition_type = self._node_type(checked)
                if not isinstance(condition_type, UnknownType) and not (
                    condition_type == BOOL or self._junction_contains_only_bools(condition_type)  # type: ignore[attr-defined]
                ):
                    self._raise_error("If condition requires bool", branch, TypeMismatchError, code="E0300")
            after_condition = [symbol.compile_time_integer for symbol in symbols]
            self._visit_scoped_children(branch.children)
            if in_constructor:
                branch_states.append(set(self._constructor_initialized_fields or set()))
                assigned_states.append(set(self._constructor_assigned_fields or set()))
                explicit_states.append(set(self._constructor_explicit_fields or set()))
                aliases |= self._receiver_aliases
            literal = (
                str(condition.value).lower()
                if condition is not None and condition.type == ASTType.BOOLEAN_LITERAL
                else None
            )
            if remaining and literal != "false" and not self._block_guarantees_return(branch.children):
                outcomes.append([symbol.compile_time_integer for symbol in symbols])
            if remaining:
                remaining_values = after_condition
            if branch.type == ASTType.ELSE_STATEMENT or literal == "true":
                remaining = False
        if remaining:
            outcomes.append(remaining_values)
        if in_constructor:
            self._receiver_aliases = aliases
            if not any(branch.type == ASTType.ELSE_STATEMENT for branch in node.children):
                branch_states.append(initial)
                assigned_states.append(assigned_initial)
                explicit_states.append(explicit_initial)
            self._constructor_initialized_fields = set.intersection(*branch_states) if branch_states else initial
            self._constructor_assigned_fields = (
                set.intersection(*assigned_states) if assigned_states else assigned_initial
            )
            self._constructor_explicit_fields = (
                set.intersection(*explicit_states) if explicit_states else explicit_initial
            )
        for index, symbol in enumerate(symbols):
            values = [outcome[index] for outcome in outcomes]
            self._set_compile_time_integer(symbol, merged_integer(*values))

    def _visit_IfStatement(self, node: ASTNode) -> None:
        condition = self._safe_visit(node.value)
        if not isinstance(self._node_type(condition), UnknownType) and self._node_type(condition) != BOOL:
            self._raise_error("If condition requires bool", node, TypeMismatchError, code="E0300")
        self._visit_scoped_children(node.children)

    _visit_ElseIfStatement = _visit_IfStatement

    def _visit_ElseStatement(self, node: ASTNode) -> None:
        self._visit_scoped_children(node.children)

    def _visit_scoped_children(self, children: list[ASTNode]) -> None:
        previous_scope = self.current_scope
        self._enter_scope()
        for child in children:
            self._safe_visit(child)
        self._leave_scope(previous_scope)

    def _visit_LoopStatement(self, node: ASTNode) -> None:
        self._track_loop_receiver_aliases(node.children)
        if node.value is not None:
            condition = self._safe_visit(node.value)
            if not isinstance(self._node_type(condition), UnknownType) and not (
                self._node_type(condition) == BOOL or self._junction_contains_only_bools(self._node_type(condition))  # type: ignore[attr-defined]
            ):
                self._raise_error("Loop condition requires bool", node, TypeMismatchError, code="E0300")
            if node.value.type == ASTType.BOOLEAN_LITERAL and str(node.value.value).lower() == "true":
                node.value = None  # `loop true:` is `loop:`, also for the code after it.
        symbols = self._written_constant_symbols(  # type: ignore[attr-defined]
            [*node.children, *([node.value] if node.value is not None else [])]
        )
        before = [symbol.compile_time_integer for symbol in symbols]
        never_runs = (
            node.value is not None
            and node.value.type == ASTType.BOOLEAN_LITERAL
            and str(node.value.value).lower() == "false"
        )
        if not never_runs:
            for symbol in symbols:
                self._set_compile_time_integer(symbol, None)
        for check in node.metadata.get(EARLY_CHECKS, ()):
            self._safe_visit(check)
        self._loop_depth += 1
        try:
            self._visit_scoped_children(node.children)
            if node.value is None:
                node.metadata["loop_can_break"] = ASTType.BREAK_STATEMENT in self._loop_body_exits(node.children)
        finally:
            self._loop_depth -= 1
            for index, symbol in enumerate(symbols):
                self._set_compile_time_integer(symbol, before[index] if never_runs else None)

    def _require_pipeline_result(self, node: ASTNode, what: str) -> None:
        """Check that the function can return the error of an iterator."""
        return_type = self._function_return_types[-1] if self._function_return_types else NONE
        if not (
            isinstance(return_type, ResultType)
            and isinstance(return_type.error, ClassType)
            and return_type.error.name == "PipelineError"
        ):
            self._raise_error(f"{what} a Result[..., PipelineError] return type", node, TypeMismatchError, code="E0369")

    def _visit_ForStatement(self, node: ASTNode) -> None:
        iterators = node.value if isinstance(node.value, list) else []
        iterable_index = len(iterators)
        self._track_loop_receiver_aliases(node.children[iterable_index + 1 :])
        iterable = node.children[iterable_index]
        iterable_node = self._safe_visit(iterable)
        iterable_node = self._iterated(iterable_node, "Value is not iterable", "E0300")  # type: ignore[attr-defined]
        node.children[iterable_index] = iterable = iterable_node
        iterable_type = self._node_type(iterable_node)
        bindings: tuple[SemanticType, ...]
        if isinstance(iterable_type, IteratorType):
            if self._in_finally:
                self._raise_error(
                    "Iterator loops are not allowed inside finally", node, TypeMismatchError, code="E0371"
                )
            self._require_pipeline_result(node, "Iterator loops require")
        if isinstance(iterable_type, RangeType):
            bindings = (iterable_type.element,)
        elif isinstance(iterable_type, IteratorType):
            bindings = (INT64, iterable_type.element) if len(iterators) == 2 else (iterable_type.element,)
        elif isinstance(iterable_type, JunctionType):
            if len(iterators) != 1:
                self._raise_error("Junction iteration requires one binding", node, TypeMismatchError, code="E0376")
            bindings = (self._value_type(iterable_node),)
        elif isinstance(iterable_type, MapType):
            self._raise_error("map iteration is not supported", iterable, TypeMismatchError, code="E0381")
        elif isinstance(iterable_type, TupleType) and not iterable_type.variadic:
            self._raise_error(
                f"A loop needs a tuple[T, ...], got {iterable_type}",
                iterable,
                TypeMismatchError,
                code="E0300",
                note="The elements of a fixed tuple are positions, which may have different types",
                help="Take them apart with `let (first, second) = ...`, or use a list",
            )
        elif isinstance(iterable_type, TupleType):
            # A variadic tuple is a frozen list at run time, so its loop is a list loop.
            element = iterable_type.elements[0]
            self._wrap_conversion(iterable, iterable_type)  # type: ignore[attr-defined]
            self._record_copied_type(iterable, CollectionType("list", element))
            bindings = (INT32, element) if len(iterators) == 2 else (element,)
        elif isinstance(iterable_type, (CollectionType, ArrayType)):
            if len(iterators) == 2:
                bindings = (INT32, iterable_type.element)
            else:
                bindings = (iterable_type.element,)
        elif iterable_type == STRING:
            if len(iterators) == 2:
                bindings = (INT64, CHAR)
            else:
                bindings = (CHAR,)
        elif isinstance(iterable_type, UnknownType) and self.diagnostics:
            # The iterable has an error of its own; the body is still checked.
            bindings = (iterable_type, iterable_type)
        else:
            self._raise_error("Value is not iterable", iterable, TypeMismatchError, code="E0300")
        if len(iterators) not in {1, 2}:
            self._raise_error("for requires one or two bindings", node, code="E0376")
        if len(iterators) == 2 and len(bindings) != 2:
            self._raise_error("Indexed for requires key and value bindings", node, TypeMismatchError, code="E0376")
        symbols = self._written_constant_symbols(node.children[iterable_index + 1 :])  # type: ignore[attr-defined]
        for symbol in symbols:
            self._set_compile_time_integer(symbol, None)
        previous_scope = self.current_scope
        self._enter_scope()
        self._loop_depth += 1
        for iterator, binding_type in zip(iterators, bindings if len(iterators) == 2 else (bindings[0],), strict=False):
            self._record_type(iterator, binding_type)
            if iterator.value != "_":
                self.current_scope.define(
                    iterator.value, VariableSymbol(iterator.value, binding_type, is_mutable=True, is_initialized=True)
                )
        self._check_named_variables(node, iterable_type)  # type: ignore[attr-defined]
        for child in node.children[iterable_index + 1 :]:
            self._safe_visit(child)
        self._loop_depth -= 1
        self._leave_scope(previous_scope)
        for symbol in symbols:
            self._set_compile_time_integer(symbol, None)

    def _visit_BreakStatement(self, node: ASTNode) -> None:
        if self._loop_depth == 0:
            self._raise_error("break outside loop", node, code="E0370")

    def _visit_AssertStatement(self, node: ASTNode) -> None:
        condition = self._safe_visit(node.children[0])
        condition_type = self._node_type(condition)
        self._require_known(condition_type)
        if condition_type != BOOL:
            self._raise_error(
                f"assert requires bool condition, got {condition_type}", node, TypeMismatchError, code="E0300"
            )

    def _visit_ContinueStatement(self, node: ASTNode) -> None:
        if self._loop_depth == 0:
            self._raise_error("continue outside loop", node, code="E0370")

    def _visit_ImportStatement(self, node: ASTNode) -> None:
        if id(node) in self._predeclared_imports:
            return
        module_name = str(node.value)
        module = self.modules.get(module_name)
        if module is None:
            self._raise_error(f"Unknown module '{module_name}'", node, code="E0361")
        assert isinstance(module, ModuleSymbol)
        if node.children:
            for imported in node.children:
                name, alias = imported.value
                symbol = module.members.get(name)
                numeric_literal = module.numeric_literals.get(name)
                if symbol is None and numeric_literal is None:
                    self._raise_error(
                        f"Unknown symbol '{name}' in module '{module_name}'",
                        imported,
                        code="E0362",
                        help=renamed_member_help(module_name, name),
                    )
                if symbol is not None:
                    assert isinstance(symbol, Symbol)
                    if self.current_scope.contains_local(alias):
                        self._raise_error(f"Import '{alias}' conflicts with an existing name", imported, code="E0360")
                    self.current_scope.define(alias, symbol)
                    self._record_type(imported, symbol.type)
                if numeric_literal is not None:
                    if alias == "i":
                        self._raise_error(
                            "Numeric literal suffix 'i' is reserved for complex literals", imported, code="E0383"
                        )
                    if not is_custom_numeric_suffix(alias):
                        self._raise_error(
                            "Numeric literal suffix must use identifier characters", imported, code="E0383"
                        )
                    numeric_literals: dict[str, NumericLiteralSymbol] = getattr(self, "numeric_literals", {})
                    existing_literal = numeric_literals.get(alias)
                    if existing_literal is not None and existing_literal is not numeric_literal:
                        self._raise_error(f"Numeric literal suffix '{alias}' already imported", imported, code="E0360")
                    numeric_literals[alias] = numeric_literal
                    self._record_type(imported, numeric_literal.type)
        else:
            alias = node.metadata.get("alias")
            if alias is not None:
                if self.current_scope.contains_local(alias):
                    self._raise_error(f"Import '{alias}' conflicts with an existing name", node, code="E0360")
                self.current_scope.define(alias, module)
                return
            parts = module_name.split(".")
            root_name = parts[0]
            existing_root = self.current_scope.lookup(root_name)
            if len(parts) == 1:
                if existing_root is not None and existing_root is not module:
                    self._raise_error(f"Import '{root_name}' conflicts with an existing name", node, code="E0360")
                root_module = module
            else:
                root_module = self._copy_import_namespace(root_name, existing_root, node)
                parent = root_module
                prefix = root_name
                for part in parts[1:-1]:
                    prefix = f"{prefix}.{part}"
                    child = self._copy_import_namespace(prefix, parent.members.get(part), node)
                    parent.members[part] = child
                    parent = child
                existing_module = parent.members.get(parts[-1])
                if existing_module is None:
                    parent.members[parts[-1]] = module
                elif not isinstance(existing_module, ModuleSymbol) or existing_module.name != module_name:
                    self._raise_error(f"Import '{module_name}' conflicts with an existing name", node, code="E0360")
            self.current_scope.define(root_name, root_module)

    def _copy_import_namespace(self, path: str, existing: Symbol | None, node: ASTNode) -> ModuleSymbol:
        if existing is None:
            return ModuleSymbol(path, ClassType(f"module.{path}"))
        if not isinstance(existing, ModuleSymbol) or existing.name != path:
            self._raise_error(f"Import '{path}' conflicts with an existing name", node, code="E0360")
        return replace(existing, members=existing.members.copy())

    def _visit_ModuleDeclaration(self, node: ASTNode) -> None:
        return None

    def _visit_ExportDeclaration(self, node: ASTNode) -> None:
        for name_node in node.children:
            name = str(name_node.value)
            symbol = self.current_scope.lookup(name)
            if symbol is None or isinstance(symbol, FunctionSymbol) and symbol.is_builtin:
                self._raise_error(f"Cannot export unknown name '{name}'", name_node, code="E0361")
            assert isinstance(symbol, Symbol)
            self._ast.setdefault("module_exports", {})[name] = symbol
            self._record_type(name_node, symbol.type)

    def _visit_Decorator(self, node: ASTNode) -> None:
        self._safe_visit(node.value)
        if node.children:
            self._safe_visit(node.children[0])

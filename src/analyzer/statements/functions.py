"""Function declarations, their bodies, and `return`."""

from __future__ import annotations

from contextlib import nullcontext

from src.analyzer.base import BEFORE_OBJECT_HELP, AnalyzerBase
from src.analyzer.place_help import place_help
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, VariableSymbol
from src.analyzer.type_system.resolution import spelled
from src.analyzer.types import (
    INT32,
    NONE,
    ClassType,
    FunctionType,
    GenericType,
    OptionType,
    PrimitiveType,
    ResultType,
    SemanticType,
    TypeParameterType,
)
from src.lexer.token import TokenAnnotationTypes
from src.parser.generics import type_place
from src.parser.schema import ASTNode, ASTType


class FunctionAnalyzerMixin(AnalyzerBase):
    """Checks a function in its own scope."""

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
                else self._annotation_type(param.value, param.type_name, type_place(param, node))
                for param in node.value.params
            )
            returns = (
                self._type_from_ast(node.value.return_type_node)
                if node.value.return_type_node is not None
                else self._annotation_type(
                    node.value.return_type, node.value.return_type_name, type_place(node.value, node)
                )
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
            else self._annotation_type(
                node.value.return_type, node.value.return_type_name, type_place(node.value, node)
            )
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
            return_type = self._validate_named_type(node.value.return_type_name, type_place(node.value, node))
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
                else self._annotation_type(param.value, param.type_name, type_place(param, node))
            )
            if isinstance(parameter_type, PrimitiveType) and parameter_type == "Callable":
                self._raise_error(
                    "Bare Callable is not supported for parameters; use Callable[...]",
                    node,
                    code="E0381",
                )
            if param.type_name and param.declared_type is None:
                parameter_type = self._validate_named_type(param.type_name, type_place(param, node))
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

    def _visit_Decorator(self, node: ASTNode) -> None:
        self._safe_visit(node.value)
        if node.children:
            self._safe_visit(node.children[0])


__all__ = ["FunctionAnalyzerMixin"]

"""Semantic visitors for declarations, functions, and control flow."""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol, VariableSymbol
from src.analyzer.types import (
    BOOL,
    ArrayType,
    CHAR,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    STRING,
    ClassType,
    CollectionType,
    FunctionType,
    GenericType,
    MapType,
    OptionType,
    PrimitiveType,
    RangeType,
    IteratorType,
    RecordType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnknownType,
)
from src.lexer.token import TokenAnnotationTypes, TokenOperator
from src.parser.schema import ASTNode, ASTType

INTEGER_LIMITS = {
    INT8: (-128, 127),
    INT32: (-2147483648, 2147483647),
    INT64: (-9223372036854775808, 9223372036854775807),
}

FLOAT_LIMITS = {
    FLOAT32: (-3.4e38, 3.4e38),
    FLOAT64: (-1.7e308, 1.7e308),
}


class StatementAnalyzerMixin(AnalyzerBase):
    """Statement visitors mixed into ``SemanticAnalyzer``."""

    def _visit_VariableDeclaration(self, node: ASTNode) -> None:
        self._visit_declaration(node, is_mutable=True)

    def _visit_ConstantDeclaration(self, node: ASTNode) -> None:
        self._visit_declaration(node, is_mutable=False)

    def _visit_declaration(self, node: ASTNode, *, is_mutable: bool) -> None:
        """Analyze and register a variable or constant declaration."""
        name = node.value.name
        if self.current_scope.contains_local(name):
            existing = self.current_scope.lookup(name)
            if not (isinstance(existing, FunctionSymbol) and existing.is_builtin):
                self._raise_error(f"Variable '{name}' already declared in this scope", node)

        value_node = node.children[0] if node.children else ASTNode(type=ASTType.NONE_LITERAL, token=node.token)
        previous_expected = self._expected_expression_type
        declared_hint = self._declared_type(node.value)
        self._expected_expression_type = (
            declared_hint
            if isinstance(declared_hint, FunctionType)
            or isinstance(declared_hint, ResultType)
            or isinstance(declared_hint, (ArrayType, CollectionType, MapType, TupleType))
            or self._nested_result_context(declared_hint) is not None
            or value_node.type == ASTType.TRY_EXPRESSION
            or (isinstance(declared_hint, GenericType) and isinstance(declared_hint.base, RecordType))
            else None
        )
        try:
            value = self._safe_visit(value_node)
        finally:
            self._expected_expression_type = previous_expected
        node.children[0] = value
        value_type = self._node_type(value)
        declared = self._declared_type(node.value)
        if node.value.type_name and node.value.declared_type is None:
            declared = self._validate_named_type(node.value.type_name, node)
        if (
            node.value.declared_type is None
            and node.value.var_type == TokenAnnotationTypes.NONE
            and node.value.type_name is None
        ):
            declared = (
                OptionType(UnknownType("none initializer"))
                if value_type == self._annotation_type(TokenAnnotationTypes.NONE)
                else value_type
            )
        if isinstance(declared, PrimitiveType) and declared == "Callable":
            self._raise_error(
                "Bare Callable is not supported for variable declarations; use Callable[...]",
                node,
            )

        if node.value.declared_type is not None and self._contains_unknown(declared):
            self._raise_error(f"Unknown type in declaration '{name}'", node)
        if (
            value.type in {ASTType.SET_LITERAL, ASTType.LIST_LITERAL, ASTType.MAP_LITERAL, ASTType.ARRAY_LITERAL}
            and not value.children
            and isinstance(declared, (ArrayType, CollectionType, MapType))
        ):
            self._record_type(value, declared)
            value_type = declared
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
            self._raise_error("Inferred value has no concrete type (Unknown)", node)
        if isinstance(declared, ArrayType) and value.type == ASTType.ARRAY_LITERAL:
            if len(value.children) != declared.length:
                self._raise_error(f"Array literal has length {len(value.children)}, expected {declared.length}", node)
            for element in value.children:
                element_type = self._node_type(element)
                constant_narrowing = False
                if declared.element in INTEGER_LIMITS and element_type in {INT8, INT32, INT64}:
                    number = self._constant_integer(element)
                    lower, upper = INTEGER_LIMITS[declared.element]
                    constant_narrowing = number is not None and lower <= number <= upper
                if not self._is_assignable(declared.element, element_type, element) and not constant_narrowing:
                    self._raise_error(f"Cannot assign {element_type} to {declared.element}", element, TypeMismatchError)
            self._record_type(value, declared)
            value_type = declared

        constant_narrowing = False
        if declared in INTEGER_LIMITS and value_type in {INT8, INT32, INT64}:
            number = self._constant_integer(value)
            if number is not None:
                constant_narrowing = True
        if not self._is_assignable(declared, value_type, node) and not constant_narrowing:
            self._raise_error(f"Cannot assign {value_type} to {declared}", node, TypeMismatchError)
        self._validate_literal_range(declared, value, node)
        compile_time_integer = self._constant_integer(value)
        self.current_scope.define(
            name,
            VariableSymbol(
                name=name,
                type=declared,
                value=value.value,
                compile_time_integer=compile_time_integer,
                is_mutable=is_mutable,
                is_initialized=True,
            ),
        )
        self._record_type(node, declared)

    def _validate_literal_range(self, declared: SemanticType, value: ASTNode, node: ASTNode) -> None:
        value_type = self._node_type(value)
        if declared in INTEGER_LIMITS and value_type in {INT8, INT32, INT64}:
            number = self._constant_integer(value)
            if number is None:
                return
            lower, upper = INTEGER_LIMITS[declared]
            if not lower <= number <= upper:
                self._raise_error(f"Value {self._display_value(value, number)} out of range for {declared}", node)
        if declared in FLOAT_LIMITS and value_type in {INT8, INT32, INT64, FLOAT32, FLOAT64}:
            number = self._constant_float(value)
            if number is None:
                return
            lower, upper = FLOAT_LIMITS[declared]
            if not lower <= number <= upper:
                self._raise_error(f"Value {self._display_value(value, number)} out of range for {declared}", node)

    def _display_value(self, node: ASTNode, value: float) -> str:
        """Format a constant value for diagnostic output."""
        if node.type in {ASTType.INTEGER_LITERAL, ASTType.FLOAT_LITERAL}:
            return str(node.value)
        return str(value)

    def _constant_integer(self, node: ASTNode) -> int | None:
        if node.type == ASTType.INTEGER_LITERAL:
            return int(str(node.value).replace("_", ""), 0)
        if node.type == ASTType.IDENTIFIER:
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
        left = self._constant_integer(node.children[0])
        right = self._constant_integer(node.children[1])
        if left is None or right is None:
            return None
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
        elif operator == "//":
            if right == 0:
                return None
            result = left // right
        elif operator == "%":
            if right == 0:
                return None
            result = left % right
        else:
            return None
        if not INTEGER_LIMITS[INT64][0] <= result <= INTEGER_LIMITS[INT64][1]:
            return None
        return result

    def _constant_float(self, node: ASTNode) -> float | None:
        if node.type in {ASTType.INTEGER_LITERAL, ASTType.FLOAT_LITERAL}:
            try:
                return float(str(node.value).replace("_", ""))
            except ValueError:
                return None
        return None

    def _visit_FunctionDeclaration(self, node: ASTNode) -> None:
        if self._function_return_types:
            self._register_local_function(node)
        self._visit_function_body(node)

    def _visit_MainDeclaration(self, node: ASTNode) -> None:
        if self._function_return_types:
            self._raise_error("Nested main declarations are not allowed", node)
        self._visit_function_body(node)

    def _register_local_function(self, node: ASTNode) -> None:
        """Register a local function before analyzing its body for recursion."""
        name = node.value.name
        if self.current_scope.contains_local(name):
            self._raise_error(f"Function '{name}' already declared", node)
        type_parameters = self._type_parameter_names(node.value.type_parameters, node)
        self._push_type_parameters(type_parameters)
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
        symbol = FunctionSymbol(
            name,
            FunctionType(
                name,
                parameters,
                returns,
                tuple(param.name for param in node.value.params),
                tuple(param.default for param in node.value.params),
            ),
            declaration=node,
            type_parameters=type_parameters,
        )
        node.metadata["local_function"] = True
        self.current_scope.define(name, symbol)
        self._record_type(node, symbol.type)

    def _visit_function_body(self, node: ASTNode) -> None:
        """Analyze a function body within its local scope."""
        previous_scope = self.current_scope
        previous_function = self._current_function_name
        previous_main_status = self._main_returns_status
        previous_initialized = self._constructor_initialized_fields
        previous_assigned = self._constructor_assigned_fields
        previous_explicit = self._constructor_explicit_fields
        previous_loop_depth = self._loop_depth
        self._loop_depth = 0
        class_parameters = tuple(self._class_stack[-1].type_parameters) if self._class_stack else ()
        type_parameters = self._type_parameter_names(node.value.type_parameters, node)
        self._enter_scope()
        self._push_type_parameters(class_parameters + type_parameters)
        for name in class_parameters + type_parameters:
            parameter = self._lookup_type_parameter(name)
            if parameter is not None:
                self.current_scope.define(name, VariableSymbol(name, parameter))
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
                node.value.return_type_name == "Result"
                and isinstance(return_type, ResultType)
                and return_type.success == NONE
                and isinstance(return_type.error, ClassType)
                and return_type.error.name == "PipelineError"
            )
            if not is_pipeline_result and (
                node.value.return_type_node is not None
                or node.value.return_type_name is not None
                or node.value.return_type not in {None, TokenAnnotationTypes.NONE, TokenAnnotationTypes.INT32}
            ):
                self._raise_error("main must return None, int32, or Result[None, PipelineError]", node)
            if not is_pipeline_result:
                return_type = INT32
        elif self._class_stack and node.value.name == "new":
            if (
                node.value.return_type_node is None
                and node.value.return_type_name is None
                or node.value.return_type_name == "Self"
            ):
                return_type = self._class_stack[-1].type
            elif return_type != self._class_stack[-1].type:
                self._raise_error("Constructor 'new' must return its class type", node)
        if node.value.return_type_name and node.value.return_type_node is None:
            return_type = self._validate_named_type(node.value.return_type_name, node)
        self._function_return_types.append(return_type)
        if self._class_stack and node.value.name == "new":
            self._constructor_initialized_fields = {
                name
                for name, field in self._class_stack[-1].attributes.items()
                if field.value is not None or isinstance(field.type, OptionType)
            }
            self._constructor_assigned_fields = {
                name for name, field in self._class_stack[-1].attributes.items() if field.value is not None
            }
            self._constructor_explicit_fields = set()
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
                )
            if param.type_name and param.declared_type is None:
                parameter_type = self._validate_named_type(param.type_name, node)
            if param.name == "self" and self._class_stack:
                parameter_type = self._class_stack[-1].type
            if self.current_scope.contains_local(param.name):
                self._raise_error(f"Parameter '{param.name}' already declared", node)
            if param.default is not None:
                default = self._safe_visit(param.default)
                if not self._is_assignable(parameter_type, self._node_type(default), param.default):
                    self._raise_error(
                        f"Default for parameter '{param.name}' expects {parameter_type}, got {self._node_type(default)}",
                        param.default,
                        TypeMismatchError,
                    )
            self.current_scope.define(
                param.name,
                VariableSymbol(param.name, parameter_type, is_mutable=True, is_initialized=True),
            )
        if self._class_stack and node.value.name == "new" and self._class_stack[-1].bases:
            effective = [child for child in node.children if child.type != ASTType.NEWLINE]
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
                self._raise_error("super(...) must be the first constructor statement", super_calls[0])
            if len(super_calls) > 1:
                self._raise_error("Constructor can call super(...) only once", super_calls[1])
            if not super_calls:
                for ancestor_name in self._class_stack[-1].mro[1:]:
                    ancestor = self.current_scope.lookup(ancestor_name)
                    if not isinstance(ancestor, ClassSymbol):
                        continue
                    for field_name, field in ancestor.attributes.items():
                        if field.value is None and not isinstance(field.type, OptionType):
                            self._raise_error(
                                f"Constructor must call super(...) for required parent field '{field_name}'", node
                            )
                    constructor = ancestor.methods.get("new")
                    if constructor is not None:
                        required_parameters = {
                            parameter.name
                            for parameter in constructor.declaration.value.fn.params
                            if parameter.default is None
                        }
                        if required_parameters - set(ancestor.attributes):
                            self._raise_error("Constructor must call super(...) for parent constructor arguments", node)
                    self._constructor_initialized_fields.update(ancestor.attributes)
                    if self._constructor_assigned_fields is not None:
                        self._constructor_assigned_fields.update(ancestor.attributes)
                    if self._constructor_explicit_fields is not None:
                        self._constructor_explicit_fields.update(ancestor.attributes)
            elif super_calls:
                parent = self.current_scope.lookup(self._class_stack[-1].mro[1])
                if isinstance(parent, ClassSymbol):
                    self._constructor_initialized_fields.update(parent.attributes)
                    if self._constructor_assigned_fields is not None:
                        self._constructor_assigned_fields.update(parent.attributes)
                    if self._constructor_explicit_fields is not None:
                        self._constructor_explicit_fields.update(parent.attributes)
        for child in node.children:
            self._safe_visit(child)
        implicit_return = node.type == ASTType.MAIN_DECLARATION or (self._class_stack and node.value.name == "new")
        if return_type != NONE and not implicit_return and not self._block_guarantees_return(node.children):
            self._raise_error(f"Function '{node.value.name}' must return {return_type} on all paths", node)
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
                self._raise_error(f"Constructor does not initialize field(s): {', '.join(sorted(missing))}", node)
        self._constructor_initialized_fields = previous_initialized
        self._constructor_assigned_fields = previous_assigned
        self._constructor_explicit_fields = previous_explicit
        self._pop_type_parameters()
        self._current_function_name = previous_function
        self._main_returns_status = previous_main_status
        self._loop_depth = previous_loop_depth
        self._leave_scope(previous_scope)

    def _block_guarantees_return(self, nodes: list[ASTNode]) -> bool:
        return any(self._statement_guarantees_return(node) for node in nodes)

    def _statement_guarantees_return(self, node: ASTNode) -> bool:
        if node.type == ASTType.RETURN_STATEMENT:
            return True
        if node.type == ASTType.TRY_STATEMENT:
            catches = [child for child in node.children if child.type == ASTType.CATCH_CLAUSE]
            finally_clause = next(
                (child for child in node.children if child.type == ASTType.FINALLY_CLAUSE),
                None,
            )
            if finally_clause is not None and self._block_guarantees_return(finally_clause.children):
                return True
            protected_returns = self._block_guarantees_return(node.value)
            if not catches:
                return protected_returns
            return protected_returns and all(self._block_guarantees_return(catch.children) for catch in catches)
        if node.type != ASTType.CONDITIONAL_STATEMENT:
            if node.type == ASTType.LOOP_STATEMENT and node.value is None:
                return self._block_guarantees_return(node.children)
            return False
        branches = node.children
        if not branches or branches[-1].type != ASTType.ELSE_STATEMENT:
            return False
        return all(self._block_guarantees_return(branch.children) for branch in branches)

    def _visit_TryStatement(self, node: ASTNode) -> None:
        """Analyze protected, catch, and finally blocks in separate scopes."""
        for statement in node.value:
            self._safe_visit(statement)

        if self._function_return_types and isinstance(self._function_return_types[-1], ResultType):
            error_type = self._function_return_types[-1].error
        else:
            error_types = self._try_error_types(node.value)
            error_type = error_types[0] if error_types else UnknownType("unknown Result error")
        for clause in node.children:
            if clause.type == ASTType.CATCH_CLAUSE:
                previous_scope = self.current_scope
                self._enter_scope()
                if clause.value is not None:
                    if clause.value.type == ASTType.IDENTIFIER:
                        bindings = {clause.value.value: error_type}
                    else:
                        bindings = self._analyze_catch_pattern(clause.value, error_type)
                    for name, binding_type in bindings.items():
                        self.current_scope.define(
                            name,
                            VariableSymbol(name, binding_type, is_mutable=False, is_initialized=True),
                        )
                for statement in clause.children:
                    self._safe_visit(statement)
                self._leave_scope(previous_scope)
            else:
                for statement in clause.children:
                    self._safe_visit(statement)
        self._record_type(node, NONE)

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
                self._raise_error("OR pattern alternatives must define the same bindings", pattern)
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
        if not self._function_return_types:
            self._raise_error("Return outside function", node)
        expected = self._function_return_types[-1]
        actual = NONE
        if self._class_stack and node.children == [] and expected == self._class_stack[-1].type:
            actual = expected
        if node.children:
            previous_expected = self._expected_expression_type
            self._expected_expression_type = expected
            try:
                value = self._safe_visit(node.children[0])
            finally:
                self._expected_expression_type = previous_expected
            actual = self._node_type(value)
        if self._current_function_name == "main" and not self._main_returns_status:
            valid_return = actual == NONE
        else:
            valid_return = (
                actual == expected
                if self._class_stack and self._current_function_name == "new"
                else self._is_assignable(expected, actual, node)
            )
        if not valid_return:
            self._raise_error(f"Cannot return {actual} from function returning {expected}", node, TypeMismatchError)
        if self._class_stack and self._current_function_name == "new":
            missing = {
                name
                for name, field in self._class_stack[-1].attributes.items()
                if not isinstance(field.type, OptionType)
                and not field.is_initialized
                and name not in (self._constructor_explicit_fields or set())
            }
            if missing:
                self._raise_error(f"Constructor does not initialize field(s): {', '.join(sorted(missing))}", node)
        self._record_type(node, actual)

    def _visit_ConditionalStatement(self, node: ASTNode) -> None:
        """Analyze conditional branches and constructor field initialization."""
        if self._constructor_initialized_fields is not None:
            initial = set(self._constructor_initialized_fields)
            assigned_initial = set(self._constructor_assigned_fields or set())
            explicit_initial = set(self._constructor_explicit_fields or set())
            branch_states = []
            assigned_states = []
            explicit_states = []
            for branch in node.children:
                self._constructor_initialized_fields = set(initial)
                self._constructor_assigned_fields = set(assigned_initial)
                self._constructor_explicit_fields = set(explicit_initial)
                self._safe_visit(branch)
                branch_states.append(set(self._constructor_initialized_fields))
                assigned_states.append(set(self._constructor_assigned_fields))
                explicit_states.append(set(self._constructor_explicit_fields))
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
            return
        for child in node.children:
            self._safe_visit(child)

    def _visit_IfStatement(self, node: ASTNode) -> None:
        condition = self._safe_visit(node.value)
        if not isinstance(self._node_type(condition), UnknownType) and self._node_type(condition) != BOOL:
            self._raise_error("If condition requires bool", node, TypeMismatchError)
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
        if node.value is not None:
            condition = self._safe_visit(node.value)
            if not isinstance(self._node_type(condition), UnknownType) and self._node_type(condition) != BOOL:
                self._raise_error("Loop condition requires bool", node, TypeMismatchError)
        self._loop_depth += 1
        self._visit_scoped_children(node.children)
        self._loop_depth -= 1

    def _visit_ForStatement(self, node: ASTNode) -> None:
        iterators = node.value if isinstance(node.value, list) else []
        iterable_index = len(iterators)
        iterable = node.children[iterable_index]
        iterable_node = self._safe_visit(iterable)
        iterable_type = self._node_type(iterable_node)
        bindings: tuple[SemanticType, ...]
        if isinstance(iterable_type, IteratorType):
            return_type = self._function_return_types[-1] if self._function_return_types else NONE
            if not (
                isinstance(return_type, ResultType)
                and isinstance(return_type.error, ClassType)
                and return_type.error.name == "PipelineError"
            ):
                self._raise_error(
                    "Iterator loops require a Result[..., PipelineError] return type", node, TypeMismatchError
                )
        if isinstance(iterable_type, RangeType):
            bindings = (iterable_type.element,)
        elif isinstance(iterable_type, IteratorType):
            bindings = (INT64, iterable_type.element) if len(iterators) == 2 else (iterable_type.element,)
        elif isinstance(iterable_type, MapType):
            self._raise_error("map iteration is not supported", iterable, TypeMismatchError)
        elif isinstance(iterable_type, TupleType):
            bindings = (iterable_type,)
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
        else:
            self._raise_error("Value is not iterable", iterable, TypeMismatchError)
        if len(iterators) not in {1, 2}:
            self._raise_error("for requires one or two bindings", node)
        if len(iterators) == 2 and len(bindings) != 2:
            self._raise_error("Indexed for requires key and value bindings", node, TypeMismatchError)
        previous_scope = self.current_scope
        self._enter_scope()
        self._loop_depth += 1
        for iterator, binding_type in zip(iterators, bindings if len(iterators) == 2 else (bindings[0],), strict=False):
            if iterator.value != "_":
                self.current_scope.define(
                    iterator.value, VariableSymbol(iterator.value, binding_type, is_mutable=True, is_initialized=True)
                )
                self._record_type(iterator, binding_type)
        for child in node.children[iterable_index + 1 :]:
            self._safe_visit(child)
        self._loop_depth -= 1
        self._leave_scope(previous_scope)

    def _visit_BreakStatement(self, node: ASTNode) -> None:
        if self._loop_depth == 0:
            self._raise_error("break outside loop", node)

    def _visit_AssertStatement(self, node: ASTNode) -> None:
        condition = self._safe_visit(node.children[0])
        condition_type = self._node_type(condition)
        if condition_type != BOOL:
            self._raise_error(f"assert requires bool condition, got {condition_type}", node, TypeMismatchError)

    def _visit_ContinueStatement(self, node: ASTNode) -> None:
        if self._loop_depth == 0:
            self._raise_error("continue outside loop", node)

    def _visit_ImportStatement(self, node: ASTNode) -> None:
        module_name = str(node.value)
        module = self.modules.get(module_name)
        if module is None:
            self._raise_error(f"Unknown module '{module_name}'", node)
        if node.children:
            for imported in node.children:
                name, alias = imported.value
                symbol = module.members.get(name)
                if symbol is None:
                    self._raise_error(f"Unknown symbol '{name}' in module '{module_name}'", imported)
                self.current_scope.define(alias, symbol)
        else:
            self.current_scope.define(module_name, module)
            self.current_scope.define(module_name.split(".")[0], module)

    def _visit_Decorator(self, node: ASTNode) -> None:
        self._safe_visit(node.value)
        if node.children:
            self._safe_visit(node.children[0])

    def _visit_ClassDeclaration(self, node: ASTNode) -> None:
        class_symbol = self.current_scope.lookup(node.value)
        if not isinstance(class_symbol, ClassSymbol):
            class_type = ClassType(node.value)
            class_symbol = ClassSymbol(node.value, class_type)
            self.current_scope.define(node.value, class_symbol)
        previous_scope = self.current_scope
        class_symbol.bases = tuple(node.metadata.get("bases", ()))
        class_symbol.is_abstract = bool(node.metadata.get("is_abstract", False))
        self._class_stack.append(class_symbol)
        self._enter_scope()
        self._push_type_parameters(class_symbol.type_parameters)
        for base_type in class_symbol.base_types:
            if not isinstance(base_type, GenericType) or any(
                isinstance(argument, TypeParameterType) for argument in base_type.arguments
            ):
                continue
            base_symbol = self.current_scope.lookup(base_type.base.name)
            if isinstance(base_symbol, ClassSymbol):
                self._validate_type_parameter_bounds(
                    base_symbol,
                    dict(zip(base_symbol.type_parameters, base_type.arguments, strict=True)),
                    node,
                )
        for name in class_symbol.type_parameters:
            self.current_scope.define(name, VariableSymbol(name, self._lookup_type_parameter(name)))
        self.current_scope.define(
            "self", VariableSymbol("self", class_symbol.type, is_mutable=True, is_initialized=True)
        )
        for member in node.children:
            if member.type == ASTType.CLASS_ATTRIBUTE:
                self._visit_ClassAttribute(member, class_symbol)
            elif member.type == ASTType.CLASS_METHOD:
                self._visit_ClassMethod(member, class_symbol)
        self._leave_scope(previous_scope)
        self._pop_type_parameters()
        self._class_stack.pop()
        self._record_type(node, class_symbol.type)

    def _visit_ProtocolDeclaration(self, node: ASTNode) -> None:
        protocol = self.current_scope.lookup(node.value.name)
        if not isinstance(protocol, ProtocolSymbol):
            self._raise_error(f"Protocol '{node.value.name}' already declared", node)
        self._protocol_self_type = TypeParameterType("Self")
        self._protocol_associated_types = tuple(
            member.value.name for member in node.children if member.type == ASTType.PROTOCOL_ASSOCIATED_TYPE
        )
        duplicate_names = set(self._protocol_associated_types) & set(node.value.type_parameters)
        if duplicate_names:
            self._raise_error(
                f"Protocol '{protocol.name}' associated type conflicts with type parameter "
                f"'{next(iter(duplicate_names))}'",
                node,
            )
        self._push_type_parameters(node.value.type_parameters)
        try:
            protocol.type_parameters = node.value.type_parameters
            protocol.type_parameter_bounds = node.value.type_parameter_bounds
            protocol.associated_types = self._protocol_associated_types
            for member in node.children:
                if member.type == ASTType.PROTOCOL_FIELD:
                    declaration = member.value
                    field_type = (
                        self._type_from_ast(declaration.declared_type)
                        if declaration.declared_type is not None
                        else self._annotation_type(declaration.attr_type, declaration.type_name)
                    )
                    self._validate_protocol_self_type(
                        protocol.name, "field", declaration.name, field_type, allow_direct_self=False, node=member
                    )
                    protocol.attributes[declaration.name] = VariableSymbol(
                        declaration.name, field_type, is_mutable=True
                    )
                elif member.type == ASTType.PROTOCOL_METHOD:
                    function = member.value.fn
                    parameters = tuple(
                        TypeParameterType("Self")
                        if parameter.name == "self"
                        else (
                            self._type_from_ast(parameter.declared_type)
                            if parameter.declared_type is not None
                            else self._annotation_type(parameter.value, parameter.type_name)
                        )
                        for parameter in function.params
                    )
                    returns = (
                        self._type_from_ast(function.return_type_node)
                        if function.return_type_node is not None
                        else self._annotation_type(function.return_type, function.return_type_name)
                    )
                    signature = FunctionType(
                        function.name,
                        parameters,
                        returns,
                        tuple(parameter.name for parameter in function.params),
                        tuple(parameter.default for parameter in function.params),
                    )
                    self._validate_protocol_method_self_types(protocol.name, function.name, signature, node=member)
                    protocol.methods[function.name] = FunctionSymbol(
                        function.name,
                        signature,
                        declaration=member,
                    )
        finally:
            self._pop_type_parameters()
            self._protocol_self_type = None
            self._protocol_associated_types = ()

    def _record_implicit_protocol_implementations(self, node: ASTNode, class_symbol: ClassSymbol) -> None:
        scope = self.current_scope.enclosing_scope or self.current_scope
        for protocol in scope.symbols.values():
            if not isinstance(protocol, ProtocolSymbol) or protocol.type_parameters:
                continue
            bindings: dict[str, SemanticType] = {}
            if protocol.associated_types:
                try:
                    self._infer_implemented_associated_types(protocol, class_symbol, node, bindings)
                except SemanticError:
                    continue
                if any(name not in bindings for name in protocol.associated_types):
                    continue
            try:
                self._validate_protocol_conformance(protocol.type, class_symbol.type, node, (), bindings)
            except SemanticError:
                continue
            implementation = (
                GenericType(protocol.type, (), tuple((name, bindings[name]) for name in protocol.associated_types))
                if protocol.associated_types
                else protocol.type
            )
            class_symbol.protocol_implementations.setdefault(protocol.name, implementation)

    def _infer_implemented_associated_types(
        self, protocol: ProtocolSymbol, class_symbol: ClassSymbol, node: ASTNode, bindings: dict[str, SemanticType]
    ) -> None:
        receiver_type = (
            GenericType(
                class_symbol.type,
                tuple(
                    self._lookup_type_parameter(name) or TypeParameterType(name)
                    for name in class_symbol.type_parameters
                ),
            )
            if class_symbol.type_parameters
            else class_symbol.type
        )
        for name, requirement in protocol.attributes.items():
            actual = self._class_member(class_symbol, name, "attributes")
            if actual is not None:
                owner = self._member_owner(class_symbol, name, "attributes")
                actual_type = self._substitute_type(
                    actual.type, self._base_type_bindings(class_symbol, owner, receiver_type)
                )
                self._infer_type_arguments(requirement.type, actual_type, bindings, node)
        for name, requirement in protocol.methods.items():
            actual = self._class_member(class_symbol, name, "methods")
            if actual is not None:
                owner = self._member_owner(class_symbol, name, "methods")
                actual_type = self._substitute_type(
                    actual.type, self._base_type_bindings(class_symbol, owner, receiver_type)
                )
                if actual.declaration is not None and actual.declaration.value.fn.params:
                    parameters = list(actual_type.parameters)
                    if actual.declaration.value.fn.params[0].name == "self":
                        parameters[0] = class_symbol.type
                    actual_type = FunctionType(
                        actual_type.name,
                        tuple(parameters),
                        actual_type.returns,
                        actual_type.parameter_names,
                        actual_type.defaults,
                    )
                self._infer_type_arguments(requirement.type, actual_type, bindings, node)

    def _class_member(self, class_symbol: ClassSymbol, name: str, kind: str):
        for owner_name in (class_symbol.name,) + class_symbol.mro[1:]:
            owner = self.current_scope.lookup(owner_name)
            if isinstance(owner, ClassSymbol) and name in getattr(owner, kind):
                return getattr(owner, kind)[name]
        return None

    def _member_owner(self, class_symbol: ClassSymbol, name: str, kind: str) -> str:
        for owner_name in (class_symbol.name,) + class_symbol.mro[1:]:
            owner = self.current_scope.lookup(owner_name)
            if isinstance(owner, ClassSymbol) and name in getattr(owner, kind):
                return owner_name
        return class_symbol.name

    def _visit_ClassAttribute(self, node: ASTNode, class_symbol: ClassSymbol) -> None:
        """Analyze and register a class attribute."""
        declaration = node.value
        attr_type = (
            self._type_from_ast(declaration.declared_type)
            if declaration.declared_type is not None
            else self._annotation_type(declaration.attr_type, declaration.type_name)
        )
        if declaration.type_name and declaration.declared_type is None:
            attr_type = self._validate_named_type(declaration.type_name, node)
        value = self._safe_visit(node.children[0]) if node.children else None
        synthetic_none = value is not None and value.type == ASTType.NONE_LITERAL and value.token is None
        value_type = self._node_type(value) if value is not None else NONE
        expected_type = attr_type.inner if isinstance(attr_type, OptionType) and not synthetic_none else attr_type
        if value is not None and not synthetic_none and not self._is_assignable(expected_type, value_type, node):
            self._raise_error(f"Cannot assign {self._node_type(value)} to {attr_type}", node, TypeMismatchError)
        inherited = next(
            (
                self.current_scope.lookup(base_name).attributes[declaration.name]
                for base_name in class_symbol.mro[1:]
                if isinstance(self.current_scope.lookup(base_name), ClassSymbol)
                and declaration.name in self.current_scope.lookup(base_name).attributes
            ),
            None,
        )
        if inherited is not None and inherited.type != attr_type:
            self._raise_error(f"Class field '{declaration.name}' changes inherited field type", node)
        class_symbol.attributes[declaration.name] = VariableSymbol(
            declaration.name,
            attr_type,
            value=value.value if value is not None else None,
            is_mutable=not declaration.is_const,
            is_initialized=value is not None and not synthetic_none,
        )
        self._record_type(node, attr_type)

    def _visit_ClassMethod(self, node: ASTNode, class_symbol: ClassSymbol) -> None:
        """Analyze and register a class method."""
        function = node.value.fn
        if function.name == "new" and node.value.is_static:
            self._raise_error("Constructor 'new' cannot be static", node)
        method_parameters = self._type_parameter_names(function.type_parameters, node)
        self._push_type_parameters(tuple(class_symbol.type_parameters) + method_parameters)
        class_self_type = (
            GenericType(
                class_symbol.type,
                tuple(
                    self._lookup_type_parameter(name) or TypeParameterType(name)
                    for name in class_symbol.type_parameters
                ),
            )
            if class_symbol.type_parameters
            else class_symbol.type
        )
        parameters = tuple(
            class_self_type
            if param.name == "self" or param.type_name == "Self"
            else self._type_from_ast(param.declared_type)
            if param.declared_type is not None
            else self._annotation_type(param.value, param.type_name)
            for param in function.params
        )
        returns = (
            self._type_from_ast(function.return_type_node)
            if function.return_type_node is not None
            else self._annotation_type(function.return_type, function.return_type_name)
        )
        if function.name == "new":
            if (
                function.return_type_node is None
                and function.return_type_name is None
                or function.return_type_name == "Self"
            ):
                returns = class_self_type
            elif returns != class_self_type:
                self._raise_error("Constructor 'new' must return its class type", node)
        if function.name == "new":
            parameters_by_name = {
                param.name: parameter_type for param, parameter_type in zip(function.params, parameters, strict=True)
            }
            for field_name, field in class_symbol.attributes.items():
                if isinstance(field.type, OptionType) or field.is_initialized:
                    continue
                parameter_type = parameters_by_name.get(field_name)
                if parameter_type is None:
                    self._raise_error(f"Constructor 'new' requires parameter '{field_name}'", node)
                if parameter_type != field.type:
                    self._raise_error(
                        f"Constructor parameter '{field_name}' expects {field.type}, got {parameter_type}",
                        node,
                        TypeMismatchError,
                    )
            if any(self._contains_unknown(parameter_type) for parameter_type in parameters):
                self._raise_error("Constructor 'new' has an unknown parameter type", node)
        symbol = FunctionSymbol(
            function.name,
            FunctionType(
                function.name,
                parameters,
                returns,
                tuple(param.name for param in function.params),
                tuple(param.default for param in function.params),
            ),
            declaration=node,
            is_static=node.value.is_static,
            is_abstract=node.value.is_abstract,
            type_parameters=method_parameters,
            type_parameter_bounds=function.type_parameter_bounds,
        )
        self._validate_type_parameter_bound_names(symbol, node)
        if node.value.is_abstract_stub and not class_symbol.is_abstract:
            self._raise_error("Bodyless methods are only valid in abstract classes", node)
        if symbol.is_abstract:
            if symbol.is_static:
                self._raise_error("Abstract methods cannot be static", node)
            if function.name == "new":
                self._raise_error("Constructor 'new' cannot be abstract", node)
        inherited_method = None
        for base_name in class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases:
            base = self.current_scope.lookup(base_name)
            inherited = base.methods.get(function.name) if isinstance(base, ClassSymbol) else None
            if inherited is not None:
                inherited_method = inherited
                if inherited.is_static != symbol.is_static:
                    self._raise_error(f"Override '{function.name}' changes static dispatch", node)
                inherited_signature = self._substitute_type(
                    inherited.type, self._base_type_bindings(class_symbol, base_name)
                )
                inherited_parameters = (
                    inherited_signature.parameters if inherited.is_static else inherited_signature.parameters[1:]
                )
                overriding_parameters = symbol.type.parameters if symbol.is_static else symbol.type.parameters[1:]
                if function.name != "new" and (
                    len(inherited.type_parameters) != len(symbol.type_parameters)
                    or inherited.type_parameter_bounds != symbol.type_parameter_bounds
                    or inherited_parameters != overriding_parameters
                    or inherited_signature.returns != symbol.type.returns
                    or inherited_signature.parameter_names[1 if not inherited.is_static else 0 :]
                    != symbol.type.parameter_names[1 if not symbol.is_static else 0 :]
                ):
                    self._raise_error(f"Override '{function.name}' has incompatible signature", node)
        if function.name != "new" and node.value.is_override != (inherited_method is not None):
            expected = "requires" if inherited_method is not None else "is only valid"
            self._raise_error(f"'override' {expected} an inherited method", node)
        class_symbol.methods[function.name] = symbol
        method_node = ASTNode(
            type=ASTType.FUNCTION_DECLARATION, value=function, children=node.children, token=node.token
        )
        if not symbol.is_abstract:
            self._visit_function_body(method_node)
        self._pop_type_parameters()

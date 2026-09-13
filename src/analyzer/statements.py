"""Semantic visitors for declarations, functions, and control flow."""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, VariableSymbol
from src.analyzer.types import (
    BOOL,
    ClassType,
    INT8,
    INT32,
    INT64,
    FLOAT32,
    FLOAT64,
    NONE,
    STRING,
    OptionType,
    ResultType,
    FunctionType,
    CollectionType,
    MapType,
    RangeType,
    TupleType,
    SemanticType,
    UnknownType,
    can_assign,
)
from src.analyzer.schema import TypeMismatchError
from src.lexer.token import TokenAnnotationTypes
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
        name = node.value.name
        if self.current_scope.contains_local(name):
            self._raise_error(f"Variable '{name}' already declared in this scope", node)

        value_node = node.children[0] if node.children else ASTNode(type=ASTType.NONE_LITERAL, token=node.token)
        value = self._safe_visit(value_node)
        node.children[0] = value
        value_type = self._node_type(value)
        declared = self._declared_type(node.value)
        if node.value.type_name and node.value.declared_type is None:
            declared = self._validate_named_type(node.value.type_name, node)
        if declared.name == "callable" and isinstance(value_type, FunctionType):
            declared = value_type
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

        if node.value.declared_type is not None and self._contains_unknown(declared):
            self._raise_error(f"Unknown type in declaration '{name}'", node)
        if isinstance(declared, OptionType) and value.type == ASTType.NONE_LITERAL:
            self._record_type(value, declared)
        if isinstance(declared, ResultType) and value.type == ASTType.CALL_EXPRESSION:
            if value.value == "Ok":
                self._record_type(value, declared)
            elif value.value == "Err":
                self._record_type(value, declared)
        if (
            node.value.declared_type is None
            and self._contains_unknown(value_type)
            and value.type != ASTType.NONE_LITERAL
            and id(value) not in self._error_nodes
        ):
            self._raise_error("Inferred value has no concrete type (Unknown)", node)

        constant_narrowing = False
        if declared in INTEGER_LIMITS and value_type in {INT8, INT32, INT64}:
            number = self._constant_integer(value)
            if number is not None:
                constant_narrowing = True
        if not can_assign(declared, value_type) and not constant_narrowing:
            self._raise_error(f"Cannot assign {value_type} to {declared}", node, TypeMismatchError)
        self._validate_literal_range(declared, value, node)
        self.current_scope.define(
            name,
            VariableSymbol(
                name=name,
                type=declared,
                value=value.value,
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

    def _display_value(self, node: ASTNode, value: int | float) -> str:
        if node.type in {ASTType.INTEGER_LITERAL, ASTType.FLOAT_LITERAL}:
            return str(node.value)
        return str(value)

    def _constant_integer(self, node: ASTNode) -> int | None:
        if node.type == ASTType.INTEGER_LITERAL:
            return int(str(node.value).replace("_", ""), 0)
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
            return left * right
        if operator in {"/", "//"}:
            if right == 0:
                self._raise_error("Division by zero", node)
            return left // right
        return None

    def _constant_float(self, node: ASTNode) -> float | None:
        if node.type in {ASTType.INTEGER_LITERAL, ASTType.FLOAT_LITERAL}:
            try:
                return float(str(node.value).replace("_", ""))
            except ValueError:
                return None
        return None

    def _visit_FunctionDeclaration(self, node: ASTNode) -> None:
        self._visit_function_body(node)

    def _visit_MainDeclaration(self, node: ASTNode) -> None:
        self._visit_function_body(node)

    def _visit_function_body(self, node: ASTNode) -> None:
        previous_scope = self.current_scope
        self._enter_scope()
        return_type = (
            self._type_from_ast(node.value.return_type_node)
            if node.value.return_type_node is not None
            else self._annotation_type(node.value.return_type, node.value.return_type_name)
        )
        if node.value.return_type_name and node.value.return_type_node is None:
            return_type = self._validate_named_type(node.value.return_type_name, node)
        self._function_return_types.append(return_type)
        for param in node.value.params:
            parameter_type = (
                self._type_from_ast(param.declared_type)
                if param.declared_type is not None
                else self._annotation_type(param.value, param.type_name)
            )
            if param.type_name and param.declared_type is None:
                parameter_type = self._validate_named_type(param.type_name, node)
            if param.name == "self" and self._class_stack:
                parameter_type = self._class_stack[-1].type
            if self.current_scope.contains_local(param.name):
                self._raise_error(f"Parameter '{param.name}' already declared", node)
            self.current_scope.define(
                param.name,
                VariableSymbol(param.name, parameter_type, is_mutable=True, is_initialized=True),
            )
        for child in node.children:
            self._safe_visit(child)
        if return_type != NONE and not self._block_guarantees_return(node.children):
            self._raise_error(f"Function '{node.value.name}' must return {return_type} on all paths", node)
        self._function_return_types.pop()
        self._leave_scope(previous_scope)

    def _block_guarantees_return(self, nodes: list[ASTNode]) -> bool:
        return any(self._statement_guarantees_return(node) for node in nodes)

    def _statement_guarantees_return(self, node: ASTNode) -> bool:
        if node.type == ASTType.RETURN_STATEMENT:
            return True
        if node.type != ASTType.CONDITIONAL_STATEMENT:
            if node.type == ASTType.LOOP_STATEMENT and node.value is None:
                return self._block_guarantees_return(node.children)
            return False
        branches = node.children
        if not branches or branches[-1].type != ASTType.ELSE_STATEMENT:
            return False
        return all(self._block_guarantees_return(branch.children) for branch in branches)

    def _visit_ReturnStatement(self, node: ASTNode) -> None:
        if not self._function_return_types:
            self._raise_error("Return outside function", node)
        expected = self._function_return_types[-1]
        actual = NONE
        if node.children:
            value = self._safe_visit(node.children[0])
            actual = self._node_type(value)
        if not can_assign(expected, actual):
            self._raise_error(f"Cannot return {actual} from function returning {expected}", node, TypeMismatchError)
        self._record_type(node, actual)

    def _visit_ConditionalStatement(self, node: ASTNode) -> None:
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
        if isinstance(iterable_type, RangeType):
            bindings = (iterable_type.element,)
        elif isinstance(iterable_type, MapType):
            bindings = (iterable_type.key, iterable_type.value)
        elif isinstance(iterable_type, TupleType):
            bindings = (iterable_type,)
        elif isinstance(iterable_type, CollectionType):
            bindings = (iterable_type.element,)
        elif iterable_type == STRING:
            bindings = (STRING,)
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
        self._class_stack.append(class_symbol)
        self._enter_scope()
        self.current_scope.define(
            "self", VariableSymbol("self", class_symbol.type, is_mutable=True, is_initialized=True)
        )
        for member in node.children:
            if member.type == ASTType.CLASS_ATTRIBUTE:
                self._visit_ClassAttribute(member, class_symbol)
            elif member.type == ASTType.CLASS_METHOD:
                self._visit_ClassMethod(member, class_symbol)
        self._leave_scope(previous_scope)
        self._class_stack.pop()
        self._record_type(node, class_symbol.type)

    def _visit_ClassAttribute(self, node: ASTNode, class_symbol: ClassSymbol) -> None:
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
        if value is not None and not synthetic_none and not can_assign(attr_type, self._node_type(value)):
            self._raise_error(f"Cannot assign {self._node_type(value)} to {attr_type}", node, TypeMismatchError)
        class_symbol.attributes[declaration.name] = VariableSymbol(
            declaration.name,
            attr_type,
            value=value.value if value is not None else None,
            is_mutable=not declaration.is_const,
            is_initialized=value is not None and not synthetic_none,
        )
        self._record_type(node, attr_type)

    def _visit_ClassMethod(self, node: ASTNode, class_symbol: ClassSymbol) -> None:
        function = node.value.fn
        parameters = tuple(
            self._type_from_ast(param.declared_type)
            if param.declared_type is not None
            else self._annotation_type(param.value, param.type_name)
            for param in function.params
        )
        returns = (
            self._type_from_ast(function.return_type_node)
            if function.return_type_node is not None
            else self._annotation_type(function.return_type, function.return_type_name)
        )
        symbol = FunctionSymbol(
            function.name,
            FunctionType(function.name, parameters, returns),
            declaration=node,
            is_static=node.value.is_static,
        )
        inherited_method = None
        for base_name in class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases:
            base = self.current_scope.lookup(base_name)
            inherited = base.methods.get(function.name) if isinstance(base, ClassSymbol) else None
            if inherited is not None:
                inherited_method = inherited
                if inherited.type.parameters != symbol.type.parameters or inherited.type.returns != symbol.type.returns:
                    self._raise_error(f"Override '{function.name}' has incompatible signature", node)
        if node.value.is_override != (inherited_method is not None):
            expected = "requires" if inherited_method is not None else "is only valid"
            self._raise_error(f"'override' {expected} an inherited method", node)
        class_symbol.methods[function.name] = symbol
        method_node = ASTNode(
            type=ASTType.FUNCTION_DECLARATION, value=function, children=node.children, token=node.token
        )
        self._visit_function_body(method_node)

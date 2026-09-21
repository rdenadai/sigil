"""Semantic visitors for callable expressions."""

from __future__ import annotations

from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, VariableSymbol
from src.analyzer.types import (
    CALLABLE,
    INT32,
    NONE,
    FunctionType,
    GenericType,
    OptionType,
    PrimitiveType,
    ResultType,
    SemanticType,
    UnknownType,
    can_assign,
)
from src.parser.schema import ASTNode, ASTType


class CallableAnalyzerMixin:
    """Analyze calls, constructors, and super dispatch."""

    def _nested_result_context(self, semantic_type: SemanticType | None) -> ResultType | None:
        if isinstance(semantic_type, ResultType):
            return semantic_type
        if isinstance(semantic_type, OptionType):
            return self._nested_result_context(semantic_type.inner)
        return None

    def _visit_CallExpression(self, node: ASTNode) -> ASTNode:
        """Analyze a call expression and bind its arguments."""
        if node.value == "super":
            if not self._class_stack or len(self._class_stack[-1].mro) < 2:
                self._raise_error("super is only valid in a derived constructor", node)
            if not self._function_return_types or self._current_function_name != "new":
                self._raise_error("super is only valid in a constructor", node)
            parent = self.current_scope.lookup(self._class_stack[-1].mro[1])
            constructor = parent.methods.get("new") if isinstance(parent, ClassSymbol) else None
            if constructor is None and len(self._class_stack[-1].bases) == 1:
                self._raise_error("Parent class has no constructor", node)
            if len(self._class_stack[-1].bases) > 1:
                self._check_super_pool(node)
            elif constructor is not None:
                signature = self._substitute_type(
                    constructor.type, self._base_type_bindings(self._class_stack[-1], self._class_stack[-1].bases[0])
                )
                self._check_call(node, signature, bound=False)
            self._record_type(node, NONE)
            return node
        symbol = self.current_scope.lookup(str(node.value))
        if isinstance(symbol, ClassSymbol):
            if symbol.is_abstract:
                self._raise_error(f"Cannot construct abstract class '{symbol.name}'", node)
            constructor = symbol.methods.get("new")
            if constructor is not None:
                signature = self._specialize_class_call(node, constructor.type, symbol)
                self._bind_call_arguments(node, signature, bound=True)
            elif node.children:
                self._raise_error(f"Constructor '{node.value}' expects 0 arguments, got {len(node.children)}", node)
            elif any(
                field.value is None and not isinstance(field.type, OptionType) for field in symbol.attributes.values()
            ):
                self._raise_error(f"Class '{node.value}' has required fields but no constructor", node)
            elif symbol.type_parameters:
                signature = self._specialize_class_call(node, FunctionType("new"), symbol)
                self._bind_call_arguments(node, signature, bound=True)
            arguments = tuple(node.metadata.get("resolved_type_arguments", ()))
            self._record_type(node, GenericType(symbol.type, arguments) if arguments else symbol.type)
            return node
        if symbol is None or not isinstance(symbol, (FunctionSymbol, VariableSymbol)):
            self._raise_error(f"Unknown callable '{node.value}'", node)
        if isinstance(symbol, FunctionSymbol) and isinstance(symbol.declaration, ASTNode):
            if symbol.declaration.metadata.get("local_function"):
                node.metadata["local_function"] = True
            node.metadata["function_declaration_id"] = id(symbol.declaration)
        if isinstance(symbol, VariableSymbol) and isinstance(symbol.type, PrimitiveType) and symbol.type == CALLABLE:
            self._raise_error(f"Callable '{node.value}' is missing a signature", node, TypeMismatchError)
        signature = symbol.type if isinstance(symbol.type, FunctionType) else symbol.signature
        if not isinstance(signature, FunctionType):
            self._raise_error(f"'{node.value}' is not callable", node)
        expected_result = self._nested_result_context(self._expected_expression_type)
        if isinstance(symbol, FunctionSymbol) and symbol.is_builtin:
            argument_nodes = [
                argument.children[0] if argument.type == ASTType.NAMED_ARGUMENT else argument
                for argument in node.children
            ]
            if node.value in {"Ok", "Err"} and isinstance(expected_result, ResultType):
                expected_payload = expected_result.success if node.value == "Ok" else expected_result.error
                previous_expected = self._expected_expression_type
                self._expected_expression_type = expected_payload
                try:
                    arguments = [self._safe_visit(argument) for argument in argument_nodes]
                finally:
                    self._expected_expression_type = previous_expected
            else:
                arguments = [self._safe_visit(argument) for argument in argument_nodes]
        else:
            arguments = self._visit_call_arguments(node, signature)
        if node.value in {"Ok", "Err"} and len(arguments) != 1:
            self._raise_error(f"{node.value} expects one argument", node)
        if node.value in {"print", "min", "max", "abs", "len", "range"}:
            expected = {"print": 1, "min": 2, "max": 2, "abs": 1, "len": 1, "range": -1}[node.value]
            if expected != -1 and len(arguments) != expected:
                self._raise_error(f"{node.value} expects {expected} argument(s), got {len(arguments)}", node)
            if node.value == "range" and len(arguments) not in {1, 2, 3}:
                self._raise_error(f"range expects 1, 2, or 3 arguments, got {len(arguments)}", node)
            self._validate_builtin_arguments(node, arguments)
        if not (isinstance(symbol, FunctionSymbol) and symbol.is_builtin):
            signature = self._specialize_call(node, signature, symbol)
            self._bind_call_arguments(node, signature)
        if node.value in {"Ok", "Err"} and arguments and isinstance(expected_result, ResultType):
            result_type = expected_result
            expected_payload = result_type.success if node.value == "Ok" else result_type.error
            actual_payload = self._node_type(arguments[0])
            if not self._is_assignable(expected_payload, actual_payload, arguments[0]):
                self._raise_error(
                    f"{node.value} payload {actual_payload} is not assignable to {expected_payload}",
                    arguments[0],
                    TypeMismatchError,
                )
        elif node.value == "Ok" and arguments:
            result_type = ResultType(self._node_type(arguments[0]), UnknownType("unknown Result error"))
        elif node.value == "Err" and arguments:
            result_type = ResultType(UnknownType("unknown Result value"), self._node_type(arguments[0]))
        elif node.value in {"abs", "min", "max"} and arguments:
            result_type = self._node_type(arguments[0])
        elif node.value == "len":
            result_type = INT32
        elif node.value == "range" and arguments:
            from src.analyzer.types import RangeType

            result_type = RangeType(self._node_type(arguments[0]))
        else:
            result_type = signature.returns
        self._record_type(node, result_type)
        return node

    def _check_super_pool(self, node: ASTNode) -> None:
        """Validate named values against every constructor in the concrete MRO."""
        current = self._class_stack[-1]
        if any(argument.type != ASTType.NAMED_ARGUMENT for argument in node.children):
            self._raise_error("Multiple-inheritance super requires named arguments", node)
        names: dict[str, SemanticType] = {}
        required: set[str] = set()
        for base_name in current.mro[1:]:
            base = self.current_scope.lookup(base_name)
            constructor = base.methods.get("new") if isinstance(base, ClassSymbol) else None
            if constructor is None:
                continue
            declaration = constructor.declaration.value.fn
            parameters = (
                declaration.params[1:]
                if declaration.params and declaration.params[0].name == "self"
                else declaration.params
            )
            expected_types = (
                constructor.type.parameters[1:] if parameters is not declaration.params else constructor.type.parameters
            )
            expected_types = tuple(
                self._substitute_type(expected, self._base_type_bindings(current, base_name))
                for expected in expected_types
            )
            for parameter, expected in zip(parameters, expected_types, strict=True):
                if parameter.name in names:
                    self._raise_error(f"Constructor parameter '{parameter.name}' collides in MRO", node)
                names[parameter.name] = expected
                if parameter.default is None:
                    required.add(parameter.name)
        bound: list[ASTNode] = []
        seen: set[str] = set()
        for argument in node.children:
            name = str(argument.value)
            if name not in names:
                self._raise_error(f"Unknown super argument '{name}'", argument)
            if name in seen:
                self._raise_error(f"Argument '{name}' was provided more than once", argument)
            seen.add(name)
            value = self._safe_visit(argument.children[0])
            if not can_assign(names[name], self._node_type(value)):
                self._raise_error(f"Super argument '{name}' type mismatch", value, TypeMismatchError)
            bound.append(value)
        missing = [name for name in required if name not in seen]
        if missing:
            self._raise_error(f"Missing required super argument '{missing[0]}'", node)
        node.metadata["bound_arguments"] = bound
        node.metadata["bound_argument_names"] = tuple(argument.value for argument in node.children)
        node.metadata["bound_argument_types"] = tuple(names[name] for name in node.metadata["bound_argument_names"])


__all__ = ["CallableAnalyzerMixin"]

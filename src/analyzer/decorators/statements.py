"""Semantic validation for decorated declarations."""

from dataclasses import replace

from src.analyzer.base import AnalyzerBase
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol
from src.analyzer.types import (
    ArrayType,
    ClassValueType,
    ClassType,
    CollectionType,
    EnumType,
    FunctionType,
    GenericType,
    IteratorType,
    TaskType,
    MapType,
    MatrixType,
    OptionType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
    WorkerHandleType,
)
from src.parser.schema import ASTNode, ASTType


class DecoratorAnalyzerMixin:
    _in_finally: bool

    def _type_from_ast(self, node: ASTNode) -> SemanticType:
        type_name = node.value.name if hasattr(node.value, "name") else str(node.value)
        if node.type == ASTType.IDENTIFIER and type_name.lower() == "classvalue":
            self._raise_error("ClassValue requires a class type argument", node, code="E0372")
        if node.type == ASTType.GENERIC_TYPE and type_name.lower() == "classvalue":
            if len(node.children) != 1:
                self._raise_error("ClassValue expects one class type argument", node, code="E0372")
            instance_type = AnalyzerBase._type_from_ast(self, node.children[0])
            if isinstance(instance_type, TypeParameterType):
                return ClassValueType(instance_type)
            class_type = instance_type.base if isinstance(instance_type, GenericType) else instance_type
            if not isinstance(class_type, ClassType):
                self._raise_error("ClassValue expects a class type", node, code="E0372")
            return ClassValueType(instance_type)
        return super()._type_from_ast(node)

    def _visit_Decorator(self, node: ASTNode) -> None:
        wrappers: list[ASTNode] = []
        target = node
        while target.type == ASTType.DECORATOR:
            wrappers.append(target)
            target = target.children[0]

        local_function = target.type == ASTType.FUNCTION_DECLARATION and bool(self._function_return_types)
        if target.type == ASTType.FUNCTION_DECLARATION:
            target_symbol = self.current_scope.lookup(target.value.name)
            if target_symbol is None and local_function:
                self._register_local_function(target)
                if target.value.type_parameters:
                    self._local_generic_functions[id(target)] = node  # type: ignore[attr-defined]
                target_symbol = self.current_scope.lookup(target.value.name)
            if not isinstance(target_symbol, FunctionSymbol):
                self._raise_error(f"Decorated function '{target.value.name}' is not declared", target, code="E0361")
            original = target.metadata.get("predecorated_signature")
            if isinstance(original, FunctionType):
                target_symbol.type = original
                target_symbol.signature = original
            target_type = target_symbol.type
        elif target.type == ASTType.CLASS_DECLARATION:
            if self._function_return_types:
                self._raise_error("Class decorators are only supported at module scope", target, code="E0371")
            target_symbol = self.current_scope.lookup(str(target.value))
            if not isinstance(target_symbol, ClassSymbol):
                self._raise_error(f"Decorated class '{target.value}' is not declared", target, code="E0361")
            instance_type = (
                GenericType(
                    target_symbol.type,
                    tuple(TypeParameterType(name) for name in target_symbol.type_parameters),
                )
                if target_symbol.type_parameters
                else target_symbol.type
            )
            target_type = ClassValueType(instance_type)
        else:
            self._raise_error("Decorators may only precede function or class declarations", node, code="E0371")

        expected_decorator = FunctionType("decorator", (target_type,), target_type)
        decorator_types = [self._visit_decorator_expression(wrapper.value, expected_decorator) for wrapper in wrappers]
        if local_function:
            previous_finally = self._in_finally
            self._in_finally = False
            try:
                self._visit_function_body(target)
            finally:
                self._in_finally = previous_finally
        else:
            self._safe_visit(target)

        if target.type == ASTType.FUNCTION_DECLARATION:
            symbol = self.current_scope.lookup(target.value.name)
            if not isinstance(symbol, FunctionSymbol):
                self._raise_error(f"Decorated function '{target.value.name}' is not declared", target, code="E0361")
            target_type = symbol.type
            target.metadata["original_signature"] = target_type
        elif target.type == ASTType.CLASS_DECLARATION:
            symbol = self.current_scope.lookup(str(target.value))
            if not isinstance(symbol, ClassSymbol):
                self._raise_error(f"Decorated class '{target.value}' is not declared", target, code="E0361")
        else:
            self._raise_error("Decorators may only precede function or class declarations", node, code="E0371")

        for wrapper, decorator_type in reversed(tuple(zip(wrappers, decorator_types, strict=True))):
            if not isinstance(decorator_type, FunctionType) or len(decorator_type.parameters) != 1:
                self._raise_error("Decorator must be a unary callable", wrapper.value, TypeMismatchError, code="E0384")
            self._check_effects(decorator_type.effects, wrapper.value)
            bindings: dict[str, str] = {}
            compatible = self._same_decorated_signature(
                decorator_type.parameters[0], target_type, bindings, is_target=True
            ) and self._same_decorated_signature(decorator_type.returns, target_type, bindings, is_target=True)
            if not compatible:
                kind = "class" if isinstance(target_type, ClassValueType) else "function"
                self._raise_error(
                    f"{kind.capitalize()} decorator must accept and return the same {kind} value type",
                    wrapper.value,
                    TypeMismatchError,
                    code="E0384",
                )
            if isinstance(target_type, FunctionType) and isinstance(decorator_type.returns, FunctionType):
                if decorator_type.parameters[0].pure and not target_type.pure:  # type: ignore[attr-defined]
                    self._request_pure_target(target, wrapper, innermost=wrapper is wrappers[-1])  # type: ignore[attr-defined]
                undeclared = target_type.effects - {"Blocking"} - decorator_type.parameters[0].effects  # type: ignore[attr-defined]
                if undeclared:
                    effect = min(undeclared)
                    self._raise_error(  # type: ignore[attr-defined]
                        f"The decorator does not declare that it takes a function with the effect '{effect}'",
                        wrapper.value,
                        TypeMismatchError,
                        code="E0384",
                        help=f"Add `& {{{effect}}}` to the type of its parameter, and to its result unless it handles the effect",
                    )
                # A decorator that does not declare that it takes a blocking function cannot hide that this one blocks.
                hidden = (target_type.effects & {"Blocking"}) - decorator_type.parameters[0].effects  # type: ignore[attr-defined]
                target_type = replace(
                    target_type, effects=decorator_type.returns.effects | hidden, pure=decorator_type.returns.pure
                )
                symbol.type = target_type
                symbol.signature = target_type
        for wrapper in wrappers:
            self._record_type(wrapper, target_type)

    def _visit_decorator_expression(self, expression: ASTNode, expected: FunctionType):
        if expression.type == ASTType.IDENTIFIER:
            symbol = self.current_scope.lookup(str(expression.value))
            if isinstance(symbol, FunctionSymbol) and symbol.type_parameters:
                bindings: dict[str, SemanticType] = {}
                self._infer_type_arguments(symbol.type, expected, bindings, expression)
                missing = [name for name in symbol.type_parameters if name not in bindings]
                if missing:
                    self._raise_error(
                        f"Could not infer decorator type parameter '{missing[0]}'", expression, code="E0373"
                    )
                self._validate_type_parameter_bounds(symbol, bindings, expression)
                resolved = tuple(bindings[name] for name in symbol.type_parameters)
                specialized = self._substitute_type(symbol.type, bindings)
                expression.metadata["resolved_type_arguments"] = resolved
                expression.metadata["specialized_signature"] = specialized
                expression.metadata["resolved_symbol"] = symbol
                if symbol.codegen_name is not None:
                    expression.metadata["codegen_name"] = symbol.codegen_name
                return self._record_type(expression, specialized)

        previous_expected = getattr(self, "_expected_expression_type", None)
        setattr(self, "_expected_expression_type", expected)
        try:
            visited = self._safe_visit(expression)
        finally:
            setattr(self, "_expected_expression_type", previous_expected)
        return self._node_type(visited)

    @staticmethod
    def _same_decorated_signature(actual, expected, bindings: dict[str, str], *, is_target: bool = False) -> bool:
        """Compare a type of the decorator with the target. The effects of the target itself have their own checks."""
        if isinstance(actual, TypeParameterType) and isinstance(expected, TypeParameterType):
            return bindings.setdefault(actual.name, expected.name) == expected.name
        if type(actual) is not type(expected):
            return actual == expected
        if isinstance(actual, FunctionType) and isinstance(expected, FunctionType):
            # Callable annotations model positional types; the original
            # declaration remains public and retains its names and defaults.
            return (
                (is_target or (actual.effects, actual.pure) == (expected.effects, expected.pure))
                and len(actual.parameters) == len(expected.parameters)
                and all(
                    DecoratorAnalyzerMixin._same_decorated_signature(actual_parameter, expected_parameter, bindings)
                    for actual_parameter, expected_parameter in zip(actual.parameters, expected.parameters, strict=True)
                )
                and DecoratorAnalyzerMixin._same_decorated_signature(actual.returns, expected.returns, bindings)
            )
        if isinstance(actual, ClassValueType) and isinstance(expected, ClassValueType):
            return DecoratorAnalyzerMixin._same_decorated_signature(actual.instance, expected.instance, bindings)
        if isinstance(actual, GenericType) and isinstance(expected, GenericType):
            return (
                actual.base == expected.base
                and len(actual.arguments) == len(expected.arguments)
                and all(
                    DecoratorAnalyzerMixin._same_decorated_signature(left, right, bindings)
                    for left, right in zip(actual.arguments, expected.arguments, strict=True)
                )
            )
        fields = {
            ArrayType: ("element", "length"),
            CollectionType: ("element",),
            EnumType: ("name", "arguments"),
            IteratorType: ("element",),
            TaskType: ("result",),
            WorkerHandleType: ("element",),
            MatrixType: ("element",),
            MapType: ("key", "value"),
            OptionType: ("inner",),
            ResultType: ("success", "error"),
            TupleType: ("elements", "variadic"),
            UnionType: ("members",),
        }
        for type_class, attributes in fields.items():
            if isinstance(actual, type_class):
                for attribute in attributes:
                    left = getattr(actual, attribute)
                    right = getattr(expected, attribute)
                    if isinstance(left, tuple):
                        if len(left) != len(right) or not all(
                            DecoratorAnalyzerMixin._same_decorated_signature(item, other, bindings)
                            for item, other in zip(left, right, strict=True)
                        ):
                            return False
                    elif isinstance(left, SemanticType):
                        if not DecoratorAnalyzerMixin._same_decorated_signature(left, right, bindings):
                            return False
                    elif left != right:
                        return False
                return True
        return actual == expected

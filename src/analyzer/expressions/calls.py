"""The arguments of a call: which parameter takes each one, and with which type."""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.conversions import stores_elements, stores_key
from src.analyzer.matrix.methods import MATRIX_LENGTH_HELP
from src.analyzer.schema import TypeMismatchError
from src.analyzer.place_help import place_help
from src.analyzer.symbols import FunctionSymbol, VariableSymbol
from src.analyzer.open_types import is_open
from src.analyzer.types import (
    BYTE,
    INT8,
    FLOAT32,
    FLOAT64,
    ArrayType,
    COMPLEX,
    INT32,
    INT64,
    STRING,
    CollectionType,
    FunctionType,
    JunctionType,
    MapType,
    MatrixType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnknownType,
    is_printable,
)
from src.parser.schema import ASTNode, ASTType

NUMERIC_TYPES = {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}


class CallArgumentAnalyzerMixin(AnalyzerBase):
    """Checks the arguments of functions and built-ins."""

    def _visit_NamedArgument(self, node: ASTNode) -> ASTNode:
        """Analyze and record the type of a named argument."""
        value = self._safe_visit(node.children[0])
        self._record_type(node, self._value_type(value))
        return node

    def _check_call(
        self,
        node: ASTNode,
        signature: FunctionType,
        *,
        bound: bool = True,
        require_named: bool = False,
    ) -> None:
        """Validate a call against its function signature."""
        self._bind_call_arguments(node, signature, bound=bound, require_named=require_named)

    def _call_argument_needs_visit(self, node: ASTNode, expected: SemanticType | None) -> bool:
        if node.type == ASTType.JUNCTION_LITERAL or id(node) not in self.node_types:
            return True
        if node.type != ASTType.CALL_EXPRESSION or node.value not in {"Ok", "Err"}:
            return False
        symbol = node.metadata.get("resolved_symbol")
        if not isinstance(symbol, FunctionSymbol) or not symbol.is_builtin:
            return False
        # Result constructors need the expected type of the inactive variant, too.
        result_context = self._nested_result_context(expected)
        return result_context is not None and self._node_type(node) != result_context

    def _bind_call_arguments(
        self,
        node: ASTNode,
        signature: FunctionType,
        *,
        bound: bool = False,
        require_named: bool = False,
    ) -> list[ASTNode]:
        """Bind positional and named arguments to a signature."""
        has_receiver = bool(bound and signature.parameter_names and signature.parameter_names[0] == "self")
        parameters = signature.parameters[1:] if has_receiver and signature.parameters else signature.parameters
        names = signature.parameter_names[1:] if has_receiver else signature.parameter_names
        defaults = signature.defaults[1:] if has_receiver else signature.defaults
        if len(names) != len(parameters):
            names = tuple(str(index) for index in range(len(parameters)))
        parameter_indices = {name: index for index, name in enumerate(names)}
        arguments = []
        position = 0
        for child in node.children:
            if child.type == ASTType.SPREAD_EXPRESSION:
                if not isinstance(self._node_type(child), TupleType):
                    source = child.children[0]
                    previous = self._expected_expression_type
                    spread_expected: SemanticType | None = (
                        TupleType(tuple(parameters[position : position + len(source.children)]))
                        if source.type == ASTType.TUPLE_LITERAL
                        else None
                    )
                    self._expected_expression_type = spread_expected  # type: ignore[assignment]
                    self._declare_wide_literal(child, self._expected_expression_type)
                    try:
                        self._safe_visit(child)
                    finally:
                        self._expected_expression_type = previous
                self._contextualize_spread_literals(child, parameters, position)  # type: ignore[attr-defined]
                arguments.extend(self._call_spread_items(child))  # type: ignore[attr-defined]
                position += len(self._call_spread_items(child))  # type: ignore[attr-defined]
                continue
            value = child.children[0] if child.type == ASTType.NAMED_ARGUMENT else child
            index = parameter_indices.get(str(child.value)) if child.type == ASTType.NAMED_ARGUMENT else position
            if child.type != ASTType.NAMED_ARGUMENT:
                position += 1
            kind = parameters[index] if index is not None and index < len(parameters) else None
            arguments.append(
                self._visit_expecting(child, kind) if self._call_argument_needs_visit(value, kind) else child
            )
            if index is not None and index < len(parameters):
                if value.type in {
                    ASTType.TUPLE_LITERAL,
                    ASTType.LIST_LITERAL,
                    ASTType.SET_LITERAL,
                    ASTType.ARRAY_LITERAL,
                    ASTType.MATRIX_LITERAL,
                    ASTType.MAP_LITERAL,
                }:
                    wrapper = ASTNode(type=ASTType.TUPLE_LITERAL, children=[value], token=value.token)
                    spread = ASTNode(type=ASTType.SPREAD_EXPRESSION, children=[wrapper], token=value.token)
                    self._contextualize_spread_literals(spread, (parameters[index],), 0)  # type: ignore[attr-defined]
                else:
                    self._contextualize_integer_literal(value, parameters[index])  # type: ignore[attr-defined]
        if any(child.metadata.get("invalid_spread") for child in node.children):
            # The number of arguments is unknown, and the spread is already reported.
            return arguments
        bound_arguments: list[ASTNode | None] = [None] * len(parameters)
        supplied = [False] * len(parameters)
        source_indices: list[int] = []
        if (
            all(argument.type != ASTType.NAMED_ARGUMENT for argument in arguments)
            and not any(default is not None for default in defaults)
            and len(arguments) != len(parameters)
        ):
            callee = f"'{node.value}'" if isinstance(node.value, str) and node.value else "Function"
            # Names are positions when the signature has none; a position says nothing to the reader.
            missing = ", ".join(f"'{name}'" for name in names[len(arguments) :] if not name.isdigit())
            self._raise_error(
                f"{callee} expects {len(parameters)} arguments, got {len(arguments)}"
                + (f": missing {missing}" if missing else ""),
                node,
                code="E0306",
                help=f"Provide {missing}" if missing else f"Provide {len(parameters)} arguments",
            )
        next_position = 0
        named_seen = False
        for argument in arguments:
            if argument.type == ASTType.NAMED_ARGUMENT:
                named_seen = True
                name = str(argument.value)
                index = parameter_indices.get(name)
                if index is None:
                    self._raise_error(f"Unknown argument '{name}'", argument, code="E0363")
                if bound_arguments[index] is not None:
                    self._raise_error(f"Argument '{name}' was provided more than once", argument, code="E0363")
                bound_arguments[index] = argument.children[0]
                supplied[index] = True
                source_indices.append(index)
            else:
                if named_seen:
                    self._raise_error("Positional argument cannot follow named argument", argument, code="E0363")
                if next_position >= len(parameters):
                    self._raise_error(
                        f"Function expects at most {len(parameters)} arguments",
                        node,
                        code="E0306",
                        help=f"Provide no more than {len(parameters)} arguments",
                    )
                bound_arguments[next_position] = argument
                supplied[next_position] = True
                source_indices.append(next_position)
                next_position += 1
        for index, expected in enumerate(parameters):
            if bound_arguments[index] is None:
                default = defaults[index] if index < len(defaults) else None
                if default is None:
                    self._raise_error(
                        f"Missing required argument '{names[index]}'",
                        node,
                        code="E0306",
                        help=f"Provide argument '{names[index]}'",
                    )
                callable_symbol = node.metadata.get("resolved_symbol")
                if isinstance(callable_symbol, VariableSymbol) and callable_symbol.is_mutable:
                    if index + int(has_receiver) < len(signature.default_effects):
                        self._check_effects(signature.default_effects[index + int(has_receiver)], node, default=True)
                    if id(node) not in self._queued_callable_default_checks:
                        self._queued_callable_default_checks.add(id(node))
                        self._pending_callable_default_checks.append((node, callable_symbol))
                bound_arguments[index] = default
            argument = bound_arguments[index]
            argument_type = self._value_type(argument)  # type: ignore[arg-type]
            if not supplied[index]:
                # An error in this type belongs to the call; the default can be in another file.
                self._validate_complex_collection_types(expected, node)  # type: ignore[attr-defined]
                argument_type = self._substitute_type(
                    argument_type, node.metadata.get("default_type_substitutions", {})
                )
            elif argument is not None:
                self._close_literal(argument, expected)  # type: ignore[attr-defined]
                argument_type = self._placed_type(argument, expected)  # type: ignore[attr-defined]
            if not self._is_assignable(expected, argument_type, argument):
                self._raise_error(
                    f"Argument {index + 1} expects {expected}, got {argument_type}",
                    argument,
                    TypeMismatchError,
                    code="E0307",
                    note=f"Parameter '{names[index]}' is declared as {expected}",
                    help=place_help(argument, argument_type, expected, f"Pass a value of type {expected}"),
                )
            if supplied[index] and argument is not None:
                self._convert_storage(
                    argument,
                    expected,
                    element=stores_elements(signature.name),
                    key=stores_key(signature.name, index),
                )
        if require_named and any(argument.type != ASTType.NAMED_ARGUMENT for argument in arguments):
            self._raise_error("Multiple-inheritance super requires named arguments", node, code="E0363")
        node.metadata["bound_arguments"] = bound_arguments
        node.metadata["bound_argument_defaults"] = [not value for value in supplied]
        for index, omitted in enumerate(node.metadata["bound_argument_defaults"]):
            if omitted and index + int(has_receiver) < len(signature.default_effects):
                self._check_effects(signature.default_effects[index + int(has_receiver)], node, default=True)
        node.metadata["bound_argument_names"] = names
        node.metadata["bound_argument_types"] = parameters
        node.metadata["bound_argument_source_indices"] = source_indices
        return [argument for argument in bound_arguments if argument is not None]

    def _validate_builtin_arguments(self, node: ASTNode, arguments: tuple[ASTNode, ...]) -> None:
        name = str(node.value)
        types = [self._node_type(argument) for argument in arguments]

        if name == "print":
            argument_type = types[0]
            if self._render_effectful_text(arguments[0], argument_type):  # type: ignore[attr-defined]
                return
            if not isinstance(argument_type, JunctionType) and self._validate_print_argument_type(
                argument_type, arguments[0]
            ):
                self._defer_text(node, argument_type)  # type: ignore[attr-defined]
            return
        if name == "len":
            sized = (ArrayType, CollectionType, MapType, TupleType)
            if (
                types
                and not isinstance(types[0], sized)
                and types[0] != STRING
                and not self._len_method(types[0], node)
            ):
                self._raise_error(
                    f"len does not support argument type {types[0]}",
                    node,
                    code="E0307",
                    help=MATRIX_LENGTH_HELP
                    if types and isinstance(types[0], MatrixType)
                    else "Define a method len(self) -> int64 on the type to give it a length",
                )
            return
        if name == "range":
            for argument, argument_type in zip(arguments, types):
                if argument_type not in {INT32, INT64}:
                    self._raise_error(
                        f"range expects int32 or int64 arguments, got {argument_type}", argument, code="E0307"
                    )
            return
        if name == "abs":
            if types and types[0] not in NUMERIC_TYPES - {COMPLEX}:
                self._raise_error(f"abs expects a numeric argument, got {types[0]}", node, code="E0307")
            return
        if name in {"min", "max"} and types:
            shared = TypeParameterType("T")
            self._fit_number_literals([(shared, argument) for argument in arguments])  # type: ignore[attr-defined]
            types = [self._node_type(argument) for argument in arguments]
            for value in types:
                self._require_order(value, node, f"{name} expects values that have an order, got {value}", "E0307")
            if len(types) == 2 and types[0] != types[1]:
                self._raise_error(f"{name} expects arguments with the same type", node, code="E0307")

    def _validate_print_argument_type(self, argument_type: SemanticType, node: ASTNode) -> bool:
        """Check a print argument, or return True when its type depends on specialization."""
        if isinstance(argument_type, UnknownType) or is_open(argument_type) or is_printable(argument_type):
            return False
        if self._contains_type_parameter(argument_type) or self._unbound_associated_type(argument_type) is not None:
            return True
        if isinstance(argument_type, JunctionType):
            if self._junction_printable(argument_type):  # type: ignore[attr-defined]
                return False
            self._raise_error(
                f"print does not support junction member type in '{argument_type}'",
                node,
                TypeMismatchError,
                code="E0382",
            )
        self._require_text(argument_type, node, f"print does not support argument type '{argument_type}'", value=node)  # type: ignore[attr-defined]
        return False


__all__ = ["CallArgumentAnalyzerMixin"]

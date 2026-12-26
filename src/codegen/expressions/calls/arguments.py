"""The arguments of a call, and who releases them."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from llvmlite import ir

from src.analyzer.types import (
    BOOL,
    ArrayType,
    CollectionType,
    GenericType,
    JunctionType,
    RecordType,
    MapType,
    OptionType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
)
from src.parser.schema import ASTNode, ASTType


class CallArgumentsCodegenMixin:
    """Evaluates arguments in the order of the source and keeps their values until the call ends."""

    def _retype_junction_value(self, node: ASTNode, value: ir.Value, expected_type: object):
        source_type = self._node_semantic_type(node)
        if not isinstance(source_type, JunctionType) or not isinstance(expected_type, JunctionType):
            return value, False
        if source_type == expected_type:
            return value, False
        converted = self._emit_junction_retype(value, source_type, expected_type)
        if converted is None:
            return value, False
        if not self._junction_expression_is_borrowed(node):
            self._release_expression_temporary(value, source_type)
        return converted, True

    def _is_raw_typeops_literal(self, node: ASTNode) -> bool:
        if node.type == ASTType.CUSTOM_NUMERIC_LITERAL:
            expanded = node.metadata.get("expanded_expression")
            return isinstance(expanded, ASTNode) and self._is_raw_typeops_literal(expanded)
        if node.type == ASTType.RECORD_LITERAL:
            return "." not in str(node.value)  # A variant of an enum is a counted value.
        return node.type == ASTType.TUPLE_LITERAL or (
            node.type == ASTType.CALL_EXPRESSION
            and node.value in {"Ok", "Err"}
            and self._is_builtin_call(node.value, node)
        )

    def _own_typeops_argument(self, node: ASTNode, value: ir.Value, semantic_type: object) -> ir.Value:
        if not self._is_raw_typeops_literal(node) or not self._type_ops_contains_complex(semantic_type):
            return value
        owned = self._acquire_value(value, semantic_type)  # type: ignore[attr-defined]
        self._release_raw_typeops_argument(node, value, semantic_type)
        return owned

    def _release_raw_typeops_argument(self, node: ASTNode, value: ir.Value, semantic_type: object) -> None:
        if node.metadata.get("tuple_transferred"):
            if self._type_ops_contains_complex(semantic_type):  # type: ignore[attr-defined]
                self._release_typeops_value(value, semantic_type)  # type: ignore[attr-defined]
            else:
                self._release_managed(value, semantic_type)  # type: ignore[attr-defined]
            return
        if node.metadata.get("owned_typeops_result"):
            return
        if node.type == ASTType.CUSTOM_NUMERIC_LITERAL:
            self._release_raw_typeops_argument(node.metadata["expanded_expression"], value, semantic_type)
            return
        if isinstance(semantic_type, OptionType) and node.type in {ASTType.RECORD_LITERAL, ASTType.TUPLE_LITERAL}:
            payload = self._builder.extract_value(value, 1)
            self._release_raw_typeops_argument(node, payload, semantic_type.inner)
            return
        if node.type == ASTType.RECORD_LITERAL and (
            isinstance(semantic_type, RecordType)
            or isinstance(semantic_type, GenericType)
            and isinstance(semantic_type.base, RecordType)
        ):
            layout = self._record_layout_name(semantic_type)  # type: ignore[attr-defined]
            supplied = {str(field.value): field.children[0] for field in node.children}
            for name, index in self._record_fields[layout].items():  # type: ignore[attr-defined]
                field = supplied.get(name, self._record_defaults[layout].get(name))  # type: ignore[attr-defined]
                field_type = self._record_field_types[layout][name]  # type: ignore[attr-defined]
                field_value = self._builder.extract_value(value, index)
                stored = self._stored_field_type(field_type)  # type: ignore[attr-defined]
                if stored is not field_type:
                    self._release_managed(field_value, stored)  # type: ignore[attr-defined]
                elif self._record_field_requires_copy(field_type):  # type: ignore[attr-defined]
                    if self._type_ops_contains_complex(field_type):  # type: ignore[attr-defined]
                        self._release_typeops_value(field_value, field_type)  # type: ignore[attr-defined]
                    else:
                        self._release_managed(field_value, field_type)  # type: ignore[attr-defined]
                elif field is not None:
                    self._release_raw_typeops_argument(field, field_value, field_type)
            return
        if node.type == ASTType.TUPLE_LITERAL and isinstance(semantic_type, TupleType) and not semantic_type.variadic:
            for index, (child, child_type) in enumerate(zip(node.children, semantic_type.elements, strict=True)):
                self._release_raw_typeops_argument(child, self._builder.extract_value(value, index), child_type)
            return
        if (
            node.type == ASTType.CALL_EXPRESSION
            and isinstance(semantic_type, ResultType)
            and node.value in {"Ok", "Err"}
        ):
            is_ok = node.value == "Ok"
            child_type = semantic_type.success if is_ok else semantic_type.error
            self._release_raw_typeops_argument(
                node.children[0], self._builder.extract_value(value, 1 if is_ok else 2), child_type
            )
            return
        self._release_managed(value, semantic_type)

    def _acquire_member_argument(self, node: ASTNode, value: ir.Value, expected_type: object) -> ir.Value:
        if (
            node.type != ASTType.CLASS_MEMBER_ACCESS or not self._junction_expression_is_borrowed(node)  # type: ignore[attr-defined]
        ):
            return value
        semantic_type = self._substitute_type(  # type: ignore[attr-defined]
            expected_type or self._node_semantic_type(node),  # type: ignore[attr-defined]
            self._type_substitutions,  # type: ignore[attr-defined]
        )
        if (
            self._type_ops_contains_complex(semantic_type)  # type: ignore[attr-defined]
            or self._managed_runtime(semantic_type, "release") is not None  # type: ignore[attr-defined]
            or self._managed_value_needs_traversal(semantic_type)  # type: ignore[attr-defined]
        ):
            value = self._acquire_value(value, semantic_type)  # type: ignore[attr-defined]
            self._track_expression_temporary(value, semantic_type)  # type: ignore[attr-defined]
            node.metadata["owned_typeops_result"] = True
        return value

    def _collection_operand_is_borrowed(self, node: ASTNode) -> bool:
        return self._junction_expression_is_borrowed(node)

    def _release_collection_operand(self, node: ASTNode, value: ir.Value, semantic_type: SemanticType) -> None:
        """Release a temporary operand once the collection runtime has read or copied it."""
        if node.metadata.pop("held_operand", False) or node.metadata.get("owned_typeops_result"):
            self._release_expression_temporary(value, semantic_type)
        elif not self._collection_operand_is_borrowed(node):
            self._release_raw_typeops_argument(node, value, semantic_type)
            self._forget_expression_temporary(value)  # type: ignore[attr-defined]

    @contextmanager
    def _spread_arguments(self: Any, call: ASTNode) -> Iterator[list[ASTNode]]:
        """Emit the arguments of a call with a spread, and give a node for each that reads its value.

        The values end with the block.
        """
        arguments, temporaries = self._emit_call_arguments(
            call.children,
            call.metadata.get("bound_arguments"),
            call.metadata.get("bound_argument_names"),
            call.metadata.get("bound_argument_defaults"),
            argument_types=call.metadata.get("bound_argument_types"),
            source_indices=call.metadata.get("bound_argument_source_indices"),
            default_type_substitutions=call.metadata.get("default_type_substitutions"),
            call=call,
        )
        nodes = []
        previous_defaults = self._default_values
        self._default_values = dict(previous_defaults)
        for index, (value, kind) in enumerate(zip(arguments, call.metadata["bound_argument_types"], strict=True)):
            argument = ASTNode(type=ASTType.IDENTIFIER, value=f"$spread_{index}")
            self._analysis["node_types"][self._keep_synthetic_node(argument)] = self._substitute_type(
                kind, self._type_substitutions
            )
            self._default_values[str(argument.value)] = value
            nodes.append(argument)
        try:
            yield nodes
        finally:
            self._default_values = previous_defaults
            for argument in nodes:
                self._analysis["node_types"].pop(id(argument), None)
        self._release_call_temporaries(temporaries)

    @contextmanager
    def _provided_arguments(self: Any, call: ASTNode) -> Iterator[list[ASTNode]]:
        """Give the argument nodes of a method that the type has from the compiler."""
        if any(child.type == ASTType.SPREAD_EXPRESSION for child in call.children):
            with self._spread_arguments(call) as arguments:
                yield arguments
        else:
            yield call.metadata.get("bound_arguments", call.children)

    def _emit_call_arguments(
        self,
        nodes: list[ASTNode],
        bound_arguments: list[ASTNode] | None = None,
        bound_names: tuple[str, ...] | None = None,
        bound_defaults: list[bool] | None = None,
        default_receiver: ir.Value | None = None,
        default_receiver_type: object | None = None,
        argument_types: tuple[SemanticType, ...] | None = None,
        source_indices: list[int] | None = None,
        default_type_substitutions: dict | None = None,
        call: ASTNode | None = None,
    ) -> tuple[list[ir.Value], list[tuple[ir.Value, SemanticType]]]:
        """Emit call arguments in their bound parameter order."""
        if argument_types is not None and self._type_substitutions:
            argument_types = tuple(self._substitute_type(kind, self._type_substitutions) for kind in argument_types)
        arguments = []
        temporaries = []
        source_nodes = nodes
        if bound_arguments is not None and source_indices is None:
            source_nodes = bound_arguments
        has_spread = any(node.type == ASTType.SPREAD_EXPRESSION for node in source_nodes)
        previous_defaults = self._default_values
        previous_default_types = self._default_types
        self._default_values = dict(previous_defaults)
        self._default_types = dict(previous_default_types)
        if default_receiver is not None:
            self._default_values["self"] = default_receiver
            self._default_types["self"] = default_receiver_type
        evaluated: list[ir.Value | None] = [None] * len(bound_arguments or source_nodes)
        source_offset = 0

        def emit_caller_expression(expression, expected=None):
            defaults, default_types = self._default_values, self._default_types
            self._default_values, self._default_types = previous_defaults, previous_default_types
            try:
                return self._emit_expression(expression, expected)
            finally:
                self._default_values, self._default_types = defaults, default_types

        def emit_default_expression(expression, index, expected=None):
            defaults, default_types = self._default_values, self._default_types
            unavailable = set(bound_names[index:]) if bound_names is not None else set()
            self._default_values = {name: value for name, value in defaults.items() if name not in unavailable}
            self._default_types = {name: kind for name, kind in default_types.items() if name not in unavailable}
            try:
                return self._emit_expression(expression, expected)
            finally:
                self._default_values, self._default_types = defaults, default_types

        for node in source_nodes:
            if node.type == ASTType.SPREAD_EXPRESSION:
                tuple_node = node.children[0]
                tuple_type = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)
                tuple_value = emit_caller_expression(tuple_node)
                for offset, element_type in enumerate(tuple_type.elements):
                    parameter_index = source_indices[source_offset] if source_indices is not None else source_offset
                    source_offset += 1
                    element = self._builder.extract_value(tuple_value, offset)
                    element = self._acquire_value(element, element_type)  # type: ignore[attr-defined]
                    evaluated[parameter_index] = element
                    temporary = (element, element_type)
                    temporaries.append(temporary)
                    self._track_expression_temporary(*temporary)  # type: ignore[attr-defined]
                    expected_type = (
                        self._substitute_type(argument_types[parameter_index], self._type_substitutions)  # type: ignore[attr-defined]
                        if argument_types is not None
                        else None
                    )
                    if expected_type == BOOL and isinstance(element_type, JunctionType):
                        reference = ASTNode(type=ASTType.IDENTIFIER, value="$spread_bool", token=node.token)
                        self._analysis["node_types"][self._keep_synthetic_node(reference)] = element_type  # type: ignore[attr-defined]
                        self._default_values[str(reference.value)] = element
                        try:
                            element = self._emit_expression(reference, BOOL)  # type: ignore[attr-defined]
                        finally:
                            self._default_values.pop(str(reference.value), None)
                            self._analysis["node_types"].pop(id(reference), None)  # type: ignore[attr-defined]
                        evaluated[parameter_index] = element
                    elif (
                        isinstance(expected_type, TupleType)
                        and expected_type.variadic
                        and isinstance(element_type, TupleType)
                        and not element_type.variadic
                    ):
                        element = self._fixed_to_variadic_tuple(element, element_type, expected_type)
                        temporary = (element, expected_type)
                        temporaries.append(temporary)
                        self._track_expression_temporary(*temporary)  # type: ignore[attr-defined]
                        evaluated[parameter_index] = element
                    elif (
                        isinstance(expected_type, JunctionType)
                        and isinstance(element_type, JunctionType)
                        and expected_type != element_type
                    ):
                        converted = self._emit_junction_retype(element, element_type, expected_type)
                        if converted is None:
                            raise self._error("Cannot convert spread junction to parameter type")
                        element = converted
                        temporary = (element, expected_type)
                        temporaries.append(temporary)
                        self._track_expression_temporary(*temporary)  # type: ignore[attr-defined]
                        evaluated[parameter_index] = element
                    elif (
                        isinstance(expected_type, (OptionType, UnionType))
                        or isinstance(element_type, UnionType)
                        or isinstance(expected_type, CollectionType)
                        and isinstance(element_type, CollectionType)
                        or isinstance(expected_type, MapType)
                        and isinstance(element_type, MapType)
                        or isinstance(expected_type, ArrayType)
                        and isinstance(element_type, ArrayType)
                        or self._protocol_value_type(expected_type)  # type: ignore[attr-defined]
                        and (
                            isinstance(element_type, RecordType)
                            or isinstance(element_type, GenericType)
                            and isinstance(element_type.base, RecordType)
                        )
                    ) and element_type != expected_type:
                        element = self._prepare_destructuring_assignment_value(element, element_type, expected_type)  # type: ignore[attr-defined]
                        temporary = (element, expected_type)
                        temporaries.append(temporary)
                        self._track_expression_temporary(*temporary)  # type: ignore[attr-defined]
                        evaluated[parameter_index] = element
                    elif expected_type is not None and not isinstance(expected_type, TypeParameterType):
                        element = self._coerce_junction_argument(  # type: ignore[attr-defined]
                            self._builder, element, element_type, expected_type
                        )
                        evaluated[parameter_index] = element
                    if bound_names is not None:
                        self._default_values[bound_names[parameter_index]] = element
                        self._default_types[bound_names[parameter_index]] = expected_type or element_type
                if tuple_node.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(tuple_value, tuple_type)  # type: ignore[attr-defined]
                elif self._is_raw_typeops_literal(tuple_node):
                    self._release_raw_typeops_argument(tuple_node, tuple_value, tuple_type)
                elif self._member_access_returns_call(tuple_node) or tuple_node.type not in {  # type: ignore[attr-defined]
                    ASTType.IDENTIFIER,
                    ASTType.CLASS_MEMBER_ACCESS,
                    ASTType.ASSIGNMENT_EXPRESSION,
                }:
                    self._release_managed(tuple_value, tuple_type)  # type: ignore[attr-defined]
                    getattr(self, "_pending_tuple_owners", {}).pop(id(tuple_node), None)
                continue
            if node.type == ASTType.NAMED_ARGUMENT:
                parameter_index = source_indices[source_offset] if source_indices is not None else source_offset
                node = node.children[0]
            else:
                parameter_index = source_indices[source_offset] if source_indices is not None else source_offset
            source_offset += 1
            expected_type = argument_types[parameter_index] if argument_types is not None else None
            source_type = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)  # type: ignore[attr-defined]
            source_payload = source_type.inner if isinstance(source_type, OptionType) else source_type
            deferred_option_tuple = (
                isinstance(source_payload, TupleType)
                and not source_payload.variadic
                and isinstance(expected_type, OptionType)
                and isinstance(expected_type.inner, TupleType)
                and expected_type.inner.variadic
            )
            emission_type = source_type if deferred_option_tuple else expected_type
            is_default = (
                source_nodes is bound_arguments and bound_defaults is not None and bound_defaults[parameter_index]
            )
            argument = (
                emit_default_expression(node, parameter_index, emission_type)
                if is_default
                else emit_caller_expression(node, emission_type)
            )
            if isinstance(argument.type, ir.VoidType):
                argument = ir.Constant(ir.IntType(8), 0)  # A None call passes its i8 placeholder.
            argument = self._acquire_member_argument(node, argument, emission_type)
            argument, retyped = self._retype_junction_value(node, argument, expected_type)
            argument = self._own_typeops_argument(node, argument, emission_type or source_type)
            if deferred_option_tuple:
                original_argument = argument
                argument = self._prepare_destructuring_assignment_value(original_argument, source_type, expected_type)  # type: ignore[attr-defined]
                if not self._junction_expression_is_borrowed(node) or self._member_access_returns_call(node):  # type: ignore[attr-defined]
                    if self._is_raw_typeops_literal(node):
                        self._release_raw_typeops_argument(node, original_argument, source_type)
                    else:
                        self._release_expression_temporary(original_argument, source_type)  # type: ignore[attr-defined]
                temporaries.append((argument, expected_type))
                self._track_expression_temporary(argument, expected_type)  # type: ignore[attr-defined]
            elif (
                isinstance(source_type, TupleType)
                and not source_type.variadic
                and isinstance(expected_type, TupleType)
                and expected_type.variadic
                and argument.type != self._llvm_type(expected_type)  # type: ignore[attr-defined]
            ):
                original_argument = argument
                argument = self._fixed_to_variadic_tuple(original_argument, source_type, expected_type)  # type: ignore[attr-defined]
                if not self._junction_expression_is_borrowed(node) or self._member_access_returns_call(node):  # type: ignore[attr-defined]
                    if self._is_raw_typeops_literal(node):
                        self._release_raw_typeops_argument(node, original_argument, source_type)
                    else:
                        self._release_expression_temporary(original_argument, source_type)  # type: ignore[attr-defined]
                temporaries.append((argument, expected_type))
                self._track_expression_temporary(argument, expected_type)  # type: ignore[attr-defined]
            if expected_type is not None and not isinstance(expected_type, TypeParameterType):
                expected_llvm_type = self._llvm_type(expected_type)
                if isinstance(argument.type, ir.PointerType) and isinstance(expected_llvm_type, ir.PointerType):
                    if argument.type != expected_llvm_type:
                        original = argument
                        argument = self._builder.bitcast(argument, expected_llvm_type, name="argument_cast")
                        for index, (tracked, tracked_type) in enumerate(getattr(self, "_expression_temporaries", [])):
                            if tracked is original:
                                self._expression_temporaries[index] = (argument, tracked_type)
                                break
            if parameter_index >= len(evaluated):
                evaluated.extend([None] * (parameter_index + 1 - len(evaluated)))
            evaluated[parameter_index] = argument
            if (
                retyped
                or node.metadata.get("owned_typeops_result")
                or not self._junction_expression_is_borrowed(node)  # type: ignore[attr-defined]
                or self._junction_member_expression_owned(node)
            ):
                semantic_type = (
                    argument_types[parameter_index]
                    if argument_types is not None and parameter_index < len(argument_types)
                    else self._analysis["node_types"].get(id(node))
                )
                if (
                    isinstance(semantic_type, ArrayType)
                    or (
                        isinstance(semantic_type, OptionType)
                        and (
                            self._managed_runtime(semantic_type.inner, "release") is not None
                            or self._managed_value_needs_traversal(semantic_type.inner)
                        )
                    )
                    or self._managed_value_needs_traversal(semantic_type)
                    or self._managed_runtime(semantic_type, "release") is not None
                    or self._is_raw_typeops_literal(node)
                    and self._type_ops_contains_complex(semantic_type)
                ):
                    temporary = (argument, semantic_type)
                    if not any(value is argument for value, _ in temporaries):
                        temporaries.append(temporary)
                    if not any(value is argument for value, _ in getattr(self, "_expression_temporaries", ())):
                        self._track_expression_temporary(*temporary)
            if has_spread and not any(value is argument for value, _ in temporaries):
                semantic_type = expected_type or self._node_semantic_type(node)  # type: ignore[attr-defined]
                argument = self._acquire_value(argument, semantic_type)  # type: ignore[attr-defined]
                evaluated[parameter_index] = argument
                temporary = (argument, semantic_type)
                temporaries.append(temporary)
                self._track_expression_temporary(*temporary)  # type: ignore[attr-defined]
            if bound_names is not None and parameter_index < len(bound_names):
                self._default_values[bound_names[parameter_index]] = argument
                self._default_types[bound_names[parameter_index]] = expected_type or self._node_semantic_type(node)  # type: ignore[attr-defined]
        self._default_values = {}
        self._default_types = {}
        if default_receiver is not None:
            self._default_values["self"] = default_receiver
            self._default_types["self"] = default_receiver_type
        if bound_arguments is not None:
            for index, node in enumerate(bound_arguments):
                if evaluated[index] is None:
                    expected_type = argument_types[index] if argument_types is not None else None
                    if default_type_substitutions:
                        substitutions = {
                            name: self._substitute_type(kind, self._type_substitutions)  # type: ignore[attr-defined]
                            for name, kind in default_type_substitutions.items()
                        }
                        node = self._cps_specialize_method_default(node, substitutions)  # type: ignore[attr-defined]
                    source_type = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)  # type: ignore[attr-defined]
                    source_payload = source_type.inner if isinstance(source_type, OptionType) else source_type
                    deferred_option_tuple = (
                        isinstance(source_payload, TupleType)
                        and not source_payload.variadic
                        and isinstance(expected_type, OptionType)
                        and isinstance(expected_type.inner, TupleType)
                        and expected_type.inner.variadic
                    )
                    deferred_tuple = (
                        isinstance(source_type, TupleType)
                        and not source_type.variadic
                        and isinstance(expected_type, TupleType)
                        and expected_type.variadic
                    )
                    emission_type = source_type if deferred_option_tuple or deferred_tuple else expected_type
                    argument = emit_default_expression(node, index, emission_type)
                    argument = self._acquire_member_argument(node, argument, emission_type)
                    argument, retyped = self._retype_junction_value(node, argument, expected_type)
                    argument = self._own_typeops_argument(node, argument, emission_type or source_type)
                    if deferred_option_tuple:
                        original_argument = argument
                        argument = self._prepare_destructuring_assignment_value(  # type: ignore[attr-defined]
                            original_argument, source_type, expected_type
                        )
                        if not self._junction_expression_is_borrowed(node) or self._member_access_returns_call(node):  # type: ignore[attr-defined]
                            if self._is_raw_typeops_literal(node):
                                self._release_raw_typeops_argument(node, original_argument, source_type)
                            else:
                                self._release_expression_temporary(original_argument, source_type)  # type: ignore[attr-defined]
                        temporaries.append((argument, expected_type))
                        self._track_expression_temporary(argument, expected_type)  # type: ignore[attr-defined]
                    elif deferred_tuple:
                        original_argument = argument
                        argument = self._fixed_to_variadic_tuple(original_argument, source_type, expected_type)  # type: ignore[attr-defined]
                        if not self._junction_expression_is_borrowed(node) or self._member_access_returns_call(node):  # type: ignore[attr-defined]
                            if self._is_raw_typeops_literal(node):
                                self._release_raw_typeops_argument(node, original_argument, source_type)
                            else:
                                self._release_expression_temporary(original_argument, source_type)  # type: ignore[attr-defined]
                        temporaries.append((argument, expected_type))
                        self._track_expression_temporary(argument, expected_type)  # type: ignore[attr-defined]
                    evaluated[index] = argument
                    if (
                        retyped
                        or node.metadata.get("owned_typeops_result")
                        or not self._junction_expression_is_borrowed(node)  # type: ignore[attr-defined]
                        or self._junction_member_expression_owned(node)
                    ):
                        semantic_type = (
                            argument_types[index]
                            if argument_types is not None
                            else self._analysis["node_types"].get(id(node))
                        )
                        if (
                            isinstance(semantic_type, ArrayType)
                            or (
                                isinstance(semantic_type, OptionType)
                                and (
                                    self._managed_runtime(semantic_type.inner, "release") is not None
                                    or self._managed_value_needs_traversal(semantic_type.inner)
                                )
                            )
                            or self._managed_value_needs_traversal(semantic_type)
                            or self._managed_runtime(semantic_type, "release") is not None
                            or self._is_raw_typeops_literal(node)
                            and self._type_ops_contains_complex(semantic_type)
                        ):
                            temporary = (argument, semantic_type)
                            if not any(value is argument for value, _ in temporaries):
                                temporaries.append(temporary)
                            if not any(value is argument for value, _ in getattr(self, "_expression_temporaries", ())):
                                self._track_expression_temporary(*temporary)
                if bound_names is not None and index < len(bound_names):
                    self._default_values[bound_names[index]] = evaluated[index]
                    self._default_types[bound_names[index]] = (
                        argument_types[index] if argument_types is not None else self._node_semantic_type(node)
                    )
                arguments.append(evaluated[index])
        else:
            arguments = [value for value in evaluated if value is not None]
        self._default_values = previous_defaults
        self._default_types = previous_default_types
        if call is not None and "contract_call" in call.metadata:
            self._emit_contract_call(call)  # type: ignore[attr-defined]
        return arguments, temporaries

    def _release_call_temporaries(self, temporaries: list[tuple[ir.Value, SemanticType]]) -> None:
        self._release_expression_temporaries(temporaries)


__all__ = ["CallArgumentsCodegenMixin"]

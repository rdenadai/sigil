"""Lowering for the methods that the compiler provides on builtin types."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import (
    ORDERED_TYPES,
    BOOL,
    BYTE,
    CHAR,
    FLOAT32,
    FLOAT64,
    INT64,
    STRING,
    ArrayType,
    CollectionType,
    MapType,
    MatrixType,
    OptionType,
    PrimitiveType,
    ResultType,
    SemanticType,
    TupleType,
    is_c_pointer,
)
from src.codegen.element_access import PLAIN_ELEMENTS, access_function, length_function
from src.parser.schema import ASTNode, ASTType


_POINTER = ir.IntType(8).as_pointer()
_FLAG = ir.IntType(8)
_LENGTH = ir.IntType(64)
# The problems that sigil_runtime_error of src/runtime/ownership.c reports.
_EMPTY_SEPARATOR = 0
_BAD_NUMBER = 2
_NO_LIMIT = 2**63 - 1


def _is_map_increment(node: ASTNode, key: ASTNode, addition: ASTNode) -> bool:
    """Require identical local bindings, literal zero and one, and no intervening expressions."""
    receiver = node.metadata.get("resolved_local_receiver")
    symbol = key.metadata.get("resolved_symbol")
    if receiver is None or symbol is None or key.type != ASTType.IDENTIFIER:
        return False
    if addition.type != ASTType.BINARY_EXPRESSION or addition.value != "+":
        return False
    lookup, step = addition.children
    if step.type != ASTType.INTEGER_LITERAL or step.value != "1":
        return False
    if (
        lookup.type != ASTType.CLASS_MEMBER_ACCESS
        or lookup.metadata.get("resolved_local_receiver") is not receiver
        or len(lookup.children) != 1
    ):
        return False
    get = lookup.children[0]
    if get.type != ASTType.CALL_EXPRESSION or get.value != "get" or len(get.children) != 2:
        return False
    other, default = get.children
    return (
        other.type == ASTType.IDENTIFIER
        and other.metadata.get("resolved_symbol") is symbol
        and default.type == ASTType.INTEGER_LITERAL
        and default.value == "0"
    )


class BuiltinMemberCodegenMixin:
    def _emit_builtin_member(
        self: Any,
        node: ASTNode,
        member: ASTNode,
        receiver: ir.Value,
        receiver_type: ArrayType | CollectionType | MapType | MatrixType | PrimitiveType,
    ) -> ir.Value:
        """Call the runtime for a method of an array, list, set, map, or string."""
        arguments = member.metadata.get("bound_arguments", member.children)
        if is_c_pointer(receiver_type):
            if member.value != "is_null":
                return self._emit_pointer_member(member, receiver, receiver_type, arguments)
            return self._builder.icmp_unsigned("==", receiver, ir.Constant(receiver.type, None), name="is_null")
        if receiver_type in {FLOAT32, FLOAT64}:
            return self._emit_fixed_float(receiver, arguments[0])
        if receiver_type == CHAR:
            return self._emit_char_member(member, receiver)
        if isinstance(receiver_type, PrimitiveType):
            return self._emit_string_member(node, member, receiver, arguments)
        if isinstance(receiver_type, MatrixType):
            return self._emit_matrix_member(node, member, receiver, receiver_type, arguments)
        if isinstance(receiver_type, ArrayType):
            owner = "array"
        elif isinstance(receiver_type, MapType):
            return self._emit_map_member(node, member, receiver, receiver_type, arguments)
        else:
            owner = "set" if receiver_type.name.startswith("set[") else "list"
        element = receiver_type.element
        fixed = receiver_type.length if isinstance(receiver_type, ArrayType) else None
        if member.value == "len":
            return self._builder.call(length_function(self.module, owner), (receiver,), name="length")
        if member.value == "contains":
            runtime = self._builtin_member_runtime(f"sigil_{owner}_contains", _FLAG, _POINTER, _POINTER)
            value, slot = self._emit_member_operand(arguments[0], element, f"{owner}_contains_value")
            found = self._builder.call(runtime, (receiver, slot))
            self._release_collection_operand(arguments[0], value, element)
            return self._builder.icmp_unsigned("!=", found, ir.Constant(_FLAG, 0), name=f"{owner}_contains")
        if owner == "set" and member.value in {"add", "remove"}:
            name = "set_discard" if member.value == "remove" else "set_add"
            value, slot = self._emit_member_operand(arguments[0], element, f"{name}_value")
            status = self._emit_checked_member(name, receiver, slot)
            self._release_collection_operand(arguments[0], value, element)
            return self._builder.icmp_unsigned("==", status, ir.Constant(_FLAG, 1), name=f"{name}_changed")
        if member.value == "get" and len(arguments) == 2:
            index = self._emit_member_index(arguments[0])
            fallback = self._store_member_operand(self._emit_fallback(arguments[1], element), element, "get_value")
            slot = self._void_pointer(fallback)
            if element in PLAIN_ELEMENTS:
                self._builder.call(access_function(self, owner, "get", element, fixed), (receiver, index, slot))
            else:
                runtime = self._builtin_member_runtime(f"sigil_{owner}_get_or", _FLAG, _POINTER, _LENGTH, _POINTER)
                self._builder.call(runtime, (receiver, index, slot))
            return self._mark_owned_typeops_result(node, self._load_member_element(fallback, element))
        if member.value in {"get", "remove"}:
            name = "list_pop" if member.value == "remove" else f"{owner}_get"
            slot = self._entry_alloca(self._collection_element_llvm_type(element), f"{name}_value")
            operands = (receiver, self._emit_member_index(arguments[0]), self._void_pointer(slot))
            accessed = element if member.value == "get" else None
            if accessed is not None and "index" in member.metadata.get("proven_traps", ()):
                self._builder.call(access_function(self, owner, "get", accessed, fixed), operands)
            else:
                self._emit_checked_member(name, *operands, element=accessed, length=fixed)
            return self._load_member_element(slot, element)
        if member.value == "append":
            value, slot = self._emit_member_operand(arguments[0], element, "list_append_value")
            self._emit_checked_member("list_append", receiver, slot)
            self._release_collection_operand(arguments[0], value, element)
        elif member.value in {"set", "insert"}:
            index = self._emit_member_index(arguments[0])
            value, slot = self._emit_member_operand(arguments[1], element, f"{owner}_{member.value}_value")
            accessed = element if member.value == "set" else None
            self._emit_checked_member(f"{owner}_{member.value}", receiver, index, slot, element=accessed, length=fixed)
            self._release_collection_operand(arguments[1], value, element)
        elif member.value in {"pop", "pop_first"}:
            slot = self._entry_alloca(self._collection_element_llvm_type(element), "list_pop_value")
            name = "list_pop_last" if member.value == "pop" else "list_pop_first"
            return self._emit_member_option(
                node, self._emit_checked_member(name, receiver, self._void_pointer(slot)), slot, element
            )
        elif member.value == "sort":
            self._emit_sort(receiver, element, arguments)
        elif member.value == "search":
            value, slot = self._emit_member_operand(arguments[0], element, "list_search_value", method="compare")
            order = self._order_function(element)
            runtime = self._builtin_member_runtime("sigil_list_search", _LENGTH, _POINTER, _POINTER, order.type)
            found = self._builder.call(runtime, (receiver, slot, order), name="list_search")
            self._release_collection_operand(arguments[0], value, element)
            return self._emit_position(found)
        elif member.value in {"reverse", "clear"}:
            self._emit_checked_member(f"{owner}_{member.value}", receiver)
        else:
            raise self._error(f"Unknown {owner} member '{member.value}'")
        return ir.Constant(ir.IntType(1), 0)

    def _emit_sort(self: Any, receiver: ir.Value, element: SemanticType, arguments: list[ASTNode]) -> None:
        """Emit `sort()`, `sort(descending)` or `sort(by, descending)`. A method used as a value has no arguments."""
        by = arguments[0] if len(arguments) == 2 else None
        callback = self._emit_expression(by) if by is not None else None
        descending = ir.Constant(_FLAG, 0)
        if arguments:
            descending = self._builder.zext(self._emit_expression(arguments[-1], BOOL), _FLAG, name="descending")
        if by is None or callback is None:
            if element in ORDERED_TYPES:
                order = ir.Constant(_FLAG, ORDERED_TYPES.index(element))
                self._emit_checked_member("list_sort", receiver, order, descending)
            else:
                self._emit_checked_member("list_sort_by", receiver, self._order_function(element), descending)
            return
        callback_type = self._substitute_type(self._node_semantic_type(by), self._type_substitutions)
        key = callback_type.returns
        parts = self._emit_callback_parts(callback, element, callback_type)
        keys = self._void_pointer(self._type_ops_descriptor(key))
        self._emit_checked_member("list_sort_keys", receiver, keys, *parts, self._order_function(key), descending)
        if not self._junction_expression_is_borrowed(by):
            self._release_expression_temporary(callback, callback_type)

    def _emit_string_member(
        self: Any, node: ASTNode, member: ASTNode, receiver: ir.Value, arguments: list[ASTNode]
    ) -> ir.Value:
        method = str(member.value)
        if method == "len":
            runtime = self._builtin_member_runtime("sigil_string_scalar_length", _LENGTH, _POINTER)
            return self._builder.call(runtime, (receiver,), name="length")
        if method in {"slice", "repeat", "pad_start", "pad_end"}:
            return self._emit_string_measure(method, receiver, arguments)
        kind = CollectionType("list", STRING) if method == "join" else STRING
        values = [self._emit_literal_element(argument, kind) for argument in arguments]
        if method == "split_once":
            return self._emit_split_once(node, receiver, arguments[0], values[0])
        operands = [receiver, *values]
        if method in {"split", "lines"}:
            operands.append(self._void_pointer(self._type_ops_descriptor(STRING)))
        predicate = method in {"contains", "starts_with", "ends_with"}
        returns = _FLAG if predicate else _LENGTH if method in {"find", "find_last"} else _POINTER
        runtime = self._builtin_member_runtime(f"sigil_string_{method}", returns, *(value.type for value in operands))
        result = self._builder.call(runtime, operands, name=f"string_{method}")
        if method in {"split", "replace"}:
            self._trap_on_argument(result, f"string.{method}", _EMPTY_SEPARATOR)
        for argument, value in zip(arguments, values, strict=True):
            self._release_collection_operand(argument, value, kind)
        if predicate:
            return self._builder.icmp_unsigned("!=", result, ir.Constant(_FLAG, 0), name=method)
        if method not in {"find", "find_last"}:
            return result
        return self._emit_position(result)

    def _emit_position(self: Any, result: ir.Value) -> ir.Value:
        """Build the `Option[int64]` of a search, which gives a negative number when it finds nothing."""
        found = self._builder.icmp_signed(">=", result, ir.Constant(_LENGTH, 0), name="found")
        position = self._builder.select(found, result, ir.Constant(_LENGTH, 0), name="position")
        option = self._builder.insert_value(ir.Constant(self._llvm_type(OptionType(INT64)), None), found, 0)
        return self._builder.insert_value(option, position, 1)

    def _trap_on_argument(
        self: Any, result: ir.Value, operation: str, problem: int, number: ir.Value | None = None, most: int = 0
    ) -> None:
        """Trap when the runtime gave zero for an argument that it cannot take."""
        numbers = (number or ir.Constant(_LENGTH, 0), ir.Constant(_LENGTH, most))
        self._trap_on_runtime_failure(
            self._builder.ptrtoint(result, _LENGTH) if result.type == _POINTER else result,
            operation.replace(".", "_"),
            (self._emit_string(operation), *numbers, ir.Constant(ir.IntType(32), problem)),
        )

    def _emit_split_once(
        self: Any, node: ASTNode, receiver: ir.Value, argument: ASTNode, separator: ir.Value
    ) -> ir.Value:
        parts = TupleType((STRING, STRING))
        slot = self._entry_alloca(self._llvm_type(parts), "string_parts")
        runtime = self._builtin_member_runtime("sigil_string_split_once", _FLAG, _POINTER, _POINTER, _POINTER)
        status = self._builder.call(runtime, (receiver, separator, self._void_pointer(slot)), name="split_once_status")
        self._trap_on_argument(status, "string.split_once", _EMPTY_SEPARATOR)
        self._release_collection_operand(argument, separator, STRING)
        return self._emit_member_option(node, status, slot, parts)

    def _emit_string_measure(self: Any, method: str, receiver: ir.Value, arguments: list[ASTNode]) -> ir.Value:
        """Emit the methods that take a position, a width or a count."""
        padding = method.startswith("pad_")
        numbers = [self._emit_member_index(argument) for argument in arguments[: 1 if padding else None]]
        operands = [receiver, *numbers]
        if padding:
            operands.append(self._emit_expression(arguments[1], CHAR))
        runtime = self._builtin_member_runtime(
            f"sigil_string_{method}", _POINTER, *(operand.type for operand in operands)
        )
        result = self._builder.call(runtime, operands, name=f"string_{method}")
        if method != "slice":
            self._trap_on_argument(result, f"string.{method}", _BAD_NUMBER, numbers[0], _NO_LIMIT)
        return result

    def _emit_char_member(self: Any, member: ASTNode, receiver: ir.Value) -> ir.Value:
        method = str(member.value)
        if method in {"lower", "upper"}:
            runtime = self._builtin_member_runtime(f"sigil_char_{method}_text", _POINTER, receiver.type)
            return self._builder.call(runtime, (receiver,), name=f"char_{method}")
        runtime = self._builtin_member_runtime(f"sigil_char_{method}", _FLAG, receiver.type)
        result = self._builder.call(runtime, (receiver,), name=method)
        return self._builder.icmp_unsigned("!=", result, ir.Constant(_FLAG, 0), name=method)

    def _emit_fixed_float(self: Any, receiver: ir.Value, argument: ASTNode) -> ir.Value:
        """Emit `to_string(decimals=2)`."""
        double = ir.DoubleType()
        value = receiver if receiver.type == double else self._builder.fpext(receiver, double, name="wide")
        decimals = self._emit_member_index(argument)
        runtime = self._builtin_member_runtime("sigil_float_fixed", _POINTER, double, _LENGTH)
        result = self._builder.call(runtime, (value, decimals), name="fixed_float")
        self._trap_on_argument(result, "float.to_string", _BAD_NUMBER, decimals, 100)
        return result

    def _emit_map_member(
        self: Any,
        node: ASTNode,
        member: ASTNode,
        receiver: ir.Value,
        receiver_type: MapType,
        arguments: list[ASTNode],
    ) -> ir.Value:
        key_type, value_type = receiver_type.key, receiver_type.value
        if member.value == "set":
            key, key_slot = self._emit_member_operand(arguments[0], key_type, "map_set_key")
            if (
                key_type == STRING
                and value_type == INT64
                and _is_map_increment(node, *arguments)
                and node.value in self._locals
                and arguments[0].value in self._locals
            ):
                runtime = self._builtin_member_runtime("sigil_map_increment_i64", _FLAG, _POINTER, _POINTER)
                status = self._builder.call(runtime, (receiver, key_slot), name="map_increment_status")
                place = self._enter_source_place(arguments[1])
                self._trap_if(self._builder.icmp_unsigned("==", status, ir.Constant(_FLAG, 2)), "integer_overflow")
                self._source_place = place
                self._trap_on_runtime_failure(status, "map_set")
                self._release_collection_operand(arguments[0], key, key_type)
                return ir.Constant(ir.IntType(1), 0)
            value, value_slot = self._emit_member_operand(arguments[1], value_type, "map_set_value", key_type)
            self._emit_checked_member("map_set", receiver, key_slot, value_slot)
            self._release_collection_operand(arguments[0], key, key_type)
            self._release_collection_operand(arguments[1], value, value_type)
            return ir.Constant(ir.IntType(1), 0)
        if member.value == "len":
            runtime = self._builtin_member_runtime("sigil_map_len", _LENGTH, _POINTER)
            return self._builder.call(runtime, (receiver,), name="length")
        if member.value == "clear":
            self._emit_checked_member("map_clear", receiver)
            return ir.Constant(ir.IntType(1), 0)
        if member.value in {"keys", "values"}:
            runtime = self._builtin_member_runtime(f"sigil_map_{member.value}", _POINTER, _POINTER)
            return self._mark_owned_typeops_result(node, self._builder.call(runtime, (receiver,), name="column"))
        if member.value == "contains":
            by_value = member.metadata.get("map_contains_by") == "value"
            name, needle_type = (
                ("sigil_map_value_contains", value_type) if by_value else ("sigil_map_contains", key_type)
            )
            runtime = self._builtin_member_runtime(name, _FLAG, _POINTER, _POINTER)
            needle, needle_slot = self._emit_member_operand(arguments[0], needle_type, "map_contains_needle")
            found = self._builder.call(runtime, (receiver, needle_slot))
            self._release_collection_operand(arguments[0], needle, needle_type)
            return self._builder.icmp_unsigned("!=", found, ir.Constant(_FLAG, 0), name="map_contains")
        if member.value == "remove":
            slot = self._entry_alloca(self._collection_element_llvm_type(value_type), "map_remove_value")
            key, key_slot = self._emit_member_operand(arguments[0], key_type, "map_remove_key")
            status = self._emit_checked_member("map_take", receiver, key_slot, self._void_pointer(slot))
            self._release_collection_operand(arguments[0], key, key_type)
            return self._emit_member_option(node, status, slot, value_type)
        if member.value != "get":
            raise self._error(f"Unknown map member '{member.value}'")
        runtime = self._builtin_member_runtime("sigil_map_get", _FLAG, _POINTER, _POINTER, _POINTER)
        key, key_slot = self._emit_member_operand(arguments[0], key_type, "map_get_key")
        if len(arguments) == 1:
            value_slot = self._entry_alloca(self._collection_element_llvm_type(value_type), "map_get_value")
            # The runtime releases what the slot holds before it writes the value.
            self._builder.store(ir.Constant(value_slot.type.pointee, None), value_slot)
        else:
            value_slot = self._store_member_operand(
                self._emit_fallback(arguments[1], value_type), value_type, "map_get_value"
            )
        found = self._builder.call(runtime, (receiver, key_slot, self._void_pointer(value_slot)))
        self._release_collection_operand(arguments[0], key, key_type)
        if len(arguments) == 1:
            return self._emit_member_option(node, found, value_slot, value_type)
        return self._mark_owned_typeops_result(node, self._load_member_element(value_slot, value_type))

    def _emit_fallback(self: Any, argument: ASTNode, kind: SemanticType) -> ir.Value:
        """Emit the fallback of `get` with a reference of its own."""
        fallback_type = self._substitute_type(self._node_semantic_type(argument), self._type_substitutions)
        if isinstance(fallback_type, ResultType) and isinstance(kind, ResultType) and fallback_type != kind:
            source = self._emit_expression(argument)
            fallback = self._prepare_destructuring_assignment_value(source, fallback_type, kind)
            if argument.metadata.get("owned_typeops_result"):
                self._release_expression_temporary(source, fallback_type)
            elif not self._collection_operand_is_borrowed(argument):
                self._release_managed(source, fallback_type)  # The conversion returns its own reference.
            return fallback
        fallback = self._emit_expression(argument, kind)
        if self._collection_operand_is_borrowed(argument):
            self._retain_managed(fallback, kind)
        elif argument.metadata.get("owned_typeops_result"):
            self._forget_expression_temporary(fallback)
        return fallback

    def _builtin_member_runtime(self: Any, name: str, returns: ir.Type, *parameters: ir.Type) -> ir.Function:
        return self.module.globals.get(name) or ir.Function(
            self.module, ir.FunctionType(returns, parameters), name=name
        )

    def _emit_checked_member(
        self: Any, name: str, *arguments: ir.Value, element: SemanticType | None = None, length: int | None = None
    ) -> ir.Value:
        """Call a runtime method that reports its status, and trap when it failed.

        `element` is the type of the element that `name` gets or sets by its index.
        """
        if element is None:
            runtime = self._builtin_member_runtime(f"sigil_{name}", _FLAG, *(argument.type for argument in arguments))
        else:
            owner, operation = name.split("_")
            runtime = access_function(self, owner, operation, element, length)
        status = self._builder.call(runtime, arguments, name=f"{name}_status")

        def index_error() -> tuple[tuple[ir.Value, ...], ir.Value | None]:
            owner = name.split("_")[0]
            length = self._builder.call(
                self._builtin_member_runtime(f"sigil_{owner}_len", _LENGTH, _POINTER), (arguments[0],)
            )
            condition = None
            if name in {"list_pop", "list_set", "array_set", "list_insert"}:
                operator = ">" if name == "list_insert" else ">="
                condition = self._builder.icmp_unsigned(operator, arguments[1], length)
            operation = "list.remove" if name == "list_pop" else name.replace("_", ".", 1)
            return (self._emit_string(operation), arguments[1], length, ir.Constant(ir.IntType(32), 1)), condition

        indexed = name in {"list_get", "array_get", "list_pop", "list_set", "array_set", "list_insert"}
        self._trap_on_runtime_failure(status, name, index_error if indexed else None)
        return status

    def _emit_member_option(
        self: Any, node: ASTNode, status: ir.Value, slot: ir.Value, element: SemanticType
    ) -> ir.Value:
        """Build `Some(element)` when the runtime removed one, and `None` otherwise."""
        present = self._builder.icmp_unsigned("==", status, ir.Constant(_FLAG, 1), name="present")
        value = self._load_member_element(slot, element)
        payload = self._builder.select(present, value, ir.Constant(value.type, None), name="payload")
        option = ir.Constant(self._llvm_type(OptionType(element)), None)
        option = self._builder.insert_value(option, present, 0)
        return self._mark_owned_typeops_result(node, self._builder.insert_value(option, payload, 1))

    def _emit_member_index(self: Any, argument: ASTNode) -> ir.Value:
        index = self._emit_expression(argument, INT64)
        if index.type.width == 64:
            return index
        extend = self._builder.zext if self._node_semantic_type(argument) == BYTE else self._builder.sext
        return extend(index, _LENGTH, name="index")

    def _store_member_operand(self: Any, value: ir.Value, kind: SemanticType, name: str) -> ir.Value:
        """Store a value with the layout that the collection runtime reads."""
        layout = self._collection_element_llvm_type(kind)
        slot = self._entry_alloca(layout, name)
        self._builder.store(self._builder.zext(value, layout, name="bool_value") if kind == BOOL else value, slot)
        return slot

    def _emit_member_operand(
        self: Any,
        argument: ASTNode,
        kind: SemanticType,
        name: str,
        compared: SemanticType | None = None,
        method: str = "equals",
    ) -> tuple[ir.Value, ir.Value]:
        """Emit an element or key argument and return its value and the address the runtime reads.

        `compared` is the type that the runtime compares, when it is not the one of the argument.
        """
        if self._calls_method(compared or kind, method) and self._is_counted(kind):
            value = self._own_expression_result(argument, self._emit_expression(argument, kind), kind)
            self._track_expression_temporary(value, kind)
            argument.metadata["held_operand"] = True
        else:
            value = self._emit_literal_element(argument, kind)
        return value, self._void_pointer(self._store_member_operand(value, kind, name))

    def _load_member_element(self: Any, slot: ir.Value, kind: SemanticType) -> ir.Value:
        value = self._builder.load(slot, name="element")
        return self._builder.trunc(value, ir.IntType(1), name="bool_element") if kind == BOOL else value

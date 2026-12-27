"""Collection and runtime ownership lowering mixin."""

from __future__ import annotations

from typing import Any

from llvmlite import binding, ir

from src.analyzer.iterables import iterated_element
from src.analyzer.types import (
    BOOL,
    CollectionType,
    GenericType,
    MapType,
    OptionType,
    SemanticType,
    TupleType,
    UnionType,
)
from src.parser.schema import ASTNode, ASTType
from src.lexer.scanners import decode_string_value


class CollectionCodegenMixin:
    def _collection_element_llvm_type(self, element: object) -> ir.Type:
        return ir.IntType(8) if element == BOOL else self._result_payload_llvm_type(element)  # type: ignore[attr-defined]

    def _void_pointer(self, value: ir.Value) -> ir.Value:
        pointer = ir.IntType(8).as_pointer()
        return value if value.type == pointer else self._builder.bitcast(value, pointer)

    def _emit_string(self, value: str) -> ir.Value:
        zero = ir.Constant(ir.IntType(32), 0)
        return self._builder.gep(self._string_global(value), [zero, zero], inbounds=True, name="string")

    def _static_string(self, value: str) -> ir.Value:
        """Return the pointer to a text as a constant, which needs no instruction."""
        zero = ir.Constant(ir.IntType(32), 0)
        return self._string_global(value).gep([zero, zero])

    def _string_global(self, value: str) -> ir.GlobalVariable:
        global_value = self._string_constants.get(value)
        if global_value is None:
            data = bytearray(value.encode("utf-8")) + b"\x00"
            array_type = ir.ArrayType(ir.IntType(8), len(data))
            global_value = ir.GlobalVariable(self.module, array_type, name=f".str.{len(self._string_constants)}")
            global_value.global_constant = True
            global_value.linkage = "private"
            global_value.initializer = ir.Constant(array_type, [ir.Constant(ir.IntType(8), byte) for byte in data])
            self._string_constants[value] = global_value
        return global_value

    def _string_data(self, decoded: str) -> ir.GlobalVariable:
        global_value = self._string_constants.get(decoded)
        if global_value is None:
            data = decoded.encode("utf-8") + b"\x00"
            array_type = ir.ArrayType(ir.IntType(8), len(data))
            global_value = ir.GlobalVariable(self.module, array_type, name=f".str.{len(self._string_constants)}")
            global_value.global_constant = True
            global_value.linkage = "private"
            global_value.initializer = ir.Constant(array_type, [ir.Constant(ir.IntType(8), byte) for byte in data])
            self._string_constants[decoded] = global_value
        return global_value

    def _emit_string_value(self, value: str) -> ir.Value:
        decoded = decode_string_value(value)
        cells = self._string_cells  # type: ignore[attr-defined]
        cell = cells.get(decoded)
        if cell is None:
            contents = self._string_cell(decoded)
            cell = ir.GlobalVariable(self.module, contents.type, name=f".string.{len(cells)}")
            cell.global_constant = True
            cell.linkage = "private"
            cell.initializer = contents
            cells[decoded] = cell
        return self._string_literal(cell)

    def _string_literal(self, cell: ir.Value) -> ir.Value:
        """The object of a literal. A sanitized build calls the C function of this name, which makes a counted one."""
        pointer = ir.IntType(8).as_pointer()
        function = self.module.globals.get("sigil_string_literal")
        if function is None:
            function = ir.Function(self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_string_literal")
            function.linkage = "linkonce_odr"
            function.attributes.add("alwaysinline")
            ir.IRBuilder(function.append_basic_block("entry")).ret(function.args[0])
        return self._builder.call(function, (self._builder.bitcast(cell, pointer),), name="string_value")

    def _string_cell(self, decoded: str) -> ir.Constant:
        """The `sigil_string` of a literal. Its count of zero says that it is never counted or freed."""
        zero = ir.Constant(ir.IntType(32), 0)
        sizes = (len(decoded.encode("utf-8")), len(decoded), 0)
        parts = [self._string_data(decoded).gep([zero, zero]), *(ir.Constant(ir.IntType(64), size) for size in sizes)]
        return ir.Constant.literal_struct([*parts, ir.Constant(ir.IntType(8), 0)])

    def _emit_literal_element(self, node: ASTNode, kind: object) -> ir.Value:
        """Emit an element of a collection literal, tracking an owned one until the container takes it.

        A later element may leave the expression early through `try` or a cancelled `await`, and that
        path releases only tracked temporaries.
        """
        value = self._emit_expression(node, kind)
        if isinstance(value.type, ir.VoidType):
            return ir.Constant(ir.IntType(8), 0)  # The call is done, and an element of type None has no content.
        if (
            not self._junction_expression_is_borrowed(node)  # type: ignore[attr-defined]
            and not node.metadata.get("owned_typeops_result")
            and not self._type_ops_contains_complex(kind)  # type: ignore[attr-defined]
            and (
                self._managed_runtime(kind, "release") is not None  # type: ignore[attr-defined]
                or self._managed_value_needs_traversal(kind)  # type: ignore[attr-defined]
            )
        ):
            self._track_expression_temporary(value, kind)  # type: ignore[attr-defined]
        return value

    def _emit_list(self, node: ASTNode, element: object) -> ir.Value:
        if any(child.type == ASTType.SPREAD_EXPRESSION for child in node.children):
            return self._emit_spread_list(node, element)
        element_type = self._collection_element_llvm_type(element)
        rows = self._emit_literal_rows((node.children, element))  # type: ignore[attr-defined]
        children = [] if rows else node.children
        values = [self._emit_literal_element(child, element) for child in children]
        values = [
            self._builder.zext(value, element_type, name="bool_value") if element == BOOL else value for value in values
        ]
        storage = self._builder.alloca(ir.ArrayType(element_type, len(values)), name="list_values")
        for index, value in enumerate(values):
            position = [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]
            self._builder.store(value, self._builder.gep(storage, position, inbounds=True))
        data = (
            self._builder.gep(storage, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)], inbounds=True)
            if values
            else ir.Constant(ir.IntType(8).as_pointer(), None)
        )
        count: ir.Value = ir.Constant(ir.IntType(64), len(values))
        if rows:
            (data,), count = rows.data, rows.count
        if "comptime_data" in node.metadata:
            data, count = self._emit_scalar_data(node.metadata["comptime_data"], element_type)
        runtime_type = ir.FunctionType(
            ir.IntType(8).as_pointer(), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer(), ir.IntType(64))
        )
        runtime = self.module.globals.get("sigil_list_new") or ir.Function(
            self.module, runtime_type, name="sigil_list_new"
        )
        result = self._builder.call(
            runtime,
            (
                self._void_pointer(self._type_ops_descriptor(element)),
                self._void_pointer(data),
                count,
            ),
            name="list",
        )
        for child, value in zip(children, values, strict=True):
            if not self._junction_expression_is_borrowed(child):
                if child.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value, element)  # type: ignore[attr-defined]
                else:
                    self._forget_expression_temporary(value)  # type: ignore[attr-defined]
                    self._release_managed(value, element)
        if rows:
            self._release_literal_rows(rows)  # type: ignore[attr-defined]
        return result

    def _emit_spread_list(self, node: ASTNode, element: object) -> ir.Value:
        pointer = ir.IntType(8).as_pointer()
        new_type = ir.FunctionType(pointer, (pointer, pointer, ir.IntType(64)))
        new = self.module.globals.get("sigil_list_new") or ir.Function(self.module, new_type, name="sigil_list_new")
        result = self._builder.call(
            new,
            (
                self._void_pointer(self._type_ops_descriptor(element)),
                ir.Constant(pointer, None),
                ir.Constant(ir.IntType(64), 0),
            ),
        )
        self._track_expression_temporary(result, self._analysis["node_types"][id(node)])  # type: ignore[attr-defined]
        append_type = ir.FunctionType(ir.IntType(8), (pointer, pointer))
        for child in node.children:
            spread = child.type == ASTType.SPREAD_EXPRESSION
            source = child.children[0] if spread else child
            source_type = self._substitute_type(self._analysis["node_types"].get(id(source)), self._type_substitutions)
            convert = not spread and self._value_conversion_allocates(source_type, element)  # type: ignore[attr-defined]
            value = self._emit_expression(source, None if spread else source_type if convert else element)
            if isinstance(value.type, ir.VoidType):
                value = ir.Constant(ir.IntType(8), 0)
            if spread and not (isinstance(source_type, CollectionType) and source_type.name.startswith("list[")):
                value, source_type = self._emit_listed_spread(source, value, source_type)
                self._append_spread(result, value, source_type.element, element)
                self._release_managed(value, source_type)
                continue
            if spread and isinstance(source_type, CollectionType) and source_type.element != element:
                self._emit_converted_list_spread(result, value, source_type.element, element)
                if source.type not in {
                    ASTType.IDENTIFIER,
                    ASTType.CLASS_MEMBER_ACCESS,
                    ASTType.ASSIGNMENT_EXPRESSION,
                } or self._member_access_returns_call(source):  # type: ignore[attr-defined]
                    self._release_expression_temporary(value, source_type)  # type: ignore[attr-defined]
                continue
            runtime_name = "sigil_list_extend" if spread else "sigil_list_append"
            runtime = self.module.globals.get(runtime_name) or ir.Function(self.module, append_type, name=runtime_name)
            if spread:
                argument = value
            else:
                storage_type = self._collection_element_llvm_type(element)
                storage = self._entry_alloca(storage_type, "spread_list_element")
                converted = (
                    self._prepare_destructuring_assignment_value(value, source_type, element)  # type: ignore[attr-defined]
                    if convert
                    else self._coerce_junction_argument(self._builder, value, source_type, element)  # type: ignore[attr-defined]
                )
                stored = self._builder.zext(converted, storage_type) if element == BOOL else converted  # type: ignore[attr-defined]
                self._builder.store(stored, storage)
                argument = self._void_pointer(storage)
            status = self._builder.call(runtime, (result, argument))
            self._trap_on_runtime_failure(status, "spread_list")  # type: ignore[attr-defined]
            if convert:
                self._release_managed(converted, element)
            if source.type not in {
                ASTType.IDENTIFIER,
                ASTType.CLASS_MEMBER_ACCESS,
                ASTType.ASSIGNMENT_EXPRESSION,
            } or self._member_access_returns_call(source):  # type: ignore[attr-defined]
                kind = source_type if spread or convert else element
                if source.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value, kind)  # type: ignore[attr-defined]
                else:
                    self._release_managed(value, kind)
        self._forget_expression_temporary(result)  # type: ignore[attr-defined]
        return result

    def _append_spread(self: Any, target: ir.Value, source: ir.Value, kind: object, element: object) -> None:
        """Append the elements of a list to another, converted when the types differ."""
        if kind != element:
            self._emit_converted_list_spread(target, source, kind, element)
            return
        pointer = ir.IntType(8).as_pointer()
        extend = self.module.globals.get("sigil_list_extend") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(8), (pointer, pointer)), name="sigil_list_extend"
        )
        self._trap_on_runtime_failure(self._builder.call(extend, (target, source)), "spread_list")

    def _emit_listed_spread(self: Any, source: ASTNode, value: ir.Value, kind: SemanticType) -> tuple[ir.Value, Any]:
        """Copy the elements of a set, array, tuple, string or range into a new list, which the caller releases."""
        pointer = ir.IntType(8).as_pointer()
        iterator = self._new_iterator(kind, value)
        element = iterated_element(kind)
        assert element is not None
        collect = self.module.globals.get("sigil_iterator_to_list") or ir.Function(
            self.module, ir.FunctionType(pointer, (pointer, pointer)), name="sigil_iterator_to_list"
        )
        operations = self._void_pointer(self._type_ops_descriptor(element))
        result = self._builder.call(collect, (iterator, operations), name="spread_items")
        if not self._operand_is_borrowed(source):
            self._release_expression_temporary(value, kind)
        return result, CollectionType("list", element)

    def _emit_converted_list_spread(self, target, source, source_type, target_type):
        pointer = ir.IntType(8).as_pointer()
        count_type = ir.IntType(64)
        length = self.module.globals.get("sigil_list_len") or ir.Function(
            self.module, ir.FunctionType(count_type, (pointer,)), name="sigil_list_len"
        )
        get = self.module.globals.get("sigil_list_get") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(8), (pointer, count_type, pointer)), name="sigil_list_get"
        )
        append = self.module.globals.get("sigil_list_append") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(8), (pointer, pointer)), name="sigil_list_append"
        )
        source_slot = self._entry_alloca(self._collection_element_llvm_type(source_type), "spread_source_element")
        target_slot = self._entry_alloca(self._collection_element_llvm_type(target_type), "spread_target_element")
        index = self._entry_alloca(count_type, "spread_index")
        self._builder.store(ir.Constant(count_type, 0), index)
        size = self._builder.call(length, (source,))
        condition = self._builder.function.append_basic_block("spread_convert_condition")
        body = self._builder.function.append_basic_block("spread_convert_body")
        done = self._builder.function.append_basic_block("spread_convert_done")
        self._builder.branch(condition)
        self._builder.position_at_end(condition)
        position = self._builder.load(index)
        self._builder.cbranch(self._builder.icmp_unsigned("<", position, size), body, done)
        self._builder.position_at_end(body)
        status = self._builder.call(get, (source, position, self._void_pointer(source_slot)))
        self._trap_on_runtime_failure(status, "spread_convert_get")  # type: ignore[attr-defined]
        value = self._builder.load(source_slot)
        if source_type == BOOL:
            value = self._builder.trunc(value, ir.IntType(1))
        retyped = (
            self._protocol_value_type(target_type)  # type: ignore[attr-defined]
            or isinstance(source_type, CollectionType)
            and isinstance(target_type, CollectionType)
            or isinstance(source_type, MapType)
            and isinstance(target_type, MapType)
            or isinstance(source_type, OptionType)
            and isinstance(target_type, OptionType)
        )
        converts_union = isinstance(source_type, UnionType) or isinstance(target_type, UnionType)
        wraps_option = isinstance(target_type, OptionType) and not isinstance(source_type, OptionType)
        converts_tuple = (
            isinstance(source_type, TupleType) and isinstance(target_type, TupleType) and source_type != target_type
        )
        converts_record = (
            isinstance(source_type, GenericType)
            and isinstance(target_type, GenericType)
            and self._value_conversion_allocates(source_type, target_type)  # type: ignore[attr-defined]
        )
        if retyped:
            convert = self._emit_junction_member_retype_callback(source_type, target_type, preserve_frozen=True)
            self._builder.call(convert, (self._void_pointer(source_slot), self._void_pointer(target_slot)))
            converted = self._builder.load(target_slot)
        else:
            if converts_union or wraps_option or converts_tuple or converts_record:
                converted = self._prepare_destructuring_assignment_value(value, source_type, target_type)  # type: ignore[attr-defined]
            else:
                converted = self._coerce_junction_argument(self._builder, value, source_type, target_type)
            if target_type == BOOL:
                converted = self._builder.zext(converted, ir.IntType(8))
            self._builder.store(converted, target_slot)
        status = self._builder.call(append, (target, self._void_pointer(target_slot)))
        self._trap_on_runtime_failure(status, "spread_convert_append")  # type: ignore[attr-defined]
        if retyped or converts_union or wraps_option or converts_tuple or converts_record:
            self._release_expression_temporary(converted, target_type)  # type: ignore[attr-defined]
        self._release_managed(value, source_type)
        self._builder.store(self._builder.add(position, ir.Constant(count_type, 1)), index)
        self._builder.branch(condition)
        self._builder.position_at_end(done)

    def _emit_array(self, node: ASTNode, element: object) -> ir.Value:
        element_type = self._collection_element_llvm_type(element)
        if "comptime_data" in node.metadata:
            return self._new_array(element, *self._emit_scalar_data(node.metadata["comptime_data"], element_type))
        rows = self._emit_literal_rows((node.children, element))  # type: ignore[attr-defined]
        children = [] if rows else node.children
        values = [self._emit_literal_element(child, element) for child in children]
        values = [
            self._builder.zext(value, element_type, name="bool_value") if element == BOOL else value for value in values
        ]
        storage = self._builder.alloca(ir.ArrayType(element_type, len(values)), name="array_values")
        for index, value in enumerate(values):
            position = [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]
            self._builder.store(value, self._builder.gep(storage, position, inbounds=True))
        data = (
            self._builder.gep(storage, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)], inbounds=True)
            if values
            else ir.Constant(ir.IntType(8).as_pointer(), None)
        )
        count: ir.Value = ir.Constant(ir.IntType(64), len(values))
        if rows:
            (data,), count = rows.data, rows.count
        result = self._new_array(element, data, count)
        for child, value in zip(children, values, strict=True):
            if not self._junction_expression_is_borrowed(child):
                if child.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value, element)  # type: ignore[attr-defined]
                else:
                    self._forget_expression_temporary(value)  # type: ignore[attr-defined]
                    self._release_managed(value, element)
        if rows:
            self._release_literal_rows(rows)  # type: ignore[attr-defined]
        return result

    def _new_array(self: Any, element: object, data: ir.Value, length: ir.Value) -> ir.Value:
        runtime = self.module.globals.get("sigil_array_new") or ir.Function(
            self.module,
            ir.FunctionType(
                ir.IntType(8).as_pointer(),
                (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer(), ir.IntType(64)),
            ),
            name="sigil_array_new",
        )
        return self._builder.call(
            runtime,
            (
                self._void_pointer(self._type_ops_descriptor(element)),
                self._void_pointer(data),
                length,
            ),
            name="array",
        )

    def _emit_scalar_data(self: Any, data: bytes | list[bytes], element_type: ir.Type) -> tuple[ir.Value, ir.Value]:
        """Return the scalars of a collection that the compiler computed, and their number."""
        size = element_type.get_abi_size(binding.create_target_data(self.module.data_layout))
        if isinstance(data, list):
            return self._emit_row_data(data, size)
        pointer = self._builder.bitcast(self._scalar_data(data), ir.IntType(8).as_pointer())
        return pointer, ir.Constant(ir.IntType(64), len(data) // size)

    def _scalar_data(self: Any, data: bytes) -> ir.GlobalVariable:
        storage = ir.ArrayType(ir.IntType(8), len(data))
        values = ir.GlobalVariable(self.module, storage, name=self.module.get_unique_name("comptime_data"))
        values.global_constant = True
        values.linkage = "private"
        values.align = 8
        values.initializer = ir.Constant(storage, bytearray(data))
        return values

    def _emit_tuple(self, node: ASTNode, element: object) -> ir.Value:
        element_type = self._collection_element_llvm_type(element)
        rows = self._emit_literal_rows((node.children, element))  # type: ignore[attr-defined]
        children = [] if rows else node.children
        values = []
        snapshots = []
        for child in children:
            value = self._emit_literal_element(child, element)
            if self._type_ops_contains_complex(element):  # type: ignore[attr-defined]
                snapshot = self._acquire_value(value, element)  # type: ignore[attr-defined]
                self._track_expression_temporary(snapshot, element)  # type: ignore[attr-defined]
                snapshots.append(snapshot)
                if child.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS, ASTType.ASSIGNMENT_EXPRESSION}:
                    if child.metadata.get("owned_typeops_result"):
                        self._release_expression_temporary(value, element)  # type: ignore[attr-defined]
                    else:
                        self._release_managed(value, element)  # type: ignore[attr-defined]
                value = snapshot
            values.append(value)
        values = [
            self._builder.zext(value, element_type, name="bool_value") if element == BOOL else value for value in values
        ]
        storage = self._builder.alloca(ir.ArrayType(element_type, len(values)), name="tuple_values")
        for index, value in enumerate(values):
            position = [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]
            self._builder.store(value, self._builder.gep(storage, position, inbounds=True))
        data = (
            self._builder.gep(storage, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)], inbounds=True)
            if values
            else ir.Constant(ir.IntType(8).as_pointer(), None)
        )
        count: ir.Value = ir.Constant(ir.IntType(64), len(values))
        if rows:
            (data,), count = rows.data, rows.count
        if "comptime_data" in node.metadata:
            data, count = self._emit_scalar_data(node.metadata["comptime_data"], element_type)
        runtime = self.module.globals.get("sigil_tuple_new") or ir.Function(
            self.module,
            ir.FunctionType(
                ir.IntType(8).as_pointer(), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer(), ir.IntType(64))
            ),
            name="sigil_tuple_new",
        )
        result = self._builder.call(
            runtime,
            (
                self._void_pointer(self._type_ops_descriptor(element, allow_complex=True)),
                self._void_pointer(data),
                count,
            ),
            name="tuple",
        )
        for child, value in zip(children, values, strict=True):
            if snapshots:
                self._release_expression_temporary(value, element)  # type: ignore[attr-defined]
                continue
            if not self._junction_expression_is_borrowed(child):
                if child.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value, element)  # type: ignore[attr-defined]
                else:
                    self._forget_expression_temporary(value)  # type: ignore[attr-defined]
                    self._release_managed(value, element)
        if rows:
            self._release_literal_rows(rows)  # type: ignore[attr-defined]
        return result

    def _fixed_to_variadic_tuple(self, value, source_type, target_type):
        children = []
        converted_values = []
        previous_defaults = self._default_values
        self._default_values = dict(previous_defaults)
        for index, kind in enumerate(source_type.elements):
            child = ASTNode(type=ASTType.IDENTIFIER, value=f"$converted_tuple_{index}")
            element_type = target_type.elements[0]
            self._analysis["node_types"][self._keep_synthetic_node(child)] = element_type
            element = self._builder.extract_value(value, index)
            converted = self._prepare_destructuring_assignment_value(element, kind, element_type)
            self._default_values[str(child.value)] = converted
            converted_values.append(converted)
            children.append(child)
        try:
            return self._emit_tuple(ASTNode(type=ASTType.TUPLE_LITERAL, children=children), target_type.elements[0])
        finally:
            for converted in converted_values:
                self._release_expression_temporary(converted, target_type.elements[0])
            self._default_values = previous_defaults
            for child in children:
                self._analysis["node_types"].pop(id(child), None)

    def _emit_set(self, node: ASTNode, element: object) -> ir.Value:
        element_type = self._collection_element_llvm_type(element)
        rows = self._emit_literal_rows((node.children, element))  # type: ignore[attr-defined]
        children = [] if rows else node.children
        values = [self._emit_literal_element(child, element) for child in children]
        values = [
            self._builder.zext(value, element_type, name="bool_value") if element == BOOL else value for value in values
        ]
        storage = self._builder.alloca(ir.ArrayType(element_type, len(values)), name="set_values")
        for index, value in enumerate(values):
            position = [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]
            self._builder.store(value, self._builder.gep(storage, position, inbounds=True))
        data = (
            self._builder.gep(storage, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)], inbounds=True)
            if values
            else ir.Constant(ir.IntType(8).as_pointer(), None)
        )
        count: ir.Value = ir.Constant(ir.IntType(64), len(values))
        if rows:
            (data,), count = rows.data, rows.count
        if "comptime_data" in node.metadata:
            data, count = self._emit_scalar_data(node.metadata["comptime_data"], element_type)
        runtime_type = ir.FunctionType(
            ir.IntType(8).as_pointer(), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer(), ir.IntType(64))
        )
        runtime = self.module.globals.get("sigil_set_new") or ir.Function(
            self.module, runtime_type, name="sigil_set_new"
        )
        held = self._hold_borrowed([(child, value, element) for child, value in zip(children, values)], element)  # type: ignore[attr-defined]
        result = self._builder.call(
            runtime,
            (
                self._void_pointer(self._type_ops_descriptor(element)),
                self._void_pointer(data),
                count,
            ),
            name="set",
        )
        for value, kind in held:
            self._release_managed(value, kind)  # type: ignore[attr-defined]
        for child, value in zip(children, values, strict=True):
            if not self._junction_expression_is_borrowed(child):
                if child.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value, element)  # type: ignore[attr-defined]
                else:
                    self._forget_expression_temporary(value)  # type: ignore[attr-defined]
                    self._release_managed(value, element)
        if rows:
            self._release_literal_rows(rows)  # type: ignore[attr-defined]
        return result

    def _emit_map(self, node: ASTNode, key_type: object, value_type: object) -> ir.Value:
        key_llvm = self._collection_element_llvm_type(key_type)
        value_llvm = self._collection_element_llvm_type(value_type)
        entries = [(entry.children[0], entry.children[1]) for entry in node.children]
        columns = ([key for key, _ in entries], key_type), ([value for _, value in entries], value_type)
        rows = self._emit_literal_rows(*columns)  # type: ignore[attr-defined]
        entries = [] if rows else entries
        key_storage = self._builder.alloca(ir.ArrayType(key_llvm, len(entries)), name="map_keys")
        value_storage = self._builder.alloca(ir.ArrayType(value_llvm, len(entries)), name="map_values")
        owned_values = []
        for index, (key, value) in enumerate(entries):
            position = [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]
            key_value = self._emit_literal_element(key, key_type)
            value_value = self._emit_literal_element(value, value_type)
            if key_type == BOOL:
                key_value = self._builder.zext(key_value, key_llvm, name="bool_key")
            if value_type == BOOL:
                value_value = self._builder.zext(value_value, value_llvm, name="bool_value")
            owned_values.append((key, value, key_value, value_value))
            self._builder.store(key_value, self._builder.gep(key_storage, position, inbounds=True))
            self._builder.store(value_value, self._builder.gep(value_storage, position, inbounds=True))
        zero = ir.Constant(ir.IntType(32), 0)
        key_data = (
            self._builder.gep(key_storage, [zero, zero], inbounds=True)
            if entries
            else ir.Constant(ir.IntType(8).as_pointer(), None)
        )
        value_data = (
            self._builder.gep(value_storage, [zero, zero], inbounds=True)
            if entries
            else ir.Constant(ir.IntType(8).as_pointer(), None)
        )
        count: ir.Value = ir.Constant(ir.IntType(64), len(entries))
        if rows:
            (key_data, value_data), count = rows.data, rows.count
        if "comptime_data" in node.metadata:
            keys, values = node.metadata["comptime_data"]
            key_data, count = self._emit_scalar_data(keys, key_llvm)
            value_data, _ = self._emit_scalar_data(values, value_llvm)
        runtime_type = ir.FunctionType(
            ir.IntType(8).as_pointer(),
            (
                ir.IntType(8).as_pointer(),
                ir.IntType(8).as_pointer(),
                ir.IntType(8).as_pointer(),
                ir.IntType(8).as_pointer(),
                ir.IntType(64),
            ),
        )
        operands = [
            operand
            for key, value, key_value, value_value in owned_values
            for operand in ((key, key_value, key_type), (value, value_value, value_type))
        ]
        held = self._hold_borrowed(operands, key_type)  # type: ignore[attr-defined]
        runtime = self.module.globals.get("sigil_map_new") or ir.Function(
            self.module, runtime_type, name="sigil_map_new"
        )
        result = self._builder.call(
            runtime,
            (
                self._void_pointer(self._type_ops_descriptor(key_type)),
                self._void_pointer(self._type_ops_descriptor(value_type)),
                self._void_pointer(key_data),
                self._void_pointer(value_data),
                count,
            ),
            name="map",
        )
        for value, kind in held:
            self._release_managed(value, kind)  # type: ignore[attr-defined]
        for key, value, key_value, value_value in owned_values:
            if not self._junction_expression_is_borrowed(key):
                if key.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(key_value, key_type)  # type: ignore[attr-defined]
                else:
                    self._forget_expression_temporary(key_value)  # type: ignore[attr-defined]
                    self._release_managed(key_value, key_type)
            if not self._junction_expression_is_borrowed(value):
                if value.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value_value, value_type)  # type: ignore[attr-defined]
                else:
                    self._forget_expression_temporary(value_value)  # type: ignore[attr-defined]
                    self._release_managed(value_value, value_type)
        if rows:
            self._release_literal_rows(rows)  # type: ignore[attr-defined]
        return result

    def _release_lists(self) -> None:
        runtime = self.module.globals.get("sigil_list_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)), name="sigil_list_release"
        )
        for slot, _ in self._list_locals:
            self._builder.call(runtime, (self._builder.load(slot, name="list_to_release"),))
        self._release_sets()

    def _release_sets(self) -> None:
        runtime = self.module.globals.get("sigil_set_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)), name="sigil_set_release"
        )
        for slot, _ in self._set_locals:
            self._builder.call(runtime, (self._builder.load(slot, name="set_to_release"),))
        self._release_maps()
        self._release_classes()
        for slot, semantic_type in self._option_locals:
            self._release_slot(slot, semantic_type, "option_to_release")  # type: ignore[attr-defined]
        self._release_closures()

    def _release_maps(self) -> None:
        runtime = self.module.globals.get("sigil_map_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)), name="sigil_map_release"
        )
        for slot, _ in self._map_locals:
            self._builder.call(runtime, (self._builder.load(slot, name="map_to_release"),))

    def _release_closures(self) -> None:
        if not self._closure_locals:
            return
        runtime = self.module.globals.get("sigil_closure_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)), name="sigil_closure_release"
        )
        for slot in self._closure_locals.values():
            self._release_closure_slot(slot, runtime)

    def _release_closure_slot(self, slot, runtime=None) -> None:
        if runtime is None:
            runtime = self.module.globals.get("sigil_closure_release") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)), name="sigil_closure_release"
            )
        closure = self._builder.load(slot, name="closure_to_release")
        environment = self._builder.extract_value(closure, 1, name="environment_to_release")
        self._builder.call(runtime, (environment,))

    def _release_classes(self) -> None:
        if not self._class_locals:
            return
        runtime = self.module.globals.get("sigil_class_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)), name="sigil_class_release"
        )
        for slot, _ in self._class_locals:
            object_pointer = self._builder.bitcast(
                self._builder.load(slot, name="class_to_release"), ir.IntType(8).as_pointer()
            )
            self._builder.call(runtime, (object_pointer,))

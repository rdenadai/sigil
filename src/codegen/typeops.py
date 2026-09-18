"""Compiler-owned TypeOps descriptor emission."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.types import (
    BOOL,
    BYTE,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    STRING,
    ArrayType,
    ClassType,
    CollectionType,
    GenericType,
    RecordType,
    MapType,
    OptionType,
    SemanticType,
    TupleType,
)


class TypeOpsCodegenMixin:
    """Emit immutable descriptors for concrete scalar values."""

    def _type_ops_descriptor(self, semantic_type: SemanticType) -> ir.GlobalVariable:
        descriptor = self._type_ops_cache.get(semantic_type)
        if descriptor is not None:
            return descriptor

        if not self._type_ops_supported(semantic_type):
            raise self._error(f"TypeOps does not support '{semantic_type}' yet")
        self._ensure_type_ops_type()
        callbacks = self._emit_type_ops_callbacks(semantic_type)
        descriptor = ir.GlobalVariable(self.module, self._type_ops_type, name=f".sigil.typeops.{semantic_type}")
        descriptor.global_constant = True
        descriptor.linkage = "internal"
        descriptor.initializer = ir.Constant(
            self._type_ops_type,
            [
                ir.Constant(ir.IntType(64), self._type_ops_size(semantic_type)),
                ir.Constant(ir.IntType(64), self._type_ops_alignment(semantic_type)),
                *[callback.bitcast(ir.IntType(8).as_pointer()) for callback in callbacks],
            ],
        )
        self._type_ops_cache[semantic_type] = descriptor
        return descriptor

    def _type_ops_supported(self, semantic_type: SemanticType, seen: set[str] | None = None) -> bool:
        seen = set() if seen is None else seen
        return (
            semantic_type in {BOOL, BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, STRING}
            or (isinstance(semantic_type, ArrayType) and self._type_ops_supported(semantic_type.element, seen))
            or (isinstance(semantic_type, OptionType) and self._type_ops_supported(semantic_type.inner, seen))
            or (
                isinstance(semantic_type, TupleType)
                and all(self._type_ops_supported(element, seen) for element in semantic_type.elements)
            )
            or isinstance(semantic_type, (CollectionType, MapType, ClassType))
            or (isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ClassType))
            or (isinstance(semantic_type, RecordType) and self._record_typeops_supported(semantic_type, seen))
            or (
                isinstance(semantic_type, GenericType)
                and isinstance(semantic_type.base, RecordType)
                and self._record_typeops_supported(semantic_type, seen)
            )
        )

    def _record_typeops_supported(self, semantic_type: SemanticType, seen: set[str]) -> bool:
        layout_name = self._record_layout_name(semantic_type)
        if layout_name in seen:
            return False
        seen.add(layout_name)
        return all(
            self._type_ops_supported(field_type, seen) for field_type in self._record_field_types[layout_name].values()
        )

    def _emit_type_ops_callbacks(self, semantic_type: SemanticType) -> tuple[ir.Function, ...]:
        callbacks = self._type_ops_callbacks_cache.get(semantic_type)
        if callbacks is not None:
            return callbacks
        if semantic_type in {BOOL, BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, STRING}:
            callbacks = self._emit_scalar_type_ops(semantic_type)
        elif isinstance(semantic_type, ArrayType):
            callbacks = self._emit_array_type_ops(semantic_type)
        elif isinstance(semantic_type, OptionType):
            callbacks = self._emit_option_type_ops(semantic_type)
        elif isinstance(semantic_type, TupleType):
            callbacks = self._emit_tuple_type_ops(semantic_type)
        elif isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            layout_name = self._record_layout_name(semantic_type)
            fields = self._record_field_types[layout_name]
            callbacks = self._emit_sequence_type_ops(
                str(semantic_type),
                self._record_types[layout_name],
                [
                    (self._emit_type_ops_callbacks(field_type), index)
                    for field_name, index in self._record_fields[layout_name].items()
                    for field_type in [fields[field_name]]
                ],
            )
        elif isinstance(semantic_type, (CollectionType, MapType, ClassType)) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ClassType)
        ):
            callbacks = self._emit_handle_type_ops(semantic_type)
        else:
            raise self._error(f"TypeOps does not support '{semantic_type}' yet")
        self._type_ops_callbacks_cache[semantic_type] = callbacks
        return callbacks

    def _emit_array_type_ops(self, semantic_type: ArrayType) -> tuple[ir.Function, ...]:
        child = self._emit_type_ops_callbacks(semantic_type.element)
        value_type = self._type_ops_llvm_type(semantic_type)
        return self._emit_sequence_type_ops(
            str(semantic_type), value_type, [(child, index) for index in range(semantic_type.length)]
        )

    def _emit_tuple_type_ops(self, semantic_type: TupleType) -> tuple[ir.Function, ...]:
        value_type = self._type_ops_llvm_type(semantic_type)
        fields = [
            (self._emit_type_ops_callbacks(element), index) for index, element in enumerate(semantic_type.elements)
        ]
        return self._emit_sequence_type_ops(str(semantic_type), value_type, fields)

    def _emit_sequence_type_ops(
        self, suffix: str, value_type: ir.Type, fields: list[tuple[tuple[ir.Function, ...], int]]
    ) -> tuple[ir.Function, ...]:
        pointer = ir.IntType(8).as_pointer()

        copy = self._new_type_ops_function(f".sigil.typeops.{suffix}.copy", ir.VoidType(), (pointer, pointer))
        builder = ir.IRBuilder(copy.append_basic_block("entry"))
        for callbacks, index in fields:
            destination = self._field_pointer(builder, copy.args[0], value_type, index)
            source = self._field_pointer(builder, copy.args[1], value_type, index)
            builder.call(callbacks[0], (destination, source))
        builder.ret_void()

        retain = self._new_type_ops_function(f".sigil.typeops.{suffix}.retain", ir.VoidType(), (pointer,))
        builder = ir.IRBuilder(retain.append_basic_block("entry"))
        for callbacks, index in fields:
            builder.call(callbacks[1], (self._field_pointer(builder, retain.args[0], value_type, index),))
        builder.ret_void()

        release = self._new_type_ops_function(f".sigil.typeops.{suffix}.release", ir.VoidType(), (pointer,))
        builder = ir.IRBuilder(release.append_basic_block("entry"))
        for callbacks, index in fields:
            builder.call(callbacks[2], (self._field_pointer(builder, release.args[0], value_type, index),))
        builder.ret_void()

        freeze = self._new_type_ops_function(f".sigil.typeops.{suffix}.freeze", ir.IntType(1), (pointer,))
        builder = ir.IRBuilder(freeze.append_basic_block("entry"))
        result = builder.alloca(ir.IntType(1))
        builder.store(ir.Constant(ir.IntType(1), 1), result)
        for callbacks, index in fields:
            frozen = builder.call(callbacks[3], (self._field_pointer(builder, freeze.args[0], value_type, index),))
            builder.store(builder.and_(builder.load(result), frozen), result)
        builder.ret(builder.load(result))

        equal = self._new_type_ops_function(f".sigil.typeops.{suffix}.equal", ir.IntType(1), (pointer, pointer))
        builder = ir.IRBuilder(equal.append_basic_block("entry"))
        result = builder.alloca(ir.IntType(1))
        builder.store(ir.Constant(ir.IntType(1), 1), result)
        for callbacks, index in fields:
            same = builder.call(
                callbacks[4],
                (
                    self._field_pointer(builder, equal.args[0], value_type, index),
                    self._field_pointer(builder, equal.args[1], value_type, index),
                ),
            )
            builder.store(builder.and_(builder.load(result), same), result)
        builder.ret(builder.load(result))
        return copy, retain, release, freeze, equal

    def _emit_option_type_ops(self, semantic_type: OptionType) -> tuple[ir.Function, ...]:
        child = self._emit_type_ops_callbacks(semantic_type.inner)
        value_type = self._type_ops_llvm_type(semantic_type)
        pointer = ir.IntType(8).as_pointer()

        callbacks: list[ir.Function] = []
        for operation, index in (("copy", 0), ("retain", 1), ("release", 2), ("freeze", 3), ("equal", 4)):
            return_type = ir.VoidType() if operation != "freeze" and operation != "equal" else ir.IntType(1)
            arguments = (pointer, pointer) if operation in {"copy", "equal"} else (pointer,)
            function = self._new_type_ops_function(
                f".sigil.typeops.{semantic_type}.{operation}", return_type, arguments
            )
            builder = ir.IRBuilder(function.append_basic_block("entry"))
            left = function.args[0]
            source = function.args[1] if operation == "copy" else left
            tag = builder.load(self._typed_field_pointer(builder, source, value_type, 0))
            payload = self._field_pointer(builder, source, value_type, 1)
            if operation == "copy":
                builder.store(tag, self._typed_field_pointer(builder, function.args[0], value_type, 0))
                self._emit_option_branch(
                    builder,
                    tag,
                    child[0],
                    self._field_pointer(builder, function.args[0], value_type, 1),
                    payload,
                )
                builder.ret_void()
            elif operation in {"retain", "release"}:
                self._emit_option_branch(builder, tag, child[index], payload, None)
                builder.ret_void()
            elif operation == "freeze":
                merge = self._emit_option_branch(builder, tag, child[index], payload, None, returns_value=True)
                builder.ret(merge)
            else:
                right_tag = builder.load(self._typed_field_pointer(builder, function.args[1], value_type, 0))
                same_tag = builder.icmp_unsigned("==", tag, right_tag)
                same_block = builder.append_basic_block("same_tag")
                mismatch_block = builder.append_basic_block("different_tag")
                merge_block = builder.append_basic_block("equal_merge")
                builder.cbranch(same_tag, same_block, mismatch_block)
                builder.position_at_end(same_block)
                present_block = builder.append_basic_block("both_present")
                absent_block = builder.append_basic_block("both_absent")
                builder.cbranch(tag, present_block, absent_block)
                builder.position_at_end(present_block)
                present_equal = builder.call(
                    child[index],
                    (payload, self._field_pointer(builder, function.args[1], value_type, 1)),
                )
                builder.branch(merge_block)
                builder.position_at_end(absent_block)
                builder.branch(merge_block)
                builder.position_at_end(mismatch_block)
                builder.branch(merge_block)
                builder.position_at_end(merge_block)
                result = builder.phi(ir.IntType(1))
                result.add_incoming(present_equal, present_block)
                result.add_incoming(ir.Constant(ir.IntType(1), 1), absent_block)
                result.add_incoming(ir.Constant(ir.IntType(1), 0), mismatch_block)
                builder.ret(result)
            callbacks.append(function)
        return tuple(callbacks)

    def _emit_handle_type_ops(self, semantic_type: SemanticType) -> tuple[ir.Function, ...]:
        pointer = ir.IntType(8).as_pointer()
        value_type = self._type_ops_llvm_type(semantic_type)
        suffix = str(semantic_type)
        copy = self._new_type_ops_function(f".sigil.typeops.{suffix}.copy", ir.VoidType(), (pointer, pointer))
        builder = ir.IRBuilder(copy.append_basic_block("entry"))
        destination = builder.bitcast(copy.args[0], value_type.as_pointer())
        source = builder.bitcast(copy.args[1], value_type.as_pointer())
        builder.store(builder.load(source), destination)
        builder.ret_void()

        retain, release = (
            self._new_type_ops_function(f".sigil.typeops.{suffix}.{operation}", ir.VoidType(), (pointer,))
            for operation in ("retain", "release")
        )
        runtime_name = self._handle_runtime_name(semantic_type, "retain")
        runtime = self.module.globals.get(runtime_name) or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name=runtime_name
        )
        builder = ir.IRBuilder(retain.append_basic_block("entry"))
        builder.call(runtime, (builder.load(builder.bitcast(retain.args[0], value_type.as_pointer())),))
        builder.ret_void()
        runtime_name = self._handle_runtime_name(semantic_type, "release")
        runtime = self.module.globals.get(runtime_name) or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name=runtime_name
        )
        builder = ir.IRBuilder(release.append_basic_block("entry"))
        builder.call(runtime, (builder.load(builder.bitcast(release.args[0], value_type.as_pointer())),))
        builder.ret_void()

        freeze = self._new_type_ops_function(f".sigil.typeops.{suffix}.freeze", ir.IntType(1), (pointer,))
        builder = ir.IRBuilder(freeze.append_basic_block("entry"))
        if isinstance(semantic_type, (CollectionType, MapType)):
            runtime_name = self._handle_runtime_name(semantic_type, "freeze")
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(ir.IntType(8), (pointer,)), name=runtime_name
            )
            result = builder.call(runtime, (builder.load(builder.bitcast(freeze.args[0], value_type.as_pointer())),))
            result = builder.icmp_unsigned("!=", result, ir.Constant(ir.IntType(8), 0))
        else:
            result = ir.Constant(ir.IntType(1), 1)
        builder.ret(result)

        equal = self._new_type_ops_function(f".sigil.typeops.{suffix}.equal", ir.IntType(1), (pointer, pointer))
        builder = ir.IRBuilder(equal.append_basic_block("entry"))
        left = builder.load(builder.bitcast(equal.args[0], value_type.as_pointer()))
        right = builder.load(builder.bitcast(equal.args[1], value_type.as_pointer()))
        builder.ret(builder.icmp_unsigned("==", left, right))
        return copy, retain, release, freeze, equal

    @staticmethod
    def _handle_runtime_name(semantic_type: SemanticType, operation: str) -> str:
        if isinstance(semantic_type, MapType):
            kind = "map"
        elif isinstance(semantic_type, CollectionType):
            kind = semantic_type.name.split("[", 1)[0]
        else:
            kind = "class"
        return f"sigil_{kind}_{operation}"

    def _emit_option_branch(
        self,
        builder: ir.IRBuilder,
        tag: ir.Value,
        callback: ir.Function,
        left: ir.Value,
        right: ir.Value | None,
        *,
        returns_value: bool = False,
    ) -> ir.Value:
        present = builder.append_basic_block("present")
        absent = builder.append_basic_block("absent")
        merge = builder.append_basic_block("merge")
        builder.cbranch(tag, present, absent)
        builder.position_at_end(present)
        arguments = (left, right) if right is not None else (left,)
        value = builder.call(callback, arguments)
        builder.branch(merge)
        builder.position_at_end(absent)
        absent_value = ir.Constant(ir.IntType(1), 1) if returns_value else None
        builder.branch(merge)
        builder.position_at_end(merge)
        if returns_value:
            result = builder.phi(ir.IntType(1))
            result.add_incoming(value, present)
            result.add_incoming(absent_value, absent)
            return result
        return ir.Constant(ir.IntType(1), 1)

    def _typed_field_pointer(self, builder: ir.IRBuilder, value: ir.Value, value_type: ir.Type, index: int) -> ir.Value:
        pointer = builder.bitcast(value, value_type.as_pointer())
        return builder.gep(pointer, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)])

    def _field_pointer(self, builder: ir.IRBuilder, value: ir.Value, value_type: ir.Type, index: int) -> ir.Value:
        return builder.bitcast(self._typed_field_pointer(builder, value, value_type, index), ir.IntType(8).as_pointer())

    def _ensure_type_ops_type(self) -> None:
        if self._type_ops_type is not None:
            return
        self._type_ops_type = self.module.context.get_identified_type("sigil.type_ops")
        if self._type_ops_type.is_opaque:
            pointer = ir.IntType(8).as_pointer()
            self._type_ops_type.set_body(ir.IntType(64), ir.IntType(64), pointer, pointer, pointer, pointer, pointer)

    def _emit_scalar_type_ops(self, semantic_type: SemanticType) -> tuple[ir.Function, ...]:
        suffix = str(semantic_type)
        value_type = self._type_ops_llvm_type(semantic_type)
        pointer = ir.IntType(8).as_pointer()

        copy = self._new_type_ops_function(f".sigil.typeops.{suffix}.copy", ir.VoidType(), (pointer, pointer))
        copy_builder = ir.IRBuilder(copy.append_basic_block("entry"))
        source = copy_builder.bitcast(copy.args[1], value_type.as_pointer())
        destination = copy_builder.bitcast(copy.args[0], value_type.as_pointer())
        copy_builder.store(copy_builder.load(source), destination)
        copy_builder.ret_void()

        retain = self._new_type_ops_function(f".sigil.typeops.{suffix}.retain", ir.VoidType(), (pointer,))
        ir.IRBuilder(retain.append_basic_block("entry")).ret_void()
        release = self._new_type_ops_function(f".sigil.typeops.{suffix}.release", ir.VoidType(), (pointer,))
        ir.IRBuilder(release.append_basic_block("entry")).ret_void()

        freeze = self._new_type_ops_function(f".sigil.typeops.{suffix}.freeze", ir.IntType(1), (pointer,))
        ir.IRBuilder(freeze.append_basic_block("entry")).ret(ir.Constant(ir.IntType(1), 1))

        equal = self._new_type_ops_function(f".sigil.typeops.{suffix}.equal", ir.IntType(1), (pointer, pointer))
        equal_builder = ir.IRBuilder(equal.append_basic_block("entry"))
        left = equal_builder.load(equal_builder.bitcast(equal.args[0], value_type.as_pointer()))
        right = equal_builder.load(equal_builder.bitcast(equal.args[1], value_type.as_pointer()))
        predicate = "oeq" if isinstance(value_type, (ir.FloatType, ir.DoubleType)) else "=="
        if semantic_type == STRING:
            strcmp = self.module.globals.get("strcmp") or ir.Function(
                self.module, ir.FunctionType(ir.IntType(32), (pointer, pointer)), name="strcmp"
            )
            comparison = equal_builder.icmp_signed(
                "==", equal_builder.call(strcmp, (left, right)), ir.Constant(ir.IntType(32), 0)
            )
        else:
            comparison = (
                equal_builder.fcmp_ordered(predicate, left, right)
                if predicate == "oeq"
                else equal_builder.icmp_unsigned("==", left, right)
            )
        equal_builder.ret(comparison)
        return copy, retain, release, freeze, equal

    def _new_type_ops_function(self, name: str, return_type: ir.Type, arguments: tuple[ir.Type, ...]) -> ir.Function:
        existing = self.module.globals.get(name)
        if isinstance(existing, ir.Function):
            return existing
        return ir.Function(self.module, ir.FunctionType(return_type, arguments), name=name)

    @staticmethod
    def _type_ops_size(semantic_type: SemanticType) -> int:
        if isinstance(semantic_type, ArrayType):
            return TypeOpsCodegenMixin._round_up(
                TypeOpsCodegenMixin._type_ops_size(semantic_type.element) * semantic_type.length,
                TypeOpsCodegenMixin._type_ops_alignment(semantic_type),
            )
        if isinstance(semantic_type, OptionType):
            return TypeOpsCodegenMixin._round_up(
                1, TypeOpsCodegenMixin._type_ops_alignment(semantic_type.inner)
            ) + TypeOpsCodegenMixin._type_ops_size(semantic_type.inner)
        if isinstance(semantic_type, TupleType):
            offset = 0
            for element in semantic_type.elements:
                alignment = TypeOpsCodegenMixin._type_ops_alignment(element)
                offset = TypeOpsCodegenMixin._round_up(offset, alignment) + TypeOpsCodegenMixin._type_ops_size(element)
            return TypeOpsCodegenMixin._round_up(offset, TypeOpsCodegenMixin._type_ops_alignment(semantic_type))
        if semantic_type == STRING:
            return 8
        if semantic_type in {BOOL, BYTE, INT8}:
            return 1
        if semantic_type in {INT32, FLOAT32}:
            return 4
        return 8

    @staticmethod
    def _type_ops_alignment(semantic_type: SemanticType) -> int:
        if isinstance(semantic_type, ArrayType):
            return TypeOpsCodegenMixin._type_ops_alignment(semantic_type.element)
        if isinstance(semantic_type, OptionType):
            return max(1, TypeOpsCodegenMixin._type_ops_alignment(semantic_type.inner))
        if isinstance(semantic_type, TupleType):
            return max(
                (TypeOpsCodegenMixin._type_ops_alignment(element) for element in semantic_type.elements), default=1
            )
        return TypeOpsCodegenMixin._type_ops_size(semantic_type)

    @staticmethod
    def _round_up(value: int, alignment: int) -> int:
        return (value + alignment - 1) // alignment * alignment

    @staticmethod
    def _type_ops_llvm_type(semantic_type: SemanticType) -> ir.Type:
        if semantic_type == STRING:
            return ir.IntType(8).as_pointer()
        if semantic_type in {BOOL, BYTE, INT8}:
            return ir.IntType(8)
        if semantic_type == INT32:
            return ir.IntType(32)
        if semantic_type == INT64:
            return ir.IntType(64)
        if semantic_type == FLOAT32:
            return ir.FloatType()
        if isinstance(semantic_type, ArrayType):
            return ir.ArrayType(TypeOpsCodegenMixin._type_ops_llvm_type(semantic_type.element), semantic_type.length)
        if isinstance(semantic_type, OptionType):
            return ir.LiteralStructType([ir.IntType(1), TypeOpsCodegenMixin._type_ops_llvm_type(semantic_type.inner)])
        if isinstance(semantic_type, TupleType):
            return ir.LiteralStructType(
                [TypeOpsCodegenMixin._type_ops_llvm_type(element) for element in semantic_type.elements]
            )
        if isinstance(semantic_type, (CollectionType, MapType, ClassType)) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ClassType)
        ):
            return ir.IntType(8).as_pointer()
        if isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            return ir.IntType(8).as_pointer()
        return ir.DoubleType()

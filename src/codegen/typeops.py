"""Compiler-owned TypeOps descriptor emission."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol
from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    STRING,
    ArrayType,
    ClassType,
    CollectionType,
    GenericType,
    RecordType,
    MapType,
    OptionType,
    ResultType,
    SemanticType,
    TupleType,
    IteratorType,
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
                ir.Constant(ir.IntType(8), int(self._type_ops_copy_owns(semantic_type))),
                *[callback.bitcast(ir.IntType(8).as_pointer()) for callback in callbacks[:-1]],
                callbacks[-1].bitcast(ir.IntType(8).as_pointer()),
            ],
        )
        self._type_ops_cache[semantic_type] = descriptor
        return descriptor

    def _type_ops_supported(self, semantic_type: SemanticType, seen: set[str] | None = None) -> bool:
        seen = set() if seen is None else seen
        return (
            semantic_type in {NONE, BOOL, BYTE, CHAR, INT8, INT32, INT64, FLOAT32, FLOAT64, STRING}
            or (isinstance(semantic_type, ArrayType) and self._type_ops_supported(semantic_type.element, seen))
            or (isinstance(semantic_type, OptionType) and self._type_ops_supported(semantic_type.inner, seen))
            or (
                isinstance(semantic_type, ResultType)
                and self._type_ops_supported(semantic_type.success, seen)
                and self._type_ops_supported(semantic_type.error, seen)
            )
            or (
                isinstance(semantic_type, TupleType)
                and all(self._type_ops_supported(element, seen) for element in semantic_type.elements)
            )
            or isinstance(semantic_type, IteratorType)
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
        try:
            return all(
                self._type_ops_supported(field_type, seen)
                for field_type in self._record_field_types[layout_name].values()
            )
        finally:
            seen.remove(layout_name)

    def _type_ops_copy_owns(self, semantic_type: SemanticType) -> bool:
        if isinstance(semantic_type, (CollectionType, MapType, RecordType)) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            return True
        if isinstance(semantic_type, ClassType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ClassType)
        ):
            return True
        if isinstance(semantic_type, TupleType) and semantic_type.variadic:
            return True
        if isinstance(semantic_type, IteratorType):
            return True
        if isinstance(semantic_type, ArrayType):
            return True
        if isinstance(semantic_type, OptionType):
            return self._type_ops_copy_owns(semantic_type.inner)
        if isinstance(semantic_type, ResultType):
            return self._type_ops_copy_owns(semantic_type.success) or self._type_ops_copy_owns(semantic_type.error)
        if isinstance(semantic_type, TupleType):
            return any(self._type_ops_copy_owns(element) for element in semantic_type.elements)
        return False

    def _emit_type_ops_callbacks(self, semantic_type: SemanticType) -> tuple[ir.Function, ...]:
        callbacks = self._type_ops_callbacks_cache.get(semantic_type)
        if callbacks is not None:
            return callbacks
        if semantic_type in {NONE, BOOL, BYTE, CHAR, INT8, INT32, INT64, FLOAT32, FLOAT64, STRING}:
            callbacks = self._emit_scalar_type_ops(semantic_type)
        elif isinstance(semantic_type, ArrayType):
            callbacks = self._emit_handle_type_ops(semantic_type)
        elif isinstance(semantic_type, OptionType):
            callbacks = self._emit_option_type_ops(semantic_type)
        elif isinstance(semantic_type, ResultType):
            callbacks = self._emit_result_type_ops(semantic_type)
        elif isinstance(semantic_type, TupleType):
            callbacks = (
                self._emit_handle_type_ops(semantic_type)
                if semantic_type.variadic
                else self._emit_tuple_type_ops(semantic_type)
            )
        elif isinstance(semantic_type, IteratorType):
            callbacks = self._emit_handle_type_ops(semantic_type)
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
        content_equal = self._emit_content_equal(semantic_type, callbacks)
        callbacks = (*callbacks, content_equal)
        self._type_ops_callbacks_cache[semantic_type] = callbacks
        return callbacks

    def _emit_content_equal(self, semantic_type: SemanticType, callbacks: tuple[ir.Function, ...]) -> ir.Function:
        if isinstance(semantic_type, ClassType) and semantic_type.name == "PipelineError":
            function = self._new_type_ops_function(
                f".sigil.typeops.{semantic_type}.content_equal",
                ir.IntType(1),
                (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer()),
            )
            builder = ir.IRBuilder(function.append_basic_block("entry"))
            builder.ret(builder.call(callbacks[4], function.args))
            return function
        if isinstance(semantic_type, ClassType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ClassType)
        ):
            return self._emit_class_content_equal(semantic_type)
        if isinstance(semantic_type, OptionType):
            return self._emit_option_content_equal(semantic_type)
        if isinstance(semantic_type, ResultType):
            return self._emit_result_content_equal(semantic_type)
        if isinstance(semantic_type, TupleType) and not semantic_type.variadic:
            fields = [
                (self._emit_type_ops_callbacks(element), index) for index, element in enumerate(semantic_type.elements)
            ]
            return self._emit_sequence_content_equal(
                str(semantic_type), self._type_ops_llvm_type(semantic_type), fields
            )
        if isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            layout_name = self._record_layout_name(semantic_type)
            fields = [
                (self._emit_type_ops_callbacks(field_type), index)
                for field_name, index in self._record_fields[layout_name].items()
                for field_type in (self._record_field_types[layout_name][field_name],)
            ]
            return self._emit_sequence_content_equal(str(semantic_type), self._record_types[layout_name], fields)
        if isinstance(semantic_type, (ArrayType, CollectionType, MapType)) or (
            isinstance(semantic_type, TupleType) and semantic_type.variadic
        ):
            pointer = ir.IntType(8).as_pointer()
            function = self._new_type_ops_function(
                f".sigil.typeops.{semantic_type}.content_equal", ir.IntType(1), (pointer, pointer)
            )
            builder = ir.IRBuilder(function.append_basic_block("entry"))
            runtime_name = self._handle_runtime_name(semantic_type, "content_equals")
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(ir.IntType(1), (pointer, pointer)), name=runtime_name
            )
            value_type = self._type_ops_llvm_type(semantic_type)
            left = builder.load(builder.bitcast(function.args[0], value_type.as_pointer()))
            right = builder.load(builder.bitcast(function.args[1], value_type.as_pointer()))
            builder.ret(builder.call(runtime, (left, right)))
            return function
        return callbacks[4]

    def _emit_sequence_content_equal(
        self, suffix: str, value_type: ir.Type, fields: list[tuple[tuple[ir.Function, ...], int]]
    ) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        function = self._new_type_ops_function(
            f".sigil.typeops.{suffix}.content_equal", ir.IntType(1), (pointer, pointer)
        )
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        result = ir.Constant(ir.IntType(1), 1)
        for callbacks, index in fields:
            same = builder.call(
                callbacks[6],
                (
                    self._field_pointer(builder, function.args[0], value_type, index),
                    self._field_pointer(builder, function.args[1], value_type, index),
                ),
            )
            result = builder.and_(result, same)
        builder.ret(result)
        return function

    def _emit_option_content_equal(self, semantic_type: OptionType) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        value_type = self._type_ops_llvm_type(semantic_type)
        child = self._emit_type_ops_callbacks(semantic_type.inner)
        function = self._new_type_ops_function(
            f".sigil.typeops.{semantic_type}.content_equal", ir.IntType(1), (pointer, pointer)
        )
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        left_tag = builder.load(self._typed_field_pointer(builder, function.args[0], value_type, 0))
        right_tag = builder.load(self._typed_field_pointer(builder, function.args[1], value_type, 0))
        same_tag = builder.icmp_unsigned("==", left_tag, right_tag)
        same_block = function.append_basic_block("same_tag")
        different_block = function.append_basic_block("different_tag")
        present_block = function.append_basic_block("both_present")
        absent_block = function.append_basic_block("both_absent")
        merge_block = function.append_basic_block("merge")
        builder.cbranch(same_tag, same_block, different_block)
        builder.position_at_end(same_block)
        builder.cbranch(left_tag, present_block, absent_block)
        builder.position_at_end(present_block)
        present_equal = builder.call(
            child[6],
            (
                self._field_pointer(builder, function.args[0], value_type, 1),
                self._field_pointer(builder, function.args[1], value_type, 1),
            ),
        )
        builder.branch(merge_block)
        builder.position_at_end(absent_block)
        builder.branch(merge_block)
        builder.position_at_end(different_block)
        builder.branch(merge_block)
        builder.position_at_end(merge_block)
        result = builder.phi(ir.IntType(1))
        result.add_incoming(present_equal, present_block)
        result.add_incoming(ir.Constant(ir.IntType(1), 1), absent_block)
        result.add_incoming(ir.Constant(ir.IntType(1), 0), different_block)
        builder.ret(result)
        return function

    def _emit_result_content_equal(self, semantic_type: ResultType) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        value_type = self._type_ops_llvm_type(semantic_type)
        success = self._emit_type_ops_callbacks(semantic_type.success)
        error = self._emit_type_ops_callbacks(semantic_type.error)
        function = self._new_type_ops_function(
            f".sigil.typeops.{semantic_type}.content_equal", ir.IntType(1), (pointer, pointer)
        )
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        left_tag = builder.load(self._typed_field_pointer(builder, function.args[0], value_type, 0))
        right_tag = builder.load(self._typed_field_pointer(builder, function.args[1], value_type, 0))
        same_tag = builder.icmp_unsigned("==", left_tag, right_tag)
        same_block = function.append_basic_block("same_tag")
        different_block = function.append_basic_block("different_tag")
        success_block = function.append_basic_block("success")
        error_block = function.append_basic_block("error")
        merge_block = function.append_basic_block("merge")
        builder.cbranch(same_tag, same_block, different_block)
        builder.position_at_end(same_block)
        builder.cbranch(
            builder.icmp_unsigned("==", left_tag, ir.Constant(ir.IntType(8), 1)), success_block, error_block
        )
        builder.position_at_end(success_block)
        success_equal = builder.call(
            success[6],
            (
                self._field_pointer(builder, function.args[0], value_type, 1),
                self._field_pointer(builder, function.args[1], value_type, 1),
            ),
        )
        builder.branch(merge_block)
        builder.position_at_end(error_block)
        error_equal = builder.call(
            error[6],
            (
                self._field_pointer(builder, function.args[0], value_type, 2),
                self._field_pointer(builder, function.args[1], value_type, 2),
            ),
        )
        builder.branch(merge_block)
        builder.position_at_end(different_block)
        builder.branch(merge_block)
        builder.position_at_end(merge_block)
        result = builder.phi(ir.IntType(1))
        result.add_incoming(success_equal, success_block)
        result.add_incoming(error_equal, error_block)
        result.add_incoming(ir.Constant(ir.IntType(1), 0), different_block)
        builder.ret(result)
        return function

    def _emit_class_content_equal(self, semantic_type: SemanticType) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        function = self._new_type_ops_function(
            f".sigil.typeops.{semantic_type}.content_equal", ir.IntType(1), (pointer, pointer)
        )
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        static_name = semantic_type.name if isinstance(semantic_type, ClassType) else semantic_type.base.name
        static_layout = (
            semantic_type.name
            if isinstance(semantic_type, ClassType)
            else self._specialized_class_name(semantic_type.base.name, semantic_type.arguments)
        )
        static_type = self._class_types[static_layout]
        left = builder.load(builder.bitcast(function.args[0], pointer.as_pointer()))
        right = builder.load(builder.bitcast(function.args[1], pointer.as_pointer()))
        left_static = builder.bitcast(left, static_type.as_pointer())
        right_static = builder.bitcast(right, static_type.as_pointer())
        left_identity = builder.load(
            builder.gep(left_static, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2)])
        )
        right_identity = builder.load(
            builder.gep(right_static, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2)])
        )
        identities_match = builder.icmp_unsigned("==", left_identity, right_identity)
        left_vtable_pointer = builder.gep(left_static, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 1)])
        left_vtable = builder.bitcast(builder.load(left_vtable_pointer), pointer)
        false_block = function.append_basic_block("different_identity")
        merge_block = function.append_basic_block("content_equal_merge")
        candidates = []
        for candidate_name in self._vtable_globals:
            symbol = self._analysis["symbols"].get(candidate_name.split(".", 1)[0])
            if candidate_name == static_layout or (isinstance(symbol, ClassSymbol) and static_name in symbol.mro):
                candidates.append(candidate_name)
        check_blocks = [function.append_basic_block(f"content_equal_check_{index}") for index in range(len(candidates))]
        compare_blocks = [function.append_basic_block(f"content_equal_compare_{index}") for index in candidates]
        builder.cbranch(identities_match, check_blocks[0] if check_blocks else false_block, false_block)
        equal_values = []
        for index, candidate_name in enumerate(candidates):
            builder.position_at_end(check_blocks[index])
            candidate_vtable = self._vtable_globals[candidate_name].bitcast(pointer)
            matches = builder.icmp_unsigned("==", left_vtable, candidate_vtable)
            next_block = check_blocks[index + 1] if index + 1 < len(candidates) else false_block
            builder.cbranch(matches, compare_blocks[index], next_block)

            builder.position_at_end(compare_blocks[index])
            candidate_type = self._class_types[candidate_name]
            left_candidate = builder.bitcast(left, candidate_type.as_pointer())
            right_candidate = builder.bitcast(right, candidate_type.as_pointer())
            equal = ir.Constant(ir.IntType(1), 1)
            for field_name, field_type in self._class_field_types[candidate_name].items():
                field_index = self._class_fields[candidate_name][field_name] + 3
                left_field = builder.gep(
                    left_candidate, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), field_index)]
                )
                right_field = builder.gep(
                    right_candidate, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), field_index)]
                )
                field_callbacks = self._emit_type_ops_callbacks(field_type)
                same = builder.call(
                    field_callbacks[6], (builder.bitcast(left_field, pointer), builder.bitcast(right_field, pointer))
                )
                equal = builder.and_(equal, same)
            builder.branch(merge_block)
            equal_values.append((equal, compare_blocks[index]))

        builder.position_at_end(false_block)
        builder.branch(merge_block)
        builder.position_at_end(merge_block)
        result = builder.phi(ir.IntType(1), name="class_content_equal")
        result.add_incoming(ir.Constant(ir.IntType(1), 0), false_block)
        for equal, block in equal_values:
            result.add_incoming(equal, block)
        builder.ret(result)
        return function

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
        hash_function = self._emit_sequence_hash(suffix, value_type, fields)
        return copy, retain, release, freeze, equal, hash_function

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
        hash_function = self._new_type_ops_function(f".sigil.typeops.{semantic_type}.hash", ir.IntType(64), (pointer,))
        builder = ir.IRBuilder(hash_function.append_basic_block("entry"))
        present = builder.load(self._typed_field_pointer(builder, hash_function.args[0], value_type, 0))
        present_block = hash_function.append_basic_block("present")
        absent_block = hash_function.append_basic_block("absent")
        merge_block = hash_function.append_basic_block("merge")
        builder.cbranch(present, present_block, absent_block)
        builder.position_at_end(present_block)
        payload = self._field_pointer(builder, hash_function.args[0], value_type, 1)
        present_hash = builder.call(child[5], (payload,))
        builder.branch(merge_block)
        builder.position_at_end(absent_block)
        absent_hash = ir.Constant(ir.IntType(64), 0)
        builder.branch(merge_block)
        builder.position_at_end(merge_block)
        payload_hash = builder.phi(ir.IntType(64))
        payload_hash.add_incoming(present_hash, present_block)
        payload_hash.add_incoming(absent_hash, absent_block)
        builder.ret(builder.xor(payload_hash, builder.zext(present, ir.IntType(64))))
        return (*callbacks, hash_function)

    def _emit_result_type_ops(self, semantic_type: ResultType) -> tuple[ir.Function, ...]:
        success_callbacks = self._emit_type_ops_callbacks(semantic_type.success)
        error_callbacks = self._emit_type_ops_callbacks(semantic_type.error)
        value_type = self._type_ops_llvm_type(semantic_type)
        pointer = ir.IntType(8).as_pointer()

        callbacks: list[ir.Function] = []
        for operation, index in (("copy", 0), ("retain", 1), ("release", 2), ("freeze", 3)):
            return_type = ir.VoidType() if operation != "freeze" else ir.IntType(1)
            arguments = (pointer, pointer) if operation == "copy" else (pointer,)
            function = self._new_type_ops_function(
                f".sigil.typeops.{semantic_type}.{operation}", return_type, arguments
            )
            builder = ir.IRBuilder(function.append_basic_block("entry"))
            source = function.args[1] if operation == "copy" else function.args[0]
            tag = builder.load(self._typed_field_pointer(builder, source, value_type, 0))
            if operation == "copy":
                builder.store(ir.Constant(value_type, None), builder.bitcast(function.args[0], value_type.as_pointer()))
            success_block = function.append_basic_block("ok")
            error_block = function.append_basic_block("err")
            merge_block = function.append_basic_block("merge")
            builder.cbranch(builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1)), success_block, error_block)
            builder.position_at_end(success_block)
            success_result = None
            error_result = None
            if operation == "copy":
                destination = self._field_pointer(builder, function.args[0], value_type, 1)
                source_field = self._field_pointer(builder, source, value_type, 1)
                builder.call(success_callbacks[index], (destination, source_field))
            else:
                field = self._field_pointer(builder, source, value_type, 1)
                success_result = builder.call(success_callbacks[index], (field,))
            builder.branch(merge_block)
            builder.position_at_end(error_block)
            if operation == "copy":
                destination = self._field_pointer(builder, function.args[0], value_type, 2)
                source_field = self._field_pointer(builder, source, value_type, 2)
                builder.call(error_callbacks[index], (destination, source_field))
            else:
                field = self._field_pointer(builder, source, value_type, 2)
                error_result = builder.call(error_callbacks[index], (field,))
            builder.branch(merge_block)
            builder.position_at_end(merge_block)
            if operation == "copy":
                builder.store(
                    tag,
                    self._typed_field_pointer(builder, function.args[0], value_type, 0),
                )
                builder.ret_void()
            else:
                if operation == "freeze":
                    result_value = builder.phi(ir.IntType(1))
                    result_value.add_incoming(success_result, success_block)
                    result_value.add_incoming(error_result, error_block)
                    builder.ret(result_value)
                else:
                    builder.ret_void()
            callbacks.append(function)

        equal = self._new_type_ops_function(f".sigil.typeops.{semantic_type}.equal", ir.IntType(1), (pointer, pointer))
        builder = ir.IRBuilder(equal.append_basic_block("entry"))
        left_tag = builder.load(self._typed_field_pointer(builder, equal.args[0], value_type, 0))
        right_tag = builder.load(self._typed_field_pointer(builder, equal.args[1], value_type, 0))
        same_block = equal.append_basic_block("same_tag")
        different_block = equal.append_basic_block("different_tag")
        merge_block = equal.append_basic_block("merge")
        builder.cbranch(builder.icmp_unsigned("==", left_tag, right_tag), same_block, different_block)
        builder.position_at_end(same_block)
        ok_block = equal.append_basic_block("both_ok")
        err_block = equal.append_basic_block("both_err")
        builder.cbranch(builder.icmp_unsigned("==", left_tag, ir.Constant(ir.IntType(8), 1)), ok_block, err_block)
        builder.position_at_end(ok_block)
        ok_equal = builder.call(
            success_callbacks[4],
            (
                self._field_pointer(builder, equal.args[0], value_type, 1),
                self._field_pointer(builder, equal.args[1], value_type, 1),
            ),
        )
        builder.branch(merge_block)
        builder.position_at_end(err_block)
        err_equal = builder.call(
            error_callbacks[4],
            (
                self._field_pointer(builder, equal.args[0], value_type, 2),
                self._field_pointer(builder, equal.args[1], value_type, 2),
            ),
        )
        builder.branch(merge_block)
        builder.position_at_end(different_block)
        builder.branch(merge_block)
        builder.position_at_end(merge_block)
        equal_result = builder.phi(ir.IntType(1))
        equal_result.add_incoming(ok_equal, ok_block)
        equal_result.add_incoming(err_equal, err_block)
        equal_result.add_incoming(ir.Constant(ir.IntType(1), 0), different_block)
        builder.ret(equal_result)
        callbacks.append(equal)

        hash_function = self._new_type_ops_function(f".sigil.typeops.{semantic_type}.hash", ir.IntType(64), (pointer,))
        builder = ir.IRBuilder(hash_function.append_basic_block("entry"))
        tag = builder.load(self._typed_field_pointer(builder, hash_function.args[0], value_type, 0))
        ok_hash_block = hash_function.append_basic_block("ok")
        err_hash_block = hash_function.append_basic_block("err")
        merge_hash_block = hash_function.append_basic_block("merge")
        builder.cbranch(builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1)), ok_hash_block, err_hash_block)
        builder.position_at_end(ok_hash_block)
        ok_hash = builder.call(
            success_callbacks[5], (self._field_pointer(builder, hash_function.args[0], value_type, 1),)
        )
        builder.branch(merge_hash_block)
        builder.position_at_end(err_hash_block)
        err_hash = builder.call(
            error_callbacks[5], (self._field_pointer(builder, hash_function.args[0], value_type, 2),)
        )
        builder.branch(merge_hash_block)
        builder.position_at_end(merge_hash_block)
        hash_result = builder.phi(ir.IntType(64))
        hash_result.add_incoming(ok_hash, ok_hash_block)
        hash_result.add_incoming(err_hash, err_hash_block)
        builder.ret(builder.xor(hash_result, builder.zext(tag, ir.IntType(64))))
        callbacks.append(hash_function)
        return tuple(callbacks)

    def _emit_handle_type_ops(self, semantic_type: SemanticType) -> tuple[ir.Function, ...]:
        pointer = ir.IntType(8).as_pointer()
        value_type = self._type_ops_llvm_type(semantic_type)
        suffix = str(semantic_type)
        copy = self._new_type_ops_function(f".sigil.typeops.{suffix}.copy", ir.VoidType(), (pointer, pointer))
        builder = ir.IRBuilder(copy.append_basic_block("entry"))
        destination = builder.bitcast(copy.args[0], value_type.as_pointer())
        source = builder.bitcast(copy.args[1], value_type.as_pointer())
        if isinstance(semantic_type, IteratorType):
            runtime = self.module.globals.get("sigil_iterator_retain") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_iterator_retain"
            )
            copied = builder.load(source)
            builder.store(copied, destination)
            builder.call(runtime, (copied,))
        elif isinstance(semantic_type, ClassType) and semantic_type.name == "PipelineError":
            builder.store(builder.load(source), destination)
        elif isinstance(semantic_type, (ClassType, GenericType)) and (
            isinstance(semantic_type, ClassType) or isinstance(semantic_type.base, ClassType)
        ):
            malloc = self.module.globals.get("malloc") or ir.Function(
                self.module,
                ir.FunctionType(pointer, (ir.IntType(64),)),
                name="malloc",
            )
            freeze = self.module.globals.get("sigil_class_freeze") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_class_freeze"
            )
            static_name = semantic_type.name if isinstance(semantic_type, ClassType) else semantic_type.base.name
            static_layout = (
                semantic_type.name
                if isinstance(semantic_type, ClassType)
                else self._specialized_class_name(semantic_type.base.name, semantic_type.arguments)
            )
            candidates = []
            for candidate_name in self._vtable_globals:
                symbol = self._analysis["symbols"].get(candidate_name.split(".", 1)[0])
                if candidate_name == static_layout or (isinstance(symbol, ClassSymbol) and static_name in symbol.mro):
                    candidates.append(candidate_name)

            source_object = builder.bitcast(builder.load(source), self._class_types[static_layout].as_pointer())
            source_vtable_pointer = builder.gep(
                source_object, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 1)]
            )
            source_vtable = builder.bitcast(builder.load(source_vtable_pointer), pointer)
            merge_block = copy.append_basic_block("class_snapshot_merge")
            invalid_block = copy.append_basic_block("class_snapshot_invalid")
            check_blocks = [
                copy.append_basic_block(f"class_snapshot_check_{index}") for index in range(len(candidates))
            ]
            clone_blocks = [copy.append_basic_block(f"class_snapshot_clone_{index}") for index in candidates]
            builder.branch(check_blocks[0] if check_blocks else invalid_block)
            cloned_values = []
            for index, candidate_name in enumerate(candidates):
                builder.position_at_end(check_blocks[index])
                candidate_vtable = self._vtable_globals[candidate_name].bitcast(pointer)
                matches = builder.icmp_unsigned("==", source_vtable, candidate_vtable)
                next_block = check_blocks[index + 1] if index + 1 < len(candidates) else None
                builder.cbranch(matches, clone_blocks[index], next_block or invalid_block)

                builder.position_at_end(clone_blocks[index])
                candidate_type = self._class_types[candidate_name]
                source_candidate = builder.bitcast(builder.load(source), candidate_type.as_pointer())
                class_size = builder.ptrtoint(
                    builder.gep(ir.Constant(candidate_type.as_pointer(), None), [ir.Constant(ir.IntType(32), 1)]),
                    ir.IntType(64),
                )
                clone = builder.bitcast(builder.call(malloc, (class_size,)), candidate_type.as_pointer())
                builder.store(
                    ir.Constant(ir.IntType(64), 1),
                    builder.gep(clone, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)]),
                )
                builder.store(
                    self._vtable_globals[candidate_name],
                    builder.gep(clone, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 1)]),
                )
                clone_identity = builder.gep(clone, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2)])
                source_identity = builder.gep(
                    source_candidate, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2)]
                )
                builder.store(builder.load(source_identity), clone_identity)
                for field_name, field_type in self._class_field_types[candidate_name].items():
                    field_index = self._class_fields[candidate_name][field_name] + 3
                    destination_field = builder.gep(
                        clone, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), field_index)]
                    )
                    source_field = builder.gep(
                        source_candidate, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), field_index)]
                    )
                    field_callbacks = self._emit_type_ops_callbacks(field_type)
                    builder.call(
                        field_callbacks[0],
                        (builder.bitcast(destination_field, pointer), builder.bitcast(source_field, pointer)),
                    )
                builder.call(freeze, (builder.bitcast(clone, pointer),))
                clone_value = builder.bitcast(clone, pointer)
                builder.branch(merge_block)
                cloned_values.append((clone_value, clone_blocks[index]))

            builder.position_at_end(invalid_block)
            abort = self.module.globals.get("abort") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), ()), name="abort"
            )
            builder.call(abort, ())
            builder.unreachable()
            if candidates:
                builder.position_at_end(merge_block)
                clone_result = builder.phi(pointer, name="class_snapshot")
                for value, block in cloned_values:
                    clone_result.add_incoming(value, block)
                builder.store(clone_result, destination)
            else:
                builder.position_at_end(merge_block)
                builder.store(ir.Constant(pointer, None), destination)
        elif isinstance(semantic_type, (ArrayType, CollectionType, MapType)) or (
            isinstance(semantic_type, TupleType) and semantic_type.variadic
        ):
            runtime_name = self._handle_runtime_name(semantic_type, "copy_frozen")
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(value_type, (value_type,)), name=runtime_name
            )
            copied = builder.call(runtime, (builder.load(source),))
            builder.store(copied, destination)
        else:
            builder.store(builder.load(source), destination)
        builder.ret_void()

        retain, release = (
            self._new_type_ops_function(f".sigil.typeops.{suffix}.{operation}", ir.VoidType(), (pointer,))
            for operation in ("retain", "release")
        )
        if isinstance(semantic_type, ClassType) and semantic_type.name == "PipelineError":
            ir.IRBuilder(retain.append_basic_block("entry")).ret_void()
            ir.IRBuilder(release.append_basic_block("entry")).ret_void()
        else:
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
        if isinstance(semantic_type, (ArrayType, CollectionType, MapType)) or (
            isinstance(semantic_type, TupleType) and semantic_type.variadic
        ):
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
        if isinstance(semantic_type, ClassType) and semantic_type.name == "PipelineError":
            left_value = builder.load(builder.bitcast(equal.args[0], value_type.as_pointer()))
            right_value = builder.load(builder.bitcast(equal.args[1], value_type.as_pointer()))
            builder.ret(builder.icmp_unsigned("==", left_value, right_value))
            hash_function = self._new_type_ops_function(f".sigil.typeops.{suffix}.hash", ir.IntType(64), (pointer,))
            hash_builder = ir.IRBuilder(hash_function.append_basic_block("entry"))
            value = hash_builder.load(hash_builder.bitcast(hash_function.args[0], value_type.as_pointer()))
            hash_builder.ret(hash_builder.ptrtoint(value, ir.IntType(64)))
            return copy, retain, release, freeze, equal, hash_function
        if isinstance(semantic_type, (ClassType, GenericType)) and (
            isinstance(semantic_type, ClassType) or isinstance(semantic_type.base, ClassType)
        ):
            class_name = (
                semantic_type.name
                if isinstance(semantic_type, ClassType)
                else self._specialized_class_name(semantic_type.base.name, semantic_type.arguments)
            )
            class_type = self._class_types[class_name]
            left_value = builder.load(builder.bitcast(equal.args[0], value_type.as_pointer()))
            right_value = builder.load(builder.bitcast(equal.args[1], value_type.as_pointer()))
            left_object = builder.bitcast(left_value, class_type.as_pointer())
            right_object = builder.bitcast(right_value, class_type.as_pointer())
            left_identity = builder.load(
                builder.gep(left_object, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2)])
            )
            right_identity = builder.load(
                builder.gep(right_object, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2)])
            )
            builder.ret(builder.icmp_unsigned("==", left_identity, right_identity))
            hash_function = self._new_type_ops_function(f".sigil.typeops.{suffix}.hash", ir.IntType(64), (pointer,))
            hash_builder = ir.IRBuilder(hash_function.append_basic_block("entry"))
            value = hash_builder.load(hash_builder.bitcast(hash_function.args[0], value_type.as_pointer()))
            class_object = hash_builder.bitcast(value, class_type.as_pointer())
            identity_pointer = hash_builder.gep(
                class_object, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2)]
            )
            hash_builder.ret(hash_builder.load(identity_pointer))
            return copy, retain, release, freeze, equal, hash_function
        if isinstance(semantic_type, (ArrayType, CollectionType, MapType)) or (
            isinstance(semantic_type, TupleType) and semantic_type.variadic
        ):
            runtime_name = self._handle_runtime_name(semantic_type, "equals")
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(ir.IntType(1), (pointer, pointer)), name=runtime_name
            )
            builder.ret(
                builder.call(
                    runtime,
                    (
                        builder.load(builder.bitcast(equal.args[0], value_type.as_pointer())),
                        builder.load(builder.bitcast(equal.args[1], value_type.as_pointer())),
                    ),
                )
            )
            hash_function = self._new_type_ops_function(f".sigil.typeops.{suffix}.hash", ir.IntType(64), (pointer,))
            hash_builder = ir.IRBuilder(hash_function.append_basic_block("entry"))
            runtime_name = self._handle_runtime_name(semantic_type, "hash")
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(ir.IntType(64), (value_type,)), name=runtime_name
            )
            value = hash_builder.load(hash_builder.bitcast(hash_function.args[0], value_type.as_pointer()))
            hash_builder.ret(hash_builder.call(runtime, (value,)))
            return copy, retain, release, freeze, equal, hash_function
        left = builder.load(builder.bitcast(equal.args[0], value_type.as_pointer()))
        right = builder.load(builder.bitcast(equal.args[1], value_type.as_pointer()))
        builder.ret(builder.icmp_unsigned("==", left, right))
        hash_function = self._new_type_ops_function(f".sigil.typeops.{suffix}.hash", ir.IntType(64), (pointer,))
        hash_builder = ir.IRBuilder(hash_function.append_basic_block("entry"))
        value = hash_builder.load(hash_builder.bitcast(hash_function.args[0], value_type.as_pointer()))
        hash_builder.ret(hash_builder.ptrtoint(value, ir.IntType(64)))
        return copy, retain, release, freeze, equal, hash_function

    @staticmethod
    def _handle_runtime_name(semantic_type: SemanticType, operation: str) -> str:
        if isinstance(semantic_type, MapType):
            kind = "map"
        elif isinstance(semantic_type, ArrayType):
            kind = "array"
        elif isinstance(semantic_type, CollectionType):
            kind = semantic_type.name.split("[", 1)[0]
        elif isinstance(semantic_type, IteratorType):
            kind = "iterator"
        elif isinstance(semantic_type, TupleType) and semantic_type.variadic:
            kind = "tuple"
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
            self._type_ops_type.set_body(
                ir.IntType(64),
                ir.IntType(64),
                ir.IntType(8),
                pointer,
                pointer,
                pointer,
                pointer,
                pointer,
                pointer,
                pointer,
            )

    def _emit_scalar_type_ops(self, semantic_type: SemanticType) -> tuple[ir.Function, ...]:
        suffix = str(semantic_type)
        value_type = self._type_ops_llvm_type(semantic_type)
        pointer = ir.IntType(8).as_pointer()

        copy = self._new_type_ops_function(f".sigil.typeops.{suffix}.copy", ir.VoidType(), (pointer, pointer))
        copy_builder = ir.IRBuilder(copy.append_basic_block("entry"))
        source = copy_builder.bitcast(copy.args[1], value_type.as_pointer())
        destination = copy_builder.bitcast(copy.args[0], value_type.as_pointer())
        copy_builder.store(copy_builder.load(source), destination)
        if semantic_type == STRING:
            retain_runtime = self.module.globals.get("sigil_string_retain") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_string_retain"
            )
            copy_builder.call(retain_runtime, (copy_builder.load(source),))
        copy_builder.ret_void()

        retain = self._new_type_ops_function(f".sigil.typeops.{suffix}.retain", ir.VoidType(), (pointer,))
        retain_builder = ir.IRBuilder(retain.append_basic_block("entry"))
        if semantic_type == STRING:
            runtime = self.module.globals.get("sigil_string_retain") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_string_retain"
            )
            retain_builder.call(
                runtime, (retain_builder.load(retain_builder.bitcast(retain.args[0], value_type.as_pointer())),)
            )
        retain_builder.ret_void()
        release = self._new_type_ops_function(f".sigil.typeops.{suffix}.release", ir.VoidType(), (pointer,))
        release_builder = ir.IRBuilder(release.append_basic_block("entry"))
        if semantic_type == STRING:
            runtime = self.module.globals.get("sigil_string_release") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_string_release"
            )
            release_builder.call(
                runtime, (release_builder.load(release_builder.bitcast(release.args[0], value_type.as_pointer())),)
            )
        release_builder.ret_void()

        freeze = self._new_type_ops_function(f".sigil.typeops.{suffix}.freeze", ir.IntType(1), (pointer,))
        ir.IRBuilder(freeze.append_basic_block("entry")).ret(ir.Constant(ir.IntType(1), 1))

        equal = self._new_type_ops_function(f".sigil.typeops.{suffix}.equal", ir.IntType(1), (pointer, pointer))
        equal_builder = ir.IRBuilder(equal.append_basic_block("entry"))
        left = equal_builder.load(equal_builder.bitcast(equal.args[0], value_type.as_pointer()))
        right = equal_builder.load(equal_builder.bitcast(equal.args[1], value_type.as_pointer()))
        predicate = "oeq" if isinstance(value_type, (ir.FloatType, ir.DoubleType)) else "=="
        if semantic_type == STRING:
            runtime = self.module.globals.get("sigil_string_equals") or ir.Function(
                self.module, ir.FunctionType(ir.IntType(8), (pointer, pointer)), name="sigil_string_equals"
            )
            comparison = equal_builder.icmp_unsigned(
                "!=", equal_builder.call(runtime, (left, right)), ir.Constant(ir.IntType(8), 0)
            )
        else:
            comparison = (
                equal_builder.fcmp_ordered(predicate, left, right)
                if predicate == "oeq"
                else equal_builder.icmp_unsigned("==", left, right)
            )
        equal_builder.ret(comparison)
        hash_function = self._new_type_ops_function(f".sigil.typeops.{suffix}.hash", ir.IntType(64), (pointer,))
        hash_builder = ir.IRBuilder(hash_function.append_basic_block("entry"))
        value = hash_builder.load(hash_builder.bitcast(hash_function.args[0], value_type.as_pointer()))
        if semantic_type == STRING:
            runtime = self.module.globals.get("sigil_string_hash") or ir.Function(
                self.module, ir.FunctionType(ir.IntType(64), (pointer,)), name="sigil_string_hash"
            )
            result = hash_builder.call(runtime, (value,))
        elif isinstance(value_type, (ir.FloatType, ir.DoubleType)):
            bits = hash_builder.bitcast(value, ir.IntType(32 if isinstance(value_type, ir.FloatType) else 64))
            result = hash_builder.zext(bits, ir.IntType(64)) if isinstance(value_type, ir.FloatType) else bits
            zero = ir.Constant(value_type, 0.0)
            result = hash_builder.select(
                hash_builder.fcmp_ordered("==", value, zero), ir.Constant(ir.IntType(64), 0), result
            )
        else:
            result = hash_builder.zext(value, ir.IntType(64)) if value.type.width < 64 else value
        hash_builder.ret(result)
        return copy, retain, release, freeze, equal, hash_function

    def _emit_sequence_hash(
        self, suffix: str, value_type: ir.Type, fields: list[tuple[tuple[ir.Function, ...], int]]
    ) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        function = self._new_type_ops_function(f".sigil.typeops.{suffix}.hash", ir.IntType(64), (pointer,))
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        result = ir.Constant(ir.IntType(64), 1469598103934665603)
        for callbacks, index in fields:
            child_hash = builder.call(
                callbacks[5], (self._field_pointer(builder, function.args[0], value_type, index),)
            )
            result = builder.xor(builder.mul(result, ir.Constant(ir.IntType(64), 1099511628211)), child_hash)
        builder.ret(result)
        return function

    def _new_type_ops_function(self, name: str, return_type: ir.Type, arguments: tuple[ir.Type, ...]) -> ir.Function:
        existing = self.module.globals.get(name)
        if isinstance(existing, ir.Function):
            return existing
        return ir.Function(self.module, ir.FunctionType(return_type, arguments), name=name)

    def _type_ops_size(self, semantic_type: SemanticType) -> int:
        if isinstance(semantic_type, ArrayType):
            return 8
        if isinstance(semantic_type, OptionType):
            return self._round_up(1, self._type_ops_alignment(semantic_type.inner)) + self._type_ops_size(
                semantic_type.inner
            )
        if isinstance(semantic_type, ResultType):
            offset = 1
            for variant in (semantic_type.success, semantic_type.error):
                offset = self._round_up(offset, self._type_ops_alignment(variant)) + self._type_ops_size(variant)
            return self._round_up(offset, self._type_ops_alignment(semantic_type))
        if isinstance(semantic_type, TupleType):
            offset = 0
            for element in semantic_type.elements:
                alignment = self._type_ops_alignment(element)
                offset = self._round_up(offset, alignment) + self._type_ops_size(element)
            return self._round_up(offset, self._type_ops_alignment(semantic_type))
        if isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            offset = 0
            for field_type in self._record_field_types[self._record_layout_name(semantic_type)].values():
                offset = self._round_up(offset, self._type_ops_alignment(field_type)) + self._type_ops_size(field_type)
            return self._round_up(offset, self._type_ops_alignment(semantic_type))
        if semantic_type == STRING:
            return 8
        if semantic_type in {BOOL, BYTE, INT8}:
            return 1
        if semantic_type == NONE:
            return 1
        if semantic_type in {INT32, CHAR, FLOAT32}:
            return 4
        return 8

    def _type_ops_alignment(self, semantic_type: SemanticType) -> int:
        if isinstance(semantic_type, ArrayType):
            return 8
        if isinstance(semantic_type, OptionType):
            return max(1, self._type_ops_alignment(semantic_type.inner))
        if isinstance(semantic_type, ResultType):
            return max(self._type_ops_alignment(semantic_type.success), self._type_ops_alignment(semantic_type.error))
        if isinstance(semantic_type, TupleType):
            return max((self._type_ops_alignment(element) for element in semantic_type.elements), default=1)
        if isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            return max(
                (
                    self._type_ops_alignment(field)
                    for field in self._record_field_types[self._record_layout_name(semantic_type)].values()
                ),
                default=1,
            )
        if semantic_type in {BOOL, BYTE, INT8}:
            return 1
        if semantic_type == NONE:
            return 1
        if semantic_type in {INT32, FLOAT32}:
            return 4
        return 8

    @staticmethod
    def _round_up(value: int, alignment: int) -> int:
        return (value + alignment - 1) // alignment * alignment

    def _type_ops_llvm_type(self, semantic_type: SemanticType) -> ir.Type:
        if semantic_type == STRING:
            return ir.IntType(8).as_pointer()
        if semantic_type in {BOOL, BYTE, INT8}:
            return ir.IntType(8)
        if semantic_type == CHAR:
            return ir.IntType(32)
        if semantic_type == NONE:
            return ir.IntType(8)
        if semantic_type == INT32:
            return ir.IntType(32)
        if semantic_type == INT64:
            return ir.IntType(64)
        if semantic_type == FLOAT32:
            return ir.FloatType()
        if isinstance(semantic_type, ArrayType):
            return ir.IntType(8).as_pointer()
        if isinstance(semantic_type, OptionType):
            return ir.LiteralStructType([ir.IntType(1), self._type_ops_llvm_type(semantic_type.inner)])
        if isinstance(semantic_type, ResultType):
            return self._llvm_type(semantic_type)
        if isinstance(semantic_type, TupleType):
            if semantic_type.variadic:
                return ir.IntType(8).as_pointer()
            return ir.LiteralStructType([self._type_ops_llvm_type(element) for element in semantic_type.elements])
        if isinstance(semantic_type, (CollectionType, MapType, ClassType, IteratorType)) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ClassType)
        ):
            return ir.IntType(8).as_pointer()
        if isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            return self._record_llvm_type(semantic_type)
        return ir.DoubleType()

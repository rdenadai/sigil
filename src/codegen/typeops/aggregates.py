"""TypeOps callbacks for inline aggregates and tagged values."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llvmlite import ir

from src.analyzer.types import ArrayType, OptionType, ResultType, SemanticType, TupleType

if TYPE_CHECKING:
    from collections.abc import Callable


class AggregateTypeOpsCodegenMixin:
    if TYPE_CHECKING:
        _emit_type_ops_callbacks: Callable[[SemanticType], tuple[ir.Function, ...]]
        _hash_field_function: Callable[[], ir.Function]
        _new_type_ops_function: Callable[[str, ir.Type, tuple[ir.Type, ...]], ir.Function]
        _type_ops_llvm_type: Callable[[SemanticType], ir.Type]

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
        if not fields and isinstance(value_type, ir.LiteralStructType) and value_type.elements == (ir.IntType(8),):
            builder.store(ir.Constant(ir.IntType(8), 0), copy.args[0])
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
            result = builder.call(self._hash_field_function(), (result, child_hash))
        builder.ret(result)
        return function

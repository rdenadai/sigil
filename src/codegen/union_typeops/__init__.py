"""Type operations for tagged union payloads."""

from llvmlite import ir

from src.analyzer.types import COMPLEX, INT8, INT32


class UnionTypeOpsCodegenMixin:
    def _emit_union_type_ops(self, semantic_type):
        pointer = ir.IntType(8).as_pointer()
        integer = ir.IntType(64)
        union_type = self._llvm_type(semantic_type)
        members = [(kind, self._llvm_type(kind), self._emit_type_ops_callbacks(kind)) for kind in semantic_type.members]
        if any(
            not isinstance(member_type, (ir.IntType, ir.PointerType, ir.FloatType, ir.DoubleType))
            for _, member_type, _ in members
        ):
            raise self._error(f"TypeOps does not support '{semantic_type}' yet")
        functions = []
        for operation, result_type, arguments in (
            ("copy", ir.VoidType(), (pointer, pointer)),
            ("retain", ir.VoidType(), (pointer,)),
            ("release", ir.VoidType(), (pointer,)),
            ("freeze", ir.IntType(1), (pointer,)),
            ("equal", ir.IntType(1), (pointer, pointer)),
            ("hash", integer, (pointer,)),
        ):
            function = self._new_type_ops_function(
                f".sigil.typeops.{semantic_type}.{operation}", result_type, arguments
            )
            builder = ir.IRBuilder(function.append_basic_block("entry"))
            source_arg = function.args[1] if operation == "copy" else function.args[0]
            value = builder.load(builder.bitcast(source_arg, union_type.as_pointer()))
            tag = builder.extract_value(value, 0)
            payload = builder.extract_value(value, 1)
            result = None if isinstance(result_type, ir.VoidType) else builder.alloca(result_type)
            if result is not None:
                builder.store(ir.Constant(result_type, 0), result)
            if operation == "copy":
                builder.store(value, builder.bitcast(function.args[0], union_type.as_pointer()))
            done = function.append_basic_block("done")
            switch = builder.switch(tag, done)
            for index, (kind, member_type, callbacks) in enumerate(members):
                block = function.append_basic_block(f"member_{index}")
                switch.add_case(ir.Constant(tag.type, index), block)
                builder.position_at_end(block)
                slot = builder.alloca(member_type)
                member_value = (
                    builder.inttoptr(payload, member_type)
                    if isinstance(member_type, ir.PointerType)
                    else builder.bitcast(builder.trunc(payload, ir.IntType(32)), member_type)
                    if isinstance(member_type, ir.FloatType)
                    else builder.bitcast(payload, member_type)
                    if isinstance(member_type, ir.DoubleType)
                    else builder.trunc(payload, member_type)
                    if member_type.width < 64
                    else payload
                )
                builder.store(member_value, slot)
                encoded_slot = builder.bitcast(slot, pointer)
                if operation == "copy":
                    if kind == COMPLEX:
                        present = function.append_basic_block("complex_present")
                        builder.cbranch(
                            builder.icmp_unsigned("!=", member_value, ir.Constant(member_type, None)), present, done
                        )
                        builder.position_at_end(present)
                    destination = builder.alloca(member_type)
                    builder.call(callbacks[0], (builder.bitcast(destination, pointer), encoded_slot))
                    copied = builder.load(destination)
                    encoded = (
                        builder.ptrtoint(copied, integer)
                        if isinstance(member_type, ir.PointerType)
                        else builder.zext(builder.bitcast(copied, ir.IntType(32)), integer)
                        if isinstance(member_type, ir.FloatType)
                        else builder.bitcast(copied, integer)
                        if isinstance(member_type, ir.DoubleType)
                        else builder.sext(copied, integer)
                        if kind in {INT8, INT32}
                        else builder.zext(copied, integer)
                        if member_type.width < 64
                        else copied
                    )
                    builder.store(
                        builder.insert_value(value, encoded, 1),
                        builder.bitcast(function.args[0], union_type.as_pointer()),
                    )
                elif operation in {"retain", "release", "freeze", "hash"}:
                    callback_index = {"retain": 1, "release": 2, "freeze": 3, "hash": 5}[operation]
                    child = builder.call(callbacks[callback_index], (encoded_slot,))
                    if result is not None:
                        builder.store(child, result)
                else:
                    other = builder.load(builder.bitcast(function.args[1], union_type.as_pointer()))
                    same_tag = builder.icmp_unsigned("==", tag, builder.extract_value(other, 0))
                    compare = function.append_basic_block(f"compare_{index}")
                    builder.cbranch(same_tag, compare, done)
                    builder.position_at_end(compare)
                    other_payload = builder.extract_value(other, 1)
                    other_slot = builder.alloca(member_type)
                    other_value = (
                        builder.inttoptr(other_payload, member_type)
                        if isinstance(member_type, ir.PointerType)
                        else builder.bitcast(builder.trunc(other_payload, ir.IntType(32)), member_type)
                        if isinstance(member_type, ir.FloatType)
                        else builder.bitcast(other_payload, member_type)
                        if isinstance(member_type, ir.DoubleType)
                        else builder.trunc(other_payload, member_type)
                        if member_type.width < 64
                        else other_payload
                    )
                    builder.store(other_value, other_slot)
                    equal = builder.call(callbacks[4], (encoded_slot, builder.bitcast(other_slot, pointer)))
                    builder.store(equal, result)
                builder.branch(done)
            builder.position_at_end(done)
            if result is None:
                builder.ret_void()
            else:
                builder.ret(builder.load(result))
            functions.append(function)
        return tuple(functions)

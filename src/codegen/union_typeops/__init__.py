"""Type operations for tagged union payloads."""

from llvmlite import ir

from src.analyzer.type_parts import direct_parts
from src.analyzer.types import (
    COMPLEX,
    INT8,
    INT32,
    ArrayType,
    ClassType,
    CollectionType,
    GenericType,
    IteratorType,
    MapType,
    OptionType,
    RecordType,
    ResultType,
    SemanticType,
    TupleType,
    UnionType,
    can_assign,
    union_member_for_value,
)

__all__ = ["UnionTypeOpsCodegenMixin", "union_inline_index", "union_member_inline"]


def union_member_inline(member: SemanticType) -> bool:
    """Return whether a member is stored as a value after the scalar payload."""
    return (
        member == COMPLEX
        or isinstance(member, (OptionType, RecordType))
        or isinstance(member, TupleType)
        and not member.variadic
        or isinstance(member, GenericType)
        and isinstance(member.base, RecordType)
    )


def union_inline_index(union: UnionType, member: SemanticType) -> int | None:
    """Return the struct field holding an inline member, after the tag and scalar payload."""
    if not union_member_inline(member):
        return None
    inline = [kind for kind in union.members if union_member_inline(kind)]
    return 2 + inline.index(member)


class UnionTypeOpsCodegenMixin:
    def _union_member_for(self, source, union):
        """Return the member that a value converts into; an object becomes its nearest base class in the union."""
        kind = source.base if isinstance(source, GenericType) else source
        symbol = self._class_symbol_by_name(kind.name) if isinstance(kind, ClassType) else None
        if symbol is not None and source not in union.members:
            arguments = getattr(source, "arguments", ())
            bindings = self._mro_substitutions(kind.name, dict(zip(symbol.type_parameters, arguments, strict=True)))
            for name in symbol.mro[1:]:
                if (base := self._class_mro_symbol(symbol, name)) is None:
                    continue
                parameters = tuple(bindings.get(name, {}).get(parameter) for parameter in base.type_parameters)
                member = GenericType(base.type, parameters) if parameters else base.type
                if member in union.members:
                    return member
        known = union_member_for_value(source, union)
        return known or next((member for member in union.members if self._protocol_fits(source, member)), None)

    def _protocol_fits(self, source, target):
        """Tell whether a value converts when a class or record in it becomes a protocol value that it conforms to."""
        if can_assign(target, source):
            return True
        if self._protocol_value_type(target):
            if self._protocol_value_type(source):
                return target in self._protocol_ancestors(source)
            if isinstance(source.base if isinstance(source, GenericType) else source, RecordType):
                key = (self._protocol_global_name(target), self._record_layout_name(source))
                return (*key, self._protocol_instance_key(target)) in self._protocol_witness_globals
            return self._junction_retype_supported(source, target)
        if isinstance(source, UnionType):
            return all(self._protocol_fits(member, target) for member in source.members)
        if isinstance(target, UnionType):
            return any(self._protocol_fits(source, member) for member in target.members)
        if isinstance(target, OptionType) and not isinstance(source, OptionType):
            return self._protocol_fits(source, target.inner)
        if type(source) is not type(target) or not isinstance(
            source, (ArrayType, CollectionType, IteratorType, MapType, OptionType, ResultType, TupleType)
        ):
            return False
        if isinstance(source, CollectionType) and source.name.split("[", 1)[0] != target.name.split("[", 1)[0]:
            return False
        if isinstance(source, ArrayType) and source.length != target.length:
            return False
        parts, wanted = tuple(direct_parts(source)), tuple(direct_parts(target))
        if isinstance(source, TupleType) and target.variadic:
            wanted *= len(parts)
        return len(parts) == len(wanted) and all(map(self._protocol_fits, parts, wanted))

    def _union_inline_llvm_type(self, member):
        """Return the stored type of an inline member; complex keeps its two parts, not a pointer."""
        return self._complex_type if member == COMPLEX else self._llvm_type(member)

    def _union_member_value(self, builder, value, union, member):
        index = union_inline_index(union, member)
        if index is None:
            return self._decode_union_payload(builder, builder.extract_value(value, 1), self._llvm_type(member))
        stored = builder.extract_value(value, index)
        if member != COMPLEX:
            return stored
        # Complex values are pointers; this one borrows a slot that the union does not own.
        slot = (
            self._entry_alloca(self._complex_type, "union_complex")
            if builder is getattr(self, "_builder", None)
            else builder.alloca(self._complex_type, name="union_complex")
        )
        builder.store(stored, slot)
        return slot

    def _decided_result(self, call, result):
        """Take the member out of a Union result when the analyzer knows from the arguments which one it is."""
        if "result_member" not in call.metadata:
            return result
        returned, found = call.metadata["result_member"]
        if not isinstance(returned, ResultType):
            return self._union_member_value(self._builder, result, returned, found)
        parts = [self._builder.extract_value(result, index) for index in range(3)]
        # Without a value the union is all zeros, and so is its member.
        parts[1] = self._union_member_value(self._builder, parts[1], returned.success, found.success)
        taken = ir.Constant(self._llvm_type(found), None)
        for index, part in enumerate(parts):
            taken = self._builder.insert_value(taken, part, index)
        return taken

    def _union_with_member(self, builder, value, union, member, member_value):
        index = union_inline_index(union, member)
        if index is None:
            return builder.insert_value(value, self._encode_union_payload(builder, member_value, member), 1)
        if member == COMPLEX:
            member_value = builder.load(member_value, name="union_complex_value")
        return builder.insert_value(value, member_value, index)

    @staticmethod
    def _encode_union_payload(builder, value, kind):
        integer = ir.IntType(64)
        if isinstance(value.type, ir.PointerType):
            return builder.ptrtoint(value, integer)
        if isinstance(value.type, ir.FloatType):
            return builder.zext(builder.bitcast(value, ir.IntType(32)), integer)
        if isinstance(value.type, ir.DoubleType):
            return builder.bitcast(value, integer)
        if value.type.width < integer.width:
            extend = builder.sext if kind in {INT8, INT32} else builder.zext
            return extend(value, integer)
        return value

    @staticmethod
    def _decode_union_payload(builder, payload, member_type):
        if isinstance(member_type, ir.PointerType):
            return builder.inttoptr(payload, member_type)
        if isinstance(member_type, ir.FloatType):
            return builder.bitcast(builder.trunc(payload, ir.IntType(32)), member_type)
        if isinstance(member_type, ir.DoubleType):
            return builder.bitcast(payload, member_type)
        return builder.trunc(payload, member_type) if member_type.width < 64 else payload

    def _map_union_value(self, value, source_type, target_type, convert):
        builder = self._builder
        tag = builder.extract_value(value, 0)
        entry = builder.block
        done = builder.function.append_basic_block("union_convert_done")
        switch = builder.switch(tag, done)
        result_type = self._llvm_type(target_type)
        incoming = [(ir.Constant(result_type, None), entry)]
        for index, member in enumerate(source_type.members):
            block = builder.function.append_basic_block("union_convert_member")
            switch.add_case(ir.Constant(tag.type, index), block)
            builder.position_at_end(block)
            converted = convert(self._union_member_value(builder, value, source_type, member), member)
            incoming.append((converted, builder.block))
            builder.branch(done)
        builder.position_at_end(done)
        result = builder.phi(result_type)
        for converted, block in incoming:
            result.add_incoming(converted, block)
        return result

    def _box_union_value(self, value, member, union):
        result = ir.Constant(self._llvm_type(union), None)
        tag = ir.Constant(ir.IntType(8), union.members.index(member))
        return self._union_with_member(self._builder, self._builder.insert_value(result, tag, 0), union, member, value)

    def _emit_union_type_ops(self, semantic_type, *, content=False):
        """Return the callbacks of a union, or only the one that compares its content."""
        pointer = ir.IntType(8).as_pointer()
        integer = ir.IntType(64)
        union_type = self._llvm_type(semantic_type)
        members = [(kind, self._llvm_type(kind), self._emit_type_ops_callbacks(kind)) for kind in semantic_type.members]
        if any(
            not isinstance(member_type, (ir.IntType, ir.PointerType, ir.FloatType, ir.DoubleType))
            and not union_member_inline(kind)
            for kind, member_type, _ in members
        ):
            raise self._error(f"TypeOps does not support '{semantic_type}' yet")
        functions = []
        operations = (
            ("copy", ir.VoidType(), (pointer, pointer)),
            ("retain", ir.VoidType(), (pointer,)),
            ("release", ir.VoidType(), (pointer,)),
            ("freeze", ir.IntType(1), (pointer,)),
            ("equal", ir.IntType(1), (pointer, pointer)),
            ("hash", integer, (pointer,)),
        )
        if content:
            operations = (("content_equal", ir.IntType(1), (pointer, pointer)),)
        for operation, result_type, arguments in operations:
            function = self._new_type_ops_function(
                f".sigil.typeops.{semantic_type}.{operation}", result_type, arguments
            )
            builder = ir.IRBuilder(function.append_basic_block("entry"))
            source_arg = function.args[1] if operation == "copy" else function.args[0]
            value = builder.load(builder.bitcast(source_arg, union_type.as_pointer()))
            tag = builder.extract_value(value, 0)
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
                if kind == COMPLEX and operation in {"copy", "retain", "release"}:
                    # The two parts are stored inline, so the plain value copy above already owns them.
                    builder.branch(done)
                    continue
                slot = builder.alloca(member_type)
                member_value = self._union_member_value(builder, value, semantic_type, kind)
                builder.store(member_value, slot)
                encoded_slot = builder.bitcast(slot, pointer)
                if operation == "copy":
                    destination = builder.alloca(member_type)
                    builder.call(callbacks[0], (builder.bitcast(destination, pointer), encoded_slot))
                    copied = builder.load(destination)
                    builder.store(
                        self._union_with_member(builder, value, semantic_type, kind, copied),
                        builder.bitcast(function.args[0], union_type.as_pointer()),
                    )
                elif operation in {"retain", "release", "freeze", "hash"}:
                    callback_index = {"retain": 1, "release": 2, "freeze": 3, "hash": 5}[operation]
                    child = builder.call(callbacks[callback_index], (encoded_slot,))
                    if result is not None:
                        builder.store(child, result)
                    elif operation == "retain" and self._type_ops_contains_complex(kind):
                        # Retaining a complex value replaces it with a copy, which the union must hold.
                        builder.store(
                            self._union_with_member(builder, value, semantic_type, kind, builder.load(slot)),
                            builder.bitcast(function.args[0], union_type.as_pointer()),
                        )
                else:
                    other = builder.load(builder.bitcast(function.args[1], union_type.as_pointer()))
                    same_tag = builder.icmp_unsigned("==", tag, builder.extract_value(other, 0))
                    compare = function.append_basic_block(f"compare_{index}")
                    builder.cbranch(same_tag, compare, done)
                    builder.position_at_end(compare)
                    other_slot = builder.alloca(member_type)
                    builder.store(self._union_member_value(builder, other, semantic_type, kind), other_slot)
                    equal = builder.call(
                        callbacks[6 if content else 4], (encoded_slot, builder.bitcast(other_slot, pointer))
                    )
                    builder.store(equal, result)
                builder.branch(done)
            builder.position_at_end(done)
            if result is None:
                builder.ret_void()
            else:
                builder.ret(builder.load(result))
            functions.append(function)
        return tuple(functions)

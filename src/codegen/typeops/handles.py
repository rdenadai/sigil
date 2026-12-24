"""TypeOps callbacks for runtime handles, protocols, and closures."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from llvmlite import ir

from src.codegen.ffi import compiler_c_function
from src.analyzer.symbols import ClassSymbol
from src.analyzer.types import (
    ArrayType,
    ClassType,
    CollectionType,
    EnumType,
    FunctionType,
    GenericType,
    HandleType,
    IteratorType,
    MapType,
    MatrixType,
    RangeType,
    SemanticType,
    TupleType,
)

if TYPE_CHECKING:
    from collections.abc import Callable


class HandleTypeOpsCodegenMixin:
    if TYPE_CHECKING:
        _call_persistent_method: Callable[..., ir.Value]
        _emit_persistent_copy: Callable[[ir.IRBuilder, SemanticType, ir.Value, ir.Value], None]
        _emit_persistent_freeze: Callable[[ir.IRBuilder, SemanticType, ir.Value], None]
        _emit_persistent_protocol_equality: Callable[[str], tuple[ir.Constant, ir.Constant, ir.Constant] | None]
        _emit_type_ops_callbacks: Callable[[SemanticType], tuple[ir.Function, ...]]
        _persistent_method: Callable[[SemanticType, str], ir.Function | None]
        _new_type_ops_function: Callable[[str, ir.Type, tuple[ir.Type, ...]], ir.Function]
        _type_ops_llvm_type: Callable[[SemanticType], ir.Type]
        _class_field_types: dict[str, dict[str, Any]]
        _class_fields: dict[str, dict[str, int]]
        _class_types: dict[str, ir.IdentifiedStructType]
        _emit_protocol_identity: Callable[[str], ir.Function]
        _record_box_types: dict[str, ir.IdentifiedStructType]
        module: ir.Module

    @staticmethod
    def _extends_class(symbol: object, base: object) -> bool:
        return (
            isinstance(symbol, ClassSymbol) and isinstance(base, ClassSymbol) and symbol.name_of_base(base) is not None
        )

    def _class_layout_candidates(self, semantic_type: SemanticType) -> tuple[str, list[str]]:
        """Return the layout of a class type and those that an object of that type can have."""
        static_name = semantic_type.name if isinstance(semantic_type, ClassType) else semantic_type.base.name
        static_layout = (
            semantic_type.name
            if isinstance(semantic_type, ClassType)
            else self._specialized_class_name(semantic_type.base.name, semantic_type.arguments)
        )
        base_symbol = self._class_symbol_by_name(static_name.split(".", 1)[0])
        candidates = []
        for candidate_name in self._vtable_globals:
            symbol = self._class_symbol_by_name(candidate_name.split(".", 1)[0])
            if isinstance(symbol, ClassSymbol) and symbol.is_abstract:
                continue
            if candidate_name == static_layout or self._extends_class(symbol, base_symbol):
                candidates.append(candidate_name)
        return static_layout, candidates

    def _emit_class_freeze(self, builder: ir.IRBuilder, semantic_type: SemanticType, slot: ir.Value) -> None:
        """Freeze an object that only a snapshot owns, and the objects in its fields."""
        pointer = ir.IntType(8).as_pointer()
        self._emit_persistent_freeze(builder, semantic_type, slot)
        static_layout, candidates = self._class_layout_candidates(semantic_type)
        value = builder.load(builder.bitcast(slot, pointer.as_pointer()))
        header_pointer = builder.bitcast(value, ir.IntType(64).as_pointer())
        header = builder.load(header_pointer)
        done = builder.function.append_basic_block("frozen")
        change = builder.function.append_basic_block("freeze_object")
        builder.cbranch(builder.icmp_signed("<", header, ir.Constant(header.type, 0)), done, change)
        builder.position_at_end(change)
        builder.store(builder.or_(header, ir.Constant(header.type, 1 << 63)), header_pointer)
        static_object = builder.bitcast(value, self._class_types[static_layout].as_pointer())
        vtable = builder.bitcast(
            builder.load(builder.gep(static_object, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 1)])),
            pointer,
        )
        for candidate_name in candidates:
            fields = builder.function.append_basic_block("freeze_fields")
            other = builder.function.append_basic_block("freeze_next")
            candidate_vtable = self._vtable_globals[candidate_name].bitcast(pointer)
            builder.cbranch(builder.icmp_unsigned("==", vtable, candidate_vtable), fields, other)
            builder.position_at_end(fields)
            candidate = builder.bitcast(value, self._class_types[candidate_name].as_pointer())
            for field_name, field_type in self._class_field_types[candidate_name].items():
                index = self._class_fields[candidate_name][field_name] + 3
                field = builder.gep(candidate, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)])
                builder.call(self._emit_type_ops_callbacks(field_type)[3], (builder.bitcast(field, pointer),))
            builder.branch(done)
            builder.position_at_end(other)
        builder.branch(done)
        builder.position_at_end(done)

    def _emit_class_content_equal(self, semantic_type: SemanticType) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        function = self._new_type_ops_function(
            f".sigil.typeops.{semantic_type}.content_equal", ir.IntType(1), (pointer, pointer)
        )
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        static_layout, candidates = self._class_layout_candidates(semantic_type)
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
        # An object has its own content. A live object can reach itself, so its fields are not compared.
        same_object = builder.icmp_unsigned("==", left, right)
        entry_block = builder.block
        false_block = function.append_basic_block("different_identity")
        merge_block = function.append_basic_block("content_equal_merge")
        identity_block = function.append_basic_block("content_equal_identity")
        builder.cbranch(same_object, merge_block, identity_block)
        builder.position_at_end(identity_block)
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
        result.add_incoming(ir.Constant(ir.IntType(1), 1), entry_block)
        for equal, block in equal_values:
            result.add_incoming(equal, block)
        builder.ret(result)
        return function

    def _emit_protocol_type_ops(self, semantic_type: SemanticType) -> tuple[ir.Function, ...]:
        pointer = ir.IntType(8).as_pointer()
        value_type = self._llvm_type(semantic_type)
        suffix = str(semantic_type)
        retain_runtime = self.module.globals.get("sigil_protocol_retain") or ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer, pointer)),
            name="sigil_protocol_retain",
        )
        release_runtime = self.module.globals.get("sigil_protocol_release") or ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer, pointer)),
            name="sigil_protocol_release",
        )

        copy = self._new_type_ops_function(f".sigil.typeops.{suffix}.copy", ir.VoidType(), (pointer, pointer))
        builder = ir.IRBuilder(copy.append_basic_block("entry"))
        builder.call(self._emit_protocol_snapshot_copy(semantic_type), copy.args)
        builder.ret_void()

        retain = self._new_type_ops_function(f".sigil.typeops.{suffix}.retain", ir.VoidType(), (pointer,))
        builder = ir.IRBuilder(retain.append_basic_block("entry"))
        value = builder.load(builder.bitcast(retain.args[0], value_type.as_pointer()))
        builder.call(
            retain_runtime,
            (builder.extract_value(value, 0), builder.bitcast(builder.extract_value(value, 1), pointer)),
        )
        builder.ret_void()

        release = self._new_type_ops_function(f".sigil.typeops.{suffix}.release", ir.VoidType(), (pointer,))
        builder = ir.IRBuilder(release.append_basic_block("entry"))
        value = builder.load(builder.bitcast(release.args[0], value_type.as_pointer()))
        builder.call(
            release_runtime,
            (builder.extract_value(value, 0), builder.bitcast(builder.extract_value(value, 1), pointer)),
        )
        builder.ret_void()

        freeze = self._new_type_ops_function(f".sigil.typeops.{suffix}.freeze", ir.IntType(1), (pointer,))
        builder = ir.IRBuilder(freeze.append_basic_block("entry"))
        value = builder.load(builder.bitcast(freeze.args[0], value_type.as_pointer()))
        freeze_object = builder.bitcast(
            self._protocol_witness_slot(builder, value, 5), ir.FunctionType(ir.IntType(1), (pointer,)).as_pointer()
        )
        data_slot = builder.alloca(pointer)
        builder.store(builder.extract_value(value, 0), data_slot)
        builder.ret(builder.call(freeze_object, (builder.bitcast(data_slot, pointer),)))

        # Witness tail slots: freeze, type tag, equal, snapshot, hash. Values are equal when both hold
        # the same record layout and that record's `==` holds, or the same class object.
        equal = self._new_type_ops_function(f".sigil.typeops.{suffix}.equal", ir.IntType(1), (pointer, pointer))
        builder = ir.IRBuilder(equal.append_basic_block("entry"))
        left = builder.load(builder.bitcast(equal.args[0], value_type.as_pointer()))
        right = builder.load(builder.bitcast(equal.args[1], value_type.as_pointer()))
        same_type = builder.icmp_unsigned(
            "==", self._protocol_witness_slot(builder, left, 4), self._protocol_witness_slot(builder, right, 4)
        )
        compare_block = equal.append_basic_block("same_type")
        merge_block = equal.append_basic_block("protocol_equal")
        entry_block = builder.block
        builder.cbranch(same_type, compare_block, merge_block)
        builder.position_at_end(compare_block)
        compare = builder.bitcast(
            self._protocol_witness_slot(builder, left, 3),
            ir.FunctionType(ir.IntType(1), (pointer, pointer)).as_pointer(),
        )
        same_value = builder.call(compare, (builder.extract_value(left, 0), builder.extract_value(right, 0)))
        builder.branch(merge_block)
        builder.position_at_end(merge_block)
        result = builder.phi(ir.IntType(1), name="protocol_values_equal")
        result.add_incoming(ir.Constant(ir.IntType(1), 0), entry_block)
        result.add_incoming(same_value, compare_block)
        builder.ret(result)

        hash_function = self._new_type_ops_function(f".sigil.typeops.{suffix}.hash", ir.IntType(64), (pointer,))
        builder = ir.IRBuilder(hash_function.append_basic_block("entry"))
        value = builder.load(builder.bitcast(hash_function.args[0], value_type.as_pointer()))
        hash_value = builder.bitcast(
            self._protocol_witness_slot(builder, value, 1), ir.FunctionType(ir.IntType(64), (pointer,)).as_pointer()
        )
        builder.ret(builder.call(hash_value, (builder.extract_value(value, 0),)))
        return copy, retain, release, freeze, equal, hash_function

    @staticmethod
    def _protocol_witness_slot(builder: ir.IRBuilder, value: ir.Value, from_end: int) -> ir.Value:
        """Load a witness tail slot counted from the end: 1 hash, 2 snapshot, 3 equal, 4 type tag."""
        witness = builder.extract_value(value, 1)
        slot = len(witness.type.pointee.elements) - from_end
        return builder.load(builder.gep(witness, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), slot)]))

    def _emit_class_protocol_equal(self, class_name: str) -> ir.Function:
        """Compare two objects of one class behind a protocol by identity, like class `==`."""
        name = f"sigil.protocol.equal.{class_name}"
        existing = self.module.globals.get(name)
        if isinstance(existing, ir.Function):
            return existing
        pointer = ir.IntType(8).as_pointer()
        function = ir.Function(self.module, ir.FunctionType(ir.IntType(1), (pointer, pointer)), name=name)
        function.linkage = "internal"
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        identity = self._emit_protocol_identity(class_name)
        builder.ret(
            builder.icmp_unsigned(
                "==", builder.call(identity, (function.args[0],)), builder.call(identity, (function.args[1],))
            )
        )
        return function

    def _emit_class_protocol_equality(self, class_name: str) -> tuple[ir.Constant, ir.Constant, ir.Constant]:
        """Return the type tag, equal and hash witness slots of a class, which compares by identity by default."""
        pointer = ir.IntType(8).as_pointer()
        methods = self._emit_persistent_protocol_equality(class_name)
        if methods is not None:
            return methods
        return (
            ir.Constant(pointer, None),
            self._emit_class_protocol_equal(class_name).bitcast(pointer),
            self._emit_protocol_identity(class_name).bitcast(pointer),
        )

    def _emit_record_protocol_equality(
        self, layout_name: str, record_type: SemanticType
    ) -> tuple[ir.Constant, ir.Constant, ir.Constant]:
        """Return the type tag, equal and hash witness slots of a record layout."""
        pointer = ir.IntType(8).as_pointer()
        tag_name = f"sigil.record.tag.{layout_name}"
        tag = self.module.globals.get(tag_name)
        if not isinstance(tag, ir.GlobalVariable):
            # One tag per layout across linked modules, so values boxed in different modules compare.
            tag = ir.GlobalVariable(self.module, ir.IntType(8), name=tag_name)
            tag.initializer = ir.Constant(ir.IntType(8), 0)
            tag.global_constant = True
            tag.linkage = "linkonce_odr"
        callbacks = self._emit_type_ops_callbacks(record_type)
        box_type = self._record_box_types[layout_name].as_pointer()

        def payload(builder: ir.IRBuilder, data: ir.Value) -> ir.Value:
            box = builder.bitcast(data, box_type)
            field = builder.gep(box, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2)])
            return builder.bitcast(field, pointer)

        equal = self.module.globals.get(f"sigil.protocol.equal.{layout_name}")
        if not isinstance(equal, ir.Function):
            equal = ir.Function(
                self.module,
                ir.FunctionType(ir.IntType(1), (pointer, pointer)),
                name=f"sigil.protocol.equal.{layout_name}",
            )
            equal.linkage = "internal"
            builder = ir.IRBuilder(equal.append_basic_block("entry"))
            builder.ret(builder.call(callbacks[4], (payload(builder, equal.args[0]), payload(builder, equal.args[1]))))
        hash_function = self.module.globals.get(f"sigil.protocol.hash.{layout_name}")
        if not isinstance(hash_function, ir.Function):
            hash_function = ir.Function(
                self.module, ir.FunctionType(ir.IntType(64), (pointer,)), name=f"sigil.protocol.hash.{layout_name}"
            )
            hash_function.linkage = "internal"
            builder = ir.IRBuilder(hash_function.append_basic_block("entry"))
            builder.ret(builder.call(callbacks[5], (payload(builder, hash_function.args[0]),)))
        return tag.bitcast(pointer), equal.bitcast(pointer), hash_function.bitcast(pointer)

    def _emit_protocol_snapshot_copy(self, semantic_type: SemanticType) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        function = self._new_type_ops_function(
            f".sigil.typeops.{semantic_type}.snapshot", ir.VoidType(), (pointer, pointer)
        )
        if function.blocks:
            return function
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        protocol_type = self._llvm_type(semantic_type)
        value = builder.load(builder.bitcast(function.args[1], protocol_type.as_pointer()))
        data = builder.extract_value(value, 0)
        witness = builder.extract_value(value, 1)
        snapshot_slot = len(witness.type.pointee.elements) - 2
        snapshot_pointer = builder.load(
            builder.gep(witness, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), snapshot_slot)])
        )
        snapshot_type = ir.FunctionType(pointer, (pointer,)).as_pointer()
        clone = builder.call(builder.bitcast(snapshot_pointer, snapshot_type), (data,))
        builder.store(
            builder.insert_value(value, clone, 0), builder.bitcast(function.args[0], protocol_type.as_pointer())
        )
        builder.ret_void()
        return function

    def _emit_callable_type_ops(self, semantic_type: FunctionType) -> tuple[ir.Function, ...]:
        pointer = ir.IntType(8).as_pointer()
        value_type = self._llvm_type(semantic_type)
        suffix = str(semantic_type)
        copy = self._new_type_ops_function(f".sigil.typeops.{suffix}.copy", ir.VoidType(), (pointer, pointer))
        builder = ir.IRBuilder(copy.append_basic_block("entry"))
        value = builder.load(builder.bitcast(copy.args[1], value_type.as_pointer()))
        builder.store(value, builder.bitcast(copy.args[0], value_type.as_pointer()))
        retain_runtime = self.module.globals.get("sigil_closure_retain") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_closure_retain"
        )
        builder.call(retain_runtime, (builder.extract_value(value, 1),))
        builder.ret_void()

        callbacks = [copy]
        for operation in ("retain", "release"):
            callback = self._new_type_ops_function(f".sigil.typeops.{suffix}.{operation}", ir.VoidType(), (pointer,))
            builder = ir.IRBuilder(callback.append_basic_block("entry"))
            value = builder.load(builder.bitcast(callback.args[0], value_type.as_pointer()))
            runtime_name = f"sigil_closure_{operation}"
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name=runtime_name
            )
            builder.call(runtime, (builder.extract_value(value, 1),))
            builder.ret_void()
            callbacks.append(callback)

        freeze = self._new_type_ops_function(f".sigil.typeops.{suffix}.freeze", ir.IntType(1), (pointer,))
        ir.IRBuilder(freeze.append_basic_block("entry")).ret(ir.Constant(ir.IntType(1), 1))
        equal = self._new_type_ops_function(f".sigil.typeops.{suffix}.equal", ir.IntType(1), (pointer, pointer))
        builder = ir.IRBuilder(equal.append_basic_block("entry"))
        left = builder.load(builder.bitcast(equal.args[0], value_type.as_pointer()))
        right = builder.load(builder.bitcast(equal.args[1], value_type.as_pointer()))
        same_function = builder.icmp_unsigned("==", builder.extract_value(left, 0), builder.extract_value(right, 0))
        same_environment = builder.icmp_unsigned("==", builder.extract_value(left, 1), builder.extract_value(right, 1))
        builder.ret(builder.and_(same_function, same_environment))
        hash_function = self._new_type_ops_function(f".sigil.typeops.{suffix}.hash", ir.IntType(64), (pointer,))
        builder = ir.IRBuilder(hash_function.append_basic_block("entry"))
        value = builder.load(builder.bitcast(hash_function.args[0], value_type.as_pointer()))
        function_hash = builder.ptrtoint(builder.extract_value(value, 0), ir.IntType(64))
        environment_hash = builder.ptrtoint(builder.extract_value(value, 1), ir.IntType(64))
        builder.ret(builder.xor(function_hash, environment_hash))
        return (*callbacks, freeze, equal, hash_function)

    def _emit_handle_type_ops(self, semantic_type: SemanticType) -> tuple[ir.Function, ...]:
        pointer = ir.IntType(8).as_pointer()
        value_type = self._type_ops_llvm_type(semantic_type)
        suffix = str(semantic_type)
        copy = self._new_type_ops_function(f".sigil.typeops.{suffix}.copy", ir.VoidType(), (pointer, pointer))
        builder = ir.IRBuilder(copy.append_basic_block("entry"))
        destination = builder.bitcast(copy.args[0], value_type.as_pointer())
        source = builder.bitcast(copy.args[1], value_type.as_pointer())
        snapshot_token = None
        if isinstance(semantic_type, (IteratorType, RangeType, HandleType)) and not isinstance(
            semantic_type, MatrixType
        ):
            runtime_name = self._handle_runtime_name(semantic_type, "retain")
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name=runtime_name
            )
            copied = builder.load(source)
            builder.store(copied, destination)
            builder.call(runtime, (builder.bitcast(copied, pointer),))
        elif isinstance(semantic_type, ClassType) and semantic_type.name == "PipelineError":
            builder.store(builder.load(source), destination)
        elif isinstance(semantic_type, (ClassType, GenericType)) and (
            isinstance(semantic_type, ClassType) or isinstance(semantic_type.base, ClassType)
        ):
            self._emit_persistent_copy(builder, semantic_type, destination, source)
            malloc = compiler_c_function(self.module, "malloc")
            static_layout, candidates = self._class_layout_candidates(semantic_type)
            source_object = builder.bitcast(builder.load(source), self._class_types[static_layout].as_pointer())
            enter = self.module.globals.get("sigil_snapshot_enter") or ir.Function(
                self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_snapshot_enter"
            )
            snapshot_token = builder.call(enter, (builder.bitcast(builder.load(source), pointer),))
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
                allocation = builder.call(malloc, (class_size,))
                missing = builder.icmp_unsigned("==", allocation, ir.Constant(pointer, None))
                failed_allocation = copy.append_basic_block(f"class_snapshot_oom_{index}")
                ready = copy.append_basic_block(f"class_snapshot_ready_{index}")
                builder.cbranch(missing, failed_allocation, ready)
                failure_builder = ir.IRBuilder(failed_allocation)
                abort = compiler_c_function(self.module, "abort")
                failure_builder.call(abort, ())
                failure_builder.unreachable()
                builder.position_at_end(ready)
                clone = builder.bitcast(allocation, candidate_type.as_pointer())
                source_header = builder.load(
                    builder.gep(source_candidate, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)])
                )
                # One owner, and frozen when the source is.
                frozen_bit = builder.and_(source_header, ir.Constant(ir.IntType(64), 1 << 63))
                builder.store(
                    builder.or_(frozen_bit, ir.Constant(ir.IntType(64), 1)),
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
                    builder.call(
                        self._emit_type_ops_callbacks(field_type)[0],
                        (builder.bitcast(destination_field, pointer), builder.bitcast(source_field, pointer)),
                    )
                clone_value = builder.bitcast(clone, pointer)
                builder.branch(merge_block)
                cloned_values.append((clone_value, builder.block))

            builder.position_at_end(invalid_block)
            abort = compiler_c_function(self.module, "abort")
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
        elif isinstance(semantic_type, (ArrayType, CollectionType, MapType, MatrixType)) or (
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
        if snapshot_token is not None:
            leave = self.module.globals.get("sigil_snapshot_leave") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_snapshot_leave"
            )
            builder.call(leave, (snapshot_token,))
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
            retained = builder.load(builder.bitcast(retain.args[0], value_type.as_pointer()))
            builder.call(runtime, (builder.bitcast(retained, pointer),))
            builder.ret_void()
            runtime_name = self._handle_runtime_name(semantic_type, "release")
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name=runtime_name
            )
            builder = ir.IRBuilder(release.append_basic_block("entry"))
            released = builder.load(builder.bitcast(release.args[0], value_type.as_pointer()))
            builder.call(runtime, (builder.bitcast(released, pointer),))
            builder.ret_void()

        freeze = self._new_type_ops_function(f".sigil.typeops.{suffix}.freeze", ir.IntType(1), (pointer,))
        builder = ir.IRBuilder(freeze.append_basic_block("entry"))
        if isinstance(semantic_type, (ArrayType, CollectionType, MapType, MatrixType)) or (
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
            if (isinstance(semantic_type, ClassType) and semantic_type.name != "PipelineError") or (
                isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ClassType)
            ):
                self._emit_class_freeze(builder, semantic_type, freeze.args[0])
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
            hash_function = self._new_type_ops_function(f".sigil.typeops.{suffix}.hash", ir.IntType(64), (pointer,))
            if (equals := self._persistent_method(semantic_type, "equals")) is not None and (
                hashes := self._persistent_method(semantic_type, "hash")
            ) is not None:
                objects = tuple(
                    builder.load(builder.bitcast(argument, value_type.as_pointer())) for argument in equal.args
                )
                builder.ret(self._call_persistent_method(builder, equals, "equals", objects))
                hash_builder = ir.IRBuilder(hash_function.append_basic_block("entry"))
                value = hash_builder.load(hash_builder.bitcast(hash_function.args[0], value_type.as_pointer()))
                hash_builder.ret(self._call_persistent_method(hash_builder, hashes, "hash", (value,)))
                return copy, retain, release, freeze, equal, hash_function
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
            hash_builder = ir.IRBuilder(hash_function.append_basic_block("entry"))
            value = hash_builder.load(hash_builder.bitcast(hash_function.args[0], value_type.as_pointer()))
            class_object = hash_builder.bitcast(value, class_type.as_pointer())
            identity_pointer = hash_builder.gep(
                class_object, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2)]
            )
            hash_builder.ret(hash_builder.load(identity_pointer))
            return copy, retain, release, freeze, equal, hash_function
        if isinstance(semantic_type, (ArrayType, CollectionType, EnumType, MapType, MatrixType)) or (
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
        elif isinstance(semantic_type, HandleType):
            return f"{semantic_type.runtime}_{operation}"
        elif isinstance(semantic_type, RangeType):
            kind = "range"
        elif isinstance(semantic_type, TupleType) and semantic_type.variadic:
            kind = "tuple"
        else:
            kind = "class"
        return f"sigil_{kind}_{operation}"

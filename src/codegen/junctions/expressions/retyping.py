"""Lower junction member conversions and build retype case tables."""

from __future__ import annotations

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.symbols import ClassSymbol
from src.analyzer.types import (
    BYTE,
    COMPLEX,
    ArrayType,
    ClassType,
    CollectionType,
    FLOAT32,
    FLOAT64,
    GenericType,
    INT8,
    INT32,
    INT64,
    IteratorType,
    MapType,
    OptionType,
    ProtocolType,
    RecordType,
    ResultType,
    JunctionType,
    SemanticType,
    STRING,
    TupleType,
    UnionType,
    can_assign,
)
from src.codegen.junctions.expressions.storage import JunctionStorageCodegenMixin
from src.parser.schema import ASTNode, ASTType
from src.codegen.ffi import compiler_c_function


class JunctionRetypeCodegenMixin(JunctionStorageCodegenMixin):
    _junction_retype_callbacks: dict[tuple[SemanticType, SemanticType, bool], ir.Function]

    def _junction_protocol_conversion(self, source: SemanticType, target: SemanticType) -> bool:
        if isinstance(source, OptionType) and isinstance(target, OptionType):
            return self._junction_protocol_conversion(source.inner, target.inner)
        if isinstance(source, ResultType) and isinstance(target, ResultType):
            return self._junction_protocol_conversion(source.success, target.success)
        return (
            isinstance(source, ClassType) or isinstance(source, GenericType) and isinstance(source.base, ClassType)
        ) and self._protocol_value_type(target)

    def _emit_junction_retype(self, value: ir.Value, source_type: JunctionType, target_type: JunctionType) -> ir.Value:
        cases = self._junction_retype_cases(source_type, target_type)
        if cases is None:
            raise self._error(f"Cannot retype junction {source_type} as {target_type}")
        pointer = ir.IntType(8).as_pointer()
        runtime = self.module.globals.get("sigil_junction_retype") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (pointer, pointer, ir.IntType(64))),
            name="sigil_junction_retype",
        )
        return self._builder.call(runtime, (value, cases, ir.Constant(ir.IntType(64), len(source_type.members))))

    def _junction_retype_cases(self, source_type: JunctionType, target_type: JunctionType) -> ir.Value | None:
        if source_type.mode != target_type.mode:
            return None
        members = []
        for source_member in source_type.members:
            target_member = next(
                (allowed for allowed in target_type.members if self._junction_retype_supported(source_member, allowed)),
                None,
            )
            if target_member is None:
                return None
            members.append((source_member, target_member))

        pointer = ir.IntType(8).as_pointer()
        case_type = self.module.context.get_identified_type("sigil.junction_retype_case")
        if case_type.is_opaque:
            case_type.set_body(pointer, pointer, pointer, pointer, pointer, ir.IntType(64), pointer)
        cases = self._entry_alloca(ir.ArrayType(case_type, len(members)), "junction_retype_cases")
        for index, (source_member, target_member) in enumerate(members):
            nested = ir.Constant(pointer, None)
            nested_count = 0
            convert = ir.Constant(pointer, None)
            if (
                isinstance(source_member, JunctionType)
                and isinstance(target_member, JunctionType)
                and source_member != target_member
            ):
                nested_cases = self._junction_retype_cases(source_member, target_member)
                if nested_cases is None:
                    return None
                nested = nested_cases
                nested_count = len(source_member.members)
            elif source_member != target_member:
                convert = self._emit_junction_member_retype_callback(source_member, target_member).bitcast(pointer)
            printer = self._junction_print_callback(target_member)
            fields = (
                self._emit_string(str(source_member)),
                self._junction_type_ops_descriptor(target_member).bitcast(pointer),
                self._emit_string(str(target_member)),
                printer.bitcast(pointer) if printer is not None else ir.Constant(pointer, None),
                nested,
                ir.Constant(ir.IntType(64), nested_count),
                convert,
            )
            entry = ir.Constant(case_type, None)
            for field_index, field_value in enumerate(fields):
                entry = self._builder.insert_value(entry, field_value, field_index)
            self._builder.store(
                entry,
                self._builder.gep(
                    cases, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                ),
            )
        return self._void_pointer(cases)

    def _junction_retype_supported(self, source_type: SemanticType, target_type: SemanticType) -> bool:
        if source_type == target_type:
            return True
        if isinstance(source_type, JunctionType) and isinstance(target_type, JunctionType):
            return source_type.mode == target_type.mode and all(
                any(self._junction_retype_supported(member, allowed) for allowed in target_type.members)
                for member in source_type.members
            )
        numeric = {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}
        if source_type in numeric and target_type in numeric:
            return can_assign(target_type, source_type)
        if isinstance(source_type, IteratorType) and isinstance(target_type, IteratorType):
            return (
                not isinstance(source_type.element, JunctionType)
                and not isinstance(target_type.element, JunctionType)
                and self._type_ops_supported(target_type.element)
                and self._junction_retype_supported(source_type.element, target_type.element)
            )
        if isinstance(source_type, MapType) and isinstance(target_type, MapType):
            return (
                not isinstance(source_type.key, JunctionType)
                and not isinstance(source_type.value, JunctionType)
                and not isinstance(target_type.key, JunctionType)
                and not isinstance(target_type.value, JunctionType)
                and self._type_ops_supported(target_type.key)
                and self._type_ops_supported(target_type.value)
                and self._junction_retype_supported(source_type.key, target_type.key)
                and self._junction_retype_supported(source_type.value, target_type.value)
            )
        if isinstance(source_type, ArrayType) and isinstance(target_type, ArrayType):
            return (
                source_type.length == target_type.length
                and not isinstance(source_type.element, JunctionType)
                and not isinstance(target_type.element, JunctionType)
                and self._type_ops_supported(target_type.element)
                and self._junction_retype_supported(source_type.element, target_type.element)
            )
        if isinstance(source_type, CollectionType) and isinstance(target_type, CollectionType):
            if source_type.name.startswith("set[") and target_type.name.startswith("set["):
                return (
                    not isinstance(source_type.element, JunctionType)
                    and not isinstance(target_type.element, JunctionType)
                    and self._type_ops_supported(target_type.element)
                    and self._junction_retype_supported(source_type.element, target_type.element)
                )
            return (
                source_type.name.startswith("list[")
                and target_type.name.startswith("list[")
                and not isinstance(source_type.element, JunctionType)
                and not isinstance(target_type.element, JunctionType)
                and self._type_ops_supported(target_type.element)
                and self._junction_retype_supported(source_type.element, target_type.element)
            )
        if isinstance(source_type, TupleType) and isinstance(target_type, TupleType):
            return (
                not source_type.variadic
                and not target_type.variadic
                and len(source_type.elements) == len(target_type.elements)
                and self._junction_member_type_ops_supported(target_type, set())
                and all(
                    source == target
                    or source in numeric
                    and target in numeric
                    and can_assign(target, source)
                    or isinstance(source, ClassType)
                    and isinstance(target, ClassType)
                    and self._junction_retype_supported(source, target)
                    or isinstance(source, ClassType)
                    and isinstance(target, GenericType)
                    and isinstance(target.base, ClassType)
                    and self._junction_retype_supported(source, target)
                    or isinstance(source, GenericType)
                    and isinstance(source.base, ClassType)
                    and isinstance(target, GenericType)
                    and isinstance(target.base, ClassType)
                    and self._junction_retype_supported(source, target)
                    or isinstance(source, OptionType)
                    and isinstance(target, OptionType)
                    and source.inner in numeric
                    and target.inner in numeric
                    and self._junction_retype_supported(source, target)
                    for source, target in zip(source_type.elements, target_type.elements, strict=True)
                )
            )
        if isinstance(source_type, ResultType) and isinstance(target_type, ResultType):
            return self._junction_member_type_ops_supported(target_type, set()) and all(
                source == target
                or source in numeric
                and target in numeric
                and can_assign(target, source)
                or isinstance(source, ClassType)
                and isinstance(target, ClassType)
                and self._junction_retype_supported(source, target)
                or isinstance(source, ClassType)
                and isinstance(target, GenericType)
                and isinstance(target.base, ClassType)
                and self._junction_retype_supported(source, target)
                or isinstance(source, GenericType)
                and isinstance(source.base, ClassType)
                and isinstance(target, GenericType)
                and isinstance(target.base, ClassType)
                and self._junction_retype_supported(source, target)
                or (
                    isinstance(source, ClassType)
                    or isinstance(source, GenericType)
                    and isinstance(source.base, ClassType)
                )
                and self._protocol_value_type(target)
                and self._junction_retype_supported(source, target)
                or isinstance(source, OptionType)
                and isinstance(target, OptionType)
                and (
                    not self._type_ops_copy_owns(target)
                    or self._junction_optional_complex(target)
                    or isinstance(source.inner, ClassType)
                    and isinstance(target.inner, ClassType)
                    or self._protocol_value_type(target.inner)
                    or isinstance(source.inner, OptionType)
                    and isinstance(target.inner, OptionType)
                    and self._type_ops_supported(target)
                )
                and self._junction_retype_supported(source, target)
                for source, target in (
                    (source_type.success, target_type.success),
                    (source_type.error, target_type.error),
                )
            )
        if isinstance(source_type, OptionType) and isinstance(target_type, OptionType):
            if source_type.inner in numeric and target_type.inner in numeric:
                return can_assign(target_type.inner, source_type.inner)
            if isinstance(source_type.inner, OptionType) and isinstance(target_type.inner, OptionType):
                return (
                    self._junction_optional_complex(target_type) or self._type_ops_supported(target_type)
                ) and self._junction_retype_supported(source_type.inner, target_type.inner)
            if self._protocol_value_type(target_type.inner):
                return self._junction_retype_supported(source_type.inner, target_type.inner)
            if (
                isinstance(source_type.inner, GenericType)
                and isinstance(source_type.inner.base, ClassType)
                and isinstance(target_type.inner, GenericType)
                and isinstance(target_type.inner.base, ClassType)
            ):
                return self._junction_retype_supported(source_type.inner, target_type.inner)
            if (
                isinstance(source_type.inner, ClassType)
                and isinstance(target_type.inner, GenericType)
                and isinstance(target_type.inner.base, ClassType)
            ):
                return self._junction_retype_supported(source_type.inner, target_type.inner)
            return (
                isinstance(source_type.inner, ClassType)
                and isinstance(target_type.inner, ClassType)
                and self._junction_retype_supported(source_type.inner, target_type.inner)
            )
        if (
            isinstance(target_type, GenericType)
            and isinstance(target_type.base, ClassType)
            and (
                isinstance(source_type, ClassType)
                or isinstance(source_type, GenericType)
                and isinstance(source_type.base, ClassType)
            )
        ):
            source_name = source_type.name if isinstance(source_type, ClassType) else source_type.base.name
            source_symbol = self._class_symbol_by_name(source_name)
            target_symbol = self._class_symbol_by_name(target_type.base.name)
            if not isinstance(source_symbol, ClassSymbol) or not isinstance(target_symbol, ClassSymbol):
                return False
            base_name = source_symbol.name_of_base(target_symbol)
            if base_name is None:
                return False
            substitutions = (
                dict(zip(source_symbol.type_parameters, source_type.arguments, strict=True))
                if isinstance(source_type, GenericType)
                else {}
            )
            target_bindings = self._mro_substitutions(source_symbol.unique_name, substitutions).get(base_name, {})  # type: ignore[attr-defined]
            actual = tuple(target_bindings.get(name) for name in target_symbol.type_parameters)
            if isinstance(source_type, ClassType):
                return actual == target_type.arguments
            return len(actual) == len(target_type.arguments) and all(
                member is not None and can_assign(expected, member)
                for expected, member in zip(target_type.arguments, actual, strict=True)
            )
        if isinstance(source_type, ClassType) and isinstance(target_type, ClassType):
            source_symbol = self._class_symbol_by_name(source_type.name)  # type: ignore[attr-defined]
            target_symbol = self._class_symbol_by_name(target_type.name)  # type: ignore[attr-defined]
            if isinstance(source_symbol, ClassSymbol) and isinstance(target_symbol, ClassSymbol):
                return source_symbol.name_of_base(target_symbol) is not None
            return can_assign(target_type, source_type)
        if not (
            isinstance(source_type, ClassType)
            or isinstance(source_type, GenericType)
            and isinstance(source_type.base, ClassType)
        ) or not self._protocol_value_type(target_type):
            return False
        class_name = (
            source_type.name
            if isinstance(source_type, ClassType)
            else self._specialized_class_name(source_type.base.name, source_type.arguments)
        )
        protocol_name = self._protocol_global_name(target_type)
        if (protocol_name, class_name, self._protocol_instance_key(target_type)) in self._protocol_witness_globals:
            return True
        source_symbol = self._class_symbol_by_name(
            source_type.name if isinstance(source_type, ClassType) else source_type.base.name
        )
        if not isinstance(source_symbol, ClassSymbol):
            return False
        if isinstance(target_type, ProtocolType):
            return protocol_name in source_symbol.protocol_implementations
        implementation = (
            source_symbol.protocol_specializations.get(protocol_name, {}).get(source_type.arguments)
            if isinstance(source_type, GenericType)
            else None
        ) or source_symbol.protocol_implementations.get(protocol_name)
        return implementation == target_type

    def _junction_protocol_witness(self, class_type: SemanticType, protocol_type: SemanticType) -> ir.GlobalVariable:
        class_name = (
            class_type.name
            if isinstance(class_type, ClassType)
            else self._specialized_class_name(class_type.base.name, class_type.arguments)
        )
        protocol_name = self._protocol_global_name(protocol_type)
        instance_key = self._protocol_instance_key(protocol_type)
        witness = self._protocol_witness_globals.get((protocol_name, class_name, instance_key))
        if witness is None and isinstance(protocol_type, ProtocolType):
            matches = [
                candidate
                for (name, source_class, _), candidate in self._protocol_witness_globals.items()
                if name == protocol_name and source_class == class_name
            ]
            if len(matches) == 1:
                witness = matches[0]
        if witness is None:
            witness_type = self._protocol_witness_types.get(protocol_name)
            if witness_type is not None:
                global_name = f"sigil.witness.{protocol_name}.{class_name}.{instance_key}"
                witness = self.module.globals.get(global_name)
                if not isinstance(witness, ir.GlobalVariable):
                    witness = ir.GlobalVariable(self.module, witness_type, name=global_name)
                    witness.initializer = ir.Constant(witness_type, None)
                    witness.linkage = "internal"
                    witness.global_constant = True
                self._protocol_witness_globals[(protocol_name, class_name, instance_key)] = witness
        if witness is None:
            raise self._error(f"Class '{class_name}' has no witness for protocol '{protocol_type}'")
        return witness

    def _emit_junction_member_retype_callback(
        self, source_type: SemanticType, target_type: SemanticType, *, preserve_frozen: bool = False
    ) -> ir.Function:
        key = (source_type, target_type, preserve_frozen)
        if key in self._junction_retype_callbacks:
            return self._junction_retype_callbacks[key]
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_retype_callback_index", 0)
        self._junction_retype_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer, pointer)),
            name=self._module_symbol_name(f".sigil.junction.retype.{index}"),
        )
        self._junction_retype_callbacks[key] = callback
        builder = ir.IRBuilder(callback.append_basic_block("entry"))
        # An ordinary conversion shares the objects; the members of a junction are snapshots.
        own = self._acquire_value if preserve_frozen else self._snapshot_typeops_value  # type: ignore[attr-defined]
        if source_type == target_type:
            value_type = self._llvm_type(target_type).as_pointer()
            value = own(builder.load(builder.bitcast(callback.args[0], value_type)), target_type, builder)
            builder.store(value, builder.bitcast(callback.args[1], value_type))
            builder.ret_void()
            return callback
        source = builder.load(builder.bitcast(callback.args[0], self._llvm_type(source_type).as_pointer()))
        protocol_type = target_type
        while isinstance(protocol_type, OptionType):
            protocol_type = protocol_type.inner
        record_type = source_type
        while isinstance(record_type, OptionType):
            record_type = record_type.inner
        success_type = source_type.success if isinstance(source_type, ResultType) else None
        while isinstance(success_type, OptionType):
            success_type = success_type.inner
        protocol_success = target_type.success if isinstance(target_type, ResultType) else None
        while isinstance(protocol_success, OptionType):
            protocol_success = protocol_success.inner
        owns_protocol_snapshot = False
        owns_tuple_conversion = False
        if isinstance(source_type, IteratorType) and isinstance(target_type, IteratorType):
            element_convert = self._emit_junction_member_retype_callback(
                source_type.element, target_type.element, preserve_frozen=preserve_frozen
            )
            trampoline = ir.Function(
                self.module,
                ir.FunctionType(ir.IntType(8), (pointer, pointer, pointer, pointer)),
                name=self._module_symbol_name(f".sigil.junction.iterator.retype.{index}"),
            )
            trampoline_builder = ir.IRBuilder(trampoline.append_basic_block("entry"))
            trampoline_builder.call(element_convert, (trampoline.args[2], trampoline.args[3]))
            trampoline_builder.ret(ir.Constant(ir.IntType(8), 1))
            runtime = self.module.globals.get("sigil_transform_iterator_new") or ir.Function(
                self.module, ir.FunctionType(pointer, (pointer,) * 6), name="sigil_transform_iterator_new"
            )
            converted = builder.call(
                runtime,
                (
                    source,
                    self._type_ops_descriptor(source_type.element).bitcast(pointer),
                    self._type_ops_descriptor(target_type.element).bitcast(pointer),
                    trampoline.bitcast(pointer),
                    ir.Constant(pointer, None),
                    ir.Constant(pointer, None),
                ),
            )
        elif isinstance(source_type, MapType) and isinstance(target_type, MapType):
            key_convert = (
                self._emit_junction_member_retype_callback(
                    source_type.key, target_type.key, preserve_frozen=preserve_frozen
                ).bitcast(pointer)
                if source_type.key != target_type.key
                else ir.Constant(pointer, None)
            )
            value_convert = (
                self._emit_junction_member_retype_callback(
                    source_type.value, target_type.value, preserve_frozen=preserve_frozen
                ).bitcast(pointer)
                if source_type.value != target_type.value
                else ir.Constant(pointer, None)
            )
            runtime_name = "sigil_map_retype_preserving" if preserve_frozen else "sigil_map_retype"
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module,
                ir.FunctionType(pointer, (pointer, pointer, pointer, pointer, pointer)),
                name=runtime_name,
            )
            converted = builder.call(
                runtime,
                (
                    source,
                    self._type_ops_descriptor(target_type.key).bitcast(pointer),
                    self._type_ops_descriptor(target_type.value).bitcast(pointer),
                    key_convert,
                    value_convert,
                ),
            )
        elif isinstance(source_type, ArrayType) and isinstance(target_type, ArrayType):
            convert = self._emit_junction_member_retype_callback(
                source_type.element, target_type.element, preserve_frozen=preserve_frozen
            )
            runtime_name = "sigil_array_retype_preserving" if preserve_frozen else "sigil_array_retype"
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(pointer, (pointer, pointer, pointer)), name=runtime_name
            )
            converted = builder.call(
                runtime,
                (source, self._type_ops_descriptor(target_type.element).bitcast(pointer), convert.bitcast(pointer)),
            )
        elif isinstance(source_type, CollectionType) and isinstance(target_type, CollectionType):
            convert = self._emit_junction_member_retype_callback(
                source_type.element, target_type.element, preserve_frozen=preserve_frozen
            )
            runtime_name = "sigil_set_retype" if source_type.name.startswith("set[") else "sigil_list_retype"
            if preserve_frozen:
                runtime_name += "_preserving"
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(pointer, (pointer, pointer, pointer)), name=runtime_name
            )
            converted = builder.call(
                runtime,
                (
                    source,
                    self._type_ops_descriptor(target_type.element).bitcast(pointer),
                    convert.bitcast(pointer),
                ),
            )
        elif (
            isinstance(source_type, ResultType)
            and isinstance(target_type, ResultType)
            and (
                self._protocol_value_type(protocol_success)  # type: ignore[attr-defined]
                and (
                    isinstance(success_type, RecordType)
                    or isinstance(success_type, GenericType)
                    and isinstance(success_type.base, RecordType)
                )
                or self._protocol_value_type(target_type.error)  # type: ignore[attr-defined]
                and (
                    isinstance(source_type.error, RecordType)
                    or isinstance(source_type.error, GenericType)
                    and isinstance(source_type.error.base, RecordType)
                )
            )
        ):
            success_callback = self._emit_junction_member_retype_callback(
                source_type.success, target_type.success, preserve_frozen=preserve_frozen
            )
            error_callback = self._emit_junction_member_retype_callback(
                source_type.error, target_type.error, preserve_frozen=preserve_frozen
            )
            tag = builder.extract_value(source, 0)
            success_block = callback.append_basic_block("record_result_success")
            error_block = callback.append_basic_block("record_result_error")
            merge_block = callback.append_basic_block("record_result_merge")
            builder.cbranch(builder.icmp_unsigned("==", tag, ir.Constant(tag.type, 1)), success_block, error_block)
            incoming = []
            for block, index, source_kind, target_kind, convert in (
                (success_block, 1, source_type.success, target_type.success, success_callback),
                (error_block, 2, source_type.error, target_type.error, error_callback),
            ):
                builder.position_at_end(block)
                source_slot = builder.alloca(self._llvm_type(source_kind))
                target_slot = builder.alloca(self._llvm_type(target_kind))
                builder.store(builder.extract_value(source, index), source_slot)
                builder.call(convert, (builder.bitcast(source_slot, pointer), builder.bitcast(target_slot, pointer)))
                result = ir.Constant(self._llvm_type(target_type), None)
                result = builder.insert_value(result, tag, 0)
                result = builder.insert_value(result, builder.load(target_slot), index)
                incoming.append((result, builder.block))
                builder.branch(merge_block)
            builder.position_at_end(merge_block)
            converted = builder.phi(self._llvm_type(target_type))
            for result, block in incoming:
                converted.add_incoming(result, block)
            owns_tuple_conversion = True
        elif (
            isinstance(source_type, ResultType)
            and isinstance(target_type, ResultType)
            and self._protocol_value_type(protocol_success)
            and (
                isinstance(success_type, ClassType)
                or isinstance(success_type, GenericType)
                and isinstance(success_type.base, ClassType)
            )
        ):
            success_block = callback.append_basic_block("success")
            error_block = callback.append_basic_block("error")
            merge_block = callback.append_basic_block("merge")
            tag = builder.extract_value(source, 0)
            builder.cbranch(builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1)), success_block, error_block)

            builder.position_at_end(success_block)
            data = builder.extract_value(source, 1)
            source_payload = source_type.success
            target_payload = target_type.success
            option_layers: list[tuple[OptionType, ir.Value]] = []
            while isinstance(source_payload, OptionType) and isinstance(target_payload, OptionType):
                option_layers.append((target_payload, builder.extract_value(data, 0)))
                data = builder.extract_value(data, 1)
                source_payload = source_payload.inner
                target_payload = target_payload.inner
            witness = self._junction_protocol_witness(source_payload, target_payload)
            protocol = ir.Constant(self._llvm_type(target_payload), None)
            protocol = builder.insert_value(protocol, builder.bitcast(data, pointer), 0)
            protocol = builder.insert_value(protocol, witness, 1)
            for layer_type, present in reversed(option_layers):
                option = ir.Constant(self._llvm_type(layer_type), None)
                option = builder.insert_value(option, present, 0)
                protocol = builder.insert_value(option, protocol, 1)
            success = ir.Constant(self._llvm_type(target_type), None)
            success = builder.insert_value(success, ir.Constant(ir.IntType(8), 1), 0)
            success = builder.insert_value(success, protocol, 1)
            builder.branch(merge_block)

            builder.position_at_end(error_block)
            error = builder.extract_value(source, 2)
            error = self._coerce_junction_argument(builder, error, source_type.error, target_type.error)
            failure = ir.Constant(self._llvm_type(target_type), None)
            failure = builder.insert_value(failure, error, 2)
            builder.branch(merge_block)

            builder.position_at_end(merge_block)
            converted = builder.phi(self._llvm_type(target_type))
            converted.add_incoming(success, success_block)
            converted.add_incoming(failure, error_block)
        elif (
            isinstance(source_type, OptionType)
            and isinstance(target_type, OptionType)
            and (
                isinstance(record_type, RecordType)
                or isinstance(record_type, GenericType)
                and isinstance(record_type.base, RecordType)
            )
            and self._protocol_value_type(protocol_type)  # type: ignore[attr-defined]
        ):
            convert = self._emit_junction_member_retype_callback(
                source_type.inner, target_type.inner, preserve_frozen=preserve_frozen
            )
            source_slot = builder.alloca(self._llvm_type(source_type.inner))
            target_slot = builder.alloca(self._llvm_type(target_type.inner))
            some = callback.append_basic_block("record_option_some")
            none = callback.append_basic_block("record_option_none")
            merge = callback.append_basic_block("record_option_merge")
            present = builder.extract_value(source, 0)
            builder.cbranch(present, some, none)
            builder.position_at_end(some)
            builder.store(builder.extract_value(source, 1), source_slot)
            builder.call(convert, (builder.bitcast(source_slot, pointer), builder.bitcast(target_slot, pointer)))
            option = ir.Constant(self._llvm_type(target_type), None)
            option = builder.insert_value(option, present, 0)
            option = builder.insert_value(option, builder.load(target_slot), 1)
            some_end = builder.block
            builder.branch(merge)
            builder.position_at_end(none)
            none_end = builder.block
            builder.branch(merge)
            builder.position_at_end(merge)
            converted = builder.phi(self._llvm_type(target_type))
            converted.add_incoming(option, some_end)
            converted.add_incoming(ir.Constant(self._llvm_type(target_type), None), none_end)
            owns_tuple_conversion = True
        elif self._protocol_value_type(protocol_type) and (  # type: ignore[attr-defined]
            isinstance(source_type, RecordType)
            or isinstance(source_type, GenericType)
            and isinstance(source_type.base, RecordType)
        ):
            node = ASTNode(type=ASTType.IDENTIFIER, value="$record_retype")
            self._analysis["node_types"][self._keep_synthetic_node(node)] = source_type  # type: ignore[attr-defined]
            previous_builder, previous_defaults = self._builder, self._default_values  # type: ignore[has-type]
            self._builder = builder
            self._default_values = {**previous_defaults, str(node.value): source}
            try:
                converted = self._emit_protocol_value(node, protocol_type)  # type: ignore[attr-defined]
                builder = self._builder
                owns_protocol_snapshot = True
            finally:
                self._builder, self._default_values = previous_builder, previous_defaults
                self._analysis["node_types"].pop(id(node), None)  # type: ignore[attr-defined]
        elif self._protocol_value_type(protocol_type):
            class_type = source_type
            payload = source
            option_layers = []
            option_type = target_type
            while isinstance(option_type, OptionType) and isinstance(class_type, OptionType):
                option_layers.append((option_type, builder.extract_value(payload, 0)))
                payload = builder.extract_value(payload, 1)
                option_type = option_type.inner
                class_type = class_type.inner
            while isinstance(option_type, OptionType):
                option_layers.append((option_type, ir.Constant(ir.IntType(1), 1)))
                option_type = option_type.inner
            if (
                not preserve_frozen
                and not option_layers
                and isinstance(class_type, (ClassType, GenericType))
                and not self._protocol_value_type(class_type)  # type: ignore[attr-defined]
            ):
                payload = self._snapshot_typeops_value(payload, class_type, builder)  # type: ignore[attr-defined]
                owns_protocol_snapshot = True
            if self._protocol_value_type(class_type):  # type: ignore[attr-defined]
                converted = self._emit_parent_protocol_value(payload, class_type, protocol_type, builder)  # type: ignore[attr-defined]
                if not option_layers:
                    retain = self.module.globals.get("sigil_class_retain") or ir.Function(
                        self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_class_retain"
                    )
                    builder.call(retain, (builder.extract_value(converted, 0),))
            else:
                witness = self._junction_protocol_witness(class_type, protocol_type)
                converted = ir.Constant(self._llvm_type(protocol_type), None)
                converted = builder.insert_value(converted, builder.bitcast(payload, pointer), 0)
                converted = builder.insert_value(converted, witness, 1)
            for layer_type, present in reversed(option_layers):
                option = ir.Constant(self._llvm_type(layer_type), None)
                option = builder.insert_value(option, present, 0)
                converted = builder.insert_value(option, converted, 1)
        elif (
            isinstance(source_type, TupleType)
            and isinstance(target_type, TupleType)
            and not source_type.variadic
            and target_type.variadic
        ):
            previous_builder = self._builder
            self._builder = builder
            try:
                converted = self._fixed_to_variadic_tuple(source, source_type, target_type)  # type: ignore[attr-defined]
                builder = self._builder
                owns_tuple_conversion = True
            finally:
                self._builder = previous_builder
        elif source_type != target_type and (
            isinstance(target_type, (OptionType, UnionType))
            or isinstance(source_type, UnionType)
            or isinstance(source_type, ResultType)
            and isinstance(target_type, ResultType)
            or isinstance(source_type, TupleType)
            and isinstance(target_type, TupleType)
            and source_type.variadic == target_type.variadic
            or isinstance(source_type, GenericType)
            and isinstance(target_type, GenericType)
            and isinstance(source_type.base, RecordType)
            and source_type.base == target_type.base
        ):
            previous_builder = self._builder
            self._builder = builder
            try:
                converted = self._prepare_destructuring_assignment_value(source, source_type, target_type)  # type: ignore[attr-defined]
                builder = self._builder
                owns_tuple_conversion = True
            finally:
                self._builder = previous_builder
        elif isinstance(source_type, JunctionType) and isinstance(target_type, JunctionType):
            previous_builder = self._builder
            self._builder = builder
            try:
                converted = self._emit_junction_retype(source, source_type, target_type)
            finally:
                self._builder = previous_builder
        else:
            converted = self._coerce_junction_argument(builder, source, source_type, target_type)
        if target_type == STRING:
            converted = own(converted, target_type, builder)
        if isinstance(target_type, OptionType) and self._type_ops_copy_owns(target_type) and not owns_tuple_conversion:
            converted = own(converted, target_type, builder)
        if (
            isinstance(target_type, ResultType)
            and not owns_tuple_conversion
            and (self._type_ops_copy_owns(target_type) or STRING in {target_type.success, target_type.error})
        ):
            converted = own(converted, target_type, builder)
        if isinstance(target_type, TupleType) and not owns_tuple_conversion:
            converted = own(converted, target_type, builder)
        if (
            (
                isinstance(source_type, ClassType)
                or isinstance(source_type, GenericType)
                and isinstance(source_type.base, ClassType)
            )
            and not owns_protocol_snapshot
            and (
                isinstance(target_type, ClassType)
                or isinstance(target_type, GenericType)
                and isinstance(target_type.base, ClassType)
                or self._protocol_value_type(target_type)
            )
        ):
            retain = self.module.globals.get("sigil_class_retain") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_class_retain"
            )
            builder.call(retain, (builder.bitcast(source, pointer),))
        if target_type == COMPLEX:
            malloc = compiler_c_function(self.module, "malloc")
            allocation = builder.call(malloc, (ir.Constant(ir.IntType(64), 16),))
            missing = builder.icmp_unsigned("==", allocation, ir.Constant(pointer, None))
            failed = callback.append_basic_block("allocation_failed")
            ready = callback.append_basic_block("allocation_ready")
            builder.cbranch(missing, failed, ready)
            failure_builder = ir.IRBuilder(failed)
            abort = compiler_c_function(self.module, "abort")
            failure_builder.call(abort, ())
            failure_builder.unreachable()
            builder.position_at_end(ready)
            heap_value = builder.bitcast(allocation, self._complex_type.as_pointer())
            builder.store(builder.load(converted), heap_value)
            converted = heap_value
        builder.store(converted, builder.bitcast(callback.args[1], self._llvm_type(target_type).as_pointer()))
        builder.ret_void()
        return callback

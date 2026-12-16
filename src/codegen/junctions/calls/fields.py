"""Junction field access and projection callbacks."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.symbols import ProtocolSymbol
from src.analyzer.types import ClassType, EntryType, GenericType, JunctionType, ProtocolType, RecordType, SemanticType
from src.parser.schema import ASTNode, ASTType


class JunctionFieldCallsCodegenMixin:
    def _emit_nested_junction_field_callback(self, member_type, plan, node, output_type) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_nested_field_callback_index", 0)
        self._junction_nested_field_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer.as_pointer(), pointer)),
            name=f".sigil.junction.nested.field.{index}",
        )
        receiver_name = f"__nested_junction_field_{index}"
        synthetic = ASTNode(
            type=ASTType.CLASS_MEMBER_ACCESS,
            value=receiver_name,
            children=node.children,
            metadata={"junction_member_plan": plan},
        )
        previous_builder = self._builder
        previous_locals = self._locals
        previous_types = self._local_semantic_types
        self._analysis["node_types"][id(synthetic)] = output_type
        try:
            self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
            address = self._builder.load(callback.args[0])
            self._locals = {receiver_name: self._builder.bitcast(address, self._llvm_type(member_type).as_pointer())}
            self._local_semantic_types = {receiver_name: member_type}
            value = self._emit_junction_member_call(synthetic)
            self._builder.store(
                value, self._builder.bitcast(callback.args[1], self._llvm_type(output_type).as_pointer())
            )
            self._builder.ret_void()
        finally:
            self._analysis["node_types"].pop(id(synthetic), None)
            self._builder = previous_builder
            self._locals = previous_locals
            self._local_semantic_types = previous_types
        return callback

    def _emit_junction_field_callback(
        self, receiver_type: SemanticType, member: ASTNode, result_type: SemanticType
    ) -> ir.Function:
        if self._protocol_value_type(receiver_type):
            return self._emit_junction_protocol_field_callback(receiver_type, member, result_type)
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_field_callback_index", 0)
        self._junction_field_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer.as_pointer(), pointer)),
            name=f".sigil.junction.field.{index}",
        )
        builder = ir.IRBuilder(callback.append_basic_block("entry"))
        receiver_address = builder.load(builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), 0)]))
        receiver = builder.load(builder.bitcast(receiver_address, self._llvm_type(receiver_type).as_pointer()))
        current_type = receiver_type
        current_value = receiver
        current_member = member
        value_is_owned = False
        while True:
            if current_member.type == ASTType.CALL_EXPRESSION:
                raise self._error("Nested junction member calls are not supported yet")
            if isinstance(current_type, JunctionType):
                path = []
                while True:
                    path.append(str(current_member.value))
                    if not current_member.children:
                        break
                    current_member = current_member.children[0]
                current_value = self._emit_junction_nested_field_projection(builder, current_value, current_type, path)
                value_is_owned = True
                break
            class_type = current_type.base if isinstance(current_type, GenericType) else current_type
            field_name = str(current_member.value)
            if isinstance(class_type, EntryType):
                field_index = 0 if field_name == "key" else 1
                current_value = builder.extract_value(current_value, field_index)
                field_type = class_type.elements[field_index]
            elif isinstance(class_type, RecordType):
                layout_name = self._record_layout_name(current_type)
                field_index = self._record_fields[layout_name][field_name]
                current_value = builder.extract_value(current_value, field_index)
                field_type = self._record_field_types[layout_name][field_name]
            elif isinstance(class_type, ClassType):
                layout_name = (
                    self._specialized_class_name(current_type.base.name, current_type.arguments)
                    if isinstance(current_type, GenericType)
                    else class_type.name
                )
                field_index = self._class_fields[layout_name][field_name]
                field_pointer = builder.gep(
                    current_value,
                    [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), field_index + 3)],
                    inbounds=True,
                )
                current_value = builder.load(field_pointer)
                field_type = self._class_field_types[layout_name][field_name]
            elif isinstance(class_type, ProtocolType):
                current_value, _ = self._emit_junction_project_value(builder, current_value, current_type, [field_name])
                field_type = self._junction_projected_type(current_type, [field_name])
            else:
                raise self._error(f"Cannot lower nested junction member access on '{current_type}'")
            if not current_member.children:
                break
            current_member = current_member.children[0]
            current_type = field_type
        value = current_value
        output_type = self._llvm_type(result_type)
        if (
            value.type != output_type
            and isinstance(value.type, ir.PointerType)
            and isinstance(output_type, ir.PointerType)
        ):
            value = builder.bitcast(value, output_type)
        owned_slot = builder.alloca(output_type, name="junction_field_result")
        builder.store(value, owned_slot)
        type_ops = self._emit_type_ops_callbacks(result_type)
        if not value_is_owned:
            if self._type_ops_contains_complex(result_type):
                value = self._snapshot_typeops_value(value, result_type, builder)  # type: ignore[attr-defined]
                builder.store(value, owned_slot)
            else:
                builder.call(type_ops[1], (builder.bitcast(owned_slot, pointer),))
        value = builder.load(owned_slot)
        builder.store(value, builder.bitcast(callback.args[1], output_type.as_pointer()))
        builder.ret_void()
        return callback

    def _emit_junction_nested_field_projection(
        self, builder: ir.IRBuilder, value: ir.Value, junction_type: JunctionType, path: list[str]
    ) -> ir.Value:
        result_members = [self._junction_projected_type(item, path) for item in junction_type.members]
        pointer = ir.IntType(8).as_pointer()
        case_type = self.module.context.get_identified_type("sigil.junction_unary_case")
        if case_type.is_opaque:
            case_type.set_body(pointer, pointer, pointer, pointer, pointer)
        cases = builder.alloca(ir.ArrayType(case_type, len(junction_type.members)), name="nested_junction_field_cases")
        for index, (input_type, output_type) in enumerate(zip(junction_type.members, result_members, strict=True)):
            callback = self._emit_junction_projection_callback(input_type, path, output_type)
            printer = self._junction_print_callback(output_type)
            previous_builder = self._builder
            self._builder = builder
            try:
                fields = (
                    self._emit_string(str(input_type)),
                    self._junction_type_ops_descriptor(output_type).bitcast(pointer),
                    self._emit_string(str(output_type)),
                    printer.bitcast(pointer) if printer is not None else ir.Constant(pointer, None),
                    callback.bitcast(pointer),
                )
            finally:
                self._builder = previous_builder
            entry = ir.Constant(case_type, None)
            for field_index, field in enumerate(fields):
                entry = builder.insert_value(entry, field, field_index)
            builder.store(
                entry,
                builder.gep(cases, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]),
            )
        runtime = self.module.globals.get("sigil_junction_map_unary") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (pointer, ir.IntType(8), pointer, ir.IntType(64))),
            name="sigil_junction_map_unary",
        )
        return builder.call(
            runtime,
            (
                value,
                ir.Constant(ir.IntType(8), int(junction_type.mode == "all")),
                builder.bitcast(cases, pointer),
                ir.Constant(ir.IntType(64), len(junction_type.members)),
            ),
            name="nested_junction_field_result",
        )

    def _junction_projected_type(self, semantic_type: SemanticType, path: list[str]) -> SemanticType:
        if isinstance(semantic_type, JunctionType):
            return JunctionType(
                semantic_type.mode,
                tuple(self._junction_projected_type(member, path) for member in semantic_type.members),
            )
        field_name = path[0]
        class_type = semantic_type.base if isinstance(semantic_type, GenericType) else semantic_type
        if isinstance(class_type, EntryType):
            field_type = class_type.elements[0 if field_name == "key" else 1]
        elif isinstance(class_type, RecordType):
            layout = self._record_layout_name(semantic_type)
            field_type = self._record_field_types[layout][field_name]
        elif isinstance(class_type, ClassType):
            layout = (
                self._specialized_class_name(semantic_type.base.name, semantic_type.arguments)
                if isinstance(semantic_type, GenericType)
                else class_type.name
            )
            field_type = self._class_field_types[layout][field_name]
        elif isinstance(class_type, ProtocolType):
            protocol = self._junction_protocol_symbol(class_type)
            if protocol is None or field_name not in protocol.attributes:
                raise self._error(f"Cannot project unknown protocol field '{field_name}'")
            bindings = (
                dict(zip(protocol.type_parameters, semantic_type.arguments, strict=True))
                if isinstance(semantic_type, GenericType)
                else {}
            )
            if isinstance(semantic_type, GenericType):
                bindings.update(dict(semantic_type.associated_bindings))
            field_type = self._substitute_type(protocol.attributes[field_name].type, bindings)
        else:
            raise self._error(f"Cannot project nested junction field from '{semantic_type}'")
        return field_type if len(path) == 1 else self._junction_projected_type(field_type, path[1:])

    def _junction_protocol_symbol(self, protocol_type: ProtocolType) -> ProtocolSymbol | None:
        protocol = self._analysis["symbols"].get(protocol_type.name)
        if isinstance(protocol, ProtocolSymbol):
            return protocol
        return next(
            (
                candidate
                for candidate in self._analysis["symbols"].values()
                if isinstance(candidate, ProtocolSymbol)
                and (candidate.name == protocol_type.name or candidate.codegen_name == protocol_type.name)
            ),
            None,
        )

    def _emit_junction_projection_callback(self, semantic_type: SemanticType, path: list[str], result_type):
        pointer = ir.IntType(8).as_pointer()
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer, pointer)),
            name=f".sigil.junction.project.{getattr(self, '_junction_projection_callback_index', 0)}",
        )
        self._junction_projection_callback_index = getattr(self, "_junction_projection_callback_index", 0) + 1
        builder = ir.IRBuilder(callback.append_basic_block("entry"))
        source = builder.load(builder.bitcast(callback.args[0], self._llvm_type(semantic_type).as_pointer()))
        value, value_is_owned = self._emit_junction_project_value(builder, source, semantic_type, path)
        if not value_is_owned:
            if self._type_ops_contains_complex(result_type):
                value = self._snapshot_typeops_value(value, result_type, builder)  # type: ignore[attr-defined]
            else:
                value_slot = builder.alloca(self._llvm_type(result_type), name="junction_projection_value")
                builder.store(value, value_slot)
                callbacks = self._emit_type_ops_callbacks(result_type)
                builder.call(callbacks[1], (builder.bitcast(value_slot, pointer),))
        builder.store(value, builder.bitcast(callback.args[1], self._llvm_type(result_type).as_pointer()))
        builder.ret_void()
        return callback

    def _emit_junction_project_value(
        self, builder: ir.IRBuilder, value: ir.Value, semantic_type: SemanticType, path: list[str]
    ) -> tuple[ir.Value, bool]:
        if isinstance(semantic_type, JunctionType):
            projected = self._emit_junction_nested_field_projection(builder, value, semantic_type, path)
            return projected, True
        field_name = path[0]
        class_type = semantic_type.base if isinstance(semantic_type, GenericType) else semantic_type
        if isinstance(class_type, EntryType):
            index = 0 if field_name == "key" else 1
            field_value = builder.extract_value(value, index)
            field_type = class_type.elements[index]
        elif isinstance(class_type, RecordType):
            layout = self._record_layout_name(semantic_type)
            index = self._record_fields[layout][field_name]
            field_value = builder.extract_value(value, index)
            field_type = self._record_field_types[layout][field_name]
        elif isinstance(class_type, ClassType):
            layout = (
                self._specialized_class_name(semantic_type.base.name, semantic_type.arguments)
                if isinstance(semantic_type, GenericType)
                else class_type.name
            )
            index = self._class_fields[layout][field_name]
            field_pointer = builder.gep(
                value,
                [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index + 3)],
                inbounds=True,
            )
            field_value = builder.load(field_pointer)
            field_type = self._class_field_types[layout][field_name]
        elif isinstance(class_type, ProtocolType):
            protocol = self._junction_protocol_symbol(class_type)
            if protocol is None or field_name not in protocol.attributes:
                raise self._error(f"Cannot project unknown protocol field '{field_name}'")
            bindings = (
                dict(zip(protocol.type_parameters, semantic_type.arguments, strict=True))
                if isinstance(semantic_type, GenericType)
                else {}
            )
            if isinstance(semantic_type, GenericType):
                bindings.update(dict(semantic_type.associated_bindings))
            field_type = self._substitute_type(protocol.attributes[field_name].type, bindings)
            protocol_name = self._protocol_global_name(semantic_type)
            slot = self._protocol_slots[protocol_name][f"{field_name}.read"]
            data = builder.extract_value(value, 0)
            witness = builder.extract_value(value, 1)
            function_pointer = builder.load(
                builder.gep(witness, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), slot)])
            )
            function_type = ir.FunctionType(self._llvm_type(field_type), (ir.IntType(8).as_pointer(),))
            callee = builder.bitcast(function_pointer, function_type.as_pointer())
            field_value = builder.call(callee, (data,))
        else:
            raise self._error(f"Cannot project nested junction field from '{semantic_type}'")
        if len(path) == 1:
            return field_value, False
        return self._emit_junction_project_value(builder, field_value, field_type, path[1:])

    def _emit_junction_protocol_field_callback(
        self, receiver_type: SemanticType, member: ASTNode, result_type: SemanticType
    ) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_field_callback_index", 0)
        self._junction_field_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer.as_pointer(), pointer)),
            name=f".sigil.junction.protocol.field.{index}",
        )
        builder = ir.IRBuilder(callback.append_basic_block("entry"))
        receiver_address = builder.load(builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), 0)]))
        receiver = builder.load(builder.bitcast(receiver_address, self._llvm_type(receiver_type).as_pointer()))
        if member.children:
            path = []
            while True:
                path.append(str(member.value))
                if not member.children:
                    break
                member = member.children[0]
            value, value_is_owned = self._emit_junction_project_value(builder, receiver, receiver_type, path)
            if not value_is_owned:
                value_slot = builder.alloca(self._llvm_type(result_type), name="junction_protocol_nested_field_value")
                builder.store(value, value_slot)
                callbacks = self._emit_type_ops_callbacks(result_type)
                if self._type_ops_contains_complex(result_type):
                    value = self._snapshot_typeops_value(value, result_type, builder)  # type: ignore[attr-defined]
                else:
                    builder.call(callbacks[1], (builder.bitcast(value_slot, ir.IntType(8).as_pointer()),))
            builder.store(value, builder.bitcast(callback.args[1], self._llvm_type(result_type).as_pointer()))
            builder.ret_void()
            return callback
        protocol_name = self._protocol_global_name(receiver_type)
        field_name = str(member.value)
        slot = self._protocol_slots[protocol_name][f"{field_name}.read"]
        witness = builder.extract_value(receiver, 1, name="junction_protocol_witness")
        data = builder.extract_value(receiver, 0, name="junction_protocol_data")
        function_pointer = builder.load(
            builder.gep(witness, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), slot)]),
            name="junction_protocol_field_pointer",
        )
        function_type = ir.FunctionType(self._llvm_type(result_type), (pointer,))
        callee = builder.bitcast(function_pointer, function_type.as_pointer())
        value = builder.call(callee, (data,), name="junction_protocol_field_read")
        value_slot = builder.alloca(self._llvm_type(result_type), name="junction_protocol_field_value")
        builder.store(value, value_slot)
        callbacks = self._emit_type_ops_callbacks(result_type)
        if self._type_ops_contains_complex(result_type):
            value = self._snapshot_typeops_value(value, result_type, builder)  # type: ignore[attr-defined]
        else:
            builder.call(callbacks[1], (builder.bitcast(value_slot, pointer),))
        builder.store(value, builder.bitcast(callback.args[1], self._llvm_type(result_type).as_pointer()))
        builder.ret_void()
        return callback

    fn protocol_part(self, value: Operand, index: int64) -> string:
        return self.output(`extractvalue {PROTOCOL_VALUE} {value.value}, {index}`)

    fn protocol_slot(self, table: string, index: int64) -> string:
        let address = self.output(`getelementptr ptr, ptr {table}, i64 {index}`)
        return self.output(`load ptr, ptr {address}`)

    fn protocol_pair(self, kind: string, data: string, witness: string, owned: bool) -> Operand:
        let pair = self.output(`insertvalue {PROTOCOL_VALUE} zeroinitializer, ptr {data}, 0`)
        let value = self.output(`insertvalue {PROTOCOL_VALUE} {pair}, ptr {witness}, 1`)
        return Operand { kind: kind, value: value, owned: owned }

    fn register_protocol_tag(self, kind: string) -> string:
        let symbol = protocol_tag(kind)
        self.native_declarations.set(symbol, `{symbol} = private constant i8 0`)
        return symbol

    fn register_protocol_witness(self, concrete: string, layout: LoweredProtocol) -> string:
        let witness = protocol_witness_name(layout.name, concrete)
        if self.layouts.witnesses.get(witness) is ProtocolWitness:
            return witness
        self.layouts.witnesses.set(witness, ProtocolWitness { concrete: concrete, requirement: layout.name })
        let instance = self.layouts.object_layout(concrete)
        if instance is LoweredClass:
            for name in layout.methods:
                let required = layout.source.methods.get(name)
                let actual = instance.method(name)
                if (required is ClassMethod and actual is ClassMethod and user_effects(required.signature) and
                    user_effects(actual.signature) and actual.signature.generics.names.len() == 0):
                    let _ = self.method_dispatch_label(concrete, actual.signature, [], from_super=false)
        for name in layout.parents:
            let parent = self.layouts.protocol_layout(name)
            if parent is LoweredProtocol:
                let _ = self.register_protocol_witness(concrete, parent)
        return witness

    fn convert_protocol(self, operand: Operand, target: string, layout: LoweredProtocol, node: Node) -> Result[Operand, CodegenError]:
        let source = self.layouts.protocol_layout(operand.kind)
        if source is LoweredProtocol:
            if source.name == layout.name:
                return Ok(Operand { ...operand, kind: target })
            let index = source.parent_slot(layout.name)
            if index < 0:
                return Err(unsupported(node))
            let table = self.protocol_part(operand, 1)
            let witness = self.protocol_slot(table, index)
            return Ok(self.protocol_pair(target, self.protocol_part(operand, 0), witness, operand.owned))
        let witness = self.register_protocol_witness(operand.kind, layout)
        if self.layouts.object_layout(operand.kind) is LoweredClass:
            return Ok(self.protocol_pair(target, operand.value, witness, operand.owned))
        if self.layouts.record_layout(operand.kind) is not LoweredRecord:
            return Err(unsupported(node))
        let ty = self.layouts.llvm_type(operand.kind)
        let slot = self.entry_slot(ty)
        let value = self.retain(operand)
        self.lines.append(`    store {ty} {value}, ptr {slot}`)
        let table = protocol_box_table(operand.kind)
        let boxed = self.output(`call ptr @sigil_enum_new(ptr {table}, i64 0, ptr {slot})`)
        self.element_types.add(operand.kind)
        return Ok(self.protocol_pair(target, boxed, witness, true))

    fn protocol_unbox(self, source: Operand, kind: string) -> Operand:
        let data = self.protocol_part(source, 0)
        let value = self.layouts.record_layout(kind) is LoweredRecord ? self.boxed_record(data, kind) : data
        return Operand { kind: kind, value: value }

    fn boxed_record(self, data: string, kind: string) -> string:
        let header = '{ i64, ptr, i64 }'
        let fields = self.output(`getelementptr {header}, ptr {data}, i32 1`)
        return self.output(`load {self.layouts.llvm_type(kind)}, ptr {fields}`)

    fn protocol_matches(self, operand: Operand, kind: string) -> string:
        if self.layouts.object_layout(kind) is LoweredClass:
            # Classes preserve their dynamic receiver across upcasts. Record
            # boxes use a distinct vtable and cannot match a class.
            self.layouts.protocol_class_tests.add(kind)
            let table = self.object_vtable(self.protocol_part(operand, 0))
            let check = class_symbol(kind, 'protocol_type_test')
            return self.output(`call i1 {check}(ptr {table})`)
        let tag = self.register_protocol_tag(kind)
        let table = self.protocol_part(operand, 1)
        let concrete = self.protocol_slot(table, 0)
        return self.output(`icmp eq ptr {concrete}, {tag}`)

    fn protocol_field_read(self, operand: Operand, layout: LoweredProtocol, name: string, kind: string) -> Operand:
        let data = self.protocol_part(operand, 0)
        let table = self.protocol_part(operand, 1)
        let callee = self.protocol_slot(table, layout.slot(name))
        let value = self.output(`call {self.layouts.payload_type(kind)} {callee}(ptr {data})`)
        return Operand { kind: kind, value: value }

    fn protocol_member(self, receiver: Operand, layout: LoweredProtocol, member: Node, token: Token) -> Result[Operand, CodegenError]:
        let index = layout.slot(member.value)
        if index < 0:
            return Err(unsupported(member))
        if member.kind == 'CallExpression':
            let method = layout.source.methods.get(member.value)
            if (method is not ClassMethod or method.is_static or method.signature.asynchronous or
                method.signature.generics.names.len() != 0):
                return Err(unsupported(member))
            let start = self.managed_slots.len()
            let held = Operand { ...receiver, value: self.retain(receiver), owned: true }
            self.hold_temporary(held)
            let types: list[string] = []
            let instance = junction_kind(receiver.kind) ? junction_parts(receiver.kind).get(0) : receiver.kind
            for kind in method.signature.parameter_types:
                types.append(kind == '$Self' ? instance : kind)
            let returns = protocol_return_kind(method.signature.return_type, instance)
            let call = Signature(member.value, member.token, method.signature.parameters, types, returns, [], method.signature.generics)
            call.effects := method.signature.effects
            call.default_effects := method.signature.default_effects
            let result_kind = self.node_kind(member)
            let distributed: set[int64] = junction_kind(result_kind) ? self.junction_parameters(member, call) : {}
            let label = class_symbol(layout.name, `protocol.{member.value}`)
            let arguments = try self.call_arguments(member, call, method.signature.module_name, label, held,
                                                    bindings=method.signature.class_bindings, distributed=distributed)
            if distributed.len() != 0 or junction_kind(held.kind):
                if user_effects(call):
                    return Err(unsupported(member))
                return self.distribute_method(member, result_kind, call, held, arguments, distributed, start)
            let data = self.protocol_part(held, 0)
            let table = self.protocol_part(held, 1)
            let callee = self.protocol_slot(table, index)
            return self.invoke_method(callee, call, arguments, start, member, data)
        let field = layout.source.field(member.value)
        if member.kind != 'ClassMemberAccess' or field is not RecordField:
            return Err(unsupported(member))
        let borrowed = self.protocol_field_read(receiver, layout, field.name, field.kind)
        let value = receiver.owned ? Operand { ...borrowed, value: self.retain(borrowed), owned: self.needs_storage(field.kind) } : borrowed
        self.release(receiver)
        return member.children.len() == 0 ? Ok(value) : self.member_access(value, member.children.get(0), token)

    fn assign_protocol_field(self, receiver: Operand, layout: LoweredProtocol, member: Node, node: Node) -> Result[Operand, CodegenError]:
        let field = layout.source.field(member.value)
        if field is not RecordField or not field.mutable or member.kind != 'ClassMemberAccess' or member.children.len() != 0:
            return Err(unsupported(member))
        let start = self.managed_slots.len()
        let held = Operand { ...receiver, value: self.retain(receiver), owned: true }
        self.hold_temporary(held)
        let before = node.token.kind in ['=', ':='] ? '' : self.protocol_field_read(held, layout, field.name, field.kind).value
        if node.token.kind in ['++', '--']:
            let old = Operand { kind: field.kind, value: before }
            let previous = Operand { ...old, value: self.retain(old), owned: self.needs_storage(field.kind) }
            let updated = (junction_kind(field.kind) ? try self.distribute_unary(node, old, field.kind) :
                           try self.assignment_value(node, field.kind, before))
            self.write_protocol_field(held, layout, member, updated)
            self.release(updated)
            self.release_temporaries(start)
            return Ok(previous)
        let converted = try self.assignment_value(node, field.kind, before)
        let returned = Operand { ...converted, value: self.retain(converted), owned: self.needs_storage(field.kind) }
        self.write_protocol_field(held, layout, member, returned)
        self.release_temporaries(start)
        return Ok(returned)

    fn write_protocol_field(self, held: Operand, layout: LoweredProtocol, member: Node, returned: Operand) -> None:
        let data = self.protocol_part(held, 0)
        let table = self.protocol_part(held, 1)
        let callee = self.protocol_slot(table, layout.slot(member.value) + 1)
        # A synthesized witness has no source location of its own.
        let payload = returned.kind == 'none' ? '0' : returned.value
        self.lines.append(`    call void {callee}(ptr {data}, {self.layouts.payload_type(returned.kind)} {payload}, ptr null, i64 0)`)

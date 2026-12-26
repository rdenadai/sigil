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

    fn convert_protocol(self, operand: Operand, target: string, layout: LoweredProtocol, node: Node) -> Result[Operand, CodegenError]:
        let source = self.layouts.protocols.get(operand.kind)
        if source is LoweredProtocol:
            if source.name == layout.name:
                return Ok(Operand { ...operand, kind: target })
            let index = source.parent_slot(layout.name)
            if index < 0:
                return Err(unsupported(node))
            let table = self.protocol_part(operand, 1)
            let witness = self.protocol_slot(table, index)
            return Ok(self.protocol_pair(target, self.protocol_part(operand, 0), witness, operand.owned))
        let witness = protocol_witness_name(layout.name, operand.kind)
        self.layouts.witnesses.set(witness, ProtocolWitness { concrete: operand.kind, requirement: layout.name })
        for parent in layout.parents:
            self.layouts.witnesses.set(protocol_witness_name(parent, operand.kind),
                ProtocolWitness { concrete: operand.kind, requirement: parent })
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
        let tag = self.register_protocol_tag(kind)
        let table = self.protocol_part(operand, 1)
        let concrete = self.protocol_slot(table, 0)
        return self.output(`icmp eq ptr {concrete}, {tag}`)

    fn protocol_field_read(self, operand: Operand, layout: LoweredProtocol, name: string, kind: string) -> Operand:
        let data = self.protocol_part(operand, 0)
        let table = self.protocol_part(operand, 1)
        let callee = self.protocol_slot(table, layout.slot(name))
        let value = self.output(`call {self.layouts.llvm_type(kind)} {callee}(ptr {data})`)
        return Operand { kind: kind, value: value }

    fn protocol_member(self, receiver: Operand, layout: LoweredProtocol, member: Node, token: Token) -> Result[Operand, CodegenError]:
        let index = layout.slot(member.value)
        if index < 0:
            return Err(unsupported(member))
        if member.kind == 'CallExpression':
            let method = layout.source.methods.get(member.value)
            if (method is not ClassMethod or method.is_static or method.signature.asynchronous or
                method.signature.generics.names.len() != 0 or method.signature.effects.len() != 0):
                return Err(unsupported(member))
            let start = self.managed_slots.len()
            let held = Operand { ...receiver, value: self.retain(receiver), owned: true }
            self.hold_temporary(held)
            let types: list[string] = []
            for kind in method.signature.parameter_types:
                types.append(kind == '$Self' ? receiver.kind : kind)
            let returns = protocol_return_kind(method.signature.return_type, receiver.kind)
            let call = Signature(member.value, member.token, method.signature.parameters, types, returns, [], method.signature.generics)
            let arguments = try self.call_arguments(member, call, self.scope, '')
            let data = self.protocol_part(held, 0)
            let table = self.protocol_part(held, 1)
            let callee = self.protocol_slot(table, index)
            let result = self.object_invoke(callee, returns, arguments, data)
            self.release_temporaries(start)
            return Ok(result)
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
        let converted = try self.assignment_value(node, field.kind, before)
        let returned = Operand { ...converted, value: self.retain(converted), owned: self.needs_storage(field.kind) }
        let data = self.protocol_part(held, 0)
        let table = self.protocol_part(held, 1)
        let callee = self.protocol_slot(table, layout.slot(member.value) + 1)
        let place = (node.token.line << 32) | node.token.column
        self.lines.append(`    call void {callee}(ptr {data}, {self.layouts.llvm_type(field.kind)} {returned.value}, ptr @{self.source_label}, i64 {place})`)
        self.release_temporaries(start)
        return Ok(returned)

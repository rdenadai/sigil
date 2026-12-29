    fn assign_junction_field(self, node: Node, member: Node, receiver: Operand, fields: string) -> Result[Operand, CodegenError]:
        let start = self.managed_slots.len()
        let held = self.hold_argument(receiver)
        let compound = node.token.kind != ':='
        let previous = 'null'
        if compound:
            let snapshot = self.hold_argument(try self.distribute_unary(member, held, fields))
            previous := snapshot.value
        let value = self.hold_argument(try self.expression(node.children.get(1)))
        try self.junction_field_write(node, member, held, fields, value, previous)
        let result = (compound ? try self.distribute_unary(member, held, fields) :
                      Operand { ...value, value: self.retain(value), owned: self.needs_storage(value.kind) })
        self.release_temporaries(start)
        return Ok(result)

    fn junction_field_write(self, node: Node, member: Node, receiver: Operand, fields: string,
                            value: Operand, previous: string) -> Result[None, CodegenError]:
        let members = junction_parts(receiver.kind)
        let results = junction_parts(fields)
        if members.len() != results.len():
            return Err(unsupported(node))
        let storage = self.entry_slot(self.layouts.element_storage_type(value.kind))
        self.store_element(storage, value.kind, value.value)
        let case_type = '{ ptr, ptr, ptr }'
        let array_type = `[{members.len()} x {case_type}]`
        let cases = members.len() == 0 ? 'null' : self.entry_slot(array_type)
        for index in 0..members.len():
            let kind = members.get(index)
            let apply = try self.junction_write_callback(node, member, kind, results.get(index), value.kind)
            let item = self.output(`getelementptr inbounds {array_type}, ptr {cases}, i32 0, i64 {index}`)
            let entries = [self.junction_tag(kind), apply, 'null']
            for field in 0..entries.len():
                let slot = self.output(`getelementptr inbounds {case_type}, ptr {item}, i32 0, i32 {field}`)
                self.lines.append(`    store ptr {entries.get(field)}, ptr {slot}`)
        self.native_declarations.set('sigil_junction_map_write', 'declare void @sigil_junction_map_write(ptr, ptr, ptr, ptr, i64)')
        self.lines.append(`    call void @sigil_junction_map_write(ptr {receiver.value}, ptr {storage}, ptr {previous}, ptr {cases}, i64 {members.len()})`)
        return Ok(None)

    fn junction_write_callback(self, node: Node, member: Node, kind: string, field_kind: string,
                               source_kind: string) -> Result[string, CodegenError]:
        let context = encoding.hex(encoding.utf8(','.join([node.token.kind, kind, field_kind, source_kind])))
        let name = `.sigil.junction.write{self.source_label}.{node.token.line}.{node.token.column}.{context}`
        if self.native_declarations.get(name) is None:
            let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                         self.element_types, self.native_declarations, self.global_slots)
            let receiver = Operand { kind: kind, value: emitter.load_element('%receiver', kind) }
            let value = Operand { kind: source_kind, value: emitter.load_element('%value', source_kind) }
            if junction_kind(kind):
                let previous = node.token.kind == ':=' ? 'null' : emitter.load_element('%previous', field_kind)
                try emitter.junction_field_write(node, member, receiver, field_kind, value, previous)
            else:
                try emitter.write_junction_member(node, member, receiver, value)
            emitter.lines.append('    ret void')
            let header = `internal void @{name}(ptr %receiver, ptr %value, ptr %previous)`
            self.native_declarations.set(name, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return Ok(`@{name}`)

    fn write_junction_member(self, node: Node, member: Node, receiver: Operand, value: Operand) -> Result[None, CodegenError]:
        let holder = receiver
        let field = member
        loop field.kind == 'ClassMemberAccess':
            let interface_layout = self.layouts.protocol_layout(holder.kind)
            if interface_layout is LoweredProtocol:
                let entry = interface_layout.source.field(field.value)
                if entry is not RecordField:
                    return Err(unsupported(field))
                if field.children.len() == 1:
                    holder := self.protocol_field_read(holder, interface_layout, entry.name, entry.kind)
                    field := field.children.get(0)
                    continue
                if field.children.len() != 0 or not entry.mutable:
                    return Err(unsupported(field))
                let stored = (node.token.kind == ':=' ? try self.convert(value, entry.kind, node.children.get(1)) :
                              try self.junction_compound_value(node, entry.kind, value))
                self.write_protocol_field(holder, interface_layout, field, node.token, stored)
                self.release(stored)
                return Ok(None)
            let layout = self.layouts.object_layout(holder.kind)
            if layout is not LoweredClass:
                return Err(unsupported(field))
            let index = layout.field_index(field.value)
            if index < 0:
                return Err(unsupported(field))
            let slot = self.object_field(holder, layout, index)
            if field.children.len() == 0:
                self.check_object_writable(holder, node.token)
                let child = node.children.get(1)
                let stored = (node.token.kind == ':=' ? try self.convert(value, slot.kind, child) :
                              try self.junction_compound_value(node, slot.kind, value))
                self.store_object_field(slot, stored)
                return Ok(None)
            holder := self.load_slot(slot, slot.kind)
            field := field.children.get(0)
        return Err(unsupported(field))

    fn junction_compound_value(self, node: Node, kind: string, value: Operand) -> Result[Operand, CodegenError]:
        let spelling = node.token.kind
        let operator = spelling.slice(0, spelling.len() - 1)
        let before = self.load_element('%previous', kind)
        let right = try self.coerce(value, kind, node.children.get(1))
        if floating(kind):
            return self.float_binary(node, kind, operator, before, right)
        return self.integer_binary(node, kind, operator, before, right)

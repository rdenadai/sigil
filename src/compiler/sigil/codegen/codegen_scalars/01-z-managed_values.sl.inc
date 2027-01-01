    fn needs_storage(self, kind: string) -> bool:
        return (callable_kind(kind) or self.layouts.reference_family(kind) != '' or self.layouts.record_layout(kind) is LoweredRecord or
                self.layouts.protocol_layout(kind) is LoweredProtocol or tagged_parts(kind).len() > 0 or fixed_tuple_kind(kind))

    fn track_value(self, operand: Operand, retaining: bool) -> None:
        if callable_kind(operand.kind):
            let operation = retaining ? 'retain' : 'release'
            let callee = `sigil_closure_{operation}`
            self.native_declarations.set(callee, `declare void @{callee}(ptr)`)
            let environment = self.output(`extractvalue {CALLABLE_VALUE} {operand.value}, 1`)
            self.lines.append(`    call void @{callee}(ptr {environment})`)
            return
        if self.layouts.protocol_layout(operand.kind) is LoweredProtocol:
            let operation = retaining ? 'retain' : 'release'
            let data = self.protocol_part(operand, 0)
            let witness = self.protocol_part(operand, 1)
            self.lines.append(`    call void @sigil_protocol_{operation}(ptr {data}, ptr {witness})`)
            return
        let family = self.layouts.reference_family(operand.kind)
        if family != '':
            let operation = retaining ? 'retain' : 'release'
            let callee = `sigil_{family}_{operation}`
            if family in ['task', 'matrix', 'junction'] or self.layouts.native_handle_family(operand.kind) != '':
                self.native_declarations.set(callee, `declare void @{callee}(ptr)`)
            self.lines.append(`    call void @{callee}(ptr {operand.value})`)
            return
        let parts = tagged_parts(operand.kind)
        if parts.len() > 0:
            # Only the selected payload participates in ownership. A move
            # may clear the tag while leaving the old storage untouched.
            # Select zero for inactive fields without changing the CFG.
            let tag = ''
            for index in 0..parts.len():
                let kind = parts.get(index)
                if self.needs_storage(kind):
                    if tag == '':
                        tag := self.union_tag(operand)
                    let active = tag
                    if operand.kind.starts_with('Union['):
                        active := self.output(`icmp eq i32 {tag}, {index}`)
                    else if operand.kind.starts_with('Result['):
                        active := self.output(index == 0 ? `icmp ne i8 {tag}, 0` : `icmp eq i8 {tag}, 0`)
                    let field = self.tagged_member(operand, kind, index)
                    let ty = self.layouts.payload_type(kind)
                    let value = self.output(`select i1 {active}, {ty} {field.value}, {ty} zeroinitializer`)
                    self.track_value(Operand { kind: kind, value: value }, retaining)
            return
        if fixed_tuple_kind(operand.kind):
            let fields = tuple_parts(operand.kind)
            for index in 0..fields.len():
                let kind = fields.get(index)
                if self.needs_storage(kind):
                    let value = self.output(`extractvalue {self.layouts.llvm_type(operand.kind)} {operand.value}, {index}`)
                    self.track_value(Operand { kind: kind, value: value }, retaining)
            return
        let record_layout = self.layouts.record_layout(operand.kind)
        if record_layout is LoweredRecord:
            for index in 0..record_layout.fields.len():
                let kind = record_layout.fields.get(index).kind
                if self.needs_storage(kind):
                    let value = self.output(`extractvalue {self.layouts.llvm_type(operand.kind)} {operand.value}, {index}`)
                    self.track_value(Operand { kind: kind, value: value }, retaining)

    fn retain(self, value: Operand) -> string:
        if not value.owned:
            self.track_value(value, true)
        return value.value

    fn release(self, value: Operand) -> None:
        if value.owned:
            self.track_value(value, false)

    fn release_slot(self, slot: StorageSlot) -> None:
        let held = self.output(`load {self.layouts.llvm_type(slot.kind)}, ptr {slot.address}`)
        self.release(Operand { kind: slot.kind, value: held, owned: true })

    fn unwind(self, start: int64) -> None:
        let index = self.managed_slots.len()
        loop index > start:
            index -= 1
            self.release_slot(self.managed_slots.get(index))

    fn needs_storage(self, kind: string) -> bool:
        return kind == 'string' or self.layouts.get(kind) is LoweredRecord or sum_parts(kind).len() > 0 or list_element(kind) != ''

    fn track_value(self, operand: Operand, retaining: bool) -> None:
        if operand.kind == 'string' or list_element(operand.kind) != '':
            let operation = retaining ? 'retain' : 'release'
            let family = operand.kind == 'string' ? 'string' : 'list'
            self.lines.append(`    call void @sigil_{family}_{operation}(ptr {operand.value})`)
            return
        let parts = sum_parts(operand.kind)
        if parts.len() > 0:
            for index in 0..parts.len():
                let kind = parts.get(index)
                if self.needs_storage(kind):
                    let value = self.output(`extractvalue {llvm_type(operand.kind)} {operand.value}, {index + 1}`)
                    self.track_value(Operand { kind: kind, value: value }, retaining)
            return
        let record_layout = self.layouts.get(operand.kind)
        if record_layout is LoweredRecord:
            for index in 0..record_layout.fields.len():
                let kind = record_layout.fields.get(index).kind
                if self.needs_storage(kind):
                    let value = self.output(`extractvalue {llvm_type(operand.kind)} {operand.value}, {index}`)
                    self.track_value(Operand { kind: kind, value: value }, retaining)

    fn retain(self, value: Operand) -> string:
        if not value.owned:
            self.track_value(value, true)
        return value.value

    fn release(self, value: Operand) -> None:
        if value.owned:
            self.track_value(value, false)

    fn release_slot(self, slot: StorageSlot) -> None:
        let held = self.output(`load {llvm_type(slot.kind)}, ptr {slot.address}`)
        self.release(Operand { kind: slot.kind, value: held, owned: true })

    fn unwind(self, start: int64) -> None:
        let index = self.managed_slots.len()
        loop index > start:
            index -= 1
            self.release_slot(self.managed_slots.get(index))

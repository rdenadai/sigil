    fn prepare_postconditions(self, signature: Signature) -> None:
        for clause in signature.body:
            if clause.kind != 'ContractClause':
                break
            if clause.value == 'ensures':
                self.postconditions.append(clause)
        if self.postconditions.len() == 0:
            return
        # Whole-function clauses use the original argument values, even after rebinding in the body.
        for parameter in signature.parameters:
            let slot = self.values.get(parameter.value)
            if slot is StorageSlot and slot.kind != 'none':
                let operand = self.load_slot(slot, slot.kind)
                let ty = self.layouts.payload_type(slot.kind)
                let address = self.entry_slot(ty)
                self.lines.append(`    store {ty} {self.retain(operand)}, ptr {address}`)
                let original = StorageSlot { kind: slot.kind, address: address }
                self.postcondition_values.set(parameter.value, original)
                if self.needs_storage(slot.kind):
                    self.managed_slots.append(original)

    fn check_postconditions(self, value: Operand) -> Result[None, CodegenError]:
        let body = self.values
        self.values := self.postcondition_values.clone()
        if value.kind != 'none':
            let ty = self.layouts.payload_type(value.kind)
            let address = self.entry_slot(ty)
            self.lines.append(`    store {ty} {value.value}, ptr {address}`)
            self.values.set('result', StorageSlot { kind: value.kind, address: address })
        for clause in self.postconditions:
            try self.contract_check(clause, 'literal', 'function', 'null')
        self.values := body
        return Ok(None)

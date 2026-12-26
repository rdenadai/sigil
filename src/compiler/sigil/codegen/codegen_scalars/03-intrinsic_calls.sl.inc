    fn native_call(self, target: Signature, values: list[Operand], node: Node) -> Result[Operand, CodegenError]:
        let kind = target.return_type
        if kind != 'none' and not self.layouts.available(kind):
            return Err(unsupported(node))
        let callee = target.native_intrinsic
        let parameters: list[string] = []
        let arguments: list[string] = []
        for value in values:
            if not self.layouts.available(value.kind):
                return Err(unsupported(node))
            let ty = self.layouts.llvm_type(value.kind)
            parameters.append(ty)
            arguments.append(`{ty} {value.value}`)
        if callee.starts_with('llvm.'):
            if kind not in ['float32', 'float64']:
                return Err(unsupported(node))
            callee := `{callee}.{kind == 'float32' ? 'f32' : 'f64'}`
        let parts = sum_parts(kind)
        let eventual = task_result(kind)
        let returned_kind = eventual == '' ? kind : eventual
        let eventual_parts = sum_parts(returned_kind)
        let returned = eventual_parts.len() == 2 ? eventual_parts.get(0) : returned_kind
        let option = sum_parts(returned)
        let payload = option.len() == 1 ? option.get(0) : returned
        let listed = list_element(payload)
        let element = listed == '' ? iterator_element(payload) : listed
        let elements = element == '' ? map_parts(payload) : [element]
        for stored in elements:
            self.element_types.add(stored)
            parameters.append('ptr')
            arguments.append(`ptr @{element_operations(stored)}`)
        let aggregate = parts.len() > 0
        let slot = ''
        let ty = self.layouts.llvm_type(kind)
        let result_type = ty
        if aggregate:
            slot := self.entry_slot(ty)
            parameters.append('ptr')
            arguments.append(`ptr {slot}`)
            result_type := 'void'
        let declaration = `declare {result_type} @{callee}({', '.join(parameters)})`
        if self.native_declarations.get(callee, declaration) != declaration:
            return Err(CodegenError { message: `Conflicting native declarations for {callee}` })
        self.native_declarations.set(callee, declaration)
        let call = `call {result_type} @{callee}({', '.join(arguments)})`
        let result = ''
        if result_type == 'void':
            self.lines.append(`    {call}`)
            if aggregate:
                result := self.output(`load {ty}, ptr {slot}`)
        else:
            result := self.output(call)
        return Ok(Operand { kind: kind, value: result, owned: self.needs_storage(kind) })

    fn prepare_inherited_postconditions(self, layout: LoweredClass, signature: Signature) -> None:
        let index = layout.source.order.len()
        loop index > 1:
            index -= 1
            let ancestor = layout.source.order.get(index)
            let owner = layout.projections.get(ancestor, ancestor)
            let base = self.layouts.object_layout(owner)
            if base is LoweredClass:
                let method = base.source.methods.get(signature.name)
                if method is ClassMethod and not method.is_static and has_method_postcondition(method.signature):
                    self.inherited_postconditions.append(class_symbol(owner, `ensures.{signature.name}`))

    fn check_inherited_postconditions(self, result: Operand) -> None:
        let arguments: list[string] = []
        for slot in self.original_method_parameters:
            let operand = self.load_slot(slot, slot.kind)
            arguments.append(`{self.layouts.payload_type(slot.kind)} {operand.value}`)
        if result.kind != 'none':
            arguments.append(`{self.layouts.payload_type(result.kind)} {result.value}`)
        for target in self.inherited_postconditions:
            self.lines.append(`    call void {target}({', '.join(arguments)})`)

    fn lower_virtual_postcondition(self, layout: LoweredClass, method: ClassMethod) -> Result[list[string], CodegenError]:
        let signature = method.signature
        self.substitutions := layout.bindings
        let arguments = ['ptr %self']
        self.bind('self', Operand { kind: layout.source.name, value: '%self' })
        for parameter in self.bind_parameters(signature):
            arguments.append(parameter)
        let kind = signature.return_type
        if kind != 'none':
            arguments.append(`{self.layouts.payload_type(kind)} %result`)
            self.bind('result', Operand { kind: kind, value: '%result' })
        for clause in signature.body:
            if clause.kind != 'ContractClause':
                break
            if clause.value == 'ensures':
                try self.contract_check(clause, 'literal', 'function', 'null')
        self.release_function_values()
        self.lines.append('    ret void')
        let name = class_symbol(layout.source.name, `ensures.{signature.name}`)
        return Ok(self.defined_function(`void {name}({', '.join(arguments)})`, self.lines))

    fn run_virtual_preconditions(self, layout: LoweredClass, signature: Signature,
                                 parameters: list[string], required: string) -> Result[None, CodegenError]:
        let owner = layout.projections.get(required, required)
        let declared = self.layouts.object_layout(owner)
        if declared is not LoweredClass or declared.source.methods.get(signature.name) is not ClassMethod:
            return Err(CodegenError { message: `Missing precondition for {signature.name}` })
        let caller = self.take_contract_caller()
        self.pass_contract_caller(caller)
        let target = class_symbol(owner, `requires.{signature.name}`)
        self.lines.append(`    call void {target}({', '.join(parameters)})`)
        return Ok(None)

    fn lower_virtual_precondition(self, layout: LoweredClass, method: ClassMethod) -> Result[list[string], CodegenError]:
        let signature = method.signature
        self.substitutions := layout.bindings
        let arguments = ['ptr %self']
        self.bind('self', Operand { kind: layout.source.name, value: '%self' })
        for parameter in self.bind_parameters(signature):
            arguments.append(parameter)
        self.contract_caller := self.take_contract_caller()
        for clause in signature.body:
            if clause.kind != 'ContractClause':
                break
            if clause.value == 'requires':
                try self.precondition(clause)
        self.release_function_values()
        self.lines.append('    ret void')
        let name = class_symbol(layout.source.name, `requires.{signature.name}`)
        return Ok(self.defined_function(`void {name}({', '.join(arguments)})`, self.lines))

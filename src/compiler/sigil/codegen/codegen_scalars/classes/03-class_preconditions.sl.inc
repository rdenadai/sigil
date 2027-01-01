    fn run_virtual_preconditions(self, layout: LoweredClass, signature: Signature, parameters: list[string],
                                 required: string, specialization: Option[FunctionSpecialization]) -> Result[None, CodegenError]:
        let owner = layout.projections.get(required, required)
        let declared = self.layouts.object_layout(owner)
        if declared is not LoweredClass:
            return Err(CodegenError { message: `Missing precondition for {signature.name}` })
        let method = declared.source.methods.get(signature.name)
        if method is not ClassMethod:
            return Err(CodegenError { message: `Missing precondition for {signature.name}` })
        let target = class_symbol(owner, `requires.{signature.name}`)
        if specialization is FunctionSpecialization:
            let check = try self.specialize_precondition(declared, method, specialization, target)
            self.layouts.register_specialization(check)
            target := check.label
        let caller = self.take_contract_caller()
        self.pass_contract_caller(caller)
        self.lines.append(`    call void {target}({', '.join(parameters)})`)
        return Ok(None)

    fn specialize_precondition(self, owner: LoweredClass, method: ClassMethod, specialization: FunctionSpecialization,
                               label: string) -> Result[FunctionSpecialization, CodegenError]:
        let declared = method.signature
        let arguments = specialization.arguments
        if arguments.len() != declared.generics.names.len():
            return Err(unsupported(method.node))
        let bindings: map[string, string] = {}
        for name, kind in owner.bindings:
            bindings.set(name, kind)
        for index in 0..arguments.len():
            bindings.set(`${declared.generics.names.get(index)}`, arguments.get(index))
        let signature = Signature(declared.name, declared.token, declared.parameters, specialization.signature.parameter_types,
                                  'none', declared.body, declared.generics)
        signature.module_name := owner.source.module_name
        let suffix = encoding.hex(encoding.utf8(', '.join(arguments)))
        let check = FunctionSpecialization(`{label}.types.{suffix}`, signature, bindings)
        check.precondition := true
        check.receiver := owner.source.name
        check.method := method
        return Ok(check)

    fn lower_virtual_precondition(self, layout: LoweredClass, method: ClassMethod,
                                  specialization: Option[FunctionSpecialization] = None) -> Result[list[string], CodegenError]:
        let signature = specialization is FunctionSpecialization ? specialization.signature : method.signature
        self.substitutions := specialization is FunctionSpecialization ? specialization.bindings : layout.bindings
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
        let name = specialization is FunctionSpecialization ? specialization.label : class_symbol(layout.source.name, `requires.{signature.name}`)
        return Ok(self.defined_function(`void {name}({', '.join(arguments)})`, self.lines))

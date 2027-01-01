    fn class_value(self, kind: string) -> Operand:
        let label = `.sigil.class.value.{encoding.hex(encoding.utf8(kind))}`
        self.native_declarations.set(label, `@{label} = private constant i8 0`)
        return Operand { kind: kind, value: `@{label}` }

    fn check_decorator_value(self, failed: string, node: Node, reason: string, message: string) -> None:
        self.constants.set(reason, message)
        let label = self.next_label()
        self.lines.append(`    br i1 {failed}, label %decorator_bad{label}, label %decorator_ready{label}`)
        self.lines.append(`decorator_bad{label}:`)
        self.trap(reason, node.token)
        self.lines.append(`decorator_ready{label}:`)

    # A generic class is registered once per concrete layout. Reuse the
    # function specialization queue so the decorator itself can be generic
    # or imported and its result goes through the normal identity guard.
    fn class_registration_call(self, layout: LoweredClass, declared: Signature) -> Result[string, CodegenError]:
        let arguments: list[string] = []
        for name in declared.generics.names:
            let argument = layout.bindings.get(`${name}`)
            if argument is not string:
                return Err(unsupported(layout.source.node))
            arguments.append(argument)
        let kind = self.unit.analysis.records.substitute(declared.return_type, layout.bindings)
        if kind.contains('$') or declared.parameters.len() != 1 or user_effects(declared):
            return Err(unsupported(layout.source.node))
        let signature = Signature(declared.name, declared.token, declared.parameters, [kind], kind,
                                  declared.body, declared.generics)
        signature.module_name := declared.module_name
        let label = symbol(signature.module_name, signature.name)
        let target = `{label}.types.{encoding.hex(encoding.utf8(', '.join(arguments)))}`
        let request = FunctionSpecialization(target, signature, layout.bindings)
        request.arguments := arguments
        self.layouts.register_specialization(request)
        let value = self.class_value(kind)
        return Ok(`    call ptr {target}(ptr {value.value})`)

    fn factory_registration_call(self, selected: FunctionSpecialization, declared: Signature) -> string:
        let label = symbol(declared.module_name, declared.name)
        let target = `{label}.types.{encoding.hex(encoding.utf8(', '.join(selected.arguments)))}`
        let request = FunctionSpecialization(target, declared, selected.bindings)
        request.arguments := selected.arguments
        self.layouts.register_specialization(request)
        return `    call void {target}()`

    fn specialize_function(self, declared: Signature, node: Node, returns: string, label: string) -> Result[FunctionSpecialization, CodegenError]:
        let call = self.specializations.get(key(node.kind, node.token, node.value))
        if call is not SpecializedCall:
            return Err(unsupported(node))
        let arguments: list[string] = []
        for argument in call.arguments:
            let concrete = self.resolve_kind(argument)
            if concrete.contains('$') or self.unit.analysis.records.specialization_grows(concrete):
                return Err(unsupported(node))
            arguments.append(concrete)
        let parameters: list[string] = []
        for kind in call.types:
            let concrete = self.resolve_kind(kind)
            if concrete != 'none' and not self.layouts.available(concrete):
                return Err(unsupported(node))
            parameters.append(concrete)
        let bindings: map[string, string] = {}
        for index in range(0, call.bindings.len(), 2):
            let name = call.bindings.get(index)
            bindings.set(`${name}`, self.resolve_kind(call.bindings.get(index + 1)))
        let signature = Signature(declared.name, declared.token, declared.parameters, parameters, returns, declared.body, declared.generics)
        signature.module_name := declared.module_name
        signature.asynchronous := declared.asynchronous
        signature.effects := declared.effects
        signature.default_effects := declared.default_effects
        signature.inherited_defaults := declared.inherited_defaults
        signature.generator_element := declared.generator_element
        signature.native_intrinsic := declared.native_intrinsic
        signature.measure_group := declared.measure_group
        signature.recursive_measure := declared.recursive_measure
        let specialized = `{label}.types.{encoding.hex(encoding.utf8(', '.join(arguments)))}`
        let instance = FunctionSpecialization(specialized, signature, bindings)
        instance.arguments := arguments
        return Ok(instance)

    fn lower_specialization(self, specialization: FunctionSpecialization) -> Result[list[string], CodegenError]:
        let signature = specialization.signature
        if not supported_body_signature(signature, self.layouts):
            return Err(CodegenError { message: `Native codegen has no lowering for specialization of {signature.name}` })
        let method = specialization.method
        if method is ClassMethod:
            let layout = self.layouts.object_layout(specialization.receiver)
            if layout is not LoweredClass or not supported_method_signature(signature, self.layouts):
                return Err(unsupported(method.node))
            if specialization.precondition:
                return self.lower_virtual_precondition(layout, method, specialization)
            return self.lower_method(layout, method, specialization)
        self.specialized_label := specialization.label
        self.substitutions := specialization.bindings
        return signature.asynchronous ? self.lower_async(signature, false, []) : self.lower(signature, false, [])

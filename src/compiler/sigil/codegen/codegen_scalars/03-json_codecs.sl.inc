    fn lower_builtin_json_reader(self, node: Node, kind: string, name: string) -> Result[Operand, CodegenError]:
        let declared = self.signatures.get(qualified(JSON_MODULE, name))
        if declared is not Signature:
            return Err(unsupported(node))
        let codec = self.specialize_json_codec(declared, kind)
        let start = self.managed_slots.len()
        let values = try self.call_arguments(node, codec.signature, JSON_MODULE, codec.label)
        let result = self.object_invoke(codec.label, codec.signature.return_type, values)
        self.release_temporaries(start)
        return Ok(result)

    fn lower_json_encoder(self, receiver: Operand, node: Node) -> Result[Operand, CodegenError]:
        let records = self.unit.analysis.records
        if records.accepts(JSON_TYPE, receiver.kind):
            return self.convert(receiver, JSON_TYPE, node)
        let layout = self.layouts.record_layout(receiver.kind)
        let target = ''
        let scope = JSON_MODULE
        if layout is LoweredRecord:
            target := record_static_name(layout.source_name, 'to_json')
            scope := layout.scope
        else:
            let family = records.base(receiver.kind)
            if family not in ['list', 'map', 'Option']:
                return Err(unsupported(node))
            let name = family == 'Option' ? 'option' : family
            target := `{name}_to_json`
        let declared = self.signatures.get(qualified(scope, target))
        if declared is not Signature:
            return Err(unsupported(node))
        let codec = self.specialize_json_codec(declared, receiver.kind)
        let start = self.managed_slots.len()
        let input = self.hold_argument(receiver)
        let result = self.object_invoke(codec.label, codec.signature.return_type, [input])
        self.release_temporaries(start)
        return Ok(result)

    fn specialize_json_codec(self, declared: Signature, kind: string) -> FunctionSpecialization:
        let signature = declared
        let callee = symbol(declared.module_name, declared.name)
        if declared.generics.names.len() != 0:
            let records = self.unit.analysis.records
            let parameter = records.arguments(kind).get(records.base(kind) == 'map' ? 1 : 0)
            let bindings = {'$T': parameter}
            let returns = records.substitute(declared.return_type, bindings)
            signature := Signature(declared.name, declared.token, declared.parameters, declared.parameter_types,
                                   returns, declared.body, declared.generics)
            signature.module_name := declared.module_name
            callee := `{callee}.types.{encoding.hex(encoding.utf8(parameter))}`
            let request = FunctionSpecialization(callee, signature, bindings)
            request.arguments := [parameter]
            self.layouts.register_specialization(request)
            return request
        return FunctionSpecialization(callee, signature, {})

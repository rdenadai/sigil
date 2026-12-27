    fn lower_builtin_json_reader(self, node: Node, kind: string, name: string) -> Result[Operand, CodegenError]:
        let declared = self.signatures.get(qualified(JSON_MODULE, name))
        if declared is not Signature:
            return Err(unsupported(node))
        let signature = declared
        let callee = symbol(JSON_MODULE, name)
        if declared.generics.names.len() != 0:
            let records = self.unit.analysis.records
            let parameter = records.arguments(kind).get(records.base(kind) == 'map' ? 1 : 0)
            let bindings = {'$T': parameter}
            let returns = records.substitute(declared.return_type, bindings)
            signature := Signature(name, declared.token, declared.parameters, declared.parameter_types,
                                   returns, declared.body, declared.generics)
            signature.module_name := JSON_MODULE
            callee := `{callee}.types.{encoding.hex(encoding.utf8(parameter))}`
            let request = FunctionSpecialization(callee, signature, bindings)
            request.arguments := [parameter]
            self.layouts.register_specialization(request)
        let start = self.managed_slots.len()
        let values = try self.call_arguments(node, signature, JSON_MODULE, callee)
        let result = self.object_invoke(callee, signature.return_type, values)
        self.release_temporaries(start)
        return Ok(result)

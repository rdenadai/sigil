    fn lower_record_static(self, node: Node, template: LoweredRecord) -> Result[Operand, CodegenError]:
        let member = node
        loop member.kind == 'ClassMemberAccess' and member.children.len() == 1:
            member := member.children.get(0)
        let name = record_static_name(template.source_name, member.value)
        let signature = self.signatures.get(qualified(template.scope, name))
        if member.kind != 'CallExpression' or signature is not Signature:
            return Err(unsupported(member))
        let start = self.managed_slots.len()
        let selected = signature
        let callee = symbol(template.scope, name)
        if member.value == 'from_json' and signature.generics.names.len() != 0:
            let codec = self.specialize_derived_function(signature, template.name)
            selected := codec.signature
            callee := codec.label
        let arguments = try self.call_arguments(member, selected, template.scope, callee)
        let result = self.object_invoke(callee, selected.return_type, arguments)
        self.release_temporaries(start)
        return Ok(result)

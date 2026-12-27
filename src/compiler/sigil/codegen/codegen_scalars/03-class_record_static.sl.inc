    fn lower_record_static(self, node: Node, template: LoweredRecord) -> Result[Operand, CodegenError]:
        let member = node
        loop member.kind == 'ClassMemberAccess' and member.children.len() == 1:
            member := member.children.get(0)
        let name = record_static_name(template.source_name, member.value)
        let signature = self.signatures.get(qualified(template.scope, name))
        if member.kind != 'CallExpression' or signature is not Signature:
            return Err(unsupported(member))
        let start = self.managed_slots.len()
        let callee = symbol(template.scope, name)
        let arguments = try self.call_arguments(member, signature, template.scope, callee)
        let result = self.object_invoke(callee, signature.return_type, arguments)
        self.release_temporaries(start)
        return Ok(result)

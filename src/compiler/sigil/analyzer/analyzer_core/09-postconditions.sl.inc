    fn check_postcondition(self, node: Node) -> None:
        let signature = self.current_signature
        if signature is not Signature or signature.effects.len() != 0:
            self.skip(node.token)
            return
        if signature.name == 'main' and self.current_class == '':
            self.error(node.token, 'E0400', '`main` has no caller, so it takes no contract')
            return
        let tick = '`'
        if signature.asynchronous or signature.generator_element != '':
            self.error(node.token, 'E0400', `'{signature.name}' makes its result later, so it takes no {tick}ensures{tick}`,
                       help='Check the value where it is made, or state it in the function that uses it')
            return
        for param in signature.parameters:
            if param.value == 'result':
                self.error(node.token, 'E0400', `{tick}result{tick} is the value that '{signature.name}' returns, so no parameter can have that name`,
                           help='Give the parameter another name')
                return
        self.enter_scope()
        if signature.return_type != 'none':
            self.local_names.set('result', self.bindings.len())
            self.bindings.append(Binding {
                name: 'result', type_name: signature.return_type, scope: self.scope, token: node.token,
                mutable: false, parameter: true,
            })
        let condition = node.children.get(0)
        if self.mutates_condition(condition):
            self.error(condition.token, 'E0400', 'A postcondition cannot assign a value')
            self.leave_scope()
            return
        let kind = self.expression_type(condition)
        if kind != '' and not self.records.accepts('bool', kind):
            self.error(condition.token, 'E0300', `{tick}ensures{tick} takes a bool, not {kind}`)
        else if kind != '':
            self.defer_contract_proof(node)
        self.leave_scope()

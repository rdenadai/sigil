    fn needs_proof_annotations(self, node: Node) -> bool:
        if node.kind in ['ContractClause', 'ComptimeExpression'] or self.has_pure_signature(node):
            return true
        if node.kind == 'TypeAnnotation' and node.value == 'CALLABLE' and node.children.len() > 0:
            let written = node.children.get(node.children.len() - 1)
            if written.kind == 'EffectList' and written.value == 'explicit' and written.children.len() == 0:
                return true
        for part in node.children:
            if self.needs_proof_annotations(part):
                return true
        return false

    fn defer_contract_proof(self, clause: Node, subject: string = '') -> None:
        if self.scalar_contract(clause.children.get(0)):
            return
        if self.module_name == '':
            self.skip(clause.token)
            return
        let name = subject
        if name == '':
            let signature = self.current_signature
            let layout = self.classes.get(self.current_class)
            if signature is Signature:
                name := layout is ClassLayout ? `{layout.node.value}.{signature.name}` : signature.name
        self.pending_contracts.append(ContractProofRequest(clause, name, self.current_signature))

    fn check_contract_proofs(self) -> None:
        if self.pending_contracts.len() == 0:
            return
        let conditions: list[Node] = []
        let subjects: list[Option[Signature]] = []
        for request in self.pending_contracts:
            conditions.append(request.clause)
            subjects.append(request.routine)
        let failures = prove_contract_conditions(conditions, self.module_name, self.exports, self.modules, subjects)
        for index in 0..failures.len():
            let failure = failures.get(index)
            if failure is PurityFailure:
                let request = self.pending_contracts.get(index)
                let clause = request.clause
                let name = request.subject
                if failure.description == '' or name == '':
                    self.skip(clause.token)
                else:
                    let form = ''.join(['The ', '`', clause.value, '`'])
                    let code = failure.code == '' ? 'E0390' : failure.code
                    let description = code == 'E0391' and name == 'loop' ? 'changes a value of the function around it' : failure.description
                    self.error(failure.token, code, `{form} clause of '{name}' must be pure but {description}`,
                               note=failure.note, help='A contract only reads values, so do this work outside of it')

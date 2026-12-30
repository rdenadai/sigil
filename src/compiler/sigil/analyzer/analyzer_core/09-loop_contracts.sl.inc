    fn check_collection_loop_names(self, clauses: list[Node], names: set[string]) -> None:
        let tick = '`'
        for clause in clauses:
            for name in names:
                if not loop_contract_names(clause.children.get(0), name):
                    continue
                self.error(clause.token, 'E0400',
                           `The {tick}{clause.value}{tick} of this loop cannot name its variable, which has no value before the first iteration and after the last one`,
                           help='Only a loop over a range can do that; keep what you need in a variable outside of the loop')
                break

    fn check_loop_contracts(self, clauses: list[Node]) -> None:
        let tick = '`'
        for clause in clauses:
            let expression = clause.children.get(0)
            let blocked = self.loop_contract_exit(expression)
            if blocked != '':
                self.error(clause.token, 'E0400', `{tick}{blocked}{tick} cannot be in the {tick}{clause.value}{tick} of a loop`)
                continue
            if self.mutates_condition(expression):
                self.error(clause.token, 'E0400', 'A loop contract cannot assign a value')
                continue
            self.contract_depth += 1
            let kind = self.expression_type(expression)
            self.contract_depth -= 1
            if kind == '':
                continue
            if clause.value == 'invariant' and kind != 'bool':
                self.error(expression.token, 'E0300', `{tick}invariant{tick} takes a bool, not {kind}`)
            else if clause.value == 'decreases' and not integer_type(refinement_storage(kind)):
                self.error(expression.token, 'E0300', `{tick}decreases{tick} needs an integer, got {kind}`)
            else:
                self.defer_contract_proof(clause, subject='loop')

    fn loop_contract_exit(self, node: Node) -> string:
        let forbidden = match node.kind:
            'TryExpression' => 'try'
            'AwaitExpression' => 'await'
            'ResumeExpression' => 'resume'
            'AbortExpression' => 'abort'
            _ => ''
        if forbidden != '':
            return forbidden
        for child in node.children:
            let found = self.loop_contract_exit(child)
            if found != '':
                return found
        return ''

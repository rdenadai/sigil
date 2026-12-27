    fn analyze_record_invariants(self) -> None:
        for layout in self.records.ordered:
            if layout.invariants.len() == 0:
                continue
            if layout.generics.names.len() != 0:
                self.skip(layout.invariants.get(0).token)
                continue
            let parameters: list[Node] = []
            let kinds: list[string] = []
            for field in layout.fields:
                parameters.append(Node('Parameter', field.name, layout.token, []))
                kinds.append(field.kind)
            let name = `.record.invariant.{layout.name}`
            let checker = Signature(name, layout.token, parameters, kinds, 'none', layout.invariants, self.empty_generics)
            checker.module_name := self.module_name
            checker.pure := true
            self.signatures.append(checker)
            self.function_body(checker)

    fn check_invariant(self, node: Node) -> None:
        let expression = node.children.get(0)
        if self.mutates_condition(expression):
            self.error(expression.token, 'E0400', 'A record invariant cannot assign a value')
            return
        let kind = self.expression_type(expression)
        if kind != '' and not self.records.accepts('bool', kind):
            let tick = '`'
            self.error(expression.token, 'E0300', `{tick}invariant{tick} takes a bool, not {kind}`)

    fn mutates_condition(self, node: Node) -> bool:
        if node.kind == 'AssignmentExpression' or node.kind == 'UnaryExpression' and node.token.kind in ['++', '--']:
            return true
        for child in node.children:
            if self.mutates_condition(child):
                return true
        return false

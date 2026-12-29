    fn analyze_record_invariants(self, layout: RecordLayout) -> None:
        let parameters: list[Node] = []
        let kinds: list[string] = []
        for field in layout.fields:
            parameters.append(Node('Parameter', field.name, layout.token, []))
            kinds.append(field.kind)
        let name = `.record.invariant.{layout.name}`
        let checker = Signature(name, layout.token, parameters, kinds, 'none', layout.invariants, layout.generics)
        checker.module_name := self.module_name
        self.signatures.append(checker)
        self.function_body(checker)

    fn known_invariants(self, node: Node, layout: RecordLayout) -> None:
        let values: map[string, ConstantValue] = {}
        for key, item in self.contract_constants:
            if layout.field(key) is None:
                values.set(key, item)
        for argument in node.children:
            if argument.kind != 'NamedArgument':
                continue
            let field = layout.field(argument.value)
            if field is RecordField:
                self.contract_argument(values, field.name, field.kind, argument.children.get(0))
        for clause in layout.invariants:
            let truth = self.known_contract(clause, values)
            if truth is bool and not truth:
                let text = self.precondition_excerpt(clause, self.exports.contract_lines)
                let note = clause.children.len() > 2 ? clause.children.get(2).value : ''
                self.error(node.token, 'E0401', `This value breaks the contract of '{layout.source_name}': {text}`, note=note)
                return

    fn check_invariant(self, node: Node) -> None:
        let expression = node.children.get(0)
        if self.mutates_condition(expression):
            self.error(expression.token, 'E0400', 'A record invariant cannot assign a value')
            return
        let kind = self.expression_type(expression)
        if kind != '' and not self.records.accepts('bool', kind):
            let tick = '`'
            self.error(expression.token, 'E0300', `{tick}invariant{tick} takes a bool, not {kind}`)
        else if kind != '':
            # A contract can read borrowed fields without proving their types are structural.
            let owner = self.scope.slice('.record.invariant.'.len(), self.scope.len())
            let layout = self.records.get(owner)
            self.defer_contract_proof(node, layout is RecordLayout ? layout.source_name : owner)

    fn mutates_condition(self, node: Node) -> bool:
        if node.kind == 'AssignmentExpression' or node.kind == 'UnaryExpression' and node.token.kind in ['++', '--']:
            return true
        for child in node.children:
            if self.mutates_condition(child):
                return true
        return false

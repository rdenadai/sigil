    # A call of a function of this module. One with a contract is known by
    # that contract, and one that only returns an expression is followed.
    # Anything else has no exact translation.
    fn call_value(self, call: Node, routine: Signature, depth: int64) -> ProofTerm:
        if (routine.generics.names.len() != 0 or routine.asynchronous or routine.effects.len() != 0 or
                routine.proof_only or routine.parameters.len() != call.children.len() or self.unrun):
            return self.unsupported_at(call, `it uses the call of '{call.value}'`)
        let arguments: map[string, ProofTerm] = {}
        let shown: list[string] = []
        for index in 0..call.children.len():
            let value = self.term(call.children.get(index), depth + 1)
            let wanted = routine.parameter_types.get(index)
            if not ((value.kind == 'bool' and wanted == 'bool') or (integer_type(value.kind) and integer_type(wanted))):
                return self.unsupported_at(call, `it uses the call of '{call.value}'`)
            arguments.set(routine.parameters.get(index).value, ProofTerm { ...value, kind: wanted })
            shown.append(value.value)
        let contract = false
        for node in routine.body:
            contract := contract or node.kind == 'ContractClause'
        # A proof of the caller never removes a check of the callee.
        self.following += 1
        let caller = self.values
        self.values := arguments
        let result = contract ? self.by_contract(call, routine, ' '.join(shown), depth) : self.follow(call, routine, depth)
        self.values := caller
        self.following -= 1
        return result

    fn follow(self, call: Node, routine: Signature, depth: int64) -> ProofTerm:
        if self.open.contains(routine.name):
            return self.unsupported_at(call, `it uses '{routine.name}', which calls itself`)
        if routine.body.len() != 1 or routine.body.get(0).kind != 'ReturnStatement' or routine.body.get(0).children.len() != 1:
            return self.unsupported_at(call, `it uses the call of '{routine.name}'`)
        self.open.add(routine.name)
        let value = self.term(routine.body.get(0).children.get(0), depth + 1)
        let _ = self.open.remove(routine.name)
        return ProofTerm { ...value, kind: value.kind == '' ? '' : routine.return_type }

    fn by_contract(self, call: Node, routine: Signature, arguments: string, depth: int64) -> ProofTerm:
        let name = routine.name
        let kind = routine.return_type
        if kind != 'bool' and not integer_type(kind):
            return self.unsupported_at(call, `it uses the call of '{name}'`)
        if self.may_not_end(name):
            if self.specifying:
                return self.unsupported_at(call, `it uses '{name}' in a condition, which may not end`)
            self.partial := true
        let site = Token { ...call.token, end_column: 0 }
        let outer = self.specifying
        self.specifying := true
        for clause in routine.body:
            if clause.kind != 'ContractClause' or clause.value != 'requires':
                continue
            let test = self.term(clause.children.get(0), depth + 1)
            if test.kind != 'bool':
                return self.unsupported_at(call, `it uses the call of '{name}'`)
            self.check(site, `cannot prove that {self.clause_source(clause)} holds`, test.value, clause=clause)
        # A pure function gives the same value for the same arguments.
        let key = `{name} {arguments}`
        let result = routine.pure ? self.call_results.get(key, '') : ''
        if result == '':
            result := `call_{self.facts.len()}`
            self.facts.append(`(declare-const {result} {kind == 'bool' ? 'Bool' : 'Int'})`)
            if integer_type(kind):
                self.facts.append(`(assert {bounds(kind, result)})`)
            self.call_results.set(key, result)
        self.values.set('result', ProofTerm { kind: kind, value: result })
        let before = self.facts.len()
        let promised = false
        for clause in routine.body:
            if clause.kind != 'ContractClause' or clause.value != 'ensures':
                continue
            # The checks of a promise are the business of the callee.
            let defined = self.defined
            self.defined := self.path_condition
            self.unrun := true
            let test = self.term(clause.children.get(0), depth + 1)
            let reached = self.defined
            self.unrun := false
            self.defined := defined
            if test.kind != 'bool':
                return self.unsupported_at(call, `it uses the call of '{name}'`)
            self.facts.append(`(assert (=> {reached} {test.value}))`)
            promised := true
        self.specifying := outer
        if promised:
            self.obligations.append(ProofObligation {
                token: site, message: `the contract of '{name}'`, facts: self.facts.len(), consistency: true,
                goal: self.path_condition == 'true' ? '' : negated(self.path_condition), reachable_before: before,
            })
        return ProofTerm { kind: kind, value: result }

    # Whether a function has a loop or reaches a call of itself.
    fn may_not_end(self, name: string) -> bool:
        let pending: list[string] = [name]
        let seen: set[string] = {}
        loop pending.len() != 0:
            let routine = self.routines.get(pending.pop() ?? '')
            if routine is not Signature:
                continue
            let nodes: list[Node] = [...routine.body]
            loop nodes.len() != 0:
                let node = nodes.get(nodes.len() - 1)
                let _ = nodes.pop()
                if node.kind in ['LoopStatement', 'ForStatement']:
                    return true
                if node.kind == 'CallExpression' and self.routines.contains(node.value):
                    if node.value == name:
                        return true
                    if not seen.contains(node.value):
                        seen.add(node.value)
                        pending.append(node.value)
                for child in node.children:
                    nodes.append(child)
        return false

    fn builtin_call(self, call: Node, depth: int64) -> ProofTerm:
        let name = call.value
        if name in ['abs', 'min', 'max'] and call.children.len() == (name == 'abs' ? 1 : 2):
            let kind = self.kind_of(call)
            let parts: list[string] = []
            for child in call.children:
                let value = self.term(child, depth + 1)
                if not integer_type(kind) or value.kind != kind:
                    return self.unsupported_at(call, `it uses the call of '{name}'`)
                parts.append(value.value)
            let first = parts.get(0)
            if name != 'abs':
                let second = parts.get(1)
                let operator = name == 'min' ? '<' : '>'
                return self.named_term(ProofTerm { kind: kind, value: `(ite ({operator} {first} {second}) {first} {second})` })
            if kind == 'byte':
                return ProofTerm { kind: kind, value: first }
            self.check(Token { ...call.token, end_column: 0 }, `cannot prove that the absolute value fits {kind}`,
                       bounds(kind, `(- {first})`))
            return self.named_term(ProofTerm { kind: kind, value: `(ite (< {first} 0) (- {first}) {first})` })
        return self.unsupported_at(call, `it uses the call of '{name}'`)

    fn call(self, node: Node, depth: int64) -> ProofTerm:
        for child in node.children:
            if child.kind in ['NamedArgument', 'SpreadExpression']:
                return self.unsupported_at(node, 'it uses a call with a named or a spread argument')
        let routine = self.routines.get(node.value)
        if routine is Signature and not self.values.contains(node.value):
            return self.call_value(node, routine, depth)
        return self.builtin_call(node, depth)

    fn shown_kind(self, kind: string) -> string:
        let records = self.records
        return records is RecordLayouts ? records.shown(kind, source_types=true) : kind

    # Why an expression has no translation, in the words of the reference.
    fn unmodeled(self, node: Node) -> string:
        let kind = self.kind_of(node)
        if kind.starts_with('float'):
            return `it uses a value of type {kind}`
        if node.kind == 'Identifier':
            return `it uses the variable '{node.value}' of the module`
        if node.kind in ['ForStatement']:
            return 'it uses a loop over something other than a list or a range like `0..n`'
        if node.kind == 'PipeExpression':
            return 'it uses a pipe'
        if node.kind in ['ClassMemberAccess', 'ReceiverMember'] and node.children.len() > 0:
            let member = node.children.get(node.children.len() - 1)
            if member.kind == 'CallExpression':
                return `it uses the call of '{member.value}'`
        return 'it uses code that has no exact translation'


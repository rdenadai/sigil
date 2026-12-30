    fn statement(self, node: Node, postconditions: list[Node]) -> bool:
        if node.kind == 'LoopStatement':
            return self.iteration(node, postconditions)
        if node.kind == 'ForStatement':
            return self.range_iteration(node, postconditions)
        if node.kind in ['BreakStatement', 'ContinueStatement'] and self.loops.len() != 0:
            let frame = self.loops.get(self.loops.len() - 1)
            let edge = ProofBranch { condition: self.path_condition, values: self.values.clone() }
            if node.kind == 'BreakStatement':
                frame.exits.append(edge)
            else:
                frame.repeats.append(edge)
            self.path_condition := 'false'
            return true
        if self.lemma_calls.contains(constant_site(node)):
            return self.lemma_call(node)
        if node.kind == 'PassStatement':
            return true
        if node.kind == 'ConditionalStatement':
            return self.conditional(node, postconditions)
        if node.kind == 'AssignmentExpression' and node.token.kind in ['+=', '-=', '*=']:
            let target = node.children.get(0)
            let current = self.values.get(target.value)
            if target.kind != 'Identifier' or current is not ProofTerm or current.kind not in ['int8', 'int32', 'int64']:
                return false
            let right = self.term(node.children.get(1))
            if right.kind != current.kind:
                return false
            let op = node.token.kind.slice(0, 1)
            let action = op == '+' ? 'sum' : op == '-' ? 'difference' : 'product'
            let updated = self.checked_number(node, current.kind, `({op} {current.value} {right.value})`, action)
            self.values.set(target.value, updated)
            return true
        if node.kind in ['VariableDeclaration', 'ConstantDeclaration', 'AssignmentExpression']:
            let assigning = node.kind == 'AssignmentExpression'
            let variable = assigning ? node.children.get(0).value : node.value
            if assigning and (node.token.kind != ':=' or node.children.get(0).kind != 'Identifier' or self.values.get(variable) is None):
                let _ = self.unsupported_at(node, 'it uses an assignment outside the modeled local bindings')
                return false
            if not assigning and self.values.contains(variable):
                let _ = self.unsupported_at(node, 'it shadows a modeled local binding')
                return false
            let value = self.term(node.children.get(node.children.len() - 1))
            if value.kind != '':
                let existing = self.values.get(variable)
                let kind = existing is ProofTerm ? existing.kind : value.kind
                self.values.set(variable, ProofTerm { ...value, kind: kind })
            return value.kind != ''
        if node.kind == 'AssertStatement':
            let value = self.term(node.children.get(0))
            if value.kind == 'bool':
                let text = self.clause_source(node)
                self.check(Token { ...node.token, end_column: 0 }, `cannot prove that {text} holds`, value.value,
                           arithmetic_proof_site(node.token, 'assert', 'holds'))
            return value.kind == 'bool'
        if self.comparison_checks.contains(proof_site(node.kind, node.token, node.value)):
            let left = self.term(node.children.get(0))
            let right = self.term(node.children.get(1))
            if (left.kind == 'bool' and right.kind == 'bool') or (integer_type(left.kind) and integer_type(right.kind)):
                let comparator = node.value == 'assert_eq' ? '=' : 'distinct'
                self.check(node.token, 'cannot prove the assertion', `({comparator} {left.value} {right.value})`)
                return true
            return false
        if node.kind == 'CallExpression':
            if node.value == 'print' and not self.routines.contains('print') and node.children.len() == 1:
                let shown = node.children.get(0)
                let parts = shown.kind == 'StringTemplate' ? shown.children : [shown]
                for part in parts:
                    if part.kind not in ['StringLiteral', 'TemplateText'] and self.term(part).kind == '':
                        return false
                return true
            return self.term(node).kind != ''
        if node.kind == 'ReturnStatement':
            if node.children.len() == 1 and postconditions.len() == 0 and self.recursive_name != '':
                let call = node.children.get(0)
                if call.kind == 'CallExpression' and call.value == self.recursive_name:
                    return self.tail_transfer(call)
            let value = node.children.len() == 0 ? ProofTerm { kind: 'none', value: '' } : self.term(node.children.get(0))
            if value.kind == '':
                return false
            let locals = self.values
            self.values := self.original.clone()
            self.values.set('result', value)
            self.specifying := true
            for clause in postconditions:
                let value = self.term(clause.children.get(0))
                if value.kind != 'bool':
                    return false
                self.check(Token { ...clause.token, end_column: 0 }, `cannot prove that {self.clause_source(clause)} holds`, value.value,
                           arithmetic_proof_site(clause.token, 'contract', 'ensures'), clause=clause)
            self.specifying := false
            self.values := locals
            self.path_condition := 'false'
            return true
        let _ = self.unsupported_at(node, self.unmodeled(node))
        return false

    fn block(self, statements: list[Node], postconditions: list[Node]) -> bool:
        for node in statements:
            if node.kind == 'ContractClause':
                continue
            if self.path_condition == 'false':
                return true
            if not self.statement(node, postconditions):
                if self.unsupported is None:
                    let _ = self.unsupported_at(node, 'it has a value outside the modeled types')
                return false
        return true

    fn conditional(self, node: Node, postconditions: list[Node]) -> bool:
        let outer = self.values
        let remaining = self.path_condition
        let continued: list[ProofBranch] = []
        for branch in node.children:
            if remaining == 'false':
                break
            self.values := outer.clone()
            self.path_condition := remaining
            let body = branch.children
            if branch.kind == 'ElseStatement':
                remaining := 'false'
            else:
                let condition = self.term(branch.children.get(0))
                if condition.kind != 'bool':
                    return false
                self.path_condition := both(remaining, condition.value)
                remaining := both(remaining, negated(condition.value))
                body := branch.children.get(1).children
            if not self.block(body, postconditions):
                return false
            if self.path_condition != 'false':
                continued.append(ProofBranch { condition: self.path_condition, values: self.values })
        self.merge_paths(outer, remaining, continued)
        return true

    fn merge_paths(self, outer: map[string, ProofTerm], remaining: string, continued: list[ProofBranch]) -> None:
        self.values := outer
        self.path_condition := remaining
        for branch in continued:
            self.path_condition := either(self.path_condition, branch.condition)
        for name, inherited in outer.clone():
            let merged = inherited
            for branch in continued:
                let value = branch.values.get(name, inherited)
                if inherited.kind == 'string' or inherited.kind.starts_with('list['):
                    merged := self.sized_choice(branch.condition, value, merged)
                else if merged.value != value.value:
                    merged := self.named_term(ProofTerm {
                        kind: inherited.kind,
                        value: `(ite {branch.condition} {value.value} {merged.value})`,
                    })
            self.values.set(name, merged)

    fn result(self) -> FunctionProof:
        return FunctionProof {
            partial: self.partial, has_loop: self.has_loop, facts: self.facts, obligations: self.obligations, names: self.names, parameters: self.parameter_names,
            kinds: self.parameter_kinds, unsupported: self.unsupported, reason: self.reason,
        }

    # A solver-generated counterexample must inhabit the same domain as
    # random arguments. Predicates see only their own implicit value.
    fn property_domain(self, unit: CompileUnit, parameter: Node, kind: string) -> bool:
        let chain: list[RefinementLayout] = []
        let current = kind
        loop current.starts_with('.refined.'):
            let layout = unit.analysis.records.refinements.get(current)
            if layout is not RefinementLayout:
                let _ = self.unsupported_at(parameter, 'it uses an unavailable refinement')
                return false
            chain.append(layout)
            current := layout.parent
        let previous = self.values
        let argument = previous.get(parameter.value)
        if argument is not ProofTerm:
            return false
        self.values := {}
        self.values.set('value', argument)
        let index = chain.len()
        loop index > 0:
            index -= 1
            let predicate = chain.get(index).node.children.get(1).children.get(0)
            let test = self.term(predicate)
            if test.kind != 'bool':
                self.values := previous
                let _ = self.unsupported_at(parameter, 'it has an unsupported refinement predicate')
                return false
            self.facts.append(`(assert {test.value})`)
        self.values := previous
        return true

    fn function(self, unit: CompileUnit, signature: Signature, property_test: bool) -> FunctionProof:
        self.proving_lemma := signature.proof_only
        if signature.effects.len() != 0:
            let plural = signature.effects.len() == 1 ? '' : 's'
            self.unsupported := signature.token
            self.reason := `it has the effect{plural} {', '.join(signature.effects)}`
            return self.result()
        if signature.generics.names.len() != 0 or signature.asynchronous:
            self.unsupported := signature.token
            self.reason := signature.asynchronous ? 'it is async' : 'it is generic'
            return self.result()
        for index in 0..signature.parameters.len():
            let parameter = signature.parameters.get(index)
            let kind = signature.parameter_types.get(index)
            # A value of a refined type keeps the conditions of its type.
            let storage = refinement_storage(kind)
            if not self.parameter(parameter, storage, property_test):
                return self.result()
            if storage != kind and not self.property_domain(unit, parameter, kind):
                return self.result()
        let postconditions: list[Node] = []
        let precondition: Option[Token] = None
        for node in signature.body:
            if node.kind == 'ContractClause':
                if node.value == 'ensures':
                    postconditions.append(node)
                else if node.value == 'requires':
                    self.specifying := true
                    let value = self.term(node.children.get(0))
                    self.specifying := false
                    if value.kind != 'bool':
                        return self.result()
                    self.facts.append(`(assert {value.value})`)
                    if precondition is None:
                        precondition := Token { ...node.token, end_column: 0 }
                    self.requirements.append(node.children.get(0))
                else if node.value == 'decreases' and signature.measure_group != '' and signature.pure and node.children.get(0).kind == 'Identifier':
                    let measure = self.term(node.children.get(0))
                    if not integer_type(measure.kind):
                        let _ = self.unsupported_at(node, 'its measure is not an integer')
                        return self.result()
                    self.recursive_name := signature.name
                    self.measure_clause := node
                    self.entry_measure := measure.value
                else:
                    let _ = self.unsupported_at(node, `it uses a {node.value} clause`)
                    return self.result()
        if self.entry_measure != '':
            # Entry guards are retained, including the first nonnegative check.
            self.facts.append(`(assert (>= {self.entry_measure} 0))`)
        if precondition is Token:
            self.obligations.append(ProofObligation {
                token: precondition, message: `the assumptions of '{signature.name}'`,
                facts: self.facts.len(), consistency: true,
            })
        if (self.block(signature.body, postconditions) and self.path_condition != 'false' and
            postconditions.len() != 0 and self.unsupported is None):
            if signature.proof_only:
                self.values := self.original.clone()
                for clause in postconditions:
                    let value = self.term(clause.children.get(0))
                    if value.kind != 'bool':
                        let _ = self.unsupported_at(clause, 'it has an unsupported lemma conclusion')
                        return self.result()
                    self.check(Token { ...clause.token, end_column: 0 }, `cannot prove that {self.clause_source(clause)} holds`, value.value, clause=clause)
            else:
                let _ = self.unsupported_at(postconditions.get(0), 'it has a postcondition on an implicit return')
        return self.result()

export fn verification_conditions(unit: CompileUnit, routine: Signature, property_test: bool = false,
                                  lemmas: map[string, Signature] = {}) -> FunctionProof:
    return VerificationConditions(unit, lemmas).function(unit, routine, property_test)

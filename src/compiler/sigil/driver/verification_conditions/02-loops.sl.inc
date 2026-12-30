    fn clause_source(self, clause: Node) -> string:
        let start = clause.token
        let end = clause.children.get(1).token
        let lines: list[string] = []
        for number in start.line..=end.line:
            let line = self.source_lines.get(number - 1)
            let left = number == start.line ? start.column - 1 : 0
            let right = number == end.line ? end.end_column - 1 : line.len()
            lines.append(line.slice(left, right).trim())
        let tick = '`'
        return `{tick}{' '.join(lines)}{tick}`

    # A loop may start an arbitrary iteration with different values in
    # assigned cells. Preserve the bindings it never writes.
    fn loop_header(self, statements: list[Node]) -> bool:
        let pending: list[Node] = [...statements]
        let changed: set[string] = {}
        loop pending.len() > 0:
            let node = pending.get(pending.len() - 1)
            let _ = pending.pop()
            if node.kind == 'AssignmentExpression':
                let target = node.children.get(0)
                if target.kind != 'Identifier':
                    return false
                let _ = changed.add(target.value)
            for child in node.children:
                pending.append(child)
        for name, value in self.values.clone():
            if not changed.contains(name):
                continue
            if value.kind not in ['bool', 'byte', 'int8', 'int32', 'int64']:
                return false
            let symbol = `loop_{self.facts.len()}`
            let sort = value.kind == 'bool' ? 'Bool' : 'Int'
            self.facts.append(`(declare-const {symbol} {sort})`)
            if value.kind != 'bool':
                self.facts.append(`(assert {bounds(value.kind, symbol)})`)
            self.loop_values := [...self.loop_values, LoopVariable { name: name, symbol: symbol, kind: value.kind }]
            self.values.set(name, ProofTerm { kind: value.kind, value: symbol })
        return true

    fn loop_invariants(self, statements: list[Node], phase: string) -> bool:
        for clause in statements:
            if clause.kind != 'ContractClause' or clause.value != 'invariant':
                continue
            let condition = self.term(clause.children.get(0))
            if condition.kind != 'bool':
                return false
            if phase == 'header':
                self.path_condition := both(self.path_condition, condition.value)
            else:
                let text = self.clause_source(clause)
                self.check(Token { ...clause.token, end_column: 0 }, `cannot prove that {text} holds {phase}`, condition.value, clause=clause)
        return true

    # A `for` over a range that is written out. It can count down, and it
    # always ends. An arbitrary iteration starts at a number from the first
    # one to the first one that the range does not take.
    fn range_iteration(self, node: Node, postconditions: list[Node]) -> bool:
        let bindings = node.children.get(0).children
        let source = node.children.get(1)
        if bindings.len() != 1 or source.kind != 'RangeExpression' or source.children.len() != 2:
            let _ = self.unsupported_at(node, 'it uses a loop over something other than a list or a range like `0..n`')
            return false
        let name = bindings.get(0).value
        let low = source.children.get(0)
        let high = source.children.get(1)
        let first = self.term(low)
        let last = self.term(high)
        let kind = low.kind == 'IntegerLiteral' ? last.kind : high.kind == 'IntegerLiteral' or first.kind == last.kind ? first.kind : 'int64'
        if not integer_type(first.kind) or not integer_type(last.kind) or self.values.contains(name):
            let _ = self.unsupported_at(node, 'it uses a loop over something other than a list or a range like `0..n`')
            return false
        let statements = node.children.get(2).children
        let inclusive = source.token.kind == '..='
        let down = `(> {first.value} {last.value})`
        self.has_loop := true
        self.values.set(name, ProofTerm { kind: kind, value: first.value })
        if not self.loop_invariants(statements, 'before the loop'):
            return false
        let _ = self.values.remove(name)
        if not self.loop_header(statements):
            return false
        let cursor = `for_{self.facts.len()}`
        self.facts.append(`(declare-const {cursor} Int)`)
        self.loop_values := [...self.loop_values, LoopVariable { name: name, symbol: cursor, kind: kind }]
        let up_past = inclusive ? `(+ {last.value} 1)` : last.value
        let down_past = inclusive ? `(- {last.value} 1)` : last.value
        self.facts.append(`(assert (ite {down} (and (<= {down_past} {cursor}) (<= {cursor} {first.value})) (and (<= {first.value} {cursor}) (<= {cursor} {up_past}))))`)
        self.values.set(name, ProofTerm { kind: kind, value: cursor })
        if not self.loop_invariants(statements, 'header'):
            return false
        let taken = `(distinct {cursor} (ite {down} {down_past} {up_past}))`
        let header = self.values.clone()
        let leave = both(self.path_condition, negated(taken))
        self.path_condition := both(self.path_condition, taken)
        self.loops.append(LoopPaths())
        if not self.block(statements, postconditions):
            return false
        let frame = self.loops.get(self.loops.len() - 1)
        let _ = self.loops.pop()
        if self.path_condition != 'false':
            frame.repeats.append(ProofBranch { condition: self.path_condition, values: self.values })
        for edge in frame.repeats:
            self.values := edge.values.clone()
            self.path_condition := edge.condition
            self.values.set(name, ProofTerm { kind: kind, value: `(ite {down} (- {cursor} 1) (+ {cursor} 1))` })
            if not self.loop_invariants(statements, 'after each iteration'):
                return false
        self.merge_paths(header, leave, frame.exits)
        let _ = self.values.remove(name)
        return true

    fn iteration(self, node: Node, postconditions: list[Node]) -> bool:
        let statements = node.children.get(1).children
        let tests = node.children.get(0).children
        self.has_loop := true
        if not self.loop_invariants(statements, 'before the loop') or not self.loop_header(statements):
            return false
        if not self.loop_invariants(statements, 'header'):
            return false
        let header = self.values.clone()
        let leave = 'false'
        if tests.len() != 0:
            let test = self.term(tests.get(0))
            if test.kind != 'bool':
                return false
            leave := both(self.path_condition, negated(test.value))
            self.path_condition := both(self.path_condition, test.value)
        let measures: list[ProofTerm] = []
        for clause in statements:
            if clause.kind == 'ContractClause' and clause.value == 'decreases':
                let measure = self.term(clause.children.get(0))
                if not integer_type(measure.kind):
                    return false
                let text = self.clause_source(clause)
                self.check(Token { ...clause.token, end_column: 0 }, `cannot prove that the value of {text} is at least 0 when an iteration starts`,
                           `(>= {measure.value} 0)`)
                measures.append(measure)
        if measures.len() == 0:
            self.partial := true
        self.loops.append(LoopPaths())
        if not self.block(statements, postconditions):
            return false
        let frame = self.loops.get(self.loops.len() - 1)
        let _ = self.loops.pop()
        if self.path_condition != 'false':
            frame.repeats.append(ProofBranch { condition: self.path_condition, values: self.values })
        for edge in frame.repeats:
            self.values := edge.values
            self.path_condition := edge.condition
            if not self.loop_invariants(statements, 'after each iteration'):
                return false
            let index: int64 = 0
            for clause in statements:
                if clause.kind == 'ContractClause' and clause.value == 'decreases':
                    let current = self.term(clause.children.get(0))
                    if not integer_type(current.kind):
                        return false
                    let text = self.clause_source(clause)
                    self.check(Token { ...clause.token, end_column: 0 }, `cannot prove that the value of {text} gets smaller in each iteration`,
                               `(< {current.value} {measures.get(index).value})`)
                    index += 1
        self.merge_paths(header, leave, frame.exits)
        return true

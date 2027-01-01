    # The verified function.

    pub fn follow(self, subject: Subject) -> Result[None, Gap]:
        let routine = subject.routine
        if subject.is_main:
            self.frame := Frame(subject.unit, 'none')
            for child in subject.node.children:
                if child.kind == 'Block':
                    try self.statements(child.children)
            return Ok(None)
        if routine is not Signature:
            return Err(gap_at(subject.node, subject.reason))
        if routine.effects.len() != 0:
            let plural = routine.effects.len() == 1 ? '' : 's'
            return Err(gap_at(subject.node, `it has the effect{plural} {', '.join(routine.effects).replace('$entry.', '')}`))
        # The code of a lemma is there for the solver only, so the definitions of functions count in all of it.
        self.specifying := routine.proof_only
        self.frame := Frame(subject.unit, 'none')
        let arguments: list[Term] = []
        let start = self.script.lines.len()
        for index in 0..routine.parameters.len():
            let parameter = routine.parameters.get(index)
            let declared = routine.parameter_types.get(index)
            let chosen = subject.generated
            if chosen is list[string] and not chosen.contains(parameter.value):
                # A fixture of a type without a translation has no value. A use of it is a gap.
                let readable = match self.modelled(declared, subject.node):
                    Ok(_) => true
                    Err(_) => false
                if not readable:
                    arguments.append(hidden_term(declared, 'none'))
                    continue
            let _ = try self.modelled(declared, subject.node)
            let value = try self.unknown(declared)
            arguments.append(value)
            self.parameters.append(NamedTerm(parameter.value, self.contents(value, self.cells)))
        if routine.return_type.starts_with('float') and self.has_contract(routine):
            # The code made for a contract holds the result, which has to have a translation.
            let _ = try self.modelled(routine.return_type, subject.node)
        let target = Target(subject.unit, routine)
        self.subject_target := target
        self.open.append(self.program.source_of(target))
        self.open_names.append(routine.name)
        self.enter(target, arguments)

        let first: Node = subject.node
        let waiting: list[Node] = []
        let ensures: list[Node] = []
        let measure: Option[Node] = None
        for node in routine.body:
            # A clause that folds to true is no check of the program, so the reference drops it.
            if node.kind != 'ContractClause' or always_true(node):
                continue
            if node.value == 'requires':
                if waiting.len() == 0:
                    first := node
                waiting.append(node)
            else if node.value == 'ensures':
                ensures.append(node)
            else if node.value == 'decreases':
                measure := node
            else:
                return Err(gap_at(node, `a {node.value} clause`))
        for node in waiting:
            # The clause itself must not stop, and what it says holds from here.
            let holds = try self.clause_truth(node.children.get(0))
            self.assume(holds)
        self.check_consistency(`the assumptions of '{subject.name}'`, first, start)
        if measure is Node:
            let value = try self.measure_value(measure)
            self.entry_measure := value
            let holds = self.script.compare('>=', value, constant(0, 'int64')).text
            let tick = '`'
            let site = arithmetic_proof_site(measure.token, 'function', 'nonnegative')
            let watched = self.watch(self.is_own_check(), site, 'check', [measure])
            self.oblige(holds, `the value of {tick}{self.clause_text(measure)}{tick} is at least 0`, measure)
            self.unwatch(watched)
        if ensures.len() == 0:
            return self.statements(routine.body)
        let returned = try self.run_body(target)
        let after = self.path
        self.frame := Frame(subject.unit, refinement_storage(routine.return_type))
        for index in 0..routine.parameters.len():
            self.declare_name(routine.parameters.get(index).value, arguments.get(index), routine.parameter_types.get(index))
        if returned is Term:
            self.declare_name('result', returned, routine.return_type)
        self.path := after
        for node in ensures:
            let site = arithmetic_proof_site(node.token, 'contract', 'ensures')
            let watched = self.watch(self.is_own_check(), site, 'check', [node])
            try self.check_clause(node, node)
            self.unwatch(watched)
        return Ok(None)

    fn measure_value(self, clause: Node) -> Result[Term, Gap]:
        self.clauses += 1
        let found = self.value_of(clause.children.get(0))
        self.clauses -= 1
        let value = try found
        if width_of(value.kind) == 0:
            return Err(gap_at(clause, `a value of type {self.shown(value.kind)}`))
        return Ok(self.script.widen(value, 'int64'))

    fn enter(self, target: Target, arguments: list[Term]) -> None:
        let routine = target.routine
        self.frame := Frame(target.unit, refinement_storage(routine.return_type))
        for index in 0..arguments.len():
            self.declare_name(routine.parameters.get(index).value, arguments.get(index), routine.parameter_types.get(index))

    # Statements.

    fn statements(self, statements: list[Node]) -> Result[None, Gap]:
        self.push_scope()
        for node in statements:
            if self.path == 'false':
                break  # Every path returned before.
            if node.kind == 'ContractClause':
                continue
            try self.statement(node)
        self.pop_scope()
        return Ok(None)

    fn statement(self, node: Node) -> Result[None, Gap]:
        let _ = try self.followed(node, AS_STATEMENT)
        return Ok(None)

    fn run_statement(self, node: Node) -> Result[None, Gap]:
        let kind = node.kind
        if kind == 'VariableDeclaration' or kind == 'ConstantDeclaration':
            let values: list[Node] = []
            for child in node.children:
                if child.kind != 'TypeAnnotation':
                    values.append(child)
            if values.len() != 1:
                return Err(gap_at(node, 'a declaration without a value'))
            let declared = self.annotation(node)
            if declared == '':
                return Err(gap_at(node, node_name(node)))
            let wanted = try self.modelled(declared, node)
            let value = try self.convert(values.get(0), wanted)
            self.declare_name(node.value, value, declared)
            return Ok(None)
        if kind == 'ReturnStatement':
            return self.leave_function(node)
        if kind == 'AssertStatement':
            return self.assertion(node)
        if kind == 'DestructuringDeclaration' or kind == 'DestructuringAssignment':
            return self.destructure(node)
        if kind == 'ConditionalStatement':
            return self.run_branches(node, 0)
        if kind == 'LoopStatement' or kind == 'ForStatement':
            return self.follow_loop(node)
        if kind == 'BreakStatement' or kind == 'ContinueStatement':
            if self.frame.loops.len() == 0:
                return Err(gap_at(node, node_name(node)))
            let around = self.frame.loops.get(self.frame.loops.len() - 1)
            self.leave(kind == 'BreakStatement' ? around.leaves : around.again)
            return Ok(None)
        if kind == 'PassStatement':
            return Ok(None)
        if kind == 'MatchStatement' or kind == 'MatchExpression':
            let _ = try self.matching(node, false)
            return Ok(None)
        let _ = try self.expression(node)
        return Ok(None)

    fn leave_function(self, node: Node) -> Result[None, Gap]:
        let way: Way = Way(self.path, {})
        if self.frame.returns == 'none':
            if node.children.len() != 0 and node.children.get(0).kind != 'NoneLiteral':
                let _ = try self.expression(node.children.get(0))
        else:
            let returns = try self.modelled(self.frame.returns, node)
            if node.children.len() == 0:
                return Err(gap_at(node, node_name(node)))
            let value = try self.convert(node.children.get(0), returns)
            way.value := value
        way.path := self.path
        way.cells := copy_cells(self.cells)
        self.frame.results.append(way)
        self.path := 'false'
        return Ok(None)

    fn assertion(self, node: Node) -> Result[None, Gap]:
        let parts: list[Node] = []
        for child in node.children:
            if child.kind != 'SourceEnd':
                parts.append(child)
        if parts.len() != 1:
            return Err(gap_at(node, node_name(node)))
        let watched = self.watch(self.is_own_check(), arithmetic_proof_site(node.token, 'assert', 'holds'), 'assert', [])
        let holds = try self.truth(parts.get(0))
        let tick = '`'
        let end = clause_part(node, 'SourceEnd')
        let text = end is Node ? source_between(self.facts().unit.source, node.token, end.token) : 'assert'
        self.oblige(holds, `{tick}{text}{tick}`, node)
        self.unwatch(watched)
        return Ok(None)

    fn run_branches(self, node: Node, index: int64) -> Result[None, Gap]:
        let branches = node.children
        if index >= branches.len():
            return Ok(None)
        let branch = branches.get(index)
        if branch.kind == 'ElseStatement':
            return self.statements(block_of(branch.children))
        if branch.children.len() != 2:
            return Err(gap_at(branch, node_name(branch)))
        let condition = try self.truth(branch.children.get(0))
        let made = self.fork(condition)
        if self.path != 'false':
            try self.statements(block_of([branch.children.get(1)]))
        self.other_way(made)
        if self.path != 'false':
            let _ = try self.followed(node, index + 1)
        let _ = self.join_ways(made)
        return Ok(None)

    fn destructure(self, node: Node) -> Result[None, Gap]:
        let source = node.children.get(0)
        let pattern = node.children.get(1)
        let subject = try self.unpacked(source)
        let found = try self.pattern_match(pattern, subject)
        if found.condition != 'true':
            return Err(gap_at(node, 'destructuring that can fail'))
        for entry in found.names:
            let value = self.named_value(entry.value)
            if node.kind == 'DestructuringDeclaration':
                self.declare_name(entry.name, value)
                continue
            let cell = self.find_cell(entry.name)
            if cell < 0 or self.declared_kinds.contains(cell):
                return Err(gap_at(node, 'an assignment to something other than a local variable'))
            let wide = try self.widened(value, self.cell_value(cell).kind, node)
            self.cells.set(cell, wide)
        return Ok(None)

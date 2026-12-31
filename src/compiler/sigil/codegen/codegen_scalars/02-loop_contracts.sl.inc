    fn prepare_loop_contracts(self, clauses: list[Node]) -> list[LoopContract]:
        let checks: list[LoopContract] = []
        for clause in clauses:
            if clause.value == 'invariant' and self.unit.verified_arithmetic.contains(arithmetic_proof_site(clause.token, 'loop', 'invariant')):
                continue
            let previous = ''
            if clause.value == 'decreases':
                previous := self.entry_slot('i64')
                self.lines.append(`    store i64 -1, ptr {previous}`)
            checks.append(LoopContract(clause, previous))
        return checks

    fn check_loop_header(self, checks: list[LoopContract], variable: string = '', fits: string = 'true') -> Result[None, CodegenError]:
        for check in checks:
            let needs_value = variable != '' and loop_contract_names(check.clause.children.get(0), variable)
            if needs_value and fits == 'false':
                continue
            let guarded = needs_value and fits != 'true'
            let label = guarded ? self.next_label() : ''
            if guarded:
                self.lines.append(`    br i1 {fits}, label %loop_clause{label}, label %loop_clause_done{label}`)
                self.lines.append(`loop_clause{label}:`)
            if check.previous == '':
                try self.contract_check(check.clause, 'literal', 'loop', 'null')
            else:
                if not self.unit.verified_arithmetic.contains(arithmetic_proof_site(check.clause.token, 'loop', 'descent')):
                    try self.check_loop_descent(check)
            if guarded:
                self.lines.append(`    br label %loop_clause_done{label}`)
                self.lines.append(`loop_clause_done{label}:`)
        return Ok(None)

    fn loop_measure(self, clause: Node) -> Result[string, CodegenError]:
        let context = self.enter_contract_condition(clause)
        let previous = self.current_measure
        self.current_measure := ''
        let expression = clause.children.get(0)
        let operand = try self.expression(expression)
        let measure = try self.coerce(operand, 'int64', expression)
        self.current_measure := previous
        self.leave_contract_condition(context)
        return Ok(measure)

    fn check_loop_descent(self, check: LoopContract) -> Result[None, CodegenError]:
        let previous = self.output(`load i64, ptr {check.previous}`)
        let first = self.output(`icmp slt i64 {previous}, 0`)
        let label = self.next_label()
        self.lines.append(`    br i1 {first}, label %descent_ready{label}, label %descent_check{label}`)
        self.lines.append(`descent_check{label}:`)
        self.trap_copy := '#descent'
        let compared = self.loop_measure(check.clause)
        self.trap_copy := ''
        let measure = try compared
        let descends = self.output(`icmp slt i64 {measure}, {previous}`)
        try self.guard_contract(check.clause, descends, 'caller', 'loop', 'null', 'the value did not get smaller')
        self.lines.append(`    br label %descent_ready{label}`)
        self.lines.append(`descent_ready{label}:`)
        return Ok(None)

    fn check_loop_entry(self, checks: list[LoopContract]) -> Result[None, CodegenError]:
        for check in checks:
            if check.previous != '':
                let measure = try self.loop_measure(check.clause)
                let positive = self.output(`icmp sge i64 {measure}, 0`)
                if not self.unit.verified_arithmetic.contains(arithmetic_proof_site(check.clause.token, 'loop', 'nonnegative')):
                    try self.guard_contract(check.clause, positive, 'caller', 'loop', 'null', 'the value is negative')
                self.lines.append(`    store i64 {measure}, ptr {check.previous}`)
        return Ok(None)

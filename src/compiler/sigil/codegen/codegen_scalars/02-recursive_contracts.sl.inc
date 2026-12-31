    fn prepare_recursive_measure(self, signature: Signature) -> Result[None, CodegenError]:
        let clause = signature.recursive_measure
        if clause is not Node:
            return Err(CodegenError { message: `Missing recursive measure for {signature.name}` })
        if self.tail_checks:
            let proved = self.output('load i1, ptr %tail.proved')
            self.lines.append(`    br i1 {proved}, label %tail.kept, label %tail.again`)
            self.lines.append('tail.again:')
        for condition in leading_contracts(signature.body):
            if condition.value == 'requires':
                try self.precondition(condition)
        let measure = try self.loop_measure(clause)
        let first = self.output('icmp slt i64 %previous.measure, 0')
        let smaller = self.output(`icmp slt i64 {measure}, %previous.measure`)
        let allowed = self.output(`or i1 {first}, {smaller}`)
        try self.guard_contract(clause, allowed, 'caller', 'function', self.contract_caller, 'the value did not get smaller')
        if self.tail_checks:
            # A proven call skips the checks above, and not the one below. Each way computes the value.
            self.lines.append('    br label %tail.kept')
            self.lines.append('tail.kept:')
            measure := try self.loop_measure(clause)
            first := self.output('icmp slt i64 %previous.measure, 0')
        let positive = self.output(`icmp sge i64 {measure}, 0`)
        # An invalid first measure is a property of the function, not a recursive edge.
        let edge = self.output(`select i1 {first}, ptr null, ptr {self.contract_caller}`)
        if not self.unit.verified_arithmetic.contains(arithmetic_proof_site(clause.token, 'function', 'nonnegative')):
            try self.guard_contract(clause, positive, 'caller', 'function', edge, 'the value is negative')
        self.current_measure := measure
        return Ok(None)
